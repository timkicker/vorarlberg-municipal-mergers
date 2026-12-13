"""TikZ map panels for the map figure: unit borders and units below 2,000 inhabitants.

Three panels: the status quo, the threshold rule at 2,000 and the same rule with the
voluntary condition of voluntary.py. Coordinates are in millimetres of the printed panel.

Reads data/raw/boundaries_statat_2026.geojson and from data/derived
administration_2016_2019.csv, travel_time_seat.csv and the inputs of regions.load_commuter_matrix.
Writes data/derived/figures/map_data.tex.
"""

import csv
import json
import sys
from typing import NamedTuple

import numpy as np
from shapely.geometry import MultiPolygon, shape
from shapely.ops import unary_union

from mergers import pareto
from mergers import regions
from mergers import voluntary
from mergers import paths

COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at

FIG = paths.DERIVED / "figures"
LIMIT = 2000  # inhabitants
WIDTH_MM = 48  # width of one panel
TOL = 150  # metres, simplification of the drawn outlines
# buffering out and back in by this many metres closes slivers between neighbouring polygons
SLIVER_M = 1
# Place names: four towns for orientation on the first panel, the places the text names on the others.
PLACES = {"status": ["Bregenz", "Dornbirn", "Feldkirch", "Bludenz"], "threshold": [], "voluntary": ["Lech", "Laterns", "Gaißau"]}
# side of the label that touches the place mark
ANCHOR = {"Bregenz": "west", "Dornbirn": "west", "Feldkirch": "south west", "Bludenz": "west", "Lech": "east", "Laterns": "east", "Gaißau": "west"}


class Transform(NamedTuple):
    """From metres of the boundaries to millimetres of the panel: shift by the lower left corner, then scale."""

    scale: float  # millimetres per metre
    x0: float  # metres
    y0: float  # metres

    def point(self, x: float, y: float) -> str:
        """TikZ coordinate of a point given in metres."""
        return f"({(x - self.x0) * self.scale:.2f},{(y - self.y0) * self.scale:.2f})"


def path(geom, transform: Transform) -> str:
    """TikZ path of all rings of a polygon or multipolygon."""
    polygons = geom.geoms if isinstance(geom, MultiPolygon) else [geom]
    parts = []
    for polygon in polygons:
        for ring in [polygon.exterior, *polygon.interiors]:
            coordinates = np.asarray(ring.coords)
            points = " -- ".join(transform.point(x, y) for x, y in coordinates)
            parts.append(points + " -- cycle")
    return " ".join(parts)


def panel_lines(name: str, labels, polygons: list, pop: np.ndarray, municipal_outlines: str, transform: Transform) -> list[str]:
    """TikZ commands of one panel: small units filled, municipal borders thin, unit borders thick."""
    labels = np.asarray(labels)
    small = []
    borders = []
    small_count = 0
    for unit in np.unique(labels):
        members = np.where(labels == unit)[0]
        outline = unary_union([polygons[member] for member in members]).buffer(SLIVER_M).buffer(-SLIVER_M).simplify(TOL)
        borders.append(path(outline, transform))
        if pop[members].sum() < LIMIT:
            small.append(path(outline, transform))
            small_count += 1
    unit_count = len(np.unique(labels))
    lines = [f"% {name}: {unit_count} units, {small_count} below {LIMIT}"]
    lines.append(f"\\newcommand{{\\map{name}}}{{%")
    if small:
        lines.append(f"\\fill[blu!35] {' '.join(small)};")
    lines.append(f"\\draw[soft!45, line width=0.2pt] {municipal_outlines};")
    lines.append(f"\\draw[black, line width=0.7pt, line join=round] {' '.join(borders)};")
    lines.append("}")
    lines.append(f"\\newcommand{{\\units{name}}}{{{unit_count}}}")
    lines.append(f"\\newcommand{{\\below{name}}}{{{small_count}}}")
    return lines


def place_lines(names: list, polygons: list, transform: Transform) -> list[str]:
    """TikZ commands that mark and name the places of PLACES on each panel."""
    lines = []
    for panel, places in PLACES.items():
        marks = []
        for place in places:
            point = polygons[names.index(place)].representative_point()
            marks.append(
                f"\\fill {transform.point(point.x, point.y)} circle (0.45pt) "
                f"node[font=\\scriptsize, inner sep=0.6pt, fill=white, fill opacity=0.8, text opacity=1, anchor={ANCHOR.get(place, 'west')}] {{{place}}};"
            )
        lines.append(f"\\newcommand{{\\places{panel}}}{{{' '.join(marks)}}}")
    return lines


def main() -> None:
    rows, commuter_matrix, adjacency = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
    by_code = {feature["properties"]["g_id"]: shape(feature["geometry"]) for feature in boundaries["features"]}
    # buffer(0) repairs invalid rings before the union
    polygons = [by_code[code].buffer(0) for code in codes]
    administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
    pop = np.array([float(administration[code]["population"]) for code in codes])
    drive_minutes = voluntary.read_travel_times({code: position for position, code in enumerate(codes)})

    def acceptable(members):
        return voluntary.acceptable(members, pop, drive_minutes, *voluntary.MAIN_CONDITION)

    variants = {
        "status": list(range(len(codes))),
        "threshold": pareto.threshold_rule(commuter_matrix, adjacency, pop, LIMIT),
        "voluntary": voluntary.voluntary_threshold_rule(commuter_matrix, adjacency, pop, LIMIT, acceptable)[0],
    }
    x0, y0, x1, y1 = unary_union(polygons).bounds
    transform = Transform(WIDTH_MM / (x1 - x0), x0, y0)
    municipal_outlines = " ".join(path(polygon.simplify(TOL), transform) for polygon in polygons)
    lines = []
    for name, labels in variants.items():
        lines += panel_lines(name, labels, polygons, pop, municipal_outlines, transform)
    names = [row[COL_MUNICIPALITY] for row in rows]
    lines += place_lines(names, polygons, transform)
    FIG.mkdir(parents=True, exist_ok=True)
    (FIG / "map_data.tex").write_text("\n".join(lines) + "\n")
    print("\n".join(line for line in lines if line.startswith("%")))


if __name__ == "__main__":
    sys.exit(main())
