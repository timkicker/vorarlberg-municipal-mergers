"""How similar Styria before the 2015 reform was to Vorarlberg: size, area, altitude, tax base, tourism.

Reads data/raw/gemhh_at_2000_2019.csv, data/raw/boundaries_statat_at_2014.geojson,
data/raw/altitude_municipalities_2020.csv and data/raw/tour_ua_land.csv.
Writes data/derived/styria_compare.txt.
"""

import collections
import csv
import json
import statistics
import sys

from shapely.geometry import shape

from mergers.source_columns import COL_DEBT, COL_FEES, COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_ORDINARY_SPENDING, COL_OVERNIGHT_STAYS, COL_OWN_REVENUE, COL_TAX_SHARES, COL_TOURISM_MONTH, COL_TOURISM_REGION, COL_STATAT_YEAR
from mergers import paths

GRAZ = "60101"
COL_ALTITUDE = "altitude_centre"  # altitude of the population centre, column in altitude_municipalities_2020.csv (EU-DEM 25 m via opentopodata.org)
COLS = (COL_INHABITANTS, COL_OWN_REVENUE, COL_FEES, COL_TAX_SHARES, COL_ORDINARY_SPENDING, COL_DEBT)
TOURISM_STATES = {"W96-6": "Styria", "W96-8": "Vorarlberg"}  # codes of the states in COL_TOURISM_REGION
FIRST_MONTH_OF_TOURISM_YEAR = 11  # November opens the tourism year that is named after the next calendar year
HIGH_ALTITUDE = 800  # m
FEES_TOLERANCE = 0.5  # EUR, rounding allowed when fees exceed the municipal levies
SHARE_FLAG_POINTS = 10  # percentage points of deviation above which a share is flagged
RATIO_FLAG = 0.25  # relative deviation above which any other feature is flagged
SHARES = {"Municipalities under 1,000", "Municipalities under 2,000", "Population in municipalities under 2,000", "Population above 800 m"}


def finances() -> dict:
    """year -> municipality code -> {column: value} for 2014 and 2019."""
    accounts = collections.defaultdict(dict)
    for row in csv.DictReader((paths.RAW / "gemhh_at_2000_2019.csv").open(encoding="utf-8"), delimiter=";"):
        year = int(row[COL_STATAT_YEAR].removeprefix("A10-"))
        if year in (2014, 2019):
            accounts[year][row[COL_MUNICIPALITY_CODE]] = {column: float(row[column] or 0) for column in COLS}
    return accounts


def areas() -> dict:
    """Municipality code -> area in km² on the boundaries of 2014."""
    geojson = json.loads((paths.RAW / "boundaries_statat_at_2014.geojson").read_text(encoding="utf-8"))
    return {feature["properties"]["g_id"]: shape(feature["geometry"]).area / 1e6 for feature in geojson["features"]}


def altitude() -> dict:
    """Municipality code -> altitude of the population centre in m."""
    with open(paths.RAW / "altitude_municipalities_2020.csv", encoding="utf-8") as handle:
        return {row["gkz"]: float(row[COL_ALTITUDE]) for row in csv.DictReader(handle)}


def nights() -> dict:
    """(state code, tourism year) -> overnight stays, for Styria and Vorarlberg in 2014 and 2019."""
    stays = collections.Counter()
    with open(paths.RAW / "tour_ua_land.csv", encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter=";"):
            year, month = divmod(int(row[COL_TOURISM_MONTH]), 100)
            tourism_year = year + 1 if month >= FIRST_MONTH_OF_TOURISM_YEAR else year
            if tourism_year in (2014, 2019) and row[COL_TOURISM_REGION] in TOURISM_STATES:
                stays[(row[COL_TOURISM_REGION], tourism_year)] += float(row[COL_OVERNIGHT_STAYS] or 0)
    return stays


def weighted_median(vals: list[tuple[float, float]]) -> float:
    """Weighted median of (value, weight) pairs: the first value at which the weights reach half."""
    pairs = sorted(vals)
    half = sum(weight for _, weight in pairs) / 2
    cumulative = 0.0
    for value, weight in pairs:
        cumulative += weight
        if cumulative >= half:
            return value
    return pairs[-1][0]


def column(accounts_by_year, year, prefix, area, altitude_by_code, accounts_2019, net_fees):
    """The features of one state (code prefix) in one year, without Graz.

    accounts_2019: the 2019 accounts, whose population weights the altitude.
    With net_fees the fees are deducted from the municipal levies.
    """
    accounts = {code: values for code, values in accounts_by_year[year].items() if code.startswith(prefix) and code != GRAZ and values[COL_INHABITANTS] > 0}
    population = {code: values[COL_INHABITANTS] for code, values in accounts.items()}
    total = sum(population.values())
    tax_capacity = {code: (values[COL_OWN_REVENUE] - (values[COL_FEES] if net_fees else 0) + values[COL_TAX_SHARES]) for code, values in accounts.items()}
    area_km2 = {code: area[code] for code in accounts if code in area}
    population_2019 = {code: values[COL_INHABITANTS] for code, values in accounts_2019.items() if code.startswith(prefix) and code != GRAZ and code in altitude_by_code}
    return {
        "Municipalities": len(accounts),
        "Population": total,
        "Median population": statistics.median(population.values()),
        "Municipalities under 1,000": sum(size < 1000 for size in population.values()) / len(accounts),
        "Municipalities under 2,000": sum(size < 2000 for size in population.values()) / len(accounts),
        "Population in municipalities under 2,000": sum(size for size in population.values() if size < 2000) / total,
        "Median area km²": statistics.median(area_km2.values()),
        "Inhabitants per km²": sum(population[code] for code in area_km2) / sum(area_km2.values()),
        "Altitude, weighted median m": weighted_median([(altitude_by_code[code], population_2019[code]) for code in population_2019]),
        "Population above 800 m": sum(size for code, size in population_2019.items() if altitude_by_code[code] > HIGH_ALTITUDE) / sum(population_2019.values()),
        "Tax capacity per inhabitant, median": statistics.median(tax_capacity[code] / population[code] for code in accounts),
        "Tax capacity per inhabitant, state": sum(tax_capacity.values()) / total,
        "Ordinary spending per inhabitant, median": statistics.median(values[COL_ORDINARY_SPENDING] / values[COL_INHABITANTS] for values in accounts.values()),
        "Debt per inhabitant, median": statistics.median(values[COL_DEBT] / values[COL_INHABITANTS] for values in accounts.values()),
    }


def _format_value(feature: str, value: float) -> str:
    if feature in SHARES:
        return f"{value:.0%}"
    if value >= 100 or float(value).is_integer():
        return f"{value:,.0f}"
    return f"{value:,.1f}"


def _deviation(feature: str, styria: float, vorarlberg: float) -> tuple[str, bool]:
    """Deviation of Vorarlberg 2014 from Styria 2014, formatted, and whether it is flagged."""
    if feature in SHARES:
        points = (vorarlberg - styria) * 100
        return f"{points:+.0f} point{'' if round(abs(points)) == 1 else 's'}", abs(points) > SHARE_FLAG_POINTS
    ratio = vorarlberg / styria - 1
    return f"{ratio:+.0%}", abs(ratio) > RATIO_FLAG


def main() -> None:
    accounts_by_year = finances()
    area = areas()
    altitude_by_code = altitude()
    stays = nights()
    # if the fees never exceed the levies, they are part of them and can be deducted
    bad = sum(values[COL_FEES] > values[COL_OWN_REVENUE] + FEES_TOLERANCE for year in accounts_by_year for values in accounts_by_year[year].values())
    net_fees = bad == 0
    cols = {
        "Styria 2014": column(accounts_by_year, 2014, "6", area, altitude_by_code, accounts_by_year[2019], net_fees),
        "Vorarlberg 2014": column(accounts_by_year, 2014, "8", area, altitude_by_code, accounts_by_year[2019], net_fees),
        "Vorarlberg 2019": column(accounts_by_year, 2019, "8", area, altitude_by_code, accounts_by_year[2019], net_fees),
    }
    for year in (2014, 2019):
        for code, label in TOURISM_STATES.items():
            # the state code is the last digit of the tourism region code
            state_population = sum(values[COL_INHABITANTS] for municipality, values in accounts_by_year[year].items() if municipality.startswith(code[-1]))
            key = f"{label} {year}"
            if key in cols:
                cols[key]["Overnight stays per inhabitant, state with Graz"] = stays[(code, year)] / state_population
    lines = ["Styria before the reform against Vorarlberg (styria_compare.py)", ""]
    lines.append(f"Fees included in the sum of municipal levies: {'yes, deducted' if net_fees else f'no, larger in {bad} rows, not deducted'}")
    lines.append("Styria without Graz except for overnight stays. Altitude on the 2020 boundaries, population 2019.")
    lines.append("")
    lines.append("Feature | " + " | ".join(cols) + " | deviation Vbg 2014 | flagged")
    styria, vorarlberg = cols["Styria 2014"], cols["Vorarlberg 2014"]
    for feature in styria:
        values = " | ".join(_format_value(feature, state[feature]) for state in cols.values())
        deviation, flagged = _deviation(feature, styria[feature], vorarlberg[feature])
        lines.append(f"  {feature} | {values} | {deviation} | {'yes' if flagged else 'no'}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_compare.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
