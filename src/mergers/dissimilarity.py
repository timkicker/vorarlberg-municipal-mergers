"""How different the partners of a merged unit are politically, from the state election 2024.

The distance of two vote distributions is half the sum of the absolute differences of the
party shares. Each municipality is compared with its unit and, as a yardstick, with the
whole state, weighted by valid votes.

Reads data/raw/lt_2024.json, data/derived/pareto_partitions.csv and the units of
tourism.units. Writes data/derived/dissimilarity.txt.
"""

import collections
import csv
import json
import sys

from mergers import tourism
from mergers import paths

# keys of lt_2024.json of apps.vorarlberg.at/wahlen
KEY_RESULTS = "ergebnisse"  # results per municipality
KEY_CODE = "schluessel"  # municipality code
KEY_PARTIES = "parteien"  # parties
KEY_PARTY_ID = "parteiID"  # party id
KEY_SHORT_NAME = "kurzbezeichnung"  # short name of the party
KEY_VOTES = "stimmen"  # votes
MOST_DIFFERENT = 3  # predecessors listed per partition


def votes() -> tuple[dict, dict]:
    """Votes per party short name for each municipality code, and party id -> short name."""
    data = json.loads((paths.RAW / "lt_2024.json").read_text(encoding="utf-8-sig"))
    short = {party[KEY_PARTY_ID]: party[KEY_SHORT_NAME] for party in data[KEY_PARTIES]}
    out = {}
    for result in data[KEY_RESULTS]:
        out[result[KEY_CODE]] = {short[party[KEY_PARTY_ID]]: float(party[KEY_VOTES]) for party in result[KEY_PARTIES]}
    return out, short


def shares(v: dict) -> dict:
    total = sum(v.values())
    return {party: count / total for party, count in v.items()}


def dist(a: dict, b: dict) -> float:
    """Half the sum of absolute differences of the party shares, 0 for equal and 1 for disjoint votes."""
    shares_a = shares(a)
    shares_b = shares(b)
    return 0.5 * sum(abs(shares_a.get(party, 0.0) - shares_b.get(party, 0.0)) for party in set(shares_a) | set(shares_b))


def top(v: dict) -> str:
    """Party with the most votes."""
    return max(v, key=v.get)


def partition_line(partition: str, units: list, municipal: dict, valid: dict, names: dict, reference: float) -> str:
    weight = 0.0
    weighted_distance = 0.0
    other_first = 0.0
    each = []
    for member_codes in units:
        unit = collections.Counter()
        for code in member_codes:
            unit.update(municipal[code])
        for code in member_codes:
            distance = dist(municipal[code], unit)
            each.append((distance, names[code]))
            weight += valid[code]
            weighted_distance += valid[code] * distance
            # votes of municipalities whose strongest party is not the strongest of the unit
            other_first += valid[code] * (top(municipal[code]) != top(unit))
    each.sort(reverse=True)
    worst = ", ".join(f"{name} {distance:.2f}" for distance, name in each[:MOST_DIFFERENT])
    mean = weighted_distance / weight
    return f"  {partition} | {len(units)} | {mean:.3f} | {weighted_distance / weight / reference:.2f} | {other_first / weight:.0%} | {worst}"


def main() -> None:
    all_votes, _ = votes()
    names = {row["gkz"]: row["municipality"] for row in csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv"))}
    municipal = {code: all_votes[code] for code in names}
    state = collections.Counter()
    for municipality_votes in municipal.values():
        state.update(municipality_votes)
    valid = {code: sum(municipality_votes.values()) for code, municipality_votes in municipal.items()}
    reference = sum(valid[code] * dist(municipal[code], state) for code in municipal) / sum(valid.values())
    lines = ["Political dissimilarity of the partners, state election 2024 without postal votes (dissimilarity.py)", ""]
    lines.append(f"comparison, each municipality against the state, weighted: {reference:.3f}")
    lines.append("")
    lines.append("partition | units | mean against the unit | ratio to the state value | vote share with another first list | three most different predecessors")
    for partition, units in tourism.units().items():
        lines.append(partition_line(partition, units, municipal, valid, names, reference))
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "dissimilarity.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
