"""Commuter flows of the 96 municipalities, commuter atlas of Statistics Austria, 31.10.2024.

Source is the register-based labour market statistics 2024 (layer ATLAS_PENDLER_CONFIG).
The list layer gives every destination of the out-commuters of one
municipality. Destination geo_id "8" is abroad: the atlas front end defines
code_ausl = '00008' and labels it as abroad (js/globals_ui.js,
js/uiHelper.js). The info layer gives out-commuters, in-commuters and non-commuters
per municipality; non-commuters are employed residents working in their own municipality
and fill the diagonal of the flow matrix.

Reads data/raw/vbg_regional_divisions.csv and data/raw/commuters_2024_raw/ (info_GKZ.json and
ausp_GKZ.json per municipality). Writes data/derived/commuters_2024.csv and
commuters_2024_municipalities.csv.
"""

import csv
import json
import pathlib
import sys
from mergers import paths

COMMUTER_DIR = paths.RAW / "commuters_2024_raw"  # one JSON file per municipality
ABROAD = "abroad"
ABROAD_GEO_ID = "8"  # destination geo_id of the atlas for abroad
# fields of the info layer of the commuter atlas
KEY_OUT = "ausp"  # out-commuters
KEY_IN = "einp"  # in-commuters
KEY_NON = "nichtp"  # employed residents who work in their own municipality
KEY_COUNT = "v1"  # commuters to one destination in the list layer


def props(path: pathlib.Path) -> list[dict]:
    """Properties of every feature of an atlas layer file."""
    return [feature["properties"] for feature in json.loads(path.read_text())["features"]]


def read_municipality(code: str, flows: list, info: dict, errors: list) -> None:
    """Add the flows and the info record of one municipality; note a mismatch of list and total."""
    (record,) = props(COMMUTER_DIR / f"info_{code}.json")
    assert record["geo_id"] == code
    info[code] = {key: int(record[key]) for key in (KEY_OUT, KEY_IN, KEY_NON)}
    destinations = props(COMMUTER_DIR / f"ausp_{code}.json")
    total = sum(destination[KEY_COUNT] for destination in destinations)
    if total != info[code][KEY_OUT]:
        errors.append(f"{code}: list {total}, {KEY_OUT} {info[code][KEY_OUT]}")
    for destination in destinations:
        to = ABROAD if destination["geo_id"] == ABROAD_GEO_ID else destination["geo_id"]
        # any other destination is an Austrian municipality code, never the origin itself
        assert to == ABROAD or (len(to) == 5 and to != code), destination
        flows.append((code, to, destination[KEY_COUNT]))


def write_tables(codes: list, flows: list, info: dict) -> None:
    paths.DERIVED.mkdir(parents=True, exist_ok=True)
    with (paths.DERIVED / "commuters_2024.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["from_gkz", "to", "count"])
        writer.writerows(sorted(flows))
    with (paths.DERIVED / "commuters_2024_municipalities.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["gkz", "out_commuters", "in_commuters", "non_commuters"])
        for code in codes:
            writer.writerow([code, info[code][KEY_OUT], info[code][KEY_IN], info[code][KEY_NON]])


def main() -> None:
    codes = [row["gkz"] for row in csv.DictReader((paths.RAW / "vbg_regional_divisions.csv").open(encoding="utf-8"), delimiter=";")]
    flows = []
    info = {}
    errors = []
    for code in codes:
        read_municipality(code, flows, info, errors)
    write_tables(codes, flows, info)

    inside = set(codes)
    # in-commuters from Vorarlberg alone cannot exceed all in-commuters of the info layer
    into = {code: 0 for code in codes}
    for _, to, count in flows:
        if to in inside:
            into[to] += count
    over = [code for code in codes if into[code] > info[code][KEY_IN]]

    def total_to(destination_matches) -> int:
        return sum(count for _, to, count in flows if destination_matches(to))

    to_vorarlberg = total_to(lambda to: to in inside)
    abroad = total_to(lambda to: to == ABROAD)
    rest_of_austria = total_to(lambda to: to not in inside and to != ABROAD)
    print("flows", len(flows), f"difference list/{KEY_OUT}", errors or "none")
    print(f"in-commuters from Vbg larger than {KEY_IN}:", over or "never")
    print("out-commuters total", sum(count for *_, count in flows), "of these to Vbg", to_vorarlberg, "abroad", abroad, "rest of AT", rest_of_austria)
    print("non-commuters total", sum(record[KEY_NON] for record in info.values()))


if __name__ == "__main__":
    sys.exit(main())
