"""Styrian backtest without sub-section 029 (office buildings), next to the Danish measure.

Units cleaned as in styria_clean_controls.py. Reads the inputs of that module.
Writes data/derived/styria_no_buildings.txt.
"""

import sys

import numpy as np

from mergers import styria
from mergers import styria_clean_controls
from mergers import paths

OFFICE_BUILDINGS = "029"  # sub-section of the office buildings


def gross(units: list, years: tuple) -> float:
    """Gross core cost of the merged units, summed over the given years."""
    return sum(unit["core"][year].gross for unit in units if unit["treated"] for year in years if year in unit["core"])


def _units_without_buildings() -> list:
    """The cleaned units with core administration counted without the office buildings."""
    core = styria.CORE
    styria.CORE = core - {OFFICE_BUILDINGS}
    try:
        units, _, _ = styria_clean_controls.clean_units()
    finally:
        styria.CORE = core
    return units


def main() -> None:
    full, _, _ = styria_clean_controls.clean_units()
    units = _units_without_buildings()
    ids = {unit["id"] for unit in units} & {unit["id"] for unit in full}
    both_full = [unit for unit in full if unit["id"] in ids]
    both_without = [unit for unit in units if unit["id"] in ids]
    out = ["Backtest Styria without subsection 029 office buildings (styria_no_buildings.py), controls cleaned",
           f"Units with 029: {len(full)}, without 029: {len(units)} (merged {sum(unit['treated'] for unit in units)}), in both: {len(ids)}",
           "Share of 029 in gross spending of core administration, merged units (descriptive only):"]
    for name, years in (("before 2010-2014", tuple(styria.PRE)), ("of which 2014", (2014,)), ("after 2016-2019", tuple(styria.POST))):
        out.append(f"  {name}: {1 - gross(both_without, years) / gross(both_full, years):.1%}")
    without_2014 = tuple(year for year in styria.YEARS if year != 2014)
    rng = np.random.default_rng(styria.SEED)
    runs = (("1. net without 029, Styrian control, reference 2014", units, {}),
            ("2. net without 029, Styrian control, without 2014, reference 2013", units, {"years": without_2014, "ref": 2013}))
    for name, run_units, options in runs:
        result = styria.bootstrap_did(run_units, 0, False, rng, **options)
        out.append(f"\n{name} (n = {len(run_units)})")
        out.append(f"  Effect log {result['b']:+.4f}  95 % [{result['lo']:+.3f}, {result['hi']:+.3f}]  i.e. {np.expm1(result['b']):+.1%}")
        years = [year for year in result["years"] if year != result["ref"]]
        out.append(f"  Event study (reference {result['ref']}): " + "  ".join(f"{year}: {value:+.3f}" for year, value in zip(years, result["es"])))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_no_buildings.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
