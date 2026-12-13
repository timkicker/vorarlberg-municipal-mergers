"""Childcare supply by municipal size, from the answer to state parliament question 29.01.322 (2021/22).

Reads the tables of the answer from the PDF with pdftotext: places and children
per facility, weekly opening hours and closing days, and the facilities open
from 7:30 to 17:30.

Reads data/raw/landtag_29_01_322_childcare_2022.pdf, data/raw/vbg_population_fag.csv
and data/derived/pareto_partitions.csv.
Writes data/derived/childcare.txt.
"""

import collections
import csv
import re
import statistics
import subprocess
import sys

from mergers import base_amount
from mergers import paths

PDF = paths.RAW / "landtag_29_01_322_childcare_2022.pdf"
CLASSES = ((0, 1000), (1000, 2000), (2000, 3500), (3500, 5000), (5000, 10000), (10000, float("inf")))
ALL = (0, float("inf"))
MUNICIPALITIES = 96
# section heads in the PDF
SECTION_PLACES = "Anzahl Betreuungsplätze"  # number of places
SECTION_HOURS = "Anzahl Wochenöffnungszeit"  # weekly opening hours
SECTION_FULL_DAY = "Anzahl Einrichtungen nach Öffnungszeit"  # facilities by opening time
# headings of the forms of care in the PDF and the codes the PDF uses for them
FORM_KINDERGARTEN = "KIGA"
FORM_CHILDCARE = "KIBE"
FORM_PLAYGROUP = "SPG"
FORMS = {"Kindergarten": FORM_KINDERGARTEN, "Kinderbetreuung": FORM_CHILDCARE, "Spielgruppe": FORM_PLAYGROUP}
FORM_LABEL = {FORM_KINDERGARTEN: "kindergarten", FORM_CHILDCARE: "crèche", FORM_PLAYGROUP: "playgroup"}
FORM_CODES = "|".join(FORMS.values())
# a table row: place, statistics number, facility name, optional form code, two numbers
ROW = re.compile(r"^(\S.*?)\s+(8\d{8})\s+(.+?)\s{2,}(?:(" + FORM_CODES + r")\s+)?([\d.,]+)\s+([\d.,]+)\s*$")
# a row of the full-day table: place, facility name, form code
FULL_DAY_ROW = re.compile(r"^(\S.*?)\s{2,}(.+?)\s{2,}(" + FORM_CODES + r")\s*$")
CUTS = ("Status quo", "Threshold 2000", "Threshold 3500")


def num(x: str) -> float:
    """Number with dots as thousands separators and a decimal comma."""
    return float(x.replace(".", "").replace(",", "."))


def code_from_stat(stat: str) -> str:
    """Municipality code from the nine-digit statistics number of a facility."""
    return "8" + stat[1:3] + stat[7:9]


def stat_for(municipality_code: str) -> str:
    """A statistics number that code_from_stat() maps back to the given municipality code."""
    return "8" + municipality_code[1:3] + "0000" + municipality_code[3:]


def pdf_lines() -> list:
    result = subprocess.run(["pdftotext", "-layout", str(PDF), "-"], capture_output=True, text=True, check=True)
    return result.stdout.splitlines()


def parse() -> tuple[list, list, list]:
    """Rows of the three tables: places, opening hours, facilities open 7:30-17:30."""
    lines = pdf_lines()
    start = {}
    for section in (SECTION_PLACES, SECTION_HOURS, SECTION_FULL_DAY):
        start[section] = next(i for i, line in enumerate(lines) if line.startswith(section))
    places = []
    hours = []
    full = []
    form = None
    # in the places table the form is a heading above its rows
    for line in lines[start[SECTION_PLACES]:start[SECTION_HOURS]]:
        stripped = line.strip()
        if stripped in FORMS:
            form = FORMS[stripped]
        match = ROW.match(line)
        if match:
            places.append(dict(town=match[1].strip(), stat=match[2], name=match[3].strip(), form=form,
                               capacity=num(match[5]), children=num(match[6])))
    for line in lines[start[SECTION_HOURS]:start[SECTION_FULL_DAY]]:
        match = ROW.match(line)
        if match:
            hours.append(dict(town=match[1].strip(), stat=match[2], name=match[3].strip(), form=match[4],
                              hours=num(match[5]), closed=num(match[6])))
    for line in lines[start[SECTION_FULL_DAY]:]:
        match = FULL_DAY_ROW.match(line)
        if match:
            full.append(dict(town=match[1].strip(), name=match[2].strip(), form=match[3]))
    return places, hours, full


def town_differs(row: dict, name: dict) -> bool:
    """Whether the place column does not match the municipality given by the statistics number."""
    municipality = name[code_from_stat(row["stat"])]
    first_word = municipality.split()[0].rstrip(",")
    return first_word not in row["town"] and not row["town"].startswith(municipality[:5])


def full_day_municipalities(full: list, hours: list, name: dict) -> tuple[set, list]:
    """Municipality codes with a facility open 7:30-17:30, and the facilities that could not be assigned."""
    code_by_facility = {row["name"]: code_from_stat(row["stat"]) for row in hours}
    found = set()
    missing = []
    for facility in full:
        code = code_by_facility.get(facility["name"])
        # facilities not in the hours table are matched by place name
        if code is None:
            code = next((k for k, v in name.items() if v == facility["town"]), None)
        if code is None:
            missing.append(facility["name"])
        else:
            found.add(code)
    return found, missing


def median_text(values) -> str:
    if values:
        return f"{statistics.median(values):.1f}"
    return "-"


def class_label(low: float, high: float) -> str:
    if (low, high) == ALL:
        return "all"
    return f"{low:,}-{high:,}"


def size_class_section(name, pop, places, hours, full_day) -> list:
    """Opening hours, closing days and places by size class."""
    hours_by_code = collections.defaultdict(lambda: collections.defaultdict(list))
    for row in hours:
        hours_by_code[code_from_stat(row["stat"])][row["form"]].append(row)
    childcare_capacity = collections.Counter()
    for row in places:
        if row["form"] in (FORM_CHILDCARE, FORM_PLAYGROUP):
            childcare_capacity[code_from_stat(row["stat"])] += row["capacity"]
    has_creche = {code_from_stat(row["stat"]) for row in places if row["form"] == FORM_CHILDCARE}

    out = ["", "Class | municipalities | weekly hours kindergarten median (facilities) | crèche | closing days kindergarten | crèche | share of municipalities with 7:30-17:30 | places crèche+playgroup per 1,000 inhabitants | share of municipalities without crèche"]
    for low, high in CLASSES + (ALL,):
        members = [code for code in name if low <= pop[code] < high]
        kindergarten = [row for code in members for row in hours_by_code[code][FORM_KINDERGARTEN]]
        creche = [row for code in members for row in hours_by_code[code][FORM_CHILDCARE]]
        hours_kindergarten = [row["hours"] for row in kindergarten]
        hours_creche = [row["hours"] for row in creche]
        closed_kindergarten = [row["closed"] for row in kindergarten]
        closed_creche = [row["closed"] for row in creche]
        places_per_1000 = sum(childcare_capacity[code] for code in members) / sum(pop[code] for code in members) * 1000
        out.append(f"  {class_label(low, high)} | {len(members)} | {median_text(hours_kindergarten)} ({len(hours_kindergarten)}) | "
                   f"{median_text(hours_creche)} ({len(hours_creche)}) | {median_text(closed_kindergarten)} | {median_text(closed_creche)} | "
                   f"{sum(code in full_day for code in members) / len(members):.0%} | {places_per_1000:.1f} | "
                   f"{sum(code not in has_creche for code in members) / len(members):.0%}")
    return out


def units_section(rows, name, pop, full_day) -> list:
    """Units with at least one full-day facility, per partition."""
    out = ["", "Units with at least one facility 7:30-17:30: partition | units | with supply | share | population in units with supply"]
    total = sum(pop[code] for code in name)
    for cut in CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        with_supply = [members for members in units.values() if any(code in full_day for code in members)]
        population_with_supply = sum(pop[code] for members in with_supply for code in members)
        out.append(f"  {cut} | {len(units)} | {len(with_supply)} | {len(with_supply) / len(units):.0%} | {population_with_supply / total:.1%}")
    return out


def main() -> None:
    places, hours, full = parse()
    pop = base_amount.fag_population(2022)
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    name = {row["gkz"]: row["municipality"] for row in rows}
    assert set(name) <= set(pop) and len(name) == MUNICIPALITIES
    out = ["Childcare by municipal size, 2021/22 (childcare.py)",
           "Source: answer to state parliament question 29.01.322 of 28.07.2022, questions 6 to 10; population for the fiscal equalisation 2022",
           f"rows read: places {len(places)} (total places {sum(row['capacity'] for row in places):,.0f}, children {sum(row['children'] for row in places):,.0f}), "
           f"hours {len(hours)}, open 7:30-17:30 {len(full)}"]
    for form in FORMS.values():
        of_form = [row for row in places if row["form"] == form]
        out.append(f"  {FORM_LABEL[form]}: {len(of_form)} facilities, places {sum(row['capacity'] for row in of_form):,.1f}, "
                   f"children {sum(row['children'] for row in of_form):,.0f}")
    code_by_name = {v: k for k, v in name.items()}
    invalid = [row for row in places + hours if code_from_stat(row["stat"]) not in name]
    # rows whose statistics number gives no municipality are assigned by the place column
    for row in invalid:
        row["stat"] = stat_for(code_by_name[row["town"]])
    out.append(f"statistics number without a valid municipality, assigned by the place column: {len(invalid)} rows {sorted({row['name'] for row in invalid})}")
    differing = sum(1 for row in places + hours if town_differs(row, name))
    out.append(f"place in the column differs from the place given by the statistics number: {differing} rows (the number counts)")
    full_day, missing = full_day_municipalities(full, hours, name)
    out.append(f"facilities 7:30-17:30 without assignment: {len(missing)} {missing}")
    out.append(f"municipalities with at least one facility 7:30-17:30: {len(full_day)} of 96")
    out += size_class_section(name, pop, places, hours, full_day)
    out += units_section(rows, name, pop, full_day)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "childcare.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
