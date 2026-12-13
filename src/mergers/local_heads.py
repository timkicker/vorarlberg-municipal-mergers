"""Yearly cost of one local head (GG § 27(3)) for every municipality absorbed in a merger.

The council may appoint local heads, so the generous end is no cost at all. The paid rates come
from the pay ordinances of Vorarlberg municipalities that have local heads:
- Nenzing (ordinance of 2025, § 2(3)): 3 % of the reference pay of § 1(1)(g) of the pay law,
  12 times a year, EUR 523.89 a month.
- Feldkirch (ordinance of 15.12.2015, § 4, base rate as amended in 2025): a base rate of 4.7875 %
  of the reference pay plus a share of 19.8 % of it split by the population of each part of the
  town, 14 times a year. Applied here to a village of VILLAGE inhabitants in Feldkirch.
The reference pay follows from the Nenzing amount and its percentage.

The cost is set against the saving on the elected bodies and against the whole saving E24 of
savings_2024.py. The net saving runs from the cautious saving on the elected bodies alone minus
the dearest rate to the upper end of E24 with no local heads paid. Its share is taken of the
payments (MVAG 32 and 34) of all 96 municipalities in 2024 from the open data of the state, not
scaled up.

Reads data/derived/pareto_partitions.csv, data/derived/savings_2024_low.txt,
data/raw/vbg_financing_accounts.csv and the population of fag.py.
Writes data/derived/local_heads.txt.
"""

import collections
import csv
import sys

from mergers import fag
from mergers import paths

CUTS = ("Threshold 2000", "Threshold 3000", "Threshold 3500", "Threshold 5000", "official planning region", "official region", "official district")
PAYMENT_GROUPS = ("32", "34")  # MVAG of operating and investment payments
# columns of vbg_financing_accounts.csv, kept as in the source
COL_YEAR = "berichtsjahr"  # reference year
COL_MVAG_LEVEL = "mvag.ebene"  # MVAG level
COL_MVAG_CODE = "mvag.code"  # MVAG code
COL_ACCOUNTS_VALUE = "ra.berichtsjahr"  # value of the closed accounts in the reference year
YEAR = 2024
NENZING_MONTH = 523.89  # EUR a month, Nenzing pay ordinance 2025 § 2(3)
NENZING_SHARE = 0.03  # of the reference pay
NENZING_TIMES = 12
REFERENCE_PAY = NENZING_MONTH / NENZING_SHARE  # pay law § 1(1)(g), EUR a month
FELDKIRCH_BASE = 0.047875  # base rate, Feldkirch pay ordinance § 4(1) as amended in 2025
FELDKIRCH_POOL = 0.198  # rate shared by all local heads of Feldkirch by population
FELDKIRCH_TIMES = 14
FELDKIRCH = "80404"  # municipality code
VILLAGE = 1000  # inhabitants of an absorbed village for the Feldkirch formula


def rates() -> dict:
    """Yearly cost of one local head, EUR, from no pay to the Feldkirch formula."""
    feldkirch_share = VILLAGE / fag.load_population()[FELDKIRCH]
    return {
        "none (no local head appointed)": 0.0,
        "Nenzing": NENZING_MONTH * NENZING_TIMES,
        f"Feldkirch formula, village of {VILLAGE:,}": (FELDKIRCH_BASE + FELDKIRCH_POOL * feldkirch_share) * REFERENCE_PAY * FELDKIRCH_TIMES,
    }


def payments(year: int = YEAR) -> float:
    """Payments MVAG 32 and 34 of all municipalities in the state open data, EUR."""
    total = 0.0
    with open(paths.RAW / "vbg_financing_accounts.csv", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file, delimiter=";"):
            if int(row[COL_YEAR]) == year and row[COL_MVAG_LEVEL] == "2" and row[COL_MVAG_CODE][:2] in PAYMENT_GROUPS:
                value = row[COL_ACCOUNTS_VALUE]
                total += float(value.replace(",", ".")) if value else 0.0
    return total


def organ_savings() -> dict:
    """Elected bodies, lower end (cautious factor) and upper end, and the upper end of E24, from savings_2024_low.txt."""
    out = {}
    text = (paths.DERIVED / "savings_2024_low.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        partition = cells[0]
        if partition in CUTS:
            lower_end = float(cells[2])
            upper_end = float(cells[1].split(" to ")[1])
            e24_upper = float(cells[4].split(" to ")[1])
            out[partition] = (lower_end, upper_end, e24_upper)
    return out


def net_saving() -> dict:
    """Net saving per partition from local_heads.txt, m EUR: (cautious end after local heads at the
    dearest rate, generous end)."""
    out = {}
    lines = (paths.DERIVED / "local_heads.txt").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("Net saving:"))
    for line in lines[start:]:
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] in CUTS:
            low, high = (float(x) for x in cells[1].split(" to "))
            out[cells[0]] = (low, high)
    return out


def main() -> None:
    with open(paths.DERIVED / "pareto_partitions.csv", encoding="utf-8") as file:
        partition_rows = list(csv.DictReader(file))
    organs = organ_savings()
    yearly = rates()
    rate_list = ", ".join(f"{name} {amount:,.0f} EUR" for name, amount in yearly.items())
    out = ["Local heads per absorbed municipality (local_heads.py)", "",
           "rates per year: " + rate_list, "",
           "Partition | units with merger | absorbed municipalities | costs m per rate | savings on elected bodies O m | costs in % of O"]
    net = []
    for cut in CUTS:
        members = collections.defaultdict(list)
        for row in partition_rows:
            members[row[cut]].append(row["gkz"])
        merged_units = [codes for codes in members.values() if len(codes) > 1]
        # every member but the one that keeps the seat gets a local head
        absorbed = sum(len(codes) - 1 for codes in merged_units)
        costs = [absorbed * rate / 1e6 for rate in yearly.values()]
        savings_low, savings_high, e24_upper = organs[cut]
        net.append((cut, savings_low - costs[-1], savings_low - costs[1], e24_upper))
        cost_list = " / ".join(f"{cost:.2f}" for cost in costs)
        # no pay against the largest saving, the dearest rate against the smallest
        out.append(f"  {cut} | {len(merged_units)} | {absorbed} | {cost_list}"
                   f" | {savings_low:.2f} to {savings_high:.2f} | {costs[0] / savings_high:.0%} to {costs[-1] / savings_low:.0%}")
    spending = payments()
    out += ["", f"Net saving: O low minus the dearest rate up to E24 upper with no local heads; "
            f"payments MVAG 32 and 34 of all 96 municipalities {YEAR}, state open data, {spending / 1e6:,.1f} m",
            "Partition | net saving m | with the Nenzing rate, lower end m | in % of payments"]
    for cut, lower, nenzing, upper in net:
        out.append(f"  {cut} | {lower:.2f} to {upper:.2f} | {nenzing:.2f} | {lower * 1e6 / spending:.2%} to {upper * 1e6 / spending:.2%}")
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "local_heads.txt").write_text(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
