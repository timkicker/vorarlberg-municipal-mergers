"""Commuters abroad per municipality and per cut. Also the commuters the cut scoring leaves out.

Reads the population through fag.load_population and from
data/derived pareto_partitions.csv, commuters_2024.csv and commuters_2024_municipalities.csv.
Writes data/derived/cross_border.txt.
"""

import collections
import csv
import statistics
import sys

from mergers import fag
from mergers import paths

CUTS = ("Threshold 3500", "Threshold 5000", "official planning region")
# size classes in inhabitants, lower bound included
CLASSES = ((0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, float("inf")))
ABROAD = "abroad"  # destination of commuters abroad in commuters_2024.csv
VORARLBERG_CODE_PREFIX = "8"  # municipality codes of Vorarlberg start with the state number 8
TOP_SHARES = 10  # municipalities listed with the highest share abroad
TOP_RANGES = 3  # units listed with the largest range of shares
LEFT_OUT_MARK = 0.25  # municipalities with a larger share of out-commuters left out are named


def read_out_commuters() -> tuple[collections.Counter, collections.Counter, collections.Counter]:
    """Out-commuters per municipality: abroad, to other Austrian states and in all."""
    abroad = collections.Counter()
    other_state = collections.Counter()
    total_out = collections.Counter()
    for row in csv.DictReader(open(paths.DERIVED / "commuters_2024.csv", encoding="utf-8")):
        code = row["from_gkz"]
        count = int(row["count"])
        total_out[code] += count
        if row["to"] == ABROAD:
            abroad[code] += count
        elif not row["to"].startswith(VORARLBERG_CODE_PREFIX):
            other_state[code] += count
    return abroad, other_state, total_out


def size_class_lines(name: dict, pop: dict, share: dict) -> list[str]:
    lines = ["  median by size:"]
    for lower, upper in CLASSES:
        values = [share[code] for code in name if lower <= pop[code] < upper]
        label = f"from {lower:,}" if upper == float("inf") else f"{lower:,} to under {upper:,}"
        lines.append(f"    {label} | {len(values)} | {statistics.median(values):.1%}")
    return lines


def partition_line(partition: str, rows: list, abroad: collections.Counter, employed: dict, share: dict) -> str:
    """Share abroad of the smallest and largest unit and the range of member shares inside merged units."""
    units = collections.defaultdict(list)
    for row in rows:
        units[row[partition]].append(row["gkz"])
    unit_share = {unit: sum(abroad[code] for code in members) / sum(employed[code] for code in members) for unit, members in units.items()}
    spans = []
    for unit, members in units.items():
        if len(members) > 1:
            member_shares = [share[code] for code in members]
            spans.append((max(member_shares) - min(member_shares), unit))
    spans.sort(reverse=True)
    largest = ", ".join(f"{unit} {span:.1%}" for span, unit in spans[:TOP_RANGES])
    return (
        f"  {partition} | {min(unit_share.values()):.1%} / {max(unit_share.values()):.1%}"
        f" | range median {statistics.median(span for span, _ in spans):.1%} | " + largest
    )


def main() -> None:
    pop = fag.load_population()
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    name = {row["gkz"]: row["municipality"] for row in rows}
    info = {row["gkz"]: row for row in csv.DictReader(open(paths.DERIVED / "commuters_2024_municipalities.csv", encoding="utf-8"))}
    abroad, other_state, total_out = read_out_commuters()
    # employed at place of residence: those who leave and those who work at home
    employed = {code: int(info[code]["out_commuters"]) + int(info[code]["non_commuters"]) for code in name}
    share = {code: abroad[code] / employed[code] for code in name}
    total_abroad = sum(abroad.values())
    total_employed = sum(employed.values())
    total_out_commuters = sum(total_out.values())
    total_other_state = sum(other_state.values())
    out = [
        "Cross-border commuters, commuter atlas 31.10.2024 (cross_border.py)",
        "",
        f"1. commuters abroad {total_abroad:,}, employed at place of residence {total_employed:,} ({total_abroad / total_employed:.1%}),"
        f" out-commuters {total_out_commuters:,} ({total_abroad / total_out_commuters:.1%})",
        "",
        "2. highest shares of the employed at place of residence",
    ]
    for code in sorted(name, key=lambda code: -share[code])[:TOP_SHARES]:
        out.append(f"  {name[code]} ({pop[code]:,} inhabitants) | {abroad[code]:,} | {share[code]:.1%}")
    out += size_class_lines(name, pop, share)
    out += ["", "3. per partition: share per unit (smallest / largest), median of the range within the units with a merger, largest ranges"]
    for partition in CUTS:
        out.append(partition_line(partition, rows, abroad, employed, share))

    def left_out_share(code: str) -> float:
        return (abroad[code] + other_state[code]) / total_out[code]

    over = [code for code in name if left_out_share(code) > LEFT_OUT_MARK]
    over_text = ""
    if over:
        over_text = ": " + ", ".join(f"{name[code]} {left_out_share(code):.0%}" for code in sorted(over, key=lambda code: -left_out_share(code)))
    out += [
        "",
        "4. out-commuters left out by ratio.py",
        f"  abroad {total_abroad:,} ({total_abroad / total_out_commuters:.1%}), other states {total_other_state:,}"
        f" ({total_other_state / total_out_commuters:.1%}), together {(total_abroad + total_other_state) / total_out_commuters:.1%} of out-commuters",
        f"  municipalities with more than 25 % of out-commuters left out: {len(over)}" + over_text,
    ]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "cross_border.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
