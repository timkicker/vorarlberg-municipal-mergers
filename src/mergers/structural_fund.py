"""Structural fund (FAG 2024 § 26) for each set of merged units.

Rebuilds the three parts of the fund (population development, dependency ratio,
fiscal strength) from open data and sums them per unit, for today's
municipalities and for each partition in fag.CUTS, with three levels of the
mean fiscal strength.

Reads data/raw/bevstand_2020.csv, data/raw/bevstand_2024.csv, data/raw/vbg_population_fag.csv,
data/raw/vbg_result_accounts.csv and data/derived/pareto_partitions.csv.
Writes data/derived/structural_fund.txt.
"""

import collections
import csv
import dataclasses
import pathlib

from mergers import fag
from mergers.source_columns import COL_AGE_GROUP, COL_MUNICIPALITY_CURRENT, COL_POPULATION_JAN1
from mergers import paths

# Columns of vbg_population_fag.csv and vbg_result_accounts.csv (open data of the state of Vorarlberg)
COL_YEAR = "berichtsjahr"  # reference year, both files
COL_POPULATION = "bevoelkerung"  # FAG population
COL_ACCOUNTS_VALUE = "ra.berichtsjahr"  # value of the closed accounts in the reference year
COL_MVAG = "mvag.code"  # MVAG code
MVAG_OWN_TAXES = "2111"  # own levies
AUSTRIA = "AT"  # key for the national total in the age tables
# age codes in bevstand_*.csv: one-year bands GALTEJ112-1 (age 0) and up, GALT5J100 for 100 and over
AGE_CODE_OLDEST = "GALT5J100"
AGE_CODE_PREFIX = "GALTEJ112-"

# parts of the structural fund, FAG 2024 § 26
PER_INHABITANT_LOST = 500  # euro per inhabitant below the benchmark development
PER_DEPENDENT = 200  # euro per young or old inhabitant above the benchmark ratio
DEPENDENCY_FACTOR = 1.1  # benchmark: 1.1 times the Austrian dependency ratio
STRENGTH_FACTOR = 0.75  # benchmark: 0.75 times the mean fiscal strength per inhabitant
STRENGTH_SHARE = 0.10  # share of the gap in fiscal strength
STRENGTH_LEVELS = (1.0, 0.8, 1.2)  # multiples of the mean fiscal strength that are tried
# a unit receives money inside the state only if parts A and C exceed this, euro per inhabitant
KEY_MINIMUM_PER_INHABITANT = 3


def ages(path: pathlib.Path) -> tuple[dict, dict]:
    """(total by municipality code incl. 'AT', age bands by code incl. 'AT': [young, work, old])"""
    total = collections.Counter()
    bands = collections.defaultdict(lambda: [0, 0, 0])
    for row in csv.DictReader(path.open(encoding="utf-8"), delimiter=";"):
        municipality_code = row[COL_MUNICIPALITY_CURRENT].removeprefix("GRGEMAKT-")
        inhabitants = int(row[COL_POPULATION_JAN1])
        age_code = row[COL_AGE_GROUP]
        if age_code.startswith(AGE_CODE_OLDEST):
            age = 100
        else:
            age = int(age_code.removeprefix(AGE_CODE_PREFIX)) - 1
        if age < 15:
            band = 0
        elif age <= 64:
            band = 1
        else:
            band = 2
        for key in (municipality_code, AUSTRIA):
            total[key] += inhabitants
            bands[key][band] += inhabitants
    return total, bands


def fag_pop() -> dict:
    """FAG population by (municipality code, year)."""
    population = {}
    for row in csv.DictReader((paths.RAW / "vbg_population_fag.csv").open(encoding="utf-8"), delimiter=";"):
        population[(row["gkz"], int(row[COL_YEAR]))] = float(row[COL_POPULATION])
    return population


def own_taxes() -> dict:
    """Own levies 2024 (MVAG 2111) by municipality code."""
    taxes = {}
    for row in csv.DictReader((paths.RAW / "vbg_result_accounts.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_YEAR] == "2024" and row[COL_MVAG] == MVAG_OWN_TAXES:
            taxes[row["gkz"]] = float(row[COL_ACCOUNTS_VALUE].replace(",", "."))
    return taxes


@dataclasses.dataclass
class FundInputs:
    """Inputs of the fund for the municipalities of Vorarlberg and the benchmarks."""

    population_2020: dict  # FAG population 2020 by municipality code
    population_2024: dict  # FAG population 2024 by municipality code
    benchmark_development: float  # half of Austria's population development 2020 to 2024
    age_bands: dict  # [young, working age, old] by municipality code incl. 'AT'
    own_levies: dict  # own levies 2024 by municipality code
    dependency_ratio_austria: float  # (young + old) / working age in Austria
    levies_per_inhabitant: float  # own levies per inhabitant in Vorarlberg


def amounts(members: list, data: FundInputs, strength_level: float) -> tuple[float, float, float, float]:
    """Parts A (development), B (dependency ratio) and C (fiscal strength) and the population of a unit.

    members: municipality codes of the unit; strength_level: multiple of the mean fiscal strength.
    """
    old = sum(data.population_2020[code] for code in members)
    new = sum(data.population_2024[code] for code in members)
    development = PER_INHABITANT_LOST * (old * (1 + data.benchmark_development) - new)
    young = sum(data.age_bands[code][0] for code in members)
    working = sum(data.age_bands[code][1] for code in members)
    older = sum(data.age_bands[code][2] for code in members)
    dependency = PER_DEPENDENT * ((young + older) - DEPENDENCY_FACTOR * data.dependency_ratio_austria * working)
    tax = sum(data.own_levies[code] for code in members)
    strength = STRENGTH_SHARE * (STRENGTH_FACTOR * strength_level * data.levies_per_inhabitant * new - tax)
    return development, dependency, strength, new


def inputs(codes: list) -> FundInputs:
    """Populations, age bands, own levies and the benchmarks."""
    total_2020, _ = ages(paths.RAW / "bevstand_2020.csv")
    total_2024, bands = ages(paths.RAW / "bevstand_2024.csv")
    population = fag_pop()
    taxes = own_taxes()
    population_2024 = {code: population[(code, 2024)] for code in codes}
    young, working, older = bands[AUSTRIA]
    return FundInputs(
        population_2020={code: population[(code, 2020)] for code in codes},
        population_2024=population_2024,
        benchmark_development=0.5 * (total_2024[AUSTRIA] / total_2020[AUSTRIA] - 1),
        age_bands=bands,
        own_levies=taxes,
        dependency_ratio_austria=(young + older) / working,
        levies_per_inhabitant=sum(taxes[code] for code in codes) / sum(population_2024[code] for code in codes),
    )


def partition_table(rows: list, data: FundInputs, strength_level: float) -> list:
    """One table of state quota per partition for one multiple of the mean fiscal strength."""
    out = [f"mean fiscal strength times {strength_level}",
           "Partition | units | state quota m | change | municipalities in the key | share of merged units in the key"]
    status_quo_quota = None
    for cut in ["Status quo"] + fag.CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        quota = 0.0
        key_sum = 0.0
        key_merged = 0.0
        in_key = 0
        for members in units.values():
            development, dependency, strength, inhabitants = amounts(members, data, strength_level)
            # only units with a positive total receive money
            if development + dependency + strength > 0:
                quota += development + dependency + strength
                if development + strength > KEY_MINIMUM_PER_INHABITANT * inhabitants:
                    key_sum += development + strength
                    in_key += 1
                    if len(members) > 1:
                        key_merged += development + strength
        if status_quo_quota is None:
            status_quo_quota = quota
        share = key_merged / key_sum if key_sum else 0
        out.append(f"{cut} | {len(units)} | {quota / 1e6:.2f} | {quota / status_quo_quota - 1:+.0%} | {in_key} | {share:.0%}")
    out.append("")
    return out


def main() -> None:
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    data = inputs([row["gkz"] for row in rows])
    out = ["Structural fund FAG 2024 § 26 per partition (structural_fund.py)",
           f"benchmarks: development {data.benchmark_development:+.2%} (half of AT 2020-2024), "
           f"dependency ratio AT {data.dependency_ratio_austria:.3f}, "
           f"own levies Vorarlberg {data.levies_per_inhabitant:.0f} EUR per inhabitant", ""]
    for strength_level in STRENGTH_LEVELS:
        out += partition_table(rows, data, strength_level)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "structural_fund.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
