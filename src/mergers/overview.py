"""Vorarlberg by size class: municipalities, inhabitants, net core administration per inhabitant.

Reads data/derived/administration_2016_2019.csv. Writes data/derived/overview.txt.
"""

import csv
import statistics
from mergers import paths

# lower bound (included), upper bound and label of each size class in inhabitants
CLASSES = [
    (0, 1000, "under 1,000"),
    (1000, 2000, "1,000 to 1,999"),
    (2000, 3500, "2,000 to 3,499"),
    (3500, 10000, "3,500 to 9,999"),
    (10000, 1e9, "from 10,000"),
]
VORARLBERG = "8"  # state number in the column state


def per_inhabitant(rows: list[dict]) -> float:
    """Net cost of all rows over their population."""
    return sum(float(row["net"]) for row in rows) / sum(float(row["population"]) for row in rows)


def median_per_inhabitant(rows: list[dict]) -> float:
    return statistics.median(float(row["net"]) / float(row["population"]) for row in rows)


def main() -> None:
    rows = [row for row in csv.DictReader(open(paths.DERIVED / "administration_2016_2019.csv")) if row["state"] == VORARLBERG]
    total = sum(float(row["population"]) for row in rows)
    out = [
        "Vorarlberg by size, mean 2016 to 2019 (overview.py)",
        f"municipalities {len(rows)}, population {total:,.0f}",
        "",
        "Class | municipalities | share of population | core administration net per inhabitant (total) | median per municipality | without complete data",
    ]
    for lower, upper, label in CLASSES:
        in_class = [row for row in rows if lower <= float(row["population"]) < upper]
        # costs only from municipalities with data for every year
        complete = [row for row in in_class if row["complete"] == "True"]
        inhabitants = sum(float(row["population"]) for row in in_class)
        out.append(
            f"{label} | {len(in_class)} | {inhabitants / total:.1%} | {per_inhabitant(complete):.0f}"
            f" | {median_per_inhabitant(complete):.0f} | {len(in_class) - len(complete)}"
        )
    complete = [row for row in rows if row["complete"] == "True"]
    out.append(f"all | {len(rows)} | 100% | {per_inhabitant(complete):.0f} | {median_per_inhabitant(complete):.0f} | {len(rows) - len(complete)}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "overview.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
