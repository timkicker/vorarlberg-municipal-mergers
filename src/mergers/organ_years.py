"""Is 2024 a typical year for the curve of the elected bodies?

Fits the curve of elected_bodies.py to the closing accounts of every year from 2020 to 2024 and
to the mean of 2022 to 2024 of the municipalities with all three years. Euros are put into prices
of 2024 with the consumer price index. The saving per partition always uses the population of
2024 and the units of fag_units.csv, so only the curve changes between the rows. The bootstrap
range of 2024 (all 96 municipalities) is the yardstick.

Reads the offenerhaushalt.at closing accounts 2020 to 2024, data/raw/vbg_population_fag.csv and
the inputs of elected_bodies.py. Writes data/derived/organ_years.txt.
"""

import sys

import numpy as np

from mergers import base_amount
from mergers import elected_bodies
from mergers import organ_curve
from mergers import paths
from mergers import prices

YEARS = (2020, 2021, 2022, 2023, 2024)
MEAN_YEARS = (2022, 2023, 2024)
PARTITIONS = ("Threshold 2000", "Threshold 3000", "Threshold 3500", "Threshold 5000", "official planning region",
              "official region", "official district")


def savings(inhabitants: np.ndarray, cost: np.ndarray, partitions: dict) -> list[float]:
    curve = organ_curve.fit(inhabitants, cost)
    return [organ_curve.partition_saving(curve, partitions[name]) / 1e6 for name in PARTITIONS]


def main() -> None:
    population_2024 = base_amount.fag_population(2024)
    partitions = elected_bodies.partition_populations(population_2024)
    factors = prices.to_price_year(YEARS)
    spending = {year: elected_bodies.net_spending_elected_bodies(year, with_pdf=False) for year in YEARS}
    population = {year: base_amount.fag_population(year) for year in YEARS}

    header = "Year | municipalities | slopes below 1,000 / 1,000-2,000 / 2,000-5,000 / above 5,000 | " + " | ".join(PARTITIONS)
    out = ["Curve of the elected bodies by year, prices of 2024 (organ_years.py)",
           "saving per partition in m euros per year, population and units of 2024", "", header]
    beyond = []
    _, inhabitants_all, cost_all = elected_bodies.curve_data()
    draws = organ_curve.bootstrap_savings(inhabitants_all, cost_all, {name: partitions[name] for name in PARTITIONS})
    ranges = {name: organ_curve.interval(draws[name]) for name in PARTITIONS}

    def row(label: str, codes: list[str], inhabitants: np.ndarray, cost: np.ndarray) -> None:
        slopes = organ_curve.segment_slopes(inhabitants, cost)
        values = savings(inhabitants, cost, partitions)
        out.append(f"{label} | {len(codes)} | " + " / ".join(f"{s:.3f}" for s in slopes) + " | "
                   + " | ".join(f"{v:.2f}" for v in values))
        for name, value in zip(PARTITIONS, values):
            low, high = ranges[name]
            if not low <= value * 1e6 <= high:
                beyond.append(f"{label}, {name}: {value:.2f} outside {low / 1e6:.2f} to {high / 1e6:.2f}")

    for year in YEARS:
        codes = [code for code, value in spending[year].items() if code in population[year] and value > 0]
        inhabitants = np.array([population[year][code] for code in codes])
        cost = np.array([spending[year][code] * factors[year] for code in codes])
        row(str(year), codes, inhabitants, cost)
    codes_all, _, _ = elected_bodies.curve_data()
    row("2024, all 96 with own closing accounts", codes_all, inhabitants_all, cost_all)

    common = [code for code in spending[MEAN_YEARS[0]]
              if all(code in spending[year] and code in population[year] for year in MEAN_YEARS)]
    mean_cost = np.array([np.mean([spending[year][code] * factors[year] for year in MEAN_YEARS]) for code in common])
    mean_inhabitants = np.array([np.mean([population[year][code] for year in MEAN_YEARS]) for code in common])
    keep = mean_cost > 0
    row(f"mean {MEAN_YEARS[0]}-{MEAN_YEARS[-1]}", [c for c, k in zip(common, keep) if k], mean_inhabitants[keep], mean_cost[keep])

    out += ["", "bootstrap range 2024 (all 96, 5th to 95th percentile): "
            + "; ".join(f"{name} {low / 1e6:.2f} to {high / 1e6:.2f}" for name, (low, high) in ranges.items()),
            "outside the range: " + ("; ".join(beyond) if beyond else "none")]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "organ_years.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
