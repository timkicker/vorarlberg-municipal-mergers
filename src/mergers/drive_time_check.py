"""Drive times of roads.py against the accessibility analysis of the Austrian Conference on Spatial Planning.

The analysis of 2024 (ÖROK, series 216) reports, for each supra-regional centre, the mean car travel
time of the population in its catchment area (table 8), and for Vorarlberg as a whole the mean time to
the nearest such centre without centres abroad (table 6). Vorarlberg has four of them. This script
routes every municipality to the nearest of the four on the road graph of roads.py and weights by
population, so the same figures can be set side by side. The analysis routes from raster cells with
measured morning speeds and adds five minutes of parking in dense core zones; here each municipality
is one point and the speeds are fixed per road class. The comparison checks the order of magnitude, it
does not calibrate.

Reads the road extract and boundaries of roads.py, data/raw/bevstand_2024.csv (through fag).
Writes data/derived/drive_time_check.txt.
"""

import json
import sys

import numpy as np
import pyproj
from shapely.geometry import shape

from mergers import fag
from mergers import paths
from mergers import regions
from mergers import roads

# supra-regional centres in Vorarlberg and the mean travel time in their catchment, minutes (table 8)
CENTRES = {"80301": ("Dornbirn", 17.6), "80207": ("Bregenz", 13.8), "80404": ("Feldkirch", 14.6), "80103": ("Bludenz", 27.2)}
STATE_WITHOUT_ABROAD = 16.7  # Vorarlberg, nearest supra-regional centre without centres abroad (table 6)
SLOWER = 1.25  # drive times with all speeds 20 % lower
PARKING = 5.0  # minutes the analysis adds in dense core zones


def main() -> None:
    rows, _, _ = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
    polygons = {feature["properties"]["g_id"]: shape(feature["geometry"]) for feature in boundaries["features"] if feature["properties"]["g_id"] in set(codes)}
    to_metres = pyproj.Transformer.from_crs(roads.WGS84, roads.AUSTRIA_LAMBERT, always_xy=True).transform
    graph = roads.RoadGraph(to_metres)
    points, _ = roads.settlement_points(rows, polygons, graph, to_metres)
    minutes = roads.travel_times(rows, points, graph)["minutes"]

    population = fag.load_population()
    weights = np.array([float(population[code]) for code in codes])
    centre_index = [codes.index(code) for code in CENTRES]
    to_centres = minutes[:, centre_index]
    nearest = to_centres.argmin(axis=1)
    time = to_centres.min(axis=1)

    variants = {"speeds of roads.py": time, "speeds 20 % lower": time * SLOWER, "plus parking": time + PARKING, "both": time * SLOWER + PARKING}
    out = ["Drive times against the accessibility analysis 2024 of the Austrian Conference on Spatial Planning (drive_time_check.py)",
           "Mean drive time to the nearest supra-regional centre, minutes, weighted by population on 1.1.2024", "",
           "Catchment | municipalities | inhabitants | " + " | ".join(variants) + " | analysis 2024"]
    for position, (code, (name, published)) in enumerate(CENTRES.items()):
        members = nearest == position
        cells = [f"{np.average(values[members], weights=weights[members]):.1f}" for values in variants.values()]
        out.append(f"{name} | {members.sum()} | {weights[members].sum():,.0f} | " + " | ".join(cells) + f" | {published}")
    cells = [f"{np.average(values, weights=weights):.1f}" for values in variants.values()]
    out.append(f"Vorarlberg | {len(codes)} | {weights.sum():,.0f} | " + " | ".join(cells) + f" | {STATE_WITHOUT_ABROAD} (without centres abroad)")
    others = np.ones(len(codes), dtype=bool)
    others[centre_index] = False
    cells = [f"{np.average(values[others], weights=weights[others]):.1f}" for values in variants.values()]
    out.append(f"Vorarlberg without the four centres | {others.sum()} | {weights[others].sum():,.0f} | " + " | ".join(cells) + " | -")
    out += ["", "Catchments here: nearest centre by drive time inside Vorarlberg. In the analysis a catchment can reach",
            "across the state border and the state figure of table 8 includes centres abroad, so the state line uses table 6."]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "drive_time_check.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
