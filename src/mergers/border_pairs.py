"""Pairs of neighbours that cross 10,000 inhabitants only by merging: what the FAG 2024 pays them.

From 10,000 inhabitants a municipality gets a higher step of the graded population key and
an extra share per inhabitant (fag.py). For each such pair the shares of federal taxes are
computed with and without the merger; the merger also raises Vorarlberg's graded population
and so draws money from the other states.

Reads the population and overnight stays through fag, and from
data/derived pareto_partitions.csv, neighbours.csv and pareto_candidates.csv.
Writes data/derived/border_pairs.txt.
"""

import csv
import statistics
import sys

from mergers import fag
from mergers import paths

LIMIT = 10000  # inhabitants
NEAR_LIMIT = 8000  # municipalities from here up to LIMIT are listed
VORARLBERG_CODE_PREFIX = "8"  # municipality codes of Vorarlberg start with the state number 8
PAIR = "P"  # key of the merged pair among the units


def crossing_pairs(pop: dict) -> list[tuple[str, str]]:
    """Neighbours both at most LIMIT that together exceed it."""
    pairs = []
    for row in csv.DictReader(open(paths.DERIVED / "neighbours.csv", encoding="utf-8")):
        a = row["gkz_a"]
        b = row["gkz_b"]
        if row["neighbour"] == "1" and pop[a] <= LIMIT and pop[b] <= LIMIT and pop[a] + pop[b] > LIMIT:
            pairs.append(tuple(sorted((a, b))))
    return sorted(set(pairs))


def main() -> None:
    pop = fag.load_population()
    stays = fag.load_stays(2023)
    vorarlberg = sorted(code for code in pop if code.startswith(VORARLBERG_CODE_PREFIX))
    name = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    # the same pot as fag.py: without the land transfer tax, pool calibrated on Vorarlberg
    pot, _ = fag.vorarlberg_pot(pop, vorarlberg)
    base = fag.distribute({code: [code] for code in vorarlberg}, pop, stays, pot.pot_vorarlberg)

    lines = ["Mergers that only just cross the 10,000 limit (border_pairs.py)", ""]
    lines.append("pair | population | gain total EUR | per inhabitant | of this from outside, kept by the pair, per inhabitant | in % of tax shares | loss of the other municipalities EUR")
    gains = []
    for a, b in crossing_pairs(pop):
        units = {code: [code] for code in vorarlberg if code not in (a, b)}
        units[PAIR] = [a, b]
        inflow = fag.by_key(fag.graded_inflow(units, pop, pot))  # the part the key passes on to the municipalities
        merged = fag.distribute(units, pop, stays, pot.pot_vorarlberg + inflow)
        before = base[a]["total"] + base[b]["total"]
        gain = merged[PAIR]["total"] - before
        pair_pop = pop[a] + pop[b]
        others = sum(merged[code]["total"] - base[code]["total"] for code in units if code != PAIR)
        # the inflow is split like the rest of the pot, by graded population
        graded_others = sum(merged[code]["abs"] for code in units if code != PAIR)
        own_inflow = inflow * merged[PAIR]["abs"] / (merged[PAIR]["abs"] + graded_others)
        gains.append((gain / before, gain / pair_pop, 1 + others / gain))
        lines.append(
            f"  {name[a]} + {name[b]} | {pair_pop:,} | {gain:+,.0f} | {gain / pair_pop:+.0f} | {own_inflow / pair_pop:+.1f}"
            f" | {gain / before:+.1%} | {others:+,.0f}"
        )
    lines.append("")
    if gains:
        median_share = statistics.median(share for share, _, _ in gains)
        median_per_head = statistics.median(per_head for _, per_head, _ in gains)
        outside = [share for _, _, share in gains]
        lines.append(f"median gain in % of tax shares {median_share:+.1%}, per inhabitant {median_per_head:+.0f} EUR, pairs {len(gains)}")
        lines.append(f"share of the gain not paid by the other Vorarlberg municipalities {min(outside):.1%} to {max(outside):.1%}")
    lines.append("")
    lines.append("municipalities today between 8,000 and 10,000 inhabitants")
    near_limit = [code for code in vorarlberg if NEAR_LIMIT <= pop[code] <= LIMIT]
    for code in sorted(near_limit, key=lambda code: -pop[code]):
        lines.append(f"  {name[code]} | {pop[code]:,} | missing {LIMIT + 1 - pop[code]:,}")
    candidates = {row["name"]: row for row in csv.DictReader(open(paths.DERIVED / "pareto_candidates.csv"))}
    saving = float(candidates["Threshold 5000"]["E_main"])
    lines.append("")
    lines.append(f"administrative saving Threshold 5000: {saving:,.0f} EUR a year, per inhabitant of Vorarlberg {saving / sum(pop[code] for code in vorarlberg):.1f}")
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "border_pairs.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
