"""Volunteer fire brigades by size and after the Styrian mergers (budget section 163).

Reads data/raw/gemua_at_YEAR.csv, data/raw/gemhh_at_2000_2019.csv,
data/raw/lfv_annual_report_2025.pdf, the population of fag.py and the inputs of styria_outcomes.py.
Writes data/derived/fire_brigades.txt.
"""

import collections
import csv
import re
import statistics
import sys

import numpy as np
import pdfplumber

from mergers import fag
from mergers import styria
from mergers import styria_groups
from mergers import styria_outcomes
from mergers.source_columns import COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_REVENUE, COL_SPENDING, COL_SUBSECTION, COL_STATAT_YEAR
from mergers import paths

SUBSECTION = "VAUAB-163"  # sub-section 163 in the files of Statistics Austria
CLASSES = ((0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, float("inf")))  # size classes by inhabitants
DISTRICTS = {"801": "Bludenz", "802": "Bregenz", "803": "Dornbirn", "804": "Feldkirch"}
# text in the LFV annual report 2025
DISTRICT_HEAD = "Der Bezirk {}"  # heading of the page of a district
ACTIVE = r"([\d.]+)\s+aktive Frauen und Männer"  # number of active members
LOCAL = r"(\d+)\s+Ortsfeuerwehren"  # number of local fire brigades
DISTRICT_BLOCK_CHARS = 1500  # length of the text after a district heading searched for its figures


def _empty_amounts() -> list[float]:
    return [0.0, 0.0]


def money163(years) -> dict:
    """(municipality code, year) -> [spending, revenue] in sub-section 163."""
    amounts = collections.defaultdict(_empty_amounts)
    for year in years:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            if row[COL_SUBSECTION] == SUBSECTION:
                cell = amounts[(row[COL_MUNICIPALITY_CODE], year)]
                cell[0] += float(row[COL_SPENDING])
                cell[1] += float(row[COL_REVENUE])
    return amounts


def styria_comparison(lines: list) -> None:
    """Effect of a merger on spending, revenue and net of sub-section 163 in Styria."""
    styrian, others = styria_outcomes.units()
    amounts = money163(styria.YEARS)

    def spending(code, year):
        return amounts[(code, year)][0]

    def revenue(code, year):
        return amounts[(code, year)][1]

    styria_outcomes.attach_sums(styrian, others, styria_outcomes.predecessor_codes(), {"A163": spending, "E163": revenue})
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    pair = {styria_outcomes.STYRIAN_CONTROL: styrian, styria_outcomes.COMBINED_CONTROL: all_units}
    rng = np.random.default_rng(styria.SEED)
    level = np.mean([
        (unit["accounts"][year]["A163"] - unit["accounts"][year]["E163"]) / unit["accounts"][year][COL_INHABITANTS]
        for unit in styrian for year in styria_outcomes.BEFORE
    ])
    lines.append(f"1. Styria, subsection 163, EUR per inhabitant (net 2010-13 on average {level:,.1f})")
    lines += styria_groups.run(pair, lambda account: account["A163"], False, rng, "  spending")
    lines += styria_groups.run(pair, lambda account: account["E163"], False, rng, "  revenue")
    lines += styria_groups.run(pair, lambda account: account["A163"] - account["E163"], False, rng, "  net")
    lines.append("")


def _vorarlberg_population_2019() -> dict:
    """Municipality code -> inhabitants in 2019, Vorarlberg only, municipalities with inhabitants."""
    population = {}
    for row in csv.DictReader((paths.RAW / "gemhh_at_2000_2019.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_STATAT_YEAR] == "A10-2019" and row[COL_MUNICIPALITY_CODE].startswith("8") and float(row[COL_INHABITANTS] or 0) > 0:
            population[row[COL_MUNICIPALITY_CODE]] = float(row[COL_INHABITANTS])
    return population


def vorarlberg(lines: list) -> None:
    """Net spending of sub-section 163 per inhabitant in Vorarlberg 2019, by size class."""
    population = _vorarlberg_population_2019()
    amounts = money163([2019])
    # municipalities without a line 163 count as 0, since amounts is a defaultdict
    missing = [code for code in population if (code, 2019) not in amounts]
    lines.append(f"2. Vorarlberg 2019, subsection 163 net per inhabitant ({len(population)} municipalities, without a line 163 and counted as 0: {len(missing)})")
    lines.append("  class | municipalities | median | quartiles")
    for lower, upper in CLASSES:
        net = [(amounts[(code, 2019)][0] - amounts[(code, 2019)][1]) / inhabitants for code, inhabitants in population.items() if lower <= inhabitants < upper]
        quartiles = statistics.quantiles(net, n=4) if len(net) > 1 else [net[0]] * 3
        name = f"from {lower:,}" if upper == float("inf") else f"{lower:,} to under {upper:,}"
        lines.append(f"  {name} | {len(net)} | {statistics.median(net):,.1f} | {quartiles[0]:,.1f} to {quartiles[2]:,.1f}")
    lines.append("")


def districts(lines: list) -> None:
    """Active members and local fire brigades per district of Vorarlberg, from the LFV annual report."""
    with pdfplumber.open(paths.RAW / "lfv_annual_report_2025.pdf") as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    population = fag.load_population()
    lines.append("3. districts 2025 (annual report LFV, with works fire brigades), population 1.1.2024")
    lines.append("  district | population | municipalities | active members | per 1,000 inhabitants | local fire brigades | per municipality")
    for code, name in DISTRICTS.items():
        start = text.index(DISTRICT_HEAD.format(name))
        block = text[start:start + DISTRICT_BLOCK_CHARS]
        active = int(re.search(ACTIVE, block).group(1).replace(".", ""))
        local = int(re.search(LOCAL, block).group(1))
        municipalities = [municipality for municipality in population if municipality.startswith(code)]
        inhabitants = sum(population[municipality] for municipality in municipalities)
        lines.append(f"  {name} | {inhabitants:,} | {len(municipalities)} | {active:,} | {active / inhabitants * 1000:.1f} | {local} | {local / len(municipalities):.2f}")


def main() -> None:
    lines = ["Fire brigades by size and after the merger (fire_brigades.py)", ""]
    styria_comparison(lines)
    vorarlberg(lines)
    districts(lines)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "fire_brigades.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
