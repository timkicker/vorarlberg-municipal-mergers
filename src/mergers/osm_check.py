"""Cross-check the neighbour graph against OpenStreetMap boundaries.

OSM boundaries are drawn and maintained separately from the two official
sources, so agreement here is a check on data/derived/neighbours.csv, not just
on the geometry code of this repository. Relations are matched to municipalities by ref:at:gkz.

Not part of `make results`. Reads data/raw/osm/vbg_admin8.json,
data/raw/vbg_regional_divisions.csv and data/derived/neighbours.csv.
Writes data/derived/osm_check.txt.
"""

import csv
import json
import sys

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

from mergers import adjacency
from mergers import paths

COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at

# OSM delivers WGS 84; the Statistics Austria boundaries behind border_m_statat are in EPSG:31287
OSM_CRS = "EPSG:4326"
METRIC_CRS = "EPSG:31287"


def boundary_lines(relation: dict) -> list[LineString]:
    """Outer ways of an OSM relation as lines in longitude and latitude."""
    lines = []
    for member in relation["members"]:
        if member["type"] != "way" or member.get("role") not in ("outer", ""):
            continue
        # a line needs at least two points
        if len(member.get("geometry", [])) > 1:
            lines.append(LineString([(point["lon"], point["lat"]) for point in member["geometry"]]))
    return lines


def load_osm() -> dict[str, object]:
    """Municipality polygons from OSM in metres, by municipality code."""
    data = json.loads((paths.RAW / "osm" / "vbg_admin8.json").read_text())
    transformer = Transformer.from_crs(OSM_CRS, METRIC_CRS, always_xy=True)

    def to_metres(coordinates):
        return np.column_stack(transformer.transform(coordinates[:, 0], coordinates[:, 1]))

    out = {}
    for element in data["elements"]:
        code = element.get("tags", {}).get("ref:at:gkz")
        if element["type"] != "relation" or not code:
            continue
        polygon = unary_union(list(polygonize(unary_union(boundary_lines(element)))))
        out[code] = shapely.transform(polygon, to_metres)
    return out


def main() -> None:
    divisions = csv.DictReader((paths.RAW / "vbg_regional_divisions.csv").open(encoding="utf-8"), delimiter=";")
    names = {row["gkz"]: row[COL_MUNICIPALITY] for row in divisions}
    osm = load_osm()
    missing = set(names) - set(osm)
    out = [
        "Neighbour pairs, official boundaries against OpenStreetMap (osm_check.py)",
        f"OSM relations with GKZ {len(osm)} missing {sorted(missing)}",
    ]
    official = {}
    for row in csv.DictReader((paths.DERIVED / "neighbours.csv").open(encoding="utf-8")):
        if row["neighbour"] == "1":
            official[(row["gkz_a"], row["gkz_b"])] = float(row["border_m_statat"])
    osm_lengths = adjacency.shared_borders({code: osm[code] for code in names if code in osm})
    osm_pairs = {pair: length for pair, length in osm_lengths.items() if length >= adjacency.MIN_BORDER_M}
    out.append(f"neighbour pairs official {len(official)} OSM {len(osm_pairs)} common {len(set(osm_pairs) & set(official))}")
    for a, b in sorted(set(official) - set(osm_pairs)):
        if a in osm and b in osm:
            osm_length = round(adjacency.shared_border_length(osm[a], osm[b]), 1)
        else:
            osm_length = "-"
        out.append(f"  official only {names[a]} {names[b]} {round(official[(a, b)], 1)} OSM {osm_length}")
    for a, b in sorted(set(osm_pairs) - set(official)):
        out.append(f"  OSM only {names[a]} {names[b]} {round(osm_pairs[(a, b)], 1)}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "osm_check.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
