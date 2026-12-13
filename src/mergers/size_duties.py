"""Duties tied to a population threshold: proactive publication (IFG § 4, 5,000) and Court of Audit (B-VG Art. 127a, 10,000).

For each partition: how many units reach each threshold and what share of the population lives in them.

Reads data/derived/fag_units.csv and the population through fag.load_population.
Writes data/derived/size_duties.txt.
"""

import collections
import csv
import sys

from mergers import fag
from mergers import paths

LIMITS = (
    5000,  # IFG § 4, proactive publication
    10000,  # B-VG Art. 127a, Court of Audit
)
VORARLBERG_PREFIX = "8"  # municipality codes of Vorarlberg start with 8


def table_row(name: str, sizes: list, total: float) -> str:
    out = [name, str(len(sizes))]
    for limit in LIMITS:
        above = [size for size in sizes if size >= limit]
        out.append(f"{len(above)} | {sum(above) / total:.0%}")
    return " | ".join(out)


def main() -> None:
    population = fag.load_population()
    vorarlberg = {code: inhabitants for code, inhabitants in population.items() if code.startswith(VORARLBERG_PREFIX)}
    total = sum(vorarlberg.values())
    unit_sizes = collections.defaultdict(list)
    with open(paths.DERIVED / "fag_units.csv", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            unit_sizes[row["partition"]].append(int(row["pop"]))
    lines = ["Duties at population thresholds (size_duties.py)", ""]
    lines.append("partition | units | from 5,000 units | share of population | from 10,000 units | share of population")
    lines.append("  " + table_row("Status quo", list(vorarlberg.values()), total))
    for cut, sizes in unit_sizes.items():
        # a partition that does not cover the whole state would distort the shares
        if sum(sizes) != total:
            lines.append(f"  {cut}: population {sum(sizes):,} instead of {total:,}, left out")
            continue
        lines.append("  " + table_row(cut, sizes, total))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "size_duties.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
