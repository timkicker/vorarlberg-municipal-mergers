"""What is in each municipality: schools, childcare, fire brigade, town hall, post, doctor, food shop.

Fire brigade, town hall, post, doctor and food shop come from OpenStreetMap, schools and
childcare from the official lists. Each object is assigned to the municipality whose polygon
holds it.

Reads data/derived/pareto_partitions.csv, data/derived/fag_units.csv,
data/raw/boundaries_statat_2026.geojson, data/raw/vbg_childcare_facilities.csv,
data/raw/vbg_schools.csv and the OSM cache data/raw/osm/services_vbg.json, which is extracted
from data/raw/osm_austria_261119.osm.pbf when missing. Population through fag.load_population.
Writes data/derived/services.txt and data/derived/services.csv.
"""

import collections
import csv
import json
import sys

import osmium
import pyproj
from shapely.geometry import Point, shape
from shapely.ops import unary_union
from shapely.strtree import STRtree

from mergers import fag
from mergers import personnel
from mergers import paths

PBF = paths.RAW / "osm_austria_261119.osm.pbf"
CACHE = paths.RAW / "osm" / "services_vbg.json"
MUNICIPALITIES = 96  # municipalities of Vorarlberg
WGS84 = 4326  # EPSG code, longitude and latitude of OSM
AUSTRIA_LAMBERT = 31287  # EPSG code, metric projection of the boundary file
# Kind keys stored in the OSM cache services_vbg.json written by extract()
KIND_SCHOOL = "school"  # official schools
KIND_FIRE_BRIGADE = "fire_brigade"
KIND_TOWN_HALL = "town_hall"
KIND_POST = "post_office"
KIND_DOCTOR = "doctor_pharmacy"  # doctor or pharmacy
KIND_GROCERY = "grocery"  # food shop
KIND_SCHOOL_OSM = "school_osm"  # schools in OSM, only to check the official list
KIND_KINDERGARTEN_OSM = "kindergarten_osm"  # kindergartens in OSM, only to check the official list
# Kinds counted from the official lists only
KIND_PRIMARY = "primary_school"
KIND_MIDDLE = "middle_school"
KIND_CHILDCARE = "childcare"
OFFICIAL_KINDS = (KIND_CHILDCARE, KIND_SCHOOL, KIND_PRIMARY, KIND_MIDDLE)
# facilities checked for the members of a merged unit outside its seat
SEAT_KINDS = (KIND_TOWN_HALL, KIND_PRIMARY, KIND_FIRE_BRIGADE)
# Column and values of vbg_schools.csv, the school list for Vorarlberg
COL_SCHOOL_TYPE = "haupttyp"  # main school type
TYPE_PRIMARY = "VS"  # type prefix of primary schools
TYPE_MIDDLE = "NMS"  # type code of middle schools
# kinds in output order, with the English column names
KINDS = (KIND_SCHOOL, KIND_PRIMARY, KIND_MIDDLE, KIND_CHILDCARE, KIND_FIRE_BRIGADE, KIND_TOWN_HALL, KIND_POST, KIND_DOCTOR, KIND_GROCERY)
COLUMN = {
    KIND_SCHOOL: "school",
    KIND_PRIMARY: "primary_school",
    KIND_MIDDLE: "middle_school",
    KIND_CHILDCARE: "childcare",
    KIND_FIRE_BRIGADE: "fire_brigade",
    KIND_TOWN_HALL: "town_hall",
    KIND_POST: "post_office",
    KIND_DOCTOR: "doctor_pharmacy",
    KIND_GROCERY: "grocery",
}


def kind(tags) -> str | None:
    """Kind of an OSM object from its tags, None if it is none of the counted kinds."""
    amenity = tags.get("amenity")
    shop = tags.get("shop")
    healthcare = tags.get("healthcare")
    if amenity == "school":
        return KIND_SCHOOL_OSM
    if amenity == "kindergarten":
        return KIND_KINDERGARTEN_OSM
    if amenity == "fire_station":
        return KIND_FIRE_BRIGADE
    if amenity == "townhall":
        return KIND_TOWN_HALL
    if amenity == "post_office":
        return KIND_POST
    if amenity in ("doctors", "pharmacy") or healthcare == "doctor":
        return KIND_DOCTOR
    if shop in ("supermarket", "convenience"):
        return KIND_GROCERY
    return None


def position(osm_object) -> tuple[float, float] | None:
    """Longitude and latitude of a node, or the mean of the valid node positions of a way."""
    if osm_object.is_node():
        return osm_object.location.lon, osm_object.location.lat
    locations = [node.location for node in osm_object.nodes if node.location.valid()]
    if not locations:
        return None
    longitude = sum(location.lon for location in locations) / len(locations)
    latitude = sum(location.lat for location in locations) / len(locations)
    return longitude, latitude


def extract(bbox) -> list:
    """(kind, longitude, latitude, name) of every counted OSM object in the box, also written to CACHE."""
    west, south, east, north = bbox
    out = []
    key_filter = osmium.filter.KeyFilter("amenity", "shop", "healthcare")
    processor = osmium.FileProcessor(str(PBF), osmium.osm.NODE | osmium.osm.WAY).with_locations().with_filter(key_filter)
    for osm_object in processor:
        object_kind = kind(osm_object.tags)
        if not object_kind:
            continue
        coordinates = position(osm_object)
        if coordinates is None:
            continue
        longitude, latitude = coordinates
        if west <= longitude <= east and south <= latitude <= north:
            out.append((object_kind, longitude, latitude, osm_object.tags.get("name", "")))
    CACHE.write_text(json.dumps(out, ensure_ascii=False))
    return out


def load_osm_points(polygons: dict) -> list:
    """Cached OSM objects, or a fresh extract over the bounding box of all polygons."""
    if CACHE.exists():
        return json.loads(CACHE.read_text())
    to_degrees = pyproj.Transformer.from_crs(AUSTRIA_LAMBERT, WGS84, always_xy=True).transform
    x_min, y_min, x_max, y_max = unary_union(list(polygons.values())).bounds
    longitudes, latitudes = to_degrees([x_min, x_min, x_max, x_max], [y_min, y_max, y_min, y_max])
    return extract((min(longitudes), min(latitudes), max(longitudes), max(latitudes)))


def count_osm(polygons: dict, counts: dict) -> None:
    """Add every OSM object to the count of the municipality whose polygon holds it."""
    to_metres = pyproj.Transformer.from_crs(WGS84, AUSTRIA_LAMBERT, always_xy=True).transform
    codes = list(polygons)
    tree = STRtree([polygons[code] for code in codes])
    for object_kind, longitude, latitude, _ in load_osm_points(polygons):
        x, y = to_metres(longitude, latitude)
        hit = tree.query(Point(x, y), predicate="within")
        if len(hit):
            counts[codes[hit[0]]][object_kind] += 1


def count_official(counts: dict) -> None:
    """Add childcare facilities and schools from the official lists."""
    with open(paths.RAW / "vbg_childcare_facilities.csv", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file, delimiter=";"):
            counts[row["gkz"]][KIND_CHILDCARE] += 1
    with open(paths.RAW / "vbg_schools.csv", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file, delimiter=";"):
            school_type = row[COL_SCHOOL_TYPE]
            counts[row["gkz"]][KIND_SCHOOL] += 1
            if school_type.startswith(TYPE_PRIMARY):
                counts[row["gkz"]][KIND_PRIMARY] += 1
            if TYPE_MIDDLE in school_type:
                counts[row["gkz"]][KIND_MIDDLE] += 1


def share_with(codes, counts: dict, object_kind: str) -> float:
    return sum(1 for code in codes if counts[code][object_kind]) / len(codes)


def with_kind(names: dict, counts: dict, object_kind: str) -> int:
    """Municipalities with at least one object of the kind."""
    return sum(1 for code in names if counts[code][object_kind])


def without_kind(names: dict, counts: dict, population: dict, object_kind: str) -> str:
    """'name (population)' of every municipality without an object of the kind, sorted."""
    return ", ".join(sorted(f"{names[code]} ({population[code]})" for code in names if not counts[code][object_kind]))


def size_class_lines(names: dict, counts: dict, population: dict) -> list[str]:
    lines = ["1. share of municipalities with at least one facility, by population 2024"]
    lines.append("  class | municipalities | " + " | ".join(COLUMN[object_kind] for object_kind in KINDS))
    by_class = collections.defaultdict(list)
    for code in names:
        by_class[personnel.size_class_of(population[code])].append(code)
    for size_class in sorted(by_class):
        codes = by_class[size_class]
        shares = " | ".join(f"{share_with(codes, counts, object_kind):.0%}" for object_kind in KINDS)
        lines.append(f"  {personnel.LABELS[size_class]} | {len(codes)} | " + shares)
    shares = " | ".join(f"{sum(1 for code in names if counts[code][object_kind]) / MUNICIPALITIES:.0%}" for object_kind in KINDS)
    lines.append(f"  all | {MUNICIPALITIES} | " + shares)
    lines.append("")
    return lines


def check_lines(names: dict, counts: dict, population: dict) -> list[str]:
    """Official lists against OSM."""
    both = sum(1 for code in names if counts[code][KIND_KINDERGARTEN_OSM] and counts[code][KIND_CHILDCARE])
    official_facilities = sum(counts[code][KIND_CHILDCARE] for code in names)
    osm_facilities = sum(counts[code][KIND_KINDERGARTEN_OSM] for code in names)
    lines = [
        f"2. check childcare: municipalities with an official facility {with_kind(names, counts, KIND_CHILDCARE)}, "
        f"with OSM kindergarten {with_kind(names, counts, KIND_KINDERGARTEN_OSM)}, both {both}; "
        f"facilities official {official_facilities}, OSM {osm_facilities}"
    ]
    official_only = sorted(names[code] for code in names if counts[code][KIND_CHILDCARE] and not counts[code][KIND_KINDERGARTEN_OSM])
    lines.append("   municipalities with official, without OSM: " + ", ".join(official_only))
    lines.append(f"   check schools: municipalities with an official school {with_kind(names, counts, KIND_SCHOOL)}, with OSM school {with_kind(names, counts, KIND_SCHOOL_OSM)}")
    lines.append("   without an official school: " + without_kind(names, counts, population, KIND_SCHOOL))
    lines.append("   without a primary school: " + without_kind(names, counts, population, KIND_PRIMARY))
    lines.append("   without a school in OSM: " + without_kind(names, counts, population, KIND_SCHOOL_OSM))
    lines.append("   without a fire brigade in OSM: " + without_kind(names, counts, population, KIND_FIRE_BRIGADE))
    lines.append("")
    return lines


def partition_lines(names: dict, counts: dict, population: dict) -> list[str]:
    """Inhabitants outside the seat of each merged unit whose municipality keeps all of SEAT_KINDS."""
    lines = ["3. per partition: share of inhabitants outside the seat whose municipality has a town hall, primary school and fire brigade today (schools official)"]
    units_by_partition = collections.defaultdict(list)
    with open(paths.DERIVED / "fag_units.csv") as file:
        for row in csv.DictReader(file):
            units_by_partition[row["partition"]].append(row)
    code_by_name = {name: code for code, name in names.items()}

    def inhabitants(code: str):
        return population[code]

    for cut, units in units_by_partition.items():
        outside_seat = 0
        with_all = 0
        for unit in units:
            members = [code_by_name[member] for member in unit["members"].split(";")]
            if len(members) < 2:
                continue
            # the largest member is taken as the seat
            seat = max(members, key=inhabitants)
            for code in members:
                if code == seat:
                    continue
                outside_seat += population[code]
                if all(counts[code][object_kind] for object_kind in SEAT_KINDS):
                    with_all += population[code]
        if outside_seat:
            lines.append(f"  {cut}: inhabitants outside the seat {outside_seat:,}, of these with all three {with_all / outside_seat:.0%}")
        else:
            lines.append(f"  {cut}: none")
    return lines


def write_csv(names: dict, counts: dict, population: dict) -> None:
    with open(paths.DERIVED / "services.csv", "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["gkz", "municipality", "pop_2024", *(COLUMN[object_kind] for object_kind in KINDS), KIND_KINDERGARTEN_OSM, KIND_SCHOOL_OSM])
        for code in sorted(names):
            kind_counts = [counts[code][object_kind] for object_kind in KINDS]
            writer.writerow([code, names[code], population[code], *kind_counts, counts[code][KIND_KINDERGARTEN_OSM], counts[code][KIND_SCHOOL_OSM]])


def main() -> None:
    with open(paths.DERIVED / "pareto_partitions.csv") as file:
        names = {row["gkz"]: row["municipality"] for row in csv.DictReader(file)}
    boundaries = json.loads((paths.RAW / "boundaries_statat_2026.geojson").read_text())
    polygons = {}
    for feature in boundaries["features"]:
        code = feature["properties"]["g_id"]
        if code in names:
            polygons[code] = shape(feature["geometry"])
    assert len(polygons) == MUNICIPALITIES
    counts = collections.defaultdict(collections.Counter)
    count_osm(polygons, counts)
    count_official(counts)
    population = fag.load_population()

    all_objects = sum(sum(counter.values()) for counter in counts.values())
    official_objects = sum(counter[object_kind] for counter in counts.values() for object_kind in OFFICIAL_KINDS)
    childcare = sum(counter[KIND_CHILDCARE] for counter in counts.values())
    lines = [f"OSM objects in Vorarlberg: {all_objects - official_objects}, official childcare: {childcare}", ""]
    lines += size_class_lines(names, counts, population)
    lines += check_lines(names, counts, population)
    lines += partition_lines(names, counts, population)

    write_csv(names, counts, population)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "services.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
