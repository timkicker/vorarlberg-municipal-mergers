"""Building land reserves by municipal size in Vorarlberg (ÖROK monitoring 2025, VoGIS zoning).

Reads data/raw/oerok_building_land_2025.zip (GeoPackage of the ÖROK monitoring),
data/raw/vogis_building_land.csv, data/derived/pareto_partitions.csv and the population
through fag.load_population. Writes data/derived/building_land.txt.
"""

import collections
import csv
import sqlite3
import statistics
import sys
import tempfile
import zipfile

from shapely import wkb, wkt

from mergers import fag
from mergers import paths

CLASSES = ((0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, float("inf")))  # inhabitants
ALL = (0, float("inf"))  # class of all municipalities, reported last
VORARLBERG_PREFIX = "8"  # municipality codes of Vorarlberg start with 8

# GeoPackage geometry blob: an 8 byte header, then an envelope whose size in bytes
# depends on the envelope indicator in bits 1 to 3 of the flags byte, then the WKB geometry
GPKG_HEADER_BYTES = 8
GPKG_FLAGS_BYTE = 3
ENVELOPE = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}

# VoGIS uses the short names of two municipalities
ALIAS = {"Langen": "Langen bei Bregenz", "St. Anton": "St. Anton im Montafon"}
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vogis_building_land.csv
COL_GEOMETRY = "the_geom"  # WKT geometry column in vogis_building_land.csv
# query on the GeoPackage of the ÖROK monitoring; table, columns and values as in the source
RESERVES_QUERY = "select GKZ, ANBINDUNG_VERKEHR, Shape from Baulandreserven_2025_OGD where BL_KZ = '8' and BAULANDRESERVE = 1"
NO_ROAD_ACCESS = "0"  # value of ANBINDUNG_VERKEHR


def gpkg_area(blob: bytes) -> float:
    """Area of a GeoPackage geometry blob."""
    flags = blob[GPKG_FLAGS_BYTE]
    envelope_indicator = (flags >> 1) & 7
    start = GPKG_HEADER_BYTES + ENVELOPE[envelope_indicator]
    return wkb.loads(bytes(blob[start:])).area


def empty_reserve() -> list[float]:
    return [0.0, 0.0]


def reserves() -> dict:
    """municipality code -> [reserve area, reserve area without road access], square metres."""
    out = collections.defaultdict(empty_reserve)
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(paths.RAW / "oerok_building_land_2025.zip") as archive:
        name = next(member for member in archive.namelist() if member.endswith(".gpkg"))
        path = archive.extract(name, tmp)
        connection = sqlite3.connect(path)
        for municipality_code, road_access, shape in connection.execute(RESERVES_QUERY):
            area = gpkg_area(shape)
            cell = out[str(municipality_code)]
            cell[0] += area
            if str(road_access) == NO_ROAD_ACCESS:
                cell[1] += area
        connection.close()
    return out


def zoned(names: dict) -> tuple[dict, set]:
    """Zoned building land per municipality code, and the VoGIS names that match no municipality."""
    csv.field_size_limit(10**9)  # the WKT geometries exceed the default field size
    code = {name: municipality_code for municipality_code, name in names.items()}
    out = collections.Counter()
    unknown = set()
    with (paths.RAW / "vogis_building_land.csv").open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            municipality = row[COL_MUNICIPALITY]
            municipality_code = code.get(ALIAS.get(municipality, municipality))
            if municipality_code is None:
                unknown.add(municipality)
                continue
            out[municipality_code] += wkt.loads(row[COL_GEOMETRY]).area
    return out, unknown


def q(values):
    """First quartile, median and third quartile."""
    values = sorted(values)
    if len(values) < 2:
        return values[0], values[0], values[0]
    first, _, third = statistics.quantiles(values, n=4)
    return first, statistics.median(values), third


def class_name(lower: float, upper: float) -> str:
    if (lower, upper) == ALL:
        return "all"
    if upper == float("inf"):
        return f"from {lower:,}"
    return f"{lower:,} to under {upper:,}"


def class_line(lower: float, upper: float, population: dict, reserve: dict, zoned_area: dict) -> str:
    codes = [code for code in population if lower <= population[code] < upper]
    columns = [
        q([reserve[code][0] / population[code] for code in codes]),
        q([zoned_area[code] / population[code] for code in codes]),
        q([100 * reserve[code][0] / zoned_area[code] for code in codes if zoned_area[code]]),
        q([100 * reserve[code][1] / reserve[code][0] for code in codes if reserve[code][0]]),
    ]
    cells = " | ".join(f"{first:,.0f} / {median:,.0f} / {third:,.0f}" for first, median, third in columns)
    return f"  {class_name(lower, upper)} | {len(codes)} | " + cells


def main() -> None:
    population = {code: inhabitants for code, inhabitants in fag.load_population().items() if code.startswith(VORARLBERG_PREFIX)}
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        names = {row["gkz"]: row["municipality"] for row in csv.DictReader(file)}
    reserve = reserves()
    zoned_area, unknown = zoned(names)
    lines = ["Building land reserves by municipal size (building_land.py)", ""]
    lines.append(f"municipalities with reserves {len(reserve)}, with zoned building land {len(zoned_area)}, names without assignment: {', '.join(sorted(unknown)) or 'none'}")
    larger = [names[code] for code in population if zoned_area[code] and reserve[code][0] > zoned_area[code]]
    lines.append(f"reserves larger than zoned building land: {', '.join(larger) or 'none'}")
    lines.append("")
    lines.append("Class | municipalities | reserves m2 per inhabitant | zoned building land m2 per inhabitant | reserves in % of zoned building land | reserves without road access in %  (each quartile 1, median, quartile 3)")
    for lower, upper in CLASSES + (ALL,):
        lines.append(class_line(lower, upper, population, reserve, zoned_area))
    total_reserve = sum(cell[0] for cell in reserve.values())
    total_zoned = sum(zoned_area.values())
    total_population = sum(population.values())
    without_road = sum(cell[1] for cell in reserve.values())
    lines.append("")
    lines.append(f"State: reserves {total_reserve / 1e6:,.1f} km2, zoned building land {total_zoned / 1e6:,.1f} km2, share {total_reserve / total_zoned:.1%}, per inhabitant {total_reserve / total_population:,.0f} m2, without road access {without_road / total_reserve:.1%}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "building_land.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
