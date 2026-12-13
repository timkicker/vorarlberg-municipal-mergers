"""Lower variant for the elected-bodies part of E24, scaled to the Styrian effect against the combined control group.

Uses the fits and accounts of savings_2024.py and the factor of the lower variant from
styria_control.txt: the weighted saving on sub-section 000 against the combined control group over
that against the Styrian controls, the smaller of the runs with and without 2014.
Writes data/derived/savings_2024_low.txt.
"""

import collections
import csv
import re
import sys

from mergers import base_amount
from mergers import elected_bodies
from mergers import savings_2024
from mergers import styria_control
from mergers import paths

SCALE = styria_control.lower_factor()


def year_fit_minimum() -> dict:
    """Lowest saving on the elected bodies per partition over the fits to single years and to the
    mean of 2022 to 2024 (organ_years.txt), m EUR."""
    lines = (paths.DERIVED / "organ_years.txt").read_text(encoding="utf-8").splitlines()
    header = next(line for line in lines if line.startswith("Year |"))
    partitions = [cell.strip() for cell in header.split("|")[3:]]
    out = {}
    for line in lines:
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) != len(partitions) + 3 or not re.match(r"(20\d\d|mean)", cells[0]):
            continue
        for partition, value in zip(partitions, cells[3:]):
            out[partition] = min(out.get(partition, float("inf")), float(value))
    return out


def main() -> None:
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    code_by_name = {name: code for code, name in names.items()}
    pop = base_amount.fag_population(2024)
    organs = elected_bodies.organ_savings(elected_bodies.partition_populations(pop))
    core, total = savings_2024.accounts()
    year_minimum = year_fit_minimum()
    spending_96 = savings_2024.scaled_spending(total, pop)
    lines = ["Lower variant of the elected bodies in E24 (savings_2024_low.py)",
             f"factor {SCALE:.3f} (styria_control.txt part 5, the smaller of the weighted factors with and without 2014); spending 2024 scaled up {spending_96 / 1e6:,.0f} m", "",
             "lower end of O: the smaller of the bootstrap 5th percentile and the lowest fit to a single year or to the mean of 2022 to 2024 (organ_years.txt)", "",
             "Partition | O m (lower end to bootstrap 95th percentile) | O low m | E24 before m | E24 new m | in % of spending new"]
    units = collections.defaultdict(list)
    for row in csv.DictReader(open(paths.DERIVED / "fag_units.csv")):
        units[row["partition"]].append(row)
    for cut, unit_rows in units.items():
        sums = savings_2024.partition_sums(unit_rows, code_by_name, pop, core)
        v_all = sums["v_all"]
        organs_low = min(organs[cut].low, year_minimum[cut] * 1e6)
        organs_high = organs[cut].high
        organs_scaled = organs_low * SCALE
        lines.append(f"{cut} | {organs_low / 1e6:.2f} to {organs_high / 1e6:.2f} | {organs_scaled / 1e6:.2f} | "
                     f"{organs_low / 1e6:.2f} to {(organs_high + v_all) / 1e6:.2f} | "
                     f"{organs_scaled / 1e6:.2f} to {(organs_high + v_all) / 1e6:.2f} | "
                     f"{organs_scaled / spending_96:.2%} to {(organs_high + v_all) / spending_96:.2%}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "savings_2024_low.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
