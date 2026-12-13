"""Money figures per inhabitant, for readability.

Divides existing results only: balance_2024_low.txt and local_heads.txt
(cautious end after local heads to generous end, as in the paper) by the FAG population 2024
of data/raw/vbg_population_fag.csv.
Writes data/derived/per_capita.txt.
"""

import re
import sys

from mergers import balance
from mergers import local_heads
from mergers import paths

NUM = r"[+-]?\d+(?:\.\d+)?"
MUNICIPALITIES = 96

# columns of the balance table in balance_2024_low.txt
BALANCE_TOTAL = 1
BALANCE_MERGED_WITH_INFLOW = 3
BALANCE_UNCHANGED = 4
BALANCE_AUSTRIA = 5
BALANCE_ONE_OFF = 7
# columns of the variant table in balance_2024_low.txt
VARIANT_MERGED_WITH_INFLOW = 2
VARIANT_UNCHANGED = 3
# as in figure_money.py: for these the grants the merged units lose are shared by population
VARIANT_PARTITIONS = ("Regions", "Districts")


def ends(cell: str) -> list[float]:
    """Numbers in a table cell, e.g. both ends of a range."""
    return [float(x) for x in re.findall(NUM, cell)]


def per(cell: str, n: float) -> str:
    """Million-euro figures of a cell as euro per inhabitant, for n inhabitants."""
    if n < 1:
        return "no municipality"
    values = [x * 1e6 / n for x in ends(cell)]
    return " to ".join(f"{x:+,.0f}" for x in values)


def rows(path: str, keys) -> dict:
    """Cells of the first table row for each key in a derived text file."""
    out = {}
    for line in (paths.DERIVED / path).read_text().splitlines():
        cells = [x.strip() for x in line.split("|")]
        if cells[0] in keys and cells[0] not in out:  # first table of the file
            out[cells[0]] = cells
    return out


def variant_rows() -> dict:
    """Second table of balance_2024_low.txt: state grants the merged units lose shared by population."""
    text = (paths.DERIVED / "balance_2024_low.txt").read_text().split("Variant:")[1]
    out = {}
    for line in text.splitlines():
        cells = [x.strip() for x in line.split("|")]
        if cells[0] in balance.NAMES.values():
            out[cells[0]] = cells
    return out


def main() -> None:
    population = balance.fag_population()
    assert len(population) == MUNICIPALITIES, len(population)
    vorarlberg = sum(population.values())
    merged_population = balance.merged_pop()
    balance_rows = rows("balance_2024_low.txt", balance.NAMES.values())  # lower variant of the elected bodies, as in the paper
    net = local_heads.net_saving()
    variant = variant_rows()
    for name in VARIANT_PARTITIONS:
        replaced = [variant[name][VARIANT_MERGED_WITH_INFLOW], variant[name][VARIANT_UNCHANGED]]
        balance_rows[name] = balance_rows[name][:BALANCE_MERGED_WITH_INFLOW] + replaced + balance_rows[name][BALANCE_AUSTRIA:]
    assert len(balance_rows) == len(balance.NAMES), len(balance_rows)
    out = ["Money figures per inhabitant, EUR per year, FAG population 2024, cautious end after local heads to generous end (per_capita.py)",
           f"Vorarlberg {vorarlberg:,.0f} inhabitants",
           "Regions and districts: state grants the merged units lose shared by population", "",
           "Partition | population merged | E24 per merged inhabitant | merged units with inflow per merged inhabitant | "
           "unchanged municipalities per inhabitant there | Vorarlberg total per inhabitant of Vorarlberg | Austria per inhabitant of Vorarlberg | one-off per merged inhabitant (total)"]
    for cut, name in balance.NAMES.items():
        merged = merged_population[cut]
        balance_row = balance_rows[name]
        out.append(f"{name} | {merged:,.0f} ({merged / vorarlberg:.0%}) | {per(" to ".join(str(x) for x in net[cut]), merged)} | "
                   f"{per(balance_row[BALANCE_MERGED_WITH_INFLOW], merged)} | {per(balance_row[BALANCE_UNCHANGED], vorarlberg - merged)} | "
                   f"{per(balance_row[BALANCE_TOTAL], vorarlberg)} | {per(balance_row[BALANCE_AUSTRIA], vorarlberg)} | "
                   f"{per(balance_row[BALANCE_ONE_OFF], merged)}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "per_capita.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
