"""Water and sewage cooperations of 2016 (type W) against the merger cuts.

Reads from data/derived coop2016.json, pareto_partitions.csv
and fag_units.csv, and the population through fag.load_population.
Writes data/derived/water_bodies.txt.
"""

import collections
import csv
import json
import sys

from mergers import fag
from mergers import paths

# size classes in inhabitants, lower bound included
CLASSES = ((0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, float("inf")))
WATER_TYPE = "W"  # type code of water and sewage cooperations in the table of the 2016 study


def unit_of_member() -> dict:
    """Partition -> municipality name -> unit, from fag_units.csv."""
    units = collections.defaultdict(dict)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv", encoding="utf-8")):
        for member in row["members"].split(";"):
            units[row["partition"]][member] = row["unit"]
    return units


def main() -> None:
    records = json.loads((paths.DERIVED / "coop2016.json").read_text(encoding="utf-8"))
    coops = [record for record in records if record["type"] == WATER_TYPE]
    names = {row["municipality"]: row["gkz"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8"))}
    pop = fag.load_population()
    units = unit_of_member()
    lines = ["Water associations 2016 (type W) against the partitions (water_bodies.py)", ""]
    sizes = sorted(len(coop["members"]) for coop in coops)
    lines.append(f"cooperations {len(coops)}, members per cooperation median {sizes[len(sizes) // 2]}, range {min(sizes)} to {max(sizes)}")
    lines.append("")
    lines.append("Partition | units | cooperations entirely inside one unit | share")
    for partition, unit in units.items():
        missing = {member for coop in coops for member in coop["members"] if member not in unit}
        inside = sum(len({unit[member] for member in coop["members"] if member in unit}) == 1 for coop in coops)
        note = f" (not assigned: {', '.join(sorted(missing))})" if missing else ""
        lines.append(f"  {partition} | {len(set(unit.values()))} | {inside} | {inside / len(coops):.0%}{note}")
    lines.append("")
    in_any = {member for coop in coops for member in coop["members"]}
    lines.append("Municipalities in at least one W cooperation, by population 1.1.2024")
    for lower, upper in CLASSES:
        in_class = [name for name, code in names.items() if lower <= pop[code] < upper]
        members = sum(name in in_any for name in in_class)
        label = f"from {lower:,}" if upper == float("inf") else f"{lower:,} to under {upper:,}"
        lines.append(f"  {label} | {len(in_class)} | {members} | {members / len(in_class):.0%}")
    all_members = sum(name in in_any for name in names)
    lines.append(f"  all | {len(names)} | {all_members} | {all_members / len(names):.0%}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "water_bodies.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
