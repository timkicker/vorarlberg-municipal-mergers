"""Styrian backtest, gross core administration without the year 2014.

Units cleaned as in styria_clean_controls.py. Reads the inputs of that module.
Writes data/derived/styria_gross_no2014.txt.
"""

import sys

import numpy as np

from mergers import styria
from mergers import styria_clean_controls
from mergers import paths


def main() -> None:
    clean, others, _ = styria_clean_controls.clean_units()
    all_clean = clean + others
    styria.assign_size_terciles(all_clean)
    without_2014 = {"years": tuple(year for year in styria.YEARS if year != 2014), "ref": 2013}
    rng = np.random.default_rng(styria.SEED)
    runs = (("1. gross, Styrian control, all years", clean, False, {}),
            ("2. gross, Styrian control, without 2014", clean, False, without_2014),
            ("3. gross, combined control group, year x size tercile, without 2014", all_clean, True, without_2014))
    out = ["Backtest Styria gross without 2014 (styria_gross_no14.py), controls cleaned",
           f"Units {len(clean)} (merged {sum(unit['treated'] for unit in clean)}), other states {len(others)}"]
    for name, run_units, group_fe, options in runs:
        result = styria.bootstrap_did(run_units, 1, group_fe, rng, **options)
        out.append(f"\n{name} (n = {len(run_units)})")
        out.append(f"  Effect log {result['b']:+.4f}  95 % [{result['lo']:+.3f}, {result['hi']:+.3f}]  i.e. {np.expm1(result['b']):+.1%}")
        years = [year for year in result["years"] if year != result["ref"]]
        out.append(f"  Event study (reference {result['ref']}): " + "  ".join(f"{year}: {value:+.3f}" for year, value in zip(years, result["es"])))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_gross_no2014.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
