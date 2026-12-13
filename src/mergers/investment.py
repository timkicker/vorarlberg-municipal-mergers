"""Investment spending per inhabitant by municipal size, Vorarlberg 2020-2024.

Reads the offenerhaushalt.at closing accounts 2020 to 2024 (MVAG 34 investment
payments, 33 investment receipts) and the FAG population of data/raw/vbg_population_fag.csv.
Writes data/derived/investment.txt.
"""

import csv
import sys

import numpy as np
from scipy.stats import spearmanr

from mergers import base_amount
from mergers import personnel
from mergers import paths

YEARS = range(2020, 2025)
RECENT_YEARS = (2023, 2024)  # many files are missing for 2020-2022
CLASSES = ((0, 1000), (1000, 2000), (2000, 3500), (3500, 5000), (5000, 10000), (10000, float("inf")))
ALL = (0, float("inf"))
# columns of the closing account files of offenerhaushalt.at
COL_MVAG = "Mvag"  # MVAG code
COL_VALUE = "Wert"  # amount
MVAG_INVESTMENT_PAYMENTS = "34"
MVAG_INVESTMENT_RECEIPTS = "33"


def read(year: int) -> dict:
    """Municipality code -> (investment payments 34, investment receipts 33)."""
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        payments = 0.0
        receipts = 0.0
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                mvag = row[COL_MVAG][:2]
                if mvag == MVAG_INVESTMENT_PAYMENTS:
                    payments += personnel.parse_number(row[COL_VALUE])
                elif mvag == MVAG_INVESTMENT_RECEIPTS:
                    receipts += personnel.parse_number(row[COL_VALUE])
        out[path.name.split("_")[1]] = (payments, receipts)
    return out


def median_with_range(values: list) -> str:
    """Median with the 10th and 90th percentile."""
    return f"{np.median(values):,.0f} [{np.percentile(values, 10):,.0f}, {np.percentile(values, 90):,.0f}]"


def class_label(low: float, high: float) -> str:
    if (low, high) == ALL:
        return "all"
    return f"{low:,}-{high:,}"


def five_year_section(data: dict, pops: dict, codes: list) -> list:
    """Per capita investment over all five years by size class, and rank correlations."""
    payments = {}
    receipts = {}
    for code in codes:
        inhabitant_years = sum(pops[year][code] for year in YEARS)
        payments[code] = sum(data[year][code][0] for year in YEARS) / inhabitant_years
        receipts[code] = sum(data[year][code][1] for year in YEARS) / inhabitant_years
    share = {code: receipts[code] / payments[code] if payments[code] > 0 else float("nan") for code in codes}
    out = ["Investment per inhabitant and year by size, 2020-2024 (investment.py)",
           "Source: offenerhaushalt RA FHH 2020-2024, MVAG 34 (investment payments), 33 (investment receipts); population base_amount.fag_population",
           f"municipalities with all five years: {len(codes)} of {len(pops[2024])}; files per year: " + ", ".join(f"{year} {len(data[year])}" for year in YEARS), "",
           "Class (population 2024) | municipalities | payments 34 median [P10, P90] | receipts 33 median | share 33/34 median"]
    for low, high in CLASSES + (ALL,):
        members = [code for code in codes if low <= pops[2024][code] < high]
        out.append(f"  {class_label(low, high)} | {len(members)} | {median_with_range([payments[code] for code in members])} | "
                   f"{np.median([receipts[code] for code in members]):,.0f} | {np.nanmedian([share[code] for code in members]):.0%}")
    population = [pops[2024][code] for code in codes]
    rho, p = spearmanr(population, [payments[code] for code in codes])
    out.append(f"\nSpearman population 2024 against payments 34 per inhabitant: rho {rho:+.2f}, p {p:.3f}")
    rho, p = spearmanr(population, [share[code] for code in codes], nan_policy="omit")
    out.append(f"Spearman population 2024 against share 33/34: rho {rho:+.2f}, p {p:.3f}")
    return out


def recent_section(data: dict, pops: dict) -> list:
    """The same for the last two years only, which have more files."""
    out = ["\nOnly 2023-2024, because many files are missing for 2020-2022"]
    codes = sorted(set(data[2023]) & set(data[2024]) & set(pops[2024]))
    payments = {}
    share = {}
    for code in codes:
        payments[code] = sum(data[year][code][0] for year in RECENT_YEARS) / sum(pops[year][code] for year in RECENT_YEARS)
        share[code] = sum(data[year][code][1] for year in RECENT_YEARS) / sum(data[year][code][0] for year in RECENT_YEARS)
    for low, high in CLASSES + (ALL,):
        members = [code for code in codes if low <= pops[2024][code] < high]
        out.append(f"  {class_label(low, high)} | {len(members)} | {median_with_range([payments[code] for code in members])} | "
                   f"share 33/34 median {np.median([share[code] for code in members]):.0%}")
    rho, p = spearmanr([pops[2024][code] for code in codes], [payments[code] for code in codes])
    out.append(f"  Spearman population against payments 34 per inhabitant: rho {rho:+.2f}, p {p:.3f}")
    return out


def main() -> None:
    data = {year: read(year) for year in YEARS}
    pops = {year: base_amount.fag_population(year) for year in YEARS}
    codes = sorted(set.intersection(*(set(data[year]) for year in YEARS)) & set(pops[2024]))
    out = five_year_section(data, pops, codes)
    out += recent_section(data, pops)
    missing = sorted(set(pops[2024]) - set(codes), key=lambda code: pops[2024][code])
    out.append(f"\nmunicipalities without all five years: {len(missing)}, median population "
               f"{np.median([pops[2024][code] for code in missing]):,.0f} against {np.median([pops[2024][code] for code in codes]):,.0f} with")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "investment.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
