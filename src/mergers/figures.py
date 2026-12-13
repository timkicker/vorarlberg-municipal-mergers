"""Small CSV files for the figures of the paper, only from derived results.

Reads from data/derived administration_2016_2019.csv, styria_elections.txt, styria.txt,
styria_checks.txt and the election results through elections.load.
Writes to data/derived/figures/ vbg_population.csv, competition_2020.csv, competition_2025.csv,
styria_lists.csv, styria_union.csv and event_costs.csv.
"""

import csv
import re
import sys

import numpy as np

from mergers import elections
from mergers import styria_elections
from mergers import paths

FIG = paths.DERIVED / "figures"
CLASSES = (0, 750, 1500, 3000, 7500, np.inf)  # size classes in eligible voters
ELECTION_YEARS = (2020, 2025)
REFORM_YEAR = 2015  # Styrian municipal reform
EVENT_REFERENCE_YEAR = 2013  # reference year of the event study, its effect is 0 by definition
# horizontal shift of the two series in the event study figure, so their intervals do not overlap
SHIFT_STYRIA = -0.15
SHIFT_OTHER = 0.15
GROUPS = ("merged", "unchanged")
# an event study line holds "year: estimate [low, high]" for each year
EVENT_PATTERN = r"(\d{4}): ([+-][\d.]+) \[([+-][\d.]+), ([+-][\d.]+)\]"


def write(name: str, header: list, rows: list) -> None:
    with (FIG / name).open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def population_rug() -> None:
    """1 cost curve and the Vorarlberg municipalities as a rug."""
    administration = csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))
    vorarlberg = [row for row in administration if row["gkz"].startswith("8") and row["population"]]
    write("vbg_population.csv", ["population"], [[row["population"]] for row in vorarlberg])


def contested_elections() -> None:
    """2 contested elections by size class, 2020 and 2025."""
    # both elections are loaded before the first file is written
    results_by_year = {year: elections.load(year) for year in ELECTION_YEARS}
    for year, results in results_by_year.items():
        rows = []
        for class_number, (lower, upper) in enumerate(zip(CLASSES, CLASSES[1:])):
            contested = [row["council_contested"] for row in results if lower <= row["eligible"] < upper]
            rows.append([class_number, f"{sum(contested) / len(contested):.3f}", f"{sum(contested)}/{len(contested)}"])
        write(f"competition_{year}.csv", ["class", "share", "lbl"], rows)


def means(block: str) -> dict:
    """Mean number of lists per year of the merged and unchanged units, from the lines 'Mean merged: 2010: x ...'."""
    out = {}
    for line in block.splitlines():
        for group in GROUPS:
            if line.strip().startswith(f"Mean {group}:"):
                parts = line.split(":", 1)[1].split()
                out[group] = {int(parts[i].rstrip(":")): float(parts[i + 1]) for i in range(0, len(parts), 2)}
    return out


def styria_lists() -> None:
    """3 lists on the ballot in Styria, merged against unchanged."""
    full = (paths.DERIVED / "styria_elections.txt").read_text()
    lists_block = full.split("\nBefore as union")[0].split("\nL, lists")[1]
    union_block = full.split("\nU, lists")[1].split("\nM, lists")[0]
    values = means(lists_block)
    union = means(union_block)["merged"]
    before = [year for year in styria_elections.YEARS if year < REFORM_YEAR]
    first_after = min(year for year in styria_elections.YEARS if year >= REFORM_YEAR)
    write("styria_lists.csv", ["year", "merged", "unchanged"], [[year, values["merged"][year], values["unchanged"][year]] for year in styria_elections.YEARS])
    write("styria_union.csv", ["year", "merged"], [[year, union[year]] for year in before + [first_after]])


def event_line(text: str, head: str) -> dict:
    """year -> (estimate, low, high) from the first event study line after head."""
    block = text.split(head)[1]
    line = next(candidate for candidate in block.splitlines() if "Event study" in candidate)
    return {int(year): (float(estimate), float(low), float(high)) for year, estimate, low, high in re.findall(EVENT_PATTERN, line)}


def event_costs() -> None:
    """3b event study of administrative costs, reference year 2013, 2014 left out."""
    # Styrian controls from the cleaned panel (styria_checks.py, run 2), the other states
    # from styria.txt (no Styrian controls there, so the cleaning does not apply).
    styria_text = (paths.DERIVED / "styria.txt").read_text()
    checks_text = (paths.DERIVED / "styria_checks.txt").read_text()
    events = {
        "sty": event_line(checks_text, "2 net without 2014 "),
        "other": event_line(styria_text, "Control other states only without 2014 "),
    }
    years = sorted(set(events["sty"]) | {EVENT_REFERENCE_YEAR})
    rows = []
    for year in years:
        row = [year]
        for key, shift in (("sty", SHIFT_STYRIA), ("other", SHIFT_OTHER)):
            estimate, low, high = events[key].get(year, (0.0, 0.0, 0.0))
            row += [year + shift, estimate, low, high]
        rows.append(row)
    write("event_costs.csv", ["year", "x_sty", "sty", "sty_lo", "sty_hi", "x_other", "other", "other_lo", "other_hi"], rows)


def main() -> None:
    FIG.mkdir(exist_ok=True)
    population_rug()
    contested_elections()
    styria_lists()
    event_costs()


if __name__ == "__main__":
    sys.exit(main())
