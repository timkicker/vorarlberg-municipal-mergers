"""Measured Styrian saving in core administration in euros, next to the state's 2011 estimate.

Reads data/derived/styria_clean_controls.txt and the inputs of styria_clean_controls.py.
Writes data/derived/styria_euros.txt.
"""

import math
import re
import sys

from mergers import styria
from mergers import styria_clean_controls
from mergers import paths

ESTIMATE = 40.0  # the state's 2011 estimate of the saving, m euros a year
PREMIUM = 200_000  # federal merger premium per municipality that ceased to exist, euros (FAG 2008, explanatory notes)
HEADINGS = (("cleaned main run", "Main cleaned:"), ("combined control group", "Combined control group"),
            ("cleaned main run, weighted by population", "Weighted main cleaned:"),
            ("combined control group, weighted by population", "Weighted combined control group cleaned:"))


def runs() -> list[tuple[str, float, float, float]]:
    """Effect and 95 % bounds of two runs, read from styria_clean_controls.txt."""
    text = (paths.DERIVED / "styria_clean_controls.txt").read_text()
    out = []
    for name, heading in HEADINGS:
        block = text.split(heading)[1]
        match = re.search(r"Effect log ([-+][\d.]+)  95 % \[([-+][\d.]+), ([-+][\d.]+)\]", block)
        out.append((name, *(float(value) for value in match.groups())))
    return out


def main() -> None:
    clean, _, _ = styria_clean_controls.clean_units()
    merged = [unit for unit in clean if unit["treated"]]
    # mean yearly net core cost of the merged units after the reform, m euros
    cost = sum(unit["core"][year].net for unit in merged for year in styria.POST) / len(styria.POST) / 1e6

    inhabitants = sum(unit["core"][styria.REF].population for unit in merged)
    former = len({code for unit in merged for code, _ in unit["predecessors"]})
    ceased = former - len(merged)

    def saving(log_effect):
        """Cost without the merger minus the measured cost, for a log effect."""
        return cost * (math.exp(-log_effect) - 1)

    out = ["Measured Styrian saving in core administration in m euros (styria_euros.py)",
           f"Units {len(clean)}, merged {len(merged)} with {inhabitants:,.0f} inhabitants in {styria.REF}; net core administration costs of the merged units, mean 2016-2019: {cost:.1f} m euros a year", "",
           f"Federal merger premium: {former} former municipalities in the merged units, {ceased} ceased, x {PREMIUM:,} = {ceased * PREMIUM / 1e6:.1f} m euros, {ceased * PREMIUM / inhabitants:.0f} EUR per inhabitant", "",
           "Run | b | saving m euros a year [from the bounds of the 95 % interval] | EUR per inhabitant | share of 40 m",
           "A sum over all inhabitants needs the weighted runs; the unweighted ones count every unit once."]
    for name, effect, low, high in runs():
        out.append(f"  {name} | {effect:+.3f} | {saving(effect):.1f} [{saving(high):.1f}, {saving(low):.1f}] | {saving(effect) * 1e6 / inhabitants:.1f} | {saving(effect) / ESTIMATE:.0%}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_euros.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
