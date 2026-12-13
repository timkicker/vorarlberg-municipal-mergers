"""Names of the Styrian municipalities formed in 2015 from at least two predecessors.

Reads data/raw/boundaries_statat_at_{2014,2015}.geojson.
Writes data/derived/styria_names.txt.
"""

import collections
import json
import re
import sys

from mergers import styria
from mergers import paths

# Status prefixes in the official municipality names (market town, town), stripped before comparing names
NAME_PREFIXES = r"^(markt|stadt|marktgemeinde|stadtgemeinde)\s+"
PREFIX = re.compile(NAME_PREFIXES, re.I)
CLASSES = ("same", "double name", "with part", "new")
N_EXAMPLES = 3


def names(year: int) -> dict:
    """Styrian municipality code -> name, on the boundaries of year."""
    geojson = json.loads((paths.RAW / f"boundaries_statat_at_{year}.geojson").read_text())
    result = {}
    for feature in geojson["features"]:
        code = feature["properties"]["g_id"]
        if code.startswith("6"):
            result[code] = feature["properties"]["g_name"]
    return result


def norm(s: str) -> str:
    """Name in lower case without status prefix."""
    return PREFIX.sub("", s.strip()).lower()


def classify(new: str, olds: list[str]) -> tuple[str, int]:
    """Class of a new name against its predecessors' names, and how many of those it contains."""
    new_name = norm(new)
    old_names = [norm(name) for name in olds]
    inside = sum(1 for name in old_names if name and name in new_name)
    if new_name in old_names:
        return "same", inside
    if inside >= 2:
        return "double name", inside
    if inside == 1:
        return "with part", inside
    return "new", inside


def main() -> None:
    code_map, _ = styria.predecessor_mapping_2014()
    names_2014 = names(2014)
    names_2015 = names(2015)
    # only predecessors that lie mostly inside the unit
    predecessors = collections.defaultdict(list)
    for code_2014, (code_2015, share) in code_map.items():
        if share >= styria.SPLIT_SHARE:
            predecessors[code_2015].append(code_2014)
    merged = {code: members for code, members in predecessors.items() if len(members) >= 2}
    by_class = collections.defaultdict(list)
    lost = 0
    total = 0
    for code, members in sorted(merged.items()):
        old_names = [names_2014[member] for member in members]
        name_class, inside = classify(names_2015[code], old_names)
        by_class[name_class].append((names_2015[code], old_names))
        total += len(old_names)
        lost += len(old_names) - inside
    out = ["Names of the Styrian merged municipalities 2015 (styria_names.py)", "",
           f"New municipalities with at least two predecessors (area share from {styria.SPLIT_SHARE:.0%}): {len(merged)}", "",
           "Class | count | share | examples"]
    for name_class in CLASSES:
        members = by_class[name_class]
        examples = "; ".join(f"{new_name} <- {', '.join(old_names)}" for new_name, old_names in members[:N_EXAMPLES])
        out.append(f"  {name_class} | {len(members)} | {len(members) / len(merged):.0%} | {examples}")
    out += ["", f"Predecessor names in total: {total}, of which not contained in the new name: {lost} ({lost / total:.0%})"]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_names.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
