"""Cost of elected bodies as a function of population, the curve every saving on elected bodies uses.

Main form: log cost on log population, a straight line in logs that may bend at 1,000, 2,000
and 5,000 inhabitants (piecewise log-log). The bends sit where the pay rules for mayors and the
number of council seats change step. Variant: one straight line in logs (log-log).

Uncertainty of the curve comes from a bootstrap over municipalities: the municipalities are
drawn with replacement, the curve is fitted again and the saving recomputed, DRAWS times.

A curve fitted in logs predicts the typical (geometric mean) cost, which lies below the mean
cost. The smearing factor of Duan (1983), the mean of exp(residual), lifts the prediction
back to the mean; it is reported as a variant.
"""

from collections.abc import Callable

import numpy as np

KNOTS = (1000, 2000, 5000)  # inhabitants at which the piecewise curve may bend
DRAWS = 2000  # bootstrap draws
SEED = 7919  # fixed so that every run gives the same draws
LOWER_PERCENTILE = 5
UPPER_PERCENTILE = 95

Curve = Callable[[float], float]


def design(inhabitants: np.ndarray, knots: tuple = KNOTS) -> np.ndarray:
    """Columns: constant, log population, and one hinge max(0, log n - log knot) per knot."""
    log_n = np.log(np.atleast_1d(np.asarray(inhabitants, dtype=float)))
    hinges = [np.maximum(0.0, log_n - np.log(knot)) for knot in knots]
    return np.column_stack([np.ones_like(log_n), log_n, *hinges])


def fit(inhabitants: np.ndarray, cost: np.ndarray, knots: tuple = KNOTS, smearing: bool = False) -> Curve:
    """Least squares fit of log cost; knots=() gives the plain log-log line. Cost must be positive."""
    X = design(inhabitants, knots)
    coefficients, *_ = np.linalg.lstsq(X, np.log(cost), rcond=None)
    factor = float(np.mean(np.exp(np.log(cost) - X @ coefficients))) if smearing else 1.0

    def curve(n: float) -> float:
        return factor * float(np.exp(design(n, knots) @ coefficients)[0])

    return curve


def elasticity(inhabitants: np.ndarray, cost: np.ndarray) -> float:
    """Slope of the plain log-log line: cost rises by this many per cent per per cent of population."""
    coefficients, *_ = np.linalg.lstsq(design(inhabitants, ()), np.log(cost), rcond=None)
    return float(coefficients[1])


def segment_slopes(inhabitants: np.ndarray, cost: np.ndarray, knots: tuple = KNOTS) -> list[float]:
    """Slope of the piecewise curve in each segment, from the smallest to the largest municipalities."""
    coefficients, *_ = np.linalg.lstsq(design(inhabitants, knots), np.log(cost), rcond=None)
    return list(np.cumsum(coefficients[1:]))


def unit_saving(curve: Curve, member_inhabitants: list[float]) -> float:
    """Predicted cost of the members apart minus the predicted cost of the merged unit."""
    return sum(curve(n) for n in member_inhabitants) - curve(sum(member_inhabitants))


def partition_saving(curve: Curve, units: list[list[float]]) -> float:
    """Saving summed over the units of one partition; units are lists of member populations."""
    return sum(unit_saving(curve, members) for members in units if len(members) > 1)


def bootstrap_savings(inhabitants: np.ndarray, cost: np.ndarray, partitions: dict[str, list[list[float]]],
                      knots: tuple = KNOTS) -> dict[str, np.ndarray]:
    """Partition -> array of DRAWS savings, each with the curve fitted on one bootstrap sample."""
    rng = np.random.default_rng(SEED)
    count = len(inhabitants)
    draws = {name: np.empty(DRAWS) for name in partitions}
    for draw in range(DRAWS):
        sample = rng.integers(0, count, count)
        curve = fit(inhabitants[sample], cost[sample], knots)
        for name, units in partitions.items():
            draws[name][draw] = partition_saving(curve, units)
    return draws


def interval(values: np.ndarray) -> tuple[float, float]:
    return (float(np.percentile(values, LOWER_PERCENTILE)), float(np.percentile(values, UPPER_PERCENTILE)))
