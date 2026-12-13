"""District bootstrap, state placebo for the elected bodies, net scenario and price level.

Reads data/raw/vpi15.csv, data/raw/vpi10.csv (prices.py), data/derived/total_spending_2024.txt
and the inputs of styria_clean_controls.py and styria_no2014.py.
Writes data/derived/styria_bootstrap.txt.
"""

import sys

import numpy as np

from mergers import prices as prices_module
from mergers import styria
from mergers import styria_clean_controls
from mergers import styria_no2014
from mergers import styria_outcomes
from mergers.source_columns import COL_INHABITANTS, COL_ORDINARY_REVENUE, COL_ORDINARY_SPENDING
from mergers import paths

WITHOUT_2014 = tuple(year for year in styria.YEARS if year != 2014)
PERIODS = (("with 2014", styria.YEARS), ("without 2014", WITHOUT_2014))
PLACEBO_STATES = "1234578"  # first digit of the municipality code, the seven states other than Styria and Vienna


def design(us: list, vals: list, periods: tuple, gfe: bool):
    """Rows of the two-way fixed effects model, as in styria_outcomes.estimate.

    Returns the units kept, the outcome, the design matrix, the unit index and the number of periods.
    """
    keep = [(unit, unit_values) for unit, unit_values in zip(us, vals) if unit_values is not None]
    rows = [(index, unit, unit_values, period) for index, (unit, unit_values) in enumerate(keep) for period in periods]
    unit_index = np.array([index for index, _, _, _ in rows])
    period_index = np.array([periods.index(period) for _, _, _, period in rows])
    treated = np.array([unit["treated"] for _, unit, _, _ in rows], float)
    y = np.array([unit_values[period] for _, _, unit_values, period in rows])  # outcome (statistics convention)
    if gfe:
        group = np.array([unit["group"] for _, unit, _, _ in rows])
        period_effects = [((group == group_id) & (period_index == p)).astype(float) for group_id in sorted(set(group)) for p in range(1, len(periods))]
    else:
        period_effects = [(period_index == p).astype(float) for p in range(1, len(periods))]
    is_post = np.array([period in styria.POST for _, _, _, period in rows], float)
    X = np.column_stack([treated * is_post] + period_effects)  # design matrix (statistics convention)
    return [unit for unit, _ in keep], y, X, unit_index, len(periods)


def did(us, vals, periods, gfe) -> float:
    """Point estimate of the model of design()."""
    _, y, X, unit_index, _ = design(us, vals, periods, gfe)
    return styria.twfe(y, X, unit_index)[0]


def by_district(us, vals, periods, gfe, rng) -> dict:
    """Point estimate and a bootstrap that draws districts (first three digits) with all their units."""
    kept, y, X, unit_index, n_periods = design(us, vals, periods, gfe)
    effect = styria.twfe(y, X, unit_index)[0]
    district = np.array([unit["id"][:3] for unit in kept])
    names = sorted(set(district))
    members = {name: np.flatnonzero(district == name) for name in names}
    draws = []
    for _ in range(styria.N_BOOT):
        pick = np.concatenate([members[names[k]] for k in rng.integers(0, len(names), len(names))])
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_periods + np.arange(n_periods)).ravel()
        draws.append(styria.twfe(y[drawn_rows], X[drawn_rows], np.repeat(np.arange(len(pick)), n_periods))[0])
    return {"n": len(kept), "d": len(names), "b": effect, "lo": np.percentile(draws, 2.5), "hi": np.percentile(draws, 97.5)}


def fmt(r, log) -> str:
    """A by_district result as text, on the log scale or in EUR per inhabitant."""
    if log:
        return (f"log {r['b']:+.3f} [{r['lo']:+.3f}, {r['hi']:+.3f}] ({np.expm1(r['b']):+.1%}, "
                f"{np.expm1(r['lo']):+.1%} to {np.expm1(r['hi']):+.1%}), n {r['n']}, districts {r['d']}")
    return f"{r['b']:+.1f} EUR per inhabitant [{r['lo']:+.1f}, {r['hi']:+.1f}], n {r['n']}, districts {r['d']}"


def merged_population() -> list:
    """(group of merged units, inhabitants, operating payments of the predecessors in m euros of 2024)
    as listed in total_spending_2024.txt."""
    rows = []
    for line in (paths.DERIVED / "total_spending_2024.txt").read_text().splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) > 2 and parts[1].replace(",", "").isdigit():
            rows.append((parts[0], int(parts[1].replace(",", "")), float(parts[2].split()[0].replace(",", ""))))
    return rows


def _ordinary_spending(account: dict) -> float:
    return account[COL_ORDINARY_SPENDING]


def _elected_bodies(account: dict) -> float:
    return account["u000"]


def _ordinary_result(account: dict) -> float:
    return account[COL_ORDINARY_REVENUE] - account[COL_ORDINARY_SPENDING]


def _district_bootstrap(styrian: list, others: list, rng) -> list[str]:
    """Part A: the main run, ordinary spending and the elected bodies with a bootstrap over districts."""
    out = ["A. Bootstrap by district"]
    clean, _, _ = styria_clean_controls.clean_units()
    log_cost = [{year: np.log(unit["core"][year].net / unit["core"][year].population) for year in styria.YEARS} for unit in clean]
    out.append(f"  Main run cleaned, core administration net log, Styrian control: {fmt(by_district(clean, log_cost, styria.YEARS, False, rng), True)}")
    for tag, years in PERIODS:
        unit_values = styria_outcomes.per_capita_values(styrian, _ordinary_spending, True, False)
        out.append(f"  ordinary spending log, Styrian control, {tag}: {fmt(by_district(styrian, unit_values, years, False, rng), True)}")
    for name, run_units, group_fe in (("Styrian control", styrian, False), ("combined control group", styrian + others, True)):
        for tag, years in PERIODS:
            unit_values = styria_outcomes.per_capita_values(run_units, _elected_bodies, False, False)
            out.append(f"  000 net EUR, {name}, {tag}: {fmt(by_district(run_units, unit_values, years, group_fe, rng), False)}")
    return out


def _state_placebo(others: list) -> list[str]:
    """Part B: each other state treated as if it had merged, against the remaining six."""
    out = ["", "B. State placebo, 000 net EUR per inhabitant, each other state against the remaining six"]
    for tag, years in PERIODS:
        effects = {}
        for state in PLACEBO_STATES:
            run_units = [dict(unit, treated=unit["id"][0] == state) for unit in others]
            bounds = np.quantile([unit["accounts"][styria.REF][COL_INHABITANTS] for unit in run_units], [1 / 3, 2 / 3])
            for unit in run_units:
                unit["group"] = int(np.searchsorted(bounds, unit["accounts"][styria.REF][COL_INHABITANTS]))
            effects[state] = did(run_units, styria_outcomes.per_capita_values(run_units, _elected_bodies, False, False), years, True)
        spread = np.std(list(effects.values()), ddof=1)
        out.append(f"  {tag}: " + ", ".join(f"state {state} {effect:+.1f}" for state, effect in effects.items()) + f"; SD {spread:.1f}, double SD {2 * spread:.1f}")
    return out


def _net_scenario(styrian: list, others: list, rng, lift: float) -> list[str]:
    """Part C: effect on the ordinary result and on ordinary spending, each unit counted once and
    weighted by inhabitants, and the weighted result in m euros for the merged units of
    total_spending_2024.txt. A sum over inhabitants needs the weighted effect."""
    out = ["", "C. Net scenario: ordinary result per inhabitant, EUR; ordinary spending in percent",
           "  unweighted: bootstrap over units; weighted by inhabitants 2014: wild bootstrap over political districts"]
    effects = {}
    spending_falls = {}
    for name, run_units, group_fe in (("Styrian control", styrian, False), ("combined control group", styrian + others, True)):
        for tag, years in PERIODS:
            result_values = styria_outcomes.per_capita_values(run_units, _ordinary_result, False, False)
            spending_values = styria_outcomes.per_capita_values(run_units, _ordinary_spending, True, False)
            for weighted in (False, True):
                label = "weighted" if weighted else "unweighted"
                result = styria_outcomes.estimate(run_units, result_values, years, set(styria.POST), group_fe, rng,
                                                  weighted=weighted, clustered=weighted)
                spending = styria_outcomes.estimate(run_units, spending_values, years, set(styria.POST), group_fe, rng,
                                                    weighted=weighted, clustered=weighted)
                if weighted:
                    effects[(name, tag)] = result["b"]
                    spending_falls[(name, tag)] = -np.expm1(spending["b"])
                out.append(f"  {name}, {tag}, {label}: result {result['b']:+.1f} EUR per inhabitant [{result['lo']:+.1f}, {result['hi']:+.1f}]; "
                           f"spending {np.expm1(spending['b']):+.1%} [{np.expm1(spending['lo']):+.1%}, {np.expm1(spending['hi']):+.1%}], n {result['n']}")
    out.append(f"  m euros a year, population of the merged units times the weighted result; prices 2016-19 / with CPI (VPI) to 2024 (factor {lift:.3f})")
    for part, inhabitants, _payments in merged_population():
        cells = [f"{key[0]} {key[1]} {inhabitants * effect / 1e6:.1f} / {inhabitants * effect * lift / 1e6:.1f}" for key, effect in effects.items()]
        out.append(f"  {part} ({inhabitants:,} inhabitants): " + "; ".join(cells))
    out.append("  fall in operating payments, m euros of 2024 a year: payments of the predecessors in 2024 times the weighted fall in ordinary spending")
    for part, _inhabitants, payments in merged_population():
        cells = [f"{key[0]} {key[1]} {payments * fall:.1f}" for key, fall in spending_falls.items()]
        out.append(f"  {part} ({payments:,.1f} m): " + "; ".join(cells))
    return out


def main() -> None:
    rng = np.random.default_rng(styria.SEED)
    out = ["Bootstrap by district, state placebo for the elected bodies, net scenario, price level (styria_bootstrap.py)", ""]
    styrian, others = styria_no2014.setup()
    out += _district_bootstrap(styrian, others, rng)
    out += _state_placebo(others)
    prices = prices_module.cpi()
    # raises amounts in prices of 2016-19 to prices of 2024
    lift = prices[prices_module.PRICE_YEAR] / np.mean([prices[year] for year in styria.POST])
    out += _net_scenario(styrian, others, rng, lift)

    out += ["", "D. Price level"]
    out.append("  VPI 2015=100, annual average: " + ", ".join(f"{year} {prices[year]:.1f}" for year in (*styria.POST, prices_module.PRICE_YEAR)))
    out.append(f"  factor 2024 / mean 2016-19: {lift:.3f}")
    out.append("  the measured saving on the elected bodies in 2024 prices next to the size curves: organs_styria.txt")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_bootstrap.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
