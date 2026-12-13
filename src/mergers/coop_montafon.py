"""Core administration costs of the Montafon municipalities before and after their joint finance
administration (August 2017), against the other Vorarlberg municipalities.

A difference in differences on log net and gross core administration per inhabitant, with
municipality fixed effects and year effects per size third, checked against placebo groups of
control municipalities, and an event study around 2016.

Reads the accounts through styria.core_costs_and_population and
data/derived/pareto_partitions.csv. Writes data/derived/coop_montafon.txt.
"""

import csv
import sys

import numpy as np

from mergers import styria
from mergers import paths

# styria.core_costs_and_population reads the years in styria.YEARS; here it has to read 2010 to 2019
styria.YEARS = tuple(range(2010, 2020))
YEARS = tuple(year for year in styria.YEARS if year != 2017)  # 2017 is the year of the change and left out
POST = (2018, 2019)  # the first two full years of the joint administration
BASE = 2016  # reference year of the event study
REF = 2016  # year of the population that sets the size thirds and the size limit
TREATED = {
    "Bartholomäberg",
    "Gaschurn",
    "Lorüns",
    "St. Anton im Montafon",
    "St. Gallenkirch",
    "Schruns",
    "Silbertal",
    "Tschagguns",
    "Vandans",
}
LEFT_OUT = "Stallehr"
MAX_CONTROL_POPULATION = 10000  # controls are municipalities under 10,000 inhabitants
N_PERM = 2000  # placebo draws
SEED = 12345
NET = 0  # position of the net core cost in styria.CoreYear
GROSS = 1  # position of the gross core cost


def design(units: list, column: int, years: tuple):
    """Outcome, year x size third dummies, unit index and year for each unit-year row.

    The outcome is log cost per inhabitant; the first year is left out of the dummies.
    """
    year_count = len(years)
    unit_index = np.repeat(np.arange(len(units)), year_count)
    year = np.tile(np.array(years), len(units))
    y = np.log(np.concatenate([[unit["core"][t][column] / unit["core"][t].population for t in years] for unit in units]))
    group = np.repeat([unit["group"] for unit in units], year_count)
    fixed_effects = [((group == size_third) & (year == t)).astype(float) for size_third in sorted(set(group)) for t in years[1:]]
    return y, fixed_effects, unit_index, year


def did(us: list, treated: np.ndarray, col: int) -> float:
    """Effect of being treated in the POST years."""
    y, fixed_effects, unit_index, year = design(us, col, YEARS)
    treated_rows = np.repeat(treated.astype(float), len(YEARS))
    X = np.column_stack([treated_rows * np.isin(year, POST)] + fixed_effects)  # regressors, statistics convention
    return styria.twfe(y, X, unit_index)[0]


def event(us: list, treated: np.ndarray, col: int) -> list:
    """Effect of being treated in each year against BASE."""
    y, fixed_effects, unit_index, year = design(us, col, YEARS)
    treated_rows = np.repeat(treated.astype(float), len(YEARS))
    event_years = [t for t in YEARS if t != BASE]
    X = np.column_stack([treated_rows * (year == t) for t in event_years] + fixed_effects)  # regressors, statistics convention
    return list(zip(event_years, styria.twfe(y, X, unit_index)[: len(event_years)]))


def panel_units() -> list[dict]:
    """Municipalities with full data and positive net cost in every year, with their size third."""
    costs, pop = styria.core_costs_and_population()
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8"))}
    units = []
    for code, name in sorted(names.items()):
        complete = all((code, year) in pop and (code, year) in costs for year in styria.YEARS)
        if name == LEFT_OUT or not complete:
            continue
        if pop[(code, REF)] >= MAX_CONTROL_POPULATION and name not in TREATED:
            continue
        values = {year: styria.core_year(costs, pop, code, year) for year in styria.YEARS}
        # the log needs a positive net cost
        if all(value.net > 0 for value in values.values()):
            units.append({"id": code, "name": name, "core": values, "treated": name in TREATED})
    thirds = np.quantile([unit["core"][REF].population for unit in units], [1 / 3, 2 / 3])
    for unit in units:
        unit["group"] = int(np.searchsorted(thirds, unit["core"][REF].population))
    return units


def main() -> None:
    units = panel_units()
    treated = np.array([unit["treated"] for unit in units])
    controls = np.where(~treated)[0]
    missing = sorted(TREATED - {unit["name"] for unit in units if unit["treated"]})
    out = [
        "Joint finance administration Montafon 2017: core administration before and after (coop_montafon.py)",
        f"municipalities {len(units)}, treated {int(treated.sum())}, missing among the treated: {missing or 'none'}",
        "years 2010-2016 and 2018-2019 (2017 left out), municipality FE and year x size third 2016",
        "",
    ]
    rng = np.random.default_rng(SEED)
    for column, label in ((NET, "net"), (GROSS, "gross")):
        effect = did(units, treated, column)
        # placebo: as many controls as treated, drawn at random, play the treated
        placebo = []
        for _ in range(N_PERM):
            fake = np.zeros(len(units), bool)
            fake[rng.choice(controls, int(treated.sum()), replace=False)] = True
            placebo.append(did(units, fake, column))
        placebo = np.array(placebo)
        out.append(
            f"core administration {label}, log per inhabitant: effect {effect:+.3f}; placebo effects 2.5-97.5 % [{np.percentile(placebo, 2.5):+.3f}, "
            f"{np.percentile(placebo, 97.5):+.3f}]; share |placebo| >= |effect| {np.mean(np.abs(placebo) >= abs(effect)):.3f}"
        )
        out.append("  event study, reference 2016: " + ", ".join(f"{year} {value:+.3f}" for year, value in event(units, treated, column)))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "coop_montafon.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
