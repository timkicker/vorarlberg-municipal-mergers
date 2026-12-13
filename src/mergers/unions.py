"""Municipal unions of the 2016 cooperation study and what a merger does to them.

Per partition each union counts as (a) if all its members fall into one merged unit, as (b)
if they fall into fewer units than it has members, and as (c) otherwise.

Reads data/derived/coop2016.json, data/derived/coop2016_members.csv and
data/derived/pareto_partitions.csv. Writes data/derived/unions.txt.
"""

import collections
import csv
import json
import sys

from mergers import paths

CUTS = ("Threshold 2000", "Threshold 3500", "Threshold 5000", "official planning region")
EXAMPLE_CUT = "Threshold 3500"
EXAMPLES = 12  # unions named at EXAMPLE_CUT
# Values of legal_form in coop2016.json, as written in the 2016 cooperation study
FORM_UNION_GG_SHORT = "Gemeindeverband gem. Gemeindegesetz"  # municipal union under the GG, abbreviated
FORM_UNION = "Gemeindeverband"  # municipal union
FORM_UNION_GG = "Gemeindeverband gemäß Gemeindegesetz"  # municipal union under the GG
FORM_SCHOOL_UNION = "Gemeindeverband als gesetzlicher Schulerhalter"  # municipal union that runs a school
FORM_REGISTRY_UNION = "zusammengeschlossene Standesamts- und Staatsbürgerschaftsverbände"  # registry office and citizenship unions
FORM_ADMIN_PARTNERSHIP = "Verwaltungsgemeinschaft"  # administrative partnership
FORM_WATER_UNION = "Wasserverband gemäß Wasserrechtsgesetz"  # water union under the WRG
GROUPS = {
    FORM_UNION_GG_SHORT: "municipal union (GG)",
    FORM_UNION: "municipal union (GG)",
    FORM_UNION_GG: "municipal union (GG)",
    FORM_SCHOOL_UNION: "school union",
    FORM_REGISTRY_UNION: "registry office union",
    FORM_ADMIN_PARTNERSHIP: "administrative partnership",
    FORM_WATER_UNION: "water union (WRG)",
}


def group_line(cut: str, group: str, selected: dict, members: dict, unit_of: dict) -> str:
    union_ids = [union_id for union_id, union_group in selected.items() if group in ("all", union_group)]
    wholly_in_one = fewer_members = unchanged = 0
    memberships_before = memberships_after = 0
    for union_id in union_ids:
        units = {unit_of[code] for code in members[union_id]}
        memberships_before += len(members[union_id])
        memberships_after += len(units)
        if len(units) == 1:
            wholly_in_one += 1
        elif len(units) < len(members[union_id]):
            fewer_members += 1
        else:
            unchanged += 1
    return (f"  {cut} | {group} | {len(union_ids)} | {wholly_in_one} ({wholly_in_one / len(union_ids):.0%})"
            f" | {fewer_members} | {unchanged} | {memberships_before} / {memberships_after}")


def main() -> None:
    with open(paths.DERIVED / "coop2016.json", encoding="utf-8") as file:
        coops = {coop["id"]: coop for coop in json.load(file)}
    members = collections.defaultdict(set)
    with open(paths.DERIVED / "coop2016_members.csv", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            members[int(row["coop_id"])].add(row["gkz"])
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        partition_rows = list(csv.DictReader(file))
    # unions of a listed legal form with at least two assigned members, id -> group
    selected = {}
    for union_id, coop in coops.items():
        if coop["legal_form"] in GROUPS and len(members[union_id]) >= 2:
            selected[union_id] = GROUPS[coop["legal_form"]]
    group_counts = ", ".join(f"{group} {count}" for group, count in collections.Counter(selected.values()).most_common())
    out = ["Municipal unions after the merger (unions.txt, unions.py)", "",
           "unions with at least two assigned members per group: " + group_counts, "",
           "partition | group | unions | (a) wholly in one unit | (b) fewer members | (c) unchanged | memberships before / after"]
    groups = list(dict.fromkeys(GROUPS.values())) + ["all"]
    for cut in CUTS:
        unit_of = {row["gkz"]: row[cut] for row in partition_rows}
        for group in groups:
            out.append(group_line(cut, group, selected, members, unit_of))
        out.append("")
    unit_of = {row["gkz"]: row[EXAMPLE_CUT] for row in partition_rows}
    examples = [coops[union_id]["name"] for union_id in selected if len({unit_of[code] for code in members[union_id]}) == 1]
    out.append("examples (a) at Threshold 3500: " + "; ".join(examples[:EXAMPLES]))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "unions.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
