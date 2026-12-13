"""Money balance per set of merged units with the 2024 savings (E24) and from the point of view of Austria.

Puts together savings_2024.txt (or, with --low, the net saving after local heads of local_heads.txt), fag.txt and
state_grants.txt; nothing is estimated here. Population and one-off cost come
from balance.py.
Writes data/derived/balance_2024.txt, with --low data/derived/balance_2024_low.txt.
"""

import re
import sys

from mergers import balance
from mergers import local_heads
from mergers import paths

LOW = "--low" in sys.argv  # lower variant of the elected bodies


def e24() -> dict:
    """Savings E24 per partition, m EUR: (lower bound, upper bound)."""
    if LOW:
        # cautious end after local heads at the dearest rate, as in the paper
        return local_heads.net_saving()
    source = "savings_2024.txt"
    column = 5
    out = {}
    for line in (paths.DERIVED / source).read_text().splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if out and not line.strip():
            break  # the main table ends at the first empty line, variants follow below
        if cells[0] in balance.NAMES:
            low, high = (float(x) for x in re.findall(r"-?[\d.]+", cells[column]))
            out[cells[0]] = (low, high)
    return out


def main() -> None:
    savings = e24()
    fag_rows = balance.table("fag.txt")
    state_grant_rows = balance.table("state_grants.txt")
    state_grant_rows_2023 = balance.table("state_grants_2023.txt")
    pop = balance.merged_pop()
    out = ["Money balance per partition with E24, m EUR per year (balance_2024.py)",
           "Ranges: E24 lower to upper bound" + (" (cautious end after local heads, local_heads.txt)" if LOW else "") + "; state guidelines both ends", "",
           "Partition | Vorarlberg total | merged units | same with inflow | unchanged municipalities | "
           "Austria | municipalities of the other states | one-off m | years to break even, view of Austria | Vorarlberg / Austria"]
    total = balance.total_fag_population()
    variant = ["", "Variant: the state grants the merged units lose shared by population instead of going entirely to the unchanged municipalities",
               "Partition | share of population merged | merged units with inflow | unchanged municipalities"]
    passed_on = ["", "Variant: the state passes the state-grant part of the inflow on to the merged units",
                 "Partition | state-grant part of the inflow m | merged units with inflow"]
    older = ["", "Variant: state guideline of 2023 (euros of 2023) instead of the guideline in force (euros of 2026)",
             "Partition | change of the state grants m | merged units with inflow | unchanged municipalities"]
    for cut, name in balance.NAMES.items():
        savings_low, savings_high = savings[cut]
        fag = fag_rows[cut]
        inflow = float(fag[balance.FAG_INFLOW])
        winners = float(fag[balance.FAG_WINNERS])
        losers = float(fag[balance.FAG_LOSERS])
        unchanged_with_inflow = float(fag[balance.FAG_UNCHANGED_WITH_INFLOW])
        unchanged_without_inflow = float(fag[balance.FAG_UNCHANGED])
        grants_low, grants_high = (float(x) for x in re.findall(r"-?[\d.]+", state_grant_rows[cut][balance.STATE_GRANTS_TOTAL_CHANGE]))
        # share of the inflow that reaches merged units
        to_merged = float(fag[balance.FAG_INFLOW_BY_KEY]) - (unchanged_with_inflow - unchanged_without_inflow)

        whole = balance.format_range(savings_low + inflow, savings_high + inflow)
        merged = balance.format_range(winners + losers + savings_low + grants_low, winners + losers + savings_high + grants_high)
        merged_with_inflow = balance.format_range(winners + losers + to_merged + savings_low + grants_low,
                                          winners + losers + to_merged + savings_high + grants_high)
        unchanged = balance.format_range(unchanged_with_inflow - grants_high, unchanged_with_inflow - grants_low)
        merged_population = pop[cut]
        one_off = (merged_population * balance.CORE_NET / 1e6, merged_population * balance.EXTRA_HI / 1e6)
        if savings_low > 0:
            years = f"{one_off[0] / savings_high:.1f} to {one_off[1] / savings_low:.0f}"
        else:
            years = "never"
        ratio = f"{(savings_low + inflow) / savings_low:.1f} to {(savings_high + inflow) / savings_high:.1f}"
        # for Austria the FAG inflow and the state grants are shifts between public budgets
        austria = balance.format_range(savings_low, savings_high)
        out.append(f"{name} | {whole} | {merged} | {merged_with_inflow} | {unchanged} | {austria} | {-inflow:+.1f} | "
                   f"{one_off[0]:.1f} to {one_off[1]:.1f} | {years} | {ratio}")

        share = merged_population / total
        variant_merged = balance.format_range(winners + losers + to_merged + savings_low + (1 - share) * grants_low,
                                      winners + losers + to_merged + savings_high + (1 - share) * grants_high)
        variant_unchanged = balance.format_range(unchanged_with_inflow - (1 - share) * grants_high,
                                         unchanged_with_inflow - (1 - share) * grants_low)
        variant.append(f"{name} | {share:.0%} | {variant_merged} | {variant_unchanged}")
        grant_part = inflow - float(fag[balance.FAG_INFLOW_BY_KEY])
        passed_merged = balance.format_range(winners + losers + to_merged + grant_part + savings_low + grants_low,
                                             winners + losers + to_merged + grant_part + savings_high + grants_high)
        passed_on.append(f"{name} | {grant_part:.1f} | {passed_merged}")
        old_low, old_high = (float(x) for x in re.findall(r"-?[\d.]+", state_grant_rows_2023[cut][balance.STATE_GRANTS_TOTAL_CHANGE]))
        older_merged = balance.format_range(winners + losers + to_merged + savings_low + old_low,
                                            winners + losers + to_merged + savings_high + old_high)
        older_unchanged = balance.format_range(unchanged_with_inflow - old_high, unchanged_with_inflow - old_low)
        older.append(f"{name} | {balance.format_range(old_low, old_high)} | {older_merged} | {older_unchanged}")
    out += ["", "Inflow: gross, from the other states to Vorarlberg's municipal share; merged units and unchanged municipalities get the part by key (fag.txt).",
            "Austria: E24 only, the FAG inflow and the state grants are shifts between public budgets.",
            f"one-off: {balance.CORE_NET:.0f} to {balance.EXTRA_HI:.0f} EUR per inhabitant of the merged units (extraordinary balance, net), prices of 2024. Years: low costs / upper savings to high costs / lower savings."]
    if LOW:
        out += variant + passed_on + older
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / ("balance_2024_low.txt" if LOW else "balance_2024.txt")).write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
