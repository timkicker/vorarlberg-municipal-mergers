"""Members that the Swiss rejection pattern (Strebel 2019) marks as the likeliest to block a merger.

Such a member is large but holds less than half of the inhabitants of its merged unit.

Reads data/derived/pareto_partitions.csv and data/derived/fag_units.csv, and the population
through fag.load_population. Writes data/derived/veto_pattern.txt.
"""

import collections
import csv
import sys

from mergers import fag
from mergers import paths

LARGE = 2230  # 90th percentile of population of the Swiss municipalities in Strebel (2019)
SHARE = 0.5  # share of the unit's inhabitants below which a large member counts
LISTED = 3  # largest such members named per partition


def partition_line(cut: str, units: list[list[str]], population: dict, code: dict) -> str:
    merged_units = [unit for unit in units if len(unit) > 1]
    hits = []  # (inhabitants, name, share of the unit) of each large minority member
    small_members = 0
    units_with_hit = 0
    for unit in merged_units:
        unit_population = sum(population[code[member]] for member in unit)
        unit_hits = []
        for member in unit:
            inhabitants = population[code[member]]
            share = inhabitants / unit_population
            if inhabitants >= LARGE and share < SHARE:
                unit_hits.append((inhabitants, member, share))
        small_members += sum(population[code[member]] < LARGE for member in unit)
        units_with_hit += bool(unit_hits)
        hits += unit_hits
    largest = sorted(hits, reverse=True)[:LISTED]
    top = ", ".join(f"{member} {inhabitants:,} ({share:.0%})" for inhabitants, member, share in largest)
    share_of_units = units_with_hit / len(merged_units) if merged_units else 0.0
    hit_inhabitants = sum(inhabitants for inhabitants, _, _ in hits)
    return (f"  {cut} | {len(merged_units)} | {units_with_hit} | {share_of_units:.0%} | {len(hits)}"
            f" | {hit_inhabitants:,} | {small_members} | {top}")


def main() -> None:
    population = fag.load_population()
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        code = {row["municipality"]: row["gkz"] for row in csv.DictReader(file)}
    units_by_partition = collections.defaultdict(list)
    with open(paths.DERIVED / "fag_units.csv", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            units_by_partition[row["partition"]].append(row["members"].split(";"))
    lines = ["Members under the rejection pattern of Strebel 2019 (veto_pattern.py)", "",
             f"large: at least {LARGE:,} inhabitants, share of the unit under {SHARE:.0%}", "",
             "partition | units with merger | of which with such a member | share | such members | their inhabitants | members under 2.230 | largest"]
    for cut, units in units_by_partition.items():
        lines.append(partition_line(cut, units, population, code))
    lines.append("")
    large_count = sum(population[municipality_code] >= LARGE for municipality_code in code.values())
    lines.append(f"Vorarlberg municipalities with at least {LARGE:,} inhabitants: {large_count} of {len(code)}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "veto_pattern.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
