"""Transition costs of the Styrian mergers: event study 2010 to 2019 with 2015.

Importing this module sets styria.YEARS to 2010 to 2019, so that every later read of
styria.YEARS includes the merger year 2015. Defaults bound when styria was imported, such as
years=YEARS in styria.panel and styria.bootstrap_did, keep the years without 2015.

Reads data/raw/gemua_at_YEAR.csv and the inputs of styria_outcomes.py.
Writes data/derived/styria_transition.txt.
"""

import csv
import math
import sys

import numpy as np

from mergers import costs
from mergers import prices
from mergers import styria
from mergers import styria_outcomes
from mergers.source_columns import COL_DEBT, COL_EXTRAORDINARY_SPENDING, COL_INHABITANTS, COL_MUNICIPALITY_CODE, COL_ORDINARY_SPENDING, COL_SPENDING, COL_SUBSECTION
from mergers import paths

styria.YEARS = tuple(range(2010, 2020))  # adds the merger year 2015; PRE stays 2010 to 2014

BASE = 2013  # reference year of the event study
TRANS = (2014, 2015, 2016)  # transition years
LATER = (2017, 2018, 2019)
EXCESS_LABEL = "2014-16 minus 2017-19"
RISE_IN_PRICES = f"rise of core administration net in 2014, prices of {prices.PRICE_YEAR}, each year with the consumer price index"


def core_gross() -> dict:
    """(municipality code, year) -> gross spending on core administration."""
    gross = {}
    for year in styria.YEARS:
        for row in csv.DictReader((paths.RAW / f"gemua_at_{year}.csv").open(encoding="utf-8"), delimiter=";"):
            if costs.subsection_code(row[COL_SUBSECTION]) in costs.CORE:
                key = (row[COL_MUNICIPALITY_CODE], year)
                gross[key] = gross.get(key, 0.0) + float(row[COL_SPENDING])
    return gross


def _per_capita_series(units: list, fn, log: bool, years: list, prices: dict | None = None) -> list:
    """(unit, values per year) for the units whose values allow the log, if log is asked for.

    prices: year -> factor that puts euros of that year into prices of one later year.
    """
    keep = []
    for unit in units:
        per_capita = [fn(unit["accounts"][year]) / unit["accounts"][year][COL_INHABITANTS] * (prices[year] if prices else 1.0)
                      for year in years]
        if log and min(per_capita) <= 0:
            continue
        keep.append((unit, np.log(per_capita) if log else np.array(per_capita)))
    return keep


def event(us: list, fn, log: bool, group_fe: bool, rng, prices: dict | None = None, weighted: bool = False) -> tuple[int, list[tuple]]:
    """Event study of fn per inhabitant against BASE, with a bootstrap over units.

    Returns the number of units and rows (year, effect, lower, upper), with a last row for the
    transition excess, the mean effect of 2014-16 minus that of 2017-19.
    weighted: weight each unit by its population in styria.REF, for sums over all inhabitants.
    """
    years = list(styria.YEARS)
    keep = _per_capita_series(us, fn, log, years, prices)
    n_units = len(keep)
    n_years = len(years)
    y = np.concatenate([values for _, values in keep])  # outcome (statistics convention)
    unit_index = np.repeat(np.arange(n_units), n_years)
    period = np.tile(np.arange(n_years), n_units)
    treated = np.repeat([float(unit["treated"]) for unit, _ in keep], n_years)
    event_dummies = [treated * (period == p) for p in range(n_years) if years[p] != BASE]
    if group_fe:
        group = np.repeat([unit["group"] for unit, _ in keep], n_years)
        period_effects = [((group == group_id) & (period == p)).astype(float) for group_id in sorted(set(group)) for p in range(1, n_years)]
    else:
        period_effects = [(period == p).astype(float) for p in range(1, n_years)]
    X = np.column_stack(event_dummies + period_effects)  # design matrix (statistics convention)
    n_events = len(event_dummies)
    unit_weights = np.array([float(unit["accounts"][styria.REF][COL_INHABITANTS]) for unit, _ in keep]) if weighted else None
    w = np.repeat(unit_weights, n_years) if weighted else None
    effects = styria.twfe(y, X, unit_index, w)[:n_events]
    draws = []
    for _ in range(styria.N_BOOT):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_years + np.arange(n_years)).ravel()
        drawn_w = np.repeat(unit_weights[pick], n_years) if weighted else None
        draws.append(styria.twfe(y[drawn_rows], X[drawn_rows], unit_index[:len(drawn_rows)], drawn_w)[:n_events])
    draws = np.array(draws)
    event_years = [year for year in years if year != BASE]
    # transition excess: mean of 2014-16 minus mean of 2017-19, per bootstrap draw
    transition_columns = [event_years.index(year) for year in TRANS]
    later_columns = [event_years.index(year) for year in LATER]
    excess = effects[transition_columns].mean() - effects[later_columns].mean()
    excess_draws = draws[:, transition_columns].mean(1) - draws[:, later_columns].mean(1)
    rows = [(year, effects[i], np.percentile(draws[:, i], 2.5), np.percentile(draws[:, i], 97.5)) for i, year in enumerate(event_years)]
    rows.append((EXCESS_LABEL, excess, np.percentile(excess_draws, 2.5), np.percentile(excess_draws, 97.5)))
    return n_units, rows


def _level(units: list, field: str, year: int) -> float:
    """field per inhabitant of units in year, as sum over units over their population."""
    return sum(unit["accounts"][year][field] for unit in units) / sum(unit["accounts"][year][COL_INHABITANTS] for unit in units)


def _levels_of_merged(merged: list) -> list[str]:
    lines = [f"\nMerged units, EUR per inhabitant (sum over units / population), {BASE} and 2014"]
    for label, field in (("core administration gross", "core"), ("core administration net", "net"), ("ordinary spending", COL_ORDINARY_SPENDING)):
        lines.append(f"  {label}: {_level(merged, field, BASE):.0f} -> {_level(merged, field, 2014):.0f}")
    revenue_base = _level(merged, "core", BASE) - _level(merged, "net", BASE)
    revenue_2014 = _level(merged, "core", 2014) - _level(merged, "net", 2014)
    lines.append(f"  core administration revenue: {revenue_base:.0f} -> {revenue_2014:.0f}")
    lines.append(f"  rise of core administration net in 2014: {_level(merged, 'net', 2014) - _level(merged, 'net', BASE):.0f}")
    factors = prices.to_price_year((BASE, 2014))
    rise = _level(merged, "net", 2014) * factors[2014] - _level(merged, "net", BASE) * factors[BASE]
    lines.append(f"  {RISE_IN_PRICES}: {rise:.1f}")
    nominal = _level(merged, "net", 2014) - _level(merged, "net", BASE)
    lines.append(f"  rise of core administration net in 2014, raised as a whole by the consumer price index from 2014 to 2024: {nominal * factors[2014]:.1f}")
    return lines


def _in_euros(merged: list, estimates: dict) -> list[str]:
    """The log effects of 2014 and of the transition excess, turned into euros on the BASE level."""
    lines = [f"\nIn EUR per inhabitant of the merged units, on the {BASE} level: 2014 = level x (exp(b) - 1); 2014-16 minus 2017-19 = level x (exp(d) - 1) x 3"]
    for name, field in (("core administration gross per inhabitant, log", "core"), ("ordinary spending per inhabitant, log", COL_ORDINARY_SPENDING)):
        for (outcome, label), effects in estimates.items():
            if outcome == name:
                base = _level(merged, field, BASE)
                # the excess is per transition year, times three for the three years
                lines.append(f"  {name.split(' per')[0]}, {label}: 2014 {base * (math.exp(effects[2014]) - 1):.0f}; "
                             f"2014-16 minus 2017-19 {base * (math.exp(effects[EXCESS_LABEL]) - 1) * 3:.0f}")
    return lines


def main() -> None:
    styrian, others = styria_outcomes.units()
    gross = core_gross()

    def core(code, year):
        return gross.get((code, year), 0.0)

    styria_outcomes.attach_sums(styrian, others, styria_outcomes.predecessor_codes(), {"core": core})
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    outcomes = (("core administration gross per inhabitant, log", styria_outcomes.account_field("core"), True),
                ("ordinary spending per inhabitant, log", styria_outcomes.account_field(COL_ORDINARY_SPENDING), True),
                ("extraordinary spending per inhabitant, EUR", styria_outcomes.account_field(COL_EXTRAORDINARY_SPENDING), False),
                ("debt per inhabitant, EUR", styria_outcomes.account_field(COL_DEBT), False))
    rng = np.random.default_rng(styria.SEED)
    lines = [f"Event study Styria 2010-2019 with 2015, reference year {BASE} (styria_transition.py)",
             f"Styria {len(styrian)} units ({sum(unit['treated'] for unit in styrian)} merged), other states {len(others)}"]
    estimates = {}
    for name, fn, log in outcomes:
        lines.append(f"\n{name}")
        for label, run_units, group_fe in ((styria_outcomes.STYRIAN_CONTROL, styrian, False), (styria_outcomes.COMBINED_CONTROL, all_units, True)):
            n_units, rows = event(run_units, fn, log, group_fe, rng)
            lines.append(f"  {label} (n {n_units})")
            for year, effect, low, high in rows:
                lines.append(f"    {year}: {effect:+.3f}  95 % [{low:+.3f}, {high:+.3f}]")
            if log:
                estimates[(name, label)] = {year: effect for year, effect, _, _ in rows}
    merged = [unit for unit in styrian if unit["treated"]]
    lines += _levels_of_merged(merged)
    lines += _in_euros(merged, estimates)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_transition.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
