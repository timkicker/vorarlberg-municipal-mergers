"""Personnel cost of the Vorarlberg municipalities by size, 2020 and 2024.

Totals from the open data of the state of Vorarlberg (all 96), budget groups from the raw files of
offenerhaushalt.at (data/raw/offenerhaushalt/, not all municipalities).
Reads data/raw/vbg_financing_accounts.csv, data/raw/bevstand_2020.csv, data/raw/bevstand_2024.csv
and data/raw/offenerhaushalt/offenerhaushalt_*_2024_ra_fhh_gemeinde.csv.
Writes data/derived/personnel.txt.
"""

import collections
import csv
import sys

import numpy as np
from mergers.source_columns import COL_MUNICIPALITY_CURRENT, COL_POPULATION_JAN1
from mergers import paths

# upper bounds of the size classes, inhabitants
CUTS = (1000, 2000, 3500, 7500, 15000)
LABELS = ("under 1,000", "1,000 to 2,000", "2,000 to 3,500", "3,500 to 7,500", "7,500 to 15,000", "over 15,000")
# Columns of vbg_financing_accounts.csv (financing budget of the municipalities, open data of the state of Vorarlberg)
COL_ACCOUNTS_VALUE = "ra.berichtsjahr"  # value of the closed accounts in the reference year
COL_YEAR = "berichtsjahr"  # reference year
COL_LABEL = "bezeichnung"  # text of the MVAG line
COL_MUNICIPALITY = "gemeinde"  # municipality name
COL_MVAG = "mvag.code"  # MVAG code of the line
COL_STATE_MUNICIPALITY_CODE = "gkz"  # municipality code
LABEL_BALANCE = "Saldo"  # word in the label of a balance line
# MVAG lines read from the state file: operating payments, personnel, and its parts
MVAG_OPERATING = "32"
MVAG_PERSONNEL = "321"
MVAG_PERSONNEL_LINES = ("32", "321", "3211", "3212", "3213")
# Columns of the offenerhaushalt.at files offenerhaushalt_*_YYYY_ra_fhh_gemeinde.csv
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_VALUE = "Wert"  # amount
ACCOUNT_ELECTED_PAY = "721"  # pay of elected bodies
# core administration: sub-sections 000 to 034 and 091
CORE = {f"{i:03d}" for i in range(0, 35)} | {"091"}
SEED = 12345
N_BOOT = 2000


def parse_number(s: str) -> float:
    """Number from a source file; with a decimal comma the dots are thousands separators."""
    if "," in s:
        return float(s.replace(".", "").replace(",", "."))
    return float(s)


def population(year: int) -> dict:
    """Population on 1 January of the year by Vorarlberg municipality code."""
    inhabitants = collections.Counter()
    with open(paths.RAW / f"bevstand_{year}.csv") as f:
        for row in csv.DictReader(f, delimiter=";"):
            municipality_code = row[COL_MUNICIPALITY_CURRENT].split("-")[1]
            if municipality_code.startswith("8"):
                inhabitants[municipality_code] += int(row[COL_POPULATION_JAN1])
    return inhabitants


def state_accounts() -> tuple[dict, dict]:
    """(municipality code, year) -> {MVAG code: closed accounts value}, and municipality names by code."""
    accounts = collections.defaultdict(dict)
    names = {}
    with open(paths.RAW / "vbg_financing_accounts.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, delimiter=";"):
            if not row[COL_ACCOUNTS_VALUE] or row[COL_MVAG] not in MVAG_PERSONNEL_LINES:
                continue
            # line 32 appears a second time as a balance; only the payments are wanted
            if row[COL_MVAG] == MVAG_OPERATING and LABEL_BALANCE in row[COL_LABEL]:
                continue
            municipality_code = row[COL_STATE_MUNICIPALITY_CODE]
            accounts[(municipality_code, int(row[COL_YEAR]))][row[COL_MVAG]] = parse_number(row[COL_ACCOUNTS_VALUE])
            names[municipality_code] = row[COL_MUNICIPALITY]
    return accounts, names


def offenerhaushalt_personnel(year: int) -> dict:
    """Municipality code -> personnel sums from the offenerhaushalt.at file of the year.

    Keys: g0 to g9 personnel (accounts 5xx) per budget group, core, sum5 over all
    groups, k721 pay of elected bodies, core721 the same in the core administration.
    """
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        municipality_code = path.name.split("_")[1]
        sums = collections.defaultdict(float)
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                account = row[COL_ACCOUNT]
                subsection = row[COL_SUBSECTION]
                value = parse_number(row[COL_VALUE])
                if account.startswith("5"):
                    sums["sum5"] += value
                    sums[f"g{subsection[0]}"] += value
                    if subsection in CORE:
                        sums["core"] += value
                if account == ACCOUNT_ELECTED_PAY:
                    sums["k721"] += value
                    if subsection in CORE:
                        sums["core721"] += value
        out[municipality_code] = sums
    return out


def size_class_of(n: int) -> int:
    """Index of the size class of a municipality with n inhabitants."""
    return int(np.searchsorted(CUTS, n, side="right"))


def table(rows: list, fn, title: str) -> list:
    """rows: (municipality code, population, record). Sum per capita and median per class."""
    lines = [title, "  class | municipalities | total per inhabitant | median per inhabitant"]
    by_class = collections.defaultdict(list)
    for _code, inhabitants, record in rows:
        by_class[size_class_of(inhabitants)].append((inhabitants, fn(record)))
    for size_class in range(len(LABELS)):
        members = by_class.get(size_class, [])
        if not members:
            continue
        per_capita = sum(value for _, value in members) / sum(inhabitants for inhabitants, _ in members)
        median = float(np.median([value / inhabitants for inhabitants, value in members]))
        warning = "  (under 5, do not read the median)" if len(members) < 5 else ""
        lines.append(f"  {LABELS[size_class]:<16} | {len(members):>3} | {per_capita:>8,.0f} | {median:>8,.0f}" + warning)
    per_capita = sum(fn(record) for _, _, record in rows) / sum(inhabitants for _, inhabitants, _ in rows)
    lines.append(f"  {'all':<16} | {len(rows):>3} | {per_capita:>8,.0f} |")
    return lines


def slope(xs: np.ndarray, ys: np.ndarray, rng) -> tuple:
    """OLS slope of ys on xs with a 95 % percentile bootstrap interval."""
    X = np.column_stack([np.ones_like(xs), xs])  # design matrix with intercept
    estimate = np.linalg.lstsq(X, ys, rcond=None)[0][1]
    bootstrap_draws = []
    for _ in range(N_BOOT):
        sample = rng.integers(0, len(xs), len(xs))
        bootstrap_draws.append(np.linalg.lstsq(X[sample], ys[sample], rcond=None)[0][1])
    return estimate, np.percentile(bootstrap_draws, 2.5), np.percentile(bootstrap_draws, 97.5)


def personnel_total(record: dict) -> float:
    return record[MVAG_PERSONNEL]


def core_with_elected_pay(record: dict) -> float:
    return record["core"] + record["core721"]


def state_section(accounts, names, pop_2020, pop_2024, rows_2024, rows_2020) -> list:
    """Sections 1 and 2: personnel cost of all 96 municipalities from the state file."""
    lines = []
    totals = {}
    for year in range(2020, 2025):
        totals[year] = sum(accounts[(code, year)]["3211"] + accounts[(code, year)]["3212"] for code in names) / 1e6
    lines.append("state total MVAG 3211+3212, EUR m: " + ", ".join(f"{year} {value:.1f}" for year, value in totals.items()))
    lines.append(f"municipalities in the state OGD: {len(names)}\n")

    lines += table(rows_2024, personnel_total, "1. personnel cost total (MVAG 321) per inhabitant 2024, population 1.1.2024")
    share = collections.defaultdict(lambda: [0.0, 0.0])
    for _code, inhabitants, record in rows_2024:
        share[size_class_of(inhabitants)][0] += record[MVAG_PERSONNEL]
        share[size_class_of(inhabitants)][1] += record[MVAG_OPERATING]
    share_text = ", ".join(f"{LABELS[size_class]} {personnel / operating:.1%}"
                           for size_class, (personnel, operating) in sorted(share.items()))
    lines.append("  share of operating payments (MVAG 32): " + share_text)
    lines.append("")
    lines += table(rows_2020, personnel_total, "2. personnel cost total (MVAG 321) per inhabitant 2020, population 1.1.2020")
    sums_2020 = collections.defaultdict(lambda: [0.0, 0])
    sums_2024 = collections.defaultdict(lambda: [0.0, 0])
    for code in names:
        size_class = size_class_of(pop_2024[code])  # class of 2024 for both years, so the groups stay the same
        sums_2020[size_class][0] += accounts[(code, 2020)][MVAG_PERSONNEL]
        sums_2020[size_class][1] += pop_2020[code]
        sums_2024[size_class][0] += accounts[(code, 2024)][MVAG_PERSONNEL]
        sums_2024[size_class][1] += pop_2024[code]
    changes = []
    for size_class in sorted(sums_2024):
        per_capita_2024 = sums_2024[size_class][0] / sums_2024[size_class][1]
        per_capita_2020 = sums_2020[size_class][0] / sums_2020[size_class][1]
        changes.append(f"{LABELS[size_class]} {per_capita_2024 / per_capita_2020 - 1:+.1%}")
    lines.append("  change 2020 to 2024 per inhabitant, classes by 2024: " + ", ".join(changes))
    lines.append("")
    return lines


def consistency_section(files, accounts, names, pop_2024) -> list:
    """Section 4: do the offenerhaushalt files add up to the state totals."""
    lines = []
    deviations = []
    for code, sums in files.items():
        state_value = accounts[(code, 2024)]["3211"] + accounts[(code, 2024)]["3212"]
        if abs(sums["sum5"] - state_value) > 1:
            deviations.append(f"{code} {names[code]} file {sums['sum5']:,.2f} state {state_value:,.2f}")
    missing = sorted(set(names) - set(files))
    lines.append(f"3. consistency of offenerhaushalt 2024: {len(files)} files, deviation of accounts 5xx from MVAG 3211+3212 above 1 EUR: {len(deviations)}")
    lines += [f"  {deviation}" for deviation in deviations]
    lines.append("  missing: " + "; ".join(f"{code} {names[code]} ({pop_2024[code]:,} inhabitants)" for code in missing))
    covered = [(code, pop_2024[code], accounts[(code, 2024)]) for code in sorted(files)]
    lines += table(covered, personnel_total, "  personnel cost total per inhabitant 2024, only municipalities with a file (to compare with 1.)")
    lines.append("")
    return lines


def group_section(rows_files) -> list:
    """Section 3: personnel cost per budget group from the offenerhaushalt files."""
    lines = ["4. personnel cost (accounts 5xx) per budget group per inhabitant 2024, municipalities with a file"]
    for group in range(10):
        lines += table(rows_files, lambda record, group=group: record[f"g{group}"], f" group {group}")
    lines += table(rows_files, lambda record: record["core"], " core administration (sub-sections 000 to 034 and 091), accounts 5xx")
    lines += table(rows_files, lambda record: record["k721"], " account 721 pay of elected bodies, all sub-sections")
    lines += table(rows_files, core_with_elected_pay, " core administration with account 721")
    lines.append("")
    return lines


def slope_section(rows_2024, rows_files) -> list:
    """Section 5: elasticity of personnel cost per inhabitant on population."""
    lines = []
    rng = np.random.default_rng(SEED)
    x = np.log([inhabitants for _, inhabitants, _ in rows_2024])
    y = np.log([record[MVAG_PERSONNEL] / inhabitants for _, inhabitants, record in rows_2024])
    estimate, low, high = slope(x, y, rng)
    lines.append(f"5. slope of log personnel cost total per inhabitant on log population, 2024 (n {len(rows_2024)}): {estimate:+.3f}  95 % [{low:+.3f}, {high:+.3f}]")
    # the logarithm needs a positive amount
    kept = []
    for _, inhabitants, record in rows_files:
        if core_with_elected_pay(record) > 0:
            kept.append((inhabitants, core_with_elected_pay(record)))
    x = np.log([inhabitants for inhabitants, _ in kept])
    y = np.log([value / inhabitants for inhabitants, value in kept])
    estimate, low, high = slope(x, y, rng)
    lines.append(f"   slope core administration with account 721 (n {len(kept)}, dropped {len(rows_files) - len(kept)}): {estimate:+.3f}  95 % [{low:+.3f}, {high:+.3f}]")
    return lines


def main() -> None:
    accounts, names = state_accounts()
    pop_2020 = population(2020)
    pop_2024 = population(2024)
    rows_2024 = [(code, pop_2024[code], accounts[(code, 2024)]) for code in sorted(names)]
    rows_2020 = [(code, pop_2020[code], accounts[(code, 2020)]) for code in sorted(names)]
    lines = state_section(accounts, names, pop_2020, pop_2024, rows_2024, rows_2020)

    files = offenerhaushalt_personnel(2024)
    lines += consistency_section(files, accounts, names, pop_2024)
    rows_files = [(code, pop_2024[code], files[code]) for code in sorted(files)]
    lines += group_section(rows_files)
    lines += slope_section(rows_2024, rows_files)

    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "personnel.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
