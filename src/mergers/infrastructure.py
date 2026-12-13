"""Roads, water and sewers per inhabitant, the 2050 forecast and what a merger would spread.

Reads the offenerhaushalt.at closing accounts 2024 (sub-sections 612, 850, 851),
data/raw/vbg_population_fag.csv, the forecast of pop2050.forecast() and
data/derived/pareto_partitions.csv.
Writes data/derived/infrastructure.txt.
"""

import collections
import csv
import sys

import numpy as np
from scipy.stats import spearmanr

from mergers import base_amount
from mergers import personnel
from mergers import pop2050
from mergers import paths

SUBSECTIONS = ("612", "850", "851")  # municipal roads, water, sewage
CUTS = ("Threshold 2000", "Threshold 3500", "Threshold 5000", "official planning region")
CLASSES = ((0, 1000), (1000, 2000), (2000, 3500), (3500, 5000), (5000, 10000), (10000, float("inf")))
# payments count positive, receipts negative; operating MVAG 31/32, investment 33/34
SIGN = {"32": 1, "34": 1, "31": -1, "33": -1}
MVAG_OPERATING = ("31", "32")
SMALL = 1000  # upper bound of the smallest size class
# columns of the closing account files of offenerhaushalt.at
COL_MVAG = "Mvag"  # MVAG code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_VALUE = "Wert"  # amount


def read(year: int = 2024) -> dict:
    """Municipality code -> (net total, net operating)."""
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        total = 0.0
        operating = 0.0
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_SUBSECTION] not in SUBSECTIONS:
                    continue
                mvag = row[COL_MVAG][:2]
                value = personnel.parse_number(row[COL_VALUE])
                sign = SIGN.get(mvag, 0)
                total += sign * value
                if mvag in MVAG_OPERATING:
                    operating += sign * value
        out[path.name.split("_")[1]] = (total, operating)
    return out


def median_with_range(values) -> str:
    """Median with the 10th and 90th percentile."""
    return f"{np.median(values):,.0f} [{np.percentile(values, 10):,.0f}, {np.percentile(values, 90):,.0f}]"


def size_section(net: dict, pop: dict, codes: list) -> tuple[list, dict]:
    """Section 1; also returns operating net per inhabitant by code."""
    total_per_inhabitant = {code: net[code][0] / pop[code] for code in codes}
    operating_per_inhabitant = {code: net[code][1] / pop[code] for code in codes}
    out = ["1. Net per inhabitant by size class: class | municipalities | total median [P10, P90] | operating median [P10, P90]"]
    for low, high in CLASSES:
        members = [code for code in codes if low <= pop[code] < high]
        out.append(f"  {low:,}-{high:,} | {len(members)} | {median_with_range([total_per_inhabitant[code] for code in members])} | "
                   f"{median_with_range([operating_per_inhabitant[code] for code in members])}")
    out.append(f"  all | {len(codes)} | {median_with_range(list(total_per_inhabitant.values()))} | "
               f"{median_with_range(list(operating_per_inhabitant.values()))}")
    operating_median = np.median(list(operating_per_inhabitant.values()))
    total_median = np.median(list(total_per_inhabitant.values()))
    small_operating = np.median([operating_per_inhabitant[code] for code in codes if pop[code] < SMALL])
    small_total = np.median([total_per_inhabitant[code] for code in codes if pop[code] < SMALL])
    out.append(f"  smallest class operating against all: {small_operating / operating_median - 1:+.1%}")
    out.append(f"  because the median of all is negative, the difference: operating {small_operating - operating_median:+,.0f} EUR per inhabitant, "
               f"total {small_total - total_median:+,.0f}")
    return out, operating_per_inhabitant


def forecast_section(net: dict, codes: list, pop: dict, operating_per_inhabitant: dict, forecast: dict) -> list:
    """Sections 2 and 3: relation to growth until 2050, and cost per inhabitant if costs stay at 2024."""
    growth = {code: forecast[(code, 2050)][0] / forecast[(code, 2026)][0] - 1 for code in codes}
    rho, p = spearmanr([operating_per_inhabitant[code] for code in codes], [growth[code] for code in codes])
    out = ["", f"2. Spearman operating per inhabitant against growth 2026-2050: rho {rho:+.2f}, p {p:.3f}", "",
           "3. Denominator effect, costs fixed at 2024: class | operating per inhabitant 2026 | 2050 | change (weighted)"]
    for low, high in CLASSES:
        members = [code for code in codes if low <= pop[code] < high]
        operating = sum(net[code][1] for code in members)
        per_inhabitant_2026 = operating / sum(forecast[(code, 2026)][0] for code in members)
        per_inhabitant_2050 = operating / sum(forecast[(code, 2050)][0] for code in members)
        out.append(f"  {low:,}-{high:,} | {per_inhabitant_2026:,.0f} | {per_inhabitant_2050:,.0f} | {per_inhabitant_2050 / per_inhabitant_2026 - 1:+.1%}")
    return out


def redistribution_section(rows: list, net: dict, pop: dict) -> list:
    """Section 4: operating cost above a member's population share, spread to the others in the unit."""
    out = ["", "4. Redistribution inside the units, operating: partition | units (all with a file) | costs in them m | volume m | share | units without full data"]
    for cut in CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        merged = [members for members in units.values() if len(members) > 1]
        complete = [members for members in merged if all(code in net for code in members)]
        volume = 0.0
        cost_total = 0.0
        for members in complete:
            unit_cost = sum(net[code][1] for code in members)
            unit_population = sum(pop[code] for code in members)
            volume += sum(max(0.0, net[code][1] - pop[code] / unit_population * unit_cost) for code in members)
            cost_total += unit_cost
        gross = sum(abs(net[code][1]) for members in complete for code in members)
        out.append(f"  {cut} | {len(complete)} | {cost_total / 1e6:,.1f} | {volume / 1e6:,.2f} | {volume / cost_total:.1%} | "
                   f"{len(merged) - len(complete)} | against the sum of absolute amounts {volume / gross:.1%}")
    return out


def main() -> None:
    net = read()
    pop = base_amount.fag_population(2024)
    forecast = pop2050.forecast()
    codes = sorted(code for code in net if code in pop)
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    out = ["Infrastructure per head: municipal roads 612, water 850, sewage 851 (infrastructure.py)",
           "Source: offenerhaushalt RA 2024, population base_amount.fag_population(2024), forecast pop2050.forecast()",
           f"municipalities with a file: {len(codes)} of {len(pop)}", ""]
    section, operating_per_inhabitant = size_section(net, pop, codes)
    out += section
    out += forecast_section(net, codes, pop, operating_per_inhabitant, forecast)
    out += redistribution_section(rows, net, pop)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "infrastructure.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
