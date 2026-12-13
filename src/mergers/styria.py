"""Backtest: did the Styrian mergers of 1 January 2015 lower administrative costs?

Builds the 2015 units from the municipal borders of 2014 and 2015, adds up the
net and gross cost of core administration of their predecessors and estimates
the effect of a merger with unit and year fixed effects and a bootstrap over
units.

Reads data/raw/boundaries_statat_at_{2014,2015}.geojson, data/raw/gemua_at_YEAR.csv,
data/raw/gemhh_at_2000_2019.csv and data/derived/cost_curve_net.csv.
Writes data/derived/styria.txt.
"""

import collections
import csv
import json
import sys
from typing import NamedTuple

import numpy as np
import shapely
from shapely.geometry import shape

from mergers.source_columns import COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_REVENUE, COL_SPENDING, COL_SUBSECTION, COL_STATAT_YEAR
from mergers.costs import CORE
from mergers import paths

# 2015, the year of the reform, is left out of the comparison
PRE = (2010, 2011, 2012, 2013, 2014)
POST = (2016, 2017, 2018, 2019)
YEARS = PRE + POST
REF = 2014  # reference year of the event study
GRAZ = "60101"  # the state capital, left out of the panel
SPLIT_SHARE = 0.95  # a predecessor with less of its area inside its unit counts as split
N_BOOT = 2000
SEED = 12345
OTHER_STATES_MAX_INHABITANTS = 10000  # size limit of the second control group
EXCLUDED_STATE_PREFIXES = "69"  # first digit of the municipality code: 6 Styria, 9 Vienna


class CoreYear(NamedTuple):
    """Core administration of a unit in one year; panel() picks the cost by position, 0 net or 1 gross."""

    net: float
    gross: float
    population: float


def core_year(core_costs: dict, population: dict, code: str, year: int) -> CoreYear:
    """Net and gross core cost and population of one municipality in one year."""
    net, gross = core_costs[(code, year)]
    return CoreYear(net, gross, population[(code, year)])


def polygons(year: int, prefix: str) -> dict:
    """Municipality code -> polygon, for the codes that start with prefix."""
    geojson = json.loads((paths.RAW / f"boundaries_statat_at_{year}.geojson").read_text())
    result = {}
    for feature in geojson["features"]:
        code = feature["properties"]["g_id"]
        if code.startswith(prefix):
            result[code] = shape(feature["geometry"])
    return result


def predecessor_mapping_2014() -> tuple[dict, dict]:
    """2014 code -> (2015 code, share of its area in that unit), and the 2015 polygons.

    Each municipality of 2014 goes to the unit of 2015 that holds the largest part of its area.
    """
    polygons_2014 = polygons(2014, "6")
    polygons_2015 = polygons(2015, "6")
    codes_2015 = list(polygons_2015)
    tree = shapely.STRtree([polygons_2015[code] for code in codes_2015])
    code_map = {}
    for code_2014, polygon in polygons_2014.items():
        overlaps = []
        for index in tree.query(polygon):
            code_2015 = codes_2015[index]
            overlaps.append((code_2015, polygon.intersection(polygons_2015[code_2015]).area))
        best_code, best_area = max(overlaps, key=lambda overlap: overlap[1])
        code_map[code_2014] = (best_code, best_area / polygon.area)
    return code_map, polygons_2015


def _empty_costs() -> list[float]:
    return [0.0, 0.0]


def core_costs_and_population() -> tuple[dict, dict]:
    """(municipality code, year) -> [net core, gross core], (municipality code, year) -> population."""
    core_costs = collections.defaultdict(_empty_costs)
    for year in YEARS:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            key = (row[COL_MUNICIPALITY_CODE], year)
            if row[COL_SUBSECTION].removeprefix("VAUAB-") in CORE:
                spending = float(row[COL_SPENDING])
                revenue = float(row[COL_REVENUE])
                core_costs[key][0] += spending - revenue
                core_costs[key][1] += spending
            else:
                core_costs[key]  # registers the municipality-year even without core administration
    population = {}
    for row in csv.DictReader((paths.RAW / "gemhh_at_2000_2019.csv").open(encoding="utf-8"), delimiter=";"):
        year = int(row[COL_STATAT_YEAR].removeprefix("A10-"))
        if year in YEARS:
            population[(row[COL_MUNICIPALITY_CODE], year)] = float(row[COL_INHABITANTS])
    return core_costs, population


def twfe(y: np.ndarray, X: np.ndarray, unit: np.ndarray, w: np.ndarray | None = None) -> np.ndarray:
    """OLS with unit fixed effects on a balanced panel, by demeaning within units.

    y: outcome, X: regressors (statistics convention), unit: unit index per row.
    w: optional weights that are constant within a unit (weighted least squares).
    """
    def demean(values):
        values = np.asarray(values, float)
        unit_sums = np.zeros((unit.max() + 1,) + values.shape[1:])
        np.add.at(unit_sums, unit, values)
        unit_sizes = np.bincount(unit).reshape((-1,) + (1,) * (values.ndim - 1))
        return values - (unit_sums / unit_sizes)[unit]

    weight_roots = np.ones(len(y)) if w is None else np.sqrt(w)
    beta, *_ = np.linalg.lstsq(demean(X) * weight_roots[:, None], demean(y) * weight_roots, rcond=None)
    return beta


def panel(units: list[dict], col: int, group_fe: bool, years: tuple = YEARS, ref: int = REF):
    """Stack a balanced panel. units: dicts with id, treated, group and core[year], a CoreYear.

    col picks net (0) or gross (1) cost. Returns the log cost per inhabitant, the unit index,
    the design of the difference in differences and that of the event study.
    """
    rows = [(index, unit, year) for index, unit in enumerate(units) for year in years]
    unit_index = np.array([index for index, _, _ in rows])
    row_year = np.array([year for _, _, year in rows])
    treated = np.array([unit["treated"] for _, unit, _ in rows], float)
    log_cost = np.log(np.array([unit["core"][year][col] / unit["core"][year].population for _, unit, year in rows]))
    # year effects, the first year is the base; with group_fe one set per size group
    if group_fe:
        group = np.array([unit["group"] for _, unit, _ in rows])
        year_effects = []
        for group_id in sorted(set(group)):
            for year in years[1:]:
                year_effects.append(((group == group_id) & (row_year == year)).astype(float))
    else:
        year_effects = [(row_year == year).astype(float) for year in years[1:]]
    did = treated * np.isin(row_year, POST)
    event_dummies = [treated * (row_year == year) for year in years if year != ref]
    did_design = np.column_stack([did] + year_effects)
    event_design = np.column_stack(event_dummies + year_effects)
    return log_cost, unit_index, did_design, event_design


def bootstrap_did(units: list[dict], col: int, group_fe: bool, rng, years: tuple = YEARS, ref: int = REF, weighted: bool = False) -> dict:
    """Effect and event study with 95 % ranges from a bootstrap that draws whole units."""
    log_cost, unit_index, did_design, event_design = panel(units, col, group_fe, years, ref)
    n_years = len(years)
    weights = np.repeat([unit["core"][REF].population for unit in units], n_years) if weighted else None
    effect = twfe(log_cost, did_design, unit_index, weights)[0]
    event_effects = twfe(log_cost, event_design, unit_index, weights)[: n_years - 1]
    n_units = len(units)
    effect_draws, event_draws = [], []
    for _ in range(N_BOOT):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit, n_years rows each
        rows = (pick[:, None] * n_years + np.arange(n_years)).ravel()
        drawn_unit_index = np.repeat(np.arange(n_units), n_years)
        drawn_weights = None if weights is None else weights[rows]
        effect_draws.append(twfe(log_cost[rows], did_design[rows], drawn_unit_index, drawn_weights)[0])
        event_draws.append(twfe(log_cost[rows], event_design[rows], drawn_unit_index, drawn_weights)[: n_years - 1])
    event_draws = np.array(event_draws)
    return {
        "b": effect,
        "lo": np.percentile(effect_draws, 2.5),
        "hi": np.percentile(effect_draws, 97.5),
        "es": event_effects,
        "es_lo": np.percentile(event_draws, 2.5, 0),
        "es_hi": np.percentile(event_draws, 97.5, 0),
        "years": years,
        "ref": ref,
    }


def _stable_codes(core_costs: dict) -> set:
    """Municipality codes with accounts in every year of YEARS."""
    codes_by_year = [{code for (code, year) in core_costs if year == wanted} for wanted in YEARS]
    return set.intersection(*codes_by_year)


def others_all(core_costs: dict, population: dict) -> list[dict]:
    """All municipalities outside Styria and Vienna without a change of area 2010 to 2019, any size."""
    keep = []
    for code in _stable_codes(core_costs):
        if code[0] not in EXCLUDED_STATE_PREFIXES and all((code, year) in population for year in YEARS):
            keep.append(code)
    units = []
    for code in sorted(keep):
        values = {year: core_year(core_costs, population, code, year) for year in YEARS}
        units.append({"id": code, "core": values})
    return units


def _per_inhabitant(units: list[dict], years: tuple) -> float:
    """Net core cost per inhabitant, summed over units and years."""
    cost = sum(unit["core"][year].net for unit in units for year in years)
    inhabitants = sum(unit["core"][year].population for unit in units for year in years)
    return cost / inhabitants


def _elected_bodies_net() -> tuple[dict, list[int]]:
    """(municipality code, year) -> net spending on subsection 000, and the years with accounts."""
    elected_bodies = collections.defaultdict(float)
    years = [year for year in range(2010, 2020) if (paths.RAW / f"gemua_at_{year}.csv").exists()]
    for year in years:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            if row[COL_SUBSECTION].removeprefix("VAUAB-") == "000":
                elected_bodies[(row[COL_MUNICIPALITY_CODE], year)] += float(row[COL_SPENDING]) - float(row[COL_REVENUE])
    return elected_bodies, years


def describe(units: list[dict], rest: list[dict]) -> list[str]:
    """Descriptive sums that show where the difference between the control groups comes from.
    Net core administration per inhabitant as sum over units and years."""
    before = (2010, 2011, 2012, 2013)
    after = POST
    groups = (
        ("Styria, merged", [unit for unit in units if unit["treated"]]),
        ("Styria, unchanged", [unit for unit in units if not unit["treated"]]),
        ("rest of Austria without Vienna, without change of area", rest),
    )
    out = ["\nDescriptive: net core administration costs per inhabitant, sum over units and years, 2010-2013 against 2016-2019"]
    for name, group in groups:
        cost_before = _per_inhabitant(group, before)
        cost_after = _per_inhabitant(group, after)
        population_after = sum(unit["core"][year].population for unit in group for year in after)
        population_before = sum(unit["core"][year].population for unit in group for year in before)
        growth = population_after / population_before - 1
        out.append(f"  {name} (n = {len(group)}): population {growth:+.1%}, per inhabitant {cost_before:.0f} -> {cost_after:.0f} EUR, {cost_after / cost_before - 1:+.1%}")
    elected_bodies, years = _elected_bodies_net()
    out.append("  Subsection 000 (elected bodies), net, m EUR, sum over the units of the panel:")
    for name, group in groups[:2]:
        values = []
        for year in years:
            # before the reform the unit is the sum of its predecessors
            codes = []
            for unit in group:
                codes += [code for code, _ in unit["predecessors"]] if year < 2015 else [unit["id"]]
            values.append(f"{year}: {sum(elected_bodies[(code, year)] for code in codes) / 1e6:.1f}")
        out.append(f"    {name}: " + "  ".join(values))
    return out


def predecessors(code_map: dict) -> dict:
    """2015 code -> list of (2014 code, share of its area in the unit), from mapping()."""
    result = collections.defaultdict(list)
    for code_2014, (code_2015, share) in code_map.items():
        result[code_2015].append((code_2014, share))
    return result


def split_units(units_2015: dict) -> set:
    """Units with a predecessor of which less than SPLIT_SHARE of the area lies inside them."""
    return {code for code, members in units_2015.items() if any(share < SPLIT_SHARE for _, share in members)}


def merged_in_2013(units_2015: dict, core_costs: dict) -> set:
    """Units with a predecessor that has no accounts for 2012, because it was formed by a merger in 2013."""
    early = set()
    for code_2015, members in units_2015.items():
        if any((code, 2012) not in core_costs for code, _ in members):
            early.add(code_2015)
    return early


def styrian_units(units_2015: dict, core_costs: dict, population: dict) -> tuple[list[dict], collections.Counter]:
    """The Styrian panel units and the count of units left out, by reason.

    Before the reform the accounts of the predecessors are added up.
    """
    split = split_units(units_2015)
    early = merged_in_2013(units_2015, core_costs)
    units, dropped = [], collections.Counter()
    for code_2015, members in sorted(units_2015.items()):
        if code_2015 == GRAZ:
            dropped["Graz"] += 1
            continue
        if code_2015 in early:
            dropped["2013"] += 1
            continue
        values = {}
        complete = True
        for year in YEARS:
            codes = [code for code, _ in members] if year in PRE else [code_2015]
            if not all((code, year) in core_costs and (code, year) in population for code in codes):
                complete = False
                break
            net = sum(core_costs[(code, year)][0] for code in codes)
            gross = sum(core_costs[(code, year)][1] for code in codes)
            inhabitants = sum(population[(code, year)] for code in codes)
            values[year] = CoreYear(net, gross, inhabitants)
        if not complete:
            dropped["data missing"] += 1
            continue
        # the log of a net cost of zero or below is not defined
        if any(value.net <= 0 for value in values.values()):
            dropped["net <= 0"] += 1
            continue
        units.append({
            "id": code_2015,
            "treated": len(members) >= 2,
            "split": code_2015 in split,
            "predecessors": [(code, population[(code, REF)]) for code, _ in members],
            "core": values,
        })
    return units, dropped


def other_state_units(core_costs: dict, population: dict) -> list[dict]:
    """Second control group: unchanged municipalities of the other states except Vienna, below the size limit."""
    others = []
    for code in sorted(_stable_codes(core_costs)):
        if code[0] in EXCLUDED_STATE_PREFIXES:
            continue
        if not all((code, year) in population for year in YEARS):
            continue
        if population[(code, REF)] >= OTHER_STATES_MAX_INHABITANTS:
            continue
        values = {year: core_year(core_costs, population, code, year) for year in YEARS}
        if all(value.net > 0 for value in values.values()):
            others.append({"id": code, "treated": False, "split": False, "predecessors": [], "core": values})
    return others


def assign_size_terciles(units: list[dict]) -> np.ndarray:
    """Set unit["group"] to the size tercile by population in REF; returns the two bounds."""
    bounds = np.quantile([unit["core"][REF].population for unit in units], [1 / 3, 2 / 3])
    for unit in units:
        unit["group"] = int(np.searchsorted(bounds, unit["core"][REF].population))
    return bounds


def cost_curve_prediction(units: list[dict]) -> float:
    """Mean change of log net cost per inhabitant that the cross-section cost curve predicts for the treated units."""
    curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)

    def log_cost(population):
        return np.interp(np.log(population), np.log(curve[:, 0]), np.log(curve[:, 1]))

    predictions = []
    for unit in units:
        if unit["treated"]:
            populations = np.array([inhabitants for _, inhabitants in unit["predecessors"]])
            # cost per inhabitant of the predecessors, weighted by population
            before = np.log(np.sum(populations * np.exp(log_cost(populations))) / populations.sum())
            predictions.append(log_cost(populations.sum()) - before)
    return float(np.mean(predictions))


def estimation_runs(units: list[dict], all_units: list[dict], others: list[dict]) -> list[tuple]:
    """(name, units, column, year effects by size tercile, keyword arguments of boot) for every run."""
    runs = [
        ("Main: net, Styrian control", units, 0, False),
        ("Check: gross, Styrian control", units, 1, False),
        ("Check: net, without split predecessors", [unit for unit in units if not unit["split"]], 0, False),
        ("Check: net, combined control group, year x size tercile", all_units, 0, True),
        # shows why the two control groups disagree
        ("Placebo: Styrian controls against other states, net, year x size tercile",
         [dict(unit, treated=True) for unit in all_units if unit["id"].startswith("6") and not unit["treated"]] + others, 0, True),
    ]
    runs = [(*run, {}) for run in runs]
    # without 2014, in which the merging municipalities may already have changed their spending
    without_2014 = {"years": tuple(year for year in YEARS if year != 2014), "ref": 2013}
    treated_only = [unit for unit in units if unit["treated"]]
    runs += [
        ("Main without 2014 (before 2010 to 2013)", units, 0, False, without_2014),
        ("Combined control group without 2014", all_units, 0, True, without_2014),
        ("Control other states only", treated_only + others, 0, True, {}),
        ("Control other states only without 2014", treated_only + others, 0, True, without_2014),
        ("Main weighted by population 2014", units, 0, False, {"weighted": True}),
    ]
    return runs


def format_run(name: str, units: list[dict], result: dict) -> list[str]:
    effect, low, high = result["b"], result["lo"], result["hi"]
    lines = [f"\n{name} (n = {len(units)})"]
    lines.append(f"  Effect log {effect:+.3f}  95 % [{low:+.3f}, {high:+.3f}]  i.e. {np.expm1(effect):+.1%} ({np.expm1(low):+.1%} to {np.expm1(high):+.1%})")
    years = [year for year in result["years"] if year != result["ref"]]
    event_years = zip(years, result["es"], result["es_lo"], result["es_hi"])
    lines.append(f"  Event study (reference {result['ref']}): " + "  ".join(f"{year}: {value:+.3f} [{year_low:+.3f}, {year_high:+.3f}]" for year, value, year_low, year_high in event_years))
    return lines


def main() -> None:
    code_map, polygons_2015 = predecessor_mapping_2014()
    core_costs, population = core_costs_and_population()
    units_2015 = predecessors(code_map)
    split = split_units(units_2015)
    lines = [f"2014: {len(code_map)} municipalities, 2015: {len(polygons_2015)} units, without predecessor: {sorted(set(polygons_2015) - set(units_2015))}"]
    lines.append(f"Units with a split predecessor (< {SPLIT_SHARE:.0%} of area): {len(split)}")
    lines.append(f"Units with a change of area in 2013: {sorted(merged_in_2013(units_2015, core_costs))}")
    units, dropped = styrian_units(units_2015, core_costs, population)
    lines.append(f"Units in panel {len(units)}, treated {sum(unit['treated'] for unit in units)}, control {sum(not unit['treated'] for unit in units)}, dropped {dict(dropped)}")

    others = other_state_units(core_costs, population)
    all_units = units + others
    bounds = assign_size_terciles(all_units)
    lines.append(f"Second control group: {len(others)} municipalities of other states, bounds of the size terciles {bounds[0]:,.0f} and {bounds[1]:,.0f} inhabitants")

    prediction = cost_curve_prediction(units)
    lines.append(f"Cost curve prediction for the treated units: log {prediction:+.3f}, i.e. {np.expm1(prediction):+.1%}")

    rng = np.random.default_rng(SEED)
    for name, run_units, col, group_fe, options in estimation_runs(units, all_units, others):
        result = bootstrap_did(run_units, col, group_fe, rng, **options)
        lines += format_run(name, run_units, result)
    lines += describe(units, others_all(core_costs, population))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
