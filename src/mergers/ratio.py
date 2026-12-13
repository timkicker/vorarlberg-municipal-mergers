"""Partner size ratio: how many people end up as a small part and what a cap costs.

Part 1 measures, for the named partitions of pareto_partitions.csv, how many inhabitants
live in a member with less than SMALL_SHARE of its unit, the largest ratio of largest to
smallest member and the number of units in which one member holds the majority. Part 2
runs the threshold rule with a cap on that ratio and scores what remains.

Reads data/raw/vbg_regional_divisions.csv, boundaries_statat_2026.geojson and gv_2025.json,
and from data/derived administration_2016_2019.csv, cost_curve_net.csv, commuters_2024.csv,
pareto_partitions.csv and the inputs of regions.load_commuter_matrix. Writes data/derived/ratio.txt.
"""

import csv
import json
import sys

import numpy as np
from shapely.geometry import shape

from mergers import elections
from mergers import pareto
from mergers import regions
from mergers import paths

SMALL_SHARE = 0.20  # a member below this share of its unit's inhabitants counts as a small part
CAPS = (None, 10, 5, 3)  # caps on largest / smallest member, None for no cap
LIMITS = (2000, 3500, 5000)  # thresholds in inhabitants
ELECTION_YEAR = 2025
# Intramax cuts listed in part 1 next to the other named partitions
LISTED_INTRAMAX_CUTS = (4, 8, 10, 19, 30, 40, 50, 60, 70, 80, 90)


def capped_rule(t: np.ndarray, adj: set, pop: np.ndarray, limit: float, cap: float | None) -> tuple[list[int], int]:
    """pareto.threshold_rule with a cap on largest / smallest member; returns labels and units left below limit."""
    t = t.copy()
    n = len(t)
    label = list(range(n))
    size = pop.astype(float).copy()
    largest_member = size.copy()
    smallest_member = size.copy()
    alive = set(range(n))
    neighbours = {unit: set() for unit in alive}
    for a, b in adj:
        neighbours[a].add(b)
        neighbours[b].add(a)
    # units below the limit for which every neighbour would break the cap
    stuck = set()
    while True:
        small = [unit for unit in alive if size[unit] < limit and neighbours[unit] and unit not in stuck]
        if not small:
            break
        unit = min(small, key=lambda candidate: (size[candidate], candidate))

        def within_cap(other: int) -> bool:
            if cap is None:
                return True
            largest = max(largest_member[unit], largest_member[other])
            smallest = min(smallest_member[unit], smallest_member[other])
            return largest / smallest <= cap

        partners = [other for other in neighbours[unit] if within_cap(other)]
        if not partners:
            stuck.add(unit)
            continue
        origin_totals = t.sum(1)
        destination_totals = t.sum(0)

        def commuter_tie(other: int) -> tuple:
            """Intramax objective of unit and other; ties go to the lower index."""
            tie = t[unit, other] / (origin_totals[unit] * destination_totals[other])
            tie += t[other, unit] / (origin_totals[other] * destination_totals[unit])
            return (tie, -other)

        partner = max(partners, key=commuter_tie)
        keep = min(unit, partner)
        gone = max(unit, partner)
        t[keep, :] += t[gone, :]
        t[:, keep] += t[:, gone]
        t[gone, :] = 0
        t[:, gone] = 0
        size[keep] += size[gone]
        largest_member[keep] = max(largest_member[keep], largest_member[gone])
        smallest_member[keep] = min(smallest_member[keep], smallest_member[gone])
        alive.remove(gone)
        stuck.discard(gone)
        stuck.discard(keep)  # a grown unit may now accept partners it refused before
        neighbours[keep] = (neighbours[keep] | neighbours.pop(gone)) - {keep, gone}
        for other in neighbours[keep]:
            neighbours[other].discard(gone)
            neighbours[other].add(keep)
        label = [keep if old == gone else old for old in label]
    below = sum(size[unit] < limit for unit in alive)
    return label, below


class Scorer:
    """Scores a partition, given as one unit label per municipality."""

    def __init__(self, codes: list[str]):
        index = {code: position for position, code in enumerate(codes)}
        administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
        self.pop = np.array([float(administration[code]["population"]) for code in codes])
        self.cost = np.array([float(administration[code]["net"]) for code in codes])
        self.curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)
        boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
        points = {feature["properties"]["g_id"]: shape(feature["geometry"]).representative_point() for feature in boundaries["features"]}
        self.xy = np.array([[points[code].x, points[code].y] for code in codes])
        flows = []
        for row in csv.DictReader((paths.DERIVED / "commuters_2024.csv").open(encoding="utf-8")):
            # only flows between Vorarlberg municipalities
            if row["to"] in index:
                flows.append((index[row["from_gkz"]], index[row["to"]], int(row["count"])))
        flow_from, flow_to, flow_count = zip(*flows)
        self.flow_from = np.array(flow_from)
        self.flow_to = np.array(flow_to)
        self.flow_count = np.array(flow_count)
        election = {row["gkz"]: row for row in elections.load(ELECTION_YEAR)}
        self.voters = np.array([float(election[code]["eligible"]) for code in codes])
        contested = np.array([election[code]["council_contested"] for code in codes], float)
        # chance of more than one list for the council, by log eligible voters
        self.contest_model = elections.fit_logistic(np.log(self.voters), contested)

    def log_cost(self, population):
        """Log net cost per inhabitant from the cost curve, held constant outside its range."""
        return np.interp(np.log(population), np.log(self.curve[:, 0]), np.log(self.curve[:, 1]))

    def score(self, labels) -> dict:
        labels = np.asarray(labels)
        pop = self.pop
        intercept, slope = self.contest_model[0], self.contest_model[1]
        saving = 0.0
        distance = 0.0
        small_part_pop = 0.0
        largest_ratio = 1.0
        dominated_units = 0
        uncontested_voters = 0.0
        for unit in np.unique(labels):
            members = np.where(labels == unit)[0]
            member_pop = pop[members]
            total = member_pop.sum()
            seat = members[np.argmax(member_pop)]
            offsets = self.xy[members] - self.xy[seat]
            distance += np.sum(member_pop * np.hypot(*offsets.T)) / 1000
            voters = self.voters[members].sum()
            uncontested_voters += voters * (1 - 1 / (1 + np.exp(-(intercept + slope * np.log(voters)))))
            if len(members) > 1:
                # each member's cost falls to the per-inhabitant cost of the whole unit on the curve
                saving += np.sum(self.cost[members] * (1 - np.exp(self.log_cost(total) - self.log_cost(member_pop))))
                small_part_pop += member_pop[member_pop / total < SMALL_SHARE].sum()
                largest_ratio = max(largest_ratio, member_pop.max() / member_pop.min())
                # one member holds the majority of the unit
                dominated_units += int(member_pop.max() / total > 0.5)
        inside = labels[self.flow_from] == labels[self.flow_to]
        return {
            "k": len(np.unique(labels)),
            "E": saving * pareto.SCALE_MAIN,
            "F": self.flow_count[inside].sum() / self.flow_count.sum(),
            "D": distance / pop.sum(),
            "M": small_part_pop / pop.sum(),
            "R": largest_ratio,
            "H": dominated_units,
            "W": uncontested_voters / self.voters.sum(),
        }


def named_partition_lines(codes: list[str], scorer: Scorer) -> list[str]:
    """Part 1: size ratios in the named partitions of pareto_partitions.csv."""
    partitions = list(csv.DictReader((paths.DERIVED / "pareto_partitions.csv").open(encoding="utf-8")))
    by_code = {row["gkz"]: row for row in partitions}
    lines = []
    for column in [column for column in partitions[0] if column not in ("gkz", "municipality")]:
        if column.startswith("Intramax") and int(column.split("=")[1]) not in LISTED_INTRAMAX_CUTS:
            continue
        unit_names = [by_code[code][column] for code in codes]
        labels = [sorted(set(unit_names)).index(name) for name in unit_names]
        result = scorer.score(labels)
        lines.append(f"  {column:34} {result['k']:>3}  M {result['M']:.1%}  R {result['R']:>7.1f}  H {result['H']:>3}")
    return lines


def capped_rule_lines(t: np.ndarray, adj: set, scorer: Scorer) -> list[str]:
    """Part 2: threshold rules under each cap, the saving also as a share of the uncapped rule."""
    lines = []
    uncapped_saving = {}
    for limit in LIMITS:
        for cap in CAPS:
            labels, below = capped_rule(t, adj, scorer.pop, limit, cap)
            result = scorer.score(labels)
            if cap is None:
                uncapped_saving[limit] = result["E"]
            lines.append(
                f"  Threshold {limit} cap {str(cap or 'none'):>5}  {result['k']:>3}  {below:>3}"
                f"  {result['E'] / 1e6:6.2f} ({result['E'] / uncapped_saving[limit]:.0%})  {result['F']:.3f}  {result['D']:5.2f}"
                f"  {result['M']:.1%}  {result['R']:6.1f}  {result['W']:.1%}"
            )
    return lines


def main() -> None:
    rows, t, adj = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    scorer = Scorer(codes)
    lines = ["Part 1: named variants | k | M share of inhabitants as a small part (<20 %) | R largest ratio | H units with a partner >50 %"]
    lines.extend(named_partition_lines(codes, scorer))
    lines.append("\nPart 2: threshold rule with a cap on the size ratio | k | below threshold | E m EUR (factor 0.57) | F | D km | M | R | without contested election")
    lines.extend(capped_rule_lines(t, adj, scorer))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "ratio.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
