"""Sitting fees that the plenary council would no longer pay once seats fall away, per partition.

A council member gets a fee per plenary session attended. Fewer seats mean fewer fees. The
number of sessions per year runs from the legal minimum of one per quarter (§ 40 (1) GG) to
the highest count in Frastanz between 2021 and 2024. Committee sessions are left out, because
no law fixes the number of committees or their size.

Reads data/derived/council_seats.txt, data/raw/frastanz_council_sessions.html and the two
ordinances on sitting fees. Writes data/derived/sitting_fees.txt.
"""

import collections
import html
import re
import subprocess

from mergers import paths

# § 40 (1) GG: at least one session in every quarter
MIN_SESSIONS = 4
# a plenary session in the list of minutes on the Frastanz website, wording as on the page, the year is captured
SESSION_ENTRY = r"(?:\d+\. Gemeindevertretungssitzung|Konstituierende Sitzung)\s*\([^)]*\),\s*\d\d\.\d\d\.(\d{4})"
YEARS = range(2021, 2025)
# fee per plenary session, Frastanz ordinance of 2024 § 1 (1) and Bludenz ordinance of 2025 § 2 (1)
FEE_PATTERNS = {
    "frastanz_compensation_ordinance_2024.pdf": r"Sitzungsgeld in Höhe von (\d+,\d\d) Euro",
    "bludenz_salary_ordinance_2025.pdf": r"Sitzungsgeld\) in der Höhe von € (\d+,\d\d)",
}


def fees() -> dict:
    """Fee per session in euros, read from each ordinance."""
    out = {}
    for name, pattern in FEE_PATTERNS.items():
        text = subprocess.run(["pdftotext", "-layout", str(paths.RAW / name), "-"], capture_output=True, text=True, check=True).stdout
        out[name] = float(re.search(pattern, text).group(1).replace(",", "."))
    return out


def sessions_per_year() -> dict:
    """Plenary sessions of the Frastanz council per calendar year, counted from the list of minutes."""
    text = (paths.RAW / "frastanz_council_sessions.html").read_text(encoding="utf-8", errors="replace")
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    dates = re.findall(SESSION_ENTRY, text)
    return collections.Counter(int(year) for year in dates)


def seats() -> dict:
    """Seats per partition from council_seats.txt."""
    out = {}
    for line in (paths.DERIVED / "council_seats.txt").read_text().splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 3 and cells[2].isdigit():
            out[cells[0]] = int(cells[2])
    return out


def main() -> None:
    fee = fees()
    counts = sessions_per_year()
    max_sessions = max(counts[year] for year in YEARS)
    low_fee, high_fee = min(fee.values()), max(fee.values())
    found = seats()
    today = found.pop("Status quo")
    lines = [
        "Sitting fees of plenary council sessions no longer paid, per partition (sitting_fees.py)",
        "",
        f"fee per session: {', '.join(f'{name} {value:.2f}' for name, value in fee.items())} EUR",
        f"Frastanz plenary sessions per year: {', '.join(f'{year} {counts[year]}' for year in YEARS)}",
        f"sessions per year assumed: {MIN_SESSIONS} (minimum under § 40 (1) GG) to {max_sessions} (most in Frastanz {YEARS[0]}-{YEARS[-1]})",
        "",
        "Partition | seats | seats less than today | fees no longer paid, thousand EUR per year",
    ]
    for name, number in found.items():
        fewer = today - number
        lines.append(f"{name} | {number} | {fewer} | {fewer * MIN_SESSIONS * low_fee / 1e3:.0f} to {fewer * max_sessions * high_fee / 1e3:.0f}")
    text = "\n".join(lines) + "\n"
    print(text)
    (paths.DERIVED / "sitting_fees.txt").write_text(text)


if __name__ == "__main__":
    main()
