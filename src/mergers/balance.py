"""Money balance per set of merged units from three points of view.

Puts together pareto.txt, fag.txt and state_grants.txt; nothing is estimated
here. The one-off cost per inhabitant comes from styria_transition.txt and
styria_transition_net.txt, the population from data/raw/vbg_population_fag.csv
and data/derived/pareto_partitions.csv.
Writes data/derived/balance.txt.
"""

import collections
import csv
import re

from mergers import paths

# The headings are matched as text: importing styria_transition would change styria.YEARS for every
# later import in the same run.

NAMES = {"Threshold 2000": "Threshold 2000", "Threshold 3000": "Threshold 3000", "Threshold 3500": "Threshold 3500", "Threshold 5000": "Threshold 5000",
         "official planning region": "Planning regions", "official region": "Regions", "official district": "Districts"}


def core_net_rise() -> float:
    """Rise of core administration net per inhabitant of the merged Styrian units in 2014 over 2013,
    both years in prices of 2024, as printed in styria_transition.txt."""
    text = (paths.DERIVED / "styria_transition.txt").read_text()
    return float(re.search(r"rise of core administration net in 2014, prices of 2024[^:]*: (-?[\d.]+)", text).group(1))


CORE_NET = core_net_rise()  # EUR per inhabitant


def extra_upper() -> float:
    """Upper one-off cost per inhabitant: CORE_NET plus 3 x the upper 95 % bound of the extraordinary
    balance, 2014-16 minus 2017-19, Styrian control, weighted by population, in prices of 2024
    (styria_transition_net.txt). It is multiplied by inhabitants, so it needs the weighted run."""
    text = (paths.DERIVED / "styria_transition_net.txt").read_text()
    block = text.split("weighted by population 2014: extraordinary balance per inhabitant in prices of 2024")[1]
    pattern = r"2014-16 minus 2017-19: [-+][\d.]+ +95 % \[[-+][\d.]+, ([-+][\d.]+)\]"
    upper_bound = float(re.search(pattern, block).group(1))
    return CORE_NET + 3 * upper_bound


EXTRA_HI = extra_upper()
COL_POPULATION = "bevoelkerung"  # FAG population column in vbg_population_fag.csv of data.vorarlberg.gv.at
COL_YEAR = "berichtsjahr"  # reference year column in vbg_population_fag.csv
POPULATION_YEAR = "2024"

# columns of the partition tables in fag.txt and state_grants.txt
FAG_INFLOW = 3
FAG_WINNERS = 7
FAG_LOSERS = 8
FAG_UNCHANGED = 9
FAG_UNCHANGED_WITH_INFLOW = 11
FAG_INFLOW_BY_KEY = 13  # the part of the inflow that the key passes on to the municipalities
STATE_GRANTS_TOTAL_CHANGE = 7


def table(path: str, sep: str = "|") -> dict:
    """Rows of a partition table in a derived text file, by partition name, as stripped cells."""
    rows = {}
    for line in (paths.DERIVED / path).read_text().splitlines():
        cells = [cell.strip() for cell in line.split(sep)]
        if cells[0] in NAMES and len(cells) > 3:
            rows[cells[0]] = cells
    return rows


def pareto_savings() -> dict:
    """Savings per partition from pareto.txt, m EUR: (factor 0.57, factor 0.16)."""
    savings = {}
    pattern = r"\s+(Threshold \d+|official [a-z ]+?)\s+(yes|no)\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)"
    for line in (paths.DERIVED / "pareto.txt").read_text().splitlines():
        match = re.match(pattern, line)
        if match and match.group(1) in NAMES:
            savings[match.group(1)] = (float(match.group(4)), float(match.group(5)))
    return savings


def fag_population() -> dict:
    """FAG population of POPULATION_YEAR by municipality code."""
    path = paths.RAW / "vbg_population_fag.csv"
    population = {}
    for row in csv.DictReader(path.open(encoding="utf-8"), delimiter=";"):
        if row[COL_YEAR] == POPULATION_YEAR:
            population[row["gkz"]] = float(row[COL_POPULATION])
    return population


def total_fag_population() -> float:
    """FAG population of POPULATION_YEAR summed over the rows of the file.

    Summed row by row and not over fag_population(): a municipality listed twice counts twice here.
    """
    path = paths.RAW / "vbg_population_fag.csv"
    rows = csv.DictReader(path.open(encoding="utf-8"), delimiter=";")
    return sum(float(row[COL_POPULATION]) for row in rows if row[COL_YEAR] == POPULATION_YEAR)


def merged_pop() -> dict:
    """Population living in merged units (two or more predecessors), per partition."""
    population = fag_population()
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    out = {}
    for cut in NAMES:
        units = collections.defaultdict(list)
        for row in rows:
            units[row[cut]].append(row["gkz"])
        out[cut] = sum(population[code] for members in units.values() if len(members) > 1 for code in members)
    return out


def format_range(a: float, b: float) -> str:
    """Range of two values with one decimal; a single value if they round alike."""
    low = min(a, b)
    high = max(a, b)
    if abs(high - low) < 0.05:
        return f"{low:+.1f}"
    return f"{low:+.1f} to {high:+.1f}"


def break_even(one_off: tuple, savings_57: float, savings_16: float) -> str:
    """Years until the savings pay back the one-off cost, for both savings factors."""
    parts = []
    for savings, factor in ((savings_57, "0.57"), (savings_16, "0.16")):
        if savings > 0:
            parts.append(f"{one_off[0] / savings:.0f} to {one_off[1] / savings:.0f} (E {factor})")
    return ", ".join(parts) or "never"


def main() -> None:
    savings = pareto_savings()
    fag_rows = table("fag.txt")
    state_grant_rows = table("state_grants.txt")
    pop = merged_pop()
    total_pop = total_fag_population()
    variant = ["", "Variant: the state grants the merged units lose shared by population instead of going entirely to the unchanged municipalities",
               "Partition | share of population merged | merged units with inflow | unchanged municipalities"]
    out = ["Money balance per partition, m EUR per year (balance.py)",
           "Ranges: savings with factor 0.16 and 0.57; state guidelines both ends; structural fund open, sign minus", "",
           "Partition | Vorarlberg total | merged units | same with inflow | unchanged municipalities | population in merged units | one-off m | years to break even"]
    for cut, name in NAMES.items():
        savings_57, savings_16 = savings[cut]
        savings_low = min(savings_16, savings_57)
        savings_high = max(savings_16, savings_57)
        fag = fag_rows[cut]
        inflow = float(fag[FAG_INFLOW])
        winners = float(fag[FAG_WINNERS])
        losers = float(fag[FAG_LOSERS])
        unchanged_with_inflow = float(fag[FAG_UNCHANGED_WITH_INFLOW])
        unchanged_without_inflow = float(fag[FAG_UNCHANGED])
        grants_low, grants_high = (float(x) for x in re.findall(r"-?[\d.]+", state_grant_rows[cut][STATE_GRANTS_TOTAL_CHANGE]))

        whole = format_range(savings_16 + inflow, savings_57 + inflow)
        merged = format_range(winners + losers + savings_low + grants_low, winners + losers + savings_high + grants_high)
        # share of the inflow that reaches merged units
        to_merged = float(fag[FAG_INFLOW_BY_KEY]) - (unchanged_with_inflow - unchanged_without_inflow)
        merged_with_inflow = format_range(winners + losers + to_merged + savings_low + grants_low,
                                  winners + losers + to_merged + savings_high + grants_high)
        # fixed pot: the others get only the net change of the merged units
        unchanged = format_range(unchanged_with_inflow - grants_high, unchanged_with_inflow - grants_low)
        merged_population = pop[cut]
        one_off = (merged_population * CORE_NET / 1e6, merged_population * EXTRA_HI / 1e6)
        years = break_even(one_off, savings_57, savings_16)
        out.append(f"{name} | {whole} | {merged} | {merged_with_inflow} | {unchanged} | {merged_population:,.0f} | "
                   f"{one_off[0]:.1f} to {one_off[1]:.1f} | {years}")

        share = pop[cut] / total_pop
        variant_merged = format_range(winners + losers + to_merged + savings_low + (1 - share) * grants_low,
                              winners + losers + to_merged + savings_high + (1 - share) * grants_high)
        variant_unchanged = format_range(unchanged_with_inflow - (1 - share) * grants_high,
                                 unchanged_with_inflow - (1 - share) * grants_low)
        variant.append(f"{name} | {share:.0%} | {variant_merged} | {variant_unchanged}")
    out += ["", f"one-off: core administration net {CORE_NET:.0f} EUR per inhabitant to {EXTRA_HI:.0f} EUR ({CORE_NET:.0f} plus three times the upper bound of the extraordinary balance 2014-16, Styria), prices of 2024,",
            "per inhabitant of the merged units. Unchanged municipalities: FAG with inflow plus the balance of the state guidelines of the merged units with reversed sign."]
    out += variant
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "balance.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
