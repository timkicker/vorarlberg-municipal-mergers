"""Scale factor with effect and cross-section prediction weighted alike.

Reads data/derived/cost_curve_net.csv, data/derived/styria.txt, data/derived/styria_clean_controls.txt
and the inputs of styria_clean_controls.py.
Writes data/derived/scale_weighted.txt.
"""

import pathlib
import re
import sys

import numpy as np

from mergers import styria_clean_controls
from mergers import paths


def effect_after(path: pathlib.Path, head: str) -> float:
    """Log effect on the first "Effect log" line after the line starting with head."""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(index for index, line in enumerate(lines) if line.strip().startswith(head))
    effect_line = next(line for line in lines[start:] if "Effect log" in line)
    return float(re.search(r"Effect log ([-+][\d.]+)", effect_line).group(1))


def curve_prediction() -> float:
    """Unweighted cost-curve prediction for the merged units as printed by styria.py."""
    text = (paths.DERIVED / "styria.txt").read_text(encoding="utf-8")
    return float(re.search(r"Cost curve prediction for the treated units: log ([-+][\d.]+)", text).group(1))


def predictions(units: list) -> tuple[np.ndarray, np.ndarray]:
    """Predicted change of log net cost per inhabitant for each merged unit, and its population in 2014."""
    curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)

    def log_cost(population):
        return np.interp(np.log(population), np.log(curve[:, 0]), np.log(curve[:, 1]))

    predicted, weights = [], []
    for unit in units:
        if unit["treated"]:
            populations = np.array([inhabitants for _, inhabitants in unit["predecessors"]], float)
            # cost per inhabitant of the predecessors, weighted by population
            before = np.log(np.sum(populations * np.exp(log_cost(populations))) / populations.sum())
            predicted.append(log_cost(populations.sum()) - before)
            weights.append(populations.sum())
    return np.array(predicted), np.array(weights)


def main() -> None:
    main_effect = effect_after(paths.DERIVED / "styria_clean_controls.txt", "Main cleaned")
    weighted_effect = effect_after(paths.DERIVED / "styria.txt", "Main weighted")
    units, _, _ = styria_clean_controls.panel_units()
    predicted, weights = predictions(units)
    unweighted_prediction = predicted.mean()
    weighted_prediction = np.average(predicted, weights=weights)
    out = [
        "Scale factor with numerator and denominator weighted alike (scale_weighted.py)",
        f"merged units {len(predicted)}, population 2014 {weights.sum():,.0f}",
        f"prediction of the cost curve unweighted: log {unweighted_prediction:+.4f} (styria.py: {curve_prediction():+.3f})",
        f"prediction of the cost curve weighted by population 2014: log {weighted_prediction:+.4f}",
        "",
        f"factor unweighted, cleaned main run: {main_effect:+.4f} / {unweighted_prediction:+.3f} = {main_effect / unweighted_prediction:.3f}",
        f"factor weighted (effect not cleaned, weighted): {weighted_effect:+.3f} / {weighted_prediction:+.3f} = {weighted_effect / weighted_prediction:.3f}",
        f"for comparison, weighted effect over unweighted prediction: {weighted_effect:+.3f} / {unweighted_prediction:+.3f} = {weighted_effect / unweighted_prediction:.2f}",
    ]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "scale_weighted.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
