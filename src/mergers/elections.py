"""Electoral competition and municipal size, Vorarlberg 2020 and 2025.

For each election year a logistic regression relates two outcomes to the log of eligible
voters: A, the council election offered more than one list, and B, the mayoral election
offered more than one candidate. Bootstrap draws give the uncertainty of the slope and of
the size at which a contested election becomes likely. The 2025 model for outcome A is then
applied to the partitions of the Pareto variants.

The logistic fit carries an L2 penalty of 1e-4 on the slope only as a numerical guard
against separation in bootstrap draws.

Reads data/raw/gv_2020.json, data/raw/gv_2025.json and data/derived/pareto_partitions.csv.
Writes data/derived/elections.txt.
"""

import csv
import json
import sys

import numpy as np
from mergers import paths

N_BOOT = 2000  # bootstrap draws per model
SEED = 12345
ELIGIBLE_VOTER_CLASSES = (0, 750, 1500, 3000, 7500, np.inf)  # size classes by eligible voters

SLOPE_PENALTY = 1e-4  # L2 penalty on the slope, see module docstring
MAX_NEWTON_STEPS = 100
NEWTON_TOLERANCE = 1e-10

# Intramax partitions with these numbers of units are reported, the others are skipped
REPORTED_INTRAMAX_UNITS = (4, 8, 10, 19, 30, 40, 50, 60, 70, 80, 90)

# keys and values of the election result files of apps.vorarlberg.at/wahlen
KEY_RESULTS = "ergebnisse"  # results per municipality
KEY_CODE = "schluessel"  # municipality code
KEY_COUNCIL = "gemeinderatswahl"  # municipal council election
KEY_MAYOR = "buergermeisterwahl"  # mayoral election
KEY_ELECTORATE = "wahlberechtigte"  # eligible voters
KEY_MODE = "wahlart"  # kind of election
MODE_SEVERAL_LISTS = "mehrereListen"  # more than one list
MODE_SEVERAL_CANDIDATES = "mehrereKandidaten"  # more than one candidate

# the two outcomes, by their label in elections.txt (A and B of the module docstring) and their key in load()
OUTCOMES = {"A": "council_contested", "B": "mayor_contested"}


def load(year: int) -> list[dict]:
    """One record per municipality.

    Keys: "gkz" municipality code, "eligible" eligible voters, "council_contested" 1 if the
    council election had more than one list, "mayor_contested" 1 if the mayoral election had
    more than one candidate.
    """
    text = (paths.RAW / f"gv_{year}.json").read_text(encoding="utf-8-sig")
    results = json.loads(text)[KEY_RESULTS]
    records = []
    for result in results:
        council = result[KEY_COUNCIL]
        mayor = result.get(KEY_MAYOR) or {}
        records.append({
            "gkz": result[KEY_CODE],
            "eligible": council[KEY_ELECTORATE],
            "council_contested": int(council[KEY_MODE] == MODE_SEVERAL_LISTS),
            "mayor_contested": int(mayor.get(KEY_MODE) == MODE_SEVERAL_CANDIDATES),
        })
    return records


def fit_logistic(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Intercept and slope of a logistic regression of y on x, fitted by Newton's method."""
    X = np.column_stack([np.ones_like(x), x])  # design matrix with intercept column
    coefficients = np.zeros(2)
    penalty = np.diag([0.0, SLOPE_PENALTY])
    for _ in range(MAX_NEWTON_STEPS):
        probability = 1 / (1 + np.exp(-X @ coefficients))
        gradient = X.T @ (y - probability) - penalty @ coefficients
        weights = probability * (1 - probability)
        hessian = X.T @ (X * weights[:, None]) + penalty
        step = np.linalg.solve(hessian, gradient)
        coefficients += step
        if np.abs(step).max() < NEWTON_TOLERANCE:
            break
    return coefficients


def voters_at_probability(coefficients: np.ndarray, probability: float) -> float:
    """Eligible voters at which the fitted model reaches the given probability."""
    intercept, slope = coefficients
    log_odds = np.log(probability / (1 - probability))
    return float(np.exp((log_odds - intercept) / slope))


def bootstrap(x: np.ndarray, y: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Coefficients refitted on N_BOOT resamples of the municipalities, one row per draw."""
    draws = []
    for _ in range(N_BOOT):
        sample = rng.integers(0, len(y), len(y))
        draws.append(fit_logistic(x[sample], y[sample]))
    return np.array(draws)


def class_counts(rows: list[dict], outcome: str) -> str:
    """Municipalities with the outcome (a key of load()), out of all, per size class."""
    parts = []
    for lower, upper in zip(ELIGIBLE_VOTER_CLASSES, ELIGIBLE_VOTER_CLASSES[1:]):
        outcomes = [row[outcome] for row in rows if lower <= row["eligible"] < upper]
        parts.append(f"{lower:,.0f}-{upper:,.0f}: {sum(outcomes)}/{len(outcomes)}")
    return "; ".join(parts)


def describe_model(rows: list[dict], label: str, outcome: str, coefficients: np.ndarray, draws: np.ndarray) -> list[str]:
    """Report lines for one year and outcome; label is the outcome's name in the report."""
    outcomes = np.array([row[outcome] for row in rows], float)
    slope_low, slope_high = np.percentile(draws[:, 1], [2.5, 97.5])
    if slope_low > 0:
        verdict = "slope > 0"
    elif slope_high < 0:
        verdict = "slope < 0"
    else:
        verdict = "undecided"
    lines = [
        f"  {label}: share {outcomes.mean():.2f}; by eligible voters {class_counts(rows, outcome)}",
        f"     slope {coefficients[1]:+.2f}  95 % [{slope_low:+.2f}, {slope_high:+.2f}]  {verdict}",
    ]
    if coefficients[1] > 0:
        # a threshold size exists only where the probability rises with size
        rising = [draw for draw in draws if draw[1] > 0]
        at_50 = [voters_at_probability(draw, 0.5) for draw in rising]
        at_90 = [voters_at_probability(draw, 0.9) for draw in rising]
        lines.append(
            f"     50 % at {voters_at_probability(coefficients, 0.5):,.0f} eligible voters"
            f" (95 % {np.percentile(at_50, 2.5):,.0f} to {np.percentile(at_50, 97.5):,.0f}),"
            f" 90 % at {voters_at_probability(coefficients, 0.9):,.0f}"
            f" ({np.percentile(at_90, 2.5):,.0f} to {np.percentile(at_90, 97.5):,.0f})"
        )
    return lines


def fit_years(rng: np.random.Generator, lines: list[str]) -> dict:
    """Fit both outcomes for 2025 and 2020, append the report lines, return the coefficients by (year, label)."""
    models = {}
    for year in (2025, 2020):
        rows = load(year)
        log_voters = np.log([row["eligible"] for row in rows])
        lines.append(f"\n{year}: {len(rows)} municipalities")
        for label, outcome in OUTCOMES.items():
            outcomes = np.array([row[outcome] for row in rows], float)
            coefficients = fit_logistic(log_voters, outcomes)
            draws = bootstrap(log_voters, outcomes, rng)
            models[(year, label)] = coefficients
            lines.extend(describe_model(rows, label, outcome, coefficients, draws))
    return models


def predict_partitions(coefficients: np.ndarray, lines: list[str]) -> None:
    """Share of eligible voters without a contested council election in each Pareto variant."""
    rows = {row["gkz"]: row for row in load(2025)}
    total_voters = sum(row["eligible"] for row in rows.values())
    uncontested_voters = sum(row["eligible"] for row in rows.values() if not row["council_contested"])
    lines.append(f"\nStatus quo 2025: {uncontested_voters / total_voters:.1%} of eligible voters live in municipalities without a contested council election (observed)")

    partitions = list(csv.DictReader((paths.DERIVED / "pareto_partitions.csv").open(encoding="utf-8")))
    lines.append("Model 2025, share of eligible voters without a contested election, predicted:")
    variants = [column for column in partitions[0] if column not in ("gkz", "municipality")]
    for variant in variants:
        voters_by_unit = {}
        for partition_row in partitions:
            unit = partition_row[variant]
            voters_by_unit[unit] = voters_by_unit.get(unit, 0) + rows[partition_row["gkz"]]["eligible"]
        unit_voters = np.array(list(voters_by_unit.values()), float)
        intercept, slope = coefficients
        probability = 1 / (1 + np.exp(-(intercept + slope * np.log(unit_voters))))
        if variant.startswith("Intramax") and int(variant.split("=")[1]) not in REPORTED_INTRAMAX_UNITS:
            continue
        uncontested_share = np.sum(unit_voters * (1 - probability)) / unit_voters.sum()
        lines.append(f"  {variant:34} {len(unit_voters):>3} units  {uncontested_share:.1%}")


def main() -> None:
    rng = np.random.default_rng(SEED)
    lines = []
    models = fit_years(rng, lines)
    predict_partitions(models[(2025, "A")], lines)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "elections.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
