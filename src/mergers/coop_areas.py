"""Do the 2016 cooperations follow official regions more than commuter regions?

For each partition of Vorarlberg (official planning regions, official regions and the
commuter regions k19 and k8 from regions.py) the script measures how much of each
cooperation of the 2016 study lies inside one region, and compares that with null
partitions of the same region sizes.

Null partitions are drawn by random region growing: regions are grown one after another,
largest first, from a random seed next to the area already assigned, by adding random
frontier municipalities. A region is kept only if the unassigned rest can still be split
into the remaining sizes; otherwise it is redrawn. This is not a uniform sample over all
contiguous partitions, it is a reproducible random baseline with the same sizes and
contiguity.

Reads data/raw/vbg_regional_divisions.csv and from data/derived neighbours.csv,
intramax_regions.csv, coop2016.json and coop2016_members.csv.
Writes data/derived/coop_areas.txt.

Usage: python -m mergers.coop_areas [number of null partitions per partition]
"""

import collections
import csv
import itertools
import json
import random
import sys

import networkx as nx
import numpy as np
from mergers import paths

N_NULL = 1000  # null partitions per partition
N_BOOT = 2000  # bootstrap draws over the cooperations
SEED = 12345

# columns of vbg_regional_divisions.csv of data.vorarlberg.gv.at
COL_PLANNING_REGION = "planungsregion"  # planning region
COL_REGION = "region"  # region

# each official division is compared with the commuter division of the same number of regions
PAIRS = (("planning_region", "k19"), ("region", "k8"))

# type codes in the table of the 2016 study and words in record names that mark regional bodies
CIRCULAR_TYPES = {"Ü", "G"}
REGIONAL_PLANNING = "Regionalplanung"  # regional planning
REGIO = "Regio"  # name part of the regional associations

# cooperations with 90 or more members span nearly the whole state and say nothing about regions
MAX_MEMBERS = 90


def subset_sums_ok(comp_sizes: list[int], sizes: list[int]) -> bool:
    """Can components of the given sizes be filled exactly with the remaining region sizes?"""
    sizes = sorted(sizes, reverse=True)
    components = sorted(comp_sizes, reverse=True)
    if sum(components) != sum(sizes):
        return False

    def place(size_index: int, free_space: list[int]) -> bool:
        """Put region size_index into some component with room left, then the next one."""
        if size_index == len(sizes):
            return True
        tried = set()
        for component in range(len(free_space)):
            room = free_space[component]
            # two components with the same room left lead to the same search, try one of them
            if room >= sizes[size_index] and room not in tried:
                tried.add(room)
                free_space[component] -= sizes[size_index]
                if place(size_index + 1, free_space):
                    return True
                free_space[component] += sizes[size_index]
        return False

    return place(0, components)


def grow(graph, free: set, size: int, seed, rng: random.Random) -> set | None:
    """Grow one region of the given size from seed over free municipalities, None if it gets stuck."""
    region = {seed}
    frontier = set(graph[seed]) & free
    while len(region) < size and frontier:
        # sorted, so that the draw depends only on the seed of rng
        municipality = rng.choice(sorted(frontier))
        region.add(municipality)
        frontier = (frontier | set(graph[municipality])) & (free - region)
    if len(region) == size:
        return region
    return None


def random_partition(g: nx.Graph, sizes: list[int], rng: random.Random, tries: int = 50) -> dict:
    """Grow regions largest first. Seeds lie next to the area already assigned,
    so the rest stays in few pieces. A region that leaves an unsplittable rest
    is redrawn up to `tries` times before the whole partition starts over."""
    order = sorted(sizes, reverse=True)
    while True:
        free = set(g)
        label = {}
        complete = True
        for region_number, size in enumerate(order):
            remaining_sizes = order[region_number + 1 :]
            assigned_neighbours = {neighbour for municipality in label for neighbour in g[municipality]}
            seed_candidates = sorted(assigned_neighbours & free) or sorted(free)
            for _ in range(tries):
                region = grow(g, free, size, rng.choice(seed_candidates), rng)
                if region is None:
                    continue
                rest = g.subgraph(free - region)
                component_sizes = [len(component) for component in nx.connected_components(rest)]
                if subset_sums_ok(component_sizes, remaining_sizes):
                    break
            else:
                complete = False
                break
            free -= region
            for municipality in region:
                label[municipality] = region_number
        if complete:
            return label


def read_csv(path) -> list[dict]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def load_partitions(divisions: list[dict]) -> dict[str, dict]:
    """Official and commuter partitions, each as municipality code -> region."""
    intramax = {row["gkz"]: row for row in read_csv(paths.DERIVED / "intramax_regions.csv")}
    return {
        "planning_region": {row["gkz"]: row[COL_PLANNING_REGION] for row in divisions},
        "region": {row["gkz"]: row[COL_REGION] for row in divisions},
        "k19": {code: row["k19"] for code, row in intramax.items()},
        "k8": {code: row["k8"] for code, row in intramax.items()},
    }


def load_cooperations() -> tuple[dict, dict, list[str]]:
    """Records of the 2016 study, their members and the ids of the cooperations to test."""
    records = {str(record["id"]): record for record in json.loads((paths.DERIVED / "coop2016.json").read_text())}
    members = collections.defaultdict(set)
    for row in read_csv(paths.DERIVED / "coop2016_members.csv"):
        members[row["coop_id"]].add(row["gkz"])
    coop_ids = sorted(coop_id for coop_id, member_set in members.items() if 2 <= len(member_set) < MAX_MEMBERS)
    return records, members, coop_ids


def within_matrix(labels: list[dict], coop_ids: list[str], members: dict, codes: list[str], index: dict) -> np.ndarray:
    """records x partitions: weight of each cooperation inside regions."""
    # only equality of labels matters, hashing makes them comparable as numbers
    label_matrix = np.array([[hash(partition[code]) for code in codes] for partition in labels])
    out = np.zeros((len(coop_ids), len(labels)))
    for row_number, coop_id in enumerate(coop_ids):
        member_columns = [index[code] for code in sorted(members[coop_id])]
        first, second = np.array(list(itertools.combinations(member_columns, 2))).T
        same_region = label_matrix[:, first] == label_matrix[:, second]
        # each member pair weighs 1/(n-1), so a cooperation counts with weight n/2 in all
        out[row_number] = same_region.sum(1) / (len(member_columns) - 1)
    return out


def compare_run(matrices: dict, total: np.ndarray, keep: np.ndarray, boot: np.ndarray) -> list[str]:
    """Result lines for the cooperations selected by keep."""
    lines = []
    excess = {}
    for name, matrix in matrices.items():
        kept = matrix[keep]
        kept_total = total[keep]
        share = kept.sum(0) / kept_total.sum()
        # column 0 is the real partition, the rest are null partitions
        observed = share[0]
        null = share[1:]
        p_value = (np.sum(null >= observed) + 1) / (len(null) + 1)
        boot_counts = boot[:, keep]
        boot_share = (boot_counts @ kept) / (boot_counts @ kept_total)[:, None]
        excess[name] = boot_share[:, 0] - boot_share[:, 1:].mean(1)
        lines.append(
            f"  {name:15} S {observed:.3f}  null mean {null.mean():.3f}  null max {null.max():.3f}  E {observed - null.mean():+.3f}  p {p_value:.4f}"
        )
    for official, commuter in PAIRS:
        difference = excess[official] - excess[commuter]
        low, high = np.percentile(difference, [2.5, 97.5])
        if low > 0:
            verdict = "supported"
        elif high < 0:
            verdict = "rejected"
        else:
            verdict = "undecided"
        lines.append(f"  D {official} - {commuter}: {np.mean(difference):+.3f}  95 % [{low:+.3f}, {high:+.3f}]  {verdict}")
    return lines


def main() -> None:
    n_null = int(sys.argv[1]) if len(sys.argv) > 1 else N_NULL
    divisions = list(csv.DictReader((paths.RAW / "vbg_regional_divisions.csv").open(encoding="utf-8"), delimiter=";"))
    codes = [row["gkz"] for row in divisions]
    index = {code: position for position, code in enumerate(codes)}
    neighbour_pairs = [(row["gkz_a"], row["gkz_b"]) for row in read_csv(paths.DERIVED / "neighbours.csv") if row["neighbour"] == "1"]
    graph = nx.Graph(neighbour_pairs)
    records, members, coop_ids = load_cooperations()

    def is_regional_body(coop_id: str) -> bool:
        record = records[coop_id]
        return record["type"] in CIRCULAR_TYPES or REGIONAL_PLANNING in record["name"] or REGIO in record["name"]

    partitions = load_partitions(divisions)
    rng = random.Random(SEED)
    nulls = {}
    for name, partition in partitions.items():
        sizes = list(collections.Counter(partition.values()).values())
        nulls[name] = [random_partition(graph, sizes, rng) for _ in range(n_null)]
        print("null partitions", name, len(nulls[name]), file=sys.stderr)

    total = np.array([len(members[coop_id]) / 2 for coop_id in coop_ids])  # n(n-1)/2 pairs * 1/(n-1)
    matrices = {name: within_matrix([partitions[name]] + nulls[name], coop_ids, members, codes, index) for name in partitions}
    boot_rng = np.random.default_rng(SEED)
    boot = boot_rng.multinomial(len(coop_ids), np.full(len(coop_ids), 1 / len(coop_ids)), size=N_BOOT)

    runs = (
        ("all", np.ones(len(coop_ids), bool)),
        ("without Regios/Leader", np.array([not is_regional_body(coop_id) for coop_id in coop_ids])),
    )
    lines = []
    for run, keep in runs:
        lines.append(f"\nrun {run}: {keep.sum()} cooperations")
        lines.extend(compare_run(matrices, total, keep, boot))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "coop_areas.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
