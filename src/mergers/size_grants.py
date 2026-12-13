"""Upper bounds for further Vorarlberg grants that depend on size or financial strength.

For the merged units that gain under the FAG, sums what their predecessors get
in childcare grants, in grants on building transfers (by the size bonus of § 9)
and in structural support for municipalities up to 5,000 inhabitants.

Reads the offenerhaushalt.at closing accounts 2023 and 2024, data/raw/bevstand_2024.csv,
the inputs of social_fund.strength_61, data/derived/pareto_partitions.csv,
data/derived/fag_units.csv and data/derived/residual_items.txt.
Writes data/derived/size_grants.txt.
"""

import collections
import csv
import sys

from mergers import fag
from mergers import personnel
from mergers import social_fund
from mergers import paths

BASE = 23  # § 9(1)(a), per cent
CAP = 50  # § 9(5), per cent
STRUCTURAL_SUPPORT = 3_000_000  # accountability report 2024, p. 94
SMALL_MUNICIPALITY = 5000  # structural support goes to municipalities up to this size
FILES_PER_YEAR = 88  # offenerhaushalt.at files for 2023 and for 2024
# Columns of the offenerhaushalt.at files offenerhaushalt_*_YYYY_ra_fhh_gemeinde.csv
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_ACCOUNT_TEXT = "Konto-Text"  # account text
COL_VALUE = "Wert"  # amount
TEXT_STATE_GRANT = "bedarf"  # part of the account text of state grants, lower case
CHILDCARE_SUBSECTION_PREFIX = "24"
ACCOUNT_STATE_GRANT = "861"
ACCOUNT_BUILDING = "301"
CUT_NAMES = ("Threshold 2000", "Threshold 3000", "Threshold 3500", "Threshold 5000",
             "official planning region", "official region", "official district")


def is_building_subsection(subsection: str) -> bool:
    """Sub-sections whose building transfers count: up to 029, 21, 36 to 38, 817 and 82."""
    return (subsection[:3] <= "029"
            or subsection[:2] == "21"
            or "36" <= subsection[:2] <= "38"
            or subsection[:3] == "817"
            or subsection[:2] == "82")


def size_bonus(n: int) -> int:
    """Percentage points by population, § 9(2)."""
    if n > 1500:
        return 0
    if n <= 600:
        return 10
    hundreds_above_600 = -(-(n - 600) // 100)  # rounded up
    return 10 - hundreds_above_600  # 601-700 -> 9, ..., 1401-1500 -> 1


def files(year: int) -> dict:
    """Municipality code -> (childcare grants, building transfers)."""
    out = {}
    for path in (paths.RAW / "offenerhaushalt").glob(f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"):
        childcare = 0.0
        building = 0.0
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                subsection = row[COL_SUBSECTION]
                account = row[COL_ACCOUNT]
                value = personnel.parse_number(row[COL_VALUE])
                # the account text is read last, only for rows of the right sub-section and account
                if (subsection.startswith(CHILDCARE_SUBSECTION_PREFIX)
                        and account == ACCOUNT_STATE_GRANT
                        and TEXT_STATE_GRANT in row[COL_ACCOUNT_TEXT].lower()):
                    childcare += value
                if account == ACCOUNT_BUILDING and is_building_subsection(subsection):
                    building += value
        out[path.name.split("_")[1]] = (childcare, building)
    return out


def residual_clawback() -> dict:
    """Upper bound of the claw-back through the residual item beside the base amount per partition, m EUR (residual_items.txt).

    The base amount is left out because the money balance already counts its loss.
    """
    clawback = {}
    for line in (paths.DERIVED / "residual_items.txt").read_text().splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 4 and cells[0] in CUT_NAMES:
            clawback[cells[0]] = float(cells[6])
    return clawback


def grant_share(municipality_code: str, pop: dict, weak: set) -> float:
    """Share of building transfers paid back as grant, § 9."""
    bonus = size_bonus(pop[municipality_code])
    share = bonus / (BASE + bonus)
    # below the mean financial strength, an extra share up to the cap
    if municipality_code in weak:
        share += (CAP - BASE - bonus) / CAP
    return min(1.0, share)


def partition_line(cut, unit_rows, code_by_name, pop, weak, files_2024, files_2023, small_population, clawback) -> str:
    gain_total = 0.0
    childcare = 0.0
    building = 0.0
    building_mean = 0.0
    structural = 0.0
    missing = 0
    for row in unit_rows:
        if int(row["municipalities"]) < 2:
            continue
        gain = float(row["after_with_inflow_eur"]) - float(row["before_eur"])
        if gain <= 0:
            continue
        gain_total += gain
        members = [code_by_name[member] for member in row["members"].split(";")]
        for code in members:
            if code not in files_2024:
                missing += 1
                continue
            share = grant_share(code, pop, weak)
            childcare += files_2024[code][0]
            building += share * files_2024[code][1]
            if code in files_2023:
                building_mean += share * ((files_2024[code][1] + files_2023[code][1]) / 2)
            else:
                building_mean += share * files_2024[code][1]  # 2024 alone where 2023 is missing
        # a unit above the limit loses the support of its small predecessors
        if int(row["pop"]) > SMALL_MUNICIPALITY:
            small_members = sum(pop[code] for code in members if pop[code] <= SMALL_MUNICIPALITY)
            structural += STRUCTURAL_SUPPORT * small_members / small_population
    total = childcare + building + structural
    return (f"{cut} | {gain_total / 1e6:+.1f} | {childcare / 1e6:.1f} | {building / 1e6:.1f} ({building_mean / 1e6:.1f}) | "
            f"{structural / 1e6:.1f} | {total / 1e6:.1f} | {total / gain_total:.0%} | "
            f"{total / 1e6 + clawback[cut]:.1f} | {(total + clawback[cut] * 1e6) / gain_total:.0%} | {missing}")


def main() -> None:
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    code_by_name = {name: code for code, name in names.items()}
    pop = fag.load_population()
    strength = social_fund.strength_61()
    mean_strength = sum(strength.values()) / sum(pop[code] for code in strength)
    weak = {code for code in strength if strength[code] / pop[code] < mean_strength}
    files_2024 = files(2024)
    files_2023 = files(2023)
    assert len(files_2024) == len(files_2023) == FILES_PER_YEAR
    small_population = sum(n for code, n in pop.items() if code in names and n <= SMALL_MUNICIPALITY)
    lines = [f"Files 2024: childcare {sum(v[0] for v in files_2024.values()) / 1e6:.2f} m, building (account 301) {sum(v[1] for v in files_2024.values()) / 1e6:.2f} m; "
             f"2023: {sum(v[0] for v in files_2023.values()) / 1e6:.2f} and {sum(v[1] for v in files_2023.values()) / 1e6:.2f} m",
             f"files only 2024: {len(set(files_2024) - set(files_2023))}, only 2023: {len(set(files_2023) - set(files_2024))}",
             f"municipalities below the mean financial strength per inhabitant ({mean_strength * 1e6:,.0f} EUR): {len(weak)} of {len(strength)}", ""]
    clawback = residual_clawback()
    lines.append("Partition | FAG gain | childcare | building 2024 (mean 23/24) | structural support | total | share | with claw-back via the residual item | share | members without file")
    units = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        units[row["partition"]].append(row)
    for cut, unit_rows in units.items():
        lines.append(partition_line(cut, unit_rows, code_by_name, pop, weak, files_2024, files_2023, small_population, clawback))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "size_grants.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
