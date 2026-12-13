"""Sensitivity checks: placebo runs across the states, turnout with size trends, the upper end
of the cost curve and the Styrian backtest with size trends.

Reads the inputs of styria.py, styria_outcomes.py, turnout.py and costs.py.
Writes data/derived/sensitivity.txt.
"""

import collections
import contextlib
import io
import sys

import numpy as np

from mergers import costs
from mergers import styria
from mergers import styria_elections
from mergers import styria_outcomes
from mergers import turnout
from mergers.source_columns import COL_INHABITANTS, COL_ORDINARY_SPENDING
from mergers import paths

N_DRAWS = 999  # bootstrap draws of the checks in this file
STATES = "12345678"  # first digit of the municipality code of the eight states without Vienna
VIENNA_PREFIX = "9"
STYRIA_PREFIX = "6"
OTHER_STATES_MAX_INHABITANTS = 10000  # size limit of the control group of the cost backtest
VORARLBERG_TURNOUT_SLOPE = -5.7  # percentage points per log unit of eligible voters, Vorarlberg cross-section
CURVE_REPORT_SIZES = (500, 3000, 10000, 50000, 100000)


def _population_2014(unit: dict) -> float:
    return unit["core"][2014].population


def _terciles(values: list) -> np.ndarray:
    return np.quantile(values, [1 / 3, 2 / 3])


def _styria_did(units: list, rng, years: tuple = styria.YEARS, ref: int = styria.REF, group=None) -> tuple:
    """Difference in differences of log net core cost with unit and year effects, or year x group effects.

    Returns the effect, its 95 % bootstrap range over units and the number of units drawn from.
    ref is not used by the model, the effect compares all years of styria.POST with the rest.
    """
    n_years = len(years)
    rows = [(index, unit, year) for index, unit in enumerate(units) for year in years]
    unit_index = np.array([index for index, _, _ in rows])
    row_year = np.array([year for _, _, year in rows])
    treated = np.array([unit["treated"] for _, unit, _ in rows], float)
    y = np.log(np.array([unit["core"][year].net / unit["core"][year].population for _, unit, year in rows]))  # outcome (statistics convention)
    if group is not None:
        unit_group = np.array([group(unit) for _, unit, _ in rows])
        year_effects = [((unit_group == group_id) & (row_year == year)).astype(float) for group_id in sorted(set(unit_group)) for year in years[1:]]
    else:
        year_effects = [(row_year == year).astype(float) for year in years[1:]]
    X = np.column_stack([treated * np.isin(row_year, styria.POST)] + year_effects)  # design matrix (statistics convention)
    effect = styria.twfe(y, X, unit_index)[0]
    n_units = len(units)
    draws = []
    for _ in range(N_DRAWS):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_years + np.arange(n_years)).ravel()
        draws.append(styria.twfe(y[drawn_rows], X[drawn_rows], np.repeat(np.arange(len(pick)), n_years))[0])
    return effect, np.percentile(draws, 2.5), np.percentile(draws, 97.5), n_units


def styria_size_trends() -> None:
    """The Styrian backtest with year effects per size tercile and on common support."""
    rng = np.random.default_rng(1)
    code_map, _ = styria.predecessor_mapping_2014()
    core_costs, population = styria.core_costs_and_population()
    units, _ = styria.styrian_units(styria.predecessors(code_map), core_costs, population)
    print("units", len(units), "treated", sum(unit["treated"] for unit in units))
    for label, treated in (("merged", True), ("unchanged", False)):
        sizes = np.array([_population_2014(unit) for unit in units if unit["treated"] == treated])
        print(f"  {label}: population 2014 median {np.median(sizes):,.0f}, mean {sizes.mean():,.0f}, p10 {np.percentile(sizes,10):,.0f}, p90 {np.percentile(sizes,90):,.0f}")
    predecessor_sizes = np.array([inhabitants for unit in units if unit["treated"] for _, inhabitants in unit["predecessors"]])
    print(f"  predecessors of the merged units: median {np.median(predecessor_sizes):,.0f}")

    without_2014 = tuple(year for year in styria.YEARS if year != 2014)
    bounds = _terciles([_population_2014(unit) for unit in units])

    def size_tercile(unit):
        return int(np.searchsorted(bounds, _population_2014(unit)))

    print("Styrian size terciles", bounds)
    for name, options in [
        ("main, bootstrap over units", {}),
        ("main, year x size tercile within Styria", {"group": size_tercile}),
        ("main without 2014, year x size tercile", {"group": size_tercile, "years": without_2014, "ref": 2013}),
    ]:
        effect, low, high, n_clusters = _styria_did(units, rng, **options)
        print(f"{name}: {effect:+.3f} [{low:+.3f}, {high:+.3f}]  clusters {n_clusters}")

    # common support: only units with 1,500 to 6,000 inhabitants in 2014
    common = [unit for unit in units if 1500 <= _population_2014(unit) <= 6000]
    effect, low, high, _ = _styria_did(common, rng)
    print(f"common support 1,500-6,000 inhabitants (n {len(common)}, merged {sum(unit['treated'] for unit in common)}): {effect:+.3f} [{low:+.3f}, {high:+.3f}]")
    effect, low, high, _ = _styria_did(common, rng, years=without_2014, ref=2013)
    print(f"  same without 2014: {effect:+.3f} [{low:+.3f}, {high:+.3f}]")


def _stable_codes(core_costs: dict) -> list:
    """Sorted municipality codes with accounts in every year of styria.YEARS."""
    codes_by_year = {wanted: {code for (code, year) in core_costs if year == wanted} for wanted in styria.YEARS}
    return sorted(set.intersection(*codes_by_year.values()))


def _placebo_core_did(units: list, years: tuple) -> float:
    """Effect on log net core cost with unit effects and year x size tercile effects, no bootstrap."""
    rows = [(index, unit, year) for index, unit in enumerate(units) for year in years]
    unit_index = np.array([index for index, _, _ in rows])
    row_year = np.array([year for _, _, year in rows])
    treated = np.array([unit["treated"] for _, unit, _ in rows], float)
    y = np.log(np.array([unit["core"][year].net / unit["core"][year].population for _, unit, year in rows]))  # outcome (statistics convention)
    unit_group = np.array([unit["group"] for _, unit, _ in rows])
    year_effects = [((unit_group == group_id) & (row_year == year)).astype(float) for group_id in sorted(set(unit_group)) for year in years[1:]]
    X = np.column_stack([treated * np.isin(row_year, styria.POST)] + year_effects)  # design matrix (statistics convention)
    return styria.twfe(y, X, unit_index)[0]


def state_placebo_core() -> None:
    """Each state in turn treated as if it had merged, against the other states without Styria."""
    core_costs, population = styria.core_costs_and_population()
    municipalities = []
    for code in _stable_codes(core_costs):
        if code[0] == VIENNA_PREFIX or not all((code, year) in population for year in styria.YEARS):
            continue
        if population[(code, styria.REF)] >= OTHER_STATES_MAX_INHABITANTS:
            continue
        values = {year: styria.core_year(core_costs, population, code, year) for year in styria.YEARS}
        if all(value.net > 0 for value in values.values()):
            municipalities.append({"id": code, "core": values})
    print("municipalities without change of area under 10,000:", collections.Counter(unit["id"][0] for unit in municipalities))

    without_2014 = tuple(year for year in styria.YEARS if year != 2014)
    effects = {}
    for state in STATES:
        units = [dict(unit, treated=unit["id"][0] == state) for unit in municipalities if unit["id"][0] == state or unit["id"][0] not in STYRIA_PREFIX]
        bounds = _terciles([unit["core"][styria.REF].population for unit in units])
        for unit in units:
            unit["group"] = int(np.searchsorted(bounds, unit["core"][styria.REF].population))
        effects[state] = _placebo_core_did(units, styria.YEARS)
        print(f"state {state} (n {sum(unit['treated'] for unit in units)}) against the rest without Styria: with 2014 {effects[state]:+.3f}, without 2014 {_placebo_core_did(units, without_2014):+.3f}")
    others = np.array([effect for state, effect in effects.items() if state not in STYRIA_PREFIX])
    print(f"SD over the {len(others)} other states, with 2014 {others.std(ddof=1):.3f}")


def _placebo_ordinary_did(units: list, accounts: dict) -> float:
    """Effect on log ordinary spending per inhabitant with unit and year x size tercile effects."""
    rows = [(index, unit, year) for index, unit in enumerate(units) for year in styria.YEARS]
    unit_index = np.array([index for index, _, _ in rows])
    row_year = np.array([year for _, _, year in rows])
    treated = np.array([unit["treated"] for _, unit, _ in rows], float)
    spending = [accounts[(unit["id"], year)][COL_ORDINARY_SPENDING] / accounts[(unit["id"], year)][COL_INHABITANTS] for _, unit, year in rows]
    y = np.log(np.array(spending))  # outcome (statistics convention)
    unit_group = np.array([unit["group"] for _, unit, _ in rows])
    year_effects = [((unit_group == group_id) & (row_year == year)).astype(float) for group_id in sorted(set(unit_group)) for year in styria.YEARS[1:]]
    X = np.column_stack([treated * np.isin(row_year, styria.POST)] + year_effects)  # design matrix (statistics convention)
    return styria.twfe(y, X, unit_index)[0]


def state_placebo_ordinary() -> None:
    """As state_placebo_core for ordinary spending, with the spread of the placebo effects."""
    accounts = styria_outcomes.municipal_accounts()
    core_costs, _ = styria.core_costs_and_population()
    municipalities = []
    for code in _stable_codes(core_costs):
        if code[0] == VIENNA_PREFIX or not all((code, year) in accounts for year in styria.YEARS):
            continue
        if accounts[(code, styria.REF)][COL_INHABITANTS] >= OTHER_STATES_MAX_INHABITANTS:
            continue
        # same filter as the cost backtest
        if all(core_costs[(code, year)][0] > 0 for year in styria.YEARS):
            municipalities.append({"id": code})

    effects = {}
    for state in STATES:
        units = [dict(unit, treated=unit["id"][0] == state) for unit in municipalities if unit["id"][0] == state or unit["id"][0] != STYRIA_PREFIX]
        bounds = _terciles([accounts[(unit["id"], styria.REF)][COL_INHABITANTS] for unit in units])
        for unit in units:
            unit["group"] = int(np.searchsorted(bounds, accounts[(unit["id"], styria.REF)][COL_INHABITANTS]))
        effects[state] = _placebo_ordinary_did(units, accounts)
        print(f"state {state}: {effects[state]:+.3f}")
    others = np.array([effect for state, effect in effects.items() if state != STYRIA_PREFIX])
    print(f"SD over the 7 other states {others.std(ddof=1):.3f}")


def _turnout_units(valid_votes: dict, predecessors: dict) -> list:
    """Styrian units with turnout and eligible voters per election, selected as in styria_elections."""
    changed = styria_elections.changed_after_2015()
    units = []
    for code_2015, members in sorted(predecessors.items()):
        if code_2015 == styria.GRAZ or code_2015 in changed or set(members) & styria_elections.EARLY:
            continue
        turnout_by_year, eligible_by_year = {}, {}
        for year in styria_elections.YEARS:
            if year in styria_elections.PRE:
                parts = [valid_votes[year][code] for code in members if code in valid_votes[year]]
            else:
                parts = [valid_votes[year][code_2015]] if code_2015 in valid_votes[year] else []
            if not parts:
                break
            turnout_by_year[year] = 100 * sum(part[1] for part in parts) / sum(part[0] for part in parts)
            eligible_by_year[year] = sum(part[0] for part in parts)
        if len(turnout_by_year) == len(styria_elections.YEARS):
            units.append({"id": code_2015, "treated": len(members) >= 2, "T": turnout_by_year, "W": eligible_by_year})
    return units


def _turnout_did(units: list, rng, group=None, years: tuple = styria_elections.YEARS) -> tuple:
    """Turnout effect after the reform with a bootstrap over units, and in a second model
    the effect in 2015 plus the deviations in 2020 and 2025."""
    n_years = len(years)
    rows = [(index, unit, year) for index, unit in enumerate(units) for year in years]
    unit_index = np.array([index for index, _, _ in rows])
    row_year = np.array([year for _, _, year in rows])
    treated = np.array([unit["treated"] for _, unit, _ in rows], float)
    y = np.array([unit["T"][year] for _, unit, year in rows])  # outcome (statistics convention)
    if group:
        unit_group = np.array([group(unit) for _, unit, _ in rows])
        year_effects = [((unit_group == group_id) & (row_year == year)).astype(float) for group_id in sorted(set(unit_group)) for year in years[1:]]
    else:
        year_effects = [(row_year == year).astype(float) for year in years[1:]]
    post = [year for year in years if year >= 2015]
    event_design = np.column_stack([treated * np.isin(row_year, post)] + [treated * (row_year == year) for year in post[1:]] + year_effects)
    did_design = np.column_stack([treated * np.isin(row_year, post)] + year_effects)
    effect = styria.twfe(y, did_design, unit_index)[0]
    by_election = styria.twfe(y, event_design, unit_index)[:len(post)]
    n_units = len(units)
    draws = []
    for _ in range(N_DRAWS):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_years + np.arange(n_years)).ravel()
        draws.append(styria.twfe(y[drawn_rows], did_design[drawn_rows], np.repeat(np.arange(n_units), n_years))[0])
    return effect, np.percentile(draws, 2.5), np.percentile(draws, 97.5), by_election


def turnout_size_trends() -> None:
    """The turnout backtest with year effects per size tercile, on common support, and the size effect
    that the Vorarlberg cross-section predicts."""
    valid_votes = turnout.styria_valid()
    code_map = styria_elections.mapping_2011()
    predecessors = collections.defaultdict(list)
    for code_2011, code_2015 in code_map.items():
        predecessors[code_2015].append(code_2011)
    units = _turnout_units(valid_votes, predecessors)
    print("units", len(units), "merged", sum(unit["treated"] for unit in units))
    for label, treated in (("merged", True), ("unchanged", False)):
        eligible = [unit["W"][2015] for unit in units if unit["treated"] == treated]
        print(f"  {label}: eligible voters 2015 median {np.median(eligible):,.0f}")

    # one generator for all runs below, drawn from in this order
    rng = np.random.default_rng(2)
    effect, low, high = _turnout_did(units, rng)[:3]
    print(f"same estimate as turnout.py, own bootstrap draws: {effect:+.2f} [{low:+.2f}, {high:+.2f}]")
    # size by electorate 2015 (territory after the merger), in thirds
    bounds_2015 = _terciles([unit["W"][2015] for unit in units])

    def tercile_2015(unit):
        return int(np.searchsorted(bounds_2015, unit["W"][2015]))

    effect, low, high, by_election = _turnout_did(units, rng, tercile_2015)
    print(f"year x size tercile by eligible voters 2015: {effect:+.2f} [{low:+.2f}, {high:+.2f}]; 2015 {by_election[0]:+.2f}, extra 2020 {by_election[1]:+.2f}, extra 2025 {by_election[2]:+.2f}")
    # by size in 2010 (sum of the predecessors), the mechanical size before the merger
    bounds_2010 = _terciles([unit["W"][2010] for unit in units])

    def tercile_2010(unit):
        return int(np.searchsorted(bounds_2010, unit["W"][2010]))

    effect, low, high, _ = _turnout_did(units, rng, tercile_2010)
    print(f"year x size tercile by eligible voters 2010 (sum of the predecessors): {effect:+.2f} [{low:+.2f}, {high:+.2f}]")
    # common support
    common = [unit for unit in units if 1200 <= unit["W"][2015] <= 5000]
    effect, low, high, _ = _turnout_did(common, rng)
    print(f"common support 1,200-5,000 eligible voters 2015 (n {len(common)}, merged {sum(unit['treated'] for unit in common)}): {effect:+.2f} [{low:+.2f}, {high:+.2f}]")
    # prediction from the Vorarlberg cross-section for the Styrian units
    growth = []
    for unit in units:
        if unit["treated"]:
            mean_predecessor = np.mean([valid_votes[2010][code][0] for code in predecessors[unit["id"]] if code in valid_votes[2010]])
            growth.append(np.log(unit["W"][2015] / mean_predecessor))
    print(f"mean log(eligible voters unit / mean predecessor) {np.mean(growth):.2f}; Vbg slope -5.7 x that = {VORARLBERG_TURNOUT_SLOPE * np.mean(growth):+.1f} pp")


def _relative_curve(sel: list, knots_q: tuple = (0, .25, .5, .75, 1), drop_area: bool = False) -> tuple[dict, np.ndarray]:
    """Cost per inhabitant relative to a municipality of 1,000, from the cost curve of costs.py fitted on sel."""
    data = {
        "y": np.log(np.array([row["net"] / row["population"] for row in sel])),
        "x": np.log(np.array([row["population"] for row in sel])),
        "area": np.array([row["area_km2"] for row in sel]),
        "city": np.array([row["statutory_city"] for row in sel]),
        "state": np.array([row["state"] for row in sel]),
    }
    knots = np.quantile(data["x"], knots_q)
    X = costs.design(data, knots)  # design matrix (statistics convention)
    # the columns after the spline: log area, then the statutory city dummy
    if drop_area:
        X = np.delete(X, len(knots), axis=1)
    if data["city"].sum() == 0:
        X = np.delete(X, len(knots) + (0 if drop_area else 1), axis=1)
    beta, *_ = np.linalg.lstsq(X, data["y"], rcond=None)
    spline_beta = beta[1:len(knots)]

    def relative(population):
        log_cost = costs.natural_spline_basis(np.log(np.array([population])), knots) @ spline_beta
        log_cost_reference = costs.natural_spline_basis(np.log(np.array([1000.])), knots) @ spline_beta
        return float(np.exp(log_cost - log_cost_reference)[0])

    return {population: relative(population) for population in CURVE_REPORT_SIZES}, np.exp(knots)


def curve_upper_end() -> None:
    """How many large municipalities and statutory cities hold up the upper end of the cost curve,
    and the curve without them."""
    rows = costs.build()
    usable = [row for row in rows if row["complete"] and row["net"] > 0]
    inhabitants = np.array([row["population"] for row in usable])
    statutory = np.array([row["statutory_city"] for row in usable])
    for limit in (10000, 20000, 50000, 100000):
        print(f"from {limit:>7,} inhabitants: {np.sum(inhabitants >= limit):>3} municipalities, of which statutory cities {np.sum((inhabitants >= limit) & statutory)}")
    print("Vorarlberg largest:", sorted([(round(row["population"]), row["gkz"]) for row in usable if row["state"] == "8"])[-3:])
    print("statutory cities n", statutory.sum(), "smallest", min(row["population"] for row in usable if row["statutory_city"]))

    variants = (
        ("as costs.py", usable, {}),
        ("without statutory cities", [row for row in usable if not row["statutory_city"]], {}),
        ("without log area", usable, {"drop_area": True}),
        ("without municipalities from 50,000", [row for row in usable if row["population"] < 50000], {}),
    )
    for name, sel, options in variants:
        relative_cost, knots = _relative_curve(sel, **options)
        print(f"{name}: n {len(sel)}, knots {[round(knot) for knot in knots]}, " + ", ".join(f"c({population})={value:.2f}" for population, value in relative_cost.items()))


def main() -> None:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        for title, check in (("Styria with size trends", styria_size_trends), ("State placebo, core administration", state_placebo_core),
                             ("State placebo, ordinary spending", state_placebo_ordinary), ("Turnout with size trends", turnout_size_trends),
                             ("Upper end of the cost curve", curve_upper_end)):
            print(f"\n== {title}")
            check()
    text = "Sensitivity checks (sensitivity.py)\n" + buffer.getvalue()
    print(text)
    (paths.DERIVED / "sensitivity.txt").write_text(text)


if __name__ == "__main__":
    sys.exit(main())
