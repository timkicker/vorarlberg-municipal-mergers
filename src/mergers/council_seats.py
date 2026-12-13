"""Council seats under § 34 GG (Vorarlberg municipal act) for each set of merged units.

Also counts predecessor municipalities that would hold less than one seat if the seats of
their merged unit were shared out by head count.

Reads data/derived/pareto_partitions.csv and the population through fag.load_population.
Writes data/derived/council_seats.txt.
"""

import collections
import csv
import statistics

from mergers import fag
from mergers import paths

# § 34 GG: (inhabitants up to, seats)
STEPS = [
    (500, 9),
    (1000, 12),
    (1500, 15),
    (2000, 18),
    (2500, 21),
    (5000, 24),
    (8000, 27),
    (11000, 30),
    (15000, 33),
]
SEATS_ABOVE_STEPS = 36  # § 34 GG, more than 15,000 inhabitants


def seats(inhabitants: float) -> int:
    for upper_limit, seat_count in STEPS:
        if inhabitants <= upper_limit:
            return seat_count
    return SEATS_ABOVE_STEPS


def partition_line(cut: str, partition_rows: list[dict], population: dict, total_population: float) -> str:
    members = collections.defaultdict(list)
    for row in partition_rows:
        members[row[cut]].append(row["gkz"])
    total_seats = 0
    inhabitants_per_seat = []
    below_one_seat = 0
    for codes in members.values():
        inhabitants = sum(population[code] for code in codes)
        unit_seats = seats(inhabitants)
        total_seats += unit_seats
        inhabitants_per_seat.append(inhabitants / unit_seats)
        if len(codes) > 1:
            below_one_seat += sum(1 for code in codes if unit_seats * population[code] / inhabitants < 1)
    return (f"{cut} | {len(members)} | {total_seats} | {statistics.median(inhabitants_per_seat):.0f} | "
            f"{total_population / total_seats:.0f} | {below_one_seat}")


def main() -> None:
    population = fag.load_population()
    with open(paths.DERIVED / "pareto_partitions.csv") as file:
        partition_rows = list(csv.DictReader(file))
    total_population = sum(population[row["gkz"]] for row in partition_rows)
    out = ["Seats in the municipal council under § 34 GG per partition (council_seats.py)", "",
           "partition | units (= mayors) | seats | inhabitants per seat median | statewide | "
           "predecessors with less than 1 seat under allocation by head count"]
    for cut in ["Status quo"] + fag.CUTS:
        out.append(partition_line(cut, partition_rows, population, total_population))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "council_seats.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
