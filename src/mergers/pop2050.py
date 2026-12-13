"""Population 2050 as a switch for the threshold rules.

Uses the state's population forecast for every municipality: growth by size, the share
aged 65 and over by number of eligible voters, and the threshold rules run on the
population of 2050 instead of today's. The Rand index is the adjusted Rand index from
regions.adjusted_rand_index.

Reads data/raw/vbg_projection.csv, vbg_regional_divisions.csv and gv_2025.json, and from
data/derived administration_2016_2019.csv, cost_curve_net.csv and the inputs of regions.load_commuter_matrix.
Writes data/derived/population_2050.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import elections
from mergers import pareto
from mergers import regions
from mergers import paths

# Columns and values of vbg_projection.csv, the population forecast for the Vorarlberg municipalities
COL_POPULATION = "bevoelkerung"  # population
COL_FORECAST_YEAR = "prognosejahr"  # forecast year
COL_AGE_GROUP = "altersgruppe"  # age group
AGE_65_79 = "65 bis inkl. 79 Jahre"  # age group 65 to 79
AGE_80_PLUS = "über 80 Jahre"  # age group 80 and over
OLD = {AGE_65_79, AGE_80_PLUS}

BASE_YEAR = 2026  # first year of the forecast
TARGET_YEAR = 2050
N_BOOT = 2000  # bootstrap draws for the growth slope
# lower and upper bounds of the size bands in part 1, inhabitants
SIZE_BAND_LOWER = (0, 1000, 2000, 3500, 5000, 10000)
SIZE_BAND_UPPER = (1000, 2000, 3500, 5000, 10000, np.inf)
LIMITS = (2000, 3500, 5000)  # thresholds in inhabitants
ELECTION_YEAR = 2025


def forecast() -> dict:
    """(gkz, year) -> (total, 65+)."""
    totals = collections.defaultdict(lambda: [0.0, 0.0])
    for row in csv.DictReader((paths.RAW / "vbg_projection.csv").open(encoding="utf-8"), delimiter=";"):
        # the file writes decimal commas
        value = float(row[COL_POPULATION].replace(",", "."))
        key = (row["gkz"], int(row[COL_FORECAST_YEAR]))
        totals[key][0] += value
        totals[key][1] += value * (row[COL_AGE_GROUP] in OLD)
    return totals


def growth_lines(p26: np.ndarray, p50: np.ndarray) -> list[str]:
    """Part 1: growth against log population, with a bootstrap interval for the slope."""
    growth = p50 / p26 - 1
    log_pop = np.log(p26)

    def slope(sample) -> float:
        return np.polyfit(log_pop[sample], growth[sample], 1)[0]

    rng = np.random.default_rng(pareto.SEED)
    boot_slopes = [slope(rng.integers(0, len(log_pop), len(log_pop))) for _ in range(N_BOOT)]
    lines = [
        f"\n1. growth 2026-2050 on log population 2026: slope {slope(np.arange(len(log_pop))):+.4f} per log unit,"
        f" 95 % [{np.percentile(boot_slopes, 2.5):+.4f}, {np.percentile(boot_slopes, 97.5):+.4f}]"
    ]
    for lower, upper in zip(SIZE_BAND_LOWER, SIZE_BAND_UPPER):
        band = (p26 >= lower) & (p26 < upper)
        weighted = p50[band].sum() / p26[band].sum() - 1
        lines.append(
            f"   {lower:>6,}-{upper:<7,.0f} {band.sum():>3} municipalities, growth weighted {weighted:+.1%},"
            f" median {np.median(growth[band]):+.1%}, shrinking {np.sum(growth[band] < 0)}"
        )
    return lines


def ageing_lines(codes: list[str], p26: np.ndarray, p50: np.ndarray, old26: np.ndarray, old50: np.ndarray) -> list[str]:
    """Part 2: share aged 65 and over in the size classes of elections.py."""
    election = {row["gkz"]: row for row in elections.load(ELECTION_YEAR)}
    voters = np.array([float(election[code]["eligible"]) for code in codes])
    lines = ["\n2. share aged 65 and over, by eligible voters 2025 (weighted by population):"]
    for lower, upper in zip(elections.ELIGIBLE_VOTER_CLASSES, elections.ELIGIBLE_VOTER_CLASSES[1:]):
        band = (voters >= lower) & (voters < upper)
        share26 = np.sum(old26[band] * p26[band]) / p26[band].sum()
        share50 = np.sum(old50[band] * p50[band]) / p50[band].sum()
        lines.append(f"   {lower:>6,.0f}-{upper:<7,.0f} {band.sum():>3} municipalities  2026 {share26:.1%}  2050 {share50:.1%}")
    lines.append(f"   total  2026 {np.sum(old26 * p26) / p26.sum():.1%}  2050 {np.sum(old50 * p50) / p50.sum():.1%}")
    return lines


def saving(labels, population: np.ndarray, cost: np.ndarray, pop: np.ndarray, curve: np.ndarray) -> float:
    """Saving on the cost curve, scaled as in pareto.py, for the given population."""

    def log_cost(people):
        # held constant outside the range of the curve
        return np.interp(np.log(people), np.log(curve[:, 0]), np.log(curve[:, 1]))

    labels = np.asarray(labels)
    unit_cost = cost / pop * population  # cost per head of 2016-19 applied to the new population
    total = 0.0
    for unit in np.unique(labels):
        members = np.where(labels == unit)[0]
        if len(members) > 1:
            total += np.sum(unit_cost[members] * (1 - np.exp(log_cost(population[members].sum()) - log_cost(population[members]))))
    return total * pareto.SCALE_MAIN


def unit_sets(labels: list) -> set:
    """The units of a partition as sets of row indices."""
    return {frozenset(position for position, label in enumerate(labels) if label == unit) for unit in set(labels)}


def main() -> None:
    rows, t, adj = regions.load_commuter_matrix()
    codes = [row["gkz"] for row in rows]
    administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
    pop = np.array([float(administration[code]["population"]) for code in codes])
    cost = np.array([float(administration[code]["net"]) for code in codes])
    curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)
    projection = forecast()
    p26 = np.array([projection[(code, BASE_YEAR)][0] for code in codes])
    p50 = np.array([projection[(code, TARGET_YEAR)][0] for code in codes])
    old26 = np.array([projection[(code, BASE_YEAR)][1] for code in codes]) / p26
    old50 = np.array([projection[(code, TARGET_YEAR)][1] for code in codes]) / p50
    lines = [f"forecast: {len(codes)} municipalities, total 2026 {p26.sum():,.0f}, 2050 {p50.sum():,.0f}"]
    lines.extend(growth_lines(p26, p50))
    lines.extend(ageing_lines(codes, p26, p50, old26, old50))

    lines.append("\n3. threshold rules | k old | k 2050 | adjusted Rand index old against 2050 | same units | E old | E 2050 (m EUR)")
    for limit in LIMITS:
        today = pareto.threshold_rule(t, adj, pop, limit)
        future = pareto.threshold_rule(t, adj, p50, limit)
        units_today = unit_sets(today)
        units_future = unit_sets(future)
        saving_today = saving(today, pop, cost, pop, curve)
        saving_future = saving(future, p50, cost, pop, curve)
        lines.append(
            f"   Threshold {limit}: {len(units_today)} | {len(units_future)} | {regions.adjusted_rand_index(today, future):.3f}"
            f" | {len(units_today & units_future)} | {saving_today / 1e6:.2f} | {saving_future / 1e6:.2f}"
        )
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "population_2050.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
