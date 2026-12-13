"""Neighbour graph of the 96 municipalities with shared border length in metres.

Two independent boundary sources are used (Statistics Austria in EPSG:31287
and VoGIS in EPSG:31254). Both are metric, so lengths are computed in each source's
own CRS. Borders of neighbours rarely coincide to the millimetre, so the shared
length is the part of one boundary that lies within TOL metres of the other
polygon, averaged over both directions. A pair counts as neighbours only if
both sources give at least MIN_BORDER metres.

Reads data/raw/vbg_regional_divisions.csv, boundaries_statat_2026.geojson and
boundaries_vogis.geojson. Writes data/derived/neighbours.csv.
"""

import csv
import json
import sys

from shapely import STRtree
from shapely.geometry import shape
from mergers import paths

TOL = 2.0  # metres
# A point contact yields about 2.2 * TOL of "shared" border (4.5 and 5.0 m at
# TOL 2, shrinking linearly with TOL), the shortest real border is 33 m
# (Buch/Kennelbach, stable under TOL). Any value between 5 and 33 m gives the
# same graph.
MIN_BORDER_M = 10.0  # metres
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at

# boundary file in data/raw and the property that holds the municipality code
SOURCES = {
    "statat": ("boundaries_statat_2026.geojson", "g_id"),
    "vogis": ("boundaries_vogis.geojson", "pgem_gesn"),
}


def load(name: str) -> dict[str, object]:
    """Municipality polygons of one source by municipality code."""
    file_name, code_property = SOURCES[name]
    data = json.loads((paths.RAW / file_name).read_text())
    geometries = {str(feature["properties"][code_property]): shape(feature["geometry"]) for feature in data["features"]}
    invalid = [code for code, geometry in geometries.items() if not geometry.is_valid]
    # buffer(0) repairs self-intersecting rings so that intersections work
    for code in invalid:
        geometries[code] = geometries[code].buffer(0)
    return geometries


def shared_border_length(a, b) -> float:
    """Length of border shared by two polygons, the mean over both directions."""
    a_along_b = a.boundary.intersection(b.buffer(TOL)).length
    b_along_a = b.boundary.intersection(a.buffer(TOL)).length
    return (a_along_b + b_along_a) / 2


def shared_borders(geoms: dict) -> dict[tuple[str, str], float]:
    """Shared border length of every pair of polygons that comes within TOL of each other."""
    codes = sorted(geoms)
    tree = STRtree([geoms[code] for code in codes])
    out = {}
    for position, code in enumerate(codes):
        for other in tree.query(geoms[code].buffer(TOL)):
            # each pair once, in sorted order of codes
            if other <= position:
                continue
            length = shared_border_length(geoms[code], geoms[codes[other]])
            if length > 0:
                out[(code, codes[other])] = length
    return out


def main() -> None:
    paths.DERIVED.mkdir(parents=True, exist_ok=True)
    divisions = csv.DictReader((paths.RAW / "vbg_regional_divisions.csv").open(encoding="utf-8"), delimiter=";")
    names = {row["gkz"]: row[COL_MUNICIPALITY] for row in divisions}
    result = {}
    for source in SOURCES:
        geometries = load(source)
        assert set(geometries) == set(names), f"{source}: GKZ differ: {set(geometries) ^ set(names)}"
        result[source] = shared_borders(geometries)
        print(source, "edges", len(result[source]))
    pairs = sorted(set(result["statat"]) | set(result["vogis"]))
    with (paths.DERIVED / "neighbours.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["gkz_a", "name_a", "gkz_b", "name_b", "border_m_statat", "border_m_vogis", "neighbour"])
        for a, b in pairs:
            length_statat = result["statat"].get((a, b), 0)
            length_vogis = result["vogis"].get((a, b), 0)
            is_neighbour = int(min(length_statat, length_vogis) >= MIN_BORDER_M)
            writer.writerow([a, names[a], b, names[b], round(length_statat, 1), round(length_vogis, 1), is_neighbour])
    print("written", paths.DERIVED / "neighbours.csv", len(pairs))


if __name__ == "__main__":
    sys.exit(main())
