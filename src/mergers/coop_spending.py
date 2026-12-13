"""What the municipalities of Vorarlberg already spend through other municipalities and unions, 2024.

Accounts follow the chart of accounts for municipalities (VRV 2015, annex 3b, version BGBl. II
316/2023). Narrow: transfers to municipalities, municipal unions without market activity and
municipal funds, current (752) and capital (772), outside sub-section 000, where the pension fund
of the mayors is booked. Wide: narrow plus transfers to enterprises (755, 775) whose account text
names a union, such as water, sewage and waste unions with market activity. With charges: wide
plus lines of account 720 (charges for services) whose text names another municipality or a
union; the rest of 720 is mostly internal charging. The account texts taken in beyond the narrow
measure are listed in the output. The base is the operating and investment
payments (MVAG 32 and 34) of the same file.

Reads the offenerhaushalt files of 2024 and the population of fag.py.
Writes data/derived/coop_spending.txt.
"""

import collections
import csv
import re
import statistics
import sys

from mergers import elected_bodies
from mergers import fag
from mergers import paths
from mergers import personnel

YEAR = 2024
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_ACCOUNT = "Konto-Grp"  # account group
COL_ACCOUNT_TEXT = "Konto-Text"  # account text
COL_MVAG = "Mvag"  # MVAG code
COL_VALUE = "Wert"  # amount
NARROW_ACCOUNTS = ("752", "772")
ENTERPRISE_ACCOUNTS = ("755", "775")
UNION_WORD = re.compile("verband", re.IGNORECASE)  # "Verband" = union, in the account text
CHARGE_ACCOUNT = "720"  # charges for services, mixes payments to others with internal charges
# account texts of 720 that name another municipality or a union (school upkeep is paid to the municipality running the school)
OTHER_BODY = re.compile(r"verband|gem\.\s*verb|gemeindeverb|andere\w* gemeinde|an gemeinde|ersätze an gemeinden|schulerhaltung", re.IGNORECASE)
PENSION_SUBSECTION = "000"
PAYMENT_GROUPS = ("32", "34")
GROUP_NAMES = {
    "0": "representation and administration", "1": "public order and safety",
    "2": "education, childcare, sport", "3": "art and culture", "4": "social welfare and housing",
    "5": "health", "6": "roads and transport", "7": "economic development", "8": "services",
    "9": "finance",
}


def collect():
    """Per municipality: narrow, wide and all payments; per group: narrow and wide; texts of the wide part."""
    narrow = collections.Counter()
    wide = collections.Counter()
    charges = collections.Counter()
    charge_texts = collections.Counter()
    payments = collections.Counter()
    pension = 0.0
    by_group = collections.defaultdict(collections.Counter)
    texts = collections.Counter()
    pattern = f"offenerhaushalt_*_{YEAR}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        code = path.name.split("_")[1]
        with open(path, encoding="utf-8-sig") as file:
            for row in csv.DictReader(file, delimiter=";"):
                if row[COL_MVAG][:2] not in PAYMENT_GROUPS:
                    continue
                value = personnel.parse_number(row[COL_VALUE])
                payments[code] += value
                account, subsection = row[COL_ACCOUNT], row[COL_SUBSECTION]
                if account in NARROW_ACCOUNTS:
                    if subsection == PENSION_SUBSECTION:
                        pension += value
                        continue
                    narrow[code] += value
                    wide[code] += value
                    by_group[subsection[0]]["narrow"] += value
                    by_group[subsection[0]]["wide"] += value
                elif account in ENTERPRISE_ACCOUNTS and UNION_WORD.search(row[COL_ACCOUNT_TEXT]):
                    wide[code] += value
                    by_group[subsection[0]]["wide"] += value
                    texts[row[COL_ACCOUNT_TEXT].strip()] += value
                elif account == CHARGE_ACCOUNT and OTHER_BODY.search(row[COL_ACCOUNT_TEXT]):
                    charges[code] += value
                    by_group[subsection[0]]["charges"] += value
                    charge_texts[row[COL_ACCOUNT_TEXT].strip()] += value
    return narrow, wide, charges, payments, pension, by_group, texts, charge_texts


def main() -> None:
    narrow, wide, charges, payments, pension, by_group, texts, charge_texts = collect()
    with_charges = {code: wide[code] + charges[code] for code in payments}
    population = fag.load_population()
    codes = sorted(payments)
    total_payments = sum(payments.values())
    out = ["Spending through other municipalities and unions, Vorarlberg 2024 (coop_spending.py)",
           f"{len(codes)} municipalities with an account-level file; base: payments MVAG 32 and 34 of the same files, {total_payments / 1e6:,.1f} m",
           f"narrow: accounts {', '.join(NARROW_ACCOUNTS)} outside sub-section {PENSION_SUBSECTION}; "
           f"wide: plus accounts {', '.join(ENTERPRISE_ACCOUNTS)} whose text names a union",
           f"left out: mayors' pension fund in sub-section {PENSION_SUBSECTION}, {pension / 1e6:.1f} m",
           "",
           f"narrow {sum(narrow.values()) / 1e6:,.1f} m = {sum(narrow.values()) / total_payments:.1%} of payments; "
           f"wide {sum(wide.values()) / 1e6:,.1f} m = {sum(wide.values()) / total_payments:.1%}; "
           f"with charges {sum(with_charges.values()) / 1e6:,.1f} m = {sum(with_charges.values()) / total_payments:.1%}",
           "",
           "Task group | narrow m | wide m | with charges m"]
    for group in sorted(by_group):
        out.append(f"  {group} {GROUP_NAMES[group]} | {by_group[group]['narrow'] / 1e6:.1f} | {by_group[group]['wide'] / 1e6:.1f} | "
                   f"{(by_group[group]['wide'] + by_group[group]['charges']) / 1e6:.1f}")
    out += ["", "Size class | municipalities | median share narrow | wide | with charges | median EUR per inhabitant with charges"]
    for low, high in elected_bodies.CLASSES:
        members = [code for code in codes if low <= population[code] <= high]
        if not members:
            continue
        label = f"{low:,} to {high:,}" if high < elected_bodies.OPEN_TOP else f"{low:,} and more"
        out.append(f"  {label} | {len(members)} | {statistics.median(narrow[c] / payments[c] for c in members):.1%} | "
                   f"{statistics.median(wide[c] / payments[c] for c in members):.1%} | "
                   f"{statistics.median(with_charges[c] / payments[c] for c in members):.1%} | "
                   f"{statistics.median(with_charges[c] / population[c] for c in members):,.0f}")
    out += ["", "Account texts in the wide part (755, 775), m:"]
    out += [f"  {text} | {value / 1e6:.2f}" for text, value in texts.most_common()]
    out += ["", f"Account texts taken from {CHARGE_ACCOUNT}, m:"]
    out += [f"  {text} | {value / 1e6:.2f}" for text, value in charge_texts.most_common()]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "coop_spending.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
