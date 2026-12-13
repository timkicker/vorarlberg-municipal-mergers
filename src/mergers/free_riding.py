"""Law of 1/n before the Styrian mergers of 2015: do smaller partners spend and borrow more in the last years?

A predecessor's freeride is one minus its share of the inhabitants of its 2015 unit in 2013:
the smaller the partner, the less of its own spending it bears after the merger. The outcomes
are the change per inhabitant in 2013 and 2014 against a base period. Model A takes the slope
on freeride within merged units, model B compares merged with unmerged municipalities and adds
freeride. Confidence intervals come from a bootstrap over units.

Reads data/raw/gemhh_at_2000_2019.csv and the mapping of styria.predecessor_mapping_2014.
Writes data/derived/free_riding.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import styria
from mergers.source_columns import COL_DEBT, COL_EXTRAORDINARY_SPENDING, COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_ORDINARY_SPENDING, COL_STATAT_YEAR
from mergers import paths

COLS = {"extraordinary spending": COL_EXTRAORDINARY_SPENDING, "debt": COL_DEBT, "ordinary spending": COL_ORDINARY_SPENDING}
# base years per outcome, the change is measured against their mean
BASE = {COL_EXTRAORDINARY_SPENDING: (2010, 2011, 2012), COL_DEBT: (2012,), COL_ORDINARY_SPENDING: (2010, 2011, 2012)}
FIRST_YEAR = 2010
LAST_YEAR = 2014  # last year before the mergers of 2015
SIZE_YEAR = 2013  # year of the inhabitants that set the freeride
STYRIA_PREFIX = "6"  # municipality codes of Styria start with 6
STATAT_YEAR_PREFIX = "A10-"


def read() -> dict:
    """municipality code -> year -> outcome columns and inhabitants, Styria 2010 to 2014."""
    accounts = collections.defaultdict(dict)
    columns = list(COLS.values()) + [COL_INHABITANTS]
    with (paths.RAW / "gemhh_at_2000_2019.csv").open(encoding="utf-8") as file:
        for row in csv.DictReader(file, delimiter=";"):
            year = int(row[COL_STATAT_YEAR].removeprefix(STATAT_YEAR_PREFIX))
            municipality_code = row[COL_MUNICIPALITY_CODE]
            if municipality_code.startswith(STYRIA_PREFIX) and FIRST_YEAR <= year <= LAST_YEAR:
                # empty cells count as zero
                accounts[municipality_code][year] = {column: float(row[column] or 0) for column in columns}
    return accounts


def has_all_years(accounts: dict, municipality_code: str) -> bool:
    if municipality_code not in accounts:
        return False
    return all(year in accounts[municipality_code] for year in range(FIRST_YEAR, LAST_YEAR + 1))


def sample() -> list[dict]:
    """Styrian predecessors without Graz and split municipalities, with complete years."""
    unit_of, _ = styria.predecessor_mapping_2014()
    accounts = read()
    rows = []
    for municipality_code, (unit, share) in unit_of.items():
        if municipality_code == styria.GRAZ or share < styria.SPLIT_SHARE:
            continue
        if not has_all_years(accounts, municipality_code):
            continue
        rows.append({"code": municipality_code, "unit": unit, "accounts": accounts[municipality_code]})
    unit_inhabitants = collections.defaultdict(float)
    members_per_unit = collections.Counter(row["unit"] for row in rows)
    for row in rows:
        unit_inhabitants[row["unit"]] += row["accounts"][SIZE_YEAR][COL_INHABITANTS]
    for row in rows:
        row["merged"] = members_per_unit[row["unit"]] > 1
        if row["merged"]:
            row["freeride"] = 1 - row["accounts"][SIZE_YEAR][COL_INHABITANTS] / unit_inhabitants[row["unit"]]
        else:
            row["freeride"] = 0.0
    return rows


def change(row: dict, column: str, year: int) -> float:
    """Outcome per inhabitant in the year minus its mean over the base years."""
    def per_inhabitant(at_year: int) -> float:
        return row["accounts"][at_year][column] / row["accounts"][at_year][COL_INHABITANTS]

    return per_inhabitant(year) - np.mean([per_inhabitant(base_year) for base_year in BASE[column]])


def fit_within_unit(rows: list[dict], outcomes: list[float]) -> float:
    """Model A: within-unit slope of the outcome on freeride (unit fixed effects)."""
    by_unit = collections.defaultdict(list)
    for row, outcome in zip(rows, outcomes):
        by_unit[row["unit"]].append((row["freeride"], outcome))
    freeride_demeaned = []
    outcome_demeaned = []
    for pairs in by_unit.values():
        freerides = np.array([freeride for freeride, _ in pairs])
        unit_outcomes = np.array([outcome for _, outcome in pairs])
        freeride_demeaned.extend(freerides - freerides.mean())
        outcome_demeaned.extend(unit_outcomes - unit_outcomes.mean())
    freeride_demeaned = np.array(freeride_demeaned)
    outcome_demeaned = np.array(outcome_demeaned)
    return float((freeride_demeaned @ outcome_demeaned) / (freeride_demeaned @ freeride_demeaned))


def fit_merged_and_freeride(rows: list[dict], outcomes: list[float]) -> tuple[float, float]:
    """Model B: least squares of the outcome on merged and freeride, returns both slopes."""
    X = np.column_stack([  # design matrix with intercept column
        np.ones(len(rows)),
        [float(row["merged"]) for row in rows],
        [row["freeride"] for row in rows],
    ])
    coefficients, *_ = np.linalg.lstsq(X, np.array(outcomes), rcond=None)
    return coefficients[1], coefficients[2]


def model_a_draw(rows: list[dict], outcomes: list[float]) -> list[float]:
    return [fit_within_unit(rows, outcomes)]


def model_b_draw(rows: list[dict], outcomes: list[float]) -> list[float]:
    return list(fit_merged_and_freeride(rows, outcomes))


def boot(rows: list[dict], outcomes: list[float], fit, n_out: int) -> np.ndarray:
    """2.5th and 97.5th percentile of fit over styria.N_BOOT resamples of whole units.

    A unit drawn more than once enters as separate units, so the fixed effects stay apart."""
    units = sorted({row["unit"] for row in rows})
    row_indices = collections.defaultdict(list)
    for index, row in enumerate(rows):
        row_indices[row["unit"]].append(index)
    rng = np.random.default_rng(styria.SEED)
    draws = []
    for _ in range(styria.N_BOOT):
        picked = rng.choice(len(units), len(units))
        drawn_outcomes = []
        drawn_rows = []
        for draw_number, unit_index in enumerate(picked):
            unit = units[unit_index]
            for index in row_indices[unit]:
                drawn_outcomes.append(outcomes[index])
                drawn_rows.append(dict(rows[index], unit=f"{unit}#{draw_number}"))
        draws.append(fit(drawn_rows, drawn_outcomes))
    draws = np.array(draws).reshape(styria.N_BOOT, n_out)
    return np.percentile(draws, [2.5, 97.5], axis=0)


def outcome_line(name: str, column: str, year: int, rows: list[dict], merged: list[dict], median_freeride: float) -> str:
    outcomes_merged = [change(row, column, year) for row in merged]
    outcomes_all = [change(row, column, year) for row in rows]
    slope_a = fit_within_unit(merged, outcomes_merged)
    interval_a = boot(merged, outcomes_merged, model_a_draw, 1)
    slope_merged, slope_freeride = fit_merged_and_freeride(rows, outcomes_all)
    interval_b = boot(rows, outcomes_all, model_b_draw, 2)
    return (f"  {name} | {year} | {slope_a:+.0f} [{interval_a[0, 0]:+.0f}, {interval_a[1, 0]:+.0f}] | {slope_a * median_freeride:+.0f}"
            f" | {slope_merged:+.0f} [{interval_b[0, 0]:+.0f}, {interval_b[1, 0]:+.0f}]"
            f" | {slope_freeride:+.0f} [{interval_b[0, 1]:+.0f}, {interval_b[1, 1]:+.0f}]")


def main() -> None:
    rows = sample()
    merged = [row for row in rows if row["merged"]]
    freerides = [row["freeride"] for row in merged]
    median_freeride = float(np.median(freerides))
    merged_units = len({row["unit"] for row in merged})
    lines = ["Law of 1/n before the Styrian mergers (free_riding.py)", ""]
    lines.append(f"municipalities {len(rows)}, of which predecessors of merged units {len(merged)} in {merged_units} units")
    lines.append(f"freeride among the predecessors: median {median_freeride:.2f}, 10th to 90th percentile {np.percentile(freerides, 10):.2f} to {np.percentile(freerides, 90):.2f}")
    lines.append("")
    lines.append("outcome | year | A: freeride within the unit, EUR per inhabitant [95 %] | A at the median | B: merged [95 %] | B: freeride [95 %]")
    for name, column in COLS.items():
        for year in (2014, 2013):
            lines.append(outcome_line(name, column, year, rows, merged, median_freeride))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "free_riding.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
