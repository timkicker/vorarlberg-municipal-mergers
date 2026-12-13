"""Partitions of Vorarlberg on a Pareto front of savings, commuter coherence and distance.

The candidates are the status quo, every step of the Intramax hierarchy (regions.py), the
threshold rules, the contiguous official divisions and random contiguous partitions. Each is
scored on the saving from the cost curve (E), the share of commuters inside units (F) and the
mean straight-line distance to the seat of the unit, weighted by population (D). The front
here uses the straight-line distance; roads.py replaces it with the drive time.

Reads data/raw/vbg_regional_divisions.csv, boundaries_statat_2026.geojson and
gemhh_at_2000_2019.csv, and from data/derived administration_2016_2019.csv,
cost_curve_net.csv, commuters_2024.csv, commuters_2024_municipalities.csv, neighbours.csv
and coop2016_members.csv.
Writes data/derived/pareto_candidates.csv, pareto_partitions.csv and pareto.txt.
"""

import collections
import csv
import itertools
import json
import random
import sys

import networkx as nx
import numpy as np
from shapely.geometry import shape

from mergers import regions
from mergers.source_columns import COL_EXTRAORDINARY_SPENDING, COL_MUNICIPALITY_CODE, COL_ORDINARY_SPENDING, COL_STATAT_YEAR
from mergers.coop_areas import random_partition
from mergers import paths

SEED = 12345
N_RANDOM = 2000  # random contiguous partitions among the candidates
# Styrian effect on the net cost of the core administration over the cost curve prediction of -0.255
# (styria.txt): main run -0.145 against the unchanged Styrian units ("Main: net"), low run -0.040
# against the other states only ("Control other states only")
SCALE_MAIN = 0.145 / 0.255
SCALE_LOW = 0.040 / 0.255
THRESHOLDS = (500, 1000, 2000, 3000, 3500, 5000)  # inhabitants
# Columns of vbg_regional_divisions.csv of data.vorarlberg.gv.at
COL_MUNICIPALITY = "gemeinde"  # municipality name
COL_DISTRICT = "bezirk"  # district
COL_PLANNING_REGION = "planungsregion"  # planning region
OFFICIAL = (COL_DISTRICT, "region", "region.str.fein", COL_PLANNING_REGION, "care.management.region")
OFFICIAL_NAME = {
    COL_DISTRICT: "district",
    "region": "region",
    "region.str.fein": "fine region",
    COL_PLANNING_REGION: "planning region",
    "care.management.region": "care management region",
}

# number of units of a random partition, drawn uniformly
RANDOM_UNITS_MIN = 4
RANDOM_UNITS_MAX = 95
# cooperations with 90 or more members span nearly the whole state and say nothing about units
MAX_COOP_MEMBERS = 90
# accounts of these years give the spending of the municipalities
SPENDING_YEARS = (2016, 2017, 2018, 2019)
VORARLBERG_CODE_PREFIX = "8"  # municipality codes of Vorarlberg start with the state number 8
# Intramax cuts listed in pareto.txt next to the other named candidates
LISTED_INTRAMAX_CUTS = (1, 2, 4, 8, 10, 19, 30, 40, 50, 60, 70, 80, 90)


def threshold_rule(t: np.ndarray, adj: set, pop: np.ndarray, limit: float) -> list[int]:
    """Merge the smallest unit below `limit` with the neighbour of highest Intramax value."""
    t = t.copy()
    n = len(t)
    label = list(range(n))
    size = pop.astype(float).copy()
    alive = set(range(n))
    neighbours = {unit: set() for unit in alive}
    for a, b in adj:
        neighbours[a].add(b)
        neighbours[b].add(a)
    while True:
        small = [unit for unit in alive if size[unit] < limit and neighbours[unit]]
        if not small:
            break
        # ties in size go to the lower index, so the result does not depend on set order
        unit = min(small, key=lambda candidate: (size[candidate], candidate))
        origin_totals = t.sum(1)
        destination_totals = t.sum(0)

        def commuter_tie(other: int) -> tuple:
            """Intramax objective of unit and other; ties go to the lower index."""
            tie = t[unit, other] / (origin_totals[unit] * destination_totals[other])
            tie += t[other, unit] / (origin_totals[other] * destination_totals[unit])
            return (tie, -other)

        partner = max(neighbours[unit], key=commuter_tie)
        # the merged unit keeps the lower index
        keep = min(unit, partner)
        gone = max(unit, partner)
        t[keep, :] += t[gone, :]
        t[:, keep] += t[:, gone]
        t[gone, :] = 0
        t[:, gone] = 0
        size[keep] += size[gone]
        alive.remove(gone)
        neighbours[keep] = (neighbours[keep] | neighbours.pop(gone)) - {keep, gone}
        for other in neighbours[keep]:
            neighbours[other].discard(gone)
            neighbours[other].add(keep)
        label = [keep if old == gone else old for old in label]
    return label


def contiguous_official_divisions(rows: list, g: nx.Graph) -> tuple[dict, list]:
    """Official divisions whose every unit is connected; the others are returned as skipped."""
    divisions = {}
    skipped = []
    for column in OFFICIAL:
        labels = [row[column] for row in rows]
        units = collections.defaultdict(list)
        for position, label in enumerate(labels):
            units[label].append(position)
        if all(nx.is_connected(g.subgraph(members)) for members in units.values()):
            divisions[f"official {OFFICIAL_NAME[column]}"] = labels
        else:
            skipped.append(column)
    return divisions, skipped


def random_sizes(n: int, rng: random.Random) -> list[int]:
    """Unit sizes from cutting 0..n at random points."""
    unit_count = rng.randint(RANDOM_UNITS_MIN, RANDOM_UNITS_MAX)
    cut_points = sorted(rng.sample(range(1, n), unit_count - 1))
    starts = [0] + cut_points
    ends = cut_points + [n]
    return [end - start for start, end in zip(starts, ends)]


def candidate_partitions(rows: list, t: np.ndarray, adj: set, pop: np.ndarray, g: nx.Graph) -> tuple[dict, list]:
    """All candidate partitions, deterministic given SEED."""
    n = len(rows)
    cands = {"Status quo": list(range(n))}
    merges = regions.intramax(t, adj)
    for k in range(1, n):
        cands[f"Intramax k={k}"] = regions.cut_hierarchy(n, merges, k)
    for limit in THRESHOLDS:
        cands[f"Threshold {limit}"] = threshold_rule(t, adj, pop, limit)
    divisions, skipped = contiguous_official_divisions(rows, g)
    cands.update(divisions)
    rng = random.Random(SEED)
    for draw in range(N_RANDOM):
        sizes = random_sizes(n, rng)
        label = random_partition(g, sizes, rng)
        cands[f"random {draw}"] = [label[position] for position in range(n)]
    return cands, skipped


class Scorer:
    """Scores a partition, given as one unit label per municipality, on the aims of the front."""

    def __init__(self, codes: list[str], index: dict):
        administration = {row["gkz"]: row for row in read_csv(paths.DERIVED / "administration_2016_2019.csv")}
        self.pop = np.array([float(administration[code]["population"]) for code in codes])
        self.cost = np.array([float(administration[code]["net"]) for code in codes])
        self.curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)
        self.xy = representative_points(codes)
        flows = []
        for row in read_csv(paths.DERIVED / "commuters_2024.csv"):
            # only flows between Vorarlberg municipalities
            if row["to"] in index:
                flows.append((index[row["from_gkz"]], index[row["to"]], int(row["count"])))
        flow_from, flow_to, flow_count = zip(*flows)
        self.flow_from = np.array(flow_from)
        self.flow_to = np.array(flow_to)
        self.flow_count = np.array(flow_count)
        self.coop_pairs = cooperation_pairs(index)

    def log_cost(self, population):
        """Log net cost per inhabitant from the cost curve, held constant outside its range."""
        return np.interp(np.log(population), np.log(self.curve[:, 0]), np.log(self.curve[:, 1]))

    def score(self, labels: list) -> dict:
        labels = np.asarray(labels)
        pop = self.pop
        saving = 0.0
        distance = 0.0
        for unit in np.unique(labels):
            members = np.where(labels == unit)[0]
            # the seat of a unit is its largest member
            seat = members[np.argmax(pop[members])]
            offsets = self.xy[members] - self.xy[seat]
            distance += np.sum(pop[members] * np.hypot(*offsets.T)) / 1000
            if len(members) > 1:
                # each member's cost falls to the per-inhabitant cost of the whole unit on the curve
                saving += np.sum(self.cost[members] * (1 - np.exp(self.log_cost(pop[members].sum()) - self.log_cost(pop[members]))))
        inside = labels[self.flow_from] == labels[self.flow_to]
        commuters_inside = self.flow_count[inside].sum() / self.flow_count.sum()
        coop_inside = sum((labels[a] == labels[b]).sum() / (k - 1) for a, b, k in self.coop_pairs)
        coop_weight = sum(k / 2 for *_, k in self.coop_pairs)
        sizes = collections.Counter(labels.tolist())
        return {
            "k": len(sizes),
            "E_main": saving * SCALE_MAIN,
            "E_low": saving * SCALE_LOW,
            "F": commuters_inside,
            "D": distance / pop.sum(),
            "S": coop_inside / coop_weight,
            "min_pop": min(pop[labels == unit].sum() for unit in sizes),
        }


def read_csv(path) -> list[dict]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def representative_points(codes: list[str]) -> np.ndarray:
    """A point inside each municipality, in the metres of boundaries_statat_2026.geojson."""
    boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
    points = {feature["properties"]["g_id"]: shape(feature["geometry"]).representative_point() for feature in boundaries["features"]}
    return np.array([[points[code].x, points[code].y] for code in codes])


def cooperation_pairs(index: dict) -> list[tuple]:
    """For each cooperation of the 2016 study: first and second members of all member pairs, and the member count."""
    members = collections.defaultdict(set)
    for row in read_csv(paths.DERIVED / "coop2016_members.csv"):
        members[row["coop_id"]].add(index[row["gkz"]])
    cooperations = [sorted(member_set) for member_set in members.values() if 2 <= len(member_set) < MAX_COOP_MEMBERS]
    pairs = []
    for member_list in cooperations:
        member_pairs = list(itertools.combinations(member_list, 2))
        first = np.array([a for a, _ in member_pairs])
        second = np.array([b for _, b in member_pairs])
        pairs.append((first, second, len(member_list)))
    return pairs


def pareto_front(results: dict, names: list) -> set:
    """Names of candidates that no other candidate beats on saving, commuters and distance at once."""
    saving = np.array([results[name]["E_main"] for name in names])
    commuters = np.array([results[name]["F"] for name in names])
    distance = np.array([results[name]["D"] for name in names])
    front = set()
    for i in range(len(names)):
        at_least_as_good = (saving >= saving[i]) & (commuters >= commuters[i]) & (distance <= distance[i])
        better_somewhere = (saving > saving[i]) | (commuters > commuters[i]) | (distance < distance[i])
        dominated = at_least_as_good & better_somewhere
        if not dominated.any():
            front.add(names[i])
    return front


def annual_spending() -> float:
    """Mean annual ordinary plus extraordinary spending of the Vorarlberg municipalities."""
    year_codes = {f"A10-{year}" for year in SPENDING_YEARS}
    total = []
    for row in csv.DictReader((paths.RAW / "gemhh_at_2000_2019.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_MUNICIPALITY_CODE].startswith(VORARLBERG_CODE_PREFIX) and row[COL_STATAT_YEAR] in year_codes:
            total.append((row[COL_STATAT_YEAR], float(row[COL_ORDINARY_SPENDING]) + float(row[COL_EXTRAORDINARY_SPENDING])))
    return sum(value for _, value in total) / len(SPENDING_YEARS)


def write_candidates(results: dict, names: list, front: set) -> None:
    with (paths.DERIVED / "pareto_candidates.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["name", "k", "E_main", "E_low", "F", "D_km", "S", "min_pop", "front_beeline"])  # roads.py adds T_min and front
        for name in names:
            result = results[name]
            writer.writerow(
                [
                    name,
                    result["k"],
                    round(result["E_main"]),
                    round(result["E_low"]),
                    f"{result['F']:.4f}",
                    f"{result['D']:.3f}",
                    f"{result['S']:.4f}",
                    round(result["min_pop"]),
                    int(name in front),
                ]
            )


def write_partitions(rows: list, cands: dict, names: list) -> None:
    """Every named candidate as one column; a unit is shown by the name of its labelling municipality."""
    named = [name for name in names if not name.startswith("random")]
    with (paths.DERIVED / "pareto_partitions.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["gkz", "municipality"] + named)
        for position, row in enumerate(rows):
            units = []
            for name in named:
                label = cands[name][position]
                # labels of the computed partitions are row indices, official divisions carry their own names
                if isinstance(label, (int, np.integer)):
                    units.append(rows[label][COL_MUNICIPALITY])
                else:
                    units.append(label)
            writer.writerow([row["gkz"], row[COL_MUNICIPALITY]] + units)


def is_listed(name: str, result: dict) -> bool:
    if name.startswith("random"):
        return False
    return not name.startswith("Intramax") or result["k"] in LISTED_INTRAMAX_CUTS


def summary(results: dict, names: list, front: set, skipped: list, per_year: float) -> str:
    best_low = max(results[name]["E_low"] for name in front)
    random_on_front = sum(name.startswith("random") for name in front)
    lines = [
        "Front here with beeline distance (D km). The front of the paper with drive time is set by roads.py, column front in pareto_candidates.csv, see travel_time.txt.",
        f"candidates {len(names)}, on the front with beeline distance {len(front)} (of these random {random_on_front})",
    ]
    lines.append(f"official divisions not contiguous, left out: {skipped or 'none'}")
    lines.append(f"spending of the Vorarlberg municipalities 2016-2019, annual mean: {per_year / 1e6:,.1f} m EUR; 1 % = {per_year / 1e8:,.2f} m EUR")
    lines.append(f"largest E on the front with the cautious factor 0.16 (without 2014 it would be 0): {best_low / 1e6:,.2f} m EUR = {best_low / per_year:.2%} of spending")
    lines.append("\nnamed variants: front beeline | k | E 0.57 | E 0.16 (m EUR) | F | D km | S | smallest unit")
    for name in names:
        result = results[name]
        if not is_listed(name, result):
            continue
        on_front = "yes" if name in front else "no "
        lines.append(
            f"  {name:38} {on_front} {result['k']:>3} {result['E_main'] / 1e6:7.2f} {result['E_low'] / 1e6:7.2f}"
            f" {result['F']:.3f} {result['D']:6.2f} {result['S']:.3f} {result['min_pop']:>8,.0f}"
        )
    intramax_on_front = [str(results[name]["k"]) for name in names if name.startswith("Intramax") and name in front]
    lines.append("\nIntramax cuts on the front: " + ", ".join(intramax_on_front))
    return "\n".join(lines)


def main() -> None:
    rows, t, adj = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    index = {code: position for position, code in enumerate(codes)}
    scorer = Scorer(codes, index)
    graph = nx.Graph()
    graph.add_nodes_from(range(len(codes)))
    graph.add_edges_from(adj)
    cands, skipped = candidate_partitions(rows, t, adj, scorer.pop, graph)

    results = {name: scorer.score(labels) for name, labels in cands.items()}
    names = list(results)
    front = pareto_front(results, names)
    # every input is read before the first output file is written
    per_year = annual_spending()
    write_candidates(results, names, front)
    write_partitions(rows, cands, names)
    text = summary(results, names, front, skipped, per_year)
    print(text)
    (paths.DERIVED / "pareto.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
