"""Is the Styrian control group untreated? Elected bodies (000) apart, merged districts, fixed pot.

Reads data/raw/gemua_at_YEAR.csv and the inputs of styria_outcomes.py.
Writes data/derived/styria_control.txt.
"""

import collections
import csv
import re
import sys

import numpy as np

from mergers import styria
from mergers import styria_outcomes
from mergers.source_columns import COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_REVENUE, COL_SPENDING, COL_SUBSECTION
from mergers.costs import CORE
from mergers import paths

MERGED_DISTRICTS = ("620", "621", "622", "623")  # Murtal, Bruck-Muerzzuschlag, Hartberg-Fuerstenfeld, Suedoststeiermark
ELECTED_BODIES = "000"  # sub-section of the elected bodies
COMBINED_CONTROL = "Combined control group, year x size tercile"
SUBSECTION_000_HEADING = "1. Subsection 000 net alone"
# estimates printed in styria_transfers.txt and styria_transfers_2024.txt, typed here because those scripts run later
TYPED_TRANSFER_ESTIMATES = (("state grants 2016-19", -10.0), ("section 94 2020-24", -35.8))
WEIGHTED_HEADING = "5. Subsection 000 net, weighted by inhabitants 2014, wild bootstrap over political districts"
YEARS_WITHOUT_2014 = tuple(year for year in styria.YEARS if year != 2014)  # 2014: higher pay of mayors in Styria
WEIGHTED_OFFICE_HEADING = "6. Core administration net without 000, per inhabitant, weighted by inhabitants 2014, wild bootstrap over political districts"
FACTOR_LINE = "factor of the lower variant (the smaller of the two)"


def weighted_000_savings() -> dict[tuple[str, str], float]:
    """(period, control group) -> weighted saving on 000, EUR per inhabitant, positive; from part 5."""
    text = (paths.DERIVED / "styria_control.txt").read_text()
    savings = {}
    period = None
    for line in text.split(WEIGHTED_HEADING)[1].split(WEIGHTED_OFFICE_HEADING)[0].splitlines():
        if line.strip() in ("with 2014", "without 2014"):
            period = line.strip()
        match = re.match(r"\s*(Styrian control|Combined control group, year x size tercile): (-?[\d.]+) EUR", line)
        if match:
            savings[(period, match.group(1))] = -float(match.group(2))
    return savings


def weighted_000_log_effects_by_group() -> dict[tuple[str, str], float]:
    """(period, control group) -> weighted log effect on 000 per inhabitant; from part 5."""
    text = (paths.DERIVED / "styria_control.txt").read_text()
    effects = {}
    period = None
    for line in text.split(WEIGHTED_HEADING)[1].split(WEIGHTED_OFFICE_HEADING)[0].splitlines():
        if line.strip() in ("with 2014", "without 2014"):
            period = line.strip()
        match = re.match(r"\s*(Styrian control|Combined control group, year x size tercile): log (-?[\d.]+)", line)
        if match:
            effects[(period, match.group(1))] = float(match.group(2))
    return effects


def lower_factor() -> float:
    """Saving against the combined control group over saving against the Styrian controls, weighted,
    the smaller of the runs with and without 2014; read from styria_control.txt."""
    text = (paths.DERIVED / "styria_control.txt").read_text()
    match = re.search(rf"{re.escape(FACTOR_LINE)}: ([\d.]+)", text)
    return float(match.group(1))


def _empty_split() -> dict:
    return {"without000": 0.0, "u000": 0.0}


def split_money() -> dict:
    """(municipality code, year) -> {"without000": net core without 000, "u000": net 000}."""
    split = collections.defaultdict(_empty_split)
    for year in styria.YEARS:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            sub_code = row[COL_SUBSECTION].removeprefix("VAUAB-")
            if sub_code in CORE:
                net = float(row[COL_SPENDING]) - float(row[COL_REVENUE])
                part = "u000" if sub_code == ELECTED_BODIES else "without000"
                split[(row[COL_MUNICIPALITY_CODE], year)][part] += net
    return split


def units_with_split() -> tuple[list, list]:
    """The units of styria_outcomes with net core administration split into 000 and the rest,
    and with size terciles over all units."""
    styrian, others = styria_outcomes.units()
    predecessors = styria_outcomes.predecessor_codes()
    split = split_money()
    for unit in styrian:
        for year in styria.YEARS:
            codes = predecessors[unit["id"]] if year in styria.PRE else [unit["id"]]
            for part in ("without000", "u000"):
                unit["accounts"][year][part] = sum(split[(code, year)][part] for code in codes)
    for unit in others:
        for year in styria.YEARS:
            unit["accounts"][year] = dict(unit["accounts"][year], **split[(unit["id"], year)])
    styria_outcomes.assign_size_terciles(styrian + others)
    return styrian, others


def fmt(r: dict, log: bool) -> str:
    """One estimate of styria_outcomes.estimate as text, on the log scale or in EUR per inhabitant."""
    if log:
        return (f"log {r['b']:+.3f} [{r['lo']:+.3f}, {r['hi']:+.3f}] ({np.expm1(r['b']):+.1%}, "
                f"{np.expm1(r['lo']):+.1%} to {np.expm1(r['hi']):+.1%}), n {r['n']}, dropped {r['dropped']}")
    return f"{r['b']:+.1f} EUR per inhabitant [{r['lo']:+.1f}, {r['hi']:+.1f}], n {r['n']}, dropped {r['dropped']}"


def _without_000(account: dict) -> float:
    return account["without000"]


def _only_000(account: dict) -> float:
    return account["u000"]


def _net_with_000(account: dict) -> float:
    """Net core cost of the backtest; units without it get the sum of the two parts."""
    return account["net"] if "net" in account else account["without000"] + account["u000"]


def _net(account: dict) -> float:
    return account["net"]


def _split_runs(styrian: list, all_units: list, placebo: list, rng) -> list[str]:
    """Part 1: core administration without 000, 000 alone and the sum, against each control group."""
    runs = [(styria_outcomes.STYRIAN_CONTROL, styrian, False), (COMBINED_CONTROL, all_units, True),
            ("Placebo: Styrian controls against other states, year x size tercile", placebo, True)]
    targets = [("1. Core administration net without 000, per inhabitant", _without_000, True),
               (SUBSECTION_000_HEADING, _only_000, False),
               ("Consistency check: core administration net with 000 (backtest)", _net_with_000, True)]
    lines = []
    for label, fn, log in targets:
        lines.append(label)
        for name, run_units, group_fe in runs:
            result = styria_outcomes.estimate(run_units, styria_outcomes.per_capita_values(run_units, fn, log, False), styria.YEARS, set(styria.POST), group_fe, rng)
            lines.append(f"  {name}: {fmt(result, log)}")
        lines.append("")
    return lines


def _without_merged_districts(styrian: list, rng) -> list[str]:
    """Part 2: the main run without the districts that were merged in 2012 and 2013."""
    keep = [unit for unit in styrian if not unit["id"].startswith(MERGED_DISTRICTS)]
    dropped_merged = sum(unit["treated"] for unit in styrian) - sum(unit["treated"] for unit in keep)
    lines = ["2. Main run (net with 000, Styrian control) without the four districts merged in 2012/13"]
    lines.append(f"  dropped {len(styrian) - len(keep)} units ({dropped_merged} merged)")
    result = styria_outcomes.estimate(keep, styria_outcomes.per_capita_values(keep, _net, True, False), styria.YEARS, set(styria.POST), False, rng)
    lines.append(f"  {fmt(result, True)}")
    lines.append("")
    return lines


def _fixed_pot(styrian: list) -> list[str]:
    """Part 3: the typed transfer estimates if the transfers came from a fully fixed pot."""
    population = sum(unit["accounts"][styria.REF][COL_INHABITANTS] for unit in styrian)
    share = sum(unit["accounts"][styria.REF][COL_INHABITANTS] for unit in styrian if unit["treated"]) / population
    lines = [f"3. Fixed pot, unweighted estimates (the weighted ones are in styria_transfers.txt): population share of the merged units in the panel 2014 s = {share:.3f}"]
    for name, estimate in TYPED_TRANSFER_ESTIMATES:
        lines.append(f"  {name}: estimated {estimate:+.1f}, with a fully fixed pot the loss of the merged units themselves {estimate * (1 - share):+.1f} EUR per inhabitant")
    lines.append("")
    return lines


def _elected_bodies_2013_2014(styrian: list) -> list[str]:
    """Part 4: spending on the elected bodies before and after the pay law of 2014."""
    lines = ["4. Subsection 000 net in 2013 and 2014, all units of each group, m EUR (pay law of 2014)"]
    for name, group in (("merged", [unit for unit in styrian if unit["treated"]]), ("unchanged", [unit for unit in styrian if not unit["treated"]])):
        amount_2013 = sum(unit["accounts"][2013]["u000"] for unit in group)
        amount_2014 = sum(unit["accounts"][2014]["u000"] for unit in group)
        inhabitants = sum(unit["accounts"][2014][COL_INHABITANTS] for unit in group)
        lines.append(f"  {name}: {amount_2013 / 1e6:.1f} to {amount_2014 / 1e6:.1f} ({amount_2014 / amount_2013 - 1:+.0%}), "
                     f"rise {(amount_2014 - amount_2013) / inhabitants:+.1f} EUR per inhabitant of 2014")
    return lines


def _weighted_runs(styrian: list, all_units: list, rng) -> list[str]:
    """Part 5: 000 alone, weighted, with and without 2014, and the factor of the lower variant."""
    lines = [WEIGHTED_HEADING]
    factors = []
    for label, years in (("with 2014", styria.YEARS), ("without 2014", YEARS_WITHOUT_2014)):
        lines.append(f"  {label}")
        savings = {}
        for name, run_units, group_fe in ((styria_outcomes.STYRIAN_CONTROL, styrian, False), (COMBINED_CONTROL, all_units, True)):
            for log in (False, True):
                values = styria_outcomes.per_capita_values(run_units, _only_000, log, False)
                result = styria_outcomes.estimate(run_units, values, years, set(styria.POST), group_fe, rng, weighted=True, clustered=True)
                lines.append(f"    {name}: {fmt(result, log)}, districts {result['clusters']}")
                if not log:
                    savings[name] = -result["b"]
        factor = savings[COMBINED_CONTROL] / savings[styria_outcomes.STYRIAN_CONTROL]
        factors.append(factor)
        lines.append(f"    factor {factor:.3f} = {savings[COMBINED_CONTROL]:.1f} / {savings[styria_outcomes.STYRIAN_CONTROL]:.1f} EUR per inhabitant")
    lines.append(f"  {FACTOR_LINE}: {min(factors):.3f}")
    lines.append("")
    return lines


def _weighted_office(styrian: list, all_units: list, rng) -> list[str]:
    """Part 6: core administration without 000, weighted by inhabitants 2014. The Vorarlberg estimate
    multiplies this share by the costs of all merged municipalities, a sum over inhabitants."""
    lines = [WEIGHTED_OFFICE_HEADING]
    for name, run_units, group_fe in ((styria_outcomes.STYRIAN_CONTROL, styrian, False), (COMBINED_CONTROL, all_units, True)):
        values = styria_outcomes.per_capita_values(run_units, _without_000, True, False)
        result = styria_outcomes.estimate(run_units, values, styria.YEARS, set(styria.POST), group_fe, rng, weighted=True, clustered=True)
        # four decimals, because savings_2024.py computes the share from this line
        lines.append(f"  {name}: log {result['b']:+.4f} [{result['lo']:+.4f}, {result['hi']:+.4f}] "
                     f"({np.expm1(result['b']):+.1%}, {np.expm1(result['lo']):+.1%} to {np.expm1(result['hi']):+.1%}), "
                     f"n {result['n']}, dropped {result['dropped']}, districts {result['clusters']}")
    # drawn last so that the runs above keep their bootstrap draws
    values = styria_outcomes.per_capita_values(styrian, _without_000, True, False)
    result = styria_outcomes.estimate(styrian, values, YEARS_WITHOUT_2014, set(styria.POST), False, rng, weighted=True, clustered=True)
    lines.append(f"  Styrian control without 2014: log {result['b']:+.4f} [{result['lo']:+.4f}, {result['hi']:+.4f}] "
                 f"({np.expm1(result['b']):+.1%}, {np.expm1(result['lo']):+.1%} to {np.expm1(result['hi']):+.1%}), "
                 f"n {result['n']}, dropped {result['dropped']}, districts {result['clusters']}")
    return lines


def main() -> None:
    styrian, others = units_with_split()
    all_units = styrian + others
    placebo = [dict(unit, treated=True) for unit in styrian if not unit["treated"]] + others
    rng = np.random.default_rng(styria.SEED)
    lines = ["Is the Styrian control group untreated? (styria_control.py)",
             f"Units Styria {len(styrian)} ({sum(unit['treated'] for unit in styrian)} merged), other states {len(others)}", ""]
    lines += _split_runs(styrian, all_units, placebo, rng)
    lines += _without_merged_districts(styrian, rng)
    lines += _fixed_pot(styrian)
    lines += _elected_bodies_2013_2014(styrian)
    lines += [""] + _weighted_runs(styrian, all_units, rng)
    lines += _weighted_office(styrian, all_units, rng)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_control.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
