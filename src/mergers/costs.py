"""Administrative cost function for all Austrian municipalities, 2016 to 2019.

Regresses the log of core administration cost per inhabitant on a natural cubic
spline in log population, log area, a statutory city dummy and state fixed
effects, and bootstraps the size curve.

Reads data/raw/gemua_at_2016.csv to gemua_at_2019.csv, data/raw/gemhh_at_2000_2019.csv
and data/raw/boundaries_statat_at_2018.geojson.
Writes data/derived/administration_2016_2019.csv, data/derived/cost_curve_net.csv,
data/derived/cost_curve_gross.csv and data/derived/cost_function.txt.
"""

import collections
import csv
import json
import sys

import numpy as np
from mergers.source_columns import COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_REVENUE, COL_SPENDING, COL_SUBSECTION, COL_STATAT_YEAR
from shapely.geometry import shape
from mergers import paths

YEARS = (2016, 2017, 2018, 2019)
# core administration: sub-sections 000 to 034 and 091
CORE = {f"{i:03d}" for i in range(0, 35)} | {"091"}
REFERENCE_POPULATION = 1000  # the curve is reported relative to a municipality of this size
KNOT_QUANTILES = [0, 0.25, 0.5, 0.75, 1]
GRID_POINTS = 400
SAVING_THRESHOLD = 0.95  # "flat" once doubling the size cuts cost per inhabitant by less than 5 %
REPORT_SIZES = (300, 500, 1000, 2000, 3000, 5000, 10000, 20000, 50000, 100000)
VIENNA_PREFIX = "9"  # municipality codes of Vienna start with 9


def subsection_code(s: str) -> str:
    return s.removeprefix("VAUAB-")


def core_administration() -> tuple[dict, dict]:
    """Core administration spending and revenue by municipality code and year."""
    spending = collections.defaultdict(dict)
    revenue = collections.defaultdict(dict)
    for year in YEARS:
        path = paths.RAW / f"gemua_at_{year}.csv"
        for row in csv.DictReader(path.open(encoding="utf-8"), delimiter=";"):
            municipality_code = row[COL_MUNICIPALITY_CODE]
            spending[municipality_code].setdefault(year, 0.0)
            revenue[municipality_code].setdefault(year, 0.0)
            if subsection_code(row[COL_SUBSECTION]) in CORE:
                spending[municipality_code][year] += float(row[COL_SPENDING])
                revenue[municipality_code][year] += float(row[COL_REVENUE])
    return spending, revenue


def inhabitants_by_year() -> dict:
    """Inhabitants by municipality code and year, for YEARS."""
    inhabitants = collections.defaultdict(dict)
    path = paths.RAW / "gemhh_at_2000_2019.csv"
    for row in csv.DictReader(path.open(encoding="utf-8"), delimiter=";"):
        year = int(row[COL_STATAT_YEAR].removeprefix("A10-"))
        if year in YEARS:
            inhabitants[row[COL_MUNICIPALITY_CODE]][year] = float(row[COL_INHABITANTS])
    return inhabitants


def areas_km2() -> dict:
    """Area in square kilometres by municipality code, boundaries of 2018."""
    geo = json.loads((paths.RAW / "boundaries_statat_at_2018.geojson").read_text())
    return {feature["properties"]["g_id"]: shape(feature["geometry"]).area / 1e6 for feature in geo["features"]}


def build() -> list[dict]:
    """One row per municipality outside Vienna with the means over YEARS."""
    spending, revenue = core_administration()
    inhabitants = inhabitants_by_year()
    area = areas_km2()
    # a statutory city is a district of its own, so its district code has only one municipality
    municipalities_per_district = collections.Counter(code[:3] for code in area if not code.startswith(VIENNA_PREFIX))
    rows = []
    for code in sorted(spending):
        if code.startswith(VIENNA_PREFIX):
            continue
        has_spending = all(year in spending[code] for year in YEARS)
        has_inhabitants = all(year in inhabitants[code] for year in YEARS)
        complete = has_spending and has_inhabitants and code in area
        if complete:
            mean_population = np.mean([inhabitants[code][year] for year in YEARS])
            mean_gross = np.mean([spending[code][year] for year in YEARS])
            mean_net = np.mean([spending[code][year] - revenue[code][year] for year in YEARS])
        else:
            mean_population = mean_gross = mean_net = None
        rows.append({
            "gkz": code,
            "complete": complete,
            "population": mean_population,
            "gross": mean_gross,
            "net": mean_net,
            "area_km2": area.get(code),
            "statutory_city": municipalities_per_district[code[:3]] == 1,
            "state": code[0],
        })
    return rows


def natural_spline_basis(x: np.ndarray, knots: np.ndarray) -> np.ndarray:
    """Natural cubic spline basis (Hastie, Tibshirani, Friedman 2009, eq. 5.4 and 5.5).
    len(knots) = K gives K - 1 columns: x and K - 2 nonlinear terms."""
    last = knots[-1]

    def truncated_cubic(j):
        return (np.clip(x - knots[j], 0, None) ** 3 - np.clip(x - last, 0, None) ** 3) / (last - knots[j])

    nonlinear = [truncated_cubic(j) - truncated_cubic(len(knots) - 2) for j in range(len(knots) - 2)]
    return np.column_stack([x] + nonlinear)


def design(data: dict, knots: np.ndarray) -> np.ndarray:
    """Intercept, spline in log population, log area, statutory city, state dummies."""
    states = sorted(set(data["state"]))
    # the first state is the reference category
    state_dummies = np.column_stack([(data["state"] == state).astype(float) for state in states[1:]])
    return np.column_stack([np.ones(len(data["y"])), natural_spline_basis(data["x"], knots), np.log(data["area"]),
                            data["city"].astype(float), state_dummies])


def fit(data: dict, knots: np.ndarray) -> np.ndarray:
    beta, *_ = np.linalg.lstsq(design(data, knots), data["y"], rcond=None)
    return beta


def curve(beta: np.ndarray, grid: np.ndarray, knots: np.ndarray) -> np.ndarray:
    """Size effect only (spline part), up to a constant."""
    return natural_spline_basis(grid, knots) @ beta[1 : len(knots)]


def summary(f: np.ndarray, grid: np.ndarray) -> dict:
    """Population at the minimum of the curve, and the smallest size from which doubling saves less than 5 %."""
    minimum = int(np.argmin(f))
    doubling = np.log(2)
    change_per_doubling = np.interp(grid + doubling, grid, f, right=np.nan) - f  # in logs
    flat = grid[np.where(change_per_doubling > np.log(SAVING_THRESHOLD))[0]]
    return {"min_pop": float(np.exp(grid[minimum])),
            "min_at_edge": minimum in (0, len(grid) - 1),
            "flat_from_pop": float(np.exp(flat[0])) if len(flat) else np.nan}


def estimate(rows: list[dict], var: str, n_boot: int = 2000, seed: int = 12345) -> dict:
    """Fit the cost function for var ("net" or "gross") and bootstrap the size curve."""
    # the logarithm needs a positive cost
    kept = [row for row in rows if row["complete"] and row[var] > 0]
    data = {
        "y": np.log(np.array([row[var] / row["population"] for row in kept])),
        "x": np.log(np.array([row["population"] for row in kept])),
        "area": np.array([row["area_km2"] for row in kept]),
        "city": np.array([row["statutory_city"] for row in kept]),
        "state": np.array([row["state"] for row in kept]),
    }
    knots = np.quantile(data["x"], KNOT_QUANTILES)
    grid = np.linspace(data["x"].min(), data["x"].max(), GRID_POINTS)
    reference = np.searchsorted(grid, np.log(REFERENCE_POPULATION))
    beta = fit(data, knots)
    point_curve = curve(beta, grid, knots)
    rng = np.random.default_rng(seed)
    bootstrap_curves = []
    bootstrap_summaries = []
    for _ in range(n_boot):
        sample = rng.integers(0, len(kept), len(kept))
        beta_draw = fit({key: values[sample] for key, values in data.items()}, knots)
        curve_draw = curve(beta_draw, grid, knots)
        bootstrap_curves.append(curve_draw - curve_draw[reference])
        bootstrap_summaries.append(summary(curve_draw, grid))
    bootstrap_curves = np.array(bootstrap_curves)
    residuals = data["y"] - design(data, knots) @ beta
    r2 = 1 - residuals.var() / data["y"].var()
    return {
        "n": len(kept),
        "dropped": sum(1 for row in rows if row["complete"] and row[var] <= 0),
        "r2": r2,
        "grid": grid,
        "f": point_curve - point_curve[reference],
        "lo": np.percentile(bootstrap_curves, 2.5, 0),
        "hi": np.percentile(bootstrap_curves, 97.5, 0),
        "point": summary(point_curve, grid),
        "boot": bootstrap_summaries,
        "beta_area": beta[len(knots)],
        "beta_city": beta[len(knots) + 1],
    }


def report(var: str, result: dict) -> list[str]:
    """Text lines for one fitted cost function."""
    minima = np.array([s["min_pop"] for s in result["boot"]])
    share_at_edge = np.mean([s["min_at_edge"] for s in result["boot"]])
    flat = np.array([s["flat_from_pop"] for s in result["boot"]])
    point = result["point"]
    lines = [
        f"\n{var}: n {result['n']}, dropped (<= 0) {result['dropped']}, R2 {result['r2']:.3f}, "
        f"log area {result['beta_area']:+.3f}, statutory city {result['beta_city']:+.3f}",
        f"  minimum at {point['min_pop']:,.0f} inhabitants (at the edge: {point['min_at_edge']}), "
        f"bootstrap 95 % {np.percentile(minima, 2.5):,.0f} to {np.percentile(minima, 97.5):,.0f}, share at the edge {share_at_edge:.2f}",
        f"  doubling saves < 5 % from {point['flat_from_pop']:,.0f} inhabitants, "
        f"bootstrap 95 % {np.nanpercentile(flat, 2.5):,.0f} to {np.nanpercentile(flat, 97.5):,.0f}",
        "  cost per inhabitant relative to 1,000 inhabitants (point, 95 %):",
    ]
    for inhabitants in REPORT_SIZES:
        nearest = int(np.argmin(abs(result["grid"] - np.log(inhabitants))))
        # only sizes inside the observed range, where a grid point lies close enough
        if abs(result["grid"][nearest] - np.log(inhabitants)) < 0.05:
            lines.append(f"    {inhabitants:>7,}: {np.exp(result['f'][nearest]):.2f}  "
                         f"({np.exp(result['lo'][nearest]):.2f} to {np.exp(result['hi'][nearest]):.2f})")
    return lines


def main() -> None:
    rows = build()
    complete = [row for row in rows if row["complete"]]
    print("municipalities in the sub-section data", len(rows), "complete 2016-2019", len(complete))
    print("statutory cities", sorted(row["gkz"] for row in complete if row["statutory_city"]))
    with (paths.DERIVED / "administration_2016_2019.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = []
    for var in ("net", "gross"):
        result = estimate(rows, var)
        lines += report(var, result)
        curve_table = np.column_stack([np.exp(result["grid"]), np.exp(result["f"]),
                                       np.exp(result["lo"]), np.exp(result["hi"])])
        np.savetxt(paths.DERIVED / f"cost_curve_{var}.csv", curve_table, delimiter=",",
                   header="population,relative_to_1000,lo,hi", comments="", fmt="%.6g")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "cost_function.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
