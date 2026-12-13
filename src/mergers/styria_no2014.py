"""Ordinary spending, revenue and elected bodies without 2014 and against the other states alone.

Reads the inputs of styria_control.py and styria_clean_controls.py.
Writes data/derived/styria_no2014.txt.
"""

import sys

import numpy as np

from mergers import styria
from mergers import styria_clean_controls
from mergers import styria_control
from mergers import styria_outcomes
from mergers.source_columns import COL_ORDINARY_REVENUE, COL_ORDINARY_SPENDING
from mergers import paths


def setup() -> tuple[list, list]:
    """The units of styria_control.units_with_split, which styria_control.main also uses."""
    return styria_control.units_with_split()


def _ordinary_spending(account: dict) -> float:
    return account[COL_ORDINARY_SPENDING]


def _ordinary_revenue(account: dict) -> float:
    return account[COL_ORDINARY_REVENUE]


def _elected_bodies(account: dict) -> float:
    return account["u000"]


def main() -> None:
    styrian, others = setup()
    _, _, found = styria_clean_controls.clean_units()
    clean = [unit for unit in styrian if unit["id"] not in found]
    merged = [unit for unit in styrian if unit["treated"]]
    without_2014 = tuple(year for year in styria.YEARS if year != 2014)
    controls = [("Styrian control", styrian, False), ("combined control group, year x size tercile", styrian + others, True),
                ("other states alone, year x size tercile", merged + others, True)]
    targets = [("ordinary spending per inhabitant, log", _ordinary_spending, True),
               ("ordinary revenue per inhabitant, log", _ordinary_revenue, True),
               ("subsection 000 net per inhabitant, EUR", _elected_bodies, False)]
    periods = (("with 2014", styria.YEARS), ("without 2014", without_2014))
    rng = np.random.default_rng(styria.SEED)
    lines = ["Without 2014 and against the other states alone (styria_no2014.py)",
             f"Styria {len(styrian)} units ({len(merged)} merged), other states {len(others)}, cleaned {len(clean)}", ""]
    for label, fn, log in targets:
        lines.append(label)
        for name, run_units, group_fe in controls:
            for tag, years in periods:
                result = styria_outcomes.estimate(run_units, styria_outcomes.per_capita_values(run_units, fn, log, False), years, set(styria.POST), group_fe, rng)
                lines.append(f"  {name}, {tag}: {styria_control.fmt(result, log)}")
        lines.append("")
    lines.append("ordinary spending, cleaned panel, Styrian control")
    for tag, years in periods:
        result = styria_outcomes.estimate(clean, styria_outcomes.per_capita_values(clean, _ordinary_spending, True, False), years, set(styria.POST), False, rng)
        lines.append(f"  {tag}: {styria_control.fmt(result, True)}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_no2014.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
