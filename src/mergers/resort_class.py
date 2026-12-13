"""Resort classes of the Vorarlberg Tourism Act before and after a merger.

The class follows from overnight stays per inhabitant (§ 9 of the Tourism Act). A merged unit
gets the class of its combined stays and population; each predecessor is compared with its
class today.

Reads data/derived/pareto_partitions.csv, the overnight stays and units through the tourism
module and the population through base_amount.fag_population. Writes data/derived/resort_class.txt.
"""

import collections
import csv
import sys

from mergers import base_amount
from mergers import tourism
from mergers import paths

RANK = {"A": 3, "B": 2, "C": 1}
# § 9 of the Tourism Act: overnight stays per inhabitant from which a class applies
CLASS_A = 100
CLASS_B = 40
MANY_STAYS = 100000  # overnight stays, units and municipalities above are counted


def cls(nights: float, inhabitants: float) -> str:
    """Resort class from overnight stays and inhabitants."""
    per_inhabitant = nights / inhabitants
    if per_inhabitant >= CLASS_A:
        return "A"
    if per_inhabitant >= CLASS_B:
        return "B"
    return "C"


def partition_line(cut: str, units: list, population: dict, nights: dict, name: dict, now: dict, details: list) -> str:
    """Summary of one partition; units with a changed class are added to details."""
    falls = rises = same = 0
    inhabitants_falls = inhabitants_rises = inhabitants_same = 0.0
    out_of_a = 0
    inhabitants_out_of_a = 0.0
    inhabitants_a_or_b = 0.0
    inhabitants_a_or_b_changed = 0.0
    many_stays_units = 0
    many_stays_members = 0
    for codes in units:
        unit_inhabitants = sum(population[code] for code in codes)
        unit_nights = sum(nights.get(code, 0.0) for code in codes)
        unit_class = cls(unit_nights, unit_inhabitants)
        if unit_nights > MANY_STAYS:
            many_stays_units += 1
            many_stays_members += sum(nights.get(code, 0) > MANY_STAYS for code in codes)
        changes = []
        for code in codes:
            step = RANK[unit_class] - RANK[now[code]]
            if now[code] in "AB":
                inhabitants_a_or_b += population[code]
                inhabitants_a_or_b_changed += population[code] * (step != 0)
            if step < 0:
                falls += 1
                inhabitants_falls += population[code]
                changes.append(f"{name[code]} {now[code]}>{unit_class}")
            elif step > 0:
                rises += 1
                inhabitants_rises += population[code]
                changes.append(f"{name[code]} {now[code]}>{unit_class}")
            else:
                same += 1
                inhabitants_same += population[code]
            if now[code] == "A" and unit_class != "A":
                out_of_a += 1
                inhabitants_out_of_a += population[code]
        if changes:
            details.append(f"  {cut} | {unit_nights / unit_inhabitants:.0f} per inhabitant | " + ", ".join(changes))
    share = inhabitants_a_or_b_changed / inhabitants_a_or_b if inhabitants_a_or_b else float("nan")
    return (f"{cut} | {len(units)} | {falls}, {inhabitants_falls:,.0f} | {rises}, {inhabitants_rises:,.0f}"
            f" | {same}, {inhabitants_same:,.0f} | {out_of_a}, {inhabitants_out_of_a:,.0f} | {share:.0%}"
            f" | {many_stays_units} ({many_stays_members})")


def main() -> None:
    population = base_amount.fag_population(2024)
    with open(paths.DERIVED / "pareto_partitions.csv") as file:
        name = {row["gkz"]: row["municipality"] for row in csv.DictReader(file)}
    nights = tourism.overnight_stays([2024])
    now = {code: cls(nights.get(code, 0.0), population[code]) for code in population}
    class_counts = collections.Counter(now.values())
    many_stays_today = sum(nights.get(code, 0) > MANY_STAYS for code in population)
    lines = ["Resort classes under § 9 of the Tourism Act, overnight stays 2024, FAG population 2024 (resort_class.py)",
             f"municipalities today: A {class_counts['A']}, B {class_counts['B']}, C {class_counts['C']}; over 100,000 overnight stays: {many_stays_today}", "",
             "Partition | units | predecessor falls (municipalities, population) | rises | same | from A to B/C (municipalities, population) | share of population with a change among former A/B | units > 100,000 overnight stays (municipalities in them today > 100,000)"]
    details = []
    for cut, units in tourism.units().items():
        lines.append(partition_line(cut, units, population, nights, name, now, details))
    lines += ["", "Changes per unit (municipality, class before > after):"] + details
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "resort_class.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
