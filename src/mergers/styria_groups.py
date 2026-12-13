"""Styrian mergers by budget group, tax shares, charges and the run-up years.

Reads data/raw/gemua_at_YEAR.csv and the inputs of styria_outcomes.py.
Writes data/derived/styria_groups.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import styria
from mergers import styria_outcomes
from mergers.source_columns import COL_DEBT, COL_EXTRAORDINARY_SPENDING, COL_FEES, COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_ORDINARY_SPENDING, COL_REVENUE, COL_SPENDING, COL_SUBSECTION, COL_TAX_SHARES
from mergers import paths

# the units of styria_outcomes also carry tax shares and fees; this holds for every module that imports this one
styria_outcomes.FIELDS = styria_outcomes.FIELDS + (COL_TAX_SHARES, COL_FEES)
GROUPS = tuple(str(i) for i in range(10))  # budget groups, the first digit of the sub-section
NAMES = {"0": "Representative bodies and general administration", "1": "Public order and safety",
         "2": "Education, upbringing, sport and science", "3": "Art, culture and religion",
         "4": "Social welfare and housing subsidies", "5": "Health", "6": "Road and water engineering, transport",
         "7": "Economic development", "8": "Services", "9": "Public finance"}
LARGE_UNIT = 10000  # inhabitants in 2016 above which a merged unit is listed
RUN_UP_PERIODS = {"base": (2010, 2011), "run-up": (2012, 2013, 2014), "after": styria.POST}


def _empty_groups() -> dict:
    return {group: [0.0, 0.0] for group in GROUPS}


def group_money() -> dict:
    """(municipality code, year) -> {group: [gross, net]}"""
    amounts = collections.defaultdict(_empty_groups)
    for year in styria.YEARS:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            sub_code = row[COL_SUBSECTION].removeprefix("VAUAB-")
            spending = float(row[COL_SPENDING])
            revenue = float(row[COL_REVENUE])
            gross_and_net = amounts[(row[COL_MUNICIPALITY_CODE], year)][sub_code[0]]
            gross_and_net[0] += spending
            gross_and_net[1] += spending - revenue
    return amounts


def attach_groups(styrian: list, others: list, money_by_group: dict) -> None:
    """Add gross ("G" + group) and net ("N" + group) spending per year to the accounts of the units.

    Before the reform a Styrian unit gets the sum over its predecessors.
    """
    predecessors = styria_outcomes.predecessor_codes()
    for unit in styrian:
        for year in styria.YEARS:
            codes = predecessors[unit["id"]] if year in styria.PRE else [unit["id"]]
            for group in GROUPS:
                unit["accounts"][year]["G" + group] = sum(money_by_group[(code, year)][group][0] for code in codes)
                unit["accounts"][year]["N" + group] = sum(money_by_group[(code, year)][group][1] for code in codes)
    for unit in others:
        for year in styria.YEARS:
            for group in GROUPS:
                unit["accounts"][year]["G" + group] = money_by_group[(unit["id"], year)][group][0]
                unit["accounts"][year]["N" + group] = money_by_group[(unit["id"], year)][group][1]


def _format_effect(name: str, result: dict, log: bool) -> str:
    if log:
        percent = f"  i.e. {np.expm1(result['b']):+.1%} ({np.expm1(result['lo']):+.1%} to {np.expm1(result['hi']):+.1%})"
    else:
        percent = " EUR"
    return f"  {name} (n {result['n']}, dropped {result['dropped']}): {result['b']:+.3f}  95 % [{result['lo']:+.3f}, {result['hi']:+.3f}]{percent}"


def run(us_pair: dict, fn, log: bool, rng, label: str) -> list[str]:
    """Effect on fn per inhabitant against each control group of us_pair (name -> units), one line each."""
    lines = [label]
    for name, units in us_pair.items():
        group_fe = name != styria_outcomes.STYRIAN_CONTROL
        result = styria_outcomes.estimate(units, styria_outcomes.per_capita_values(units, fn, log, False), styria.YEARS, set(styria.POST), group_fe, rng)
        lines.append(_format_effect(name, result, log))
    return lines


def _period_means(units: list, fn, log: bool) -> list:
    """Per unit the mean per inhabitant in each of RUN_UP_PERIODS, or None if a log is not defined."""
    unit_values = []
    for unit in units:
        per_capita = {}
        for period, years in RUN_UP_PERIODS.items():
            per_capita[period] = np.mean([fn(unit["accounts"][year]) / unit["accounts"][year][COL_INHABITANTS] for year in years])
        if log and any(value <= 0 for value in per_capita.values()):
            unit_values.append(None)
        else:
            unit_values.append({period: (np.log(value) if log else value) for period, value in per_capita.items()})
    return unit_values


def runup(us_pair: dict, fn, log: bool, rng, label: str) -> list[str]:
    """Gap of the run-up years and of the years after the reform against 2010-11, per control group."""
    lines = [label]
    for name, units in us_pair.items():
        unit_values = _period_means(units, fn, log)
        parts = []
        for period in ("run-up", "after"):
            # a two-period panel: base against the period
            pairs = [{"base": value["base"], period: value[period]} if value else None for value in unit_values]
            result = styria_outcomes.estimate(units, pairs, ("base", period), {period}, name != styria_outcomes.STYRIAN_CONTROL, rng)
            suffix = f" ({np.expm1(result['b']):+.1%})" if log else " EUR"
            parts.append(f"{period} {result['b']:+.3f} [{result['lo']:+.3f}, {result['hi']:+.3f}]{suffix}")
        lines.append(f"  {name}: " + "; ".join(parts))
    return lines


def main() -> None:
    styrian, others = styria_outcomes.units()
    attach_groups(styrian, others, group_money())
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    pair = {styria_outcomes.STYRIAN_CONTROL: styrian, styria_outcomes.COMBINED_CONTROL: all_units}
    rng = np.random.default_rng(styria.SEED)
    large = [unit for unit in styrian if unit["treated"] and unit["accounts"][2016][COL_INHABITANTS] > LARGE_UNIT]
    lines = [f"Styria {len(styrian)} units ({sum(unit['treated'] for unit in styrian)} merged), other states {len(others)}",
             f"merged units with more than 10,000 inhabitants in 2016: {len(large)} "
             f"({', '.join(sorted(unit['id'] for unit in large))})", ""]
    lines.append("A. Gross spending by budget group per inhabitant, log")
    for group in GROUPS:
        lines += run(pair, styria_outcomes.account_field("G" + group), True, rng, f" Group {group} {NAMES[group]}")
    lines.append("")
    lines.append("B. Net spending by budget group per inhabitant, EUR")
    for group in GROUPS:
        lines += run(pair, styria_outcomes.account_field("N" + group), False, rng, f" Group {group} {NAMES[group]}")
    lines.append("")
    lines.append("C. Revenue")
    lines += run(pair, styria_outcomes.account_field(COL_TAX_SHARES), True, rng, " tax shares per inhabitant, log")
    lines += run(pair, styria_outcomes.account_field(COL_FEES), True, rng, " fees per inhabitant, log")
    lines.append("")
    lines.append("D. Run-up, periods 2010-11, 2012-14, 2016-19, gap against 2010-11")
    lines += runup(pair, styria_outcomes.account_field(COL_ORDINARY_SPENDING), True, rng, " ordinary spending per inhabitant, log")
    lines += runup(pair, styria_outcomes.account_field(COL_EXTRAORDINARY_SPENDING), True, rng, " extraordinary spending per inhabitant, log")
    lines += runup(pair, styria_outcomes.account_field(COL_DEBT), False, rng, " debt per inhabitant, EUR")
    lines.append("")
    lines.append("E. Net spending of group 8 per inhabitant, EUR, weighted by inhabitants 2014, wild bootstrap over political districts")
    for name, units in pair.items():
        values = styria_outcomes.per_capita_values(units, styria_outcomes.account_field("N8"), False, False)
        result = styria_outcomes.estimate(units, values, styria.YEARS, set(styria.POST), name != styria_outcomes.STYRIAN_CONTROL, rng, weighted=True, clustered=True)
        lines.append(f"  {name}: {result['b']:+.1f}  95 % [{result['lo']:+.1f}, {result['hi']:+.1f}], districts {result['clusters']}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_groups.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
