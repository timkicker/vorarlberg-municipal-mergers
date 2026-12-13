"""Transfers to merged Styrian units 2020 to 2024 against 2010 to 2014.

Reads data/raw/offenerhaushalt_styria/ (offenerhaushalt.at, variant Statistics Austria),
data/raw/bevstand_YEAR.csv for 2020 to 2024 and the inputs of styria_transfers.py.
Writes data/derived/styria_transfers_2024.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import styria
from mergers import styria_outcomes
from mergers import styria_transfers
from mergers.source_columns import COL_INHABITANTS, COL_MUNICIPALITY_CURRENT, COL_POPULATION_JAN1
from mergers import paths

NEW = (2020, 2021, 2022, 2023, 2024)
OH = paths.RAW / "offenerhaushalt_styria"
# Columns of the offenerhaushalt.at files offenerhaushalt_*_ra_fhh_statistik_at.csv
COL_MUN_CODE = "Gemeindekennziffer"  # municipality code
COL_YEAR = "Jahr"  # year
COL_MVAG = "Mvag"  # MVAG code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_VALUE = "Wert"  # amount
MVAG_KEPT = ("31", "33")  # first two digits of the MVAG codes that are counted
# key -> budget sub-sections that are added up
TARGETS = {"A94": tuple(str(i) for i in range(940, 948)), "grants": ("940",)}
TARGET_LABELS = (("A94", "section 94 (940 to 947), MVAG 31 and 33"), ("grants", "state grants (940), MVAG 31 and 33"))


def number(x: str) -> float:
    """Amount with a decimal comma; stops on a dot."""
    assert "." not in x, x
    return float(x.replace(",", "."))


def _file_income(path, code: str, year: str) -> dict:
    """{target key: EUR} of one file, checking that every row belongs to its municipality and year."""
    totals = {key: 0.0 for key in TARGETS}
    with path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter=";"):
            assert row[COL_MUN_CODE] == code and row[COL_YEAR] == year, path.name
            if row[COL_MVAG][:2] not in MVAG_KEPT:
                continue
            for key, sub_codes in TARGETS.items():
                if row[COL_SUBSECTION] in sub_codes:
                    totals[key] += number(row[COL_VALUE])
    return totals


def new_income() -> tuple[dict, collections.Counter]:
    """(municipality code, year) -> {target: EUR}, only MVAG 31 and 33; and the number of files per year."""
    income, files = {}, collections.Counter()
    for path in sorted(OH.glob("offenerhaushalt_*_ra_fhh_statistik_at.csv")):
        _, code, year, *_ = path.name.split("_")
        income[(code, int(year))] = _file_income(path, code, year)
        files[int(year)] += 1
    return income, files


def population(y: int) -> dict:
    """Municipality code -> population on 1 January of year y."""
    inhabitants = collections.Counter()
    with (paths.RAW / f"bevstand_{y}.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter=";"):
            inhabitants[row[COL_MUNICIPALITY_CURRENT].removeprefix("GRGEMAKT-")] += float(row[COL_POPULATION_JAN1])
    return inhabitants


def _panel(styrian: list, old: dict, predecessors: dict, new: dict, populations: dict) -> tuple[list, collections.Counter]:
    """Units with 2010-14 from gemua_at (sum over predecessors) and 2020-24 from offenerhaushalt.at.

    A unit without a file or a population in one of the new years leaves the panel.
    """
    units, missing = [], collections.Counter()
    for unit in styrian:
        raw = {}
        for year in styria.PRE:
            raw[year] = {
                COL_INHABITANTS: unit["accounts"][year][COL_INHABITANTS],
                "A94": sum(old[(code, year)]["A94"] for code in predecessors[unit["id"]]),
                "grants": sum(old[(code, year)]["grants"] for code in predecessors[unit["id"]]),
            }
        complete = True
        for year in NEW:
            if (unit["id"], year) not in new or not populations[year].get(unit["id"]):
                missing[year] += 1
                complete = False
                continue
            raw[year] = dict(new[(unit["id"], year)], **{COL_INHABITANTS: populations[year][unit["id"]]})
        if complete:
            units.append({"id": unit["id"], "treated": unit["treated"], "accounts": raw})
    return units, missing


def _summed_by_year(units: list, key: str, periods: tuple) -> list[str]:
    lines = ["  summed per inhabitant, year: merged / unchanged"]
    for year in periods:
        row = []
        for treated in (True, False):
            group = [unit for unit in units if unit["treated"] == treated]
            row.append(sum(unit["accounts"][year][key] for unit in group) / sum(unit["accounts"][year][COL_INHABITANTS] for unit in group))
        lines.append(f"    {year}: {row[0]:7.1f} / {row[1]:7.1f}")
    return lines


def _reduced_panel_2016_19(styrian: list, units: list, old: dict, predecessors: dict, rng) -> list[str]:
    """The 2016-19 result on the reduced panel, to see what the missing files change."""
    lines = ["2016-19 against 2010-14 only for the units of this panel (gemua_at)"]
    ids = {unit["id"] for unit in units}
    reduced = [unit for unit in styrian if unit["id"] in ids]
    periods = styria.PRE + styria.POST
    for key in ("A94", "grants"):
        unit_values = []
        for unit in reduced:
            per_capita = {}
            for year in periods:
                codes = predecessors[unit["id"]] if year in styria.PRE else [unit["id"]]
                per_capita[year] = sum(old[(code, year)][key] for code in codes) / unit["accounts"][year][COL_INHABITANTS]
            unit_values.append(per_capita)
        result = styria_outcomes.estimate(reduced, unit_values, periods, set(styria.POST), False, rng)
        lines.append(f"  {key} (n {result['n']}): {result['b']:+.1f}  95 % [{result['lo']:+.1f}, {result['hi']:+.1f}]")
    return lines


def main() -> None:
    styrian, _others = styria_outcomes.units()
    old = styria_transfers.income()
    predecessors = styria_outcomes.predecessor_codes()
    new, files = new_income()
    populations = {year: population(year) for year in NEW}
    known = {unit["id"] for unit in styrian}
    unknown = sorted({code for (code, _year) in new if code not in known})
    periods = styria.PRE + NEW
    units, missing = _panel(styrian, old, predecessors, new, populations)
    lines = ["Transfers to Styrian units 2020 to 2024 (styria_transfers_2024.py), EUR per inhabitant, Styrian control",
             f"Files per year: {dict(sorted(files.items()))}; codes not among the units of 2015: {unknown or 'none'}",
             f"Units in the backtest {len(styrian)} ({sum(unit['treated'] for unit in styrian)} merged); without file or population per year: "
             f"{dict(sorted(missing.items()))}; in panel {len(units)} ({sum(unit['treated'] for unit in units)} merged)", ""]
    rng = np.random.default_rng(styria.SEED)
    runs = [("after 2020-24", styria.PRE + NEW, set(NEW))] + [(f"only {year}", styria.PRE + (year,), {year}) for year in NEW]
    for key, label in TARGET_LABELS:
        lines.append(label)
        for run, run_periods, post in runs:
            unit_values = [{year: unit["accounts"][year][key] / unit["accounts"][year][COL_INHABITANTS] for year in run_periods} for unit in units]
            result = styria_outcomes.estimate(units, unit_values, run_periods, post, False, rng)
            lines.append(f"  {run} (n {result['n']}): {result['b']:+.1f}  95 % [{result['lo']:+.1f}, {result['hi']:+.1f}]")
        lines += _summed_by_year(units, key, periods)
        lines.append("")
    lines += _reduced_panel_2016_19(styrian, units, old, predecessors, rng)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_transfers_2024.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
