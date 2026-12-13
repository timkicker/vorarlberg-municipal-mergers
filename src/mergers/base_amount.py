"""Upper bound for the base amount per inhabitant of the Vorarlberg strengthening funds.

The residual item pays RATE of the gap between A times the population and the
fiscal strength (§ 6). The base amount A is not published; this script finds
the largest A that the grants of 2024 allow, checks it against 2022, and
estimates how much residual item merged units would lose with their FAG gain.

Reads the offenerhaushalt.at closing accounts 2020, 2022 and 2024, data/raw/vbg_population_fag.csv,
data/raw/hospital_contributions_2022_29_01_160.csv, data/derived/pareto_partitions.csv
and data/derived/fag_units.csv.
Writes data/derived/base_amount.txt.
"""

import collections
import csv
import sys

from mergers import grant_clawback
from mergers import personnel
from mergers import paths

RATE = 0.75  # share of the gap paid, guideline on strengthening funds § 4 no. 9
STATE_TOTAL_2024 = 29_849_676  # state total 2024, statement of accounts 2024 (state parliament enclosure 79/2025, p. 108)
NO_GRANT_2022 = ("Bürs", "Götzis", "Höchst", "Lustenau", "Wolfurt")
HOSPITAL_2022 = paths.RAW / "hospital_contributions_2022_29_01_160.csv"
# columns of the closing account files of offenerhaushalt.at
COL_MVAG = "Mvag"  # MVAG code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_ACCOUNT_TEXT = "Konto-Text"  # account label
COL_VALUE = "Wert"  # amount
CASINO = "spielbank"  # word in the account label of casino levies
# columns of vbg_population_fag.csv of data.vorarlberg.gv.at
COL_POPULATION = "bevoelkerung"  # FAG population
COL_YEAR = "berichtsjahr"  # reference year
# columns of hospital_contributions_2022_29_01_160.csv (answer to state parliament question 29.01.160)
COL_HOSPITAL_MUNICIPALITY = "municipality"  # municipality name
COL_HOSPITAL_2022 = "closing_accounts_2022"  # hospital contribution, closing accounts 2022

# MVAG groups of the operating budget that the fiscal strength is rebuilt from
MVAG_OPERATING = ("31", "32")
# (sub-section, account) pairs of the fiscal strength (§ 6)
SUBSECTION_TAXES = "920"
ACCOUNTS_TAXES = ("830", "831", "833")
ADDED_PAIRS = (("925", "859"), ("941", "860"), ("411", "861"), ("560", "861"))
SUBTRACTED_PAIRS = (("930", "751"), ("411", "751"))
HOSPITAL_PAIR = ("560", "751")  # hospital contributions, subtracted as well
# strengthening funds are booked in sub-section 940, account 861
SUBSECTION_STRENGTHENING = "940"
ACCOUNT_STRENGTHENING = "861"
CONTROL_TOLERANCE = 0.05  # deviation from the answer to question 29.01.160 that is reported


def finance(year: int) -> tuple[dict, dict]:
    """Municipality code -> financial strength (§ 6) from the accounts of `year`; code -> hospital contributions."""
    fiscal_strength = {}
    hospital = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        municipality_code = path.name.split("_")[1]
        strength = 0.0
        hospital_total = 0.0
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_MVAG][:2] not in MVAG_OPERATING:
                    continue
                pair = (row[COL_SUBSECTION], row[COL_ACCOUNT])
                value = personnel.parse_number(row[COL_VALUE])
                if pair[0] == SUBSECTION_TAXES and pair[1] in ACCOUNTS_TAXES:
                    strength += value
                elif CASINO in row[COL_ACCOUNT_TEXT].lower():
                    strength += value
                elif pair in ADDED_PAIRS:
                    strength += value
                elif pair in SUBTRACTED_PAIRS:
                    strength -= value
                elif pair == HOSPITAL_PAIR:
                    strength -= value
                    hospital_total += value
        fiscal_strength[municipality_code] = strength
        hospital[municipality_code] = hospital_total
    return fiscal_strength, hospital


def fag_population(year: int) -> dict:
    """FAG population of the year by municipality code."""
    with open(paths.RAW / "vbg_population_fag.csv", encoding="utf-8-sig") as f:
        return {row["gkz"]: float(row[COL_POPULATION]) for row in csv.DictReader(f, delimiter=";")
                if int(row[COL_YEAR]) == year}


def structural_files(year: int) -> dict:
    """Municipality code -> strengthening funds of the year from the offenerhaushalt.at files."""
    funds = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        with open(path, encoding="utf-8-sig") as f:
            total = 0
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_SUBSECTION] == SUBSECTION_STRENGTHENING and row[COL_ACCOUNT] == ACCOUNT_STRENGTHENING:
                    total += personnel.parse_number(row[COL_VALUE])
            funds[path.name.split("_")[1]] = total
    return funds


def bound(rows: list, slack: int) -> tuple[float, list]:
    """Largest A with at most `slack` violations of S >= 0.75 * max(0, A*E - F).

    rows: (municipality code, grants S, fiscal strength F, population E).
    """
    # each municipality allows A <= (F + S / 0.75) / E
    caps = sorted(((strength + grants / RATE) / population, code) for code, grants, strength, population in rows)
    return caps[slack][0], caps[: slack + 3]


def rest(amount_per_inhabitant: float, fiscal_strength: float, population: float) -> float:
    """Residual item at the base amount A per inhabitant for a unit with fiscal strength F and population E."""
    return RATE * max(0.0, amount_per_inhabitant * population - fiscal_strength)


def hospital_control(hospital_2022: dict, names: dict) -> str:
    """Compare the rebuilt hospital contributions 2022 with the answer to question 29.01.160, question 18."""
    answer = {}
    with open(HOSPITAL_2022, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            answer[row[COL_HOSPITAL_MUNICIPALITY]] = float(row[COL_HOSPITAL_2022])
    deviations = []
    for code, value in hospital_2022.items():
        name = names[code]
        expected = answer.get(grant_clawback.ANSWER_NAMES.get(name, name)) or answer.get(name)
        if expected is None:
            deviations.append((name, None))
        elif abs(value - expected) > CONTROL_TOLERANCE * expected:
            deviations.append((name, (value - expected) / expected))
    listed = []
    for name, deviation in sorted(deviations, key=str):
        if deviation is not None:
            listed.append(f"{name} ({deviation:+.0%})")
        else:
            listed.append(f"{name} (no comparison)")
    return (f"Control: hospital contributions 2022 against question 29.01.160: {len(hospital_2022)} municipalities with a file, "
            f"more than 5 % off or without comparison {len(deviations)}: " + ", ".join(listed))


def cross_check_2022(code_by_name: dict) -> list:
    """Municipalities without grants in 2022 cap A_2022 at their fiscal strength per inhabitant."""
    strength_2020, _ = finance(2020)
    population_2022 = fag_population(2022)
    lines = ["Cross-check 2022 (fiscal strength 2020, population 31.10.2020), municipalities without grants according to the state:"]
    for name in NO_GRANT_2022:
        code = code_by_name[name]
        if code in strength_2020 and code in population_2022:
            lines.append(f"  {name}: fiscal strength per inhabitant {strength_2020[code] / population_2022[code]:,.0f}, so A_2022 at most this much")
        else:
            lines.append(f"  {name}: no file 2020")
    lines.append("")
    return lines


def partition_losses(units, code_by_name, strength_2022, population_2024, a_max) -> list:
    """Residual item lost by merged units at A_max and 0.9 A_max, per partition."""
    lines = ["Claw-back through the residual item per partition, only units of at least two municipalities with all data",
             "Partition | units with data / all | FAG gain of these units | loss at A_max | share | loss at 0.9 A_max | share"]
    for cut, unit_rows in units.items():
        merged_units = 0
        with_data = 0
        gain_total = 0.0
        loss_at_max = 0.0
        loss_at_lower = 0.0
        for row in unit_rows:
            if int(row["municipalities"]) < 2:
                continue
            merged_units += 1
            members = [code_by_name[member] for member in row["members"].split(";")]
            if not all(code in strength_2022 and code in population_2024 for code in members):
                continue
            with_data += 1
            gain = float(row["after_with_inflow_eur"]) - float(row["before_eur"])
            merged_strength = sum(strength_2022[code] for code in members)
            merged_population = sum(population_2024[code] for code in members)
            gain_total += gain
            for a, is_max in ((a_max, True), (0.9 * a_max, False)):
                before = sum(rest(a, strength_2022[code], population_2024[code]) for code in members)
                # the merged unit's fiscal strength includes its FAG gain
                loss = before - rest(a, merged_strength + gain, merged_population)
                if is_max:
                    loss_at_max += loss
                else:
                    loss_at_lower += loss
        share_max = f"{loss_at_max / gain_total:.0%}" if gain_total > 0 else "n. a."
        share_lower = f"{loss_at_lower / gain_total:.0%}" if gain_total > 0 else "n. a."
        lines.append(f"{cut} | {with_data} / {merged_units} | {gain_total / 1e6:+.2f} | {loss_at_max / 1e6:.2f} | {share_max} | "
                     f"{loss_at_lower / 1e6:.2f} | {share_lower}")
    return lines


def main() -> None:
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    code_by_name = {name: code for code, name in names.items()}
    grants_2024 = structural_files(2024)
    strength_2022, hospital_2022 = finance(2022)
    population_2024 = fag_population(2024)
    lines = ["Base amount of the strengthening funds, upper bound (base_amount.py)", ""]

    lines.append(hospital_control(hospital_2022, names))
    lines.append("")

    # grants of 2024 are computed from the fiscal strength of 2022
    rows = []
    for code in grants_2024:
        if code in strength_2022 and code in population_2024:
            rows.append((code, grants_2024[code], strength_2022[code], population_2024[code]))
    lines.append(f"municipalities with grants 2024, fiscal strength 2022 and population 31.10.2022: {len(rows)}")
    per_capita = sorted(strength / population for _code, _grants, strength, population in rows)
    lines.append(f"fiscal strength per inhabitant 2022 (rebuilt): median {per_capita[len(per_capita) // 2]:,.0f}, "
                 f"minimum {per_capita[0]:,.0f}, maximum {per_capita[-1]:,.0f} euro")
    a_strict, _ = bound(rows, 0)
    # a buffer of two municipalities that may break the bound
    a_max, binding = bound(rows, 2)
    lines.append(f"A_max without buffer {a_strict:,.0f} euro per inhabitant, with a buffer of two {a_max:,.0f} euro per inhabitant")
    lines.append("  binding municipalities (bound per municipality, grants 2024, fiscal strength per inhabitant):")
    row_by_code = {row[0]: row for row in rows}
    for cap, code in binding:
        _, grants, strength, population = row_by_code[code]
        lines.append(f"    {names[code]}: {cap:,.0f}; {grants:,.0f} euro; {strength / population:,.0f}")
    lines.append("")

    lines += cross_check_2022(code_by_name)

    for a in (a_max, 0.9 * a_max):
        below = [row for row in rows if row[3] * a > row[2]]
        residual = sum(rest(a, strength, population) for _code, _grants, strength, population in rows)
        lines.append(f"At A = {a:,.0f}: below need {len(below)} of {len(rows)}, residual item of these municipalities "
                     f"{residual / 1e6:.2f} m euro = {residual / STATE_TOTAL_2024:.0%} of the state total 2024; "
                     f"their grants 2024 {sum(row[1] for row in rows) / 1e6:.2f} m")
    lines.append("")

    units = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        units[row["partition"]].append(row)
    lines += partition_losses(units, code_by_name, strength_2022, population_2024, a_max)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "base_amount.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
