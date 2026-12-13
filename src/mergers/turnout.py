"""Turnout by municipal size in Vorarlberg and after the Styrian mergers.

Reads data/raw/gv_2020.json, data/raw/gv_2025.json, data/raw/styria_council_elections_ogd.zip
and the boundaries used by styria_elections.py.
Writes data/derived/turnout.txt.
"""

import collections
import json
import zipfile

import numpy as np

from mergers import elections
from mergers import mayors
from mergers import styria
from mergers import styria_elections
from mergers import paths

# Keys of gv_YYYY.json (municipal election results from the election website of the state of Vorarlberg)
KEY_RESULTS = "ergebnisse"  # list of municipalities
KEY_COUNCIL_ELECTION = "gemeinderatswahl"  # council election block
KEY_MAYOR_ELECTION = "buergermeisterwahl"  # mayoral election block
KEY_ELIGIBLE = "wahlberechtigte"  # eligible voters
KEY_CAST = "abgegebeneStimmen"  # votes cast
KEY_INVALID = "ungueltigeStimmen"  # invalid votes
KEY_MODE = "wahlart"  # election mode
COL_VALID = "GUEL_GR"  # valid votes in styria_council_elections_ogd.zip, followed by the two-digit year


def _turnout_slope(eligible: np.ndarray, turnout_percent: np.ndarray, rng) -> tuple[float, list]:
    """Slope of turnout on the log of eligible voters, and its bootstrap draws over municipalities."""
    log_eligible = np.log(eligible)
    slope = np.polyfit(log_eligible, turnout_percent, 1)[0]
    draws = []
    for _ in range(elections.N_BOOT):
        pick = rng.integers(0, len(log_eligible), len(log_eligible))
        draws.append(np.polyfit(log_eligible[pick], turnout_percent[pick], 1)[0])
    return slope, draws


def _empty_votes() -> list[int]:
    return [0, 0]


def _invalid_mayoral_votes(results: list) -> list[str]:
    """Share of invalid votes in the mayoral elections, by election mode."""
    votes_by_mode = collections.defaultdict(_empty_votes)  # mode -> [invalid, cast]
    for municipality in results:
        block = municipality.get(KEY_MAYOR_ELECTION) or {}
        if block.get(KEY_CAST):
            votes_by_mode[block[KEY_MODE]][0] += block[KEY_INVALID]
            votes_by_mode[block[KEY_MODE]][1] += block[KEY_CAST]
    labels = {mayors.MODE_ONE_CANDIDATE: "one candidate", mayors.MODE_SEVERAL_CANDIDATES: "several candidates"}
    lines = []
    for mode, (invalid, cast) in sorted(votes_by_mode.items()):
        lines.append(f"  mayoral election, {labels.get(mode, mode)}: invalid {100 * invalid / cast:.1f} % of votes cast")
    return lines


def vorarlberg(year: int, rng) -> list[str]:
    """Turnout of the Vorarlberg council election by size class, its slope on size, and invalid mayoral votes."""
    results = json.loads((paths.RAW / f"gv_{year}.json").read_text(encoding="utf-8-sig"))[KEY_RESULTS]
    eligible = np.array([municipality[KEY_COUNCIL_ELECTION][KEY_ELIGIBLE] for municipality in results], float)
    cast = np.array([municipality[KEY_COUNCIL_ELECTION][KEY_CAST] for municipality in results], float)
    turnout_percent = 100 * cast / eligible
    out = [f"\nVorarlberg {year}: {len(results)} municipalities, turnout overall {100 * cast.sum() / eligible.sum():.1f} %"]
    for lower, upper in zip(elections.ELIGIBLE_VOTER_CLASSES[:-1], elections.ELIGIBLE_VOTER_CLASSES[1:]):
        in_class = (eligible >= lower) & (eligible < upper)
        out.append(f"  eligible voters {lower:,.0f} to {upper:,.0f}: n {in_class.sum()}, turnout {100 * cast[in_class].sum() / eligible[in_class].sum():.1f} %")
    slope, draws = _turnout_slope(eligible, turnout_percent, rng)
    out.append(f"  slope per log unit of eligible voters: {slope:+.2f} percentage points  95 % [{np.percentile(draws, 2.5):+.2f}, {np.percentile(draws, 97.5):+.2f}]"
               f"  (ten times more eligible voters: {slope * np.log(10):+.1f})")
    out += _invalid_mayoral_votes(results)
    return out


def styria_valid() -> dict:
    """year -> municipality code -> (eligible, valid votes)."""
    out = collections.defaultdict(dict)
    with zipfile.ZipFile(paths.RAW / "styria_council_elections_ogd.zip") as archive:
        for year in (2010, 2015, 2020, 2025):
            header, rows = styria_elections.read_sheet(archive, year)
            two_digit_year = str(year)[2:]
            columns = [(year, header.index(f"{styria_elections.COL_ELIGIBLE}{two_digit_year}"), header.index(f"{COL_VALID}{two_digit_year}"))]
            # the 2010 file also carries the 2005 results
            if year == 2010:
                columns.append((2005, header.index(f"{styria_elections.COL_ELIGIBLE}05"), header.index(f"{COL_VALID}05")))
            code_index = header.index(styria_elections.COL_MUN_NO)
            for row in rows:
                if not row or not row[code_index].strip():
                    continue
                for election_year, eligible_index, valid_index in columns:
                    eligible = styria_elections.parse_number(row[eligible_index])
                    valid = styria_elections.parse_number(row[valid_index])
                    if eligible and valid is not None:
                        out[election_year].setdefault(row[code_index].strip(), (eligible, valid))
    return out


def styria_units() -> tuple[list, collections.Counter]:
    """Styrian units with valid turnout per election, same selection as styria_elections."""
    valid_votes = styria_valid()
    code_map = styria_elections.mapping_2011()
    predecessors = collections.defaultdict(list)
    for code_2011, code_2015 in code_map.items():
        predecessors[code_2015].append(code_2011)
    changed = styria_elections.changed_after_2015()
    units, dropped = [], collections.Counter()
    for code_2015, members in sorted(predecessors.items()):
        if code_2015 == styria.GRAZ or code_2015 in changed or set(members) & styria_elections.EARLY:
            dropped["dropped as in styria_elections"] += 1
            continue
        turnout_by_year = {}
        for year in styria_elections.YEARS:
            if year in styria_elections.PRE:
                parts = [valid_votes[year][code] for code in members if code in valid_votes[year]]
            else:
                parts = [valid_votes[year][code_2015]] if code_2015 in valid_votes[year] else []
            if not parts:
                break
            turnout_by_year[year] = 100 * sum(part[1] for part in parts) / sum(part[0] for part in parts)
        if len(turnout_by_year) < len(styria_elections.YEARS):
            dropped["election missing"] += 1
            continue
        units.append({"id": code_2015, "treated": len(members) >= 2, "n_pre": len(members), "T": turnout_by_year})
    return units, dropped


def styria_comparison(rng) -> list[str]:
    """Effect of a merger on valid turnout in Styria, with group means and event study."""
    units, dropped = styria_units()
    result = styria_elections.did(units, "T", styria_elections.YEARS, styria_elections.POST, styria_elections.REF, rng)
    out = [f"\nStyria, valid turnout in per cent: units {len(units)}, merged {sum(unit['treated'] for unit in units)}, dropped {dict(dropped)}"]
    for group, treated in (("merged", True), ("unchanged", False)):
        means = "  ".join(f"{year}: {np.mean([unit['T'][year] for unit in units if unit['treated'] == treated]):.1f}" for year in styria_elections.YEARS)
        out.append(f"  mean {group}: " + means)
    out.append(f"  effect {result['b']:+.2f} percentage points  95 % [{result['lo']:+.2f}, {result['hi']:+.2f}]")
    event_years = zip(result["es_years"], result["es"], result["es_lo"], result["es_hi"])
    out.append("  event study (reference 2010): " + "  ".join(f"{year}: {value:+.2f} [{low:+.2f}, {high:+.2f}]" for year, value, low, high in event_years))
    return out


def main() -> None:
    rng = np.random.default_rng(elections.SEED)
    lines = ["Turnout (turnout.py)"]
    for year in (2025, 2020):
        lines += vorarlberg(year, rng)
    lines += styria_comparison(rng)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "turnout.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
