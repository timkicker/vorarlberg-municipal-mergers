"""Profile per municipality for two cuts: travel time to the seat, tax shares, base grant, loans.

For each municipality the per-inhabitant values today and in its unit are set side by side:
net shares of federal taxes (FAG 2024, see fag.py), the base amount of the state guideline
(state_grants.py) and the outstanding loans per FAG inhabitant, together with the drive time
to the seat, the largest member.

Reads data/raw/vbg_population_fag.csv and vbg_loans.csv, the
population and overnight stays through fag, and from data/derived pareto_partitions.csv and
travel_time_seat.csv. Writes data/derived/profiles.csv and data/derived/profiles.txt.
"""

import collections
import csv
import sys

from mergers import debt
from mergers import fag
from mergers import state_grants
from mergers import paths

CUTS = ("Threshold 3500", "Threshold 5000")
ACCOUNTS_YEAR = 2024  # year of the FAG population and the loans
# Columns of vbg_population_fag.csv and vbg_loans.csv (open data of the state of Vorarlberg)
COL_YEAR = "berichtsjahr"  # reference year, both files
COL_POPULATION = "bevoelkerung"  # FAG population
COL_LOANS_END = "darlehensendstand"  # outstanding loans at the end of the year
VORARLBERG_CODE_PREFIX = "8"  # municipality codes of Vorarlberg start with the state number 8
WORSE_BY = 0.5  # EUR per inhabitant; smaller changes do not count as worse
FAR_MINUTES = 20  # municipalities farther from the seat are listed
LARGEST = 5  # municipalities listed per measure
# measure, label and the sign that makes a loss positive: less tax shares or base grant, more loans
MEASURES = (("d_shares", "tax shares", -1), ("d_base", "base grant", -1), ("d_loans", "loans", 1))


def tax_shares(units: dict, pop: dict, stays: dict) -> dict:
    """Net tax shares per unit as in fag.main, pot including the inflow from other states."""
    vorarlberg = [code for code in pop if code.startswith(VORARLBERG_CODE_PREFIX)]
    pot, _ = fag.vorarlberg_pot(pop, vorarlberg)
    return fag.distribute(units, pop, stays, pot.pot_vorarlberg + fag.by_key(fag.graded_inflow(units, pop, pot)))


def loans() -> tuple[dict, dict]:
    """FAG population and outstanding loans at the end of ACCOUNTS_YEAR, by municipality code."""
    fag_population = {}
    outstanding = {}
    for row in csv.DictReader((paths.RAW / "vbg_population_fag.csv").open(encoding="utf-8"), delimiter=";"):
        if int(row[COL_YEAR]) == ACCOUNTS_YEAR:
            fag_population[row["gkz"]] = float(row[COL_POPULATION])
    for row in csv.DictReader((paths.RAW / "vbg_loans.csv").open(encoding="utf-8"), delimiter=";"):
        if int(row[COL_YEAR]) == ACCOUNTS_YEAR:
            outstanding[row["gkz"]] = debt.parse_decimal(row[COL_LOANS_END])
    return fag_population, outstanding


def partition_records(partition, rows, name, pop, stays, travel, base, fag_population, outstanding) -> list[dict]:
    """One profile per municipality for one partition."""
    units = collections.defaultdict(list)
    for row in rows:
        units[row[partition]].append(row["gkz"])
    merged_shares = tax_shares(units, pop, stays)
    records = []
    for unit, members in units.items():
        unit_pop = sum(pop[code] for code in members)
        seat = max(members, key=lambda code: pop[code])
        unit_fag_population = sum(fag_population[code] for code in members)
        unit_loans = sum(outstanding.get(code, 0.0) for code in members)
        for code in members:
            record = {
                "partition": partition,
                "gkz": code,
                "municipality": name[code],
                "population": pop[code],
                "unit": unit,
                "members": len(members),
                "seat": name[seat],
                "drive_min": float(travel[code][seat]),
                "shares_now_pc": base[code]["total"] / pop[code],
                "shares_unit_pc": merged_shares[unit]["total"] / unit_pop,
                "base_now_pc": state_grants.base_amount(pop[code]) / pop[code],
                "base_unit_pc": state_grants.base_amount(unit_pop) / unit_pop,
                "loans_now_pc": outstanding.get(code, 0.0) / fag_population[code],
                "loans_unit_pc": unit_loans / unit_fag_population,
            }
            record["d_shares"] = record["shares_unit_pc"] - record["shares_now_pc"]
            record["d_base"] = record["base_unit_pc"] - record["base_now_pc"]
            record["d_loans"] = record["loans_unit_pc"] - record["loans_now_pc"]
            records.append(record)
    return records


def summary_lines(partition: str, records: list[dict]) -> list[str]:
    merged = [record for record in records if record["members"] > 1]
    lines = [f"{partition}: {len(records)} municipalities, of these in units with a merger {len(merged)}"]
    for key, label, sign in MEASURES:
        worse = [record for record in merged if sign * record[key] > WORSE_BY]
        largest = sorted(merged, key=lambda record: sign * record[key], reverse=True)[:LARGEST]
        lines.append(f"  {label}: worse {len(worse)}; largest: " + ", ".join(f"{record['municipality']} {record[key]:+,.0f}" for record in largest))
    worse_in_all = [record for record in merged if record["d_shares"] < -WORSE_BY and record["d_base"] < -WORSE_BY and record["d_loans"] > WORSE_BY]
    lines.append(f"  worse in all three: {len(worse_in_all)}" + (": " + ", ".join(record["municipality"] for record in worse_in_all) if worse_in_all else ""))
    far = [record for record in merged if record["drive_min"] > FAR_MINUTES]
    far_text = ""
    if far:
        far_text = ": " + ", ".join(f"{record['municipality']} {record['drive_min']:.0f}" for record in sorted(far, key=lambda record: -record["drive_min"]))
    lines.append(f"  over 20 minutes to the seat: {len(far)}" + far_text)
    lines.append("")
    return lines


def write_profiles(records: list[dict]) -> None:
    with open(paths.DERIVED / "profiles.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]))
        writer.writeheader()
        for record in records:
            writer.writerow({key: (round(value, 1) if isinstance(value, float) else value) for key, value in record.items()})


def main() -> None:
    pop = fag.load_population()
    stays = fag.load_stays(2023)
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8")))
    name = {row["gkz"]: row["municipality"] for row in rows}
    travel = {row["from_gkz"]: row for row in csv.DictReader(open(paths.DERIVED / "travel_time_seat.csv", encoding="utf-8"))}
    fag_population, outstanding = loans()
    missing_loans = sorted(name[code] for code in name if code not in outstanding)
    base = tax_shares({code: [code] for code in name}, pop, stays)
    all_records = []
    lines = ["Profile per municipality (profiles.py)", "", f"loans {ACCOUNTS_YEAR} missing for: {', '.join(missing_loans) or 'none'} (counted as 0)", ""]
    for partition in CUTS:
        records = partition_records(partition, rows, name, pop, stays, travel, base, fag_population, outstanding)
        all_records += records
        lines += summary_lines(partition, records)
    write_profiles(all_records)
    text = "\n".join(lines)
    print(text)
    (paths.DERIVED / "profiles.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
