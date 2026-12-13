"""Savings per set of merged units at 2024 prices: elected bodies plus the rest of core administration.

Elected bodies (O): the cost of elected bodies is fitted on population with the curve of
organ_curve.py (elected_bodies.organ_savings); a merged unit saves the predecessors' fitted
cost minus its own, the range is the bootstrap range of the curve. Rest of core administration (V): at most V_SHARE of the predecessors'
net core administration without sub-section 000.

Reads the offenerhaushalt.at closing accounts 2024, data/raw/vbg_population_fag.csv,
data/derived/pareto_partitions.csv, data/derived/fag_units.csv,
data/derived/robustness.txt and data/derived/styria_control.txt.
Writes data/derived/savings_2024.txt and savings_2024_office_top.txt.
"""

import collections
import csv
import re
import sys

import numpy as np

from mergers import base_amount
from mergers import elected_bodies
from mergers import municipal_accounts_pdf
from mergers import pareto
from mergers import personnel
from mergers.costs import CORE
from mergers import paths

def _weighted_office_line() -> str:
    """Line of the Styrian control in part 6 of styria_control.txt (office, weighted by inhabitants)."""
    text = (paths.DERIVED / "styria_control.txt").read_text()
    block = text.split("6. Core administration net without 000")[1]
    return next(x for x in block.splitlines() if x.strip().startswith("Styrian control: log"))


# Styrian effect on core administration without 000, weighted by inhabitants because it is applied to
# the costs of all merged municipalities; upper bound of the saving
V_SHARE = 1 - np.exp(float(re.search(r"log ([-+][\d.]+)", _weighted_office_line()).group(1)))
# Columns of the offenerhaushalt.at files offenerhaushalt_*_YYYY_ra_fhh_gemeinde.csv
COL_MVAG = "Mvag"  # MVAG code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_VALUE = "Wert"  # amount
MVAG_REVENUE = "31"  # operating revenue
MVAG_SPENDING = "32"  # operating spending
MVAG_TOTAL = ("32", "34")  # payments counted as total spending
SUBSECTION_ELECTED = "000"  # elected bodies, counted in O and so left out of V


def office_top() -> float:
    """Share at the top of the 95 % range of the Styrian office effect, weighted (styria_control.txt)."""
    line = _weighted_office_line()
    # the lower bound of the log effect is the largest saving
    lower_bound = float(re.search(r"\[([-+][\d.]+),", line).group(1))
    return 1 - np.exp(lower_bound)


def cost_curve_estimates() -> dict[str, tuple[float, float]]:
    """Cost-curve estimate per partition in m EUR at prices of 2016-19 from robustness.txt, row df 4.

    The file gives the main factor; the cautious one is scaled from it with the factors of pareto.py.
    """
    lines = (paths.DERIVED / "robustness.txt").read_text(encoding="utf-8").splitlines()
    head = next(x for x in lines if "E m EUR:" in x)
    names = [cell.strip() for cell in head.split("E m EUR:")[1].split("|")]
    row = next(x for x in lines if x.strip().startswith("df 4 ") and "weighted" not in x)
    # "df 4" and six columns of thresholds and relative costs come first; the last header is not a partition
    first = 2 + 6
    values = [float(v) for v in row.split()[first:first + len(names) - 1]]
    return {name: (value, value * pareto.SCALE_LOW / pareto.SCALE_MAIN) for name, value in zip(names, values)}


def accounts(year: int = 2024, with_pdf: bool = True) -> tuple[dict, dict]:
    """Municipality code -> core administration without 000, net; code -> total payments (MVAG 32 and 34).

    For 2024 the eight municipalities without a file come from their own closing accounts
    (municipal_accounts_pdf.py), unless with_pdf is false.
    """
    core = {}
    total = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        core_net = 0.0
        payments = 0.0
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                mvag = row[COL_MVAG][:2]
                value = personnel.parse_number(row[COL_VALUE])
                if mvag in MVAG_TOTAL:
                    payments += value
                subsection = row[COL_SUBSECTION]
                if subsection in CORE and subsection != SUBSECTION_ELECTED:
                    if mvag == MVAG_SPENDING:
                        core_net += value
                    elif mvag == MVAG_REVENUE:
                        core_net -= value
        municipality_code = path.name.split("_")[1]
        core[municipality_code] = core_net
        total[municipality_code] = payments
    if with_pdf and year == municipal_accounts_pdf.YEAR:
        rest_of_core = [subsection for subsection in CORE if subsection != SUBSECTION_ELECTED]
        for municipality_code, cells in municipal_accounts_pdf.cash_table().items():
            if municipality_code in core:
                continue
            core[municipality_code] = municipal_accounts_pdf.net_operating(cells, rest_of_core)
            total[municipality_code] = sum(amount for (_, group), amount in cells.items() if group in MVAG_TOTAL)
    return core, total


def scaled_spending(total: dict, pop: dict) -> float:
    """Total payments of all 96 municipalities, scaled up by population from those with a file."""
    with_file = [code for code in total if code in pop]
    return sum(total[code] for code in with_file) * sum(pop.values()) / sum(pop[code] for code in with_file)


def partition_sums(unit_rows: list, code_by_name: dict, pop: dict, core: dict) -> dict:
    """Saving V on the rest of core administration of the merged units of one partition, in EUR.

    Keys: units and covered_units (with accounts for every predecessor), v_covered (V of the
    covered units) and v_all (V scaled up to all merged units by population).
    """
    merged_units = 0
    covered_units = 0
    v_covered = 0.0
    population_covered = 0.0
    population_merged = 0.0
    for row in unit_rows:
        members = [code_by_name[member] for member in row["members"].split(";")]
        if len(members) < 2:
            continue
        merged_units += 1
        inhabitants = [pop[code] for code in members]
        population_merged += sum(inhabitants)
        if all(code in core for code in members):
            covered_units += 1
            v_covered += V_SHARE * sum(core[code] for code in members)
            population_covered += sum(inhabitants)
    # units with files stand in for all merged units, by population
    v_all = v_covered / population_covered * population_merged if population_covered else float("nan")
    return {"units": merged_units, "covered_units": covered_units, "v_covered": v_covered, "v_all": v_all}


def main() -> None:
    curve = cost_curve_estimates()
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    code_by_name = {name: code for code, name in names.items()}
    pop = base_amount.fag_population(2024)
    organs = elected_bodies.organ_savings(elected_bodies.partition_populations(pop))

    core, total = accounts()
    with_file = [code for code in total if code in pop]
    # not every municipality has a file; total spending is scaled up to all 96 by population
    spending_96 = scaled_spending(total, pop)
    top_share = office_top()
    lines = ["Savings per partition, prices 2024: elected bodies (O) plus the rest of core administration (V) (savings_2024.py)",
             f"municipalities with a file 2024: {len(with_file)}; payments MVAG 32 and 34 of these municipalities {sum(total[code] for code in with_file) / 1e6:,.0f} m, "
             f"scaled up to 96 by population {spending_96 / 1e6:,.0f} m",
             f"V upper bound: {V_SHARE:.1%} of the rest of core administration of the predecessors, lower bound 0", "",
             f"Partition | units | O m (bootstrap range) | V covered m (units) | V scaled up m | E24 m | E24 in % of spending | cost curve, factor {pareto.SCALE_MAIN:.2f} / {pareto.SCALE_LOW:.2f}, prices 2016-19 | "
             "E24 m with O from one straight line in logs"]
    tops = ["", f"Upper end with the office at the top of its 95 % range ({top_share:.1%}, factor {top_share / V_SHARE:.2f})",
            "Partition | E24 upper m | in % of spending"]
    units = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        units[row["partition"]].append(row)
    for cut, unit_rows in units.items():
        sums = partition_sums(unit_rows, code_by_name, pop, core)
        v_all = sums["v_all"]
        organs_low = organs[cut].low
        organs_high = organs[cut].high
        log_log = organs[cut].log_log
        curve_estimate = curve.get(cut, (float("nan"), float("nan")))
        upper_with_top = organs_high + v_all * top_share / V_SHARE
        tops.append(f"{cut} | {upper_with_top / 1e6:.3f} | {upper_with_top / spending_96:.2%}")
        lines.append(f"{cut} | {sums['units']} | {organs_low / 1e6:.2f} to {organs_high / 1e6:.2f} | {sums['v_covered'] / 1e6:.2f} ({sums['covered_units']}) | {v_all / 1e6:.2f} | "
                     f"{organs_low / 1e6:.2f} to {(organs_high + v_all) / 1e6:.2f} | {organs_low / spending_96:.2%} to {(organs_high + v_all) / spending_96:.2%} | "
                     f"{curve_estimate[0]:.2f} / {curve_estimate[1]:.2f} | {log_log / 1e6:.2f} to {(log_log + v_all) / 1e6:.2f}")
    lines += ["", "Variant: only the 88 municipalities with an offenerhaushalt.at file, spending scaled up to 96 by population",
              "Partition | O m (bootstrap range) | V scaled up m | E24 m | E24 in % of spending"]
    organs_88 = elected_bodies.organ_savings(elected_bodies.partition_populations(pop), with_pdf=False)
    core_88, total_88 = accounts(with_pdf=False)
    spending_88_scaled = scaled_spending(total_88, pop)
    for cut, unit_rows in units.items():
        sums = partition_sums(unit_rows, code_by_name, pop, core_88)
        organs_low = organs_88[cut].low
        organs_high = organs_88[cut].high
        lines.append(f"{cut} | {organs_low / 1e6:.2f} to {organs_high / 1e6:.2f} | {sums['v_all'] / 1e6:.2f} | "
                     f"{organs_low / 1e6:.2f} to {(organs_high + sums['v_all']) / 1e6:.2f} | "
                     f"{organs_low / spending_88_scaled:.2%} to {(organs_high + sums['v_all']) / spending_88_scaled:.2%}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "savings_2024.txt").write_text(text + "\n")
    top = "\n".join(["Savings per partition with the office at the top of its range (savings_2024.py)"] + tops)
    print(top)
    (paths.DERIVED / "savings_2024_office_top.txt").write_text(top + "\n")


if __name__ == "__main__":
    sys.exit(main())
