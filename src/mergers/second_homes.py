"""Second home levy: category of the merged municipality (ZWAbgG § 5).

A merged municipality gets the category that its combined share of dwellings without a main
residence gives. Members that fall to a lower category lose at most the difference of the
annual maximum for each such dwelling.

Reads data/raw/zag_2026.ods, data/raw/zag_2027.ods and data/derived/pareto_partitions.csv.
Writes data/derived/second_homes.txt.
"""

import collections
import csv
import html
import re
import sys
import zipfile

from mergers import paths

ODS = paths.RAW / "zag_{}.ods"
CUTS = ("Threshold 2000", "Threshold 3500", "Threshold 5000", "official planning region", "official region", "official district")
CAP = {"A": 2775, "B": 2115, "C": 1230}  # annual maximum per dwelling, as of 2023
RANK = {"A": 2, "B": 1, "C": 0}
# ZWAbgG § 5(1): share of dwellings without a main residence above which a category applies
SHARE_A = 0.30
SHARE_B = 0.15
EXAMPLES = 5  # members with the most such dwellings named per partition

# rows and cells of the content.xml of an ODS file
ROW_RE = r"<table:table-row[^>]*>(.*?)</table:table-row>"
CELL_RE = r"<table:table-cell([^>]*)(?:/>|>(.*?)</table:table-cell>)"
TAG_RE = r"<[^>]+>"


def cat(share: float) -> str:
    """Category from the share of dwellings without a main residence."""
    if share > SHARE_A:
        return "A"
    if share > SHARE_B:
        return "B"
    return "C"


def cell_texts(row_xml: str) -> list[str]:
    texts = []
    for _, content in re.findall(CELL_RE, row_xml, re.S):
        texts.append(html.unescape(re.sub(TAG_RE, "", content or "")).strip())
    return texts


def read(year: int) -> dict:
    """municipality name -> (category, dwellings with main residence, dwellings without), from the ZAG list."""
    content = zipfile.ZipFile(str(ODS).format(year)).read("content.xml").decode()
    out = {}
    for row_xml in re.findall(ROW_RE, content, re.S):
        values = cell_texts(row_xml)
        # data rows have a name, a category and two counts; headers and notes do not
        if len(values) >= 4 and values[1] in RANK and values[2].isdigit():
            out[values[0]] = (values[1], int(values[2]), int(values[3]))
    return out


def merged_category(members: list[str], listing: dict) -> str:
    with_main_residence = sum(listing[name][1] for name in members)
    without_main_residence = sum(listing[name][2] for name in members)
    return cat(without_main_residence / (with_main_residence + without_main_residence))


def second_dwellings(entry: tuple) -> int:
    return entry[3]


def partition_line(cut: str, partition_rows: list[dict], name: dict, listing: dict) -> str:
    members_by_unit = collections.defaultdict(list)
    for row in partition_rows:
        members_by_unit[row[cut]].append(name[row["gkz"]])
    lower = []  # (name, old category, new category, dwellings without main residence)
    higher = []
    loss = 0.0
    for members in members_by_unit.values():
        new_category = merged_category(members, listing)
        for member in members:
            old_category, _, dwellings = listing[member]
            if RANK[new_category] < RANK[old_category]:
                lower.append((member, old_category, new_category, dwellings))
                loss += dwellings * (CAP[old_category] - CAP[new_category])
            elif RANK[new_category] > RANK[old_category]:
                higher.append(member)
    examples = sorted(lower, key=lambda entry: -second_dwellings(entry))[:EXAMPLES]
    example_text = ", ".join(f"{member} {old}→{new} ({dwellings:,})" for member, old, new, dwellings in examples)
    dwellings_lower = sum(second_dwellings(entry) for entry in lower)
    return f"  {cut} | {len(lower)} | {dwellings_lower:,} | {len(higher)} | {loss / 1e6:.1f} | " + example_text


def main() -> None:
    listing = read(2027)
    listing_previous = read(2026)
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        partition_rows = list(csv.DictReader(file))
    name = {row["gkz"]: row["municipality"] for row in partition_rows}
    missing = sorted(set(name.values()) - set(listing))
    assert not missing, f"names missing from the list: {missing}"
    # the thresholds of § 5(1) should reproduce the category in the list
    deviations = []
    for municipality, (category, with_main_residence, without_main_residence) in listing.items():
        if cat(without_main_residence / (with_main_residence + without_main_residence)) != category:
            deviations.append(municipality)
    category_counts = ", ".join(f"{category} {sum(entry[0] == category for entry in listing.values())}" for category in "ABC")
    changed = sorted(municipality for municipality in listing if municipality in listing_previous and listing_previous[municipality][0] != listing[municipality][0])
    total_dwellings = sum(entry[2] for entry in listing.values())
    out = ["Second home levy: category of the merged municipality (second_homes.py)",
           "Source: list of the state ZAG 2027 (reference date 31.12.2025), ZWAbgG LGBl. 59/2023 as amended by 27/2024, § 5(1)",
           f"municipalities in the list: {len(listing)}; control of the thresholds against the category in the list, deviations: {len(deviations)} {deviations}",
           "categories 2027: " + category_counts + "; different from 2026: " + str(changed),
           f"dwellings without a main residence in total: {total_dwellings:,}", "",
           "Partition | municipalities with a lower category | their dwellings without main residence | with a higher category | upper bound of the loss m euro (dwellings x difference of the annual maximum) | examples lower"]
    for cut in CUTS:
        out.append(partition_line(cut, partition_rows, name, listing))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "second_homes.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
