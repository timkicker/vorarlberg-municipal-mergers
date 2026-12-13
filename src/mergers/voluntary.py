"""Partitions in which every partner could plausibly agree.

A merged unit counts as acceptable if every member brings at least a given share of its
inhabitants and reaches the seat, its largest member, within a given drive time. The
threshold rule of pareto.py is run again with this condition applied while the units are
formed, and the result is scored on the saving from the cost curve, the share of commuters
inside units, the drive time to the seat and the predicted share of voters without a
contested council election (model of elections.py for 2025).

Reads data/raw/vbg_regional_divisions.csv and gv_2025.json, and from data/derived
administration_2016_2019.csv, cost_curve_net.csv, travel_time_seat.csv, commuters_2024.csv
and the inputs of regions.load_commuter_matrix. Writes data/derived/voluntary.txt.
"""

import csv
import sys
from typing import NamedTuple

import numpy as np

from mergers import elections
from mergers import pareto
from mergers import regions
from mergers import paths

LIMITS = (2000, 3500, 5000)  # thresholds in inhabitants
MAIN_CONDITION = (0.20, 15.0)  # smallest share of inhabitants per member, longest drive to the seat in minutes
SWITCHES = ((0.10, 15.0), (0.30, 15.0), (0.20, 10.0), (0.20, 25.0), (0.20, 7.5))  # other values of the condition; 7.5 min is 15 min with drive times doubled
ELECTION_YEAR = 2025


def acceptable(members: list, pop: np.ndarray, drive_minutes: np.ndarray, share: float, minutes: float) -> bool:
    """Does every member bring at least `share` of the inhabitants and reach the seat within `minutes`?

    drive_minutes[from, to] is the drive time between two municipalities.
    """
    members = np.asarray(members)
    seat = members[np.argmax(pop[members])]
    large_enough = np.all(pop[members] / pop[members].sum() >= share)
    close_enough = np.all(drive_minutes[members, seat] <= minutes)
    return bool(large_enough and close_enough)


def voluntary_threshold_rule(t: np.ndarray, adj: set, pop: np.ndarray, limit: float, ok) -> tuple[list[int], int]:
    """pareto.threshold_rule, skipping merges whose resulting unit fails ok(members).

    Returns the labels and the number of units left below the limit.
    """
    t = t.copy()
    n = len(t)
    label = list(range(n))
    size = pop.astype(float).copy()
    members = {unit: [unit] for unit in range(n)}
    alive = set(range(n))
    neighbours = {unit: set() for unit in alive}
    for a, b in adj:
        neighbours[a].add(b)
        neighbours[b].add(a)
    # units below the limit for which no neighbour passes the condition
    stuck = set()
    while True:
        small = [unit for unit in alive if size[unit] < limit and neighbours[unit] and unit not in stuck]
        if not small:
            break
        unit = min(small, key=lambda candidate: (size[candidate], candidate))
        partners = [other for other in neighbours[unit] if ok is None or ok(members[unit] + members[other])]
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
        members[keep] += members.pop(gone)
        alive.remove(gone)
        stuck.discard(gone)
        stuck.discard(keep)  # a grown unit may now accept partners it refused before
        neighbours[keep] = (neighbours[keep] | neighbours.pop(gone)) - {keep, gone}
        for other in neighbours[keep]:
            neighbours[other].discard(gone)
            neighbours[other].add(keep)
        label = [keep if old == gone else old for old in label]
    return label, sum(size[unit] < limit for unit in alive)


def read_travel_times(index: dict) -> np.ndarray:
    """Drive minutes between municipalities from travel_time_seat.csv, in the order of index."""
    table = list(csv.reader((paths.DERIVED / "travel_time_seat.csv").open(encoding="utf-8")))
    column_order = [index[code] for code in table[0][1:]]
    minutes = np.zeros((len(index),) * 2)
    for row in table[1:]:
        minutes[index[row[0]], column_order] = [float(value) for value in row[1:]]
    return minutes


class Score(NamedTuple):
    """Aims of one partition."""

    units: int
    saving: float  # EUR a year on the cost curve, scaled by pareto.SCALE_MAIN (E)
    commuters_inside: float  # share of commuters who stay inside their unit (F)
    drive_minutes: float  # mean drive time to the seat over all inhabitants (T)
    uncontested: float  # predicted share of voters without a contested council election (W)
    bad_units: int  # merged units that fail MAIN_CONDITION
    bad_pop: float  # share of inhabitants living in them


class Scorer:
    """Scores a partition, given as one unit label per municipality."""

    def __init__(self, codes: list[str]):
        index = {code: position for position, code in enumerate(codes)}
        administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
        self.pop = np.array([float(administration[code]["population"]) for code in codes])
        self.cost = np.array([float(administration[code]["net"]) for code in codes])
        self.curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)
        self.drive_minutes = read_travel_times(index)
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

    def score(self, labels) -> Score:
        """Score a partition, given as one unit label per municipality."""
        labels = np.asarray(labels)
        pop = self.pop
        intercept, slope = self.contest_model[0], self.contest_model[1]
        saving = 0.0
        drive = 0.0
        uncontested_voters = 0.0
        bad_units = 0
        bad_pop = 0
        for unit in np.unique(labels):
            members = np.where(labels == unit)[0]
            seat = members[np.argmax(pop[members])]
            drive += np.sum(pop[members] * self.drive_minutes[members, seat])
            voters = self.voters[members].sum()
            uncontested_voters += voters * (1 - 1 / (1 + np.exp(-(intercept + slope * np.log(voters)))))
            if len(members) > 1:
                # each member's cost falls to the per-inhabitant cost of the whole unit on the curve
                saving += np.sum(self.cost[members] * (1 - np.exp(self.log_cost(pop[members].sum()) - self.log_cost(pop[members]))))
                if not acceptable(list(members), pop, self.drive_minutes, *MAIN_CONDITION):
                    bad_units += 1
                    bad_pop += pop[members].sum()
        inside = labels[self.flow_from] == labels[self.flow_to]
        return Score(
            units=len(np.unique(labels)),
            saving=saving * pareto.SCALE_MAIN,
            commuters_inside=self.flow_count[inside].sum() / self.flow_count.sum(),
            drive_minutes=drive / pop.sum(),
            uncontested=uncontested_voters / self.voters.sum(),
            bad_units=bad_units,
            bad_pop=bad_pop / pop.sum(),
        )


def condition(pop: np.ndarray, drive_minutes: np.ndarray, share: float, minutes: float):
    """The test `acceptable` with fixed share and minutes, as voluntary_threshold_rule expects it."""

    def ok(members: list) -> bool:
        return acceptable(members, pop, drive_minutes, share, minutes)

    return ok


def main() -> None:
    rows, t, adj = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    scorer = Scorer(codes)
    pop = scorer.pop

    lines = ["1. threshold rules without condition: units with a merger | of these not acceptable voluntarily (20 %, 15 min) | share of inhabitants in them"]
    base = {}
    for limit in LIMITS:
        labels, _ = voluntary_threshold_rule(t, adj, pop, limit, None)
        assert labels == pareto.threshold_rule(t, adj, pop, limit)
        result = scorer.score(labels)
        base[limit] = result
        merged = sum(1 for unit in set(labels) if labels.count(unit) > 1)
        lines.append(f"   Threshold {limit}: {merged} | {result.bad_units} | {result.bad_pop:.1%}")

    lines.append("\n2./3. threshold rule with condition | share | minutes | k | below threshold | E m EUR (share of without condition) | F | T min | without contested election")
    for limit in LIMITS:
        without = base[limit]
        lines.append(
            f"   Threshold {limit} without condition       {without.units:>3}    -  {without.saving / 1e6:5.2f} (100%)"
            f"  {without.commuters_inside:.3f}  {without.drive_minutes:5.2f}  {without.uncontested:.1%}"
        )
        for share, minutes in (MAIN_CONDITION,) + SWITCHES:
            labels, below = voluntary_threshold_rule(t, adj, pop, limit, condition(pop, scorer.drive_minutes, share, minutes))
            result = scorer.score(labels)
            tag = "main case" if (share, minutes) == MAIN_CONDITION else "switch"
            lines.append(
                f"   Threshold {limit} {share:.0%} {minutes:>4g} min {tag:9} {result.units:>3}  {below:>3}"
                f"  {result.saving / 1e6:5.2f} ({result.saving / without.saving:.0%})  {result.commuters_inside:.3f}"
                f"  {result.drive_minutes:5.2f}  {result.uncontested:.1%}"
            )
    status_quo = scorer.score(list(range(len(codes))))
    lines.append(f"\nStatus quo: without contested election predicted {status_quo.uncontested:.1%}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "voluntary.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
