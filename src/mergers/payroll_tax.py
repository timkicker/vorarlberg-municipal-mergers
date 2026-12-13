"""How unevenly the payroll tax lies between the members of a merged unit.

For each merged unit, compares each member's payroll tax with the share it would
have by population and sums what lies above that share.
Data: BMF, sheet § 26 of the 2026 transfer, municipal accounts 2024
(data/raw/bmf_fag26_2026.xlsx), FAG population from data/raw/vbg_population_fag.csv,
units from data/derived/pareto_partitions.csv.
Writes data/derived/payroll_tax.txt.
"""

import collections
import csv
import statistics
import sys

from mergers import base_amount
import openpyxl
from mergers import paths

# Header cells of sheet § 26 in bmf_fag26_2026.xlsx of the BMF, checked before reading.
HEADER_ACCOUNTS = "Gemeindegebarung 2024"  # column group, municipal accounts 2024
HEADER_PAYROLL_TAX = "KommSt"  # column, payroll tax
FIRST_DATA_ROW = 7
COLUMN_PAYROLL_TAX = 20
MUNICIPALITIES = 96
CUTS = ("Threshold 2000", "Threshold 3500", "Threshold 5000", "official planning region")
TOP_UNITS = 5


def payroll_tax() -> dict:
    """Payroll tax 2024 in EUR by Vorarlberg municipality code."""
    sheet = openpyxl.load_workbook(paths.RAW / "bmf_fag26_2026.xlsx", read_only=True, data_only=True)["§26"]
    assert sheet.cell(4, 19).value == HEADER_ACCOUNTS and sheet.cell(5, 21).value == HEADER_PAYROLL_TAX
    taxes = {}
    for row in sheet.iter_rows(min_row=FIRST_DATA_ROW, values_only=True):
        if isinstance(row[0], int) and 80000 < row[0] < 90000:
            taxes[str(row[0])] = float(row[COLUMN_PAYROLL_TAX])
    return taxes


def unit_spread(members: list, tax: dict, pop: dict) -> dict:
    """Payroll tax of one unit and how much of it lies above the members' per capita shares."""
    unit_tax = sum(tax[code] for code in members)
    unit_population = sum(pop[code] for code in members)
    volume = 0.0
    above = 0
    above_population = 0.0
    for code in members:
        excess = tax[code] - pop[code] / unit_population * unit_tax
        if excess > 0:
            volume += excess
            above += 1
            above_population += pop[code]
    per_inhabitant = [tax[code] / pop[code] for code in members]
    if min(per_inhabitant) > 0:
        ratio = max(per_inhabitant) / min(per_inhabitant)
    else:
        ratio = float("inf")
    return {"tax": unit_tax, "population": unit_population, "volume": volume, "above": above,
            "above_population": above_population, "ratio": ratio}


def largest_volume_first(entry: tuple) -> float:
    return -entry[0]


def main() -> None:
    tax = payroll_tax()
    pop = base_amount.fag_population(2024)
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    name = {row["gkz"]: row["municipality"] for row in rows}
    assert len(tax) == MUNICIPALITIES and set(tax) == set(name) and set(name) <= set(pop)
    out = ["Payroll tax inside the merged units (payroll_tax.py)",
           "Source: BMF, sheet § 26 of the transfer 2026, municipal accounts 2024; population base_amount.fag_population(2024)",
           f"payroll tax of all municipalities {sum(tax.values()) / 1e6:,.1f} m EUR", "",
           "Partition | units | payroll tax in them m | volume above the per capita share m | share | median highest/lowest per inhabitant | municipalities above the per capita share | their share of population"]
    tops = {}
    for cut in CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        merged = [members for members in units.values() if len(members) > 1]
        volume = 0.0
        tax_total = 0.0
        ratios = []
        above = 0
        above_population = 0.0
        population = 0.0
        per_unit = []
        for members in merged:
            spread = unit_spread(members, tax, pop)
            above += spread["above"]
            above_population += spread["above_population"]
            volume += spread["volume"]
            tax_total += spread["tax"]
            population += spread["population"]
            ratios.append(spread["ratio"])
            per_unit.append((spread["volume"], members, spread["tax"]))
        median_ratio = statistics.median(ratios)
        out.append(f"  {cut} | {len(merged)} | {tax_total / 1e6:,.1f} | {volume / 1e6:,.2f} | {volume / tax_total:.1%} | "
                   f"{median_ratio:.2f} | {above} | {above_population / population:.1%}")
        tops[cut] = sorted(per_unit, key=largest_volume_first)[:TOP_UNITS]
    out += ["", "Five units with the largest volume (m EUR, share of the payroll tax of the unit, members with EUR per inhabitant)"]
    for cut in CUTS:
        out.append(f"  {cut}")
        for volume, members, unit_tax in tops[cut]:
            by_tax_per_inhabitant = sorted(members, key=lambda code: -tax[code] / pop[code])
            member_text = ", ".join(f"{name[code]} {tax[code] / pop[code]:,.0f}" for code in by_tax_per_inhabitant)
            out.append(f"    {volume / 1e6:,.2f} | {volume / unit_tax:.0%} | {member_text}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "payroll_tax.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
