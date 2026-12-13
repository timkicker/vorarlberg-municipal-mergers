"""Municipal tax shares under the FAG 2024 for each set of merged units.

Models how the municipal share of the joint federal taxes reaches Vorarlberg
(graded population key, § 11) and how it is split between the municipalities
inside the state (§ 13), first for today's municipalities and then for each
partition in CUTS.

Reads data/raw/bevstand_2024.csv, data/raw/vbg_overnight_stays.csv,
data/derived/pareto_partitions.csv and data/derived/pareto_candidates.csv.
Writes data/derived/fag.txt and data/derived/fag_units.csv.
"""

import collections
import csv
from typing import NamedTuple

import openpyxl

from mergers.source_columns import COL_MUNICIPALITY_CURRENT, COL_POPULATION_JAN1
from mergers import paths


# Statutory cities other than Vienna (FAG 2024 § 11(9), § 13(6))
STATUTORY_CITIES = {"10101", "10201", "20101", "20201", "30101", "30201", "30301", "30401",
            "40101", "40201", "40301", "50101", "60101", "70101"}
VIENNA = "90001"  # all Viennese districts are counted as this one municipality

# Advances 2025 in million euro, Austrian Association of Municipalities after BMF, table of March 2026
ADVANCE_VBG = 654.2
ADVANCE_AT = 13811.8
# land transfer tax of the municipalities 2025 by state, final accounts of the Federal Ministry of Finance
TAX_SHARES_FILE = "bmf_tax_shares_2025_brz.xlsx"
TAX_SHARES_SHEET = "Ertragsanteile GEMEINDEN"  # sheet of the municipal tax shares by state
TRANSFER_TAX_ROW = "Grunderwerbsteuer"  # land transfer tax
VORARLBERG_COLUMN = "Vorarlberg"
TOTAL_COLUMN = "Summe"
STATE_GRANT_SHARE = 0.128  # kept back as state grants, FAG 2024 § 13(1)

# split between the states, FAG 2024 § 11(6) no. 2: by population, by graded population key, by fixed key
SHARE_POPULATION = 0.17235
SHARE_GRADED = 0.58515
SHARE_FIX = 0.2425
FIX_VBG = 0.05640  # Vorarlberg's fixed key, same paragraph
FIX_VIENNA = 0.30165  # Vienna's fixed key

# extra share per inhabitant in Vorarlberg, § 13(6)
EXTRA_10 = 146.02  # municipalities from 10,000 inhabitants
EXTRA_20 = 175.01  # municipalities from 20,000 inhabitants

# the modelled pot is calibrated on the actual advances only if it misses them by more than this
CALIBRATION_TOLERANCE = 0.05

STAYS_YEAR = 2023  # overnight stays of the year before the population date

CUTS = ["Threshold 2000", "Threshold 3000", "Threshold 3500", "Threshold 5000",
        "official planning region", "official region", "official district"]
# columns of vbg_overnight_stays.csv of data.vorarlberg.gv.at
COL_YEAR = "berichtsjahr"  # reference year
COL_STAYS = "naechtigungen"  # overnight stays
COL_STAYS_MUNICIPALITY = "gkz"  # municipality code


def graded_population(n: float, statutory: bool = False, vienna: bool = False) -> float:
    """Graded population of a municipality with n inhabitants, § 11(9)."""
    if vienna or n > 50000:
        return n * 7 / 3
    if statutory:
        graded = 2 * n
        if n > 45000:
            graded += 10 / 3 * (n - 45000)
        return graded
    if n <= 10000:
        graded = n * (1 + 41 / 67)
        # the step to the next class is spread over the last 1,000 inhabitants below it
        if n > 9000:
            graded += 110 / 201 * (n - 9000)
        return graded
    if n <= 20000:
        graded = n * 5 / 3
        if n > 18000:
            graded += 10 / 3 * (n - 18000)
        return graded
    graded = 2 * n
    if n > 45000:
        graded += 10 / 3 * (n - 45000)
    return graded


def advance_share(n: float) -> float:
    """Extra share of a municipality with n inhabitants in Vorarlberg, § 13(6).

    The amount per inhabitant times the inhabitants; below each threshold it is
    phased in linearly so that the total does not jump.
    """
    if n <= 9300:
        return 0.0
    if n <= 10000:
        return (n - 9300) * EXTRA_10 * 10000 / 700
    if n <= 20000:
        extra = EXTRA_10 * n
        if n > 18000:
            extra += (n - 18000) * (EXTRA_20 - EXTRA_10) * 20000 / 2000
        return extra
    return EXTRA_20 * n


def overnight(n: float, stays: float) -> float:
    """Amount for overnight stays of a municipality with n inhabitants, § 13(8)."""
    if n > 10000:
        return 0.0
    if n <= 9300:
        rate = 0.90
    else:
        # phased out between 9,300 and 10,000 inhabitants
        rate = 0.90 * (10000 - n) / 700
    return rate * max(0.0, stays - 1000)


def load_population() -> dict:
    """Population on 1.1.2024 by municipality code, Vienna as one municipality."""
    population = collections.Counter()
    with open(paths.RAW / "bevstand_2024.csv") as f:
        for row in csv.DictReader(f, delimiter=";"):
            municipality_code = row[COL_MUNICIPALITY_CURRENT].split("-")[1]
            if municipality_code.startswith("9"):
                municipality_code = VIENNA
            population[municipality_code] += int(row[COL_POPULATION_JAN1])
    return population


def load_stays(year: int) -> dict:
    """Overnight stays in the given year by Vorarlberg municipality code."""
    stays = collections.Counter()
    with open(paths.RAW / "vbg_overnight_stays.csv") as f:
        for row in csv.DictReader(f, delimiter=";"):
            if int(row[COL_YEAR]) == year:
                stays[row[COL_STAYS_MUNICIPALITY]] += int(row[COL_STAYS] or 0)
    return stays


def austria_abs(pop: dict) -> tuple[float, float]:
    """Graded population of Austria and of Vorarlberg."""
    total = 0
    for municipality_code, inhabitants in pop.items():
        statutory = municipality_code in STATUTORY_CITIES
        vienna = municipality_code == VIENNA
        total += graded_population(inhabitants, statutory, vienna)
    vorarlberg = 0
    for municipality_code, inhabitants in pop.items():
        if municipality_code.startswith("8"):
            vorarlberg += graded_population(inhabitants)
    return total, vorarlberg


def distribute(units: dict, pop: dict, stays: dict, pot: float) -> dict:
    """Net tax shares of each unit inside Vorarlberg, § 13(3).

    The extra share and the overnight stay amount come off the top; what is left
    is split by graded population.
    """
    inhabitants = {}
    for unit, members in units.items():
        inhabitants[unit] = sum(pop[municipality_code] for municipality_code in members)
    extra = {unit: advance_share(inhabitants[unit]) for unit in units}
    night = {}
    for unit, members in units.items():
        unit_stays = sum(stays.get(municipality_code, 0) for municipality_code in members)
        night[unit] = overnight(inhabitants[unit], unit_stays)
    graded = {unit: graded_population(inhabitants[unit]) for unit in units}
    rest = pot - sum(extra.values()) - sum(night.values())
    graded_total = sum(graded.values())
    shares = {}
    for unit in units:
        by_graded = rest * graded[unit] / graded_total
        shares[unit] = {"inh": inhabitants[unit], "extra": extra[unit], "stays": night[unit],
                        "abs": by_graded, "total": extra[unit] + night[unit] + by_graded}
    return shares


class Pot(NamedTuple):
    """The pools of the uniform key and the graded populations they are split by."""

    pool: float  # pot of the uniform key for Austria, m EUR, calibrated on Vorarlberg if needed
    pot_vorarlberg: float  # EUR to split among the Vorarlberg municipalities
    graded_austria: float  # graded population of Austria
    graded_vorarlberg: float  # graded population of Vorarlberg


def vorarlberg_pot(pop: dict, vorarlberg_codes: list) -> tuple[Pot, list[str]]:
    """Model the uniform key; return the pot and the lines that report on it."""
    pop_at = sum(pop.values())
    pop_v = sum(pop[municipality_code] for municipality_code in vorarlberg_codes)
    abs_at, abs_v = austria_abs(pop)
    transfer_tax_at, transfer_tax_v = land_transfer_tax()
    pool = ADVANCE_AT - transfer_tax_at
    model_v = pool * (SHARE_POPULATION * pop_v / pop_at + SHARE_GRADED * abs_v / abs_at + SHARE_FIX * FIX_VBG)
    # the land transfer tax goes to the municipality where it arises (§ 11(6)(1)), so it is taken out of the pot
    actual_v = ADVANCE_VBG - transfer_tax_v
    report = [
        "Shares of joint federal taxes under FAG 2024 per partition (fag.py)",
        "",
        f"Population 1.1.2024: Austria {pop_at:,}, Vorarlberg {pop_v:,}, Vienna {pop[VIENNA]:,}",
        f"Share of Vorarlberg: population {pop_v / pop_at:.4%}, graded key {abs_v / abs_at:.4%}",
        (f"Pot of the uniform key {pool:,.1f} m; model Vorarlberg {model_v:,.1f} m, "
         f"advances without the land transfer tax of Vorarlberg ({transfer_tax_v:,.1f} m) {actual_v:,.1f} m, "
         f"deviation {model_v / actual_v - 1:+.1%}"),
    ]
    calibration = 1.0
    if abs(model_v / actual_v - 1) > CALIBRATION_TOLERANCE:
        calibration = actual_v / model_v
        report.append(f"Deviation over 5 %, pot calibrated on Vorarlberg (factor {calibration:.3f})")
    pool *= calibration
    vienna_share = (SHARE_POPULATION * pop[VIENNA] / pop_at
                    + SHARE_GRADED * graded_population(pop[VIENNA], vienna=True) / abs_at
                    + SHARE_FIX * FIX_VIENNA)
    report.append(f"Share of Vienna as a municipality in the pot {vienna_share:.1%} (the ceiling in § 12 counts state and municipality together "
                  f"and applies only above 30.4 % of both; not applied)")
    pot_v = actual_v * (1 - STATE_GRANT_SHARE) * 1e6  # without the land transfer tax, which follows local yield (§ 11(6)(1))
    return Pot(pool, pot_v, abs_at, abs_v), report


def land_transfer_tax() -> tuple[float, float]:
    """Municipal land transfer tax 2025, Austria and Vorarlberg, m EUR, from the final accounts."""
    workbook = openpyxl.load_workbook(paths.RAW / TAX_SHARES_FILE, read_only=True, data_only=True)
    rows = list(workbook[TAX_SHARES_SHEET].iter_rows(values_only=True))
    header = next(row for row in rows if VORARLBERG_COLUMN in row)
    line = next(row for row in rows if row[0] == TRANSFER_TAX_ROW)
    return line[header.index(TOTAL_COLUMN)] / 1e6, line[header.index(VORARLBERG_COLUMN)] / 1e6


def other_states_pot(pot: Pot) -> float:
    """EUR of the uniform key that go to the municipalities of the other eight states, Vienna included."""
    return pot.pool * 1e6 - pot.pot_vorarlberg / (1 - STATE_GRANT_SHARE)


def by_key(inflow: float) -> float:
    """Part of an inflow that the key passes on to the municipalities; the rest goes to the state grants."""
    return inflow * (1 - STATE_GRANT_SHARE)


def graded_inflow(units: dict, pop: dict, pot: Pot) -> float:
    """EUR that reach Vorarlberg's municipal share from the other states when its municipalities merge
    into units, before the state grants are kept back (gross).

    Merged units raise Vorarlberg's graded population and so its share of the graded part.
    """
    abs_v_merged = sum(graded_population(sum(pop[municipality_code] for municipality_code in members))
                       for members in units.values())
    share_before = pot.graded_vorarlberg / pot.graded_austria
    share_after = abs_v_merged / (pot.graded_austria - pot.graded_vorarlberg + abs_v_merged)
    return pot.pool * SHARE_GRADED * (share_after - share_before) * 1e6


def units_of(rows: list, cut: str) -> dict:
    """Municipality codes per unit of one partition."""
    units = collections.defaultdict(list)
    for row in rows:
        units[row[cut]].append(row["gkz"])
    return units


def unit_records(cut: str, units: dict, base: dict, with_inflow: dict, without_inflow: dict, names: dict) -> list[dict]:
    """One row of fag_units.csv per unit of the partition."""
    records = []
    for unit, members in units.items():
        before = sum(base[municipality_code]["total"] for municipality_code in members)
        records.append({
            "partition": cut, "unit": unit, "municipalities": len(members), "pop": with_inflow[unit]["inh"],
            "before_eur": round(before), "after_without_inflow_eur": round(without_inflow[unit]["total"]),
            "after_with_inflow_eur": round(with_inflow[unit]["total"]),
            "diff_per_capita": round((with_inflow[unit]["total"] - before) / with_inflow[unit]["inh"], 1),
            "members": ";".join(names.get(code, code) for code in members)})
    return records


def partition_row(cut: str, units: dict, pop: dict, base: dict, inflow: float,
                  with_inflow: dict, without_inflow: dict, savings: float, pot: Pot) -> str:
    """One line of the partition table."""
    gain = 0.0
    loss = 0.0
    unchanged_diff = 0.0
    unchanged_worst = 0.0
    unchanged_with_inflow = 0.0
    unchanged_with_inflow_worst = 0.0
    for unit, members in units.items():
        before = sum(base[municipality_code]["total"] for municipality_code in members)
        diff = without_inflow[unit]["total"] - before
        if len(members) == 1:
            unchanged_diff += diff
            unchanged_worst = min(unchanged_worst, diff / before)
            diff_with_inflow = with_inflow[unit]["total"] - before
            unchanged_with_inflow += diff_with_inflow
            unchanged_with_inflow_worst = min(unchanged_with_inflow_worst, diff_with_inflow / before)
        elif diff >= 0:
            gain += diff
        else:
            loss += diff
    crossed = 0
    for unit, members in units.items():
        merged = len(members) > 1
        now_over = with_inflow[unit]["inh"] > 10000
        all_under_before = all(pop[municipality_code] <= 10000 for municipality_code in members)
        if merged and now_over and all_under_before:
            crossed += 1
    extra_change = sum(x["extra"] for x in without_inflow.values()) - sum(b["extra"] for b in base.values())
    stays_change = sum(x["stays"] for x in without_inflow.values()) - sum(b["stays"] for b in base.values())
    return " | ".join([cut, str(len(units)), str(crossed), f"{inflow / 1e6:.1f}", f"{savings:.1f}",
                       f"{extra_change / 1e6:.1f}", f"{stays_change / 1e6:.1f}", f"{gain / 1e6:.1f}", f"{loss / 1e6:.1f}",
                       f"{unchanged_diff / 1e6:.1f}", f"{unchanged_worst:.1%}",
                       f"{unchanged_with_inflow / 1e6:.1f}", f"{unchanged_with_inflow_worst:.1%}", f"{by_key(inflow) / 1e6:.1f}",
                       f"{inflow / other_states_pot(pot):.3%}"])


def main() -> None:
    pop = load_population()
    stays = load_stays(STAYS_YEAR)
    vorarlberg_codes = sorted(municipality_code for municipality_code in pop if municipality_code.startswith("8"))

    pot, out = vorarlberg_pot(pop, vorarlberg_codes)
    stays_v = sum(stays.get(municipality_code, 0) for municipality_code in vorarlberg_codes)
    out.append(f"Pot for distribution in Vorarlberg without land transfer tax after deducting 12.8 %: {pot.pot_vorarlberg / 1e6:,.1f} m; overnight stays 2023 {stays_v:,}")
    out.append("")

    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    candidates = {row["name"]: row for row in csv.DictReader(open(paths.DERIVED / "pareto_candidates.csv"))}
    names = {row["gkz"]: row["municipality"] for row in rows}
    base = distribute({code: [code] for code in vorarlberg_codes}, pop, stays, pot.pot_vorarlberg)
    out.append(f"Today: extra share {sum(b['extra'] for b in base.values()) / 1e6:.1f} m, "
               f"overnight stay amount {sum(b['stays'] for b in base.values()) / 1e6:.1f} m, "
               f"municipalities over 10,000: {sum(1 for b in base.values() if b['inh'] > 10000)}")
    out.append("")
    head = ("Partition", "Units", "New over 10,000", "Inflow m", "Savings m",
            "Extra share +m", "Overnight stays +m", "Winners m", "Losers m",
            "Unchanged m", "Unchanged % max", "With inflow m", "With inflow % max", "Inflow by key m",
            "Inflow % of the other states' pot")
    out.append(" | ".join(head))
    units_by = []
    for cut in CUTS:
        units = units_of(rows, cut)
        inflow = graded_inflow(units, pop, pot)
        with_inflow = distribute(units, pop, stays, pot.pot_vorarlberg + by_key(inflow))
        without_inflow = distribute(units, pop, stays, pot.pot_vorarlberg)
        savings = float(candidates[cut]["E_main"]) / 1e6 if cut in candidates else float("nan")
        units_by += unit_records(cut, units, base, with_inflow, without_inflow, names)
        out.append(partition_row(cut, units, pop, base, inflow, with_inflow, without_inflow, savings, pot))
    out.append("")
    out.append("Winners, losers and unchanged: shift inside Vorarlberg without inflow from outside,")
    out.append("per unit against the sum of its predecessors. Savings: E_main from pareto_candidates.csv.")
    out.append("Inflow: from the other states to Vorarlberg's municipal share, gross; by key: the part the key passes on,")
    out.append(f"after {STATE_GRANT_SHARE:.1%} is kept back as state grants (§ 13(1)). With inflow: distribution with the part by key.")
    (paths.DERIVED / "fag.txt").write_text("\n".join(out) + "\n")
    with open(paths.DERIVED / "fag_units.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(units_by[0]))
        writer.writeheader()
        writer.writerows(units_by)
    print("\n".join(out))


if __name__ == "__main__":
    main()
