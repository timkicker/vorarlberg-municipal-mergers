"""Merged and unmerged Styrian municipalities of the same size, 2020 to 2024.

For each year and pooled over the years, the log of net spending on elected bodies (sub-section
000), on the office (010) and on both is fitted on the piecewise curve of organ_curve.py plus an
indicator for the units merged in 2015. The indicator compares merged units with unmerged ones
of the same size; mergers were not random, so this is a comparison and not an effect. Pooled
fits add year effects, so prices drop out. Units and merger status as in styria_outcomes.py.

Reads data/raw/offenerhaushalt_styria/, data/raw/bevstand_YEAR.csv and the inputs of
styria_outcomes.py. Writes data/derived/styria_long_run.txt.
"""

import collections
import csv
import sys

import numpy as np

from mergers import organ_curve
from mergers import paths
from mergers import styria_outcomes
from mergers import styria_transfers_2024

YEARS = styria_transfers_2024.NEW
SPENDING, RECEIPTS = "32", "31"
OUTCOMES = (("elected bodies (000)", ("000",)), ("office (010)", ("010",)), ("both (000 and 010)", ("000", "010")))


def net_spending() -> dict:
    """(municipality code, year) -> sub-section -> net operating spending, EUR."""
    out = collections.defaultdict(collections.Counter)
    for path in sorted(styria_transfers_2024.OH.glob("offenerhaushalt_*_ra_fhh_statistik_at.csv")):
        _, code, year, *_ = path.name.split("_")
        with path.open(encoding="utf-8") as handle:
            for row in csv.DictReader(handle, delimiter=";"):
                assert row[styria_transfers_2024.COL_MUN_CODE] == code and row[styria_transfers_2024.COL_YEAR] == year, path.name
                subsection = row[styria_transfers_2024.COL_SUBSECTION]
                if subsection not in ("000", "010"):
                    continue
                group = row[styria_transfers_2024.COL_MVAG][:2]
                value = styria_transfers_2024.number(row[styria_transfers_2024.COL_VALUE])
                if group == SPENDING:
                    out[(code, int(year))][subsection] += value
                elif group == RECEIPTS:
                    out[(code, int(year))][subsection] -= value
    return out


def fit_indicator(rows: list[tuple], pooled: bool) -> float:
    """Coefficient of the merger indicator; rows are (code, year, inhabitants, cost, merged)."""
    inhabitants = np.array([row[2] for row in rows])
    columns = [organ_curve.design(inhabitants), np.array([[float(row[4])] for row in rows])]
    if pooled:
        columns.append(np.array([[float(row[1] == year) for year in YEARS[1:]] for row in rows]))
    X = np.hstack(columns)
    coefficients, *_ = np.linalg.lstsq(X, np.log([row[3] for row in rows]), rcond=None)
    return float(coefficients[organ_curve.design(inhabitants[:1]).shape[1]])


def bootstrap(rows: list[tuple], pooled: bool, rng) -> tuple[float, float]:
    """95 % interval of the indicator, drawing municipalities with all their years."""
    by_code = collections.defaultdict(list)
    for row in rows:
        by_code[row[0]].append(row)
    codes = sorted(by_code)
    draws = np.empty(organ_curve.DRAWS)
    for i in range(organ_curve.DRAWS):
        sample = [row for pick in rng.integers(0, len(codes), len(codes)) for row in by_code[codes[pick]]]
        draws[i] = fit_indicator(sample, pooled)
    low, high = np.percentile(draws, [2.5, 97.5])
    return float(low), float(high)


def main() -> None:
    styrian, _ = styria_outcomes.units()
    merged = {unit["id"]: unit["treated"] for unit in styrian}
    net = net_spending()
    populations = {year: styria_transfers_2024.population(year) for year in YEARS}
    unknown = sorted({code for code, _ in net if code not in merged})
    rng = np.random.default_rng(organ_curve.SEED)
    out = ["Merged against unmerged Styrian units of the same size, 2020 to 2024 (styria_long_run.py)",
           f"units of 2015 as in styria_outcomes.py ({len(merged)}, {sum(merged.values())} merged); "
           f"files without such a unit, left out: {', '.join(unknown) or 'none'}",
           f"log net spending on the piecewise curve (knots {', '.join(f'{k:,}' for k in organ_curve.KNOTS)}) plus a merger indicator; "
           f"bootstrap {organ_curve.DRAWS} draws over municipalities, seed {organ_curve.SEED}",
           "",
           "Outcome | year | n (merged) | not positive, left out | merged against unmerged of the same size | 95 %"]
    for name, subsections in OUTCOMES:
        all_rows, skipped = [], collections.Counter()
        for (code, year), parts in sorted(net.items()):
            if code not in merged or not populations[year].get(code):
                continue
            cost = sum(parts[s] for s in subsections)
            if cost <= 0:
                skipped[year] += 1
                continue
            all_rows.append((code, year, populations[year][code], cost, merged[code]))
        for year in (*YEARS, "pooled"):
            pooled = year == "pooled"
            rows = all_rows if pooled else [row for row in all_rows if row[1] == year]
            estimate = fit_indicator(rows, pooled)
            low, high = bootstrap(rows, pooled, rng)
            left_out = sum(skipped.values()) if pooled else skipped[year]
            out.append(f"  {name} | {year} | {len(rows)} ({sum(row[4] for row in rows)}) | {left_out} | "
                       f"{np.expm1(estimate):+.1%} | [{np.expm1(low):+.1%}, {np.expm1(high):+.1%}]")
        out.append("")
    out += ["A value near zero means the merged units cost what unmerged ones of their new size cost;",
            "a value below zero means they cost less, above zero more. Mergers were not random."]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "styria_long_run.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
