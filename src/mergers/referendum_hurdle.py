"""How many municipalities each cut draws into a merger, against the ten-municipality hurdle of Art. 35 LV.

Reads data/derived/pareto_partitions.csv and data/derived/fag_units.csv, and the population
through fag.load_population. Writes data/derived/referendum_hurdle.txt.
"""

import collections
import csv
import sys

from mergers import fag
from mergers import paths


def main() -> None:
    population = fag.load_population()
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        code = {row["municipality"]: row["gkz"] for row in csv.DictReader(file)}
    units_by_partition = collections.defaultdict(list)
    with open(paths.DERIVED / "fag_units.csv", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            units_by_partition[row["partition"]].append(row["members"].split(";"))
    lines = ["Municipalities in mergers per partition (referendum_hurdle.py)", ""]
    lines.append("partition | units with more than one member | municipalities in them | inhabitants in them | municipalities that lose the seat | most municipalities losing the seat in one unit")
    for cut, units in units_by_partition.items():
        merged_units = [unit for unit in units if len(unit) > 1]
        members = [member for unit in merged_units for member in unit]
        # one member of each unit keeps the seat
        losing_seat = [len(unit) - 1 for unit in merged_units]
        inhabitants = sum(population[code[member]] for member in members)
        lines.append(f"  {cut} | {len(merged_units)} | {len(members)} | {inhabitants:,} | {sum(losing_seat)} | {max(losing_seat, default=0)}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "referendum_hurdle.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
