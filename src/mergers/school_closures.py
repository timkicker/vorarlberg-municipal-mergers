"""Do primary schools close after a merger? Styria 2019/20 to 2024/25 by 2014 territory.

Each 2014 municipality is placed in a group: no merger, seat of its merged unit (the largest
predecessor by population 2014), or other part. For each group the share of areas that had a
primary school in 2019/20 and none in 2024/25 is compared, with Vorarlberg alongside.

Reads data/raw/schulatlas/s_2019_20.json and s_2024_25.json, and the 2014 territories,
mapping and population through the styria module. Writes data/derived/school_closures.txt.
"""

import collections
import json
import sys

import numpy as np
import pyproj
import shapely
from shapely.geometry import Point

from mergers import styria
from mergers import paths

SEED = 12345
N_BOOT = 2000
WEB_MERCATOR = 3857  # EPSG code of the Schulatlas coordinates
AUSTRIA_LAMBERT = 31287  # EPSG code of the polygons
STYRIA_PREFIX = "6"
VORARLBERG_PREFIX = "8"
# Schulatlas GeoJSON s_YYYY.json: property with the school type, and the prefix of primary schools
PROP_TYPE = "TYP"  # school type
TYPE_PRIMARY = "VS"  # type prefix of primary schools
SIZES = ((0, 1000, "under 1,000"), (1000, 2000, "1,000 to 2,000"), (2000, 10**9, "over 2,000"))  # population 2014
ALL_SIZES = (0, 10**9, "all")
GROUPS = ("no merger", "seat", "other parts")


def schools(year: str) -> list:
    """Points of the primary schools of a school year, in the projection of the polygons."""
    data = json.loads((paths.RAW / "schulatlas" / f"s_{year}.json").read_text())
    transform = pyproj.Transformer.from_crs(WEB_MERCATOR, AUSTRIA_LAMBERT, always_xy=True).transform
    out = []
    for feature in data["features"]:
        if feature["properties"][PROP_TYPE].startswith(TYPE_PRIMARY) and feature["geometry"]:
            x, y = feature["geometry"]["coordinates"][:2]
            out.append(Point(*transform(x, y)))
    return out


def has_primary_school(polygons: dict, points: list) -> set:
    """Codes of the polygons that hold at least one of the points."""
    codes = list(polygons)
    tree = shapely.STRtree([polygons[code] for code in codes])
    hit = set()
    for point in points:
        for index in tree.query(point, predicate="within"):
            hit.add(codes[index])
    return hit


def merger_groups(unit_of: dict, population: dict) -> dict:
    """2014 code -> "no merger", "seat" or "other parts"."""
    members_per_unit = collections.Counter(unit for unit, _ in unit_of.values())
    group = {}
    for code, (unit, _) in unit_of.items():
        if members_per_unit[unit] == 1:
            group[code] = "no merger"

    def population_2014(code: str):
        return population.get((code, 2014), 0)

    merged_units = [unit for unit, count in members_per_unit.items() if count > 1]
    for merged_unit in merged_units:
        parts = [code for code, (unit, _) in unit_of.items() if unit == merged_unit]
        seat = max(parts, key=population_2014)
        for code in parts:
            group[code] = "seat" if code == seat else "other parts"
    return group


def bootstrap_mean(values: np.ndarray, rng: np.random.Generator) -> list:
    return [values[rng.integers(0, len(values), len(values))].mean() for _ in range(N_BOOT)]


def bootstrap_difference(treated: np.ndarray, control: np.ndarray, rng: np.random.Generator) -> list:
    draws = []
    for _ in range(N_BOOT):
        treated_mean = treated[rng.integers(0, len(treated), len(treated))].mean()
        control_mean = control[rng.integers(0, len(control), len(control))].mean()
        draws.append(treated_mean - control_mean)
    return draws


def main() -> None:
    unit_of, _ = styria.predecessor_mapping_2014()
    _, population = styria.core_costs_and_population()
    group = merger_groups(unit_of, population)
    styria_polygons = styria.polygons(2014, STYRIA_PREFIX)
    vorarlberg_polygons = styria.polygons(2014, VORARLBERG_PREFIX)
    lines = []
    with_school = {}
    for name, polygons in (("Styria", styria_polygons), ("Vorarlberg", vorarlberg_polygons)):
        before = has_primary_school(polygons, schools("2019_20"))
        after = has_primary_school(polygons, schools("2024_25"))
        with_school[name] = (before, after)
        lines.append(f"{name}: areas 2014 {len(polygons)}, with primary school 2019/20 {len(before)}, 2024/25 {len(after)}, new {len(after - before)}")
    before, after = with_school["Styria"]
    rng = np.random.default_rng(SEED)
    lines.append("")
    lines.append("share of areas with a primary school 2019/20 that have none in 2024/25")
    lines.append("  group | size 2014 | areas | without primary school 2024/25 | share | 95 %")
    lost = {}
    for group_name in GROUPS:
        for lower, upper, size_label in SIZES + (ALL_SIZES,):
            codes = [code for code in before if group.get(code) == group_name and lower <= population.get((code, 2014), 0) < upper]
            closed = np.array([code not in after for code in codes], float)
            lost[(group_name, size_label)] = closed
            if not len(closed):
                continue
            draws = bootstrap_mean(closed, rng)
            lines.append(f"  {group_name} | {size_label} | {len(closed)} | {int(closed.sum())} | {closed.mean():.1%} | [{np.percentile(draws, 2.5):.1%}, {np.percentile(draws, 97.5):.1%}]")
    vorarlberg_before, vorarlberg_after = with_school["Vorarlberg"]
    vorarlberg_closed = len(vorarlberg_before - vorarlberg_after)
    lines.append(f"  Vorarlberg | all | {len(vorarlberg_before)} | {vorarlberg_closed} | {vorarlberg_closed / len(vorarlberg_before):.1%} |")
    lines.append("")
    lines.append("difference other parts minus no merger, same size")
    for _, _, size_label in SIZES + (ALL_SIZES,):
        treated = lost[("other parts", size_label)]
        control = lost[("no merger", size_label)]
        if not len(treated) or not len(control):
            continue
        draws = bootstrap_difference(treated, control, rng)
        lines.append(f"  {size_label}: {treated.mean() - control.mean():+.1%}  95 % [{np.percentile(draws, 2.5):+.1%}, {np.percentile(draws, 97.5):+.1%}]  (n {len(treated)} against {len(control)})")
    without_population = sum(1 for code in styria_polygons if (code, 2014) not in population)
    lines.append(f"areas 2014 without population 2014: {without_population}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "school_closures.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
