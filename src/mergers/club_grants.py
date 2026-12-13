"""Grants to non-profit organisations per inhabitant by size in 2024 and the cost of levelling up after a merger.

Levelling up: after a merger every predecessor gets as much per inhabitant as
the most generous one gave before. Part 4 gives the slope of grants per inhabitant on
population in logs, with a bootstrap range over municipalities.

Reads the offenerhaushalt.at closing accounts 2024, data/raw/bevstand_2024.csv
and data/derived/pareto_partitions.csv.
Writes data/derived/club_grants.txt.
"""

import collections
import csv
import statistics
import sys

import numpy as np
import scipy.stats

from mergers import debt
from mergers import fag
from mergers import organ_curve
from mergers import paths

ACCOUNTS = ("757", "777")
ACCOUNT_CURRENT = "757"  # current transfers, without one-off capital transfers
NARROW = ("2", "3")  # first digit of the sub-sections counted in the narrow sense
CLASSES = ((0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, float("inf")))
CUTS = ("Threshold 3500", "Threshold 5000")
TOP_UNITS = 3
# columns of the closing account files of offenerhaushalt.at
COL_MUNICIPALITY_CODE = "Gemeindekennziffer"  # municipality code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_VALUE = "Wert"  # amount


def quartiles(values):
    """First quartile, median and third quartile; a single value (or zero) stands for all three."""
    values = sorted(values)
    if len(values) < 2:
        if values:
            return (values[0],) * 3
        return (0.0,) * 3
    first, _, third = statistics.quantiles(values, n=4)
    return first, statistics.median(values), third


def load(accounts=ACCOUNTS) -> tuple[dict, dict]:
    """Grants on the given accounts by municipality code: (narrow, wide)."""
    narrow = collections.defaultdict(float)
    wide = collections.defaultdict(float)
    pattern = "offenerhaushalt_*_2024_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row[COL_ACCOUNT] not in accounts:
                    continue
                municipality_code = row[COL_MUNICIPALITY_CODE]
                value = debt.parse_decimal(row[COL_VALUE])
                wide[municipality_code] += value
                if row[COL_SUBSECTION][:1] in NARROW:
                    narrow[municipality_code] += value
                narrow.setdefault(municipality_code, 0.0)
    return narrow, wide


def class_label(low: float, high: float) -> str:
    if high == float("inf"):
        return f"from {low:,}"
    return f"{low:,} to under {high:,}"


def main() -> None:
    pop = fag.load_population()
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    name = {row["gkz"]: row["municipality"] for row in rows}
    narrow, wide = load()
    have = set(wide) & set(name)
    missing = sorted(name[code] for code in name if code not in have)
    out = ["Grants to clubs 2024, accounts 757 and 777 (club_grants.py)", "",
           f"municipalities with data: {len(have)}, without: {len(missing)} ({', '.join(missing)})", "",
           f"total for the state (only municipalities with data): narrow {sum(narrow[code] for code in have) / 1e6:.2f} m, "
           f"wide {sum(wide[code] for code in have) / 1e6:.2f} m EUR", "",
           "1. Per inhabitant by size (quartile 1 / median / quartile 3)", "  Class | municipalities | narrow | wide"]
    for low, high in CLASSES:
        members = [code for code in have if low <= pop[code] < high]
        narrow_quartiles = quartiles([narrow[code] / pop[code] for code in members])
        wide_quartiles = quartiles([wide[code] / pop[code] for code in members])
        cells = " | ".join(f"{first:,.0f} / {median:,.0f} / {third:,.0f}"
                           for first, median, third in (narrow_quartiles, wide_quartiles))
        out.append(f"  {class_label(low, high)} | {len(members)} | " + cells)
    out += level_up(rows, pop, have, narrow, "2. Levelling up (narrow), extra costs per year")
    current, _ = load((ACCOUNT_CURRENT,))
    out += level_up(rows, pop, have, current, "3. The same with account 757 only (current, without one-off capital transfers)")
    out += slope_lines(pop, have, narrow, wide)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "club_grants.txt").write_text(text + "\n")


def slope_lines(pop, have, narrow, wide) -> list:
    """Slope of log grants per inhabitant on log inhabitants with a bootstrap range, and the rank correlation."""
    out = ["", "4. Slope of log grants per inhabitant on log inhabitants (only grants above zero), bootstrap "
           f"{organ_curve.LOWER_PERCENTILE}th to {organ_curve.UPPER_PERCENTILE}th percentile, {organ_curve.DRAWS} draws; "
           "rank correlation over all municipalities with data",
           "  Sense | municipalities above zero | at zero | slope | range | Spearman"]
    codes = sorted(have)
    for sense, grants in (("narrow", narrow), ("wide", wide)):
        positive = [code for code in codes if grants[code] > 0]
        zero = [code for code in codes if grants[code] <= 0]
        log_n = np.log([pop[code] for code in positive])
        log_y = np.log([grants[code] / pop[code] for code in positive])
        slope = float(np.polyfit(log_n, log_y, 1)[0])
        rng = np.random.default_rng(organ_curve.SEED)
        draws = np.empty(organ_curve.DRAWS)
        for draw in range(organ_curve.DRAWS):
            sample = rng.integers(0, len(positive), len(positive))
            draws[draw] = np.polyfit(log_n[sample], log_y[sample], 1)[0]
        low, high = organ_curve.interval(draws)
        rho = scipy.stats.spearmanr([pop[code] for code in codes], [grants[code] / pop[code] for code in codes])[0]
        out.append(f"  {sense} | {len(positive)} | {len(zero)} | {slope:+.3f} | {low:+.3f} to {high:+.3f} | {rho:+.3f}")
    return out


def level_up(rows, pop, have, narrow, title) -> list:
    """Extra cost per partition if every member of a merged unit is raised to the highest grant per inhabitant."""
    out = ["", title, "  Partition | units with merger | computed | without data | extra costs m | largest units (m)"]
    for cut in CUTS:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        merged = [(unit, members) for unit, members in units.items() if len(members) > 1]
        computed = []
        extra = 0.0
        for unit, members in merged:
            if not all(code in have for code in members):
                continue
            highest = max(narrow[code] / pop[code] for code in members)
            added = sum(highest * pop[code] - narrow[code] for code in members)
            extra += added
            computed.append((added, unit))
        largest = ", ".join(f"{unit} {added / 1e6:.2f}" for added, unit in sorted(computed, reverse=True)[:TOP_UNITS])
        out.append(f"  {cut} | {len(merged)} | {len(computed)} | {len(merged) - len(computed)} | {extra / 1e6:.2f} | {largest}")
    return out


if __name__ == "__main__":
    sys.exit(main())
