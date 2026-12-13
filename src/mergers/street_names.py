"""Street names that would occur twice in a merged municipality and the addresses on them.

Street names are compared in lower case. Where a name occurs in several members of a merged
unit, the member with the most addresses keeps it and the addresses of the others are
counted as to be renamed.

Data: Austrian address register (BEV), reference date data of 01.04.2026.
Reads data/raw/bev_address_register_20260401.zip and data/derived/pareto_partitions.csv.
Writes data/derived/street_names.txt.
"""

import collections
import csv
import io
import sys
import zipfile

from mergers import paths

ZIP = paths.RAW / "bev_address_register_20260401.zip"
CUTS = ("Threshold 2000", "Threshold 3500", "Threshold 5000", "official planning region")
VORARLBERG_PREFIX = "8"  # municipality codes of Vorarlberg start with 8
LISTED_TODAY = 10  # municipalities named in section 1
LISTED_NAMES = 5  # most frequent duplicate names per partition
ADDRESS_REGISTER_NOTICE = "© Österreichisches Adressregister"  # mandatory attribution of the BEV address register licence
FILE_STREETS = "STRASSE.csv"  # street table in the BEV address register zip
FILE_ADDRESSES = "ADRESSE.csv"  # address table in the BEV address register zip
COL_STREET_NAME = "STRASSENNAME"  # column in STRASSE.csv of the BEV address register
COL_DELIVERY_PLACE = "ZUSTELLORT"  # column in STRASSE.csv of the BEV address register
COL_STREET_CODE = "SKZ"  # street code, in STRASSE.csv and ADRESSE.csv
COL_MUNICIPALITY_CODE = "GKZ"  # municipality code, in STRASSE.csv and ADRESSE.csv


def table(archive: zipfile.ZipFile, name: str):
    """Rows of one semicolon separated table in the zip."""
    with archive.open(name) as file:
        yield from csv.DictReader(io.TextIOWrapper(file, encoding="utf-8-sig"), delimiter=";")


def in_vorarlberg(row: dict) -> bool:
    return row[COL_MUNICIPALITY_CODE].startswith(VORARLBERG_PREFIX)


def duplicate_count(item: tuple) -> int:
    _, duplicates = item
    return -len(duplicates)


def partition_line(cut: str, partition_rows: list[dict], addresses_by_name: dict, addresses_per_municipality: dict) -> str:
    members_by_unit = collections.defaultdict(list)
    for row in partition_rows:
        members_by_unit[row[cut]].append(row["gkz"])
    merged_units = [codes for codes in members_by_unit.values() if len(codes) > 1]
    duplicates = 0
    to_rename = 0
    addresses_in_units = 0
    frequency = collections.Counter()
    for codes in merged_units:
        addresses_in_units += sum(addresses_per_municipality.get(code, 0) for code in codes)
        counts_by_name = collections.defaultdict(list)
        for code in codes:
            for street_name, addresses in addresses_by_name[code].items():
                counts_by_name[street_name].append(addresses)
        for street_name, address_counts in counts_by_name.items():
            if len(address_counts) > 1:
                duplicates += 1
                # the member with the most addresses on the street keeps the name
                to_rename += sum(address_counts) - max(address_counts)
                frequency[street_name] += len(address_counts)
    top = ", ".join(f"{street_name} {count}" for street_name, count in frequency.most_common(LISTED_NAMES))
    return f"  {cut} | {len(merged_units)} | {duplicates:,} | {to_rename:,} | {to_rename / addresses_in_units:.1%} | {top}"


def main() -> None:
    archive = zipfile.ZipFile(ZIP)
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        partition_rows = list(csv.DictReader(file))
    name = {row["gkz"]: row["municipality"] for row in partition_rows}
    streets = {row[COL_STREET_CODE]: row for row in table(archive, FILE_STREETS) if in_vorarlberg(row)}
    addresses_per_street = collections.Counter(row[COL_STREET_CODE] for row in table(archive, FILE_ADDRESSES) if in_vorarlberg(row))
    addresses_by_name = collections.defaultdict(collections.Counter)  # municipality code -> street name -> addresses
    streets_by_name = collections.defaultdict(collections.Counter)  # municipality code -> street name -> streets
    for street_code, street in streets.items():
        street_name = street[COL_STREET_NAME].strip().lower()
        addresses_by_name[street[COL_MUNICIPALITY_CODE]][street_name] += addresses_per_street[street_code]
        streets_by_name[street[COL_MUNICIPALITY_CODE]][street_name] += 1
    addresses_per_municipality = {code: sum(counts.values()) for code, counts in addresses_by_name.items()}
    duplicates_today = {}
    for code, counts in streets_by_name.items():
        duplicates_today[code] = [street_name for street_name, count in counts.items() if count > 1]
    other_place = 0
    for street in streets.values():
        municipality_name = name.get(street[COL_MUNICIPALITY_CODE], "").strip().lower()
        if street[COL_DELIVERY_PLACE].strip().lower() != municipality_name:
            other_place += 1
    most_duplicates = [f"{name.get(code, code)} {len(names)}" for code, names in sorted(duplicates_today.items(), key=duplicate_count) if names]
    out = ["Duplicate street names per partition (street_names.py)",
           f"{ADDRESS_REGISTER_NOTICE}, reference date data of 01.04.2026", "",
           f"streets {len(streets):,}, addresses {sum(addresses_per_municipality.values()):,}, municipalities with streets {len(addresses_by_name)} of {len(name)}", "",
           "1. today",
           f"  municipalities with a name more than once: {sum(1 for names in duplicates_today.values() if names)}, duplicate names together {sum(len(names) for names in duplicates_today.values())}",
           "  " + ", ".join(most_duplicates[:LISTED_TODAY]),
           f"  streets with delivery place unlike the municipality name: {other_place:,}", "",
           "2. per partition (only units with a merger)",
           "  partition | units | duplicate names | addresses to rename | share of the addresses of the units | most frequent names (municipalities)"]
    for cut in CUTS:
        out.append(partition_line(cut, partition_rows, addresses_by_name, addresses_per_municipality))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "street_names.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
