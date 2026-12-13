"""The threshold partitions checked against the population of 1 January 2024.

The partitions rest on the mean population of 2016 to 2019. For each threshold partition this
lists units that would fall below the threshold in 2024 and members of merged units that were
below it then and reach it alone in 2024.

Reads data/derived/pareto_partitions.csv, administration_2016_2019.csv and the population
through fag.load_population. Writes data/derived/population_2024.txt.
"""

import collections
import csv

from mergers import fag
from mergers import paths

THRESHOLDS = (2000, 3000, 3500, 5000)


def main() -> None:
    now = fag.load_population()
    with (paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8") as file:
        base = {row["gkz"]: float(row["population"]) for row in csv.DictReader(file) if row["population"]}
    with (paths.DERIVED / "pareto_partitions.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    lines = [
        "Threshold partitions against the population of 1.1.2024 (population_2024.py)",
        "",
        "Partition | units | units below the threshold in 2024 | members of merged units that reach it alone in 2024 (2016-2019 / 2024)",
    ]
    for threshold in THRESHOLDS:
        name = f"Threshold {threshold}"
        units = collections.defaultdict(list)
        for row in rows:
            units[row[name]].append(row)
        below = [unit for unit, members in units.items() if sum(now[m["gkz"]] for m in members) < threshold]
        alone = [f"{m['municipality']} {base[m['gkz']]:,.0f} / {now[m['gkz']]:,}"
                 for members in units.values() if len(members) > 1
                 for m in members if base[m["gkz"]] < threshold <= now[m["gkz"]]]
        lines.append(f"{name} | {len(units)} | {len(below)} | {', '.join(alone) or 'none'}")
    text = "\n".join(lines) + "\n"
    print(text)
    (paths.DERIVED / "population_2024.txt").write_text(text)


if __name__ == "__main__":
    main()
