"""Transfers received by merged Styrian units, checking the KDZ 2026 account.

Reads data/raw/gemua_at_YEAR.csv and the inputs of styria_outcomes.py.
Writes data/derived/styria_transfers.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import styria
from mergers import styria_outcomes
from mergers.source_columns import COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_REVENUE, COL_SUBSECTION
from mergers import paths

# key -> (label, revenue sub-sections that are added up)
STATE_GRANTS = "grants"  # key of the state grants in TARGETS
TARGETS = {
    STATE_GRANTS: ("state grants (940)", ("940",)),
    "LAND": ("grants from the states (946, 947)", ("946", "947")),
    "A94": ("section 94 total (940 to 947)", tuple(str(i) for i in range(940, 948))),
}
# name -> (years of the panel, years after the reform)
RUNS = {
    "after 2016-19": (styria.PRE + styria.POST, set(styria.POST)),
    "early 2016-17": (styria.PRE + (2016, 2017), {2016, 2017}),
    "late 2018-19": (styria.PRE + (2018, 2019), {2018, 2019}),
}


def _empty_targets() -> dict:
    return {key: 0.0 for key in TARGETS}


def income() -> dict:
    """(municipality code, year) -> {target key: revenue}"""
    revenue = collections.defaultdict(_empty_targets)
    for year in styria.YEARS:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            sub_code = row[COL_SUBSECTION].removeprefix("VAUAB-")
            for key, (_label, sub_codes) in TARGETS.items():
                if sub_code in sub_codes:
                    revenue[(row[COL_MUNICIPALITY_CODE], year)][key] += float(row[COL_REVENUE])
    return revenue


def _amount(revenue: dict, key: str):
    """Function of (municipality code, year) that reads one target."""
    def read(code, year):
        return revenue[(code, year)][key]
    return read


def _summed_by_year(styrian: list, key: str) -> list[str]:
    """Per year the target summed over merged and over unchanged units, per inhabitant."""
    lines = ["  summed per inhabitant, year: merged / unchanged"]
    for year in styria.YEARS:
        row = []
        for treated in (True, False):
            group = [unit for unit in styrian if unit["treated"] == treated]
            row.append(sum(unit["accounts"][year][key] for unit in group) / sum(unit["accounts"][year][COL_INHABITANTS] for unit in group))
        lines.append(f"    {year}: {row[0]:7.1f} / {row[1]:7.1f}")
    return lines


def _weighted_state_grants(styrian: list, rng) -> list[str]:
    """State grants 2016-19 against the Styrian control, weighted by inhabitants 2014, and the loss of the
    merged units if the grants came from a wholly fixed pot. A sum over inhabitants needs the weighted gap."""
    periods, post = RUNS["after 2016-19"]
    unit_values = styria_outcomes.per_capita_values(styrian, styria_outcomes.account_field(STATE_GRANTS), False, False)
    result = styria_outcomes.estimate(styrian, unit_values, periods, post, False, rng, weighted=True, clustered=True)
    population = sum(unit["accounts"][styria.REF][COL_INHABITANTS] for unit in styrian)
    share = sum(unit["accounts"][styria.REF][COL_INHABITANTS] for unit in styrian if unit["treated"]) / population
    return [f"State grants (940) after 2016-19, {styria_outcomes.STYRIAN_CONTROL}, weighted by inhabitants 2014, wild bootstrap over political districts:",
            f"  {result['b']:+.1f}  95 % [{result['lo']:+.1f}, {result['hi']:+.1f}], districts {result['clusters']}",
            f"  population share of the merged units 2014 s = {share:.3f}; with a wholly fixed pot the merged units themselves lose {result['b'] * (1 - share):+.1f} EUR per inhabitant"]


def main() -> None:
    styrian, others = styria_outcomes.units()
    revenue = income()
    columns = {key: _amount(revenue, key) for key in TARGETS}
    styria_outcomes.attach_sums(styrian, others, styria_outcomes.predecessor_codes(), columns)
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    pair = {styria_outcomes.STYRIAN_CONTROL: styrian, styria_outcomes.COMBINED_CONTROL: all_units}
    rng = np.random.default_rng(styria.SEED)
    lines = [f"Transfers to Styrian units (styria_transfers.py), EUR per inhabitant; "
             f"Styria {len(styrian)} units ({sum(unit['treated'] for unit in styrian)} merged), other states {len(others)}", ""]
    for key, (label, _sub_codes) in TARGETS.items():
        lines.append(label)
        for run, (periods, post) in RUNS.items():
            for control, run_units in pair.items():
                unit_values = styria_outcomes.per_capita_values(run_units, styria_outcomes.account_field(key), False, False)
                result = styria_outcomes.estimate(run_units, unit_values, periods, post, control != styria_outcomes.STYRIAN_CONTROL, rng)
                lines.append(f"  {run}, {control} (n {result['n']}): {result['b']:+.1f}  95 % [{result['lo']:+.1f}, {result['hi']:+.1f}]")
        lines += _summed_by_year(styrian, key)
        lines.append("")
    lines += _weighted_state_grants(styrian, rng)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_transfers.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
