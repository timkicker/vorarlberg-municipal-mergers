"""CSV for the money figure: who gains per partition, from data/derived/balance_2024_low.txt only (merged units with inflow).

For regions and districts the merged units come from the second table (freed base amounts shared by
population), as in the balance table of the paper, footnote a.

Writes data/derived/figures/money.csv.
"""

import csv
import re
import sys

from mergers import paths

# row name in balance_2024_low.txt and label of the partition in the figure
ROWS = (
    ("Threshold 2000", "Threshold 2,000"),
    ("Threshold 3500", "Threshold 3,500"),
    ("Threshold 5000", "Threshold 5,000"),
    ("Planning regions", "Planning regions"),
    ("Regions", "Regions"),
    ("Districts", "Districts"),
)
COLS = {"austria": 5, "vbg": 1, "merged": 3}  # column index in the table of balance_2024_low.txt
SHARED_BY_POPULATION = ("Regions", "Districts")  # partitions whose merged units come from the second table
SECOND_TABLE_MERGED = 2  # column of the merged units in the second table


def span(cell: str) -> tuple[float, float]:
    """Lowest and highest of the numbers in a table cell."""
    values = [float(number) for number in re.findall(r"[+-]?\d+\.\d+", cell)]
    return min(values), max(values)


def read_tables() -> tuple[dict, dict]:
    """Cells of each partition row in the first table and in the second table."""
    row_names = dict(ROWS)
    first = {}
    second = {}
    for line in (paths.DERIVED / "balance_2024_low.txt").read_text().splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] in row_names:
            # the first time a row name appears it belongs to the first table, the second time
            # to the second table (shared by population); later tables are other variants
            if cells[0] not in first:
                first[cells[0]] = cells
            elif cells[0] not in second:
                second[cells[0]] = cells
    return first, second


def main() -> None:
    table, by_pop = read_tables()
    for key in SHARED_BY_POPULATION:
        table[key][COLS["merged"]] = by_pop[key][SECOND_TABLE_MERGED]
    out = paths.DERIVED / "figures" / "money.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["y"] + [f"{column}_{end}" for column in COLS for end in ("lo", "hi", "mid")])
        for position, (key, _label) in enumerate(ROWS):
            row = [len(ROWS) - 1 - position]  # no label column: "2,000" would split under col sep=comma
            for column in COLS.values():
                low, high = span(table[key][column])
                row += [low, high, round((low + high) / 2, 2)]
            writer.writerow(row)
    print(out.read_text())


if __name__ == "__main__":
    sys.exit(main())
