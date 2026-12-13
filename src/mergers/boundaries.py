"""Merged units that cross political district or court district boundaries.

Reads data/raw/vbg_court_districts.csv and from data/derived pareto_partitions.csv and
fag_units.csv. Writes data/derived/boundaries.txt.
"""

import collections
import csv
import sys
from mergers import paths

# columns of vbg_court_districts.csv
COL_MUNICIPALITY = "municipality"  # municipality name
COL_COURT = "court_district"  # district court
DISTRICT_PREFIX = "Bezirk "  # prefix of the district names in the column "official district"
MUNICIPALITY_COUNT = 96  # municipalities of Vorarlberg


def read_courts(districts: dict) -> dict:
    """Municipality name -> district court; stops unless the list covers exactly the municipalities of districts."""
    court = {}
    for row in csv.DictReader(open(paths.RAW / "vbg_court_districts.csv")):
        if row[COL_MUNICIPALITY] in court:
            raise SystemExit(f"duplicate: {row[COL_MUNICIPALITY]}")
        court[row[COL_MUNICIPALITY]] = row[COL_COURT]
    if set(court) != set(districts) or len(court) != MUNICIPALITY_COUNT:
        raise SystemExit("court list does not cover exactly the 96 municipalities")
    return court


def merged_units() -> dict:
    """Partition -> merged units as (unit name, member names, inhabitants), from fag_units.csv."""
    units = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        member_names = row["members"].split(";")
        if len(member_names) > 1:
            units[row["partition"]].append((row["unit"], member_names, int(row["pop"])))
    return units


def main() -> None:
    partitions = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    district = {row["municipality"]: row["official district"] for row in partitions}
    court = read_courts(district)
    lines = [
        "Units across district and court district boundaries (boundaries.py)",
        "",
        "partition | merged units | inhabitants in them | across a district boundary (units, inhabitants, share of inhabitants) | across a court district boundary (units, inhabitants, share of inhabitants)",
    ]
    detail = []
    for partition, units in merged_units().items():
        inhabitants = sum(unit_pop for _, _, unit_pop in units)
        district_units = 0
        district_pop = 0
        court_units = 0
        court_pop = 0
        for unit_name, member_names, unit_pop in units:
            districts = sorted({district[member] for member in member_names})
            courts = sorted({court[member] for member in member_names})
            if len(districts) > 1:
                district_units += 1
                district_pop += unit_pop
            if len(courts) > 1:
                court_units += 1
                court_pop += unit_pop
            if len(districts) > 1 or len(courts) > 1:
                parts = []
                for member in member_names:
                    parts.append(f"{member} ({district[member].replace(DISTRICT_PREFIX, '')}, court {court[member]})")
                detail.append(f"  {partition} | {unit_name} | {unit_pop:,} inhabitants | districts {len(districts)}, courts {len(courts)} | " + "; ".join(parts))
        lines.append(
            f"{partition} | {len(units)} | {inhabitants:,} | {district_units}, {district_pop:,}, {district_pop / inhabitants:.0%}"
            f" | {court_units}, {court_pop:,}, {court_pop / inhabitants:.0%}"
        )
    lines += ["", "units across boundaries:"] + detail
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "boundaries.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
