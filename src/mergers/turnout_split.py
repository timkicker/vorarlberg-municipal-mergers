"""Styrian turnout effect split by legal form and by number of predecessors.

Uses the units of turnout.py and the list of mergers by statute of styria_voluntary.py.
Writes data/derived/turnout_split.txt.
"""

import sys

import numpy as np

from mergers import styria
from mergers import styria_elections
from mergers import styria_voluntary
from mergers import turnout
from mergers import paths


def _range(draws: np.ndarray) -> str:
    return f"[{np.percentile(draws, 2.5):+.2f}, {np.percentile(draws, 97.5):+.2f}]"


def fit2(units, a, b, rng):
    """Turnout effects of two kinds of merger, a and b (functions that select a unit), in one model.

    Returns the formatted effect of a, of b and of the difference a minus b, each with its 95 % range.
    """
    years = styria_elections.YEARS
    rows = [(index, unit, year) for index, unit in enumerate(units) for year in years]
    unit_index = np.array([index for index, _, _ in rows])
    row_year = np.array([year for _, _, year in rows])
    post = np.isin(row_year, styria_elections.POST).astype(float)
    is_a = np.array([a(unit) for _, unit, _ in rows], float)
    is_b = np.array([b(unit) for _, unit, _ in rows], float)
    y = np.array([unit["T"][year] for _, unit, year in rows], float)  # outcome (statistics convention)
    year_effects = [(row_year == year).astype(float) for year in years[1:]]
    X = np.column_stack([is_a * post, is_b * post] + year_effects)  # design matrix (statistics convention)
    estimate = styria.twfe(y, X, unit_index)[:2]
    n_units = len(units)
    n_years = len(years)
    draws = []
    for _ in range(styria.N_BOOT):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_years + np.arange(n_years)).ravel()
        draws.append(styria.twfe(y[drawn_rows], X[drawn_rows], np.repeat(np.arange(n_units), n_years))[:2])
    draws = np.array(draws)
    return (f"{estimate[0]:+.2f} {_range(draws[:, 0])}", f"{estimate[1]:+.2f} {_range(draws[:, 1])}",
            f"{estimate[0] - estimate[1]:+.2f} {_range(draws[:, 0] - draws[:, 1])}")


def main() -> None:
    units, dropped = turnout.styria_units()
    names = styria_voluntary.names2015()
    # 2015 codes of the mergers by statute whose name is unique
    statute = {names[name][0] for name in styria_voluntary.STATUTE if len(names.get(name, [])) == 1}

    def by_statute(unit):
        return unit["treated"] and unit["id"] in statute

    def voluntary(unit):
        return unit["treated"] and unit["id"] not in statute

    def two_predecessors(unit):
        return unit["n_pre"] == 2

    def three_or_more(unit):
        return unit["n_pre"] >= 3

    rng = np.random.default_rng(styria.SEED)
    lines = [f"Turnout in Styria by kind of merger (turnout_split.py), valid votes per eligible voter, "
             f"units {len(units)}, dropped {dict(dropped)}", ""]
    splits = [
        ("Legal form", "by statute", by_statute, "voluntary", voluntary),
        ("Number of predecessors", "two", two_predecessors, "three or more", three_or_more),
    ]
    for title, name_a, selects_a, name_b, selects_b in splits:
        count_a = sum(map(selects_a, units))
        count_b = sum(map(selects_b, units))
        effect_a, effect_b, difference = fit2(units, selects_a, selects_b, rng)
        lines.append(f"{title}: {name_a} n {count_a}, {name_b} n {count_b}, unchanged n {sum(not unit['treated'] for unit in units)}")
        lines.append(f"  {name_a}: {effect_a} percentage points")
        lines.append(f"  {name_b}: {effect_b} percentage points")
        lines.append(f"  difference {name_a} minus {name_b}: {difference}")
        lines.append("")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "turnout_split.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
