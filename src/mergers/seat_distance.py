"""Road travel time to the seat for the municipalities that lose their own seat, per cut.

The seat of a unit is its largest member by fag.load_population.

Reads from data/derived pareto_partitions.csv and
travel_time_seat.csv. Writes data/derived/seat_distance.txt.
"""

import collections
import csv
import sys

from mergers import balance
from mergers import fag
import numpy as np
from mergers import paths

MITTELBERG = "Mittelberg"  # no road into the rest of the state, roads.py gives it a substitute time
FARTHEST = 3  # municipalities listed with the longest way
SLOW_FACTOR = 2.0  # slow variant: every drive time doubled, see drive_time_check.py


def read_drive_times() -> dict:
    """(from, to) -> drive minutes from travel_time_seat.csv of roads.py."""
    matrix = list(csv.reader((paths.DERIVED / "travel_time_seat.csv").open(encoding="utf-8")))
    columns = matrix[0][1:]
    times = {}
    for row in matrix[1:]:
        for to_code, value in zip(columns, row[1:]):
            times[(row[0], to_code)] = float(value)
    return times


def losing_municipalities(rows: list, partition: str, pop: dict, times: dict) -> list[tuple]:
    """(municipality, minutes to the seat, seat) for every member that is not the seat of its unit."""
    units = collections.defaultdict(list)
    for row in rows:
        units[row[partition]].append(row["gkz"])
    losing = []
    for members in units.values():
        seat = max(members, key=lambda code: pop[code])
        losing += [(code, times[(code, seat)], seat) for code in members if code != seat]
    return losing


def main() -> None:
    pop = fag.load_population()
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    name = {row["gkz"]: row["municipality"] for row in rows}
    times = read_drive_times()
    total = sum(pop[code] for code in name)

    def via_mittelberg(code: str, seat: str) -> bool:
        return MITTELBERG in (name[code], name[seat])

    def label_with_mark(code: str, seat: str) -> str:
        return name[code] + (" (substitute)" if via_mittelberg(code, seat) else "")

    out = [
        "Way to the seat for municipalities that lose the seat (seat_distance.py)",
        "Source: travel_time_seat.csv (car, road network, without congestion and winter closures), seat = largest member by fag.load_pop 2024",
        "Mittelberg: substitute value beeline x 1.5 at 40 km/h (no road into the rest of the state)",
        "",
        "partition | municipalities without the seat | population | median min | weighted mean min | maximum | inhabitants of Vorarlberg over 15 min | over 30 min | three farthest",
    ]
    for factor in (1.0, SLOW_FACTOR):
        if factor != 1.0:
            out += ["", f"Slow variant: every drive time times {factor:g}"]
        for partition, label in balance.NAMES.items():
            losing = [(code, value * factor, seat) for code, value, seat in losing_municipalities(rows, partition, pop, times)]
            minutes = np.array([value for _, value, _ in losing])
            weights = np.array([pop[code] for code, _, _ in losing], dtype=float)
            substituted = [code for code, _, seat in losing if via_mittelberg(code, seat)]
            farthest = sorted(losing, key=lambda entry: -entry[1])[:FARTHEST]
            line = (
                f"{label} | {len(losing)} | {weights.sum():,.0f} | {np.median(minutes):.1f} | {(minutes * weights).sum() / weights.sum():.1f} | {minutes.max():.1f} | "
                f"{weights[minutes > 15].sum() / total:.1%} | {weights[minutes > 30].sum() / total:.1%} | "
            )
            line += ", ".join(f"{label_with_mark(code, seat)} {value:.1f}" for code, value, seat in farthest)
            if substituted:
                line += f" | substitute values via Mittelberg: {len(substituted)} municipalities, {sum(pop[code] for code in substituted):,} inhabitants"
            out.append(line)
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "seat_distance.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
