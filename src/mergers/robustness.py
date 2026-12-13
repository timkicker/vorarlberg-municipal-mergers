"""Sensitivity of the cost curve and the partitions.

1. the cost curve with other numbers of spline knots and with population weights, and the
   savings it gives the named partitions; a bootstrap of the size from which doubling saves
   less than 5 %
2. the curve from the Vorarlberg municipalities alone and an interaction in the joint model
3. Mittelberg taken out of its unit
4. a local search that moves single municipalities between units
5. what the voluntary rule (voluntary.py) leaves at the threshold of 2,000
6. core administration as a share of all spending, the scale factor and election types

Reads the cost data through costs.build, data/raw/gemhh_at_2000_2019.csv, gv_2020.json,
gv_2025.json and from data/derived administration_2016_2019.csv, cost_curve_net.csv,
travel_time_seat.csv, commuters_2024.csv and the inputs of regions.load_commuter_matrix and pareto.candidate_partitions.
Writes data/derived/robustness.txt.
"""

import collections
import csv
import json
import random
import sys

import networkx as nx
import numpy as np

from mergers import costs
from mergers import pareto
from mergers import regions
from mergers import voluntary
from mergers import paths

SEED = 12345
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at
# Keys of gv_YYYY.json, the municipal election results of the state of Vorarlberg (open data)
KEY_RESULTS = "ergebnisse"  # list of municipalities
KEY_COUNCIL_ELECTION = "gemeinderatswahl"  # council election block
KEY_MAYOR_ELECTION = "buergermeisterwahl"  # mayoral election block
KEY_MODE = "wahlart"  # election mode
NAMED = [
    "Threshold 1000",
    "Threshold 2000",
    "Threshold 3000",
    "Threshold 3500",
    "Threshold 5000",
    "Intramax k=19",
    "Intramax k=40",
    "official planning region",
    "official care management region",
    "official region",
    "official district",
]
SEARCH_STARTS = ["Threshold 2000", "Threshold 3500", "Threshold 5000", "Intramax k=19", "official planning region"]
GRID_POINTS = 400  # points of the log population grid on which curves are evaluated
N_BOOT = 2000  # bootstrap draws
SEARCH_STEPS = 6000  # proposed moves per local search
TOLERANCE = 1e-9  # aims closer than this count as equal in the local search
VOLUNTARY_LIMIT = 2000  # threshold of the voluntary rule in section 7
SMALL_MUNICIPALITY = 1000  # section 7 counts the municipalities below this
SMALL_PARTNER = 400  # a partner below this keeps its unit below 2,000 under the 20 % rule
REFERENCE_SIZE = 1000  # cost ratios are given against a municipality of this size
VORARLBERG = "8"  # state number, first digit of the municipality code
# Styrian effect on the net cost of the core administration -0.145 ("Main: net") over the cost curve
# prediction -0.255, both from styria.txt, as in pareto.py
STYRIAN_EFFECT = 0.145
CURVE_PREDICTION = 0.255
ELECTION_YEARS = (2020, 2025)


def cost_data() -> dict:
    """Log net cost per inhabitant and the covariates of the cost curve, municipalities with complete data."""
    usable = [row for row in costs.build() if row["complete"] and row["net"] > 0]
    return {
        "y": np.log(np.array([row["net"] / row["population"] for row in usable])),
        "x": np.log(np.array([row["population"] for row in usable])),
        "area": np.array([row["area_km2"] for row in usable]),
        "city": np.array([row["statutory_city"] for row in usable]),
        "state": np.array([row["state"] for row in usable]),
    }


def fit_curve(data: dict, spline_pieces: int, weighted: bool = False, extra: np.ndarray | None = None):
    """Least squares fit of the cost model, knots at quantiles of log population.

    weighted: weights by the square root of population; extra: one more regressor.
    """
    knots = np.quantile(data["x"], np.linspace(0, 1, spline_pieces + 1))
    X = costs.design(data, knots)  # regressors, statistics convention
    if extra is not None:
        X = np.column_stack([X, extra])
    weights = np.sqrt(np.exp(data["x"])) if weighted else np.ones(len(data["y"]))
    beta, *_ = np.linalg.lstsq(X * weights[:, None], data["y"] * weights, rcond=None)
    return beta, knots


def flat_from(log_curve: np.ndarray, grid: np.ndarray, saving_share: float) -> float:
    """Smallest population from which doubling the size saves less than saving_share per inhabitant."""
    gain = np.interp(grid + np.log(2), grid, log_curve, right=np.nan) - log_curve
    flat = np.where(gain > np.log(1 - saving_share))[0]
    return float(np.exp(grid[flat[0]])) if len(flat) else np.nan


def relative_cost(log_curve: np.ndarray, grid: np.ndarray, inhabitants: float) -> float:
    """Cost per inhabitant at the given size relative to REFERENCE_SIZE."""
    at_size = np.interp(np.log(inhabitants), grid, log_curve)
    at_reference = np.interp(np.log(REFERENCE_SIZE), grid, log_curve)
    return float(np.exp(at_size - at_reference))


def log_cost_on(grid: np.ndarray, log_curve: np.ndarray):
    """Log cost per inhabitant from a curve on grid, held constant outside the data."""

    def log_cost(population):
        return np.interp(np.log(population), grid, log_curve)

    return log_cost


def consecutive_labels(labels) -> list[int]:
    """Labels as consecutive integers, in order of first appearance."""
    numbers = {}
    return [numbers.setdefault(label, len(numbers)) for label in labels]


class Setting:
    """Partitions, costs and aims as in pareto.py and roads.py."""

    def __init__(self):
        self.rows, self.commuter_matrix, self.adjacency = regions.load_commuter_matrix()
        self.codes = [row["gkz"] for row in self.rows]
        self.names = [row[COL_MUNICIPALITY] for row in self.rows]
        self.municipality_count = len(self.codes)
        index = {code: position for position, code in enumerate(self.codes)}
        administration = {row["gkz"]: row for row in csv.DictReader((paths.DERIVED / "administration_2016_2019.csv").open(encoding="utf-8"))}
        self.pop = np.array([float(administration[code]["population"]) for code in self.codes])
        self.cost = np.array([float(administration[code]["net"]) for code in self.codes])
        self.gross = np.array([float(administration[code]["gross"]) for code in self.codes])
        self.drive_minutes = voluntary.read_travel_times(index)  # [from, to]
        flows = []
        for row in csv.DictReader((paths.DERIVED / "commuters_2024.csv").open(encoding="utf-8")):
            # only flows between Vorarlberg municipalities
            if row["to"] in index:
                flows.append((index[row["from_gkz"]], index[row["to"]], int(row["count"])))
        flow_from, flow_to, flow_count = zip(*flows)
        self.flow_from = np.array(flow_from)
        self.flow_to = np.array(flow_to)
        self.flow_count = np.array(flow_count)
        self.graph = nx.Graph()
        self.graph.add_nodes_from(range(self.municipality_count))
        self.graph.add_edges_from(self.adjacency)
        self.candidates, _ = pareto.candidate_partitions(self.rows, self.commuter_matrix, self.adjacency, self.pop, self.graph)
        self.per_year = pareto.annual_spending()
        # main curve as used in the paper, from cost_curve_net.csv
        self.curve = np.loadtxt(paths.DERIVED / "cost_curve_net.csv", delimiter=",", skiprows=1)

    def main_log_cost(self, population):
        """Log cost per inhabitant on the main curve, held constant outside its range."""
        return np.interp(np.log(population), np.log(self.curve[:, 0]), np.log(self.curve[:, 1]))

    def saving(self, labels, log_cost) -> float:
        """Saving on the given curve, scaled as in pareto.py."""
        labels = np.asarray(labels)
        total = 0.0
        for unit in np.unique(labels):
            members = np.where(labels == unit)[0]
            if len(members) > 1:
                total += np.sum(self.cost[members] * (1 - np.exp(log_cost(self.pop[members].sum()) - log_cost(self.pop[members]))))
        return total * pareto.SCALE_MAIN

    def travel(self, labels) -> float:
        """Mean drive minutes to the seat, the largest member, over all inhabitants."""
        labels = np.asarray(labels)
        total = 0.0
        for unit in np.unique(labels):
            members = np.where(labels == unit)[0]
            total += np.sum(self.pop[members] * self.drive_minutes[members, members[np.argmax(self.pop[members])]])
        return total / self.pop.sum()

    def commuters(self, labels) -> float:
        """Share of commuters between Vorarlberg municipalities who stay inside their unit."""
        labels = np.asarray(labels)
        return self.flow_count[labels[self.flow_from] == labels[self.flow_to]].sum() / self.flow_count.sum()

    def aims(self, labels) -> np.ndarray:
        """Saving, commuters inside and minus drive time, so that larger is better in each."""
        return np.array([self.saving(labels, self.main_log_cost), self.commuters(labels), -self.travel(labels)])


def bootstrap_sample(data: dict, rng) -> tuple[dict, np.ndarray]:
    draw = rng.integers(0, len(data["y"]), len(data["y"]))
    return {key: values[draw] for key, values in data.items()}, draw


def specification_band(data: dict, grid: np.ndarray, setting: Setting, rng) -> list[str]:
    """Section 3."""
    lines = ["1. specification band of the cost curve (net, factor 0.57 for E)"]
    lines.append("   variant | threshold 5 % | 3 % | 10 % | c500 | c3000 | c50000 | E m EUR: " + " | ".join(NAMED) + " | largest E of all candidates (share of spending)")
    # label, spline pieces (df), weighted by population
    specs = [(f"df {pieces}", pieces, False) for pieces in (3, 4, 5, 6, 8)] + [("df 4, weighted by population", 4, True)]
    for label, spline_pieces, weighted in specs:
        beta, knots = fit_curve(data, spline_pieces, weighted)
        log_curve = costs.curve(beta, grid, knots)
        log_cost = log_cost_on(grid, log_curve)
        savings = {name: setting.saving(setting.candidates[name], log_cost) for name in setting.candidates}
        best = max(savings, key=savings.get)
        lines.append(
            f"   {label:32} {flat_from(log_curve, grid, .05):7,.0f} {flat_from(log_curve, grid, .03):7,.0f}"
            f" {flat_from(log_curve, grid, .10):7,.0f}"
            f"  {relative_cost(log_curve, grid, 500):.2f} {relative_cost(log_curve, grid, 3000):.2f}"
            f" {relative_cost(log_curve, grid, 50000):.2f}  "
            + " ".join(f"{savings[name] / 1e6:6.2f}" for name in NAMED)
            + f"  {savings[best] / 1e6:.2f} ({savings[best] / setting.per_year:.2%}, {best})"
        )
    thresholds = []
    for _ in range(N_BOOT):
        sample, _ = bootstrap_sample(data, rng)
        beta, knots = fit_curve(sample, 4)
        sample_grid = np.linspace(sample["x"].min(), sample["x"].max(), GRID_POINTS)
        thresholds.append(flat_from(costs.curve(beta, sample_grid, knots), sample_grid, .05))
    lines.append(f"   bootstrap with knots set anew (df 4): threshold 95 % {np.nanpercentile(thresholds, 2.5):,.0f} to {np.nanpercentile(thresholds, 97.5):,.0f}")
    return lines


def vorarlberg_alone(data: dict, grid: np.ndarray, rng) -> list[str]:
    """Section 4."""
    in_vorarlberg = data["state"] == VORARLBERG
    vorarlberg_data = {key: values[in_vorarlberg] for key, values in data.items()}
    knots = np.quantile(vorarlberg_data["x"], [0, 1 / 3, 2 / 3, 1])

    def cost_ratios(sample):
        """c3000/c1000 and c500/c1000 from a fit with spline and log area only."""
        X = np.column_stack([np.ones(len(sample)), costs.natural_spline_basis(vorarlberg_data["x"][sample], knots), np.log(vorarlberg_data["area"][sample])])
        beta, *_ = np.linalg.lstsq(X, vorarlberg_data["y"][sample], rcond=None)

        def size_effect(inhabitants):
            return (costs.natural_spline_basis(np.atleast_1d(np.log(inhabitants)), knots) @ beta[1 : len(knots)])[0]

        return np.exp(size_effect(3000) - size_effect(1000)), np.exp(size_effect(500) - size_effect(1000))

    count = int(in_vorarlberg.sum())
    point = cost_ratios(np.arange(count))
    boot = np.array([cost_ratios(rng.integers(0, count, count)) for _ in range(N_BOOT)])
    lines = [
        f"\n2. Vorarlberg alone (n = {count}, spline df 3 and log area): c3000/c1000 {point[0]:.2f}"
        f" (95 % {np.percentile(boot[:, 0], 2.5):.2f} to {np.percentile(boot[:, 0], 97.5):.2f}),"
        f" c500/c1000 {point[1]:.2f} ({np.percentile(boot[:, 1], 2.5):.2f} to {np.percentile(boot[:, 1], 97.5):.2f})"
    ]
    interaction = in_vorarlberg * data["x"]
    beta_interaction, _ = fit_curve(data, 4, extra=interaction)
    boot_interaction = []
    for _ in range(N_BOOT):
        sample, draw = bootstrap_sample(data, rng)
        boot_interaction.append(fit_curve(sample, 4, extra=interaction[draw])[0][-1])
    lines.append(
        f"   joint model, Vorarlberg x log population: {beta_interaction[-1]:+.3f}"
        f" (95 % {np.percentile(boot_interaction, 2.5):+.3f} to {np.percentile(boot_interaction, 97.5):+.3f})"
    )
    beta, knots = fit_curve(data, 4)
    joint = costs.curve(beta, grid, knots)
    lines.append(f"   joint for comparison: c3000/c1000 {relative_cost(joint, grid, 3000):.2f}, c500/c1000 {relative_cost(joint, grid, 500):.2f}")
    return lines


def mittelberg_alone(setting: Setting) -> list[str]:
    """Section 5."""
    mittelberg = setting.names.index("Mittelberg")
    lines = ["\n3. Mittelberg as a unit of its own: variant | E before | E after | T before | T after | seat of the unit with Mittelberg before"]
    for name in NAMED:
        labels = np.asarray(consecutive_labels(setting.candidates[name]))
        members = np.where(labels == labels[mittelberg])[0]
        seat = setting.names[members[np.argmax(setting.pop[members])]]
        without = labels.copy()
        without[mittelberg] = -1
        rest = [member for member in members if member != mittelberg]
        contiguous = not rest or nx.is_connected(setting.graph.subgraph(rest))
        log_cost = setting.main_log_cost
        lines.append(
            f"   {name:34} {setting.saving(labels, log_cost) / 1e6:5.2f} {setting.saving(without, log_cost) / 1e6:5.2f}"
            f"  {setting.travel(labels):5.2f} {setting.travel(without):5.2f}  {seat}{'' if contiguous else ' (rest not contiguous)'}"
        )
    return lines


def local_search(setting: Setting, start: str, rng: random.Random) -> str:
    """Move single municipalities to a neighbouring unit while no aim gets worse than at the start
    or at the current state and one gets better."""
    graph = setting.graph
    first = np.asarray(consecutive_labels(setting.candidates[start]))
    first_aims = setting.aims(first)
    labels = first.copy()
    current = first_aims.copy()
    for _ in range(SEARCH_STEPS):
        municipality = rng.randrange(setting.municipality_count)
        other_units = sorted({labels[neighbour] for neighbour in graph[municipality] if labels[neighbour] != labels[municipality]})
        if not other_units:
            continue
        # the unit left behind has to stay connected
        rest = [other for other in range(setting.municipality_count) if labels[other] == labels[municipality] and other != municipality]
        if rest and not nx.is_connected(graph.subgraph(rest)):
            continue
        proposal = labels.copy()
        proposal[municipality] = rng.choice(other_units)
        proposal_aims = setting.aims(proposal)
        if np.all(proposal_aims >= first_aims - TOLERANCE) and np.all(proposal_aims >= current - TOLERANCE) and np.any(proposal_aims > current + TOLERANCE):
            labels = proposal
            current = proposal_aims
    beats = bool(np.all(current >= first_aims - TOLERANCE) and np.any(current > first_aims + TOLERANCE))
    moved = [setting.names[position] for position in range(setting.municipality_count) if labels[position] != first[position]]
    return (
        f"   {start:24} {first_aims[0] / 1e6:5.2f} {first_aims[1]:.3f} {-first_aims[2]:5.2f}"
        f" | {current[0] / 1e6:5.2f} {current[1]:.3f} {-current[2]:5.2f} | {'yes' if beats else 'no'} | {len(moved)} {moved[:6]}"
    )


def voluntary_at_2000(setting: Setting) -> list[str]:
    """Section 7."""
    pop = setting.pop

    def acceptable(members):
        return voluntary.acceptable(members, pop, setting.drive_minutes, *voluntary.MAIN_CONDITION)

    labels, _ = voluntary.voluntary_threshold_rule(setting.commuter_matrix, setting.adjacency, pop, VOLUNTARY_LIMIT, acceptable)
    labels = np.asarray(labels)
    units = [np.where(labels == unit)[0] for unit in np.unique(labels)]
    small = [members for members in units if pop[members].sum() < VOLUNTARY_LIMIT]
    merged_small = [members for members in small if len(members) > 1]
    small_municipalities = np.where(pop < SMALL_MUNICIPALITY)[0]
    with_partner = [i for i in small_municipalities if (labels == labels[i]).sum() > 1]
    lines = [
        f"\n5. voluntary, threshold 2000, 20 % and 15 min: {len(small)} units below 2000,"
        f" of these {len(merged_small)} mergers, {len(small) - len(merged_small)} alone"
    ]
    for members in sorted(small, key=lambda members: pop[members].sum()):
        lines.append(f"   {pop[members].sum():6,.0f} inhabitants: " + ", ".join(f"{setting.names[i]} ({pop[i]:,.0f})" for i in members))
    lines.append(f"   municipalities below 1000: {len(small_municipalities)}, of these with a partner {len(with_partner)}")
    lines.append(
        "   arithmetic limit: a partner with p inhabitants must make up at least 20 %, so the unit has at most 5 p."
        " Below 400 inhabitants every unit with it stays below 2000."
    )
    with_small_partner = [members for members in units if pop[members].min() < SMALL_PARTNER and len(members) > 1]
    reaching = sum(pop[members].sum() >= VOLUNTARY_LIMIT for members in with_small_partner)
    lines.append(f"   units with a partner below 400: {len(with_small_partner)}, of these from 2000: {reaching}")
    return lines


def shares_and_elections(setting: Setting) -> list[str]:
    """Section 8."""
    in_vorarlberg = np.array([code.startswith(VORARLBERG) for code in setting.codes])
    net = setting.cost[in_vorarlberg].sum()
    gross = setting.gross[in_vorarlberg].sum()
    per_year = setting.per_year
    lines = [
        f"\n6. core administration Vorarlberg 2016-2019, annual mean: net {net / 1e6:.1f} m EUR = {net / per_year:.1%},"
        f" gross {gross / 1e6:.1f} m EUR = {gross / per_year:.1%} of spending ({per_year / 1e6:,.1f} m EUR)"
    ]
    effect_percent = np.expm1(-STYRIAN_EFFECT)
    prediction_percent = np.expm1(-CURVE_PREDICTION)
    lines.append(
        f"   factor as ratio of the percentages: {effect_percent:.3f} / {prediction_percent:.3f} = {effect_percent / prediction_percent:.2f},"
        f" as ratio of the log values {STYRIAN_EFFECT / CURVE_PREDICTION:.2f}"
    )
    for year in ELECTION_YEARS:
        results = json.loads((paths.RAW / f"gv_{year}.json").read_text(encoding="utf-8-sig"))[KEY_RESULTS]
        council = collections.Counter(result[KEY_COUNCIL_ELECTION][KEY_MODE] for result in results)
        # some municipalities have no mayoral election block
        mayor = collections.Counter((result.get(KEY_MAYOR_ELECTION) or {}).get(KEY_MODE) for result in results)
        lines.append(f"   election types {year}: municipal council {dict(council)}, mayor {dict(mayor)}")
    return lines


def main() -> None:
    data = cost_data()
    grid = np.linspace(data["x"].min(), data["x"].max(), GRID_POINTS)
    setting = Setting()
    # one generator for the bootstraps of sections 3 and 4, in this order
    rng = np.random.default_rng(SEED)
    lines = specification_band(data, grid, setting, rng)
    lines += vorarlberg_alone(data, grid, rng)
    lines += mittelberg_alone(setting)
    lines.append("\n4. local search, 6000 steps: start | E F T at the start | E F T at the end | beats the start | moved municipalities")
    search_rng = random.Random(SEED)
    for start in SEARCH_STARTS:
        lines.append(local_search(setting, start, search_rng))
    lines += voluntary_at_2000(setting)
    lines += shares_and_elections(setting)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "robustness.txt").write_text(text.strip() + "\n")


if __name__ == "__main__":
    sys.exit(main())
