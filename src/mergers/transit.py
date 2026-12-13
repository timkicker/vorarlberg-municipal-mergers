"""Public transport travel time to the seat for the municipalities that lose their own seat.

Data: vmobil GTFS (company of the Austrian transport associations, sample data set of 03.07.2026) and
ÖBB GTFS 2026 (CC BY 4.0), both in data/raw/gtfs/, not in the repository.

For each partition of balance.NAMES the seat of a unit is its largest member. From every
municipality that loses its seat, the earliest arrival at the seat is searched over the
timetable of a reference day (connection scan), for nine departures between 7:00 and 9:00,
and the median is reported next to the drive time of roads.py.

Also reads data/raw/boundaries_statat_2026.geojson, the road extract of roads.py (its place
nodes), the population of fag.load_population, and from data/derived pareto_partitions.csv,
travel_time_seat.csv and the inputs of regions.load_commuter_matrix.
Writes data/derived/transit.txt.
"""

import collections
import csv
import datetime
import io
import json
import sys
import zipfile

import numpy as np
import pyproj
from scipy.spatial import cKDTree
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from mergers import balance
from mergers import fag
from mergers import regions
from mergers import roads
from mergers import paths
from mergers.source_columns import COL_AGE_GROUP, COL_MUNICIPALITY_CURRENT, COL_POPULATION_JAN1

# feed file and folder of the GTFS tables inside the zip
FEEDS = (
    (paths.RAW / "gtfs" / "vmobil_gtfs_20260703.zip", ""),
    (paths.RAW / "gtfs" / "oebb_gtfs_2026.zip", "GTFS_Fahrplan_2026/"),
)
DAYS = (datetime.date(2026, 10, 13), datetime.date(2026, 5, 12))  # reference days, both Tuesdays
STARTS = [7 * 3600 + 900 * i for i in range(9)]  # departures 7:00 to 9:00 every 15 minutes, seconds after midnight
LIMIT = 12 * 3600  # no arrival by 12:00 counts as no connection
ACCESS = 800.0  # metres on foot from the settlement point to a stop
TRANSFER = 400.0  # metres on foot between two stops
WALK_KMH = 4.5
DETOUR = 1.3  # walking distance over beeline
CHANGE = 120  # seconds of minimum transfer time
MARGIN = 10000  # metres around the state in which stops are kept
VMOBIL_PUBLISHER = "Mobilitätsverbünde Österreich OG"  # publisher named in the attribution required by the vmobil GTFS licence
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at
FELDKIRCH_STOP = "Feldkirch Bahnhof"  # stop name in the ÖBB GTFS
TO_M = pyproj.Transformer.from_crs(4326, 31287, always_xy=True).transform
# pairs whose times are printed as a check
OLD_AGE = 75  # people of this age and older are counted on their own
AGE_CODE_PREFIX = "GALTEJ112-"  # one-year age bands in bevstand, code n = age n - 1
AGE_CODE_OLDEST = "GALT5J100"  # 100 and over
CHECK_PAIRS = (("Feldkirch", "Bregenz"), ("Warth", "Lech"), ("Laterns", "Rankweil"))


def walk_s(d):
    """Seconds on foot for a beeline distance d in metres."""
    return d * DETOUR / (WALK_KMH / 3.6)


def secs(t: str) -> int:
    """Seconds after midnight of a GTFS time; hours may exceed 24."""
    hours, minutes, seconds = t.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds)


def table(z, prefix, name):
    return csv.DictReader(io.TextIOWrapper(z.open(prefix + name), encoding="utf-8-sig"))


def services(z, prefix, day) -> set:
    """Service ids that run on day, from calendar.txt and its exceptions in calendar_dates.txt."""
    date = day.strftime("%Y%m%d")
    weekday = day.strftime("%A").lower()
    running = set()
    for row in table(z, prefix, "calendar.txt"):
        if row[weekday] == "1" and row["start_date"] <= date <= row["end_date"]:
            running.add(row["service_id"])
    for row in table(z, prefix, "calendar_dates.txt"):
        if row["date"] == date:
            # exception type 1 adds the service on that date, 2 removes it
            if row["exception_type"] == "1":
                running.add(row["service_id"])
            else:
                running.discard(row["service_id"])
    return running


def rail_trips_feldkirch(day) -> int:
    """ÖBB trips on the day that stop at Feldkirch station."""
    path, prefix = FEEDS[1]
    with zipfile.ZipFile(path) as z:
        stops = {row["stop_id"] for row in table(z, prefix, "stops.txt") if row["stop_name"] == FELDKIRCH_STOP}
        running = services(z, prefix, day)
        trips = {row["trip_id"] for row in table(z, prefix, "trips.txt") if row["service_id"] in running}
        stopping = {row["trip_id"] for row in table(z, prefix, "stop_times.txt") if row["stop_id"] in stops and row["trip_id"] in trips}
        return len(stopping)


def settlement_points(rows, polys):
    """Same rule as roads.py: OSM place node with the municipality's name inside its border, else the fallback point."""
    cache = np.load(roads.ROAD_EXTRACT)
    representative = {code: polygon.representative_point() for code, polygon in polys.items()}
    points = {}
    fallback = []
    for row in rows:
        code = row["gkz"]
        name = row[COL_MUNICIPALITY]
        candidates = [TO_M(lon, lat) for place_name, (lon, lat) in zip(cache["pnames"], cache["pxy"]) if place_name == name]
        candidates = [point for point in candidates if polys[code].contains(Point(*point))]
        if candidates:
            points[code] = candidates[0]
        else:
            fallback.append(name)
            points[code] = (representative[code].x, representative[code].y)
    return points, fallback


def main() -> None:
    rows, _, _ = regions.load_commuter_matrix()
    boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
    codes = {row["gkz"] for row in rows}
    polys = {feature["properties"]["g_id"]: shape(feature["geometry"]) for feature in boundaries["features"] if feature["properties"]["g_id"] in codes}
    area = unary_union(list(polys.values())).buffer(MARGIN)
    points, fallback = settlement_points(rows, polys)
    # each day moves points on its own, so it gets its own copy
    text = "\n\n".join(analyse(day, rows, polys, area, dict(points), fallback) for day in DAYS)
    feldkirch = ", ".join(f"{day:%d.%m.%Y} {rail_trips_feldkirch(day)}" for day in sorted(DAYS))
    text += "\n\nÖBB trips stopping at Feldkirch station: " + feldkirch
    print(text)
    (paths.DERIVED / "transit.txt").write_text(text + "\n")


def read_stops(z, prefix, area, stops: dict) -> None:
    """Add the stops inside area to stops (id -> x, y, name); the first feed to name an id wins."""
    for row in table(z, prefix, "stops.txt"):
        if row["stop_lat"] and row["stop_id"] not in stops:
            x, y = TO_M(float(row["stop_lon"]), float(row["stop_lat"]))
            if area.contains(Point(x, y)):
                stops[row["stop_id"]] = (x, y, row["stop_name"])


def read_feeds(day, area) -> tuple[dict, list, collections.Counter, list]:
    """Stops, elementary connections (departure, arrival, from stop, to stop, trip key),
    departures per stop and a line of figures per feed."""
    stops = {}
    connections = []
    departures = collections.Counter()
    feed_lines = []
    for path, prefix in FEEDS:
        with zipfile.ZipFile(path) as z:
            running = services(z, prefix, day)
            read_stops(z, prefix, area, stops)
            trips = {row["trip_id"] for row in table(z, prefix, "trips.txt") if row["service_id"] in running}
            stop_times = collections.defaultdict(list)
            for row in table(z, prefix, "stop_times.txt"):
                if row["trip_id"] in trips:
                    stop_times[row["trip_id"]].append((int(row["stop_sequence"]), row["stop_id"], secs(row["arrival_time"]), secs(row["departure_time"])))
            connections_before = len(connections)
            for trip_id, calls in stop_times.items():
                calls.sort()
                # trip ids are unique only within a feed
                key = path.name + trip_id
                for here, there in zip(calls, calls[1:]):
                    if here[1] in stops and there[1] in stops:
                        connections.append((here[3], there[2], here[1], there[1], key))
                        departures[here[1]] += 1
            feed_lines.append(
                f"{path.name}: services on the reference day {len(running)}, trips {len(trips)},"
                f" connections in Vorarlberg with margin {len(connections) - connections_before}"
            )
    return stops, connections, departures, feed_lines


class Network:
    """Stops and connections of one day, searched with the connection scan algorithm."""

    def __init__(self, stops: dict, connections: list):
        self.stops = stops
        self.stop_ids = list(stops)
        stop_index = {stop_id: position for position, stop_id in enumerate(self.stop_ids)}
        self.xy = np.array([stops[stop_id][:2] for stop_id in self.stop_ids])
        self.tree = cKDTree(self.xy)
        trip_index = {}
        rows = [
            (departure, arrival, stop_index[origin], stop_index[destination], trip_index.setdefault(trip, len(trip_index)))
            for departure, arrival, origin, destination, trip in connections
        ]
        self.trip_count = len(trip_index)
        connection_table = np.array(rows, dtype=np.int64)
        # sorted by departure time, as the scan needs
        self.connections = connection_table[np.argsort(connection_table[:, 0], kind="stable")]
        self.footpaths = [self.footpaths_from(position) for position in range(len(self.stop_ids))]

    def footpaths_from(self, position: int) -> list:
        """Stops within TRANSFER of a stop and the seconds on foot to them."""
        paths_out = []
        for other in self.tree.query_ball_point(self.xy[position], TRANSFER):
            if other != position:
                paths_out.append((other, walk_s(np.hypot(*(self.xy[position] - self.xy[other])))))
        return paths_out

    def access(self, point) -> list:
        """Stops within ACCESS of a point and the seconds on foot to them."""
        return [(stop, walk_s(np.hypot(*(self.xy[stop] - np.array(point))))) for stop in self.tree.query_ball_point(point, ACCESS)]

    def earliest_arrival(self, origin_stops: list, start: int) -> np.ndarray:
        """Earliest arrival at every stop when leaving the origin at start, in seconds after midnight."""
        ready = np.full(len(self.stop_ids), np.inf)  # earliest time a passenger can board here
        arrival = np.full(len(self.stop_ids), np.inf)
        for stop, walk in origin_stops:
            ready[stop] = min(ready[stop], start + walk)
            arrival[stop] = min(arrival[stop], start + walk)
        on_board = np.zeros(self.trip_count, bool)
        first = np.searchsorted(self.connections[:, 0], start)
        last = np.searchsorted(self.connections[:, 0], LIMIT, side="right")
        for departure, arrival_time, origin, destination, trip in self.connections[first:last]:
            if on_board[trip] or ready[origin] <= departure:
                on_board[trip] = True
                if arrival_time < arrival[destination]:
                    arrival[destination] = arrival_time
                    if arrival_time + CHANGE < ready[destination]:
                        ready[destination] = arrival_time + CHANGE
                    for neighbour, walk in self.footpaths[destination]:
                        if arrival_time + walk + CHANGE < ready[neighbour]:
                            ready[neighbour] = arrival_time + walk + CHANGE
                            if arrival_time + walk < arrival[neighbour]:
                                arrival[neighbour] = arrival_time + walk
        return arrival


def seat_plan(pop: dict) -> tuple[dict, dict]:
    """For each partition the pairs (municipality, seat) of all members that lose their seat,
    and for each such municipality the seats it has to reach in any partition."""
    partitions = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    seats_needed = collections.defaultdict(set)
    plan = {}
    for partition in balance.NAMES:
        units = collections.defaultdict(list)
        for row in partitions:
            units[row[partition]].append(row["gkz"])
        losing = []
        for members in units.values():
            seat = max(members, key=lambda code: pop[code])
            losing += [(code, seat) for code in members if code != seat]
            for code in members:
                if code != seat:
                    seats_needed[code].add(seat)
        plan[partition] = losing
    return plan, seats_needed


def move_points_without_stop(codes: set, rows: list, polys: dict, points: dict, network: Network, departures: collections.Counter) -> list[str]:
    """Move settlement points with no stop within ACCESS; returns a note per moved point."""
    # a settlement point without any stop within ACCESS (Laterns, whose fallback point lies
    # away from the village) moves to the stop inside the municipality with the most
    # departures on the day
    moved = []
    for code in sorted(codes):
        if network.tree.query_ball_point(points[code], ACCESS):
            continue
        inside = [position for position, _ in enumerate(network.stop_ids) if polys[code].contains(Point(*network.xy[position]))]
        if inside:
            best = max(inside, key=lambda position: departures[network.stop_ids[position]])
            points[code] = tuple(network.xy[best])
            municipality = [row[COL_MUNICIPALITY] for row in rows if row["gkz"] == code][0]
            moved.append(f"{municipality} → {network.stops[network.stop_ids[best]][2]}")
    return moved


def journey_times(seats_needed: dict, points: dict, near: dict, network: Network) -> dict:
    """Median minutes over STARTS from each municipality to each seat it needs; inf without connection."""
    times = {}
    for code in sorted(seats_needed):
        arrivals = [network.earliest_arrival(near[code], start) for start in STARTS]
        for seat in seats_needed[code]:
            # walking the whole way is also allowed
            direct = walk_s(np.hypot(*(np.array(points[code]) - np.array(points[seat]))))
            minutes = []
            for start, arrival in zip(STARTS, arrivals):
                best = min([arrival[stop] + walk for stop, walk in near[seat]] + [np.inf])
                best = min(best, start + direct)
                minutes.append((best - start) / 60 if best <= LIMIT else np.inf)
            times[(code, seat)] = float(np.median(minutes))
    return times


def read_car_times() -> dict:
    """(from, to) -> drive minutes from travel_time_seat.csv of roads.py."""
    matrix = list(csv.reader((paths.DERIVED / "travel_time_seat.csv").open(encoding="utf-8")))
    car = {}
    for row in matrix[1:]:
        for to_code, value in zip(matrix[0][1:], row[1:]):
            car[(row[0], to_code)] = float(value)
    return car


def old_population() -> dict:
    """Municipality code -> inhabitants aged OLD_AGE and over on 1.1.2024."""
    out = collections.Counter()
    with open(paths.RAW / "bevstand_2024.csv", encoding="utf-8") as file:
        for row in csv.DictReader(file, delimiter=";"):
            age_code = row[COL_AGE_GROUP]
            if age_code.startswith(AGE_CODE_OLDEST) or (age_code.startswith(AGE_CODE_PREFIX) and int(age_code.removeprefix(AGE_CODE_PREFIX)) - 1 >= OLD_AGE):
                out[row[COL_MUNICIPALITY_CURRENT].split("-")[1]] += int(row[COL_POPULATION_JAN1])
    return out


def partition_line(label: str, losing: list, times: dict, car: dict, pop: dict, names: dict, total: float,
                   old: dict, old_total: float) -> str:
    minutes = np.array([times[pair] for pair in losing])
    weights = np.array([pop[code] for code, _ in losing], float)
    reachable = np.isfinite(minutes)
    ratio = np.median([times[pair] / car[pair] for pair in losing if np.isfinite(times[pair]) and car[pair] > 0])
    farthest = sorted(losing, key=lambda pair: -times[pair])[:3]
    via_mittelberg = [code for code, seat in losing if "Mittelberg" in (names[code], names[seat])]
    weighted_mean = (minutes[reachable] * weights[reachable]).sum() / weights[reachable].sum()
    old_weights = np.array([old[code] for code, _ in losing], float)
    line = (
        f"{label} | {len(losing)} | {np.median(minutes):.1f} | {weighted_mean:.1f} | {minutes.max():.1f} | "
        f"{weights[minutes > 30].sum() / total:.1%} | {weights[minutes > 60].sum() / total:.1%} | "
        f"{old_weights[minutes > 30].sum() / old_total:.1%} | {old_weights[minutes > 60].sum() / old_total:.1%} | "
        f"{(~reachable).sum()} ({weights[~reachable].sum():,.0f} inhabitants) | {ratio:.1f} | "
    )
    line += ", ".join(f"{names[code]}→{names[seat]} {times[(code, seat)]:.0f}" for code, seat in farthest)
    if via_mittelberg:
        line += f" | via Mittelberg: {len(via_mittelberg)} municipalities"
    return line


def check_time(code: str, seat: str, near: dict, network: Network) -> float:
    """Median minutes for a pair outside the plan; unlike journey_times without the walk the whole way."""
    arrivals = [network.earliest_arrival(near[code], start) for start in STARTS]
    minutes = [(min([arrival[stop] + walk for stop, walk in near[seat]] + [np.inf]) - start) / 60 for start, arrival in zip(STARTS, arrivals)]
    return float(np.median([value if value * 60 + start <= LIMIT else np.inf for value, start in zip(minutes, STARTS)]))


def analyse(day, rows, polys, area, pts, fallback) -> str:
    codes = {row["gkz"] for row in rows}
    stops, connections, departures, feed_lines = read_feeds(day, area)
    network = Network(stops, connections)

    pop = fag.load_population()
    names = {row["gkz"]: row[COL_MUNICIPALITY] for row in rows}
    plan, seats_needed = seat_plan(pop)
    moved = move_points_without_stop(codes, rows, polys, pts, network, departures)
    near = {code: network.access(pts[code]) for code in codes}
    times = journey_times(seats_needed, pts, near, network)

    car = read_car_times()
    total = sum(pop[code] for code in names)
    old = old_population()
    old_total = sum(old[code] for code in names)
    out = [
        "Way to the seat by bus and train for municipalities that lose the seat (transit.py)",
        f"Source: vmobil GTFS ({VMOBIL_PUBLISHER}, sample data set 03.07.2026, licence with attribution), ÖBB GTFS 2026 (CC BY 4.0)",
        f"reference day {day:%d.%m.%Y} (Tuesday), departure 7:00 to 9:00 every 15 min, median over nine times, no arrival by 12:00 = no connection",
        f"on foot: access up to {ACCESS:.0f} m, transfer up to {TRANSFER:.0f} m, beeline x {DETOUR} at {WALK_KMH} km/h, {CHANGE} s minimum transfer; seat = largest member by fag.load_pop",
        *feed_lines,
        f"stops in Vorarlberg with {MARGIN // 1000} km margin: {len(network.stop_ids)}, connections total {len(network.connections)}, settlement points with substitute point {fallback}",
        f"settlement point moved to the stop with the most departures: {moved}; after that without a stop within {ACCESS:.0f} m: {sorted(names[code] for code in codes if not near[code])}",
        "",
        f"partition | municipalities without the seat | median min | weighted mean min (only with a connection) | maximum | inhabitants of Vorarlberg over 30 min | over 60 min | aged {OLD_AGE} and over, over 30 min | over 60 min | no connection in the morning | median public transport/car | three farthest",
    ]
    for partition, label in balance.NAMES.items():
        out.append(partition_line(label, plan[partition], times, car, pop, names, total, old, old_total))
    out += ["", "check, median min (public transport | car):"]
    code_of = {name: code for code, name in names.items()}
    for origin_name, seat_name in CHECK_PAIRS:
        code = code_of[origin_name]
        seat = code_of[seat_name]
        if (code, seat) not in times:
            times[(code, seat)] = check_time(code, seat, near, network)
        out.append(f"  {origin_name} → {seat_name}: {times[(code, seat)]:.1f} | {car[(code, seat)]:.1f}")
    return "\n".join(out)


if __name__ == "__main__":
    sys.exit(main())
