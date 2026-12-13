"""Size steps of the Vorarlberg grant guideline for each set of merged units.

The guideline on the strengthening funds pays a base amount to small
municipalities, a central place amount to cities and large municipalities and
an amount for village parts. This script sums the three for today's
municipalities and for each partition in fag.CUTS, under the guideline in force
(1-4-1/01-26, amounts in euros of 2026) and under the version of 2023 (amounts in
euros of 2023), both § 4(2) items 1, 2 and 8. Amounts are nominal.

Reads data/raw/bevstand_2024.csv (through fag.load_population) and data/derived/pareto_partitions.csv.
Writes data/derived/state_grants.txt and data/derived/state_grants_2023.txt.
"""

import collections
import csv
import dataclasses

from mergers import fag
from mergers import paths

# Bregenz, Dornbirn, Feldkirch, Bludenz, Hohenems
CITIES = {"80207", "80301", "80404", "80103", "80302"}


@dataclasses.dataclass(frozen=True)
class Guideline:
    """Flat amounts of one version of the guideline, euros per year."""
    name: str
    small: float  # base amount below 3,000 inhabitants (item 1)
    medium: float  # base amount from 3,001 to 6,000 inhabitants (item 1)
    one_part: float  # one further village part, below 10,000 inhabitants (item 2)
    more_parts: float  # two or more further village parts (item 2)
    city: float  # central place amount of the cities (item 8)
    over_20000: float  # central place amount above 20,000 inhabitants (item 8)
    from_10000: float  # central place amount from 10,000 to 20,000 inhabitants (item 8)


CURRENT = Guideline("guideline 1-4-1/01-26, euros of 2026", 200_000, 100_000, 200_000, 300_000, 300_000, 200_000, 80_000)
VERSION_2023 = Guideline("guideline of 2023, euros of 2023", 120_000, 0, 180_000, 180_000, 180_000, 0, 0)


def base_amount(n: float, version: Guideline = CURRENT) -> float:
    """Base amount of the state guideline for a unit of n inhabitants."""
    if n < 3000:
        return version.small
    if 3000 < n <= 6000:
        return version.medium
    return 0.0


def central_place(n: float, city: bool, version: Guideline = CURRENT) -> float:
    """Central place amount for a unit of n inhabitants; city if it contains one of CITIES."""
    if city:
        return version.city
    if n > 20000:
        return version.over_20000
    if n >= 10000:
        return version.from_10000
    return 0.0


def village_parts(n: float, k: int, version: Guideline = CURRENT) -> float:
    """Amount for village parts of a unit of n inhabitants made of k predecessors."""
    if n >= 10000 or k < 2:
        return 0.0
    if k == 2:
        return version.one_part
    return version.more_parts


def guideline_totals(units: dict, pop: dict, version: Guideline = CURRENT) -> tuple[float, float, float]:
    """Sum of base amount, central place amount and village parts amount over all units."""
    base_total = 0.0
    central_total = 0.0
    village_total = 0.0
    for members in units.values():
        inhabitants = sum(pop[code] for code in members)
        contains_city = any(code in CITIES for code in members)
        base_total += base_amount(inhabitants, version)
        central_total += central_place(inhabitants, contains_city, version)
        village_total += village_parts(inhabitants, len(members), version)
    return base_total, central_total, village_total


def report(version: Guideline, pop: dict, rows: list) -> str:
    today = {row["gkz"]: [row["gkz"]] for row in rows}
    base_today, central_today, _ = guideline_totals(today, pop, version)
    out = [f"Size steps of the state guideline on state grants per partition (state_grants.py), {version.name}, m euro per year", "",
           f"Today: base amount {base_today / 1e6:.1f}, central place {central_today / 1e6:.1f}, village parts (not known, 0)", "",
           "Partition | units | base amount | change | central place | change | village parts at most | total change"]
    for cut in fag.CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        base, central, village = guideline_totals(units, pop, version)
        base_change = base - base_today
        central_change = central - central_today
        change_without_villages = base - base_today + central - central_today
        out.append(f"{cut} | {len(units)} | {base / 1e6:.1f} | {base_change / 1e6:+.1f} | {central / 1e6:.1f} | {central_change / 1e6:+.1f} | "
                   f"{village / 1e6:+.1f} | {change_without_villages / 1e6:+.1f} to {(change_without_villages + village) / 1e6:+.1f}")
    out += ["", "The total of the strengthening funds is fixed. Every change goes into the residual item (§ 4 item 9)",
            "and shifts money between municipalities. Village parts: upper bound assuming every predecessor has a compulsory school."]
    return "\n".join(out)


def main() -> None:
    pop = fag.load_population()
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    for version, file_name in ((CURRENT, "state_grants.txt"), (VERSION_2023, "state_grants_2023.txt")):
        text = report(version, pop, rows)
        print(text)
        print()
        (paths.DERIVED / file_name).write_text(text + "\n")


if __name__ == "__main__":
    main()
