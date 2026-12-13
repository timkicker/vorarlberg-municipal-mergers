"""Own tax capacity of the municipalities that a partition merges.

Tax capacity is the payments received from the municipality's own levies (MVAG 3111 of the
financing budget: payroll tax, property tax and the other municipal levies), from the open data
of the state for all 96 municipalities. A variant adds the shares of federal taxes (MVAG 3112).
For every unit with a merger it reports the ratio of the highest to the lowest member per
inhabitant and the volume that lies above the members' shares by population, which a merger
spreads over the whole unit. Main year 2024, variant the mean of 2022 to 2024.

Reads data/raw/vbg_financing_accounts.csv, data/raw/vbg_population_fag.csv and
data/derived/pareto_partitions.csv. Writes data/derived/fiscal_capacity.txt.
"""

import collections
import csv
import statistics
import sys

from mergers import base_amount
from mergers import paths
from mergers import payroll_tax

OWN_LEVIES = "3111"
TAX_SHARES = "3112"
YEAR = 2024
MEAN_YEARS = (2022, 2023, 2024)
CUTS = ("Threshold 2000", "Threshold 3500", "Threshold 5000", "official planning region", "official region", "official district")
# columns of vbg_financing_accounts.csv, kept as in the source
COL_YEAR = "berichtsjahr"  # reference year
COL_MVAG_LEVEL = "mvag.ebene"  # MVAG level
COL_MVAG_CODE = "mvag.code"  # MVAG code
COL_ACCOUNTS_VALUE = "ra.berichtsjahr"  # value of the closed accounts in the reference year

WIDE_GAP = 2.0  # a unit counts as unequal when its highest member has more than this times its lowest


def receipts(codes: tuple, years: tuple) -> dict:
    """(year, municipality code) -> payments received under the given MVAG codes, EUR."""
    out = collections.defaultdict(float)
    with open(paths.RAW / "vbg_financing_accounts.csv", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file, delimiter=";"):
            year = int(row[COL_YEAR])
            if year in years and row[COL_MVAG_LEVEL] == "2" and row[COL_MVAG_CODE] in codes:
                value = row[COL_ACCOUNTS_VALUE]
                out[(year, row["gkz"])] += float(value.replace(",", ".")) if value else 0.0
    return out


def lines_for(label: str, capacity: dict, pop: dict, rows: list) -> list:
    out = []
    for cut in CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        spreads = [payroll_tax.unit_spread(members, capacity, pop) for members in units.values() if len(members) > 1]
        ratios = [spread["ratio"] for spread in spreads]
        wide = sum(1 for ratio in ratios if ratio > WIDE_GAP)
        volume = sum(spread["volume"] for spread in spreads)
        total = sum(spread["tax"] for spread in spreads)
        out.append(f"  {label} | {cut} | {len(spreads)} | {statistics.median(ratios):.2f} | {max(ratios):.2f} | "
                   f"{wide} | {volume / 1e6:.1f} of {total / 1e6:.1f} m ({volume / total:.1%})")
    return out


def main() -> None:
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    codes = [row["gkz"] for row in rows]
    own = receipts((OWN_LEVIES,), MEAN_YEARS)
    shares = receipts((TAX_SHARES,), MEAN_YEARS)
    population = {year: base_amount.fag_population(year) for year in MEAN_YEARS}

    def per_year(data: dict, year: int) -> dict:
        return {code: data[(year, code)] for code in codes}

    def mean(data: dict) -> dict:
        return {code: statistics.mean(data[(year, code)] for year in MEAN_YEARS) for code in codes}

    mean_pop = {code: statistics.mean(population[year][code] for year in MEAN_YEARS) for code in codes}
    own_2024 = per_year(own, YEAR)
    with_shares = {code: own_2024[code] + shares[(YEAR, code)] for code in codes}
    own_mean = mean(own)
    per_inhabitant = sorted(own_2024[code] / population[YEAR][code] for code in codes)
    names = {row["gkz"]: row["municipality"] for row in rows}
    richest = max(codes, key=lambda code: own_2024[code] / population[YEAR][code])
    out = ["Own tax capacity inside the merged units (fiscal_capacity.py)",
           f"own levies (MVAG {OWN_LEVIES}) of all {len(codes)} municipalities {YEAR}: {sum(own_2024.values()) / 1e6:,.1f} m EUR; "
           f"per inhabitant lowest {per_inhabitant[0]:,.0f}, median {statistics.median(per_inhabitant):,.0f}, highest {per_inhabitant[-1]:,.0f} ({names[richest]})",
           "",
           f"Measure | partition | units with merger | median highest/lowest per inhabitant | largest | units above {WIDE_GAP:.0f} | volume above the shares by population"]
    out += lines_for(f"own levies {YEAR}", own_2024, population[YEAR], rows)
    out += lines_for(f"own levies, mean {MEAN_YEARS[0]}-{MEAN_YEARS[-1]}", own_mean, mean_pop, rows)
    out += lines_for(f"own levies and tax shares {YEAR}", with_shares, population[YEAR], rows)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "fiscal_capacity.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
