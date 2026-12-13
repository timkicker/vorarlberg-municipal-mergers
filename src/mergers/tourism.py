"""Tourism, second homes and altitude in the cost curve and in the elected-bodies model.

1. Adds altitude to the cost curve of costs.py and compares the curves.
2. Checks whether the Vorarlberg residuals of that curve go with overnight stays
   or second homes.
3./4. Adds overnight stays and second homes to the curve of the elected bodies
   (organ_curve.py) and compares the savings per partition.

Reads data/raw/altitude_municipalities_2020.csv, data/raw/vbg_overnight_stays.csv,
data/raw/vbg_residence_type.csv, data/raw/vbg_population_fag.csv,
data/derived/pareto_partitions.csv, data/derived/fag_units.csv and the inputs of costs.build.
Writes data/derived/tourism.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import base_amount
from mergers import costs
from mergers import elected_bodies
from mergers import organ_curve
from mergers import paths

N_BOOT = 2000
SEED = 12345
SIZES = (300, 500, 2000, 5000, 10000)
CURVE_YEARS = range(2016, 2020)  # the years of the cost curve
COL_ALTITUDE = "altitude_centre"  # altitude of the population centre, column in altitude_municipalities_2020.csv (EU-DEM 25 m via opentopodata.org)
# Columns of vbg_overnight_stays.csv (overnight stays, open data of the state of Vorarlberg)
COL_YEAR = "berichtsjahr"  # reference year
COL_NIGHTS = "naechtigungen"  # overnight stays
# Columns and values of vbg_residence_type.csv (population by type of residence, open data of the state of Vorarlberg)
COL_RES_YEAR = "jahr"  # year
COL_SEX = "geschlecht"  # sex
SEXES = ("männlich", "weiblich")  # values of COL_SEX for male and female
COL_RES_TYPE = "wohnsitzqualitaet"  # type of residence
COL_RES_POPULATION = "bevoelkerung"  # persons
MAIN_RESIDENCE = "Hauptwohnsitz"  # value of COL_RES_TYPE, main residence
FURTHER_RESIDENCE = "weiterer Wohnsitz"  # value of COL_RES_TYPE, further residence


def altitude() -> dict:
    """Altitude of the population centre in metres by municipality code."""
    with open(paths.RAW / "altitude_municipalities_2020.csv") as f:
        return {row["gkz"]: float(row[COL_ALTITUDE]) for row in csv.DictReader(f)}


def overnight_stays(years) -> dict:
    """Mean overnight stays per year over the given years, by municipality code."""
    totals = collections.defaultdict(float)
    with open(paths.RAW / "vbg_overnight_stays.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, delimiter=";"):
            if int(row[COL_YEAR]) in years:
                totals[row["gkz"]] += float(row[COL_NIGHTS] or 0)
    return {code: total / len(years) for code, total in totals.items()}


def second_homes(years) -> dict:
    """Municipality code -> further residences per main residence, mean over years."""
    persons = collections.defaultdict(lambda: collections.defaultdict(float))
    with open(paths.RAW / "vbg_residence_type.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, delimiter=";"):
            # rows by sex only; rows with sex "-" are left out
            if row[COL_RES_YEAR] in years and row[COL_SEX] in SEXES:
                persons[(row["gkz"], row[COL_RES_YEAR])][row[COL_RES_TYPE]] += float(row[COL_RES_POPULATION].replace(",", "."))
    ratios = collections.defaultdict(list)
    for (code, _year), by_type in persons.items():
        if by_type[MAIN_RESIDENCE] > 0:
            ratios[code].append(by_type[FURTHER_RESIDENCE] / by_type[MAIN_RESIDENCE])
    # only municipalities with data in every year
    return {code: float(np.mean(values)) for code, values in ratios.items() if len(values) == len(years)}


def curve_data(rows, altitudes):
    """Rows of costs.build used for the net curve, and the data dict of costs.design plus altitude."""
    kept = [row for row in rows if row["complete"] and row["net"] > 0 and row["gkz"] in altitudes]
    return kept, {
        "y": np.log(np.array([row["net"] / row["population"] for row in kept])),
        "x": np.log(np.array([row["population"] for row in kept])),
        "area": np.array([row["area_km2"] for row in kept]),
        "city": np.array([row["statutory_city"] for row in kept]),
        "state": np.array([row["state"] for row in kept]),
        "altitude": np.array([altitudes[row["gkz"]] / 100 for row in kept]),  # altitude in 100 m
    }


def design(curve_inputs, knots, with_altitude):
    """Design matrix of costs.design, with altitude as a last column if asked for."""
    X = costs.design(curve_inputs, knots)  # design matrix (statistics convention)
    if with_altitude:
        return np.column_stack([X, curve_inputs["altitude"]])
    return X


def fit(curve_inputs, knots, with_altitude):
    beta, *_ = np.linalg.lstsq(design(curve_inputs, knots, with_altitude), curve_inputs["y"], rcond=None)
    return beta


def relative_curve(beta, grid, knots):
    """Size curve relative to costs.REFERENCE_POPULATION inhabitants, in logs."""
    curve = costs.curve(beta, grid, knots)
    return curve - curve[np.searchsorted(grid, np.log(costs.REFERENCE_POPULATION))]


def relative_cost_at(grid, log_curve, inhabitants):
    """Relative cost per inhabitant at the given size, read off a curve in logs."""
    return float(np.exp(np.interp(np.log(inhabitants), grid, log_curve)))


def altitude_section(rows, altitudes) -> tuple[list, dict]:
    """Section 1: cost curve with and without altitude.

    Returns the lines and the residuals of the curve without altitude by municipality code.
    """
    kept, curve_inputs = curve_data(rows, altitudes)
    knots = np.quantile(curve_inputs["x"], costs.KNOT_QUANTILES)
    grid = np.linspace(curve_inputs["x"].min(), curve_inputs["x"].max(), costs.GRID_POINTS)
    lines = [f"1. Cost curve net, all of Austria, n {len(kept)}, altitude in 100 m"]
    results = {}
    for with_altitude in (False, True):
        beta = fit(curve_inputs, knots, with_altitude)
        point_curve = relative_curve(beta, grid, knots)
        rng = np.random.default_rng(SEED)
        bootstrap_points = []
        bootstrap_flats = []
        bootstrap_altitude = []
        for _ in range(N_BOOT):
            sample = rng.integers(0, len(kept), len(kept))
            sample_data = {key: values[sample] for key, values in curve_inputs.items()}
            beta_draw = fit(sample_data, knots, with_altitude)
            curve_draw = relative_curve(beta_draw, grid, knots)
            bootstrap_points.append([relative_cost_at(grid, curve_draw, size) for size in SIZES])
            bootstrap_flats.append(costs.summary(curve_draw, grid)["flat_from_pop"])
            if with_altitude:
                bootstrap_altitude.append(beta_draw[-1])
        bootstrap_points = np.array(bootstrap_points)
        flat = costs.summary(point_curve, grid)["flat_from_pop"]
        point_costs = [relative_cost_at(grid, point_curve, size) for size in SIZES]
        results[with_altitude] = (point_costs, flat)
        if with_altitude:
            label = "with altitude"
            altitude_text = (f" altitude {beta[-1]:+.4f} log per 100 m "
                             f"[{np.percentile(bootstrap_altitude, 2.5):+.4f}, {np.percentile(bootstrap_altitude, 97.5):+.4f}]")
        else:
            label = "without altitude (as costs.py)"
            altitude_text = ""
        lines.append(f"  {label}:" + altitude_text)
        for column, size in enumerate(SIZES):
            lines.append(f"    {size:>6,} inhabitants: {point_costs[column]:.3f} "
                         f"({np.percentile(bootstrap_points[:, column], 2.5):.3f} to {np.percentile(bootstrap_points[:, column], 97.5):.3f})")
        lines.append(f"    doubling saves < 5 % from {flat:,.0f} inhabitants, bootstrap 95 % "
                     f"{np.nanpercentile(bootstrap_flats, 2.5):,.0f} to {np.nanpercentile(bootstrap_flats, 97.5):,.0f}")
    position_500 = SIZES.index(500)
    change_at_500 = (results[True][0][position_500] - results[False][0][position_500]) * 100
    change_of_threshold = results[True][1] / results[False][1] - 1
    lines.append(f"  change from altitude: 500 inhabitants {change_at_500:+.1f} percentage points, threshold {change_of_threshold:+.1%}")
    lines.append("")
    beta = fit(curve_inputs, knots, False)
    residuals = curve_inputs["y"] - design(curve_inputs, knots, False) @ beta
    return lines, {row["gkz"]: residual for row, residual in zip(kept, residuals)}


def residuals_section(rows, residuals) -> list:
    """Section 2: Vorarlberg residuals against overnight stays and second homes."""
    pop = {row["gkz"]: row["population"] for row in rows if row["complete"]}
    stays = overnight_stays(CURVE_YEARS)
    further = second_homes([str(year) for year in CURVE_YEARS])
    codes = [code for code in residuals if code.startswith("8") and code in further]
    residual_values = np.array([residuals[code] for code in codes])
    lines = [f"2. Vorarlberg residuals of the curve without altitude, n {len(codes)}"]
    rng = np.random.default_rng(SEED)
    covariates = (
        ("log(1 + overnight stays per inhabitant), 2016-19", np.log1p(np.array([stays.get(code, 0.0) / pop[code] for code in codes]))),
        ("further residences per main residence, 2016-19", np.array([further[code] for code in codes])),
    )
    for label, x in covariates:
        slope = np.polyfit(x, residual_values, 1)[0]
        bootstrap_slopes = []
        for _ in range(N_BOOT):
            sample = rng.integers(0, len(codes), len(codes))
            # a draw without spread in x has no slope
            if x[sample].std() > 0:
                bootstrap_slopes.append(np.polyfit(x[sample], residual_values[sample], 1)[0])
        lines.append(f"  {label}: correlation {np.corrcoef(x, residual_values)[0, 1]:+.2f}, slope {slope:+.3f} "
                     f"[{np.percentile(bootstrap_slopes, 2.5):+.3f}, {np.percentile(bootstrap_slopes, 97.5):+.3f}], "
                     f"mean {x.mean():.2f}, maximum {x.max():.2f}")
    lines.append("")
    return lines


def units():
    """Partition -> list of merged units, each a list of municipality codes (from fag_units.csv)."""
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    code_by_name = {name: code for code, name in names.items()}
    out = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        members = [code_by_name[member] for member in row["members"].split(";")]
        if len(members) > 1:
            out[row["partition"]].append(members)
    return out


def ols(X, y):
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return beta


def savings(predict, pop, covariates, merged_units_by_cut):
    """Savings per partition in m EUR: predicted cost of the predecessors minus that of the unit.

    The unit's covariates are the population-weighted means of its predecessors.
    """
    out = {}
    for cut, merged_units in merged_units_by_cut.items():
        total = 0.0
        for members in merged_units:
            inhabitants = sum(pop[code] for code in members)
            covariate_count = len(covariates[members[0]])
            unit_covariates = [sum(pop[code] * covariates[code][column] for code in members) / inhabitants
                               for column in range(covariate_count)]
            predecessors = sum(predict(pop[code], covariates[code]) for code in members)
            total += predecessors - predict(inhabitants, unit_covariates)
        out[cut] = total / 1e6
    return out


def piecewise_model(beta):
    """Piecewise log-log curve of organ_curve.py, with tourism covariates when beta has two more entries."""
    knots = len(organ_curve.KNOTS)

    def predict(population, covariates):
        log_cost = (organ_curve.design(population) @ beta[:knots + 2])[0]
        if len(beta) > knots + 2:
            log_cost += beta[knots + 2] * covariates[0] + beta[knots + 3] * covariates[1]
        return float(np.exp(log_cost))
    return predict


def log_log_model(beta):
    def predict(population, covariates):
        return float(np.exp(beta[0] + beta[1] * np.log(population)))
    return predict


def log_log_covariate_model(beta):
    def predict(population, covariates):
        return float(np.exp(beta[0] + beta[1] * np.log(population) + beta[2] * covariates[0] + beta[3] * covariates[1]))
    return predict


def elected_bodies_section() -> list:
    """Sections 3 and 4: elected-bodies model with tourism covariates and the savings per partition."""
    organs = elected_bodies.net_spending_elected_bodies()
    pop = base_amount.fag_population(2024)
    stays = overnight_stays([2023])
    further = second_homes(["2024"])
    all_codes = [code for code in pop]
    covariates_by_code = {code: (stays.get(code, 0.0) / pop[code], further.get(code, float("nan"))) for code in all_codes}
    missing_residences = [code for code in all_codes if np.isnan(covariates_by_code[code][1])]
    codes = [code for code in organs if code in pop and not np.isnan(covariates_by_code[code][1])]
    population = np.array([pop[code] for code in codes])
    cost = np.array([organs[code] for code in codes])
    covariates = np.array([covariates_by_code[code] for code in codes])
    merged_units = units()
    runs = {}
    runs["piecewise, main model"] = piecewise_model(ols(organ_curve.design(population), np.log(cost)))
    runs["log-log, main model"] = log_log_model(ols(np.column_stack([np.ones_like(population), np.log(population)]), np.log(cost)))
    beta_piecewise = ols(np.column_stack([organ_curve.design(population), covariates]), np.log(cost))
    runs["piecewise with covariates"] = piecewise_model(beta_piecewise)
    beta_log = ols(np.column_stack([np.ones_like(population), np.log(population), covariates]), np.log(cost))
    runs["log-log with covariates"] = log_log_covariate_model(beta_log)
    top_quarter = np.quantile(covariates[:, 0], 0.75)
    keep = covariates[:, 0] < top_quarter
    runs["piecewise without the top quarter of overnight stays"] = piecewise_model(
        ols(organ_curve.design(population[keep]), np.log(cost[keep])))
    runs["log-log without the top quarter of overnight stays"] = log_log_model(
        ols(np.column_stack([np.ones(keep.sum()), np.log(population[keep])]), np.log(cost[keep])))
    lines = [f"3./4. Elected bodies 2024, n {len(codes)}; covariates overnight stays 2023 per inhabitant, further residences 2024 per main residence"]
    lines.append(f"  municipalities without residence data: {missing_residences}")
    knots = len(organ_curve.KNOTS)
    lines.append(f"  piecewise with covariates: overnight stays per inhabitant {beta_piecewise[knots + 2]:+.4f}, "
                 f"further residences per main residence {beta_piecewise[knots + 3]:+.3f}")
    lines.append(f"  log-log with covariates: elasticity {beta_log[1]:.3f}, overnight stays per inhabitant {beta_log[2]:+.4f}, "
                 f"further residences per main residence {beta_log[3]:+.3f}")
    lines.append(f"  top quarter of overnight stays: from {top_quarter:.1f} per inhabitant, {int((~keep).sum())} municipalities left out")
    cuts = list(merged_units)
    lines.append("  Savings m | " + " | ".join(cuts))
    # municipalities without residence data are predicted with 0 further residences
    prediction_covariates = {}
    for code in all_codes:
        stays_per_inhabitant, further_per_main = covariates_by_code[code]
        prediction_covariates[code] = (stays_per_inhabitant, 0.0 if np.isnan(further_per_main) else further_per_main)
    for label, predict in runs.items():
        result = savings(predict, pop, prediction_covariates, merged_units)
        lines.append(f"  {label} | " + " | ".join(f"{result[cut]:.2f}" for cut in cuts))
    lines.append("  (municipalities without residence data enter the prediction of the covariate runs with 0 further residences)")
    return lines


def main() -> None:
    rows = costs.build()
    altitudes = altitude()
    lines = ["Tourism, second homes and altitude (tourism.py)", ""]
    altitude_lines, residuals = altitude_section(rows, altitudes)
    lines += altitude_lines
    lines += residuals_section(rows, residuals)
    lines += elected_bodies_section()
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "tourism.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
