"""Mayoral candidacies by size in Vorarlberg 2020 and 2025: missing candidates, women, age, turnover.

Reads data/raw/gv_2020.json, data/raw/gv_2025.json and, if present, the list of first names
with sex in data/derived/first_names.csv. Writes data/derived/mayors.txt.

Two helper modes support the upkeep of the list of first names:
`python -m mergers.mayors names` prints every name token of the candidates,
`python -m mergers.mayors check` prints the candidates whose sex the list does not settle.
"""

import csv
import json
import re
import statistics
import sys

from mergers import elections
from mergers import paths

NAMES = paths.DERIVED / "first_names.csv"
UNCLEAR = "unclear"  # sex of a candidate whose name tokens match no listed first name, or both sexes
FEMALE = "f"  # value of the sex column in the list of first names
AGE_YOUNG = 40  # elected mayors younger than this are counted

# Keys and values of gv_YYYY.json, the municipal election results of the state of Vorarlberg (open data).
KEY_RESULTS = "ergebnisse"  # list of municipalities
KEY_MAYOR_ELECTION = "buergermeisterwahl"  # mayoral election block
KEY_COUNCIL_ELECTION = "gemeinderatswahl"  # council election block
KEY_MODE = "wahlart"  # election mode, in both blocks
KEY_CANDIDATES = "kandidaten"  # mayoral candidates
KEY_NAME = "name"  # candidate entry, "title surname first name, birth year - yes/no"
KEY_VOTES = "stimmen"  # votes of a candidate
KEY_PERCENT = "prozent"  # vote share of a candidate
KEY_CODE = "schluessel"  # municipality code
KEY_ELIGIBLE = "wahlberechtigte"  # eligible voters
MODE_SEVERAL_CANDIDATES = "mehrereKandidaten"  # mayoral election with several candidates
MODE_ONE_CANDIDATE = "einKandidat"  # mayoral election with one candidate
MODE_MAJORITY_VOTE = "mehrheitswahl"  # council elected by majority vote, no list
MODE_ONE_LIST = "eineListe"  # council election with only one list
FLAG_NO = "nein"  # trailing flag of a candidate entry, "no"
FLAG_RE = r"\s+(?:-\s+)?(ja|nein)\s*$"  # trailing yes/no flag of a candidate entry
BIRTH_YEAR_RE = r",\s*(\d{4})\s*$"  # birth year after the last comma
TITLE = re.compile(r"^(\(FH\)|Mag|Dr|DI|Dipl|Ing|MSc|BSc|BA|MA|MBA|MAS|Prof|DDr|Mmag|MMag|FH|Bakk|Bed|BEd|MEd|LL\.?M|PhD)[\w.\-()]*$")


def parse(raw: str) -> tuple[list, int | None, str | None]:
    """Return (name tokens, birth year, yes/no flag) from 'Mag. Surname Firstname, 1955 - ja'.

    The order of surname and first name is not the same in every entry, so the tokens stay unordered."""
    flag = None
    match = re.search(FLAG_RE, raw, flags=re.I)
    if match:
        flag = match.group(1).lower()
        raw = raw[: match.start()]
    birth_year = None
    match = re.search(BIRTH_YEAR_RE, raw)
    if match:
        birth_year = int(match.group(1))
        raw = raw[: match.start()]
    tokens = [token for token in raw.replace(",", " ").split() if not TITLE.match(token)]
    return tokens, birth_year, flag


def votes_of(candidate: dict) -> int:
    return candidate["votes"]


def parse_candidates(mayor_election: dict) -> list[dict]:
    """Candidates of one mayoral election, without the entries flagged "no".

    A sole candidate is listed twice, once with the yes votes and once with the no votes."""
    candidates = []
    for entry in mayor_election.get(KEY_CANDIDATES, []):
        tokens, birth_year, flag = parse(entry[KEY_NAME])
        if flag == FLAG_NO:
            continue
        candidates.append({
            "tokens": tokens,
            "birth_year": birth_year,
            "votes": entry[KEY_VOTES],
            "percent": entry[KEY_PERCENT],
        })
    return candidates


def winner(mode: str | None, candidates: list[dict]) -> dict | None:
    """Elected candidate: the one with most votes, or a sole candidate with more than 50 % yes."""
    if mode == MODE_SEVERAL_CANDIDATES:
        return max(candidates, key=votes_of)
    if mode == MODE_ONE_CANDIDATE and candidates and candidates[0]["percent"] > 50:
        return candidates[0]
    return None


def load(year: int) -> list[dict]:
    """One record per municipality; "candidates" is empty where the mayor was not elected directly."""
    with open(paths.RAW / f"gv_{year}.json", encoding="utf-8-sig") as file:
        data = json.load(file)
    municipalities = []
    for result in data[KEY_RESULTS]:
        mayor_election = result.get(KEY_MAYOR_ELECTION) or {}
        council_election = result[KEY_COUNCIL_ELECTION]
        mode = mayor_election.get(KEY_MODE)
        candidates = parse_candidates(mayor_election)
        direct = mode in (MODE_SEVERAL_CANDIDATES, MODE_ONE_CANDIDATE)
        municipalities.append({
            "code": result[KEY_CODE],
            "eligible": council_election[KEY_ELIGIBLE],
            "mayor_mode": mode,
            "council_mode": council_election[KEY_MODE],
            "candidates": candidates if direct else [],
            "winner": winner(mode, candidates),
        })
    return municipalities


def first_names() -> list[str]:
    """Every name token of every candidate in both years, sorted."""
    tokens = set()
    for year in (2020, 2025):
        for municipality in load(year):
            for candidate in municipality["candidates"]:
                tokens.update(candidate["tokens"])
    return sorted(tokens)


def sex_table() -> dict:
    """First names with sex. The list holds personal data and is not published; without it every candidate counts as unclear."""
    if not NAMES.exists():
        print(f"{NAMES} not found, the share of women is not computed", file=sys.stderr)
        return {}
    with open(NAMES) as file:
        return {row["first_name"]: row["sex"] for row in csv.DictReader(file)}


def sex(candidate: dict, table: dict) -> str:
    sexes = {table[token] for token in candidate["tokens"] if token in table}
    if len(sexes) == 1:
        return sexes.pop()
    return UNCLEAR


def check_names() -> None:
    """Print every candidate with no or more than one listed first name."""
    table = sex_table()
    for year in (2020, 2025):
        for municipality in load(year):
            for candidate in municipality["candidates"]:
                hits = [token for token in candidate["tokens"] if token in table]
                if len(hits) != 1:
                    print(year, municipality["code"], candidate["tokens"], hits)


def same(candidate_1: dict, candidate_2: dict) -> bool:
    """Same person if one set of name tokens contains the other (a dropped second first name)."""
    tokens_1 = set(candidate_1["tokens"])
    tokens_2 = set(candidate_2["tokens"])
    return tokens_1 <= tokens_2 or tokens_2 <= tokens_1


def klass(eligible: int) -> str:
    """Label of the size class of elections.ELIGIBLE_VOTER_CLASSES that holds this number of eligible voters."""
    classes = elections.ELIGIBLE_VOTER_CLASSES
    for lower, upper in zip(classes[:-1], classes[1:]):
        if lower <= eligible < upper:
            if upper != float("inf"):
                return f"{lower:,.0f}-{upper:,.0f}"
            return f"{lower:,.0f}+"
    raise ValueError(eligible)


def women_count(sexes: list[str]) -> str:
    """'women/known (unclear)'."""
    unclear = sexes.count(UNCLEAR)
    return f"{sexes.count(FEMALE)}/{len(sexes) - unclear} ({unclear})"


def ages(year: int, candidates: list[dict]) -> list[int]:
    """Age in the election year, from the birth year, for candidates with a birth year."""
    return [year - candidate["birth_year"] for candidate in candidates if candidate["birth_year"]]


def class_line(year: int, label: str, group: list[dict], table: dict) -> str:
    """One row of the table of a year: candidates, women and, for 2020, age."""
    direct = [municipality for municipality in group if municipality["candidates"]]
    candidates = [candidate for municipality in direct for candidate in municipality["candidates"]]
    winners = [municipality["winner"] for municipality in direct if municipality["winner"]]
    candidate_sexes = [sex(candidate, table) for candidate in candidates]
    winner_sexes = [sex(candidate, table) for candidate in winners]
    if direct:
        line = f"{label} | {len(group)} | {len(group) - len(direct)} | {len(candidates) / len(direct):.2f} | "
    else:
        line = f"{label} | {len(group)} | {len(group)} | - | "
    line += f"{women_count(candidate_sexes)} | {women_count(winner_sexes)}"
    # only the 2020 file carries birth years in the candidate entries
    if year == 2020:
        candidate_ages = ages(year, candidates)
        winner_ages = ages(year, winners)
        if winner_ages:
            young = sum(age < AGE_YOUNG for age in winner_ages)
            line += f" | {statistics.median(candidate_ages):.0f} | {statistics.median(winner_ages):.0f} | {young}/{len(winner_ages)}"
        else:
            line += " | - | - | -"
    return line


def without_direct_election_line(label: str, group: list[dict]) -> str:
    """How the council was elected where the mayor was not elected directly."""
    indirect = [municipality for municipality in group if not municipality["candidates"]]
    majority_vote = sum(municipality["council_mode"] == MODE_MAJORITY_VOTE for municipality in indirect)
    list_vote = sum(municipality["council_mode"] != MODE_MAJORITY_VOTE for municipality in indirect)
    one_list = sum(municipality["council_mode"] == MODE_ONE_LIST for municipality in indirect)
    return (f"  without direct election {label}: {majority_vote} with majority vote for the council (no list), "
            f"{list_vote} with list vote, of which {one_list} with only one list")


def year_report(year: int, municipalities: list[dict], labels: list[str], table: dict) -> list[str]:
    out = [f"{year}: {len(municipalities)} municipalities"]
    header = "class | municipalities | without direct election | candidates per direct election | female candidates/candidates (unclear) | elected women/elected (unclear)"
    if year == 2020:
        header += " | median age cand. | median age elected | elected under 40"
    out.append(header)
    groups = [("all", municipalities)]
    for label in labels:
        groups.append((label, [municipality for municipality in municipalities if klass(municipality["eligible"]) == label]))
    for label, group in groups:
        out.append(class_line(year, label, group, table))
    without_direct = sum(1 for municipality in municipalities if not municipality["candidates"])
    without_winner = sum(1 for municipality in municipalities if municipality["candidates"] and not municipality["winner"])
    for label, group in groups:
        out.append(without_direct_election_line(label, group))
    out.append(f"  direct election without winner (sole candidate at most 50 % yes): {without_winner}; without direct election: {without_direct}")
    contested = []
    for label, group in groups:
        several = sum(municipality["mayor_mode"] == MODE_SEVERAL_CANDIDATES for municipality in group)
        contested.append(f"{label} {several}/{len(group)}")
    out.append("  more than one candidate: " + "  ".join(contested))
    out.append("")
    return out


def turnover_report(data: dict, labels: list[str]) -> list[str]:
    """Change of mayor between 2020 and 2025 where both years had a directly elected winner."""
    by_code_2020 = {municipality["code"]: municipality for municipality in data[2020]}
    by_code_2025 = {municipality["code"]: municipality for municipality in data[2025]}
    both = []
    for code in by_code_2020:
        if code in by_code_2025 and by_code_2020[code]["winner"] and by_code_2025[code]["winner"]:
            both.append(code)
    out = [
        f"change in office 2020 to 2025, municipalities with a directly elected mayor in both years: {len(both)} (left out {len(by_code_2020) - len(both)})",
        "class (2025) | municipalities | change | of which only one candidate in 2025",
    ]
    for label in ["all"] + labels:
        codes = [code for code in both if label == "all" or klass(by_code_2025[code]["eligible"]) == label]
        changed = [code for code in codes if not same(by_code_2020[code]["winner"], by_code_2025[code]["winner"])]
        sole_candidate = sum(1 for code in changed if by_code_2025[code]["mayor_mode"] == MODE_ONE_CANDIDATE)
        out.append(f"{label} | {len(codes)} | {len(changed)} | {sole_candidate}")
    return out


def main() -> None:
    table = sex_table()
    data = {year: load(year) for year in (2020, 2025)}
    labels = [klass(lower) for lower in elections.ELIGIBLE_VOTER_CLASSES[:-1]]
    out = ["Mayoral elections Vorarlberg 2020 and 2025 by eligible voters of the council election", ""]
    for year, municipalities in data.items():
        out.extend(year_report(year, municipalities, labels, table))
    out.extend(turnover_report(data, labels))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "mayors.txt").write_text(text + "\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["names"]:
        print("\n".join(first_names()))
    elif sys.argv[1:] == ["check"]:
        check_names()
    elif not sys.argv[1:]:
        main()
