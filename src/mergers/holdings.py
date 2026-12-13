"""Holdings in companies and guarantees of Vorarlberg municipalities, 2024, by size and per cut.

Reads data/raw/vbg_asset_accounts.csv, data/raw/vbg_population_fag.csv, data/raw/vbg_loans.csv
and data/derived/pareto_partitions.csv.
Writes data/derived/holdings.txt.
"""

import collections
import csv
import statistics
import sys

from mergers import debt
from mergers import fag
from mergers import paths

ACCOUNTS_YEAR = 2024  # year of the closing accounts read
CODES = {"104": "holdings", "1041": "affiliated", "1042": "associated", "1043": "other"}
MVAG_HOLDINGS = "104"
CLASSES = ((0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, float("inf")))
TOP_GUARANTEES = 10
TOP_GIVERS = 3
# columns of the municipal finance tables of data.vorarlberg.gv.at
COL_YEAR = "berichtsjahr"  # reference year
COL_POPULATION = "bevoelkerung"  # FAG population, vbg_population_fag.csv
COL_MVAG_CODE = "mvag.code"  # MVAG code, vbg_asset_accounts.csv
COL_END_VALUE = "endstand.rj"  # value at the end of the reference year, vbg_asset_accounts.csv
COL_LOANS_END = "darlehensendstand"  # outstanding loans at the end of the year, vbg_loans.csv
COL_GUARANTEES_END = "haftungsendstand"  # guarantees at the end of the year, vbg_loans.csv
COL_LEASING_END = "finanzierungsleasing.endstand"  # finance leasing at the end of the year, vbg_loans.csv


def quartiles(values):
    """First quartile, median and third quartile; a single value stands for all three."""
    values = sorted(values)
    if len(values) > 1:
        first, _, third = statistics.quantiles(values, n=4)
    else:
        first, third = values[0], values[0]
    return first, statistics.median(values), third


def read_holdings() -> dict:
    """(municipality code, MVAG code) -> holdings at the end of ACCOUNTS_YEAR."""
    holdings = collections.defaultdict(float)
    for row in csv.DictReader((paths.RAW / "vbg_asset_accounts.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_YEAR] == str(ACCOUNTS_YEAR) and row[COL_MVAG_CODE] in CODES:
            holdings[(row["gkz"], row[COL_MVAG_CODE])] += debt.parse_decimal(row[COL_END_VALUE])
    return holdings


def read_population() -> dict:
    population = {}
    for row in csv.DictReader((paths.RAW / "vbg_population_fag.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_YEAR] == str(ACCOUNTS_YEAR):
            population[row["gkz"]] = float(row[COL_POPULATION])
    return population


def read_loans() -> tuple[dict, dict, dict]:
    """Loans, guarantees and finance leasing at the end of ACCOUNTS_YEAR by municipality code."""
    loans = {}
    guarantees = {}
    leasing = {}
    for row in csv.DictReader((paths.RAW / "vbg_loans.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_YEAR] == str(ACCOUNTS_YEAR):
            loans[row["gkz"]] = debt.parse_decimal(row[COL_LOANS_END])
            guarantees[row["gkz"]] = debt.parse_decimal(row[COL_GUARANTEES_END])
            leasing[row["gkz"]] = debt.parse_decimal(row[COL_LEASING_END])
    return loans, guarantees, leasing


def class_label(low: float, high: float) -> str:
    if high == float("inf"):
        return f"from {low:,}"
    return f"{low:,} to under {high:,}"


def guarantee_shift(rows: list, population: dict, guarantees: dict, name: dict, total_guarantees: float) -> list:
    """Section 4: guarantees above a member's population share pass to the other members."""
    out = ["4. Guarantees that pass to other members per partition",
           "  Partition | shifted m | share | largest givers (m)"]
    for cut in fag.CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        moved = 0.0
        givers = []
        for members in units.values():
            unit_population = sum(population[code] for code in members)
            unit_guarantees = sum(guarantees.get(code, 0.0) for code in members)
            for code in members:
                excess = guarantees.get(code, 0.0) - population[code] / unit_population * unit_guarantees
                if excess > 0:
                    moved += excess
                    givers.append((excess, code))
        top = ", ".join(f"{name[code]} {excess / 1e6:.1f}" for excess, code in sorted(givers, reverse=True)[:TOP_GIVERS])
        out.append(f"  {cut} | {moved / 1e6:.1f} | {moved / total_guarantees:.0%} | {top}")
    return out


def main() -> None:
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    name = {row["gkz"]: row["municipality"] for row in rows}
    holdings = read_holdings()
    population = read_population()
    loans, guarantees, leasing = read_loans()
    codes = sorted(name)
    out = ["Holdings and guarantees of the municipalities (holdings.py)", ""]
    out.append(f"loans {ACCOUNTS_YEAR} missing for: {', '.join(name[code] for code in codes if code not in loans) or 'none'}")
    out.append("")
    out.append(f"1. Totals {ACCOUNTS_YEAR}, m EUR, and number of municipalities with a value above zero")
    for mvag, label in CODES.items():
        values = [holdings[(code, mvag)] for code in codes]
        out.append(f"  {mvag} {label} | {sum(values) / 1e6:,.1f} | {sum(x > 0 for x in values)}")
    total_loans = sum(loans.values())
    total_guarantees = sum(guarantees.values())
    total_leasing = sum(leasing.values())
    out.append(f"  loans | {total_loans / 1e6:,.1f} | {sum(loans[code] > 0 for code in loans)}")
    out.append(f"  guarantees | {total_guarantees / 1e6:,.1f} | {sum(guarantees[code] > 0 for code in guarantees)}")
    out.append(f"  finance leasing | {total_leasing / 1e6:,.1f} | {sum(leasing[code] > 0 for code in leasing)}")
    out.append(f"  guarantees in % of loans: {total_guarantees / total_loans:.1%}")
    out.append("")
    out.append("2. Per inhabitant by size (quartile 1 / median / quartile 3)")
    out.append("  Class | municipalities | holdings | guarantees")
    for low, high in CLASSES:
        members = [code for code in codes if low <= population[code] < high]
        holdings_quartiles = quartiles([holdings[(code, MVAG_HOLDINGS)] / population[code] for code in members])
        guarantee_quartiles = quartiles([guarantees.get(code, 0.0) / population[code] for code in members])
        cells = " | ".join(f"{first:,.0f} / {median:,.0f} / {third:,.0f}"
                           for first, median, third in (holdings_quartiles, guarantee_quartiles))
        out.append(f"  {class_label(low, high)} | {len(members)} | " + cells)
    out.append("")
    out.append("3. Highest guarantees per inhabitant")
    out.append("  Municipality | guarantees per inhabitant | loans per inhabitant | holdings per inhabitant")
    by_guarantees = sorted(codes, key=lambda code: -guarantees.get(code, 0.0) / population[code])
    for code in by_guarantees[:TOP_GUARANTEES]:
        out.append(f"  {name[code]} | {guarantees.get(code, 0) / population[code]:,.0f} | {loans.get(code, 0) / population[code]:,.0f} | "
                   f"{holdings[(code, MVAG_HOLDINGS)] / population[code]:,.0f}")
    out.append("")
    out += guarantee_shift(rows, population, guarantees, name, total_guarantees)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "holdings.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
