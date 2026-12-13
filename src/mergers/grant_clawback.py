"""Upper bound for the claw-back of FAG gains through the residual item of the Vorarlberg strengthening funds.

A merged unit that gains tax shares under the FAG closes part of its gap and so
can lose strengthening funds through the residual item. The bound is the paid
share of the gain, at most the funds the predecessors received.

Reads the offenerhaushalt.at closing accounts 2024, data/raw/grants_by_municipality_29_01_017.csv,
data/raw/bevstand_2024.csv, data/derived/pareto_partitions.csv, data/derived/fag_units.csv
and data/derived/state_grants.txt.
Writes data/derived/residual_items.txt.
"""

import collections
import csv
import sys

from mergers import fag
from mergers import personnel
from mergers import state_grants
from mergers import paths

RATE = 0.75  # share of the gap paid, guideline on strengthening funds § 4 no. 9
# names in the table of question 29.01.017 that differ from the names in pareto_partitions.csv
ANSWER_NAMES = {"St. Anton i.M.": "St. Anton im Montafon"}
# columns of the closing account files of offenerhaushalt.at
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_VALUE = "Wert"  # amount
COL_ANSWER_MUNICIPALITY = "municipality"  # municipality name column in grants_by_municipality_29_01_017.csv
COL_ANSWER_GRANTS = "grants_{year}"  # grants from the federal fund (BZ-FAG) of one year, same file
# strengthening funds are booked in sub-section 940, account 861
SUBSECTION_STRENGTHENING = "940"
ACCOUNT_STRENGTHENING = "861"
MUNICIPALITIES = 96  # all municipalities of Vorarlberg
CUT_NAMES = ("Threshold 2000", "Threshold 3000", "Threshold 3500", "Threshold 5000",
             "official planning region", "official region", "official district")


def funds_from_closing_accounts(year: int) -> dict:
    """Municipality code -> strengthening funds in EUR from the offenerhaushalt.at files."""
    funds = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        municipality_code = path.name.split("_")[1]
        with open(path, encoding="utf-8-sig") as f:
            total = 0
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_SUBSECTION] == SUBSECTION_STRENGTHENING and row[COL_ACCOUNT] == ACCOUNT_STRENGTHENING:
                    total += personnel.parse_number(row[COL_VALUE])
            funds[municipality_code] = total
    return funds


def structural(year: int = 2024) -> tuple[dict, set, dict]:
    """Municipality code -> strengthening funds in EUR, the set of codes taken from the table of
    question 29.01.017 instead, and municipality names by code."""
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    funds = funds_from_closing_accounts(year)
    code_by_name = {name: code for code, name in names.items()}
    from_answer = set()
    # municipalities without a file: the table of the answer has all state grants, so this overstates
    with open(paths.RAW / "grants_by_municipality_29_01_017.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, delimiter=";"):
            answer_name = row[COL_ANSWER_MUNICIPALITY]
            code = code_by_name.get(ANSWER_NAMES.get(answer_name, answer_name))
            if code and code not in funds:
                funds[code] = float(row[COL_ANSWER_GRANTS.format(year=year)])
                from_answer.add(code)
    assert len(funds) == MUNICIPALITIES, len(funds)
    return funds, from_answer, names


def base_amount_lines() -> dict:
    """Change of the base amount per cut from state_grants.txt, m EUR."""
    out = {}
    for line in (paths.DERIVED / "state_grants.txt").read_text().splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 3 and cells[0] in CUT_NAMES:
            out[cells[0]] = cells[3]  # change of the base amount for the merged units
    return out


def clawback_row(cut, unit_rows, funds, code_by_name, pop, steps) -> str:
    """One table line: gains of the merged units of a partition and the bounds of the claw-back."""
    gain_total = 0.0
    funds_total = 0.0
    bound = 0.0
    beside_base_total = 0.0
    bound_beside_base = 0.0
    for row in unit_rows:
        if int(row["municipalities"]) < 2:
            continue
        gain = float(row["after_with_inflow_eur"]) - float(row["before_eur"])
        if gain <= 0:
            continue
        members = row["members"].split(";")
        predecessor_funds = sum(funds[code_by_name[member]] for member in members)
        gain_total += gain
        funds_total += predecessor_funds
        bound += min(RATE * gain, predecessor_funds)
        # funds beyond the base amounts the predecessors get under the state guideline (state_grants.py)
        base_amounts = sum(state_grants.base_amount(pop[code_by_name[member]]) for member in members)
        beside_base = max(0.0, predecessor_funds - base_amounts)
        beside_base_total += beside_base
        bound_beside_base += min(RATE * gain, beside_base)
    share = f"{bound / gain_total:.0%}" if gain_total else "n. a."
    share_beside_base = f"{bound_beside_base / gain_total:.0%}" if gain_total else "n. a."
    return (f"{cut} | {gain_total / 1e6:+.1f} | {funds_total / 1e6:.1f} | {bound / 1e6:.1f} | {share} | "
            f"{beside_base_total / 1e6:.1f} | {bound_beside_base / 1e6:.1f} | {share_beside_base} | {steps.get(cut, '?')}")


def main() -> None:
    funds, from_answer, names = structural()
    code_by_name = {name: code for code, name in names.items()}
    from_files = sum(value for code, value in funds.items() if code not in from_answer)
    lines = [f"Strengthening funds 2024: {len(funds) - len(from_answer)} municipalities from sub-section 940/account 861, "
             f"{len(from_answer)} from the table of question 29.01.017 (all state grants, too high): " + ", ".join(sorted(names[code] for code in from_answer)),
             f"sum of the 88 from offenerhaushalt {from_files / 1e6:.2f} m, "
             f"state total according to the annual accounts report of the state 29.85 m", ""]
    steps = base_amount_lines()
    pop = fag.load_population()
    lines.append("Partition | FAG gain merged | strengthening funds of the predecessors | upper bound claw-back | share of the gain | grants beside the base amount | upper bound beside the base amount | share | change of the base amount (state_grants.txt)")
    units = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        units[row["partition"]].append(row)
    for cut, unit_rows in units.items():
        lines.append(clawback_row(cut, unit_rows, funds, code_by_name, pop, steps))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "residual_items.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
