"""Scenario: the Styrian fall in ordinary spending applied to Vorarlberg's merged units, 2024.

Takes the operating payments (MVAG 32) of the predecessors of each merged unit,
scales them up by population where files are missing, and applies the falls
estimated in styria_no2014.txt.

Reads the offenerhaushalt.at closing accounts 2024, data/raw/vbg_population_fag.csv,
data/derived/pareto_partitions.csv, data/derived/fag_units.csv and data/derived/styria_no2014.txt.
Writes data/derived/total_spending_2024.txt.
"""

import collections
import csv
import re
import sys

from mergers import base_amount
from mergers import personnel
from mergers import municipal_accounts_pdf
from mergers import paths

# Columns of the offenerhaushalt.at files offenerhaushalt_*_YYYY_ra_fhh_gemeinde.csv
COL_MVAG = "Mvag"  # MVAG code
COL_VALUE = "Wert"  # amount
MVAG_OPERATING_PAYMENTS = "32"
LABEL_STYRIA = "Styrian control, with 2014"
LABEL_COMBINED = "combined control group, year x size tercile, with 2014"
LABEL_STYRIA_NO_2014 = "Styrian control, without 2014"


def falls(block: str, label: str) -> tuple[float, float, float]:
    """Fall in spending as a positive share: (upper bound, point, lower bound) for one control group."""
    line = next(x for x in block.splitlines() if x.strip().startswith(label + ":"))
    match = re.search(r"\((-?[\d.]+)%, (-?[\d.]+)% to (-?[\d.]+)%\)", line)
    point, low, high = (float(v) for v in match.groups())
    # the file gives changes in percent; a fall is the negative change
    return -high / 100, -point / 100, -low / 100


def rates() -> tuple[dict, float]:
    """Falls in ordinary spending as shares (upper bound, point, lower bound), read from styria_no2014.txt."""
    text = (paths.DERIVED / "styria_no2014.txt").read_text()
    block = text.split("ordinary spending per inhabitant, log")[1].split("\n\n")[0]
    out = {"Styria": falls(block, LABEL_STYRIA), "combined": falls(block, LABEL_COMBINED)}
    return out, falls(block, LABEL_STYRIA_NO_2014)[1]


def operating(year: int = 2024) -> dict:
    """Operating payments (MVAG 32) by municipality code from the offenerhaushalt.at files.

    For 2024 the eight municipalities without a file come from their own closing accounts
    (municipal_accounts_pdf.py), as in savings_2024.accounts.
    """
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        total = 0.0
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_MVAG][:2] == MVAG_OPERATING_PAYMENTS:
                    total += personnel.parse_number(row[COL_VALUE])
        out[path.name.split("_")[1]] = total
    if year == municipal_accounts_pdf.YEAR:
        for code, cells in municipal_accounts_pdf.cash_table().items():
            if code not in out:
                out[code] = sum(amount for (_, group), amount in cells.items() if group == MVAG_OPERATING_PAYMENTS)
    return out


def main() -> None:
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    code_by_name = {name: code for code, name in names.items()}
    pop = base_amount.fag_population(2024)
    payments = operating()
    with_file = [code for code in payments if code in pop]
    all_96 = sum(payments[code] for code in with_file) * sum(pop.values()) / sum(pop[code] for code in with_file)
    fall_rates, no_2014 = rates()
    styria = fall_rates["Styria"]
    combined = fall_rates["combined"]
    mid = styria[1]
    lines = ["Scenario: the Styrian fall in ordinary spending applied to Vorarlberg, 2024 (total_spending_2024.py)",
             f"MVAG 32 operating payments: {len(with_file)} municipalities with a file or closing accounts, scaled up to 96: {all_96 / 1e6:,.0f} m", "",
             f"Partition | population merged | operating payments of the predecessors m (share with file) | Styria {styria[0]:.1%} / {mid:.1%} / {styria[2]:.1%} m | "
             f"combined control group {combined[0]:.1%} / {combined[2]:.1%} m | {mid:.1%} in % of all 96 | {mid:.1%} per merged inhabitant | without 2014 {no_2014:.1%} m"]
    units = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        units[row["partition"]].append(row)
    for cut, unit_rows in units.items():
        inhabitants = 0.0
        covered_inhabitants = 0.0
        covered_payments = 0.0
        for row in unit_rows:
            members = [code_by_name[member] for member in row["members"].split(";")]
            if len(members) < 2:
                continue
            for code in members:
                inhabitants += pop[code]
                if code in payments:
                    covered_inhabitants += pop[code]
                    covered_payments += payments[code]
        # predecessors with a file stand in for all, by population
        base = covered_payments * inhabitants / covered_inhabitants
        styria_falls = [base * rate / 1e6 for rate in styria]
        combined_falls = [base * combined[i] / 1e6 for i in (0, 2)]
        lines.append(f"{cut} | {inhabitants:,.0f} | {base / 1e6:,.1f} ({covered_inhabitants / inhabitants:.0%}) | "
                     f"{styria_falls[0]:.1f} / {styria_falls[1]:.1f} / {styria_falls[2]:.1f} | {combined_falls[0]:.1f} / {combined_falls[1]:.1f}"
                     f" | {base * mid / all_96:.2%} | {base * mid / inhabitants:,.0f} | {base * no_2014 / 1e6:.1f}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "total_spending_2024.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
