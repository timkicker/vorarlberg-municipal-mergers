"""Styrian mergers split by legal form: by statute (StGsrG) or by council decision.

Reads data/raw/boundaries_statat_at_2015.geojson and the inputs of styria_outcomes.py and styria_transfers.py.
Writes data/derived/styria_voluntary.txt.
"""

import collections
import json
import sys

import numpy as np

from mergers import styria
from mergers import styria_outcomes
from mergers import styria_transfers
from mergers.source_columns import COL_INHABITANTS, COL_ORDINARY_SPENDING
from mergers import paths

# New units named in StGsrG (LGBl. Nr. 31/2014) §§ 3 and 4 and recipients under § 5,
# read from the consolidated RIS text (LST40016424 to LST40016426).
STATUTE = [
    "Aflenz", "Bad Mitterndorf", "Bad Waltersdorf", "Dechantskirchen", "Deutschlandsberg", "Eggersdorf bei Graz",
    "Eibiswald", "Fehring", "Fernitz-Mellach", "Fürstenfeld", "Gnas", "Gratwein-Straßengel", "Großlobming",
    "Hirschegg-Pack", "Ilz", "Ilztal", "Kapfenberg", "Kindberg", "Kirchbach in der Steiermark", "Kirchberg an der Raab",
    "Köflach", "Landl", "Leibnitz", "Liezen", "Loipersdorf bei Fürstenfeld", "Mürzzuschlag", "Neudau",
    "Neumarkt in der Steiermark", "Paldau", "Passail", "Pischelsdorf am Kulm", "Pöllau", "Pölstal", "Raaba-Grambach",
    "Rohrbach an der Lafnitz", "Rottenmann", "Sankt Barbara im Mürztal", "Sankt Georgen an der Stiefing",
    "Sankt Marein bei Graz", "Sankt Margarethen bei Knittelfeld", "Sankt Martin im Sulmtal",
    "Sankt Peter am Ottersbach", "Sankt Ruprecht an der Raab", "Schladming", "Schwanberg", "Spielberg",
    "Stadl-Predlitz", "Stainz", "Straß-Spielfeld", "Sölk", "Teufenbach-Katsch", "Thörl", "Tragöß-Sankt Katharein",
    "Unterpremstätten-Zettling", "Waldbach-Mönichwald", "Weiz", "Wies", "Wildon",
]


def names2015() -> dict:
    """Name of a Styrian unit of 2015 -> its codes (a name can occur more than once)."""
    geojson = json.load((paths.RAW / "boundaries_statat_at_2015.geojson").open(encoding="utf-8"))
    codes_by_name = collections.defaultdict(list)
    for feature in geojson["features"]:
        properties = feature["properties"]
        if properties["g_id"].startswith("6"):
            codes_by_name[properties["g_name"]].append(properties["g_id"])
    return codes_by_name


def _range(draws: np.ndarray) -> tuple[float, float]:
    return np.percentile(draws, 2.5), np.percentile(draws, 97.5)


def fit(us, vals, periods, post, group_fe, rng):
    """Effects of mergers by statute and of voluntary mergers in one model, and their difference.

    Each effect is (estimate, lower, upper) with a 95 % range from a bootstrap over units.
    """
    keep = [(unit, unit_values) for unit, unit_values in zip(us, vals) if unit_values is not None]
    rows = [(index, unit, unit_values, period) for index, (unit, unit_values) in enumerate(keep) for period in periods]
    unit_index = np.array([index for index, _, _, _ in rows])
    period_index = np.array([periods.index(period) for _, _, _, period in rows])
    is_post = np.array([period in post for _, _, _, period in rows], float)
    by_statute = np.array([unit.get("form") == "statute" for _, unit, _, _ in rows], float)
    voluntary = np.array([unit.get("form") == "voluntary" for _, unit, _, _ in rows], float)
    y = np.array([unit_values[period] for _, _, unit_values, period in rows])  # outcome (statistics convention)
    if group_fe:
        group = np.array([unit["group"] for _, unit, _, _ in rows])
        period_effects = [((group == group_id) & (period_index == period)).astype(float) for group_id in sorted(set(group)) for period in range(1, len(periods))]
    else:
        period_effects = [(period_index == period).astype(float) for period in range(1, len(periods))]
    X = np.column_stack([by_statute * is_post, voluntary * is_post] + period_effects)  # design matrix (statistics convention)
    estimate = styria.twfe(y, X, unit_index)[:2]
    n_units = len(keep)
    n_periods = len(periods)
    draws = []
    for _ in range(styria.N_BOOT):
        pick = rng.integers(0, n_units, n_units)
        # rows of the drawn units; the panel is stacked unit by unit
        drawn_rows = (pick[:, None] * n_periods + np.arange(n_periods)).ravel()
        draws.append(styria.twfe(y[drawn_rows], X[drawn_rows], np.repeat(np.arange(n_units), n_periods))[:2])
    draws = np.array(draws)
    return {"n": n_units, "leg": (estimate[0], *_range(draws[:, 0])), "vol": (estimate[1], *_range(draws[:, 1])),
            "diff": (estimate[0] - estimate[1], *_range(draws[:, 0] - draws[:, 1]))}


def _format_log(effect: tuple) -> str:
    return f"{effect[0]:+.3f} [{effect[1]:+.3f}, {effect[2]:+.3f}] ({np.expm1(effect[0]):+.1%})"


def _format_euro(effect: tuple) -> str:
    return f"{effect[0]:+.1f} [{effect[1]:+.1f}, {effect[2]:+.1f}]"


def _statute_codes() -> tuple[set, list]:
    """2015 codes of the units named in the statute, and the names without exactly one match."""
    codes_by_name = names2015()
    statute_codes, missing = set(), []
    for name in STATUTE:
        codes = codes_by_name.get(name, [])
        if len(codes) == 1:
            statute_codes.add(codes[0])
        else:
            missing.append(f"{name} ({len(codes)} matches)")
    return statute_codes, missing


def _net(account: dict) -> float:
    return account["net"]


def _ordinary_spending(account: dict) -> float:
    return account[COL_ORDINARY_SPENDING]


def _section_94(account: dict) -> float:
    return account["A94"]


def main() -> None:
    styrian, others = styria_outcomes.units()
    core_costs, _population = styria.core_costs_and_population()
    # the Styrian units already carry the net core cost of the backtest
    for unit in others:
        for year in styria.YEARS:
            unit["accounts"][year] = dict(unit["accounts"][year], net=core_costs[(unit["id"], year)][0])
    revenue = styria_transfers.income()

    def section_94_revenue(code, year):
        return revenue[(code, year)]["A94"]

    styria_outcomes.attach_sums(styrian, others, styria_outcomes.predecessor_codes(), {"A94": section_94_revenue})
    statute_codes, missing = _statute_codes()
    for unit in styrian:
        if unit["treated"]:
            unit["form"] = "statute" if unit["id"] in statute_codes else "voluntary"
        else:
            unit["form"] = None
    all_units = styrian + others
    styria_outcomes.assign_size_terciles(all_units)
    lines = ["Styria by legal form of the merger (styria_voluntary.py)",
             f"Names from the StGsrG: {len(STATUTE)}, assigned {len(statute_codes)}, without a unique match: "
             f"{', '.join(missing) or 'none'}"]
    for form in ("statute", "voluntary"):
        group = [unit for unit in styrian if unit.get("form") == form]
        lines.append(f"  {form}: {len(group)} units in panel, mean population 2014 "
                     f"{np.mean([unit['accounts'][styria.REF][COL_INHABITANTS] for unit in group]):,.0f}")
    not_in_panel = statute_codes - {unit["id"] for unit in styrian if unit["treated"]}
    lines.append(f"  named in the statute but not a merged unit in the panel: {sorted(not_in_panel)}")
    lines.append("")
    pair = {styria_outcomes.STYRIAN_CONTROL: styrian, styria_outcomes.COMBINED_CONTROL: all_units}
    rng = np.random.default_rng(styria.SEED)
    targets = [("core administration net per inhabitant, log", _net, True),
               ("ordinary spending per inhabitant, log", _ordinary_spending, True),
               ("section 94 per inhabitant, EUR", _section_94, False)]
    for label, fn, log in targets:
        lines.append(label)
        format_effect = _format_log if log else _format_euro
        for control, run_units in pair.items():
            unit_values = styria_outcomes.per_capita_values(run_units, fn, log, False)
            result = fit(run_units, unit_values, styria.YEARS, set(styria.POST), control != styria_outcomes.STYRIAN_CONTROL, rng)
            lines.append(f"  {control} (n {result['n']}): statute {format_effect(result['leg'])}; voluntary {format_effect(result['vol'])}; "
                         f"difference {format_effect(result['diff'])}")
        lines.append("")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "styria_voluntary.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
