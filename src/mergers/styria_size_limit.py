"""Size limit of the combined control group: the factor of the lower variant with other limits.

The combined control group takes municipalities of the other states only below
styria.OTHER_STATES_MAX_INHABITANTS inhabitants in the reference year. This script repeats
part 5 of styria_control.py (elected bodies, weighted, with and without 2014) with that
limit, without it, and with the same limit applied to the Styrian units as well.

Reads the inputs of styria_control.py, savings_2024_low.txt and local_heads.txt.
Writes data/derived/styria_size_limit.txt.
"""

import re
import sys

import numpy as np

from mergers import styria
from mergers import styria_control
from mergers import local_heads
from mergers.source_columns import COL_INHABITANTS
from mergers import paths

LIMIT = styria.OTHER_STATES_MAX_INHABITANTS


def run(limit: float, limit_styria: bool) -> list[str]:
    """Part 5 of styria_control.py for one size limit; returns its lines."""
    styria.OTHER_STATES_MAX_INHABITANTS = limit
    styrian, others = styria_control.units_with_split()
    if limit_styria:
        styrian = [unit for unit in styrian if unit["accounts"][styria.REF][COL_INHABITANTS] < limit]
    rng = np.random.default_rng(styria.SEED)
    lines = [f"Styrian units {len(styrian)} ({sum(unit['treated'] for unit in styrian)} merged), other states {len(others)}"]
    return lines + styria_control._weighted_runs(styrian, styrian + others, rng)


def factor(lines: list[str]) -> float:
    """Factor of the lower variant printed by one run."""
    return float(re.search(rf"{re.escape(styria_control.FACTOR_LINE)}: ([\d.]+)", "\n".join(lines)).group(1))


def cautious_ends(factors: dict) -> list[str]:
    """Cautious end of E24 before and after local heads at the dearest rate, per partition and factor, m EUR."""
    organs_low = {}
    for line in (paths.DERIVED / "savings_2024_low.txt").read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] in local_heads.CUTS:
            organs_low[cells[0]] = float(cells[1].split(" to ")[0])
    absorbed = {}
    for line in (paths.DERIVED / "local_heads.txt").read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] in local_heads.CUTS and len(cells) == 6:
            absorbed[cells[0]] = float(cells[3].split(" / ")[-1])
    lines = ["Cautious end of E24 with each factor, m EUR: before local heads / after local heads at the dearest rate",
             "Partition | " + " | ".join(factors)]
    for cut in local_heads.CUTS:
        cells = [f"{organs_low[cut] * value:.2f} / {organs_low[cut] * value - absorbed[cut]:.2f}" for value in factors.values()]
        lines.append(f"  {cut} | " + " | ".join(cells))
    return lines


def main() -> None:
    out = ["Size limit of the combined control group (styria_size_limit.py)", ""]
    factors = {}
    for label, limit, limit_styria in ((f"other states below {LIMIT:,} inhabitants in {styria.REF} (main run)", LIMIT, False),
                                       ("other states without size limit", float("inf"), False),
                                       (f"other states and Styrian units below {LIMIT:,}", LIMIT, True)):
        lines = run(limit, limit_styria)
        factors[f"factor {factor(lines):.3f}"] = factor(lines)
        out += [label] + lines
    styria.OTHER_STATES_MAX_INHABITANTS = LIMIT
    out += cautious_ends(factors)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_size_limit.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
