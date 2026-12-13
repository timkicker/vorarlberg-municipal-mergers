"""Spending on elected bodies (sub-section 000) in Vorarlberg and the saving per set of merged units.

Net spending on sub-section 000 in the closing accounts 2024 is related to population with the
curve of organ_curve.py. For each partition the saving is the sum of the predicted costs of
the merging municipalities minus the predicted cost of the merged unit.

Reads data/raw/offenerhaushalt/offenerhaushalt_*_2024_ra_fhh_gemeinde.csv,
data/derived/municipal_accounts_pdf_2024.csv, data/derived/pareto_partitions.csv and
data/derived/fag_units.csv, and the population through base_amount.fag_population.
Writes data/derived/elected_bodies.txt and elected_bodies_by_municipality.csv.
"""

import collections
import csv
import dataclasses
import sys

import numpy as np

from mergers import base_amount
from mergers import municipal_accounts_pdf
from mergers import organ_curve
from mergers import personnel
from mergers import styria
from mergers import styria_control
from mergers import styria_outcomes
from mergers import paths

# size classes by inhabitants, bounds inclusive
CLASSES = ((0, 1000), (1001, 2000), (2001, 5000), (5001, 10000), (10001, 10**9))
OPEN_TOP = 10**9  # upper bound of the last class, printed as "more"
MUNICIPALITIES = 96  # municipalities of Vorarlberg

# columns of the closing account files of offenerhaushalt.at
COL_MVAG = "Mvag"  # MVAG code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_VALUE = "Wert"  # amount
SUBSECTION_ELECTED_BODIES = "000"
MVAG_SPENDING = "32"  # first two digits of the MVAG code, counted as spending
MVAG_REVENUE = "31"  # first two digits of the MVAG code, counted as revenue


def net_spending_elected_bodies(year: int = 2024, with_pdf: bool = True) -> dict:
    """Net spending on sub-section 000 per municipality code, from the offenerhaushalt files of one year.

    For 2024 the eight municipalities without a file come from their own closing accounts
    (municipal_accounts_pdf.py), unless with_pdf is false.
    """
    out = {}
    pattern = f"offenerhaushalt_*_{year}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        net = 0.0
        with open(path, encoding="utf-8-sig") as file:
            for row in csv.DictReader(file, delimiter=";"):
                if row[COL_SUBSECTION] != SUBSECTION_ELECTED_BODIES:
                    continue
                mvag_group = row[COL_MVAG][:2]
                if mvag_group == MVAG_SPENDING:
                    net += personnel.parse_number(row[COL_VALUE])
                elif mvag_group == MVAG_REVENUE:
                    net -= personnel.parse_number(row[COL_VALUE])
        municipality_code = path.name.split("_")[1]
        out[municipality_code] = net
    if with_pdf and year == municipal_accounts_pdf.YEAR:
        for municipality_code, cells in municipal_accounts_pdf.cash_table().items():
            out.setdefault(municipality_code, municipal_accounts_pdf.net_operating(cells, [SUBSECTION_ELECTED_BODIES]))
    return out


def size_class_lines(inhabitants: np.ndarray, spending: np.ndarray) -> list[str]:
    lines = ["1. euros per inhabitant by size class: municipalities | median per inhabitant | total per inhabitant | median per municipality"]
    for lower, upper in CLASSES:
        in_class = (inhabitants >= lower) & (inhabitants <= upper)
        if not in_class.any():
            continue
        upper_label = upper if upper < OPEN_TOP else "more"
        class_spending = spending[in_class]
        class_inhabitants = inhabitants[in_class]
        lines.append(f"  {lower}-{upper_label} | {in_class.sum()} | {np.median(class_spending / class_inhabitants):.1f} | "
                     f"{class_spending.sum() / class_inhabitants.sum():.1f} | {np.median(class_spending):,.0f}")
    return lines


def curve_data(with_pdf: bool = True) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Codes, inhabitants (FAG population 2024) and net spending on 000 of the municipalities the curve is fitted on."""
    net_spending = net_spending_elected_bodies(with_pdf=with_pdf)
    population = base_amount.fag_population(2024)
    # the curve is fitted in logs, which needs positive spending
    codes = [code for code in net_spending if code in population and net_spending[code] > 0]
    inhabitants = np.array([population[code] for code in codes], dtype=float)
    spending = np.array([net_spending[code] for code in codes])
    return codes, inhabitants, spending


@dataclasses.dataclass
class OrganSaving:
    """Saving on elected bodies of one partition, EUR per year."""
    point: float  # piecewise curve fitted on all municipalities
    low: float  # 5th percentile of the bootstrap
    high: float  # 95th percentile of the bootstrap
    log_log: float  # variant: one straight line in logs
    smearing: float  # variant: piecewise curve lifted from the typical to the mean cost


def organ_savings(partitions: dict[str, list[list[float]]], with_pdf: bool = True) -> dict[str, OrganSaving]:
    """Partition -> saving on elected bodies; a partition is a list of units, a unit a list of member populations."""
    _, inhabitants, spending = curve_data(with_pdf)
    piecewise = organ_curve.fit(inhabitants, spending)
    log_log = organ_curve.fit(inhabitants, spending, knots=())
    smearing = organ_curve.fit(inhabitants, spending, smearing=True)
    draws = organ_curve.bootstrap_savings(inhabitants, spending, partitions)
    out = {}
    for name, units in partitions.items():
        low, high = organ_curve.interval(draws[name])
        out[name] = OrganSaving(organ_curve.partition_saving(piecewise, units), low, high,
                                organ_curve.partition_saving(log_log, units), organ_curve.partition_saving(smearing, units))
    return out


def partition_populations(population: dict) -> dict[str, list[list[float]]]:
    """Partition -> units -> member populations, for the partitions in fag_units.csv."""
    with open(paths.DERIVED / "pareto_partitions.csv") as file:
        code_by_name = {row["municipality"]: row["gkz"] for row in csv.DictReader(file)}
    partitions = collections.defaultdict(list)
    with open(paths.DERIVED / "fag_units.csv") as file:
        for row in csv.DictReader(file):
            partitions[row["partition"]].append([population[code_by_name[member]] for member in row["members"].split(";")])
    return dict(partitions)


def influence_lines(codes: list[str], inhabitants: np.ndarray, spending: np.ndarray,
                    partitions: dict[str, list[list[float]]], names: dict) -> list[str]:
    """For each partition, the municipality whose removal changes the saving most."""
    full = {name: organ_curve.partition_saving(organ_curve.fit(inhabitants, spending), units) for name, units in partitions.items()}
    largest = {name: (0.0, "") for name in partitions}
    for left_out in range(len(codes)):
        keep = np.arange(len(codes)) != left_out
        curve = organ_curve.fit(inhabitants[keep], spending[keep])
        for name, units in partitions.items():
            change = organ_curve.partition_saving(curve, units) - full[name]
            if abs(change) > abs(largest[name][0]):
                largest[name] = (change, names[codes[left_out]])
    return [f"{name} | {full[name] / 1e6:.2f} | {names_change[1]} | {names_change[0] / 1e6:+.2f} | {names_change[0] / full[name]:+.1%}"
            for name, names_change in largest.items()]


def write_table(codes: list[str], inhabitants: np.ndarray, spending: np.ndarray, names: dict, from_pdf: set) -> None:
    """One row per municipality: population, net spending on 000, where the figure comes from, fitted curve."""
    piecewise = organ_curve.fit(inhabitants, spending)
    with open(paths.DERIVED / "elected_bodies_by_municipality.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["gkz", "municipality", "inhabitants", "net_spending_000", "fitted_piecewise", "source"])
        for code, n, cost in sorted(zip(codes, inhabitants, spending), key=lambda row: row[1]):
            source = "closing accounts of the municipality" if code in from_pdf else "offenerhaushalt.at"
            writer.writerow([code, names[code], int(n), f"{cost:.2f}", f"{piecewise(n):.2f}", source])


def main() -> None:
    with open(paths.DERIVED / "pareto_partitions.csv") as file:
        names = {row["gkz"]: row["municipality"] for row in csv.DictReader(file)}
    population = base_amount.fag_population(2024)
    all_spending = net_spending_elected_bodies()
    from_pdf = set(all_spending) - set(net_spending_elected_bodies(with_pdf=False))
    codes, inhabitants, spending = curve_data()
    lines = ["Elected bodies (sub-section 000) in Vorarlberg, closing accounts 2024, net (elected_bodies.py)",
             f"municipalities with accounts and population: {len(codes)} of {MUNICIPALITIES} "
             f"({len(from_pdf)} from their own closing accounts); 000 net at or below zero: {sum(1 for v in all_spending.values() if v <= 0)}", ""]
    lines += size_class_lines(inhabitants, spending)

    slopes = organ_curve.segment_slopes(inhabitants, spending)
    bounds = ["below 1,000", "1,000 to 2,000", "2,000 to 5,000", "above 5,000"]
    smearing_factor = organ_curve.fit(inhabitants, spending, smearing=True)(1000) / organ_curve.fit(inhabitants, spending)(1000)
    lines += ["", "2. curve: log cost on log inhabitants, bending at " + ", ".join(f"{knot:,}" for knot in organ_curve.KNOTS),
              "   slope per segment (per cent more cost per per cent more inhabitants): "
              + ", ".join(f"{bound} {slope:.3f}" for bound, slope in zip(bounds, slopes)),
              f"   variant one straight line in logs: elasticity {organ_curve.elasticity(inhabitants, spending):.3f}",
              f"   smearing factor (mean over typical cost): {smearing_factor:.3f}"]
    _, inhabitants_88, spending_88 = curve_data(with_pdf=False)
    lines += [f"   only the {len(inhabitants_88)} with an offenerhaushalt.at file: slopes "
              + ", ".join(f"{slope:.3f}" for slope in organ_curve.segment_slopes(inhabitants_88, spending_88))
              + f", elasticity {organ_curve.elasticity(inhabitants_88, spending_88):.3f}", ""]

    partitions = partition_populations(population)
    savings = organ_savings(partitions)
    savings_88 = organ_savings(partitions, with_pdf=False)
    lines += [f"3. saving per partition, m euros per year, units of at least two municipalities; range = bootstrap "
              f"{organ_curve.LOWER_PERCENTILE}th to {organ_curve.UPPER_PERCENTILE}th percentile, {organ_curve.DRAWS} draws",
              "partition | units | municipalities in them | inhabitants in them | piecewise | range | per inhabitant | "
              "log-log | smearing | only the 88"]
    for name, units in partitions.items():
        merged = [members for members in units if len(members) > 1]
        people = sum(sum(members) for members in merged)
        saving = savings[name]
        lines.append(f"{name} | {len(merged)} | {sum(len(members) for members in merged)} | {people:,.0f} | "
                     f"{saving.point / 1e6:.2f} | {saving.low / 1e6:.2f} to {saving.high / 1e6:.2f} | {saving.point / people:.1f} | "
                     f"{saving.log_log / 1e6:.2f} | {saving.smearing / 1e6:.2f} | {savings_88[name].point / 1e6:.2f}")
    largest_unit = max(sum(members) for units in partitions.values() for members in units)
    lines.append(f"largest unit {largest_unit:,.0f} inhabitants, largest municipality in the data {inhabitants.max():,.0f}: "
                 "units above that lie outside the data")
    lines.append("largest merged unit per partition: " + ", ".join(
        f"{name} {max(sum(members) for members in units if len(members) > 1):,.0f}" for name, units in partitions.items()))

    lines += ["", "4. influence of single municipalities: curve fitted without each one in turn",
              "partition | saving m | municipality with the largest effect | change m | change"]
    lines += influence_lines(codes, inhabitants, spending, partitions, names)

    styria_saving = styria_control.weighted_000_savings()[("with 2014", styria_outcomes.STYRIAN_CONTROL)]
    lines += ["", f"5. Styria, measured saving against the Styrian controls, weighted by inhabitants: {styria_saving:.1f} euros "
              f"per inhabitant at prices of {styria.POST[0]} to {styria.POST[-1]} (styria_control.txt part 5); "
              "in 2024 prices next to the curves in organs_styria.txt"]
    write_table(codes, inhabitants, spending, names, from_pdf)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "elected_bodies.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
