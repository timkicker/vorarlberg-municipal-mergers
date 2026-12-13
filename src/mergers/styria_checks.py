"""All Styrian checks on one panel, without the four controls whose area changed.

Reads the inputs of styria_clean_controls.py.
Writes data/derived/styria_checks.txt.
"""

import sys

import numpy as np

from mergers import styria
from mergers import styria_clean_controls
from mergers import paths

EXPECTED_UNITS = 275  # the cleaned panel as described in the paper
EXPECTED_MERGED = 123


def thirds(us: list) -> None:
    """Set unit["group"] to the size tercile by population in styria.REF."""
    styria.assign_size_terciles(us)


def _event_line(result: dict) -> str:
    years = [year for year in result["years"] if year != result["ref"]]
    event_years = zip(years, result["es"], result["es_lo"], result["es_hi"])
    return f"   Event study (reference {result['ref']}): " + "  ".join(f"{year}: {value:+.3f} [{low:+.3f}, {high:+.3f}]" for year, value, low, high in event_years)


def main() -> None:
    clean, others, found = styria_clean_controls.clean_units()
    n_merged = sum(unit["treated"] for unit in clean)
    assert len(clean) == EXPECTED_UNITS and n_merged == EXPECTED_MERGED, (len(clean), n_merged)
    without_2014 = {"years": tuple(year for year in styria.YEARS if year != 2014), "ref": 2013}

    # copies, so that each set keeps its own size terciles
    styrian_terciles = [dict(unit) for unit in clean]
    thirds(styrian_terciles)
    support = [unit for unit in clean if 1500 <= unit["core"][styria.REF].population <= 6000]
    combined = [dict(unit) for unit in clean + others]
    thirds(combined)

    runs = [
        ("1 main net", clean, 0, False, {}),
        ("2 net without 2014", clean, 0, False, without_2014),
        ("3 gross", clean, 1, False, {}),
        ("4 gross without 2014", clean, 1, False, without_2014),
        ("5 weighted by population 2014", clean, 0, False, {"weighted": True}),
        ("6a year x Styrian size tercile", styrian_terciles, 0, True, {}),
        ("6b same without 2014", styrian_terciles, 0, True, without_2014),
        ("7a only 1,500 to 6,000 inhabitants", support, 0, False, {}),
        ("7b same without 2014", support, 0, False, without_2014),
        ("8 without split predecessors", [unit for unit in clean if not unit["split"]], 0, False, {}),
        ("9a combined control group, year x size tercile", combined, 0, True, {}),
        ("9b same without 2014", combined, 0, True, without_2014),
    ]
    rng = np.random.default_rng(styria.SEED)
    out = ["Styrian checks on the cleaned panel (styria_checks.py)",
           f"Panel {len(clean)} units, merged {n_merged}, without {sorted(found)}"]
    main_effect = None
    for name, run_units, col, group_fe, options in runs:
        result = styria.bootstrap_did(run_units, col, group_fe, rng, **options)
        if main_effect is None:
            main_effect = result["b"]  # the first run is the main run
        deviation = result["b"] / main_effect - 1
        out.append(f"{name} (n = {len(run_units)}, merged {sum(unit['treated'] for unit in run_units)}): log {result['b']:+.3f} [{result['lo']:+.3f}, {result['hi']:+.3f}]"
                   f"  i.e. {np.expm1(result['b']):+.1%} ({np.expm1(result['lo']):+.1%} to {np.expm1(result['hi']):+.1%})  deviation from main {deviation:+.0%}")
        # event studies only for the net runs with and without 2014
        if name[0] in "12":
            out.append(_event_line(result))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_checks.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
