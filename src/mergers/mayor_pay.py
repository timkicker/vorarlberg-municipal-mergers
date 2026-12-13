"""Statutory floor and ceiling of mayors' monthly pay per cut (Vorarlberg, LGBl.Nr. 54/2011 § 1).

Amounts as laid down in 2011, without the overnight stay supplement. From 2012 all floors and
ceilings change each year by the same factor (§ 2 of the ordinance with § 4 of the pay law), so
the euro sums are those of 2011 and lie below today's, while the changes in per cent hold for
every year. For each partition the floors and ceilings of all its units are summed, merged or not.

The second part puts the band into euros of 2024 and per year. The four ceilings of 2011 are
exactly 60, 85, 115 and 140 % of 8,522.20 EUR, the base amount of the federal pay limit law in
2011; the base amount I for states and municipalities in 2024 is 10,830.21 EUR (notice of the
Court of Audit of 1 December 2023). Pay is due 14 times a year. Above 20,000 inhabitants the
ordinance only says the mayor may not earn more than a member of the state government, so the
federal limit for that office (180 % of the base amount) stands in as the ceiling. The band is
compared with account 721 (pay of the elected bodies) in sub-section 000 of the closing accounts,
which in almost every file lumps the mayor together with the council.

Reads data/derived/administration_2016_2019.csv, data/derived/pareto_partitions.csv,
data/derived/savings_2024_low.txt, the offenerhaushalt files of 2024 and the population of fag.py.
Writes data/derived/mayor_pay.txt.
"""

import collections
import csv
import sys

from mergers import debt
from mergers import fag
from mergers import local_heads
from mergers import paths

CUTS = ("Status quo", "Threshold 2000", "Threshold 3000", "Threshold 3500", "Threshold 5000", "official planning region")

VORARLBERG_PREFIX = "8"  # municipality codes of Vorarlberg start with 8

# floor of the monthly pay, LGBl.Nr. 54/2011 § 1: (inhabitants up to, euros)
FLOOR = (
    (500, 1653.29),
    (1000, 1806.67),
    (1500, 1968.62),
    (2000, 2156.13),
    (3000, 2292.46),
    (5000, 2445.88),
    (7000, 2965.74),
    (10000, 3357.78),
    (15000, 3766.78),
    (float("inf"), 4388.90),
)
# ceiling of the monthly pay, LGBl.Nr. 54/2011 § 1: (inhabitants up to, euros); none above 20,000
CEIL = (
    (1000, 5113.35),
    (5000, 7243.85),
    (10000, 9800.53),
    (20000, 11931.11),
)


BASE_2011 = 8522.20  # EUR, base amount implied by the ceilings of the ordinance
BASE_2024 = 10830.21  # EUR, base amount I 2024, notice of the Court of Audit of 1 December 2023
CEILING_SHARES = (0.60, 0.85, 1.15, 1.40)  # ceilings of the ordinance as shares of BASE_2011
STATE_MINISTER_SHARE = 1.80  # federal limit for a member of the state government, share of the base amount
PAYMENTS_PER_YEAR = 14
YEAR = 2024
CUTS_2024 = ("Status quo",) + local_heads.CUTS
ACCOUNT_ELECTED_BODIES = "721"
SUBSECTION_ELECTED_BODIES = "000"
COL_MUNICIPALITY_CODE = "Gemeindekennziffer"  # municipality code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_VALUE = "Wert"  # amount
COL_NAME = "Gemeindename"  # municipality name
COL_ACCOUNT_TEXT = "Konto-Text"  # account text
MAYOR_WORD = "rgermeister"  # part of "Bürgermeister", mayor
# words in an account text that show it covers other elected officials besides the mayor
OTHER_BODIES = ("mandatar", "gemeinder", "gemeindevertret", "gde.vertret", "ausschu", "div.", ", gr")
TRAVEL_ONLY = "spesen"  # lines for travel expenses alone are left out


def band(population: float, table) -> float | None:
    """Amount of the first band whose upper limit the population does not exceed, None above the last."""
    for upper_limit, amount in table:
        if population <= upper_limit:
            return amount
    return None


def load_population() -> dict[str, float]:
    with open(paths.DERIVED / "administration_2016_2019.csv", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    return {row["gkz"]: float(row["population"]) for row in rows if row["gkz"].startswith(VORARLBERG_PREFIX)}


def account_721() -> dict[str, float]:
    """Account 721 in sub-section 000 by municipality code, offenerhaushalt files of YEAR."""
    out = {}
    for path in paths.require(paths.RAW / "offenerhaushalt", f"offenerhaushalt_*_{YEAR}_ra_fhh_gemeinde.csv"):
        total = 0.0
        with open(path, encoding="utf-8-sig") as file:
            for row in csv.DictReader(file, delimiter=";"):
                if row[COL_SUBSECTION] == SUBSECTION_ELECTED_BODIES and row[COL_ACCOUNT] == ACCOUNT_ELECTED_BODIES:
                    total += debt.parse_decimal(row[COL_VALUE])
        out[path.name.split("_")[1]] = total
    return out


def mayor_lines() -> dict[str, tuple[str, float]]:
    """Account 721 in sub-section 000 whose text names the mayor and nobody else, by municipality code."""
    out = {}
    for path in paths.require(paths.RAW / "offenerhaushalt", f"offenerhaushalt_*_{YEAR}_ra_fhh_gemeinde.csv"):
        with open(path, encoding="utf-8-sig") as file:
            for row in csv.DictReader(file, delimiter=";"):
                text = row[COL_ACCOUNT_TEXT].lower()
                if (row[COL_SUBSECTION] == SUBSECTION_ELECTED_BODIES and row[COL_ACCOUNT] == ACCOUNT_ELECTED_BODIES
                        and MAYOR_WORD in text and TRAVEL_ONLY not in text
                        and not any(word in text for word in OTHER_BODIES)):
                    name, total = out.get(row[COL_MUNICIPALITY_CODE], (row[COL_NAME], 0.0))
                    out[row[COL_MUNICIPALITY_CODE]] = (name, total + debt.parse_decimal(row[COL_VALUE]))
    return out


def yearly_band(inhabitants: float, factor: float) -> tuple[float, float]:
    """Floor and ceiling of a mayor's pay per year in euros of YEAR."""
    floor = band(inhabitants, FLOOR) * factor * PAYMENTS_PER_YEAR
    ceiling = band(inhabitants, CEIL)
    ceiling = ceiling * factor if ceiling else STATE_MINISTER_SHARE * BASE_2024
    return floor, ceiling * PAYMENTS_PER_YEAR


def lines_2024() -> list[str]:
    """Band per partition in euros of YEAR, against account 721 and against the saving on elected bodies."""
    implied = [ceiling / share for (_, ceiling), share in zip(CEIL, CEILING_SHARES)]
    factor = BASE_2024 / BASE_2011
    population = fag.load_population()
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        partition_rows = list(csv.DictReader(file))
    booked = account_721()
    with_file = [row["gkz"] for row in partition_rows if row["gkz"] in booked]
    floor_files = sum(yearly_band(population[code], factor)[0] for code in with_file)
    ceiling_files = sum(yearly_band(population[code], factor)[1] for code in with_file)
    booked_total = sum(booked[code] for code in with_file)
    organs = local_heads.organ_savings()
    out = ["", f"Yearly pay in euros of {YEAR}: factor {BASE_2024:,.2f} / {BASE_2011:,.2f} = {factor:.4f}, "
           f"{PAYMENTS_PER_YEAR} payments, population 1.1.{YEAR}",
           "  ceilings of 2011 over their shares: " + ", ".join(f"{value:,.2f}" for value in implied),
           f"  above 20,000 inhabitants ceiling = {STATE_MINISTER_SHARE:.0%} of the base amount "
           f"({STATE_MINISTER_SHARE * BASE_2024:,.2f} per month)",
           "",
           f"Account {ACCOUNT_ELECTED_BODIES} in sub-section {SUBSECTION_ELECTED_BODIES}, {len(with_file)} municipalities with a file: "
           f"{booked_total / 1e6:.2f} m; mayors' band for the same municipalities {floor_files / 1e6:.2f} to {ceiling_files / 1e6:.2f} m "
           f"= {floor_files / booked_total:.0%} to {ceiling_files / booked_total:.0%} of the account",
           "",
           "Partition | mayors | band m per year | saving against status quo m | saving on elected bodies O m"]
    status_quo = None
    for cut in CUTS_2024:
        unit_population = collections.defaultdict(float)
        for row in partition_rows:
            unit_population[row[cut]] += population[row["gkz"]]
        bands = [yearly_band(inhabitants, factor) for inhabitants in unit_population.values()]
        floor = sum(low for low, _ in bands) / 1e6
        ceiling = sum(high for _, high in bands) / 1e6
        status_quo = status_quo or (floor, ceiling)
        organ = organs.get(cut)
        organ_text = f"{organ[0]:.2f} to {organ[1]:.2f}" if organ else "-"
        out.append(f"  {cut} | {len(unit_population)} | {floor:.2f} to {ceiling:.2f} | "
                   f"{status_quo[0] - floor:.2f} to {status_quo[1] - ceiling:.2f} | {organ_text}")
    out += ["", "Band only: no overnight stay supplement, no employer contributions, no deputy mayor or council.",
            "",
            f"Check: account {ACCOUNT_ELECTED_BODIES} lines in sub-section {SUBSECTION_ELECTED_BODIES} whose text names only the mayor "
            "(some include travel costs)",
            "Municipality | inhabitants | booked | floor | ceiling | booked over ceiling"]
    for code, (name, total) in sorted(mayor_lines().items(), key=lambda item: item[1][0]):
        low, high = yearly_band(population[code], factor)
        out.append(f"  {name.strip(chr(34))} | {population[code]:,.0f} | {total:,.0f} | {low:,.0f} | {high:,.0f} | {total / high - 1:+.1%}")
    return out


def main() -> None:
    population = load_population()
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        partition_rows = list(csv.DictReader(file))
    out = [
        "Range of mayors' pay per partition (mayor_pay.py)",
        "Source: ordinance LGBl.Nr. 54/2011 § 1(1) and (2), amounts of 2011, without the overnight stay supplement",
        "Every amount changes each year by the same factor (§ 2), so the change in per cent holds for every year",
        "",
        "Partition | mayors | sum of floors per month | change | sum of ceilings (units up to 20,000) | units over 20,000",
    ]
    status_quo_floors = None  # the first cut, the status quo, is the base of the change
    for cut in CUTS:
        unit_population = collections.defaultdict(float)
        for row in partition_rows:
            unit_population[row[cut]] += population[row["gkz"]]
        floors = sum(band(inhabitants, FLOOR) for inhabitants in unit_population.values())
        ceilings = [band(inhabitants, CEIL) for inhabitants in unit_population.values()]
        status_quo_floors = status_quo_floors or floors
        ceiling_sum = sum(ceiling for ceiling in ceilings if ceiling)
        over_ceiling_table = sum(1 for ceiling in ceilings if ceiling is None)
        out.append(f"  {cut} | {len(unit_population)} | {floors:,.0f} | {floors / status_quo_floors - 1:+.1%} | {ceiling_sum:,.0f} | {over_ceiling_table}")
    out += lines_2024()
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "mayor_pay.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
