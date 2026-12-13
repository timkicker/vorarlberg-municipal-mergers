"""Budget group 8 of the Styrian mergers by section.

Reads data/raw/gemua_at_YEAR.csv and the inputs of styria_outcomes.py.
Writes data/derived/styria_group8.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import styria
from mergers import styria_groups
from mergers import styria_outcomes
from mergers.source_columns import COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_REVENUE, COL_SPENDING, COL_SUBSECTION
from mergers import paths

# sections 80 to 89, with section 85 split into 850, 851, 852 and the rest
SPLIT_SECTIONS = ("850", "851", "852")
PARTS = [str(i) for i in range(80, 90) if i != 85] + list(SPLIT_SECTIONS) + ["85 rest"]


def part(sub_code: str) -> str | None:
    """The part of PARTS a sub-section belongs to, None outside budget group 8."""
    if sub_code[0] != "8":
        return None
    if sub_code[:2] == "85":
        return sub_code[:3] if sub_code[:3] in SPLIT_SECTIONS else "85 rest"
    return sub_code[:2]


def _empty_parts() -> dict:
    return {name: [0.0, 0.0] for name in PARTS}


def money8() -> dict:
    """(municipality code, year) -> {part: [spending, revenue]}"""
    amounts = collections.defaultdict(_empty_parts)
    for year in styria.YEARS:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            name = part(row[COL_SUBSECTION].removeprefix("VAUAB-"))
            if name:
                cell = amounts[(row[COL_MUNICIPALITY_CODE], year)][name]
                cell[0] += float(row[COL_SPENDING])
                cell[1] += float(row[COL_REVENUE])
    return amounts


def _amount(amounts: dict, name: str, index: int):
    """Function of (municipality code, year) that reads spending (index 0) or revenue (1) of one part."""
    def read(code, year):
        return amounts[(code, year)][name][index]
    return read


def main() -> None:
    styrian, others = styria_outcomes.units()
    amounts = money8()
    columns = {}
    for name in PARTS:
        columns["A" + name] = _amount(amounts, name, 0)
        columns["E" + name] = _amount(amounts, name, 1)
    styria_outcomes.attach_sums(styrian, others, styria_outcomes.predecessor_codes(), columns)
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    pair = {styria_outcomes.STYRIAN_CONTROL: styrian, styria_outcomes.COMBINED_CONTROL: all_units}
    rng = np.random.default_rng(styria.SEED)
    lines = ["Group 8 by section, Styria (styria_group8.py), EUR per inhabitant", ""]
    for name in PARTS:
        level = np.mean([unit["accounts"][year]["E" + name] / unit["accounts"][year][COL_INHABITANTS] for unit in styrian for year in styria_outcomes.BEFORE])
        lines.append(f"Section {name} (revenue 2010-13 on average {level:,.1f} EUR per inhabitant)")
        lines += styria_groups.run(pair, styria_outcomes.account_field("A" + name), False, rng, "  spending")
        lines += styria_groups.run(pair, styria_outcomes.account_field("E" + name), False, rng, "  revenue")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_group8.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
