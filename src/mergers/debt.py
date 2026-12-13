"""Municipal debt: comparison of the states and shift of the debt burden per set of merged units.

A merged unit carries the debt of all its predecessors; measured against a
split by population, a predecessor with more than its share hands debt to the
others. The same is done for net assets. The last part gives the gap between the
highest and the lowest member per inhabitant inside each merged unit.

Reads data/raw/gemhh_at_2000_2019.csv, data/raw/vbg_population_fag.csv,
data/raw/vbg_loans.csv, data/raw/vbg_asset_accounts.csv and data/derived/pareto_partitions.csv.
Writes data/derived/debt.txt.
"""

import collections
import csv
import statistics
from typing import NamedTuple

from mergers import fag
from mergers.source_columns import COL_DEBT, COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_STATAT_YEAR
from mergers import paths

STATES = {"1": "Burgenland", "2": "Carinthia", "3": "Lower Austria", "4": "Upper Austria",
        "5": "Salzburg", "6": "Styria", "7": "Tyrol", "8": "Vorarlberg"}
STATES_YEARS = range(2010, 2020)
SHIFT_YEAR = 2024
# columns of the municipal finance tables of data.vorarlberg.gv.at
COL_YEAR = "berichtsjahr"  # reference year
COL_POPULATION = "bevoelkerung"  # FAG population, vbg_population_fag.csv
COL_LOANS_END = "darlehensendstand"  # outstanding loans at the end of the year, vbg_loans.csv
COL_LEASING_END = "finanzierungsleasing.endstand"  # finance leasing at the end of the year, vbg_loans.csv
COL_GUARANTEES_END = "haftungsendstand"  # guarantees at the end of the year, vbg_loans.csv
COL_MVAG_CODE = "mvag.code"  # MVAG code, vbg_asset_accounts.csv
COL_MVAG_LEVEL = "mvag.ebene"  # MVAG level, vbg_asset_accounts.csv
COL_END_VALUE = "endstand.rj"  # value at the end of the reference year, vbg_asset_accounts.csv
MVAG_NET_ASSETS = "12"
TOP_LEVEL = "0"
MISSING = ("", "NA")
TOP_GIVERS = 3
EXAMPLES = ("Lech", "Brand", "Warth", "Tschagguns")


def parse_decimal(x: str) -> float:
    """Number with a decimal comma; empty and NA count as zero."""
    if x in MISSING:
        return 0.0
    return float(x.replace(",", "."))


def states_section() -> list:
    """Debt per inhabitant by state, 2010 to 2019 (Statistics Austria, GemHH)."""
    debt = collections.Counter()
    pop = collections.Counter()
    for row in csv.DictReader((paths.RAW / "gemhh_at_2000_2019.csv").open(encoding="utf-8"), delimiter=";"):
        year = int(row[COL_STATAT_YEAR].removeprefix("A10-"))
        state = row[COL_MUNICIPALITY_CODE][0]
        if year >= 2010 and state in STATES:
            debt[(state, year)] += float(row[COL_DEBT])
            pop[(state, year)] += float(row[COL_INHABITANTS])
    out = ["Debt of the municipalities (debt.py)", "", "Debt per inhabitant without Vienna, GemHH, EUR",
           "State | " + " | ".join(str(year) for year in STATES_YEARS)]
    for state, name in STATES.items():
        out.append(name + " | " + " | ".join(f"{debt[(state, year)] / pop[(state, year)]:,.0f}" for year in STATES_YEARS))
    austria = {}
    for year in STATES_YEARS:
        austria[year] = sum(debt[(state, year)] for state in STATES) / sum(pop[(state, year)] for state in STATES)
    out.append("all without Vienna | " + " | ".join(f"{austria[year]:,.0f}" for year in STATES_YEARS))
    return out


def fag_population() -> dict:
    """FAG population by (municipality code, year)."""
    population = {}
    for row in csv.DictReader((paths.RAW / "vbg_population_fag.csv").open(encoding="utf-8"), delimiter=";"):
        population[(row["gkz"], int(row[COL_YEAR]))] = float(row[COL_POPULATION])
    return population


def loans() -> dict:
    """(municipality code, year) -> (loans, leasing plus guarantees) at the end of the year."""
    out = {}
    for row in csv.DictReader((paths.RAW / "vbg_loans.csv").open(encoding="utf-8"), delimiter=";"):
        out[(row["gkz"], int(row[COL_YEAR]))] = (parse_decimal(row[COL_LOANS_END]),
                                                 parse_decimal(row[COL_LEASING_END]) + parse_decimal(row[COL_GUARANTEES_END]))
    return out


def shift(units: dict, population: dict, value, year: int) -> tuple[float, list]:
    """Amount the predecessors with more than their population share hand to the others, and the givers."""
    moved = 0.0
    givers = []
    for members in units.values():
        unit_population = sum(population[(code, year)] for code in members)
        unit_value = sum(value(code) for code in members)
        for code in members:
            excess = value(code) - population[(code, year)] / unit_population * unit_value
            if excess > 0:
                moved += excess
                givers.append((excess, code))
    return moved, givers


def units_of(rows: list, cut: str) -> dict:
    units = collections.defaultdict(list)
    for row in rows:
        units[row[cut]].append(row["gkz"])
    return units


class Shift(NamedTuple):
    """Debt or assets handed on in the mergers of one partition."""

    moved: float  # EUR
    share: float  # of the total
    top_givers: list  # (excess, municipality code), largest first


def vorarlberg_loans_section(population: dict, loan_values: dict) -> list:
    """Loans per inhabitant in Vorarlberg for every year of the loans file."""
    years = sorted({year for _, year in loan_values})
    out = ["", "Vorarlberg, municipal finance statistics of the state, EUR per inhabitant (FAG population)",
           "Year | loans | loans, leasing and guarantees"]
    for year in years:
        codes = [code for code, loan_year in loan_values if loan_year == year]
        inhabitants = sum(population[(code, year)] for code in codes)
        out.append(f"{year} | {sum(loan_values[(code, year)][0] for code in codes) / inhabitants:,.0f} | "
                   f"{sum(sum(loan_values[(code, year)]) for code in codes) / inhabitants:,.0f}")
    return out


def burden_section(rows: list, population: dict, loan_values: dict) -> list:
    """Shift of the loans, and of loans with leasing and guarantees, per partition."""
    names = {row["gkz"]: row["municipality"] for row in rows}
    out = ["", f"Shift of the burden in a merger, as of {SHIFT_YEAR}, m EUR and share of all debt",
           "Partition | loans shifted | share | with leasing and guarantees | share | largest givers (m)"]

    # Viktorsberg is missing from 2022, so a missing entry counts as zero
    def loans_only(code):
        return loan_values.get((code, SHIFT_YEAR), (0.0, 0.0))[0]

    def loans_leasing_guarantees(code):
        return sum(loan_values.get((code, SHIFT_YEAR), (0.0, 0.0)))

    for cut in fag.CUTS:
        units = units_of(rows, cut)
        shifts = []
        for value in (loans_only, loans_leasing_guarantees):
            moved, givers = shift(units, population, value, SHIFT_YEAR)
            total = sum(value(row["gkz"]) for row in rows)
            shifts.append(Shift(moved, moved / total, sorted(givers, reverse=True)[:TOP_GIVERS]))
        loans_shift, with_guarantees = shifts
        top = ", ".join(f"{names[code]} {excess / 1e6:.1f}" for excess, code in loans_shift.top_givers)
        out.append(f"{cut} | {loans_shift.moved / 1e6:.1f} | {loans_shift.share:.0%} | "
                   f"{with_guarantees.moved / 1e6:.1f} | {with_guarantees.share:.0%} | {top}")
    return out


def net_assets_of(year: int) -> dict:
    """Municipality code -> net assets (MVAG 12) at the end of the year."""
    net_assets = {}
    for row in csv.DictReader((paths.RAW / "vbg_asset_accounts.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_YEAR] == str(year) and row[COL_MVAG_CODE] == MVAG_NET_ASSETS and row[COL_MVAG_LEVEL] == TOP_LEVEL:
            net_assets[row["gkz"]] = parse_decimal(row[COL_END_VALUE])
    return net_assets


def spread_section(rows: list, population: dict, loan_values: dict) -> list:
    """Gap between the highest and the lowest member per inhabitant inside each unit with a merger."""
    net_assets = net_assets_of(SHIFT_YEAR)
    codes = [row["gkz"] for row in rows]
    inhabitants = {code: population[(code, SHIFT_YEAR)] for code in codes}
    measures = {
        "loans": {code: loan_values.get((code, SHIFT_YEAR), (0.0, 0.0))[0] / inhabitants[code] for code in codes},
        "net assets": {code: net_assets.get(code, 0.0) / inhabitants[code] for code in codes},
    }
    state_mean = {name: sum(values[code] * inhabitants[code] for code in codes) / sum(inhabitants.values())
                  for name, values in measures.items()}
    out = ["", f"Spread inside the units with a merger, {SHIFT_YEAR}: highest minus lowest member, EUR per inhabitant",
           "Partition | measure | units | median gap | largest gap (highest and lowest member) | units with a gap above the state mean per inhabitant"]
    names = {row["gkz"]: row["municipality"] for row in rows}
    for cut in fag.CUTS:
        merged = [members for members in units_of(rows, cut).values() if len(members) > 1]
        for name, values in measures.items():
            gaps = sorted(max(values[code] for code in members) - min(values[code] for code in members) for members in merged)
            median = statistics.median(gaps)
            above = sum(1 for gap in gaps if gap > state_mean[name])
            widest = max(merged, key=lambda members: max(values[code] for code in members) - min(values[code] for code in members))
            pair = f"{names[max(widest, key=values.get)]} / {names[min(widest, key=values.get)]}"
            out.append(f"{cut} | {name} | {len(gaps)} | {median:,.0f} | {gaps[-1]:,.0f} ({pair}) | {above} (mean {state_mean[name]:,.0f})")
    return out


def net_assets_section(population: dict, loan_values: dict, rows: list) -> list:
    """Shift of net assets per partition, and loans and net assets per inhabitant for a few examples.

    population: FAG population by (code, year); loan_values: loans by (code, year).
    """
    net_assets = net_assets_of(SHIFT_YEAR)
    names = {row["gkz"]: row["municipality"] for row in rows}
    missing = [names[row["gkz"]] for row in rows if row["gkz"] not in net_assets]
    total = sum(net_assets.values())
    out = ["", f"Net assets (MVAG 12) {SHIFT_YEAR}: total {total / 1e6:,.0f} m EUR, missing: {', '.join(missing) or 'none'}",
           "Partition | net assets shifted m | share | largest givers (m)"]

    def assets(code):
        return net_assets.get(code, 0.0)

    for cut in fag.CUTS:
        moved, givers = shift(units_of(rows, cut), population, assets, SHIFT_YEAR)
        top = ", ".join(f"{names[code]} {excess / 1e6:.1f}" for excess, code in sorted(givers, reverse=True)[:TOP_GIVERS])
        out.append(f"{cut} | {moved / 1e6:.1f} | {moved / total:.0%} | {top}")
    all_population = sum(population[(row["gkz"], SHIFT_YEAR)] for row in rows)
    all_loans = sum(loan_values.get((row["gkz"], SHIFT_YEAR), (0, 0))[0] for row in rows)
    out += ["", "Municipality | loans per inhabitant | net assets per inhabitant",
            f"Vorarlberg | {all_loans / all_population:,.0f} | {total / all_population:,.0f}"]
    for name in EXAMPLES:
        code = next(row["gkz"] for row in rows if row["municipality"] == name)
        inhabitants = population[(code, SHIFT_YEAR)]
        loans_per_inhabitant = loan_values.get((code, SHIFT_YEAR), (0, 0))[0] / inhabitants
        out.append(f"{name} | {loans_per_inhabitant:,.0f} | {net_assets.get(code, 0) / inhabitants:,.0f}")
    return out


def main() -> None:
    out = states_section()
    population = fag_population()
    loan_values = loans()
    out += vorarlberg_loans_section(population, loan_values)
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    out += burden_section(rows, population, loan_values)
    out += net_assets_section(population, loan_values, rows)
    out += spread_section(rows, population, loan_values)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "debt.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
