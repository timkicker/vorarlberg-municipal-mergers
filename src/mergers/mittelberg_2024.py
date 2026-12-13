"""Threshold 5000 with Mittelberg as a unit of its own: E24 and money balance.

Compares the partition Threshold 5000 with a variant in which Mittelberg
stays alone, using the same formulas as savings_2024.py,
savings_2024_low.py, fag.py, state_grants.py and balance_2024.py --low.

Reads data/derived/pareto_partitions.csv and the inputs of those scripts.
Writes data/derived/mittelberg_2024.txt.
"""

import collections
import csv
import sys

from mergers import base_amount
from mergers import elected_bodies
from mergers import fag
from mergers import savings_2024
from mergers import state_grants
from mergers.savings_2024_low import SCALE
from mergers import local_heads
from mergers import paths

CUT = "Threshold 5000"
MITTELBERG = "80228"


def e24(units: dict, pop: dict, organs: elected_bodies.OrganSaving, core: dict) -> tuple[float, float, int]:
    """Lower end (lower variant of the elected bodies, less a local head at the dearest rate in every absorbed
    municipality) and upper end in euro, number of merged units."""
    v_covered = 0.0
    population_covered = 0.0
    population_merged = 0.0
    merged_units = 0
    absorbed = 0
    for members in units.values():
        if len(members) < 2:
            continue
        merged_units += 1
        absorbed += len(members) - 1
        inhabitants = [pop[code] for code in members]
        population_merged += sum(inhabitants)
        if all(code in core for code in members):
            v_covered += savings_2024.V_SHARE * sum(core[code] for code in members)
            population_covered += sum(inhabitants)
    v_all = v_covered / population_covered * population_merged
    dearest_rate = max(local_heads.rates().values())
    return organs.low * SCALE - absorbed * dearest_rate, organs.high + v_all, merged_units


def fag_parts(units: dict, pop: dict, stays: dict) -> dict:
    """Inflow and shifts inside Vorarlberg as in fag.main, euro."""
    vorarlberg_codes = sorted(code for code in pop if code.startswith("8"))
    pot, _ = fag.vorarlberg_pot(pop, vorarlberg_codes)
    base = fag.distribute({code: [code] for code in vorarlberg_codes}, pop, stays, pot.pot_vorarlberg)
    inflow = fag.graded_inflow(units, pop, pot)
    with_inflow = fag.distribute(units, pop, stays, pot.pot_vorarlberg + fag.by_key(inflow))
    without_inflow = fag.distribute(units, pop, stays, pot.pot_vorarlberg)
    parts = collections.Counter()
    for unit, members in units.items():
        before = sum(base[code]["total"] for code in members)
        if len(members) == 1:
            parts["same_out"] += without_inflow[unit]["total"] - before
            parts["same_in"] += with_inflow[unit]["total"] - before
        else:
            parts["merged"] += without_inflow[unit]["total"] - before
    parts["inflow"] = inflow
    crossed = 0
    for unit, members in units.items():
        if len(members) > 1 and with_inflow[unit]["inh"] > 10000 and all(pop[code] <= 10000 for code in members):
            crossed += 1
    parts["over10k"] = crossed
    return parts


def partitions(rows: list) -> tuple[dict, dict]:
    """Units of Threshold 5000, and the same with Mittelberg taken out as a unit of its own."""
    main_units = collections.defaultdict(list)
    for row in rows:
        main_units[row[CUT]].append(row["gkz"])
    variant_units = collections.defaultdict(list)
    for row in rows:
        unit = "Mittelberg" if row["gkz"] == MITTELBERG else row[CUT]
        variant_units[unit].append(row["gkz"])
    names = {row["gkz"]: row["municipality"] for row in rows}
    assert names[MITTELBERG] == "Mittelberg"
    assert any(MITTELBERG in members and len(members) > 1 for members in main_units.values())
    return main_units, variant_units


def main() -> None:
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    main_units, variant_units = partitions(rows)

    pop_2024 = base_amount.fag_population(2024)
    variants = (("Threshold 5000", main_units), ("Threshold 5000, Mittelberg alone", variant_units))
    organs = elected_bodies.organ_savings({name: [[pop_2024[code] for code in members] for members in units.values()]
                                           for name, units in variants})
    core, _ = savings_2024.accounts()

    pop_fag = fag.load_population()
    stays = fag.load_stays(fag.STAYS_YEAR)
    today = {row["gkz"]: [row["gkz"]] for row in rows}
    base_today, central_today, _ = state_grants.guideline_totals(today, pop_fag)

    out = ["Threshold 5000 with Mittelberg as a unit of its own, E24 and money balance, m EUR per year (mittelberg_2024.py)", "",
           "Partition | merged units | new over 10,000 | E24 (cautious end after local heads to upper bound) | inflow | "
           "Vorarlberg total | merged units with inflow | unchanged municipalities | Austria | other states"]
    million = 1e6
    for name, units in variants:
        savings_low, savings_high, merged_units = e24(units, pop_2024, organs[name], core)
        fag_result = fag_parts(units, pop_fag, stays)
        base, central, village = state_grants.guideline_totals(units, pop_fag)
        grants_low = base - base_today + central - central_today
        grants_high = base - base_today + central - central_today + village
        inflow = fag_result["inflow"]
        merged_shift = fag_result["merged"]
        unchanged_with_inflow = fag_result["same_in"]
        # share of the inflow that reaches merged units
        to_merged = fag.by_key(inflow) - (unchanged_with_inflow - fag_result["same_out"])
        out.append(f"{name} | {merged_units} | {fag_result['over10k']} | {savings_low / million:.1f} to {savings_high / million:.1f} | {inflow / million:.1f} | "
                   f"{(savings_low + inflow) / million:.1f} to {(savings_high + inflow) / million:.1f} | "
                   f"{(merged_shift + to_merged + savings_low + grants_low) / million:.1f} to {(merged_shift + to_merged + savings_high + grants_high) / million:.1f} | "
                   f"{(unchanged_with_inflow - grants_high) / million:.1f} to {(unchanged_with_inflow - grants_low) / million:.1f} | "
                   f"{savings_low / million:.1f} to {savings_high / million:.1f} | {-inflow / million:+.1f}")
    out += ["", "Cross-check: the first line must match balance_2024_low.txt (Threshold 5000) to within 0.1 m."]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "mittelberg_2024.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
