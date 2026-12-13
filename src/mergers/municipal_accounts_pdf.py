"""Cash accounts 2024 of the eight municipalities without an offenerhaushalt.at file, read from their PDFs.

Reads data/raw/municipal_accounts_2024/<code>.pdf (closing accounts published by each municipality)
through `pdftotext -layout`. Writes data/derived/municipal_accounts_pdf_2024.csv with one row per
municipality, subsection and two-digit cash-flow group, and prints the check against the sums that
each document prints itself.

Only the cash budget (Finanzierungshaushalt) is read, the same measure the offenerhaushalt.at files
give for the other municipalities. Each account line carries six amounts: actual, plan and
difference of the result budget, then the same three of the cash budget. Empty plan figures shift
the count of amounts in a line, so every amount is assigned to its column by the position of its
right edge, learnt per page from the lines that carry all six.
"""

import csv
import re
import subprocess
from collections import Counter, defaultdict

from mergers import paths

YEAR = 2024
PDF_FOLDER = paths.RAW / f"municipal_accounts_{YEAR}"
OUTPUT = paths.DERIVED / f"municipal_accounts_pdf_{YEAR}.csv"
CASH_ACTUAL_COLUMN = 3  # columns: result actual, plan, difference; cash actual, plan, difference
COLUMN_COUNT = 6
EDGE_TOLERANCE = 3  # characters an amount's right edge may sit off its column
RAISING_GROUPS = ("31", "33", "35")  # cash-flow groups of receipts; the others are payments

# An account line: side (1 spending, 2 raising), subsection with sub-subsection, account with an
# optional suffix such as /1, text, optional result-budget code, cash-flow code. Personnel accounts
# can be condensed to one line "-5" with the two-digit codes 22 and 32.
ACCOUNT = re.compile(
    r"^\s*([12])/(\d{3,6})([-+])(\d{1,6}(?:/\d+)?)\s*(.*?)\s+"
    # four-digit codes, the result code may be missing; two-digit codes only as a pair, so that a
    # number in the account text ("Par. 38") is not taken for a code
    r"(?:(?:2\d{3}\s+)?(3\d{3})|2\d\s+(3\d))\s"
)
AMOUNT = re.compile(r"-?\d{1,3}(?:\.\d{3})*,\d{2}")
PRINTED_SUM = {
    "spending": re.compile(r"^\s*Summe Mittelverw\.\s+(\d{3,6})\b"),
    "raising": re.compile(r"^\s*Summe Mittelaufbr\.\s+(\d{3,6})\b"),
}


def parse_amount(text: str) -> float:
    """Austrian number format, 1.234,56."""
    return float(text.replace(".", "").replace(",", "."))


def amounts_with_edges(line: str, start: int) -> list[tuple[int, str]]:
    return [(match.end(), match.group()) for match in AMOUNT.finditer(line, start)]


def column_edges(lines: list[str]) -> list[int] | None:
    """Right edge of each of the six columns on one page, by majority over the full lines."""
    votes = [Counter() for _ in range(COLUMN_COUNT)]
    for line in lines:
        match = ACCOUNT.match(line) or PRINTED_SUM["spending"].match(line)
        if not match:
            continue
        found = amounts_with_edges(line, match.end())
        if len(found) == COLUMN_COUNT:
            for column, (edge, _) in enumerate(found):
                votes[column][edge] += 1
    if not all(votes):
        return None
    return [vote.most_common(1)[0][0] for vote in votes]


def cash_actual(line: str, start: int, edges: list[int]) -> float:
    """The amount in the cash-actual column, zero if that column is empty."""
    for edge, text in amounts_with_edges(line, start):
        nearest = min(range(COLUMN_COUNT), key=lambda column: abs(edges[column] - edge))
        if nearest == CASH_ACTUAL_COLUMN and abs(edges[nearest] - edge) <= EDGE_TOLERANCE:
            return parse_amount(text)
    return 0.0


def pdf_text(path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout


def read_document(text: str):
    """Account rows (subsection, cash group, amount) and printed sums (kind, code, amount) of one document."""
    accounts = []
    printed = []
    edges = None
    for page in text.split("\f"):
        lines = page.splitlines()
        # a page without a full line keeps the layout of the page before
        edges = column_edges(lines) or edges
        if edges is None:
            continue
        for number, line in enumerate(lines):
            match = ACCOUNT.match(line)
            if match:
                subsection, cash_code = match.group(2)[:3], match.group(6) or match.group(7)
                accounts.append((subsection, cash_code[:2], cash_actual(line, match.end(), edges)))
                continue
            for kind, pattern in PRINTED_SUM.items():
                match = pattern.match(line)
                if match:
                    start = match.end()
                    # a long name pushes the amounts of a sum onto the next line
                    if not AMOUNT.search(line, start) and number + 1 < len(lines):
                        line, start = lines[number + 1], 0
                    printed.append((kind, match.group(1), cash_actual(line, start, edges)))
    return accounts, printed


def printed_by_subsection(printed) -> dict:
    """(subsection, kind) -> printed sum: the three-digit sum where there is one, else the sum of the finer ones."""
    by_code = defaultdict(float)
    for kind, code, amount in printed:
        by_code[(code[:3], kind, code)] += amount
    result = defaultdict(float)
    for (subsection, kind, code), amount in by_code.items():
        has_coarse = (subsection, kind, subsection) in by_code
        if len(code) == 3 or not has_coarse:
            result[(subsection, kind)] += amount
    return result


def check(accounts, printed) -> list[str]:
    """Subsections whose account totals differ from the sum the document prints."""
    totals = defaultdict(float)
    for subsection, group, amount in accounts:
        kind = "raising" if group in RAISING_GROUPS else "spending"
        totals[(subsection, kind)] += amount
    sums = printed_by_subsection(printed)
    return sorted(f"{subsection} {kind}" for subsection, kind in set(totals) | set(sums)
                  if abs(totals[(subsection, kind)] - sums[(subsection, kind)]) >= 0.01)


def cash_table() -> dict[str, dict[tuple[str, str], float]]:
    """Municipality code -> (subsection, cash-flow group) -> amount, from the table main writes."""
    table = defaultdict(dict)
    with OUTPUT.open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            table[row["gkz"]][(row["subsection"], row["cash_group"])] = float(row["amount"])
    return dict(table)


def net_operating(cells: dict, subsections) -> float:
    """Operating payments (group 32) minus operating receipts (group 31) over the given subsections."""
    return sum(cells.get((subsection, "32"), 0.0) - cells.get((subsection, "31"), 0.0) for subsection in subsections)


def main() -> None:
    rows = []
    for path in paths.require(PDF_FOLDER, "*.pdf"):
        municipality_code = path.stem
        accounts, printed = read_document(pdf_text(path))
        differing = check(accounts, printed)
        subsections = {subsection for subsection, _, _ in accounts}
        print(f"{municipality_code}: {len(accounts)} accounts in {len(subsections)} subsections, "
              f"{len(differing)} differ from the printed sums" + (f": {', '.join(differing)}" if differing else ""))
        totals = defaultdict(float)
        for subsection, group, amount in accounts:
            totals[(subsection, group)] += amount
        for (subsection, group), amount in sorted(totals.items()):
            rows.append({"gkz": municipality_code, "subsection": subsection, "cash_group": group,
                         "amount": f"{amount:.2f}", "checked": subsection not in {d.split()[0] for d in differing}})
    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["gkz", "subsection", "cash_group", "amount", "checked"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} rows written to {OUTPUT.name}")


if __name__ == "__main__":
    main()
