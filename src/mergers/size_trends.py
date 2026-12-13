"""Vorarlberg 2020 to 2024 by size class: core administration, personnel, material costs and transfers.

Core administration comes from the offenerhaushalt.at closing accounts (only
municipalities with a file in all five years), the other items from the state's
financing accounts (all municipalities).

Reads the offenerhaushalt.at closing accounts 2020 to 2024, data/raw/vbg_financing_accounts.csv
and data/raw/vbg_population_fag.csv.
Writes data/derived/size_trends.txt.
"""

import collections
import csv
import sys

from mergers import base_amount
from mergers import personnel
from mergers import paths

YEARS = (2020, 2021, 2022, 2023, 2024)
STATE_ITEMS = {"personnel (321)": "321", "material costs (322)": "322", "transfers to bodies of public law (3231)": "3231"}
# Columns of the offenerhaushalt.at files offenerhaushalt_*_YYYY_ra_fhh_gemeinde.csv
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_MVAG = "Mvag"  # MVAG code
COL_VALUE = "Wert"  # amount
# Columns of vbg_financing_accounts.csv (financing budget of the municipalities, open data of the state of Vorarlberg)
COL_ACCOUNTS_VALUE = "ra.berichtsjahr"  # value of the closed accounts in the reference year
COL_YEAR = "berichtsjahr"  # reference year
COL_STATE_MVAG = "mvag.code"  # MVAG code
MVAG_REVENUE = "31"
MVAG_SPENDING = "32"


def core(year: int) -> dict:
    """Municipality code -> core administration gross and net of the operating budget."""
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        sums = collections.defaultdict(float)
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_SUBSECTION] in personnel.CORE:
                    mvag = row[COL_MVAG][:2]
                    if mvag in (MVAG_REVENUE, MVAG_SPENDING):
                        sums[mvag] += personnel.parse_number(row[COL_VALUE])
        out[path.name.split("_")[1]] = {"gross": sums[MVAG_SPENDING], "net": sums[MVAG_SPENDING] - sums[MVAG_REVENUE]}
    return out


def state_accounts() -> dict:
    """(municipality code, year) -> {MVAG code: value} for the STATE_ITEMS."""
    accounts = collections.defaultdict(dict)
    with open(paths.RAW / "vbg_financing_accounts.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, delimiter=";"):
            if row[COL_ACCOUNTS_VALUE] and row[COL_STATE_MVAG] in STATE_ITEMS.values():
                accounts[(row["gkz"], int(row[COL_YEAR]))][row[COL_STATE_MVAG]] = personnel.parse_number(row[COL_ACCOUNTS_VALUE])
    return accounts


def per_capita_by_year(members: list, value, pops: dict) -> dict:
    """Sum of value over the members divided by their population, per year."""
    return {year: sum(value(code, year) for code in members) / sum(pops[year][code] for code in members) for year in YEARS}


def trend_line(label: str, count: int, per_capita: dict) -> str:
    return (f"  {label:<16} | {count:>3} | {per_capita[2020]:>6,.0f} | {per_capita[2022]:>6,.0f} | {per_capita[2024]:>6,.0f} | "
            f"{per_capita[2024] / per_capita[2020] - 1:+.0%} | {per_capita[2024] / per_capita[2021] - 1:+.0%}")


def block(title, gs, val, pops, cls, lines):
    """Append a table of val per inhabitant by size class for the municipalities gs."""
    lines.append(title)
    lines.append("  class | municipalities | 2020 | 2022 | 2024 | growth 2020-24 | growth 2021-24 (EUR per inhabitant, sum of the class)")
    for size_class, label in enumerate(personnel.LABELS):
        members = [code for code in gs if cls[code] == size_class]
        if not members:
            continue
        lines.append(trend_line(label, len(members), per_capita_by_year(members, val, pops)))
    lines.append(trend_line("all", len(gs), per_capita_by_year(gs, val, pops)))
    lines.append("")


def main() -> None:
    pops = {year: base_amount.fag_population(year) for year in YEARS}
    # classes by the population of 2024 for all years, so the groups stay the same
    cls = {code: personnel.size_class_of(int(inhabitants)) for code, inhabitants in pops[2024].items()}
    core_by_year = {year: core(year) for year in YEARS}
    balanced = sorted(set.intersection(*[set(core_by_year[year]) for year in YEARS]) & set(pops[2024]))
    lines = ["Vorarlberg 2020 to 2024 by size (size_trends.py)", "",
             f"core administration: {len(balanced)} municipalities with a file in all five years", ""]
    for kind in ("gross", "net"):
        block(f"core administration {kind}, operating budget", balanced,
              lambda code, year, kind=kind: core_by_year[year][code][kind], pops, cls, lines)
    accounts = state_accounts()
    all_codes = sorted(pops[2024])
    for label, mvag in STATE_ITEMS.items():
        block(label + ", all municipalities", all_codes,
              lambda code, year, mvag=mvag: accounts[(code, year)].get(mvag, 0.0), pops, cls, lines)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "size_trends.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
