"""Backtest: did the Styrian mergers of 2015 give voters more choice?

The 2005 and 2010 sheets carry municipality codes from before the district
mergers of 2012 and 2013, so they are matched to the 2015 units through the
boundaries of 1 January 2011 instead of 2014. Further measures are the union of
the predecessors' lists and the lists that won seats.

Reads data/raw/styria_council_elections_ogd.zip and the boundaries of 2011, 2015 and 2025.
Writes data/derived/styria_elections.txt.
"""

import collections
import csv
import io
import sys
import zipfile

import numpy as np
import shapely

from mergers import styria
from mergers import paths

PRE = (2005, 2010)
POST = (2015, 2020, 2025)
REF = 2010  # reference year of the event study, the last election before the reform
YEARS = PRE + POST

# Column names and values in the municipal council election files (styria_council_elections_ogd.zip, open data of the state of Styria)
FILE_RESULT = "GRW_{}_endergebnis.csv"  # final result sheet per election year
COL_MUN_NO = "GEMNR"  # municipality code
COL_ELIGIBLE = "WAHLBE_GR"  # eligible voters, followed by the two-digit year
COL_VOTES = "STIMMEN_GR"  # votes per list, followed by the two-digit year
COL_SEATS = "MAND_GR"  # seats per list, followed by the two-digit year
COL_PARTY_VOTES_2005 = "PARTEISUMMEN_GR05"  # votes per list in the 2005 file
COL_PARTY_GROUP_2005 = "PARTEI_ZUORDNUNG"  # party assignment of the state in the 2005 file
COL_PARTY_GROUP_2010 = "PARTEI_ZU"  # party assignment of the state in the 2010 file
COL_LIST = "PARTEI"  # list name
OTHER_LISTS = "SONSTIGE LISTEN"  # party assignment for lists outside the parties

# year -> (votes column, seats column, party assignment column) where they differ from the default names
UNION_COLS = {2005: (COL_PARTY_VOTES_2005, None, COL_PARTY_GROUP_2005), 2010: (f"{COL_VOTES}10", f"{COL_SEATS}10", COL_PARTY_GROUP_2010)}
SEAT_YEARS = (2010, 2015, 2020, 2025)  # the 2005 file has no seats

PARTIES = ("ÖVP", "SPÖ", "FPÖ", "GRÜNE", "KPÖ", "NEOS")

EARLY = {"61102", "61103", "61117"}  # merged on 1 January 2013


def read_sheet(z: zipfile.ZipFile, year: int) -> tuple[list, list]:
    """Header with upper-case names without blanks, and the data rows of one result sheet."""
    raw = z.read(FILE_RESULT.format(year))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    header = [column.strip().upper().replace(" ", "") for column in rows[0]]
    return header, rows[1:]


def parse_number(v: str) -> int | None:
    """Integer from a cell with dots as thousands separators, None for an empty cell."""
    digits = (v or "").strip().replace(".", "")
    return int(digits) if digits else None


def _count_lists(rows: list, code_column: int, eligible_column: int | None, votes_column: int,
                 eligible_by_code: dict | None = None) -> dict:
    """municipality code -> (eligible voters, lists with votes).

    The columns are indices into a row. eligible_by_code gives the eligible voters by code and is
    used instead of eligible_column when given; codes missing from it are left out.
    """
    counts = {}
    for row in rows:
        if not row or not row[code_column].strip() or parse_number(row[votes_column]) is None:
            continue
        code = row[code_column].strip()
        if eligible_by_code is not None and code not in eligible_by_code:
            continue
        eligible = eligible_by_code[code] if eligible_by_code is not None else parse_number(row[eligible_column])
        lists_so_far = counts.get(code, (eligible, 0))[1]
        counts[code] = (eligible, lists_so_far + 1)
    return counts


def _count_year(header: list, rows: list, two_digit_year: str) -> dict:
    return _count_lists(rows, header.index(COL_MUN_NO), header.index(f"{COL_ELIGIBLE}{two_digit_year}"),
                        header.index(f"{COL_VOTES}{two_digit_year}"))


def elections() -> dict:
    """year -> municipality code -> (eligible voters, number of lists).

    Source is the open data release of the state of Styria (CC BY 4.0). The 2005
    file has no eligible voters, they come from the 2005 columns of the 2010
    file. Lists for 2005 come from the 2005 file itself, because for Oeblarn the 2010
    file has a different 2005 result, apparently the repeat election. A
    municipality that is missing from the 2010 file (St. Ruprecht-Falkendorf,
    merged before 2010) has no eligible voters for 2005 and is left out, as in
    the 2005 tables of the state.
    """
    out = {}
    with zipfile.ZipFile(paths.RAW / "styria_council_elections_ogd.zip") as archive:
        for year in (2010, 2015, 2020, 2025):
            header, rows = read_sheet(archive, year)
            out[year] = _count_year(header, rows, str(year)[2:])
        header, rows = read_sheet(archive, 2010)
        voters_2005 = {code: eligible for code, (eligible, _) in _count_year(header, rows, "05").items()}
        header, rows = read_sheet(archive, 2005)
        out[2005] = _count_lists(rows, header.index(COL_MUN_NO), None, header.index(COL_PARTY_VOTES_2005),
                                 eligible_by_code=voters_2005)
    return out


def _lists_of_year(header: list, rows: list, year: int, by_name: bool) -> dict:
    """municipality code -> list of (party key, seats or None) for one election year."""
    two_digit_year = str(year)[2:]
    votes_column, seats_column, group_column = UNION_COLS.get(year, (f"{COL_VOTES}{two_digit_year}", f"{COL_SEATS}{two_digit_year}", None))
    votes_index = header.index(votes_column)
    code_index = header.index(COL_MUN_NO)
    list_index = header.index(COL_LIST)
    seats_index = header.index(seats_column) if seats_column else None
    group_index = header.index(group_column) if group_column else None
    lists = collections.defaultdict(list)
    for row in rows:
        if not row or not row[code_index].strip() or parse_number(row[votes_index]) is None:
            continue
        group = row[group_index].strip().upper() if group_index is not None else ""
        if by_name or group in ("", OTHER_LISTS):
            key = row[list_index].strip().upper()
        else:
            key = group
        seats = parse_number(row[seats_index]) if seats_index is not None else None
        lists[row[code_index].strip()].append((key, seats))
    return lists


def lists_detail(by_name: bool = False) -> dict:
    """year -> municipality code -> list of (party key, seats or None) for every list with votes.

    The party key is the party assignment of the state (OEVP, SPOE, ...) so that
    local branches of one party count once. Other lists are keyed by their name.
    With by_name the key is always the list name as it stands in the data.
    """
    out = {}
    with zipfile.ZipFile(paths.RAW / "styria_council_elections_ogd.zip") as archive:
        for year in YEARS:
            header, rows = read_sheet(archive, year)
            out[year] = _lists_of_year(header, rows, year, by_name)
    return out


def party(name: str) -> str | None:
    """One of the six parties for a list name or party assignment, else None."""
    upper = name.upper()
    for candidate in PARTIES:
        if upper.startswith(candidate) or candidate in upper.split():
            return candidate
    return None


def did(units: list, key: str, years: tuple, post: tuple, ref: int, rng) -> dict:
    """Difference in differences and event study of unit[key][year], with a bootstrap over units."""
    rows = [(index, unit, year) for index, unit in enumerate(units) for year in years]
    unit_index = np.array([index for index, _, _ in rows])
    row_year = np.array([year for _, _, year in rows])
    treated = np.array([unit["treated"] for _, unit, _ in rows], float)
    y = np.array([unit[key][year] for _, unit, year in rows], float)  # outcome (statistics convention)
    year_effects = [(row_year == year).astype(float) for year in years[1:]]
    did_design = np.column_stack([treated * np.isin(row_year, post)] + year_effects)
    event_years = [year for year in years if year != ref]
    event_design = np.column_stack([treated * (row_year == year) for year in event_years] + year_effects)
    effect = styria.twfe(y, did_design, unit_index)[0]
    event_effects = styria.twfe(y, event_design, unit_index)[: len(event_years)]
    n_units = len(units)
    n_years = len(years)
    effect_draws, event_draws = [], []
    for _ in range(styria.N_BOOT):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_years + np.arange(n_years)).ravel()
        drawn_unit_index = np.repeat(np.arange(n_units), n_years)
        effect_draws.append(styria.twfe(y[drawn_rows], did_design[drawn_rows], drawn_unit_index)[0])
        event_draws.append(styria.twfe(y[drawn_rows], event_design[drawn_rows], drawn_unit_index)[: len(event_years)])
    event_draws = np.array(event_draws)
    return {
        "b": effect,
        "lo": np.percentile(effect_draws, 2.5),
        "hi": np.percentile(effect_draws, 97.5),
        "es_years": event_years,
        "es": event_effects,
        "es_lo": np.percentile(event_draws, 2.5, 0),
        "es_hi": np.percentile(event_draws, 97.5, 0),
    }


def _largest_overlap(polygon, polygons_new: dict, codes_new: list, tree) -> tuple[str, float]:
    """(code, overlapping area) of the new polygon that covers most of polygon."""
    overlaps = []
    for index in tree.query(polygon):
        code = codes_new[index]
        overlaps.append((code, polygon.intersection(polygons_new[code]).area))
    return max(overlaps, key=lambda overlap: overlap[1])


def changed_after_2015() -> set:
    """2015 units that were split or merged with another unit by 2025."""
    polygons_2015 = styria.polygons(2015, "6")
    polygons_2025 = styria.polygons(2025, "6")
    codes_2025 = list(polygons_2025)
    tree = shapely.STRtree([polygons_2025[code] for code in codes_2025])
    best = {}
    for code, polygon in polygons_2015.items():
        overlaps = [(codes_2025[index], polygon.intersection(polygons_2025[codes_2025[index]]).area / polygon.area) for index in tree.query(polygon)]
        best[code] = max(overlaps, key=lambda overlap: overlap[1])
    hosts = collections.Counter(host for host, _ in best.values())
    return {code for code, (host, share) in best.items() if share < styria.SPLIT_SHARE or hosts[host] > 1}


def mapping_2011() -> dict:
    """2011 code -> 2015 unit with the largest overlap."""
    polygons_2011 = styria.polygons(2011, "6")
    polygons_2015 = styria.polygons(2015, "6")
    codes_2015 = list(polygons_2015)
    tree = shapely.STRtree([polygons_2015[code] for code in codes_2015])
    return {code: _largest_overlap(polygon, polygons_2015, codes_2015, tree)[0] for code, polygon in polygons_2011.items()}


def _choice_measures(parts: list) -> tuple[float, float]:
    """A and L for one unit and year from (eligible voters, number of lists) of its municipalities.

    A: share of voters with more than one list, L: lists on the ballot, both weighted by voters.
    """
    voters = sum(part[0] for part in parts)
    share_with_choice = sum(part[0] * (part[1] > 1) for part in parts) / voters
    lists = sum(part[0] * part[1] for part in parts) / voters
    return share_with_choice, lists


def _build_units(results: dict, predecessors: dict, changed: set) -> tuple[list, collections.Counter]:
    units, dropped = [], collections.Counter()
    for code_2015, members in sorted(predecessors.items()):
        if code_2015 == styria.GRAZ:
            continue
        if code_2015 in changed:
            dropped["changed after 2015"] += 1
            continue
        if set(members) & EARLY:
            dropped["merger 2013"] += 1
            continue
        measures = {}
        for year in YEARS:
            if year in PRE:
                parts = [results[year][code] for code in members if code in results[year]]
            else:
                parts = [results[year][code_2015]] if code_2015 in results[year] else []
            if not parts:
                break
            measures[year] = _choice_measures(parts)
        if len(measures) < len(YEARS):
            dropped["election missing"] += 1
            continue
        units.append({"id": code_2015, "treated": len(members) >= 2, "v": measures})
    return units, dropped


def _group_means(units: list, key: str, years: tuple) -> list[str]:
    lines = []
    for group, treated in (("merged", True), ("unchanged", False)):
        means = "  ".join(f"{year}: {np.mean([unit[key][year] for unit in units if unit['treated'] == treated]):.3f}" for year in years)
        lines.append(f"  Mean {group}: " + means)
    return lines


def _effect_line(result: dict) -> str:
    return f"  Effect {result['b']:+.3f}  95 % [{result['lo']:+.3f}, {result['hi']:+.3f}]"


def _event_line(result: dict) -> str:
    event_years = zip(result["es_years"], result["es"], result["es_lo"], result["es_hi"])
    return "  Event study (reference 2010): " + "  ".join(f"{year}: {value:+.3f} [{low:+.3f}, {high:+.3f}]" for year, value, low, high in event_years)


def _add_list_measures(units: list, results: dict, details: dict, predecessors: dict) -> None:
    """Set U, M and MU per year: before the reform from the union of the predecessors' lists.

    U: lists on a joint ballot, M: lists with a seat as mean weighted by voters, MU: lists with a seat in the union.
    """
    for unit in units:
        members = predecessors[unit["id"]]
        unit["U"], unit["M"], unit["MU"] = {}, {}, {}
        for year in YEARS:
            if year in PRE:
                parts = [(results[year][code][0], details[year][code]) for code in members if code in results[year] and code in details[year]]
                voters = sum(part[0] for part in parts)
                unit["U"][year] = len({key for _, lists in parts for key, _ in lists})
                if year in SEAT_YEARS:
                    unit["M"][year] = sum(part[0] * sum(1 for _, seats in part[1] if seats) for part in parts) / voters
                    unit["MU"][year] = len({key for _, lists in parts for key, seats in lists if seats})
            else:
                lists = details[year].get(unit["id"], [])
                unit["U"][year] = len(lists)
                with_seat = sum(1 for _, seats in lists if seats)
                unit["M"][year] = with_seat
                unit["MU"][year] = with_seat


def _add_lists_by_name(units: list, results: dict, details_by_name: dict, predecessors: dict) -> None:
    """Set UN per year, as U but with every list name counted separately."""
    for unit in units:
        members = predecessors[unit["id"]]
        unit["UN"] = {}
        for year in YEARS:
            if year in PRE:
                names = set()
                for code in members:
                    if code in results[year] and code in details_by_name[year]:
                        names.update(key for key, _ in details_by_name[year][code])
                unit["UN"][year] = len(names)
            else:
                unit["UN"][year] = len(details_by_name[year].get(unit["id"], []))


def _new_party_lines(units: list, details: dict, predecessors: dict) -> list[str]:
    """Lists of a party that stood in no predecessor municipality of the unit in 2010."""
    lines = []
    for group, treated in (("merged", True), ("unchanged", False)):
        group_units = [unit for unit in units if unit["treated"] == treated]
        for year in POST:
            count, with_new, by_party = 0, 0, collections.Counter()
            for unit in group_units:
                before = {party(key) for code in predecessors[unit["id"]] for key, _ in details[2010].get(code, [])} - {None}
                new = [party(key) for key, _ in details[year].get(unit["id"], []) if party(key) and party(key) not in before]
                count += len(new)
                with_new += bool(new)
                by_party.update(new)
            lines.append(f"  {group} {year}: {count} new lists in {with_new} of {len(group_units)} units ({with_new / len(group_units):.0%}), {dict(by_party.most_common())}")
    return lines


def main() -> None:
    results = elections()
    code_map = mapping_2011()
    predecessors = collections.defaultdict(list)
    for code_2011, code_2015 in code_map.items():
        predecessors[code_2015].append(code_2011)
    changed = changed_after_2015()
    lines = [f"Units with a change of area after 2015 (dropped): {sorted(changed)}"]
    for year in PRE:
        unassigned = sorted(code for code in results[year] if code not in code_map)
        lines.append(f"{year}: municipalities without assignment via 2011: {unassigned}, eligible voters {sum(results[year][code][0] for code in unassigned):,}")
    units, dropped = _build_units(results, predecessors, changed)
    lines.append(f"Units {len(units)}, merged {sum(unit['treated'] for unit in units)}, unchanged {sum(not unit['treated'] for unit in units)}, dropped {dict(dropped)}")

    rng = np.random.default_rng(styria.SEED)
    for unit in units:
        unit["A"] = {year: unit["v"][year][0] for year in YEARS}
        unit["L"] = {year: unit["v"][year][1] for year in YEARS}
    for key, name in (("A", "A, share with more than one list"), ("L", "L, lists on the ballot")):
        result = did(units, key, YEARS, POST, REF, rng)
        lines.append(f"\n{name}")
        lines += _group_means(units, key, YEARS)
        lines.append(_effect_line(result))
        lines.append(_event_line(result))

    details = lists_detail()
    _add_list_measures(units, results, details, predecessors)
    lines.append("\nBefore as union of the predecessors' lists, parties counted once by the state's assignment")
    for key, name, years, post in (
        ("U", "U, lists on a joint ballot of the predecessors", YEARS, POST),
        ("M", "M, lists with a seat, weighted mean of the predecessors", SEAT_YEARS, POST),
        ("MU", "MU, lists with a seat, union of the predecessors", SEAT_YEARS, POST),
    ):
        result = did(units, key, years, post, REF, rng)
        lines.append(f"\n{name}")
        lines += _group_means(units, key, years)
        lines.append(_effect_line(result))
        lines.append(_event_line(result))

    _add_lists_by_name(units, results, lists_detail(by_name=True), predecessors)
    result = did(units, "UN", YEARS, POST, REF, rng)
    lines.append("\nUN, as U but every list name counted separately")
    lines += _group_means(units, "UN", YEARS)
    lines.append(_effect_line(result))

    lines.append("\nLists of a party that stood in no predecessor municipality of the unit in 2010")
    lines += _new_party_lines(units, details, predecessors)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_elections.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
