"""CSV for the share figure: the saving per partition as a share of what the municipalities spend.

Reads data/derived/local_heads.txt (net saving in % of payments, cautious end with local heads at the
dearest rate, generous end without) and data/derived/savings_2024_office_top.txt (generous end with
the office at the top of its range). Writes data/derived/figures/share.csv.
"""

import csv
import re
import sys

from mergers import paths

# row name in both result files, top row of the figure first
ROWS = (
    "Threshold 2000",
    "Threshold 3500",
    "Threshold 5000",
    "official planning region",
    "official region",
    "official district",
)


def percents(cell: str) -> list[float]:
    """The percentages in a table cell, in the order they appear."""
    return [float(number) for number in re.findall(r"(\d+\.\d+)%", cell)]


def rows(name: str, header: str) -> dict[str, list[str]]:
    """Cells of each partition row in the table that follows the given header line."""
    found = {}
    inside = False
    for line in (paths.DERIVED / name).read_text().splitlines():
        if line.startswith(header):
            inside = True
            continue
        cells = [cell.strip() for cell in line.split("|")]
        if inside and cells[0] in ROWS:
            found[cells[0]] = cells
        elif inside and found and not line.strip():
            break
    return found


def main() -> None:
    net = rows("local_heads.txt", "Partition | net saving m")
    top = rows("savings_2024_office_top.txt", "Partition | E24 upper m")
    out = paths.DERIVED / "figures" / "share.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["y", "low", "high", "top"])
        for position, key in enumerate(ROWS):
            low, high = percents(net[key][3])
            (office_top,) = percents(top[key][2])
            writer.writerow([len(ROWS) - 1 - position, low, high, office_top])
    print(out.read_text())


if __name__ == "__main__":
    sys.exit(main())
