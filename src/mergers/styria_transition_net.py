"""Transition costs net of extraordinary revenue: the event study of styria_transition.py
for extraordinary revenue and the extraordinary balance.

Reads the inputs of styria_outcomes.py.
Writes data/derived/styria_transition_net.txt.
"""

import sys

import numpy as np

from mergers import prices
from mergers import styria
from mergers import styria_outcomes
from mergers import styria_transition  # importing it sets styria.YEARS to 2010-2019
from mergers.source_columns import COL_EXTRAORDINARY_REVENUE, COL_EXTRAORDINARY_SPENDING
from mergers import paths

# the units of styria_outcomes also carry the extraordinary revenue
styria_outcomes.FIELDS = styria_outcomes.FIELDS + (COL_EXTRAORDINARY_REVENUE,)


def _spending(account: dict) -> float:
    return account[COL_EXTRAORDINARY_SPENDING]


def _revenue(account: dict) -> float:
    return account[COL_EXTRAORDINARY_REVENUE]


def _balance(account: dict) -> float:
    return account[COL_EXTRAORDINARY_SPENDING] - account[COL_EXTRAORDINARY_REVENUE]


DEFLATED_HEADING = "extraordinary balance spending minus revenue per inhabitant, EUR of 2024, each year with the consumer price index"
WEIGHTED_HEADING = "weighted by population 2014: extraordinary balance per inhabitant in prices of 2024"
OUTCOMES = (
    ("extraordinary spending per inhabitant, EUR (as styria_transition)", _spending),
    ("extraordinary revenue per inhabitant, EUR", _revenue),
    ("extraordinary balance spending minus revenue per inhabitant, EUR", _balance),
)


def main() -> None:
    styrian, others = styria_outcomes.units()
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    rng = np.random.default_rng(styria.SEED)
    lines = [f"Event study Styria 2010-2019, extraordinary budget net, reference year {styria_transition.BASE} (styria_transition_net.py)",
             f"Styria {len(styrian)} units ({sum(unit['treated'] for unit in styrian)} merged), other states {len(others)}"]
    for name, fn in OUTCOMES:
        lines.append(f"\n{name}")
        for label, run_units, group_fe in ((styria_outcomes.STYRIAN_CONTROL, styrian, False), (styria_outcomes.COMBINED_CONTROL, all_units, True)):
            n_units, rows = styria_transition.event(run_units, fn, False, group_fe, rng)
            lines.append(f"  {label} (n {n_units})")
            for year, effect, low, high in rows:
                lines.append(f"    {year}: {effect:+.1f}  95 % [{low:+.1f}, {high:+.1f}]")
    factors = prices.to_price_year(styria.YEARS)
    lines.append(f"\n{DEFLATED_HEADING}")
    for label, run_units, group_fe in ((styria_outcomes.STYRIAN_CONTROL, styrian, False), (styria_outcomes.COMBINED_CONTROL, all_units, True)):
        n_units, rows = styria_transition.event(run_units, _balance, False, group_fe, rng, factors)
        lines.append(f"  {label} (n {n_units})")
        for year, effect, low, high in rows:
            lines.append(f"    {year}: {effect:+.1f}  95 % [{low:+.1f}, {high:+.1f}]")
    # a sum over all inhabitants needs each unit weighted by its population
    lines.append(f"\n{WEIGHTED_HEADING}")
    n_units, rows = styria_transition.event(styrian, _balance, False, False, rng, factors, weighted=True)
    lines.append(f"  {styria_outcomes.STYRIAN_CONTROL} (n {n_units})")
    lines.append("    2014-16 minus 2017-19: {1:+.1f}  95 % [{2:+.1f}, {3:+.1f}]".format(*rows[-1]))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_transition_net.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
