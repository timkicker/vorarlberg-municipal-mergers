"""One-off merger grant of the state (cooperation guideline § 4(7), at least 100,000 EUR per
participating municipality) per cut, against the one-off costs of balance_2024.txt.

Reads data/derived/pareto_partitions.csv and data/derived/balance_2024.txt.
Writes data/derived/merger_grant.txt.
"""

import collections
import csv
import re
import sys

from mergers import balance
from mergers import paths

GRANT = 0.1  # m EUR per participating municipality, lower bound
BALANCE_ONE_OFF = 7  # column of the one-off costs in balance_2024.txt


def balance_rows() -> dict:
    """Rows of the table in balance_2024.txt by partition name, as cells."""
    rows = {}
    for line in (paths.DERIVED / "balance_2024.txt").read_text().splitlines():
        cells = line.split(" | ")
        if len(cells) > BALANCE_ONE_OFF:
            rows[cells[0]] = cells
    return rows


def main() -> None:
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    balance_2024 = balance_rows()
    out = ["Merger grant of the state per partition, lower bound 0.1 m EUR per participating municipality (merger_grant.py)", "",
           "Partition | municipalities in merged units | grant m | one-off costs m (balance_2024) | grant / lower costs | grant / upper costs"]
    for cut, name in balance.NAMES.items():
        unit_sizes = collections.Counter(row[cut] for row in rows)
        participating = sum(size for size in unit_sizes.values() if size > 1)
        cost_low, cost_high = (float(x) for x in re.findall(r"[\d.]+", balance_2024[name][BALANCE_ONE_OFF]))
        grant = participating * GRANT
        out.append(f"{name} | {participating} | {grant:.1f} | {cost_low:.1f} to {cost_high:.1f} | "
                   f"{grant / cost_low:.0%} | {grant / cost_high:.0%}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "merger_grant.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
