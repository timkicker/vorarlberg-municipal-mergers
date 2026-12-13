"""Threshold rule rerun with Mittelberg given no neighbours (no road to the rest of the state).

Compares the threshold partitions of pareto.threshold_rule with and without
Mittelberg's neighbours, and with Mittelberg only taken out of its unit, on
savings E, commuter share F and travel time T.

Reads the inputs of regions.load_commuter_matrix, data/derived/administration_2016_2019.csv,
data/derived/travel_time_seat.csv, data/derived/commuters_2024.csv and
data/derived/cost_curve_net.csv.
Writes data/derived/mittelberg.txt.
"""

import collections
import csv
import sys
from typing import NamedTuple

import numpy as np

from mergers import pareto
from mergers import regions
from mergers import voluntary
from mergers import paths

LIMITS = (2000, 3500, 5000)
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at
OWN_UNIT = -1  # label for a municipality taken out of its unit


def commuter_flows(index: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Commuter flows inside Vorarlberg as arrays of origin, destination and count."""
    origins = []
    destinations = []
    counts = []
    for row in csv.DictReader((paths.DERIVED / "commuters_2024.csv").open(encoding="utf-8")):
        if row["to"] in index:
            origins.append(index[row["from_gkz"]])
            destinations.append(index[row["to"]])
            counts.append(int(row["count"]))
    return np.array(origins), np.array(destinations), np.array(counts)


class Aims(NamedTuple):
    """Savings E, share of commuters inside their unit F and mean travel time to the seat T of a partition."""

    savings: float
    commuter_share: float
    travel_minutes: float


class Scorer:
    """Scores a partition, given as one unit label per municipality, on its Aims."""

    def __init__(self, pop, cost, drive_minutes, flows):
        self.pop = pop
        self.cost = cost
        self.drive_minutes = drive_minutes  # [from, to]
        self.origins, self.destinations, self.counts = flows
        curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)
        self.log_population = np.log(curve[:, 0])
        self.log_relative_cost = np.log(curve[:, 1])

    def log_cost(self, population):
        """Log of the relative cost per inhabitant at the given size, from the cost curve."""
        return np.interp(np.log(population), self.log_population, self.log_relative_cost)

    def __call__(self, labels) -> Aims:
        labels = np.asarray(labels)
        savings = 0.0
        travel = 0.0
        for unit in np.unique(labels):
            members = np.where(labels == unit)[0]
            if len(members) > 1:
                # each predecessor's cost falls to the level per inhabitant of the unit's size
                cost_ratio = np.exp(self.log_cost(self.pop[members].sum()) - self.log_cost(self.pop[members]))
                savings += np.sum(self.cost[members] * (1 - cost_ratio))
            # the seat is the largest member
            seat = members[np.argmax(self.pop[members])]
            travel += np.sum(self.pop[members] * self.drive_minutes[members, seat])
        same_unit = labels[self.origins] == labels[self.destinations]
        commuter_share = self.counts[same_unit].sum() / self.counts.sum()
        return Aims(savings * pareto.SCALE_MAIN, commuter_share, travel / self.pop.sum())


def units(labels) -> set:
    """The units of a partition as a set of frozensets of indices."""
    members = collections.defaultdict(list)
    for position, label in enumerate(labels):
        members[label].append(position)
    return {frozenset(unit_members) for unit_members in members.values()}


def score_text(aims: Aims) -> str:
    return f"{aims.savings / 1e6:5.2f} {aims.commuter_share:.3f} {aims.travel_minutes:5.2f}"


def main() -> None:
    rows, commuter_matrix, adjacency = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    name = [row[COL_MUNICIPALITY] for row in rows]
    municipality_count = len(codes)
    index = {code: position for position, code in enumerate(codes)}
    administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
    pop = np.array([float(administration[code]["population"]) for code in codes])
    cost = np.array([float(administration[code]["net"]) for code in codes])
    score = Scorer(pop, cost, voluntary.read_travel_times(index), commuter_flows(index))

    mittelberg = name.index("Mittelberg")
    neighbours = sorted(name[b if a == mittelberg else a] for a, b in adjacency if mittelberg in (a, b))
    adjacency_without = {(a, b) for a, b in adjacency if mittelberg not in (a, b)}
    out = ["Threshold rule without neighbours for Mittelberg (mittelberg.py)", "",
           f"Mittelberg {pop[mittelberg]:,.0f} inhabitants (basis administration_2016_2019), removed neighbours: {', '.join(neighbours)}", "",
           "threshold | E F T main | E F T variant | E F T robustness 5 (only taken out) | municipalities with another unit"]
    for limit in LIMITS:
        main_labels = np.asarray(pareto.threshold_rule(commuter_matrix, adjacency, pop, limit))
        variant_labels = np.asarray(pareto.threshold_rule(commuter_matrix, adjacency_without, pop, limit))
        taken_out = main_labels.copy()
        taken_out[mittelberg] = OWN_UNIT
        main_units = units(main_labels)
        variant_units = units(variant_labels)
        moved = []
        for position in range(municipality_count):
            old_unit = next(unit for unit in main_units if position in unit)
            if old_unit not in variant_units:
                moved.append(name[position])
        moved.sort()
        out.append(f"  {limit} | {score_text(score(main_labels))} | {score_text(score(variant_labels))} | "
                   f"{score_text(score(taken_out))} | {len(moved)}: {', '.join(moved)}")
        for unit in sorted(variant_units - main_units, key=lambda m: -pop[list(m)].sum()):
            out.append(f"     unit only in the variant {pop[list(unit)].sum():,.0f} inhabitants: {', '.join(sorted(name[i] for i in unit))}")
        for unit in sorted(main_units - variant_units, key=lambda m: -pop[list(m)].sum()):
            out.append(f"     unit only in the main run {pop[list(unit)].sum():,.0f} inhabitants: {', '.join(sorted(name[i] for i in unit))}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "mittelberg.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
