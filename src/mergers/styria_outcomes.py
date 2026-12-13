"""Other outcomes of the Styrian mergers, from GemHH.

Uses the unit set of the cost backtest (styria.py) and estimates the effect of a
merger on spending, the ordinary result, debt and municipal levies.

F-SEIN_SUMME is used as is: it is smaller than F-SEIN_GEBUEHREN in 8470 of
22272 rows of 2010 to 2019, so it does not contain the charges.

Reads data/raw/gemhh_at_2000_2019.csv and the inputs of styria.py.
Writes data/derived/styria_outcomes.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import styria
from mergers.source_columns import COL_DEBT, COL_EXTRAORDINARY_SPENDING, COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_ORDINARY_REVENUE, COL_ORDINARY_SPENDING, COL_OWN_REVENUE, COL_STATAT_YEAR
from mergers import paths

STYRIAN_CONTROL = "Styrian control"  # label of the Styrian control group; estimate() uses year effects only for the other labels
COMBINED_CONTROL = "combined control group, year x size tercile"
DISTRICT_DIGITS = 3  # the first three digits of a municipality code name its political district
# six-point weights of Webb, for wild cluster bootstraps with few clusters
WEBB_WEIGHTS = np.array([-np.sqrt(1.5), -1.0, -np.sqrt(0.5), np.sqrt(0.5), 1.0, np.sqrt(1.5)])
BEFORE = (2010, 2011, 2012, 2013)  # as in the descriptive table of the cost backtest
FIELDS = (COL_ORDINARY_SPENDING, COL_ORDINARY_REVENUE, COL_EXTRAORDINARY_SPENDING, COL_OWN_REVENUE, COL_DEBT, COL_INHABITANTS)


def account_field(column: str):
    """Function that reads one column from the accounts of a year."""
    def read(account):
        return account[column]
    return read


def _ordinary_spending(account: dict) -> float:
    return account[COL_ORDINARY_SPENDING]


def _extraordinary_spending(account: dict) -> float:
    return account[COL_EXTRAORDINARY_SPENDING]


def _ordinary_result(account: dict) -> float:
    return account[COL_ORDINARY_REVENUE] - account[COL_ORDINARY_SPENDING]


def _debt(account: dict) -> float:
    return account[COL_DEBT]


def _own_revenue(account: dict) -> float:
    return account[COL_OWN_REVENUE]


OUTCOMES = (
    # name, value taken from the accounts, log, periods collapsed
    ("ordinary spending per inhabitant, log", _ordinary_spending, True, False),
    ("extraordinary spending per inhabitant, log of the period mean", _extraordinary_spending, True, True),
    ("ordinary result per inhabitant, EUR", _ordinary_result, False, False),
    ("debt per inhabitant, EUR", _debt, False, False),
    ("municipal levies without fees per inhabitant, log", _own_revenue, True, False),
)


def municipal_accounts() -> dict:
    """(municipality code, year) -> {field: value} for the FIELDS and the years of styria.YEARS."""
    accounts = {}
    for row in csv.DictReader((paths.RAW / "gemhh_at_2000_2019.csv").open(encoding="utf-8"), delimiter=";"):
        year = int(row[COL_STATAT_YEAR].removeprefix("A10-"))
        if year in styria.YEARS:
            accounts[(row[COL_MUNICIPALITY_CODE], year)] = {field: float(row[field]) for field in FIELDS}
    return accounts


def _styrian(units_2015: dict, core_costs: dict, accounts: dict) -> list:
    """Styrian units with the summed accounts of their predecessors before the reform."""
    early = styria.merged_in_2013(units_2015, core_costs)
    result = []
    for code_2015, members in sorted(units_2015.items()):
        if code_2015 == styria.GRAZ or code_2015 in early:
            continue
        sums = {}
        complete = True
        for year in styria.YEARS:
            codes = [code for code, _ in members] if year in styria.PRE else [code_2015]
            if not all((code, year) in core_costs and (code, year) in accounts for code in codes):
                complete = False
                break
            sums[year] = {field: sum(accounts[(code, year)][field] for code in codes) for field in FIELDS}
            sums[year]["net"] = sum(core_costs[(code, year)][0] for code in codes)
        if complete and all(value["net"] > 0 for value in sums.values()):  # the cost backtest's exclusion
            result.append({"id": code_2015, "treated": len(members) >= 2, "accounts": sums})
    return result


def _other_states(core_costs: dict, accounts: dict) -> list:
    """Unchanged municipalities of the other states except Vienna, below the size limit of the cost backtest."""
    codes_by_year = {wanted: {code for (code, year) in core_costs if year == wanted} for wanted in styria.YEARS}
    stable = set.intersection(*codes_by_year.values())
    result = []
    for code in sorted(stable):
        if code[0] in styria.EXCLUDED_STATE_PREFIXES:
            continue
        if not all((code, year) in accounts for year in styria.YEARS):
            continue
        if accounts[(code, styria.REF)][COL_INHABITANTS] >= styria.OTHER_STATES_MAX_INHABITANTS:
            continue
        if all(core_costs[(code, year)][0] > 0 for year in styria.YEARS):  # same filter as the cost backtest
            result.append({"id": code, "treated": False, "accounts": {year: accounts[(code, year)] for year in styria.YEARS}})
    return result


def units() -> tuple[list, list]:
    """Same unit set as the cost backtest: (styrian units, others), each with the account sums per year in unit["accounts"]."""
    code_map, _ = styria.predecessor_mapping_2014()
    core_costs, _ = styria.core_costs_and_population()
    accounts = municipal_accounts()
    units_2015 = styria.predecessors(code_map)
    return _styrian(units_2015, core_costs, accounts), _other_states(core_costs, accounts)


def predecessor_codes() -> dict:
    """2015 code -> the 2014 codes of its predecessors, from styria.predecessor_mapping_2014."""
    code_map, _ = styria.predecessor_mapping_2014()
    result = collections.defaultdict(list)
    for code_2014, (code_2015, _share) in code_map.items():
        result[code_2015].append(code_2014)
    return result


def attach_sums(styrian: list, others: list, predecessors: dict, columns: dict) -> None:
    """Add unit["accounts"][year][key] for every key of columns, a function of (municipality code, year).

    Before the reform a Styrian unit gets the sum over its predecessors, otherwise the value of its own code.
    """
    for unit in styrian:
        for year in styria.YEARS:
            codes = predecessors[unit["id"]] if year in styria.PRE else [unit["id"]]
            for key, amount in columns.items():
                unit["accounts"][year][key] = sum(amount(code, year) for code in codes)
    for unit in others:
        for year in styria.YEARS:
            for key, amount in columns.items():
                unit["accounts"][year][key] = sum(amount(code, year) for code in [unit["id"]])


def per_capita_values(us: list, fn, log: bool, collapse: bool):
    """Return one dict period -> value per unit, or None for a unit with invalid values.

    fn takes the summed accounts of one year and returns the amount to divide by the inhabitants.
    """
    out = []
    for unit in us:
        per_capita = {year: fn(unit["accounts"][year]) / unit["accounts"][year][COL_INHABITANTS] for year in styria.YEARS}
        if collapse:
            per_capita = {
                "before": np.mean([per_capita[year] for year in styria.PRE]),
                "after": np.mean([per_capita[year] for year in styria.POST]),
            }
        # the log of zero or less is not defined, such units drop out
        if log and any(value <= 0 for value in per_capita.values()):
            out.append(None)
            continue
        out.append({period: (np.log(value) if log else value) for period, value in per_capita.items()})
    return out


def estimate(us: list, vals: list, periods: tuple, post: set, group_fe: bool, rng, weighted: bool = False,
             clustered: bool = False) -> dict:
    """Difference in differences with unit and period effects and a bootstrap over units.

    With group_fe the period effects are estimated per size group. weighted weighs each unit by its
    inhabitants in the reference year. clustered replaces the bootstrap over units by a wild
    bootstrap over political districts (wild_cluster_draws).
    """
    keep = [(unit, unit_values) for unit, unit_values in zip(us, vals) if unit_values is not None]
    rows = [(index, unit, unit_values, period) for index, (unit, unit_values) in enumerate(keep) for period in periods]
    unit_index = np.array([index for index, _, _, _ in rows])
    period_index = np.array([periods.index(period) for _, _, _, period in rows])
    treated = np.array([unit["treated"] for _, unit, _, _ in rows], float)
    y = np.array([unit_values[period] for _, _, unit_values, period in rows])  # outcome (statistics convention)
    if group_fe:
        group = np.array([unit["group"] for _, unit, _, _ in rows])
        period_effects = []
        for group_id in sorted(set(group)):
            for period in range(1, len(periods)):
                period_effects.append(((group == group_id) & (period_index == period)).astype(float))
    else:
        period_effects = [(period_index == period).astype(float) for period in range(1, len(periods))]
    is_post = np.array([period in post for _, _, _, period in rows], float)
    X = np.column_stack([treated * is_post] + period_effects)  # design matrix (statistics convention)
    weights = (np.array([unit["accounts"][styria.REF][COL_INHABITANTS] for _, unit, _, _ in rows])
               if weighted else None)
    effect = styria.twfe(y, X, unit_index, weights)[0]
    n_units = len(keep)
    n_periods = len(periods)
    if clustered:
        district = np.array([unit["id"][:DISTRICT_DIGITS] for _, unit, _, _ in rows])
        draws = wild_cluster_draws(y, X, unit_index, weights, district, rng)
        return {"n": n_units, "dropped": len(us) - n_units, "b": effect, "lo": np.percentile(draws, 2.5),
                "hi": np.percentile(draws, 97.5), "clusters": len(set(district))}
    if weighted:
        raise ValueError("weighted estimates use the clustered bootstrap")
    draws = []
    for _ in range(styria.N_BOOT):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_periods + np.arange(n_periods)).ravel()
        draws.append(styria.twfe(y[drawn_rows], X[drawn_rows], np.repeat(np.arange(n_units), n_periods))[0])
    return {"n": n_units, "dropped": len(us) - n_units, "b": effect, "lo": np.percentile(draws, 2.5), "hi": np.percentile(draws, 97.5)}


def wild_cluster_draws(y: np.ndarray, X: np.ndarray, unit: np.ndarray, weights: np.ndarray | None,
                       cluster: np.ndarray, rng) -> np.ndarray:
    """Bootstrap draws of the first coefficient by the wild cluster bootstrap with Webb weights.

    Each draw multiplies the residuals of a whole cluster by one weight, refits and keeps the effect.
    Units are nested in clusters, so the unit means can be removed once before the draws.
    """
    def demean(values):
        sums = np.zeros((unit.max() + 1,) + values.shape[1:])
        np.add.at(sums, unit, values)
        sizes = np.bincount(unit).reshape((-1,) + (1,) * (values.ndim - 1))
        return values - (sums / sizes)[unit]

    roots = np.ones(len(y)) if weights is None else np.sqrt(weights)
    design = demean(np.asarray(X, float)) * roots[:, None]
    outcome = demean(np.asarray(y, float)) * roots
    beta, *_ = np.linalg.lstsq(design, outcome, rcond=None)
    fitted = design @ beta
    residual = outcome - fitted
    first_row = np.linalg.pinv(design)[0]
    names, cluster_index = np.unique(cluster, return_inverse=True)
    draws = np.empty(styria.N_BOOT)
    for draw in range(styria.N_BOOT):
        multiplier = rng.choice(WEBB_WEIGHTS, len(names))[cluster_index]
        draws[draw] = first_row @ (fitted + residual * multiplier)
    return draws


def _summed_per_inhabitant(group: list, fn, years: tuple) -> float:
    amount = sum(fn(unit["accounts"][year]) for unit in group for year in years)
    inhabitants = sum(unit["accounts"][year][COL_INHABITANTS] for unit in group for year in years)
    return amount / inhabitants


def pooled(us: list, fn, groups: list[tuple]) -> str:
    """Summed per-capita table. groups: pairs of (group name, function that selects a unit)."""
    parts = []
    for name, selects in groups:
        group = [unit for unit in us if selects(unit)]
        before = _summed_per_inhabitant(group, fn, BEFORE)
        after = _summed_per_inhabitant(group, fn, styria.POST)
        parts.append(f"{name} {before:,.0f} -> {after:,.0f} EUR ({after - before:+,.0f}, {after / before - 1:+.1%})")
    return "  summed per inhabitant, 2010-13 -> 2016-19: " + "; ".join(parts)


def assign_size_terciles(all_units: list) -> None:
    """Set unit["group"] to the size tercile by population in styria.REF."""
    bounds = np.quantile([unit["accounts"][styria.REF][COL_INHABITANTS] for unit in all_units], [1 / 3, 2 / 3])
    for unit in all_units:
        unit["group"] = int(np.searchsorted(bounds, unit["accounts"][styria.REF][COL_INHABITANTS]))


def _is_merged(unit: dict) -> bool:
    return unit["id"][0] == "6" and unit["treated"]


def _is_unchanged_styrian(unit: dict) -> bool:
    return unit["id"][0] == "6" and not unit["treated"]


def _is_other_state(unit: dict) -> bool:
    return unit["id"][0] != "6"


def main() -> None:
    styrian, others = units()
    all_units = styrian + others
    assign_size_terciles(all_units)
    lines = [f"Styria {len(styrian)} units ({sum(unit['treated'] for unit in styrian)} merged), other states {len(others)}"]
    groups = (("merged", _is_merged), ("unchanged", _is_unchanged_styrian), ("rest of AT", _is_other_state))
    rng = np.random.default_rng(styria.SEED)
    for name, fn, log, collapse in OUTCOMES:
        periods = ("before", "after") if collapse else styria.YEARS
        post = {"after"} if collapse else set(styria.POST)
        lines.append(f"\n{name}")
        for label, run_units in ((STYRIAN_CONTROL, styrian), (COMBINED_CONTROL, all_units)):
            result = estimate(run_units, per_capita_values(run_units, fn, log, collapse), periods, post, label != STYRIAN_CONTROL, rng)
            if log:
                percent = f"  i.e. {np.expm1(result['b']):+.1%} ({np.expm1(result['lo']):+.1%} to {np.expm1(result['hi']):+.1%})"
            else:
                percent = " EUR"
            lines.append(f"  {label} (n {result['n']}, dropped {result['dropped']}): {result['b']:+.3f}  95 % [{result['lo']:+.3f}, {result['hi']:+.3f}]{percent}")
        lines.append(pooled(all_units, fn, groups))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_outcomes.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
