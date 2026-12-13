"""Fees and municipal taxes per municipality in Vorarlberg and what harmonising them inside a merged unit means.

A merged unit charges one rate; the sketch uses the unit's mean per inhabitant
and measures how far each predecessor's level moves.

Reads the offenerhaushalt.at closing accounts 2024, data/raw/vbg_population_fag.csv
and the units of tourism.units().
Writes data/derived/fees.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import base_amount
from mergers import personnel
from mergers import tourism
from mergers import paths

FEES = {"Water": "850", "Sewage": "851", "Waste": "852"}  # item -> budget sub-section
TAXES = {"Property tax B": "831", "Dog tax": "838", "Guest tax": "834", "Payroll tax": "833"}  # item -> account
ACCOUNT_FEES = "852"  # account of the fee receipts in the sub-section of the service
MVAG_REVENUE = "31"
MVAG_SPENDING = "32"
CHANGE_THRESHOLD = 0.10  # a change of 10 % or more counts as a rise or a fall
# columns of the closing account files of offenerhaushalt.at
COL_MVAG = "Mvag"  # MVAG code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_VALUE = "Wert"  # amount


def read(year: int = 2024) -> dict:
    """Municipality code -> receipts per item; for fees also "<item> in" and "<item> out" of the sub-section."""
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        values = collections.defaultdict(float)
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                mvag = row[COL_MVAG][:2]
                subsection = row[COL_SUBSECTION]
                account = row[COL_ACCOUNT]
                value = personnel.parse_number(row[COL_VALUE])
                for name, fee_subsection in FEES.items():
                    if subsection == fee_subsection:
                        if mvag == MVAG_REVENUE and account == ACCOUNT_FEES:
                            values[name] += value
                        if mvag == MVAG_REVENUE:
                            values[name + " in"] += value
                        elif mvag == MVAG_SPENDING:
                            values[name + " out"] += value
                if mvag == MVAG_REVENUE:
                    for name, tax_account in TAXES.items():
                        if account == tax_account:
                            values[name] += value
        out[path.name.split("_")[1]] = values
    return out


def municipality_section(receipts: dict, pop: dict, codes: list) -> tuple[list, dict]:
    """Section 1; also returns the set of municipalities with receipts per item."""
    lines = ["1. Per municipality, EUR per inhabitant: item | municipalities with receipts | without | median | 10th to 90th percentile | cost coverage median (31 over 32 of the sub-section)"]
    have = {}
    for name in list(FEES) + list(TAXES):
        with_receipts = [code for code in codes if receipts[code][name] > 0]
        have[name] = set(with_receipts)
        per_inhabitant = np.array([receipts[code][name] / pop[code] for code in with_receipts])
        coverage = ""
        if name in FEES:
            ratios = []
            for code in with_receipts:
                if receipts[code][name + " out"] > 0:
                    ratios.append(receipts[code][name + " in"] / receipts[code][name + " out"])
            coverage = f" | {np.median(ratios):.2f}"
        lines.append(f"  {name} | {len(with_receipts)} | {len(codes) - len(with_receipts)} | {np.median(per_inhabitant):.1f} | "
                     f"{np.percentile(per_inhabitant, 10):.1f} to {np.percentile(per_inhabitant, 90):.1f}{coverage}")
    lines.append("")
    return lines, have


def harmonising_line(cut: str, name: str, units: list, receipts: dict, pop: dict, have: set):
    """One table line for an item in a partition, or None if no unit has data for every member."""
    spans = []
    population = 0.0
    population_up = 0.0
    population_down = 0.0
    absolute_change = 0.0
    counted = 0
    for members in units:
        if not all(code in have for code in members):
            continue
        counted += 1
        per_inhabitant = {code: receipts[code][name] / pop[code] for code in members}
        spans.append(max(per_inhabitant.values()) / min(per_inhabitant.values()))
        unit_mean = sum(receipts[code][name] for code in members) / sum(pop[code] for code in members)
        for code in members:
            population += pop[code]
            change = unit_mean / per_inhabitant[code] - 1
            population_up += pop[code] * (change > CHANGE_THRESHOLD)
            population_down += pop[code] * (change < -CHANGE_THRESHOLD)
            absolute_change += pop[code] * abs(unit_mean - per_inhabitant[code])
    if not counted:
        return None
    return (f"  {cut} | {name} | {counted} | {np.median(spans):.2f} | {population_up / population:.0%} | "
            f"{population_down / population:.0%} | {absolute_change / population:.1f}")


def main() -> None:
    receipts = read()
    pop = base_amount.fag_population(2024)
    codes = [code for code in receipts if code in pop]
    lines = ["Fees and municipal levies 2024 per inhabitant (fees.py)", f"municipalities with a file: {len(codes)} of {len(pop)}", ""]
    section, have = municipality_section(receipts, pop, codes)
    lines += section
    units_by_cut = tourism.units()
    lines.append("2. Per partition, units of at least two municipalities, all predecessors with a file and receipts in the item")
    lines.append("Partition | item | units | range high/low, median | population share +10 % or more | population share -10 % or more | mean change EUR per inhabitant (absolute)")
    for cut, units in units_by_cut.items():
        for name in list(FEES) + list(TAXES):
            line = harmonising_line(cut, name, units, receipts, pop, have[name])
            if line is not None:
                lines.append(line)
        lines.append("")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "fees.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
