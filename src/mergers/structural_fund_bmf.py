"""Structural fund (FAG 2024 § 26) per set of merged units in euro, with the BMF inputs.

Recomputes each municipality's amount from the inputs in the BMF's calculation
sheet, sums the inputs per merged unit, and shares the fixed pot by the positive
amounts.

Reads data/raw/bmf_fag26_2024.xlsx and data/derived/pareto_partitions.csv.
Writes data/derived/structural_fund_bmf.txt.
"""

import collections
import csv
from typing import NamedTuple

import openpyxl

from mergers import balance
from mergers import paths

POT = 120_000_000
PAID_2024 = 1_309_551  # Vorarlberg, sheet Zsfg of the same file

# layout of sheet §26 in bmf_fag26_2024.xlsx
BENCHMARK_ROW = 5  # row with the benchmarks
FIRST_MUNICIPALITY_ROW = 6
# columns of the benchmarks: half development, 1.1 x dependency ratio, 0.75 x strength per head
BENCHMARK_COLUMNS = (8, 15, 24)
# columns of the municipality rows
COLUMN_POPULATION = 4
COLUMN_POPULATION_START = 5
COLUMN_YOUNG = 11
COLUMN_WORKING_AGE = 12
COLUMN_OLD = 13
COLUMN_FISCAL_STRENGTH = 23
COLUMN_POSITIVE_AMOUNT = 28
VORARLBERG_PREFIX = "8"  # municipality codes of Vorarlberg start with the state number 8
SMALLEST_MUNICIPALITY_CODE = 10000  # rows with a smaller number in the first column are not municipalities

# parts of the structural fund, FAG 2024 § 26
PER_INHABITANT_LOST = 500
PER_DEPENDENT = 200
STRENGTH_SHARE = 0.1


class Benchmarks(NamedTuple):
    """The three benchmarks of the sheet, already multiplied by their factors."""

    development: float
    dependency_ratio: float
    strength_per_inhabitant: float


class Municipality(NamedTuple):
    """Inputs of one municipality as given in the BMF sheet."""

    population: float  # now
    population_start: float  # at the start of the period
    young: float
    working_age: float
    old: float
    fiscal_strength: float
    positive_amount: float  # the positive amount as the sheet gives it


def read() -> tuple[dict, Benchmarks]:
    """Inputs per municipality code and the three benchmarks from the BMF sheet."""
    workbook = openpyxl.load_workbook(paths.RAW / "bmf_fag26_2024.xlsx", read_only=True, data_only=True)
    rows = list(workbook["§26"].iter_rows(values_only=True))
    benchmark_row = rows[BENCHMARK_ROW]
    scale = Benchmarks(*(benchmark_row[column] for column in BENCHMARK_COLUMNS))
    municipalities = {}
    for row in rows[FIRST_MUNICIPALITY_ROW:]:
        if isinstance(row[0], int) and row[0] >= SMALLEST_MUNICIPALITY_CODE:
            municipalities[str(row[0])] = Municipality(
                population=row[COLUMN_POPULATION],
                population_start=row[COLUMN_POPULATION_START],
                young=row[COLUMN_YOUNG],
                working_age=row[COLUMN_WORKING_AGE],
                old=row[COLUMN_OLD],
                fiscal_strength=row[COLUMN_FISCAL_STRENGTH],
                positive_amount=row[COLUMN_POSITIVE_AMOUNT] or 0.0,
            )
    return municipalities, scale


def amount(parts: list[Municipality], scale: Benchmarks) -> float:
    """Amount of a unit made of the given municipalities (may be negative)."""
    population = sum(part.population for part in parts)
    population_start = sum(part.population_start for part in parts)
    young = sum(part.young for part in parts)
    working_age = sum(part.working_age for part in parts)
    old = sum(part.old for part in parts)
    fiscal_strength = sum(part.fiscal_strength for part in parts)
    development = -PER_INHABITANT_LOST * (population - population_start - population_start * scale.development)
    dependency = PER_DEPENDENT * ((young + old) - scale.dependency_ratio * working_age)
    strength = STRENGTH_SHARE * (scale.strength_per_inhabitant * population - fiscal_strength)
    return development + dependency + strength


def main() -> None:
    municipalities, scale = read()
    vorarlberg_codes = [code for code in municipalities if code.startswith(VORARLBERG_PREFIX)]
    # the rest of Austria stays as it is; only positive amounts share the pot
    rest = sum(max(amount([municipalities[code]], scale), 0) for code in municipalities if not code.startswith(VORARLBERG_PREFIX))
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    assert sorted(row["gkz"] for row in rows) == sorted(vorarlberg_codes), "municipality codes differ"
    sheet_sum = sum(municipality.positive_amount for municipality in municipalities.values())
    recomputed = rest + sum(max(amount([municipalities[code]], scale), 0) for code in vorarlberg_codes)
    out = ["Structural fund FAG 2024 § 26 per partition with the BMF inputs (transfer 2024)",
           (f"benchmarks: development {scale.development:.4%}, dependency ratio {scale.dependency_ratio:.4f}, "
            f"fiscal strength {scale.strength_per_inhabitant:.2f} EUR per inhabitant"),
           f"control: sum of positive amounts from the sheet {sheet_sum:,.0f}, recomputed {recomputed:,.0f}", "",
           "Partition | units | positive sum Vorarlberg | state share EUR | change EUR | change %"]
    status_quo = None
    for cut in ["Status quo"] + list(balance.NAMES):
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(municipalities[row["gkz"]])
        vorarlberg = sum(max(amount(members, scale), 0) for members in units.values())
        share = POT * vorarlberg / (rest + vorarlberg)
        if status_quo is None:
            status_quo = share
            out.append(f"(Status quo against paid out: {share:,.0f} against {PAID_2024:,})")
        name = balance.NAMES.get(cut, cut)
        out.append(f"{name} | {len(units)} | {vorarlberg:,.0f} | {share:,.0f} | {share - status_quo:+,.0f} | {share / status_quo - 1:+.0%}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "structural_fund_bmf.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
