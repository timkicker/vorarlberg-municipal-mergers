"""Fiscal stress of the Vorarlberg municipalities 2020 to 2024 as frame for the savings.

Counts municipalities with a negative free cash margin, compares the growth of
tax shares with the growth of transfers to public law bodies, and sets the
savings E24 against those transfers.

Reads data/raw/vbg_financing_accounts.csv, data/raw/vbg_population_fag.csv
and data/derived/local_heads.txt.
Writes data/derived/fiscal_stress.txt.
"""

import collections
import csv
import sys

from mergers import balance
from mergers import local_heads
from mergers import personnel
from mergers import paths

YEARS = range(2020, 2025)
# columns of the municipal finance tables of data.vorarlberg.gv.at
COL_YEAR = "berichtsjahr"  # reference year
COL_POPULATION = "bevoelkerung"  # FAG population, vbg_population_fag.csv
COL_MVAG_CODE = "mvag.code"  # MVAG code, vbg_financing_accounts.csv
COL_MVAG_LEVEL = "mvag.ebene"  # MVAG level, vbg_financing_accounts.csv
COL_ACCOUNTS_VALUE = "ra.berichtsjahr"  # closing accounts of the reference year, vbg_financing_accounts.csv
# lines read from the financing accounts
BALANCE_1 = "SA1"  # balance 1, cash flow from operations; marked by the MVAG level
REPAYMENT = "361"
LEASING = "3615"  # part of the repayment
TAX_SHARES = "3112"
TRANSFERS = "3231"  # transfers to public law bodies
WANTED = (BALANCE_1, REPAYMENT, LEASING, TAX_SHARES, TRANSFERS)


def num(s: str) -> float:
    """Number with a decimal comma; empty cells count as zero."""
    if not s:
        return 0.0
    return float(s.replace(",", "."))


def load() -> dict:
    """(year, municipality code, line) -> closing accounts value."""
    values = collections.defaultdict(float)
    with open(paths.RAW / "vbg_financing_accounts.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            # the balance line carries an ordinary MVAG code, so it is recognised by its level
            if row[COL_MVAG_LEVEL] == BALANCE_1:
                line = BALANCE_1
            else:
                line = row[COL_MVAG_CODE]
            if line in WANTED:
                values[(int(row[COL_YEAR]), row["gkz"], line)] += num(row[COL_ACCOUNTS_VALUE])
    return values


def e24_range() -> dict:
    """Cautious end after local heads and generous end of E24 per partition, as in the paper."""
    return local_heads.net_saving()


def load_population() -> dict:
    """FAG population by (year, municipality code)."""
    population = {}
    with open(paths.RAW / "vbg_population_fag.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            population[(int(row[COL_YEAR]), row["gkz"])] = int(row[COL_POPULATION])
    return population


def cash_margin_section(values: dict, codes: list) -> tuple[list, dict]:
    """Section 1; also returns the free cash margin by year and municipality code."""
    lines = ["1. Free cash margin (balance 1 minus repayment 361) negative, number of municipalities",
             "  Year | municipalities | negative | negative without leasing (361 minus 3615)"]
    margins = {}
    for year in YEARS:
        with_data = [code for code in codes if (year, code, BALANCE_1) in values]
        margin = {}
        margin_without_leasing = {}
        for code in with_data:
            margin[code] = values[(year, code, BALANCE_1)] - values[(year, code, REPAYMENT)]
            margin_without_leasing[code] = margin[code] + values[(year, code, LEASING)]
        margins[year] = margin
        negative = sum(x < 0 for x in margin.values())
        negative_without_leasing = sum(x < 0 for x in margin_without_leasing.values())
        lines.append(f"  {year} | {len(with_data)} | {negative} | {negative_without_leasing}")
    lines.append("")
    return lines, margins


def totals_section(values: dict, codes: list, population: dict) -> tuple[list, dict]:
    """Section 2; also returns (tax shares, transfers) by year."""
    lines = ["2. Total of all municipalities, m euro and euro per inhabitant",
             "  Year | tax shares 3112 | transfers to public law bodies 3231 | 3231 per inhabitant | share 3231 of 3112"]
    totals = {}
    for year in YEARS:
        tax_shares = sum(values[(year, code, TAX_SHARES)] for code in codes)
        transfers = sum(values[(year, code, TRANSFERS)] for code in codes)
        inhabitants = sum(population.get((year, code), 0) for code in codes)
        totals[year] = (tax_shares, transfers)
        lines.append(f"  {year} | {tax_shares / 1e6:.1f} | {transfers / 1e6:.1f} | {transfers / inhabitants:.0f} | {transfers / tax_shares:.0%}")
    tax_2020, transfers_2020 = totals[2020]
    tax_2024, transfers_2024 = totals[2024]
    lines.append(f"  growth 2020 to 2024: tax shares {tax_2024 / tax_2020 - 1:+.0%} ({(tax_2024 - tax_2020) / 1e6:+.1f} m), "
                 f"transfers 3231 {transfers_2024 / transfers_2020 - 1:+.0%} ({(transfers_2024 - transfers_2020) / 1e6:+.1f} m)")
    lines.append("")
    return lines, totals


def savings_section(transfers_2020: float, transfers_2024: float) -> list:
    """Section 3: E24 against the transfers and their growth."""
    lines = ["3. Annual saving E24 per partition (local_heads.txt, cautious end after local heads to generous end) against transfers 3231 in 2024",
             "  Partition | saving m | share of transfers 2024 | share of the growth of transfers 2020 to 2024"]
    growth = transfers_2024 - transfers_2020
    for cut, (low, high) in e24_range().items():
        lines.append(f"  {balance.NAMES[cut]} | {low:.1f} to {high:.1f} | {low * 1e6 / transfers_2024:.1%} to {high * 1e6 / transfers_2024:.1%} | "
                     f"{low * 1e6 / growth:.0%} to {high * 1e6 / growth:.0%}")
    lines.append("")
    return lines


def size_class_section(margin_2024: dict, population: dict) -> list:
    """Section 4: negative cash margins 2024 by size class."""
    lines = ["4. Free cash margin 2024 negative by size class (FAG population, reporting year 2024)",
             "  Class | municipalities | negative | share | cash margin per inhabitant, median"]
    by_class = collections.defaultdict(list)
    for code in margin_2024:
        by_class[personnel.size_class_of(population[(2024, code)])].append(code)
    for size_class in sorted(by_class):
        members = by_class[size_class]
        negative = sum(margin_2024[code] < 0 for code in members)
        # upper median for even counts
        per_inhabitant = sorted(margin_2024[code] / population[(2024, code)] for code in members)
        median = per_inhabitant[len(members) // 2]
        lines.append(f"  {personnel.LABELS[size_class]} | {len(members)} | {negative} | {negative / len(members):.0%} | {median:.0f}")
    return lines


def main() -> None:
    values = load()
    population = load_population()
    codes = sorted({code for (year, code, _) in values if year == 2024})
    lines = [f"municipalities with data 2024: {len(codes)}", ""]
    section, margins = cash_margin_section(values, codes)
    lines += section
    section, totals = totals_section(values, codes, population)
    lines += section
    lines += savings_section(totals[2020][1], totals[2024][1])
    lines += size_class_section(margins[2024], population)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "fiscal_stress.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
