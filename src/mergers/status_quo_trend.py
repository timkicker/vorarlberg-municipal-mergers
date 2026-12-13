"""Status quo with the population forecast to 2050: size disadvantage and base grant without any merger.

Reads data/derived/administration_2016_2019.csv, data/derived/cost_curve_net.csv, the
regional divisions through regions.load_commuter_matrix and the forecast through pop2050.forecast.
Writes data/derived/status_quo_trend.txt.
"""

import csv
import sys

import numpy as np

from mergers import pareto
from mergers import pop2050
from mergers import regions
from mergers import state_grants
from mergers import paths

LIMITS = (1000, 2000, 3000)  # population limits counted in section 1


def main() -> None:
    rows, _, _ = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    with (paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8") as file:
        administration = {row["gkz"]: row for row in csv.DictReader(file)}
    population = np.array([float(administration[code]["population"]) for code in codes])
    cost = np.array([float(administration[code]["net"]) for code in codes])
    # first two columns: population, cost per inhabitant relative to a municipality of 1,000
    curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)

    def log_curve(inhabitants):
        """Log of the curve, interpolated on log population."""
        return np.interp(np.log(inhabitants), np.log(curve[:, 0]), np.log(curve[:, 1]))

    def per_head(inhabitants):
        """Each municipality keeps its own cost level and moves along the curve to the new size."""
        return cost / population * np.exp(log_curve(inhabitants) - log_curve(population))

    forecast = pop2050.forecast()
    population_2026 = np.array([forecast[(code, 2026)][0] for code in codes])
    population_2050 = np.array([forecast[(code, 2050)][0] for code in codes])

    lines = ["Status quo with trend to 2050 (status_quo_trend.py)", ""]
    lines.append("1. municipalities below a limit | 2026 | 2050")
    for limit in LIMITS:
        lines.append(f"  below {limit:,} | {np.sum(population_2026 < limit)} | {np.sum(population_2050 < limit)}")
    cost_2026 = np.sum(per_head(population_2026) * population_2026) * pareto.SCALE_MAIN
    cost_2050 = np.sum(per_head(population_2050) * population_2050) * pareto.SCALE_MAIN
    # 2050 population at the 2026 cost per inhabitant, so the difference is the size effect alone
    cost_2050_flat = np.sum(per_head(population_2026) * population_2050) * pareto.SCALE_MAIN
    lines.append("")
    lines.append("2. net cost of core administration in the status quo, m EUR a year (curve, scaled)")
    lines.append(f"  2026 {cost_2026 / 1e6:.2f}, 2050 along the curve {cost_2050 / 1e6:.2f}, 2050 with cost per inhabitant of 2026 {cost_2050_flat / 1e6:.2f}")
    lines.append(f"  size disadvantage 2050 (difference) {(cost_2050 - cost_2050_flat) / 1e6:+.2f}")
    shrinking = population_2050 < population_2026
    per_head_change = per_head(population_2050) - per_head(population_2026)
    from_shrinking = np.sum(per_head_change[shrinking] * population_2050[shrinking]) * pareto.SCALE_MAIN
    lines.append(f"  of this from shrinking municipalities ({shrinking.sum()}) {from_shrinking / 1e6:+.2f}")
    grant_2026 = sum(state_grants.base_amount(inhabitants) for inhabitants in population_2026)
    grant_2050 = sum(state_grants.base_amount(inhabitants) for inhabitants in population_2050)
    lines.append("")
    lines.append(f"3. base grant of the state guideline in the status quo: 2026 {grant_2026 / 1e6:.1f}, 2050 {grant_2050 / 1e6:.1f} m EUR")
    lines.append("")
    lines.append("4. saving E 2050 of the threshold rules: see population_2050.txt, section 3")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "status_quo_trend.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
