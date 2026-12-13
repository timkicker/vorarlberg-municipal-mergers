"""Backtest Styria without control units whose area changed.

Builds the units exactly as styria.main does, finds the unchanged Styrian units
whose area changed in 2015 or between 2011 and 2014, and repeats the main runs
without them.

Reads data/raw/boundaries_statat_at_{2011,2014,2015}.geojson and the inputs of styria.py.
Writes data/derived/styria_clean_controls.txt.
"""

import sys

import numpy as np
import shapely

from mergers import styria
from mergers import paths

GAIN = 0.01  # change of area above which a control counts as changed
SOURCE_MIN_SHARE = 0.001  # smallest share of the unit's area for a 2014 municipality to be listed as a source
INSIDE_MIN_SHARE = 0.5  # share of a vanished 2011 municipality that has to lie inside the 2014 municipality
KNOWN_CHANGED = ("61055", "62265", "62274", "62205")


def panel_units():
    """The panel units and the other-states controls of styria.main, unchanged."""
    code_map, _ = styria.predecessor_mapping_2014()
    core_costs, population = styria.core_costs_and_population()
    units_2015 = styria.predecessors(code_map)
    units, _ = styria.styrian_units(units_2015, core_costs, population)
    others = styria.other_state_units(core_costs, population)
    return units, others, core_costs


def _gain_in_2015(unit_polygon, own_code: str, polygons_2014: dict, codes_2014: list, tree_2014) -> tuple[float, list]:
    """Share of the 2015 unit's area that came from 2014 municipalities other than its own predecessor."""
    neighbours = [codes_2014[index] for index in tree_2014.query(unit_polygon)]
    other_area = sum(unit_polygon.intersection(polygons_2014[code]).area for code in neighbours if code != own_code)
    gain = other_area / unit_polygon.area
    sources = []
    if gain > GAIN:
        for code in neighbours:
            if code != own_code and unit_polygon.intersection(polygons_2014[code]).area / unit_polygon.area > SOURCE_MIN_SHARE:
                sources.append(code)
    return gain, sorted(sources)


def changed(units: list, m: dict) -> tuple[dict, list]:
    """Unchanged Styrian units whose area changed, with notes, and the Styrian codes lost from 2010 to 2011.

    Sets unit["renamed"] for controls whose 2014 code only replaced a code of 2011.
    """
    polygons_2011 = styria.polygons(2011, "6")
    polygons_2014 = styria.polygons(2014, "6")
    polygons_2015 = styria.polygons(2015, "6")
    codes_2014 = list(polygons_2014)
    tree_2014 = shapely.STRtree([polygons_2014[code] for code in codes_2014])
    gone_by_2014 = [code for code in polygons_2011 if code not in polygons_2014]
    found = {}
    for unit in units:
        if unit["treated"]:
            continue
        code_2015 = unit["id"]
        own_code = unit["predecessors"][0][0]  # the single 2014 predecessor, whose code may differ from code_2015
        notes = []
        gain, sources = _gain_in_2015(polygons_2015[code_2015], own_code, polygons_2014, codes_2014, tree_2014)
        if gain > GAIN:
            notes.append(f"2015 gain {gain:.1%} from {sources}")
        own_polygon = polygons_2014[own_code]
        inside = [code for code in gone_by_2014 if polygons_2011[code].intersection(own_polygon).area / polygons_2011[code].area > INSIDE_MIN_SHARE]
        own_in_2011 = own_code in polygons_2011
        area_2011 = sum(polygons_2011[code].area for code in inside) + (polygons_2011[own_code].area if own_in_2011 else 0.0)
        if len(inside) + own_in_2011 > 1:
            notes.append(f"2011-2014 merged: {sorted(inside + ([own_code] if own_in_2011 else []))}")
        elif area_2011 and abs(own_polygon.area / area_2011 - 1) > GAIN:
            notes.append(f"area 2011 to 2014 {own_polygon.area / area_2011 - 1:+.1%}")
        renamed = [code for code in inside if not own_in_2011]
        if renamed:
            unit["renamed"] = renamed[0]
        if notes:
            found[code_2015] = notes
    codes_2010 = {code for (code, year) in m if year == 2010 and code.startswith("6")}
    codes_2011 = {code for (code, year) in m if year == 2011 and code.startswith("6")}
    return found, sorted(codes_2010 - codes_2011)


def clean_units() -> tuple[list, list, dict]:
    """The panel units without the controls whose area changed, the other-states controls, and the
    changed controls with their notes."""
    units, others, core_costs = panel_units()
    found, _ = changed(units, core_costs)
    clean = [unit for unit in units if unit["id"] not in found]
    return clean, others, found


def main() -> None:
    units, others, core_costs = panel_units()
    found, lost_2010 = changed(units, core_costs)
    out = [
        "Backtest Styria without controls whose area changed (styria_clean_controls.py)",
        f"Units in panel {len(units)}, treated {sum(unit['treated'] for unit in units)}, control {sum(not unit['treated'] for unit in units)}; other states {len(others)}",
        f"Controls with a change of area: {len(found)}",
    ]
    out += [f"  {code}: {'; '.join(notes)}" for code, notes in sorted(found.items())]
    out.append("Known controls with a change of area: " + ", ".join(f"{code} {'found' if code in found else 'not found'}" for code in KNOWN_CHANGED))
    out.append(f"Controls whose code was only renumbered 2011 to 2014: {sum('renamed' in unit for unit in units)}")
    out.append(f"Styrian codes with budget data in 2010 but not in 2011: {lost_2010}")
    clean = [unit for unit in units if unit["id"] not in found]
    all_units = units + others
    all_clean = clean + others
    rng = np.random.default_rng(styria.SEED)
    runs = (
        ("Main: net, Styrian control (as styria.py)", units, False),
        ("Main cleaned: without changed controls", clean, False),
        ("Combined control group, year x size tercile (as styria.py)", all_units, True),
        ("same cleaned", all_clean, True),
        ("Weighted main cleaned: by population 2014", clean, False),
        ("Weighted combined control group cleaned: by population 2014", all_clean, True),
    )
    for name, run_units, group_fe in runs:
        if group_fe:
            # the runs share their unit dicts, so the terciles are set again for each run just before it
            styria.assign_size_terciles(run_units)
        result = styria.bootstrap_did(run_units, 0, group_fe, rng, weighted=name.startswith("Weighted"))
        styrian_controls = sum(not unit["treated"] and unit["id"].startswith("6") for unit in run_units)
        out.append(f"\n{name} (n = {len(run_units)}, Styrian controls {styrian_controls})")
        out.append(f"  Effect log {result['b']:+.4f}  95 % [{result['lo']:+.3f}, {result['hi']:+.3f}]  i.e. {np.expm1(result['b']):+.1%}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_clean_controls.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
