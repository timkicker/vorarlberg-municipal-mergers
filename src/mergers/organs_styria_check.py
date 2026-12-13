"""Size curves of the elected bodies against the saving measured in Styria.

Predicts the saving of the Styrian mergers of 2015 from two curves of the cost of elected bodies
(sub-section 000, net) on population: the Vorarlberg curve of elected_bodies.py (2024) and the
same form fitted to the Styrian municipalities of 2014, before the mergers. Compares both with the
saving measured against the Styrian controls in styria_control.txt part 5 (weighted by
inhabitants, with and without 2014). Euro amounts are put into prices of 2024 with the consumer
price index: the Styrian curve from 2014, the measured effect from the mean of 2016 to 2019. The
relative comparison (saving as a share of the cost of the predecessors) needs no prices.

Reads data/derived/styria_control.txt, data/raw/vpi15.csv, data/raw/gemua_at_2014.csv,
data/raw/gemhh_at_2000_2019.csv and the inputs of elected_bodies.py and styria_clean_controls.py.
Writes data/derived/organs_styria.txt.
"""

import sys

import numpy as np

from mergers import elected_bodies
from mergers import organ_curve
from mergers import prices
from mergers import styria
from mergers import styria_clean_controls
from mergers import styria_control
from mergers import styria_outcomes
from mergers import paths

STYRIA_PREFIX = "6"  # first digit of a Styrian municipality code
CURVE_YEAR = styria.REF  # last year before the mergers


def styrian_curve_data() -> tuple[np.ndarray, np.ndarray]:
    """Inhabitants and net 000 spending of the Styrian municipalities of CURVE_YEAR, positive spending only."""
    split = styria_control.split_money()
    _, population = styria.core_costs_and_population()
    pairs = [(population[(code, year)], parts["u000"]) for (code, year), parts in split.items()
             if year == CURVE_YEAR and code.startswith(STYRIA_PREFIX) and (code, year) in population and parts["u000"] > 0]
    inhabitants, cost = (np.array(values) for values in zip(*pairs))
    return inhabitants, cost


def predicted(curve: organ_curve.Curve, sizes: list[list[float]]) -> tuple[float, float]:
    """Saving of the merged units in euros, and as a share of the predicted cost of their predecessors."""
    saving = organ_curve.partition_saving(curve, sizes)
    cost_apart = sum(curve(n) for members in sizes for n in members)
    return saving, saving / cost_apart


COMBINED_GROUP = "Combined control group, year x size tercile"


def main() -> None:
    index = prices.cpi()
    from_curve_year = index[prices.PRICE_YEAR] / index[CURVE_YEAR]
    from_post_years = index[prices.PRICE_YEAR] / np.mean([index[year] for year in styria.POST])

    units, _, _ = styria_clean_controls.panel_units()
    merged = [unit for unit in units if unit["treated"]]
    sizes = [[population for _, population in unit["predecessors"]] for unit in merged]
    inhabitants = sum(sum(members) for members in sizes)

    _, vorarlberg_inhabitants, vorarlberg_cost = elected_bodies.curve_data()
    styrian_inhabitants, styrian_cost = styrian_curve_data()
    curves = [
        ("Vorarlberg 2024, piecewise", organ_curve.fit(vorarlberg_inhabitants, vorarlberg_cost), 1.0),
        ("Vorarlberg 2024, log-log", organ_curve.fit(vorarlberg_inhabitants, vorarlberg_cost, knots=()), 1.0),
        (f"Styria {CURVE_YEAR}, piecewise", organ_curve.fit(styrian_inhabitants, styrian_cost), from_curve_year),
        (f"Styria {CURVE_YEAR}, log-log", organ_curve.fit(styrian_inhabitants, styrian_cost, knots=()), from_curve_year),
    ]
    out = [
        "Size curves of the elected bodies against the saving measured in Styria (organs_styria_check.py)",
        f"Curves as elected_bodies.py: piecewise log-log (knots {', '.join(f'{knot:,}' for knot in organ_curve.KNOTS)}) and one straight line in logs",
        f"  Vorarlberg 2024: n {len(vorarlberg_inhabitants)}, elasticity {organ_curve.elasticity(vorarlberg_inhabitants, vorarlberg_cost):.3f}",
        f"  Styria {CURVE_YEAR}: n {len(styrian_inhabitants)}, elasticity {organ_curve.elasticity(styrian_inhabitants, styrian_cost):.3f}",
        f"Merged Styrian units {len(merged)}, predecessors {sum(len(members) for members in sizes)}, population {styria.REF} {inhabitants:,.0f}",
        f"Prices of {prices.PRICE_YEAR} with the consumer price index: from {CURVE_YEAR} times {from_curve_year:.3f}, "
        f"from the mean of {styria.POST[0]} to {styria.POST[-1]} times {from_post_years:.3f}",
        "",
        f"Curve or measurement | saving per inhabitant, euros of {prices.PRICE_YEAR} | share of the cost of the predecessors",
    ]
    for name, curve, lift in curves:
        saving, share = predicted(curve, sizes)
        out.append(f"  {name} | {saving / inhabitants * lift:.1f} | {share:.1%}")
    predicted_saving, predicted_share = predicted(curves[0][1], sizes)
    predicted_saving /= inhabitants
    savings = styria_control.weighted_000_savings()
    log_effects = styria_control.weighted_000_log_effects_by_group()
    ratios = []
    for group, label in ((styria_outcomes.STYRIAN_CONTROL, "the Styrian controls"),
                         (COMBINED_GROUP, "the combined control group")):
        for period in ("with 2014", "without 2014"):
            saving = savings[(period, group)] * from_post_years
            share = -np.expm1(log_effects[(period, group)])
            out.append(f"  measured against {label}, weighted, {period} | {saving:.1f} | {share:.1%}")
            ratios.append(f"  against {label}, {period} | {predicted_saving / saving:.2f} | {predicted_share / share:.2f}")
    out += ["", f"Vorarlberg 2024 piecewise curve over measurement | in euros | as a share"] + ratios
    out += ["",
            "The measured share is the weighted effect on the log of 000 per inhabitant; the predicted share is",
            "the predicted saving over the predicted cost of the predecessors apart."]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "organs_styria.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
