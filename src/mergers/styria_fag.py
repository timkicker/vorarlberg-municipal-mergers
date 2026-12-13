"""Test of the tax share model on the Styrian mergers of 2015.

Predicts the change of the tax shares of merged units that crossed 10,000 inhabitants
from the extra share and the graded population key of the FAG 2008, and compares it with
the measured change; then estimates the effect on tax shares by kind of merger.

Reads the inputs of styria_outcomes.py.
Writes data/derived/styria_fag.txt.
"""

import sys

import numpy as np

from mergers import styria
from mergers import styria_outcomes
from mergers.source_columns import COL_INHABITANTS, COL_TAX_SHARES
from mergers import paths

# the units of styria_outcomes also carry the tax shares
styria_outcomes.FIELDS = styria_outcomes.FIELDS + (COL_TAX_SHARES,)
XS_LOW = 7.23  # extra share per inhabitant up to 9,300 inhabitants, Styria 2015, FAG 2008 § 11(7a)
XS_MID = 79.58  # extra share per inhabitant from 10,000 inhabitants, Styria 2015, FAG 2008 § 11(7a)
F_LOW = 1 + 41 / 67  # graded population key up to 10,000 inhabitants, FAG 2008 § 9(10)
F_MID = 5 / 3  # graded population key from 10,001 inhabitants, FAG 2008 § 9(10)
SIZE_LIMIT = 10000  # inhabitants at which both the extra share and the key step up
# the extra share is phased in between these inhabitants and SIZE_LIMIT
EXTRA_SHARE_PHASE_START = 9300
EXTRA_SHARE_PHASE_WIDTH = SIZE_LIMIT - EXTRA_SHARE_PHASE_START  # 700 inhabitants
# the step of the graded key at 10,000 is spread over the 1,000 inhabitants below it:
# (F_MID - F_LOW) * 10,000 / 1,000 = 110 / 201 per inhabitant
KEY_PHASE_10K_START = 9000
KEY_PHASE_10K_SLOPE = 110 / 201
# the step from 5/3 to 2 at 20,000 is spread over the 2,000 inhabitants below it:
# (2 - 5/3) * 20,000 / 2,000 = 10/3 per inhabitant
KEY_PHASE_20K_START = 18000
KEY_PHASE_20K_SLOPE = 10 / 3

UNCHANGED = "unchanged"
PREDECESSOR_OVER = "predecessor over 10,000"
CROSSED = "crossed 10,000"
MERGED_UNDER = "merged under 10,000"
OTHER_STATES = "other states"


def extra_share(n: float) -> float:
    """Extra share per inhabitant times inhabitants, Styria 2015, up to 20,000."""
    if n <= EXTRA_SHARE_PHASE_START:
        return XS_LOW * n
    if n <= SIZE_LIMIT:
        # linear transition between 9,300 and 10,000 inhabitants
        return XS_LOW * n + (n - EXTRA_SHARE_PHASE_START) * (XS_MID - XS_LOW) * SIZE_LIMIT / EXTRA_SHARE_PHASE_WIDTH
    return XS_MID * n


def graded_pop(n: float) -> float:
    """Population weighted by the graded key, with the transition zones below 10,000 and 20,000."""
    if n <= SIZE_LIMIT:
        phase_in = KEY_PHASE_10K_SLOPE * (n - KEY_PHASE_10K_START) if n > KEY_PHASE_10K_START else 0.0
        return n * F_LOW + phase_in
    phase_in = KEY_PHASE_20K_SLOPE * (n - KEY_PHASE_20K_START) if n > KEY_PHASE_20K_START else 0.0
    return n * F_MID + phase_in


def tax_shares_per_inhabitant(unit: dict, year: int) -> float:
    """Tax shares per inhabitant of a unit in one year."""
    return unit["accounts"][year][COL_TAX_SHARES] / unit["accounts"][year][COL_INHABITANTS]


def _growth(unit: dict) -> float:
    """Mean tax shares per inhabitant after the reform over the mean of 2010 to 2013."""
    after = np.mean([tax_shares_per_inhabitant(unit, year) for year in styria.POST])
    before = np.mean([tax_shares_per_inhabitant(unit, year) for year in styria_outcomes.BEFORE])
    return after / before


def _classify(styrian: list, population: dict) -> None:
    """Set unit["pre_pop"] (population 2014 of the predecessors) and unit["cls"] (kind of merger)."""
    predecessors = styria_outcomes.predecessor_codes()
    for unit in styrian:
        if unit["treated"]:
            unit["pre_pop"] = [population[(code, styria.REF)] for code in predecessors[unit["id"]]]
        else:
            unit["pre_pop"] = [unit["accounts"][styria.REF][COL_INHABITANTS]]
        inhabitants_2016 = unit["accounts"][2016][COL_INHABITANTS]
        if not unit["treated"]:
            unit["cls"] = UNCHANGED
        elif max(unit["pre_pop"]) > SIZE_LIMIT:
            unit["cls"] = PREDECESSOR_OVER
        elif inhabitants_2016 > SIZE_LIMIT:
            unit["cls"] = CROSSED
        else:
            unit["cls"] = MERGED_UNDER


def _rest_per_graded(small: list) -> float:
    """Rest of the tax shares per unit of the graded key, approximated from unchanged small Styrian units in 2016."""
    tax_shares = sum(unit["accounts"][2016][COL_TAX_SHARES] for unit in small)
    extra_shares = sum(extra_share(unit["accounts"][2016][COL_INHABITANTS]) for unit in small)
    graded = sum(graded_pop(unit["accounts"][2016][COL_INHABITANTS]) for unit in small)
    return (tax_shares - extra_shares) / graded


def _prediction_table(styrian: list, small: list, rest_per_graded: float) -> list[str]:
    """Per unit that crossed 10,000: predicted against measured change of the tax shares."""
    lines = ["1. Per unit: prediction against measurement, EUR per inhabitant"]
    lines.append("  Unit | pop 2016 | predecessors | tax shares 2013 predecessors | prediction extra share | prediction key | prediction % | measured % against unchanged small")
    control_growth = np.mean([_growth(unit) for unit in small])
    predicted_all, measured_all = [], []
    crossed = [unit for unit in styrian if unit["cls"] == CROSSED]
    for unit in sorted(crossed, key=lambda unit: unit["id"]):
        inhabitants = unit["accounts"][2016][COL_INHABITANTS]
        change_extra_share = (extra_share(inhabitants) - sum(extra_share(size) for size in unit["pre_pop"])) / inhabitants
        change_graded = rest_per_graded * (graded_pop(inhabitants) - sum(graded_pop(size) for size in unit["pre_pop"])) / inhabitants
        base = unit["accounts"][2013][COL_TAX_SHARES] / unit["accounts"][2013][COL_INHABITANTS]
        predicted = (change_extra_share + change_graded) / base
        measured = _growth(unit) / control_growth - 1
        predicted_all.append(predicted)
        measured_all.append(measured)
        lines.append(f"  {unit['id']} | {inhabitants:,.0f} | {len(unit['pre_pop'])} | {base:,.0f} | {change_extra_share:+.1f} | {change_graded:+.1f} | {predicted:+.1%} | {measured:+.1%}")
    lines.append(f"  Mean: prediction {np.mean(predicted_all):+.1%}, measured {np.mean(measured_all):+.1%}")
    lines.append("  Prediction without the loss of the overnight stay share of the beverage tax compensation; prices 2015, measurement 2016-19.")
    lines.append("")
    return lines


def _tax_shares(account: dict) -> float:
    return account[COL_TAX_SHARES]


def _effects_by_kind(styrian: list, all_units: list, rng) -> list[str]:
    """Difference in differences on log tax shares per inhabitant for each kind of merger."""
    lines = ["2. Difference in differences, tax shares per inhabitant, log"]
    styrian_control = [unit for unit in styrian if unit["cls"] == UNCHANGED]
    combined_control = [unit for unit in all_units if unit["cls"] in (UNCHANGED, OTHER_STATES)]
    for kind in (CROSSED, MERGED_UNDER, PREDECESSOR_OVER):
        for name, control, group_fe in (("Styrian control", styrian_control, False), ("combined control group", combined_control, True)):
            members = [unit for unit in styrian if unit["cls"] == kind]
            run_units = [dict(unit, treated=(unit["cls"] == kind)) for unit in control + members]
            result = styria_outcomes.estimate(run_units, styria_outcomes.per_capita_values(run_units, _tax_shares, True, False), styria.YEARS, set(styria.POST), group_fe, rng)
            n_treated = sum(unit["treated"] for unit in run_units)
            lines.append(f"  {kind} ({n_treated}), {name}: {np.expm1(result['b']):+.1%} ({np.expm1(result['lo']):+.1%} to {np.expm1(result['hi']):+.1%})")
    lines.append("")
    return lines


def _event_study(styrian: list, rng) -> list[str]:
    """Units that crossed 10,000 against unchanged Styrian units, year by year against styria.REF."""
    lines = ["3. Event study, units that crossed 10,000 against unchanged Styrian units, reference 2014, log"]
    run_units = [dict(unit, treated=(unit["cls"] == CROSSED)) for unit in styrian if unit["cls"] in (UNCHANGED, CROSSED)]
    unit_values = styria_outcomes.per_capita_values(run_units, _tax_shares, True, False)
    keep = [(unit, values) for unit, values in zip(run_units, unit_values) if values is not None]
    years = styria.YEARS
    rows = [(index, unit, values, year) for index, (unit, values) in enumerate(keep) for year in years]
    unit_index = np.array([index for index, _, _, _ in rows])
    y = np.array([values[year] for _, _, values, year in rows])  # outcome (statistics convention)
    treated = np.array([unit["treated"] for _, unit, _, _ in rows], float)
    row_year = np.array([year for _, _, _, year in rows])
    event_years = [year for year in years if year != styria.REF]
    # year effects for every year but the reference year
    X = np.column_stack([treated * (row_year == year) for year in event_years] + [(row_year == year).astype(float) for year in event_years])
    effects = styria.twfe(y, X, unit_index)[: len(event_years)]
    n_units = len(keep)
    n_years = len(years)
    draws = []
    for _ in range(styria.N_BOOT):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_years + np.arange(n_years)).ravel()
        draws.append(styria.twfe(y[drawn_rows], X[drawn_rows], np.repeat(np.arange(n_units), n_years))[: len(event_years)])
    draws = np.array(draws)
    for column, year in enumerate(event_years):
        low = np.expm1(np.percentile(draws[:, column], 2.5))
        high = np.expm1(np.percentile(draws[:, column], 97.5))
        lines.append(f"  {year}: {np.expm1(effects[column]):+.1%} ({low:+.1%} to {high:+.1%})")
    return lines


def main() -> None:
    styrian, others = styria_outcomes.units()
    _, population = styria.core_costs_and_population()
    _classify(styrian, population)
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    for unit in others:
        unit["cls"] = OTHER_STATES

    small = [unit for unit in styrian if unit["cls"] == UNCHANGED and unit["accounts"][2016][COL_INHABITANTS] <= SIZE_LIMIT]
    rest_per_graded = _rest_per_graded(small)
    lines = ["FAG test on Styria 2015 (styria_fag.py)", "",
             f"Rest per unit of the graded key 2016, approximated from {len(small)} unchanged "
             f"Styrian units up to 10,000: {rest_per_graded:,.1f} EUR", ""]
    lines += _prediction_table(styrian, small, rest_per_graded)

    rng = np.random.default_rng(styria.SEED)
    lines += _effects_by_kind(styrian, all_units, rng)
    lines += _event_study(styrian, rng)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_fag.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
