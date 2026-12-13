"""Claw-back of FAG gains through the Vorarlberg social fund (Social Benefits Act § 61).

Half of the municipal share of the social fund is split by financial strength.
A merged unit whose FAG tax shares rise becomes financially stronger and so pays
more into the fund; the unchanged municipalities pay less. Three definitions of
financial strength are compared.

Reads data/raw/vbg_result_accounts.csv, data/raw/bmf_fag26_2026.xlsx,
data/derived/fag.txt and data/derived/pareto_partitions.csv.
Writes data/derived/social_fund.txt.
"""

import collections
import csv

from mergers import balance
from mergers import paths

POT = 76.4  # m EUR, half of the municipal share of the social fund 2026
# Columns of vbg_result_accounts.csv (operating statement of the municipalities, open data of the state of Vorarlberg)
COL_YEAR = "berichtsjahr"  # reference year
COL_ACCOUNTS_VALUE = "ra.berichtsjahr"  # value of the closed accounts in the reference year
COL_MVAG = "mvag.code"  # MVAG code
MVAG_OWN_LEVIES = "2111"
MVAG_TAX_SHARES = "2112"
# Header cells of sheet § 26 in bmf_fag26_2026.xlsx of the BMF, checked before reading
HEADER_ACCOUNTS = "Gemeindegebarung 2024"  # column group, municipal accounts 2024
HEADER_PAYROLL_TAX = "KommSt"  # column, payroll tax
FIRST_DATA_ROW = 7
TAX_COLUMNS = (18, 19, 20)  # property tax A, property tax B, payroll tax
MUNICIPALITIES = 96


def strength(codes: tuple) -> dict:
    """Sum of the given MVAG lines 2024 per municipality code, m EUR."""
    sums = collections.Counter()
    for row in csv.DictReader((paths.RAW / "vbg_result_accounts.csv").open(encoding="utf-8"), delimiter=";"):
        if row[COL_YEAR] == "2024" and row[COL_MVAG] in codes:
            sums[row["gkz"]] += float(row[COL_ACCOUNTS_VALUE].replace(",", ".")) / 1e6
    return sums


def taxes() -> dict:
    """Property tax A and B plus payroll tax 2024 per municipality, m EUR (BMF, sheet §26 of the 2026 transfer)."""
    # imported here so that modules using only strength() do not need openpyxl
    import openpyxl

    sheet = openpyxl.load_workbook(paths.RAW / "bmf_fag26_2026.xlsx", read_only=True, data_only=True)["§26"]
    assert sheet.cell(4, 19).value == HEADER_ACCOUNTS and sheet.cell(5, 21).value == HEADER_PAYROLL_TAX
    sums = {}
    for row in sheet.iter_rows(min_row=FIRST_DATA_ROW, values_only=True):
        is_vorarlberg = isinstance(row[0], int) and 80000 < row[0] < 90000
        if is_vorarlberg:
            property_a, property_b, payroll = (row[column] for column in TAX_COLUMNS)
            sums[str(row[0])] = (property_a + property_b + payroll) / 1e6
    return sums


def strength_61() -> dict:
    """Financial strength under Social Benefits Act § 61 without the casino levy: tax shares plus property and payroll tax."""
    tax_shares = strength((MVAG_TAX_SHARES,))
    local_taxes = taxes()
    assert len(local_taxes) == MUNICIPALITIES and set(local_taxes) == set(tax_shares), (len(local_taxes), len(tax_shares))
    return collections.Counter({code: tax_shares[code] + local_taxes[code] for code in tax_shares})


def tax_shares_and_own_levies() -> dict:
    return strength((MVAG_OWN_LEVIES, MVAG_TAX_SHARES))


def tax_shares_only() -> dict:
    return strength((MVAG_TAX_SHARES,))


def partition_line(name: str, members_by_unit: dict, fiscal_strength: dict, total_strength: float, fag: list) -> str:
    """Extra payment of the merged units and lower payment of the unchanged ones for one partition."""
    merged_strength = sum(fiscal_strength[code] for members in members_by_unit.values() if len(members) > 1 for code in members)
    unchanged_strength = total_strength - merged_strength
    winners = float(fag[balance.FAG_WINNERS])
    losers = float(fag[balance.FAG_LOSERS])
    unchanged_without_inflow = float(fag[balance.FAG_UNCHANGED])
    unchanged_with_inflow = float(fag[balance.FAG_UNCHANGED_WITH_INFLOW])
    # FAG gain of the merged units: their shift plus the part of the inflow that reaches them
    gain_merged = winners + losers + float(fag[balance.FAG_INFLOW_BY_KEY]) - (unchanged_with_inflow - unchanged_without_inflow)
    gain_unchanged = unchanged_with_inflow
    before_merged = POT * merged_strength / total_strength
    after_merged = POT * (merged_strength + gain_merged) / (total_strength + gain_merged + gain_unchanged)
    after_unchanged = POT * (unchanged_strength + gain_unchanged) / (total_strength + gain_merged + gain_unchanged)
    payment_merged = after_merged - before_merged
    payment_unchanged = after_unchanged - POT * unchanged_strength / total_strength
    share = f"{payment_merged / gain_merged:.0%}" if gain_merged > 0 else "n. a."
    return f"{name} | {gain_merged:+.1f} | {payment_merged:+.2f} | {share} | {payment_unchanged:+.2f}"


def main() -> None:
    fag_rows = balance.table("fag.txt")
    rows = list(csv.DictReader(open(paths.DERIVED / "pareto_partitions.csv")))
    out = ["Claw-back through the social fund per partition, m EUR per year (social_fund.py)",
           f"half shared by financial strength {POT} m EUR, financial strength 2024 from the operating statement"]
    variants = (("under § 61: tax shares plus property and payroll tax (main calculation)", strength_61),
                ("tax shares plus own levies", tax_shares_and_own_levies),
                ("tax shares only (upper bound)", tax_shares_only))
    for label, read_strength in variants:
        fiscal_strength = read_strength()
        total_strength = sum(fiscal_strength[row["gkz"]] for row in rows)
        out += ["", f"{label}: financial strength of all municipalities {total_strength:,.1f} m",
                "Partition | FAG gain merged | extra payment merged | share of the gain | lower payment unchanged"]
        for cut, name in balance.NAMES.items():
            members_by_unit = collections.defaultdict(list)
            for row in rows:
                members_by_unit[row[cut]].append(row["gkz"])
            out.append(partition_line(name, members_by_unit, fiscal_strength, total_strength, fag_rows[cut]))
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "social_fund.txt").write_text(text + "\n")


if __name__ == "__main__":
    main()
