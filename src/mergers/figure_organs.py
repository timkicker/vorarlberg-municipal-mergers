"""CSV files for the figure of the cost of elected bodies by size.

The curve is the piecewise log-log curve of organ_curve.py fitted to the closing accounts 2024 of
elected_bodies.py, given per inhabitant on a grid of populations. The band is the pointwise 5th to
95th percentile over the same bootstrap draws as the savings. The points are the municipalities.
A few are labelled by a fixed rule: the smallest, the largest, the highest and the lowest cost per
inhabitant, and the one whose removal changes the saving most (elected_bodies.txt part 4).

Reads the inputs of elected_bodies.py and data/derived/elected_bodies.txt.
Writes data/derived/figures/organ_curve.csv and data/derived/figures/organ_points.csv.
"""

import csv
import sys

import numpy as np

from mergers import elected_bodies
from mergers import organ_curve
from mergers import paths

GRID_FROM = 150
GRID_TO = 52000
GRID_POINTS = 120
NEAR = 1.25  # a label whose point lies within this factor of the curve goes above or below it


def most_influential() -> str:
    """Name of the municipality with the largest effect at the first threshold, from elected_bodies.txt part 4."""
    lines = (paths.DERIVED / "elected_bodies.txt").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("4. influence"))
    return lines[start + 2].split("|")[2].strip()


def main() -> None:
    codes, inhabitants, cost = elected_bodies.curve_data()
    names = {}
    sources = {}
    with open(paths.DERIVED / "elected_bodies_by_municipality.csv", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            names[row["gkz"]] = row["municipality"]
            sources[row["gkz"]] = row["source"]
    grid = np.geomspace(GRID_FROM, GRID_TO, GRID_POINTS)
    curve = organ_curve.fit(inhabitants, cost)
    rng = np.random.default_rng(organ_curve.SEED)
    count = len(inhabitants)
    draws = np.empty((organ_curve.DRAWS, len(grid)))
    for draw in range(organ_curve.DRAWS):
        sample = rng.integers(0, count, count)
        fitted = organ_curve.fit(inhabitants[sample], cost[sample])
        draws[draw] = [fitted(n) / n for n in grid]
    lower = np.percentile(draws, organ_curve.LOWER_PERCENTILE, axis=0)
    upper = np.percentile(draws, organ_curve.UPPER_PERCENTILE, axis=0)
    out = paths.DERIVED / "figures"
    out.mkdir(exist_ok=True)
    with open(out / "organ_curve.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["inhabitants", "per_inhabitant", "lower", "upper"])
        for n, low, high in zip(grid, lower, upper):
            writer.writerow([f"{n:.0f}", f"{curve(n) / n:.2f}", f"{low:.2f}", f"{high:.2f}"])

    per_inhabitant = cost / inhabitants
    labelled = {
        codes[int(np.argmin(inhabitants))], codes[int(np.argmax(inhabitants))],
        codes[int(np.argmax(per_inhabitant))], codes[int(np.argmin(per_inhabitant))],
    }
    influential = most_influential()
    labelled |= {code for code in codes if names[code] == influential}
    with open(out / "organ_points.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["inhabitants", "per_inhabitant", "label", "anchor", "shift", "from_pdf"])
        for code, n, value in zip(codes, inhabitants, per_inhabitant):
            label = names[code] if code in labelled else ""
            ratio = value * n / curve(n)
            # labels sit right of the point, and move clear of the band when the point is close to the curve
            near = 1 / NEAR < ratio < NEAR
            anchor = "west" if not near else ("north west" if ratio < 1 else "south west")
            shift = 0 if not near else (-8 if ratio < 1 else 8)  # points, vertical offset of the label
            writer.writerow([f"{n:.0f}", f"{value:.2f}", label, anchor, shift, int(sources[code] != "offenerhaushalt.at")])
    print(f"organ_curve.csv: {len(grid)} points; organ_points.csv: {len(codes)} municipalities, labelled "
          + ", ".join(sorted(names[code] for code in labelled)))


if __name__ == "__main__":
    sys.exit(main())
