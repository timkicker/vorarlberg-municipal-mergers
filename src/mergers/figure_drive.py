"""CSV for the drive figure: share of all inhabitants of Vorarlberg who would drive more than
15 minutes to the seat of their unit, per partition, with the computed and with doubled drive times.

Reads data/derived/seat_distance.txt. Writes data/derived/figures/drive.csv.
"""

import csv
import re
import sys

from mergers import paths

# row name in seat_distance.txt, top row of the figure first
ROWS = ("Threshold 2000", "Threshold 3500", "Threshold 5000", "Planning regions", "Regions", "Districts")
COLUMN = 6  # "inhabitants of Vorarlberg over 15 min"
SLOW_HEADER = "Slow variant"


def tables() -> tuple[dict, dict]:
    """Share over 15 minutes per partition, computed times and doubled times."""
    computed, slow = {}, {}
    target = computed
    for line in (paths.DERIVED / "seat_distance.txt").read_text().splitlines():
        if line.startswith(SLOW_HEADER):
            target = slow
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] in ROWS:
            target[cells[0]] = float(re.fullmatch(r"(\d+\.\d+)%", cells[COLUMN]).group(1))
    return computed, slow


def main() -> None:
    computed, slow = tables()
    out = paths.DERIVED / "figures" / "drive.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["y", "computed", "doubled"])
        for position, key in enumerate(ROWS):
            writer.writerow([len(ROWS) - 1 - position, computed[key], slow[key]])
    print(out.read_text())


if __name__ == "__main__":
    sys.exit(main())
