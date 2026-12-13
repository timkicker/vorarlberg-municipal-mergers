"""Functional regions from commuter flows with Intramax under contiguity.

Intramax (Masser and Brown 1975) merges, step by step, the pair of regions
with the largest relative interaction
    T_ij / (O_i * D_j) + T_ji / (O_j * D_i),
where O and D are row and column totals of the flow matrix. Here only pairs
that share a border (data/derived/neighbours.csv, neighbour = 1) may merge, so
every region is contiguous. The matrix holds flows between the 96
municipalities plus non-commuters on the diagonal; flows abroad and to the
rest of Austria are left out of the totals. The procedure is deterministic.

The resulting partitions are compared with official groupings by the
adjusted Rand index. Three checks against the main result go to
data/derived/regions_robustness.txt: no diagonal, borders that touch in a
single point count as neighbours, and flows changed at random by up to 10 %.

Reads data/raw/vbg_regional_divisions.csv and from data/derived commuters_2024.csv,
commuters_2024_municipalities.csv and neighbours.csv.
Writes data/derived/intramax_steps.csv, intramax_regions.csv and regions_robustness.txt.
"""

import csv
import sys
from math import comb

import numpy as np
from mergers import paths

CUTS = (4, 8, 10, 19)  # numbers of regions at which the hierarchy is cut
SEED = 12345
N_NOISE = 20  # runs with randomly changed flows
NOISE = 0.10  # largest relative change of a flow in those runs

# Columns of vbg_regional_divisions.csv of data.vorarlberg.gv.at
COL_MUNICIPALITY = "gemeinde"  # municipality name
COL_DISTRICT = "bezirk"  # district
COL_PLANNING_REGION = "planungsregion"  # planning region
COMPARE = (COL_DISTRICT, "region", "region.str.fein", COL_PLANNING_REGION, "care.management.region")
COMPARE_NAME = {COL_DISTRICT: "district", COL_PLANNING_REGION: "planning region"}  # printed names

# the summary lists the members of each region for these cuts
LISTED_CUTS = (4, 8)


def adjusted_rand_index(a: list, b: list) -> float:
    """Adjusted Rand index of two labelings of the same items."""
    pair_counts = {}
    for label_a, label_b in zip(a, b):
        pair_counts[(label_a, label_b)] = pair_counts.get((label_a, label_b), 0) + 1
    counts_a = {}
    counts_b = {}
    for (label_a, label_b), count in pair_counts.items():
        counts_a[label_a] = counts_a.get(label_a, 0) + count
        counts_b[label_b] = counts_b.get(label_b, 0) + count
    index = sum(comb(count, 2) for count in pair_counts.values())
    sum_a = sum(comb(count, 2) for count in counts_a.values())
    sum_b = sum(comb(count, 2) for count in counts_b.values())
    expected = sum_a * sum_b / comb(len(a), 2)
    return (index - expected) / ((sum_a + sum_b) / 2 - expected)


def read_neighbour_pairs(index: dict, neighbour_flag: str) -> set:
    """Pairs of row indices from neighbours.csv with the given value in column neighbour."""
    pairs = set()
    for row in csv.DictReader((paths.DERIVED / "neighbours.csv").open(encoding="utf-8")):
        if row["neighbour"] == neighbour_flag:
            pairs.add((index[row["gkz_a"]], index[row["gkz_b"]]))
    return pairs


def point_contacts(ix: dict) -> set:
    """Pairs whose borders touch in a single point (neighbour = 0 in neighbours.csv)."""
    return read_neighbour_pairs(ix, "0")


def robustness(rows: list, t: np.ndarray, adj: set, parts: dict) -> str:
    """Compare the main cuts with cuts of three changed versions of the procedure."""
    n = len(rows)
    index = {row["gkz"]: position for position, row in enumerate(rows)}
    no_diagonal = t.copy()
    np.fill_diagonal(no_diagonal, 0)
    variants = {
        "no diagonal": intramax(no_diagonal, adj),
        "with point contacts": intramax(t, adj | point_contacts(index)),
    }
    rng = np.random.default_rng(SEED)
    off_diagonal = ~np.eye(n, dtype=bool)
    noisy = []
    for _ in range(N_NOISE):
        changed = t.copy()
        # only the commuter flows are changed, the non-commuters on the diagonal stay
        changed[off_diagonal] = t[off_diagonal] * rng.uniform(1 - NOISE, 1 + NOISE, off_diagonal.sum())
        noisy.append(intramax(changed, adj))
    out = [
        "Intramax regions, adjusted Rand index against the main result (regions.py)",
        f"flows changed at random by up to {NOISE:.0%}: {N_NOISE} runs, seed {SEED}",
        "",
        "regions | no diagonal | with point contacts | flows changed, min / median",
    ]
    for k in CUTS:
        variant_ari = [adjusted_rand_index(parts[k], cut_hierarchy(n, merges, k)) for merges in variants.values()]
        noisy_ari = [adjusted_rand_index(parts[k], cut_hierarchy(n, merges, k)) for merges in noisy]
        out.append(f"{k} | {variant_ari[0]:.2f} | {variant_ari[1]:.2f} | {min(noisy_ari):.2f} / {float(np.median(noisy_ari)):.2f}")
    return "\n".join(out)


def load_commuter_matrix():
    """Rows of the regional divisions, the commuter matrix and the neighbour pairs.

    Rows and columns of the matrix follow the rows of vbg_regional_divisions.csv;
    the diagonal holds those who work in their own municipality.
    """
    rows = list(csv.DictReader((paths.RAW / "vbg_regional_divisions.csv").open(encoding="utf-8"), delimiter=";"))
    codes = [row["gkz"] for row in rows]
    index = {code: position for position, code in enumerate(codes)}
    t = np.zeros((len(codes), len(codes)))
    for row in csv.DictReader((paths.DERIVED / "commuters_2024.csv").open(encoding="utf-8")):
        # flows abroad and to the rest of Austria are left out
        if row["to"] in index:
            t[index[row["from_gkz"]], index[row["to"]]] = int(row["count"])
    for row in csv.DictReader((paths.DERIVED / "commuters_2024_municipalities.csv").open(encoding="utf-8")):
        t[index[row["gkz"]], index[row["gkz"]]] = int(row["non_commuters"])
    adj = read_neighbour_pairs(index, "1")
    return rows, t, adj


def intramax(t: np.ndarray, adj: set, isolated: frozenset = frozenset()) -> list[tuple[int, int, float]]:
    """Return the merge sequence (kept, absorbed, objective). Cluster ids are row indices.

    Nodes in `isolated` have no neighbours, never merge and only enter the row and column totals.
    """
    t = t.copy()
    alive = set(range(len(t))) - set(isolated)
    neighbours = {node: set() for node in alive}
    neighbours.update({node: set() for node in isolated})
    for a, b in adj:
        neighbours[a].add(b)
        neighbours[b].add(a)
    merges = []
    while len(alive) > 1:
        origin_totals = t.sum(1)
        destination_totals = t.sum(0)
        best = None
        for i in alive:
            for j in neighbours[i]:
                if j <= i:
                    continue
                tie = t[i, j] / (origin_totals[i] * destination_totals[j]) + t[j, i] / (origin_totals[j] * destination_totals[i])
                if best is None or tie > best[2]:
                    best = (i, j, tie)
        if best is None:
            raise SystemExit("neighbour graph not connected")
        kept, absorbed, tie = best
        # the absorbed region's flows move to the kept region
        t[kept, :] += t[absorbed, :]
        t[:, kept] += t[:, absorbed]
        t[absorbed, :] = 0
        t[:, absorbed] = 0
        alive.remove(absorbed)
        neighbours[kept] |= neighbours.pop(absorbed)
        neighbours[kept] -= {kept, absorbed}
        for other in neighbours[kept]:
            neighbours[other].discard(absorbed)
            neighbours[other].add(kept)
        merges.append((kept, absorbed, tie))
    return merges


def cut_hierarchy(n: int, merges: list, k: int) -> list[int]:
    """Labels of n nodes after the first n - k merges; each label is the row index of the kept node."""
    parent = list(range(n))
    for kept, absorbed, _ in merges[: n - k]:
        parent[absorbed] = kept

    def root(node):
        while parent[node] != node:
            node = parent[node]
        return node

    return [root(node) for node in range(n)]


def write_steps(rows: list, merges: list) -> None:
    n = len(rows)
    with (paths.DERIVED / "intramax_steps.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["step", "regions_after", "stays", "absorbed", "objective"])
        for step, (kept, absorbed, tie) in enumerate(merges, 1):
            writer.writerow([step, n - step, rows[kept][COL_MUNICIPALITY], rows[absorbed][COL_MUNICIPALITY], f"{tie:.6g}"])


def write_regions(rows: list, parts: dict) -> None:
    """One row per municipality with the name of its region's kept municipality for each cut."""
    with (paths.DERIVED / "intramax_regions.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["gkz", "municipality"] + [f"k{k}" for k in CUTS])
        for position, row in enumerate(rows):
            region_names = [rows[parts[k][position]][COL_MUNICIPALITY] for k in CUTS]
            writer.writerow([row["gkz"], row[COL_MUNICIPALITY]] + region_names)


def print_comparison(rows: list, parts: dict) -> None:
    """Adjusted Rand index of each cut against the official groupings."""
    print("ARI       " + "  ".join(f"{COMPARE_NAME.get(column, column)[:14]:>14}" for column in COMPARE))
    for k in CUTS:
        values = [adjusted_rand_index(parts[k], [row[column] for row in rows]) for column in COMPARE]
        print(f"k={k:<3}    " + "  ".join(f"{value:>14.2f}" for value in values))


def print_members(rows: list, parts: dict) -> None:
    for k in LISTED_CUTS:
        groups = {}
        for position, row in enumerate(rows):
            head = rows[parts[k][position]][COL_MUNICIPALITY]
            groups.setdefault(head, []).append(row[COL_MUNICIPALITY])
        print(f"\nk={k}")
        for head, members in sorted(groups.items(), key=lambda item: -len(item[1])):
            print(f"  {head} ({len(members)}): {', '.join(members)}")


def main() -> None:
    rows, t, adj = load_commuter_matrix()
    n = len(rows)
    merges = intramax(t, adj)
    paths.DERIVED.mkdir(parents=True, exist_ok=True)
    write_steps(rows, merges)
    parts = {k: cut_hierarchy(n, merges, k) for k in CUTS}
    write_regions(rows, parts)
    text = robustness(rows, t, adj, parts)
    print(text)
    (paths.DERIVED / "regions_robustness.txt").write_text(text + "\n")
    print_comparison(rows, parts)
    print_members(rows, parts)


if __name__ == "__main__":
    sys.exit(main())
