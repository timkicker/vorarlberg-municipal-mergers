"""Party lists against local lists in the Vorarlberg municipal elections 2025 and 2020, by size.

Reads data/raw/gv_2025.json and data/raw/gv_2020.json.
Writes data/derived/party_labels.txt.
"""

import json
import re
import statistics
import sys
from mergers import paths

# Party names as they appear in list names of the source; a match marks a list with a party label.
PARTY = re.compile(r"ÖVP|Volkspartei|FPÖ|Freiheitlich|SPÖ|Sozialdemokrat|Grüne|NEOS|KPÖ|Kommunistisch", re.I)
STRONGEST_PARTY = re.compile(r"ÖVP|Volkspartei", re.I)  # list names of one party, counted in the last column
# Keys and values of gv_YYYY.json, the municipal election results of the state of Vorarlberg (open data).
KEY_RESULTS = "ergebnisse"  # list of municipalities
KEY_COUNCIL_ELECTION = "gemeinderatswahl"  # council election block
KEY_ELIGIBLE = "wahlberechtigte"  # eligible voters
KEY_MODE = "wahlart"  # election mode
KEY_LISTS = "listen"  # lists standing
KEY_LIST_NAME = "bezeichnung"  # name of a list
KEY_VOTES = "stimmen"  # votes of a list
MODE_SEVERAL_LISTS = "mehrereListen"  # several lists
MODE_ONE_LIST = "eineListe"  # only one list
MODE_MAJORITY_VOTE = "mehrheitswahl"  # majority vote, no list
BINS = ((0, 750), (750, 1500), (1500, 3000), (3000, 7500), (7500, float("inf")))  # eligible voters
ALL = (0, float("inf"))  # bin of all municipalities, reported last
KINDS = (MODE_SEVERAL_LISTS, MODE_ONE_LIST, MODE_MAJORITY_VOTE)


def label(lower, upper):
    if upper == float("inf"):
        return f"from {lower:,}"
    return f"{lower:,} to under {upper:,}"


def has_party_label(electoral_list: dict) -> bool:
    return bool(PARTY.search(electoral_list[KEY_LIST_NAME]))


def votes_of(electoral_list: dict) -> int:
    return electoral_list[KEY_VOTES]


def bin_line(lower: float, upper: float, councils: list[dict]) -> str:
    """One row of the table: council elections of municipalities with lower <= eligible voters < upper."""
    in_bin = [council for council in councils if lower <= council[KEY_ELIGIBLE] < upper]
    kind_counts = [sum(council[KEY_MODE] == kind for council in in_bin) for kind in KINDS]
    kinds = " / ".join(str(count) for count in kind_counts)
    with_lists = [council for council in in_bin if council.get(KEY_LISTS)]
    lists = [electoral_list for council in with_lists for electoral_list in council[KEY_LISTS]]
    party_lists = sum(has_party_label(electoral_list) for electoral_list in lists)
    votes = sum(electoral_list[KEY_VOTES] for electoral_list in lists)
    party_votes = sum(electoral_list[KEY_VOTES] for electoral_list in lists if has_party_label(electoral_list))
    strongest_is_party = sum(has_party_label(max(council[KEY_LISTS], key=votes_of)) for council in with_lists)
    with_strongest_party = 0
    for council in with_lists:
        with_strongest_party += any(STRONGEST_PARTY.search(electoral_list[KEY_LIST_NAME]) for electoral_list in council[KEY_LISTS])
    name = "all" if (lower, upper) == ALL else label(lower, upper)
    mean_lists = statistics.mean(len(council[KEY_LISTS]) for council in with_lists) if with_lists else 0
    return (f"  {name} | {len(in_bin)} | {kinds} | {mean_lists:.1f} | {party_lists}/{len(lists)} | {party_votes / votes:.0%}"
            f" | {strongest_is_party}/{len(with_lists)} | {with_strongest_party}/{len(with_lists)}")


def year(election_year: int, lines: list) -> None:
    """Append the table of one election year to lines."""
    text = (paths.RAW / f"gv_{election_year}.json").read_text(encoding="utf-8-sig")
    councils = [result[KEY_COUNCIL_ELECTION] for result in json.loads(text)[KEY_RESULTS]]
    lines.append(f"{election_year}: {len(councils)} municipalities")
    lines.append("  eligible voters | municipalities | several lists / one list / majority vote | mean lists | lists with party label | votes for party labels | strongest list with party label | list with ÖVP or Volkspartei")
    for lower, upper in BINS + (ALL,):
        lines.append(bin_line(lower, upper, councils))
    lines.append("")


def main() -> None:
    lines = ["Party lists and local lists by municipal size (party_labels.py)", ""]
    for election_year in (2025, 2020):
        year(election_year, lines)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "party_labels.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
