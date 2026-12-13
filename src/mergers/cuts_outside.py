"""Robustness of the cuts when commuters abroad and to other states enter the totals.

The main runs leave commuters to places outside Vorarlberg out of the row totals of the
flow matrix (regions.py). Here they go to one extra node that has no neighbours and so never
merges. The Intramax cuts and the threshold rules are compared with the main runs.

Reads data/derived/commuters_2024.csv,
administration_2016_2019.csv and the inputs of regions.load_commuter_matrix.
Writes data/derived/cuts_outside.txt.
"""

import collections
import csv
import sys

import numpy as np
from mergers import pareto
from mergers import regions
from mergers import paths

KS = (4, 8, 10, 19)  # numbers of Intramax regions
LIMITS = (2000, 3500, 5000)  # thresholds in inhabitants
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at
# population of the outside node, so large that the threshold rule never treats it as small
OUTSIDE_POPULATION = 1e12


def units(lab) -> set:
    """The units of a partition as sets of row indices."""
    members = collections.defaultdict(set)
    for position, label in enumerate(lab):
        members[label].add(position)
    return {frozenset(unit) for unit in members.values()}


def changed(a, b) -> int:
    """Number of municipalities whose unit in a is not a unit of b."""
    units_a = units(a)
    units_b = units(b)
    count = 0
    for position in range(len(a)):
        own_unit = next(unit for unit in units_a if position in unit)
        if own_unit not in units_b:
            count += 1
    return count


def with_outside_node(t: np.ndarray, rows: list) -> tuple[np.ndarray, np.ndarray]:
    """Flow matrix with one more row and column; the last column holds commuters leaving Vorarlberg."""
    codes = [row["gkz"] for row in rows]
    n = len(codes)
    index = {code: position for position, code in enumerate(codes)}
    outside = np.zeros(n)
    for row in csv.DictReader((paths.DERIVED / "commuters_2024.csv").open(encoding="utf-8")):
        if row["to"] not in index:
            outside[index[row["from_gkz"]]] += int(row["count"])
    extended = np.zeros((n + 1, n + 1))
    extended[:n, :n] = t
    extended[:n, n] = outside
    return extended, outside


def unit_names(units_list, names: dict, codes: list) -> str:
    return "; ".join(", ".join(sorted(names[codes[position]] for position in unit)) for unit in units_list)


def main() -> None:
    rows, t, adj = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    n = len(codes)
    extended, outside = with_outside_node(t, rows)
    administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
    pop = np.array([float(administration[code]["population"]) for code in codes])
    extended_pop = np.append(pop, OUTSIDE_POPULATION)
    outside_node = frozenset({n})
    base_merges = regions.intramax(t, adj)
    outside_merges = regions.intramax(extended, adj, outside_node)
    out = [
        "Partitions with the outside node (cuts_outside.py)",
        "",
        f"out-commuters to outside in the row totals: {outside.sum():,.0f}",
        "",
        "partition | ARI to the base case | municipalities with a changed unit | units base case / new",
    ]
    pairs = []
    for k in KS:
        base = regions.cut_hierarchy(n, base_merges, k)
        # the outside node stays a region of its own, so one more region and its label is dropped
        new = regions.cut_hierarchy(n + 1, outside_merges, k + 1)[:n]
        pairs.append((f"Intramax k={k}", base, new))
    for limit in LIMITS:
        base = pareto.threshold_rule(t, adj, pop, limit)
        new = pareto.threshold_rule(extended, adj, extended_pop, limit)[:n]
        pairs.append((f"Threshold {limit}", base, new))
    names = {row["gkz"]: row[COL_MUNICIPALITY] for row in rows}
    detail = []
    for label, base, new in pairs:
        changed_count = changed(base, new)
        out.append(f"  {label} | {regions.adjusted_rand_index(base, new):.3f} | {changed_count} | {len(units(base))} / {len(units(new))}")
        if changed_count and label.startswith("Threshold"):
            gone = [unit for unit in units(base) if unit not in units(new)]
            added = [unit for unit in units(new) if unit not in units(base)]
            detail.append(f"  {label}: gone " + unit_names(gone, names, codes) + " | new " + unit_names(added, names, codes))
    out += ["", "changed units of the thresholds:"] + (detail or ["  none"])
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "cuts_outside.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
