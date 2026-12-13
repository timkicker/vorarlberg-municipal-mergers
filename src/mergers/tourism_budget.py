"""Net tourism spending per municipality in Vorarlberg and what pooling it inside a merged unit means.

A merged unit carries one tourism budget; shared by head, members that spend
less than the unit's mean per inhabitant carry more, the others less.

Reads the offenerhaushalt.at closing accounts 2024, data/raw/vbg_population_fag.csv,
the guest tax of fees.read(), the units of tourism.units() and data/derived/neighbours.csv (names).
Writes data/derived/tourism_budget.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import base_amount
from mergers import fees
from mergers import personnel
from mergers import tourism
from mergers import paths

# Columns of the offenerhaushalt.at files offenerhaushalt_*_YYYY_ra_fhh_gemeinde.csv
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_VALUE = "Wert"  # amount
COL_MVAG = "Mvag"  # MVAG code
SUBSECTIONS = ("770", "771")  # tourism
MVAG_PAYMENTS = ("32", "34")  # operating and investment payments
MVAG_RECEIPTS = ("31", "33")  # operating and investment receipts
STEP = 20.0  # EUR per inhabitant; smaller changes count as neither rise nor fall
TOP_MUNICIPALITIES = 10


def read(year: int = 2024) -> dict:
    """Municipality code -> tourism net, contributions to associations and payments for holdings."""
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        values = collections.defaultdict(float)
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_SUBSECTION] not in SUBSECTIONS:
                    continue
                mvag = row[COL_MVAG][:2]
                account = row[COL_ACCOUNT]
                value = personnel.parse_number(row[COL_VALUE])
                if mvag in MVAG_PAYMENTS:
                    values["net"] += value
                elif mvag in MVAG_RECEIPTS:
                    values["net"] -= value
                if mvag == "32" and account.startswith("75"):
                    values["associations"] += value
                if mvag == "34" and account[:2] == "08":
                    values["holdings"] += value
        out[path.name.split("_")[1]] = values
    return out


def describe(x):
    """Median and 10th to 90th percentile."""
    return f"median {np.median(x):.1f}, 10th to 90th percentile {np.percentile(x, 10):.1f} to {np.percentile(x, 90):.1f}"


def unit_mean(members: list, budget: dict, pop: dict) -> float:
    """Tourism net of the unit per inhabitant."""
    return sum(budget[code]["net"] for code in members) / sum(pop[code] for code in members)


def overview_section(budget: dict, pop: dict, codes: list) -> list:
    """Section 1: tourism net per inhabitant and its parts."""
    guest_tax = fees.read()
    net = np.array([budget[code]["net"] / pop[code] for code in codes])
    associations = np.array([budget[code]["associations"] / pop[code] for code in codes])
    guest_tax_per_inhabitant = np.array([guest_tax[code]["Guest tax"] / pop[code] for code in codes])
    total = sum(budget[code]["net"] for code in codes)
    lines = [f"1. Tourism net (770, 771): {describe(net)}, total {total / 1e6:.1f} m"]
    top = sorted(codes, key=lambda code: budget[code]["net"] / pop[code], reverse=True)[:TOP_MUNICIPALITIES]
    lines.append(f"   ten municipalities with the highest amount per inhabitant: {sum(budget[code]['net'] for code in top) / total:.0%} of the total; {', '.join(top)}")
    lines.append(f"   without booking: {sum(1 for code in codes if budget[code]['net'] == 0)}")
    lines.append(f"   of which contributions to associations (75x in MVAG 32): {describe(associations)}, "
                 f"total {sum(budget[code]['associations'] for code in codes) / 1e6:.1f} m")
    lines.append(f"   guest tax (834) for comparison: {describe(guest_tax_per_inhabitant)}, "
                 f"total {sum(guest_tax[code]['Guest tax'] for code in codes) / 1e6:.1f} m")
    lines.append(f"   payments for holdings (08x in MVAG 34): {sum(budget[code]['holdings'] for code in codes) / 1e6:.2f} m "
                 f"in {sum(1 for code in codes if budget[code]['holdings'])} municipalities")
    lines.append("")
    return lines


def harmonisation_section(budget: dict, pop: dict) -> list:
    """Section 2: share of the population whose burden rises or falls by more than STEP."""
    lines = [f"2. Harmonisation per partition, units of at least two municipalities, all with a file; threshold {STEP:.0f} EUR per inhabitant",
             "Partition | units | population share burden rises | population share burden falls | mean size of the change EUR per inhabitant"]
    for cut, merged_units in tourism.units().items():
        counted = 0
        population = 0.0
        population_up = 0.0
        population_down = 0.0
        absolute_change = 0.0
        for members in merged_units:
            if not all(code in budget for code in members):
                continue
            counted += 1
            mean = unit_mean(members, budget, pop)
            for code in members:
                change = mean - budget[code]["net"] / pop[code]
                population += pop[code]
                population_up += pop[code] * (change > STEP)
                population_down += pop[code] * (change < -STEP)
                absolute_change += pop[code] * abs(change)
        lines.append(f"  {cut} | {counted} | {population_up / population:.0%} | {population_down / population:.0%} | {absolute_change / population:.1f}")
    return lines


def municipality_names() -> dict:
    names = {}
    with open(paths.DERIVED / "neighbours.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            names[row["gkz_a"]] = row["name_a"]
            names[row["gkz_b"]] = row["name_b"]
    return names


def largest_rise_section(budget: dict, pop: dict) -> list:
    """Section 3: the member whose burden rises most in each partition."""
    lines = ["", "3. Largest rise per partition: municipality, net EUR per inhabitant today and after sharing by head, member with the largest net amount in EUR, per inhabitant"]
    names = municipality_names()
    for cut, merged_units in tourism.units().items():
        best = None
        for members in merged_units:
            if len(members) < 2 or not all(code in budget for code in members):
                continue
            mean = unit_mean(members, budget, pop)
            top_member = max(members, key=lambda code: budget[code]["net"])
            for code in members:
                change = mean - budget[code]["net"] / pop[code]
                if best is None or change > best[0]:
                    best = (change, code, budget[code]["net"] / pop[code], mean, top_member)
        if best:
            _, code, before, after, top_member = best
            top_per_inhabitant = budget[top_member]["net"] / pop[top_member]
            lines.append(f"  {cut} | {names.get(code, code)} {before:.0f} to {after:.0f} | {names.get(top_member, top_member)} {top_per_inhabitant:.0f}")
    return lines


def main() -> None:
    budget = read()
    pop = base_amount.fag_population(2024)
    codes = [code for code in pop if code in budget]
    lines = ["Tourism in the municipal budget 2024, EUR per inhabitant (tourism_budget.py)",
             f"municipalities with a file: {len(codes)} of {len(pop)}, without a file: {sorted(set(pop) - set(codes))}", ""]
    lines += overview_section(budget, pop, codes)
    lines += harmonisation_section(budget, pop)
    lines += largest_rise_section(budget, pop)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "tourism_budget.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
