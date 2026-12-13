"""Travel time to the seat over the OSM road network instead of straight lines.

The 5 km margin is taken as the bounding box of the state buffered by 5 km,
which is a little wider than the buffer itself. Points are snapped to the
nearest component with at least MIN_COMP nodes.

Each municipality is placed at the OSM place node of its name inside its boundary, or at a
point inside its polygon if there is none. Drive times follow from the speed of each road
class. With them the candidates of pareto.py get a mean drive time to the seat, weighted by
population, and a new Pareto front with drive time in place of straight-line distance.

Reads data/raw/osm_austria_261119.osm.pbf (once, then the extract data/raw/osm_vbg_roads.npz),
data/raw/boundaries_statat_2026.geojson and vbg_regional_divisions.csv, and from
data/derived administration_2016_2019.csv, pareto_candidates.csv and the inputs of
regions.load_commuter_matrix. Writes data/derived/travel_time.txt and travel_time_seat.csv and adds the
columns T_min and front to data/derived/pareto_candidates.csv.
"""

import csv
import json
import sys

import networkx as nx
import numpy as np
import osmium
import pyproj
from scipy import sparse
from scipy.sparse import csgraph
from scipy.spatial import cKDTree
from scipy.stats import spearmanr
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from mergers import pareto
from mergers import regions
from mergers import paths

PBF = paths.RAW / "osm_austria_261119.osm.pbf"
ROAD_EXTRACT = paths.RAW / "osm_vbg_roads.npz"  # road segments and place nodes of the study area, cut from PBF
# km/h by OSM highway class
SPEED = {
    "motorway": 100,
    "trunk": 80,
    "primary": 70,
    "secondary": 60,
    "tertiary": 50,
    "unclassified": 40,
    "residential": 30,
    "living_street": 10,
}
LINK = 50  # km/h on ramps and links of the classes above
PLACES = {"town", "village", "city"}  # OSM place values that mark a settlement point
FALLBACK_KMH = 40  # speed for pairs without a road connection
DETOUR = 1.5  # factor on the straight line for pairs without a road connection
MIN_COMP = 1000  # nodes of the smallest road component that points are snapped to
MARGIN_M = 5000  # margin around the state for the road extract
WGS84 = 4326  # OSM coordinates
AUSTRIA_LAMBERT = 31287  # boundaries_statat_2026.geojson, metres
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at
# Intramax cuts listed in travel_time.txt next to the other named candidates
LISTED_INTRAMAX_CUTS = (1, 2, 4, 8, 10, 19, 30, 40, 50, 60, 70, 80, 90)


def speed(tag: str) -> float | None:
    """km/h for an OSM highway value, None for roads that are not driven on."""
    if tag.endswith("_link") and tag[:-5] in SPEED:
        return LINK
    return SPEED.get(tag)


def extract(bbox) -> None:
    """Write road segments and place nodes within bbox (degrees) from PBF to ROAD_EXTRACT."""
    lon_min, lat_min, lon_max, lat_max = bbox

    def inside(location) -> bool:
        return lon_min <= location.lon <= lon_max and lat_min <= location.lat <= lat_max

    edges = []
    places = []
    highway_or_place = osmium.filter.KeyFilter("highway", "place")
    for item in osmium.FileProcessor(str(PBF)).with_locations().with_filter(highway_or_place):
        if item.is_node() and item.tags.get("place") in PLACES and inside(item.location):
            places.append((item.tags.get("name", ""), item.location.lon, item.location.lat))
        elif item.is_way():
            kmh = speed(item.tags.get("highway", ""))
            if kmh is None:
                continue
            nodes = [(node.ref, node.lon, node.lat) for node in item.nodes if node.location.valid()]
            for (id_a, lon_a, lat_a), (id_b, lon_b, lat_b) in zip(nodes, nodes[1:]):
                # a segment is kept if one of its ends lies in the box
                if inside(osmium.osm.Location(lon_a, lat_a)) or inside(osmium.osm.Location(lon_b, lat_b)):
                    edges.append((id_a, id_b, lon_a, lat_a, lon_b, lat_b, kmh))
    segments = np.array([edge[2:] for edge in edges], float)
    ids = np.array([edge[:2] for edge in edges], np.int64)
    place_names = np.array([place[0] for place in places])
    place_xy = np.array([place[1:] for place in places], float)
    np.savez_compressed(ROAD_EXTRACT, e=segments, ids=ids, pnames=place_names, pxy=place_xy)


def extract_bbox(polygons: dict, to_degrees) -> tuple:
    """Bounding box in degrees of the state buffered by MARGIN_M."""
    x_min, y_min, x_max, y_max = unary_union(list(polygons.values())).buffer(MARGIN_M).bounds
    lons, lats = to_degrees([x_min, x_min, x_max, x_max], [y_min, y_max, y_min, y_max])
    return (min(lons), min(lats), max(lons), max(lats))


class RoadGraph:
    """Road network from ROAD_EXTRACT with drive minutes per segment, nodes in metres."""

    def __init__(self, to_metres):
        cache = np.load(ROAD_EXTRACT)
        segments = cache["e"]
        self.edge_count = len(segments)
        self.place_names = cache["pnames"]
        self.place_xy = cache["pxy"]
        self.node_ids, node_index = np.unique(cache["ids"].ravel(), return_inverse=True)
        node_index = node_index.reshape(-1, 2)
        x_a, y_a = to_metres(segments[:, 0], segments[:, 1])
        x_b, y_b = to_metres(segments[:, 2], segments[:, 3])
        minutes = np.hypot(x_a - x_b, y_a - y_b) / 1000 / segments[:, 4] * 60
        self.node_xy = np.zeros((len(self.node_ids), 2))
        self.node_xy[node_index[:, 0]] = np.column_stack([x_a, y_a])
        self.node_xy[node_index[:, 1]] = np.column_stack([x_b, y_b])
        self.matrix = self.shortest_segments(node_index, minutes)
        self.component_count, self.component = csgraph.connected_components(self.matrix, directed=False)

    def shortest_segments(self, node_index: np.ndarray, minutes: np.ndarray):
        """Sparse upper-triangle matrix with the fastest segment between each pair of nodes."""
        low = node_index.min(1)
        high = node_index.max(1)
        not_loop = low != high
        best = {}
        # a zero weight would read as no edge in the sparse matrix
        for i, j, weight in zip(low[not_loop], high[not_loop], np.maximum(minutes[not_loop], 1e-6)):
            if weight < best.get((i, j), np.inf):
                best[(i, j)] = weight
        pairs = np.array(list(best), np.int64)
        size = len(self.node_ids)
        return sparse.coo_matrix((list(best.values()), (pairs[:, 0], pairs[:, 1])), shape=(size, size)).tocsr()

    def component_sizes(self) -> np.ndarray:
        return np.bincount(self.component)


def settlement_points(rows: list, polygons: dict, roads: RoadGraph, to_metres) -> tuple[list, list]:
    """One point per municipality in metres, and the names of those without a matching place node."""
    boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
    representative = {feature["properties"]["g_id"]: shape(feature["geometry"]).representative_point() for feature in boundaries["features"]}
    points = []
    fallback = []
    for row in rows:
        code = row["gkz"]
        name = row[COL_MUNICIPALITY]
        candidates = [to_metres(lon, lat) for place_name, (lon, lat) in zip(roads.place_names, roads.place_xy) if place_name == name]
        # a place node of the same name elsewhere belongs to another place
        candidates = [point for point in candidates if polygons[code].contains(Point(*point))]
        if candidates:
            points.append(candidates[0])
        else:
            fallback.append(name)
            points.append((representative[code].x, representative[code].y))
    return points, fallback


def travel_times(rows: list, points: list, roads: RoadGraph) -> dict:
    """Drive minutes between all municipalities and the figures on how they were found."""
    n = len(rows)
    sizes = roads.component_sizes()
    # snap to the nearest node of any component with at least MIN_COMP nodes: snapping only to
    # the largest one bridged Mittelberg over the ridge (6 km) although its roads only reach
    # the rest of the state through Germany, outside the extract
    snappable = np.where(sizes[roads.component] >= MIN_COMP)[0]
    tree = cKDTree(roads.node_xy[snappable])
    point_x = np.array([point[0] for point in points])
    point_y = np.array([point[1] for point in points])
    snap_distance, snap_index = tree.query(np.column_stack([point_x, point_y]))
    sources = snappable[snap_index]
    minutes = csgraph.dijkstra(roads.matrix, directed=False, indices=sources)[:, sources]
    beeline_km = np.hypot(point_x[:, None] - point_x[None, :], point_y[:, None] - point_y[None, :]) / 1000
    unreachable = np.isinf(minutes)
    minutes[unreachable] = beeline_km[unreachable] * DETOUR / FALLBACK_KMH * 60
    main_component = sizes.argmax()
    outside_main = sorted(rows[i][COL_MUNICIPALITY] for i in range(n) if roads.component[sources[i]] != main_component)
    return {
        "minutes": minutes,
        "snap_distance": snap_distance,
        "unreachable": unreachable,
        "outside_main": outside_main,
    }


def mean_drive_time(labels, pop: np.ndarray, minutes: np.ndarray) -> float:
    """Mean minutes to the seat of the unit over all inhabitants; the seat is the largest member."""
    labels = np.asarray(labels)
    total = 0.0
    for unit in np.unique(labels):
        members = np.where(labels == unit)[0]
        seat = members[np.argmax(pop[members])]
        total += np.sum(pop[members] * minutes[members, seat])
    return total / pop.sum()


def drive_time_front(names: list, old: dict, drive_time: np.ndarray) -> set:
    """Pareto front on saving, commuters inside and drive time."""
    saving = np.array([float(old[name]["E_main"]) for name in names])
    commuters = np.array([float(old[name]["F"]) for name in names])
    front = set()
    for i, name in enumerate(names):
        at_least_as_good = (saving >= saving[i]) & (commuters >= commuters[i]) & (drive_time <= drive_time[i])
        better_somewhere = (saving > saving[i]) | (commuters > commuters[i]) | (drive_time < drive_time[i])
        dominated = at_least_as_good & better_somewhere
        if not dominated.any():
            front.add(name)
    return front


def is_listed(name: str) -> bool:
    if name.startswith("random"):
        return False
    return not name.startswith("Intramax") or int(name.split("=")[1]) in LISTED_INTRAMAX_CUTS


def write_candidates(names: list, old: dict, drive_time: np.ndarray, front: set) -> None:
    """pareto_candidates.csv again, with drive time and the drive time front as last columns."""
    columns = [column for column in next(iter(old.values())) if column not in ("T_min", "front")]
    with (paths.DERIVED / "pareto_candidates.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns + ["T_min", "front"])
        for i, name in enumerate(names):
            writer.writerow([old[name][column] for column in columns] + [f"{drive_time[i]:.3f}", int(name in front)])


def write_seat_times(codes: list, minutes: np.ndarray) -> None:
    with (paths.DERIVED / "travel_time_seat.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["from_gkz"] + codes)
        for i, code in enumerate(codes):
            writer.writerow([code] + [f"{value:.1f}" for value in minutes[i]])


def main() -> None:
    rows, t, adj = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    n = len(codes)
    boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
    code_set = set(codes)
    polygons = {feature["properties"]["g_id"]: shape(feature["geometry"]) for feature in boundaries["features"] if feature["properties"]["g_id"] in code_set}
    # boundaries are in EPSG:31287 (metres), OSM in degrees
    to_metres = pyproj.Transformer.from_crs(WGS84, AUSTRIA_LAMBERT, always_xy=True).transform
    to_degrees = pyproj.Transformer.from_crs(AUSTRIA_LAMBERT, WGS84, always_xy=True).transform
    bbox = extract_bbox(polygons, to_degrees)
    if not ROAD_EXTRACT.exists():
        extract(bbox)
    roads = RoadGraph(to_metres)
    points, fallback = settlement_points(rows, polygons, roads, to_metres)
    times = travel_times(rows, points, roads)
    minutes = times["minutes"]

    administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
    pop = np.array([float(administration[code]["population"]) for code in codes])
    graph = nx.Graph()
    graph.add_nodes_from(range(n))
    graph.add_edges_from(adj)
    cands, _ = pareto.candidate_partitions(rows, t, adj, pop, graph)
    old = {row["name"]: row for row in csv.DictReader((paths.DERIVED / "pareto_candidates.csv").open(encoding="utf-8"))}
    names = list(cands)
    assert set(names) == set(old)

    drive_time = np.array([mean_drive_time(cands[name], pop, minutes) for name in names])
    beeline = np.array([float(old[name]["D_km"]) for name in names])
    front_old = {name for name in names if old[name]["front_beeline"] == "1"}
    front_new = drive_time_front(names, old, drive_time)
    rho = spearmanr(beeline, drive_time).statistic

    sizes = roads.component_sizes()
    large_components = sorted(sizes[sizes >= MIN_COMP].tolist(), reverse=True)
    on_both = front_old & front_new
    lines = [
        f"road graph: {len(roads.node_ids):,} nodes, {roads.edge_count:,} edges, components {roads.component_count}, of these with at least {MIN_COMP} nodes: {large_components}",
        f"settlement points without a matching place node (substitute point): {len(fallback)} {fallback}",
        f"distance settlement point to road node: median {np.median(times['snap_distance']):.0f} m, max {times['snap_distance'].max():.0f} m",
        f"outside the largest component, to all others substitute beeline x {DETOUR} at {FALLBACK_KMH} km/h: {times['outside_main']}, pairs {int(times['unreachable'].sum() // 2)}",
        f"\nSpearman D (beeline) against T (drive time) over {len(names)} candidates: {rho:.3f}",
        f"front by beeline {len(front_old)}, front by drive time {len(front_new)}, on both {len(on_both)} ({len(on_both) / len(front_old):.0%} of the beeline front)",
        "\nnamed variants: D km | T min | front by beeline | front by drive time",
    ]
    for name in names:
        if not is_listed(name):
            continue
        position = names.index(name)
        in_old = "yes" if name in front_old else "no "
        in_new = "yes" if name in front_new else "no"
        lines.append(f"  {name:38} {beeline[position]:6.2f} {drive_time[position]:6.2f}  {in_old}  {in_new}")
    write_candidates(names, old, drive_time, front_new)
    write_seat_times(codes, minutes)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "travel_time.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
