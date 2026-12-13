"""Small CSV files for eight figures of the paper, read from derived results only.

Reads data/derived/size_groups.txt, styria_long_run.txt, organ_years.txt, mayor_pay.txt, debt.txt,
fiscal_capacity.txt, club_grants.txt, turnout.txt and coop_spending.txt.
Writes to data/derived/figures/ tasks.csv, styria_years.csv, organ_years.csv, mayors.csv,
partners.csv, clubs.csv, turnout_styria.csv and coop.csv.
"""

import csv
import re
import sys

from mergers import paths

FIG = paths.DERIVED / "figures"
NUMBER = r"[+-]?\d[\d,]*\.?\d*"

# partition names as they stand in the result files, top row of a figure first
PARTITIONS = (
    "Threshold 2000",
    "Threshold 3500",
    "Threshold 5000",
    "official planning region",
    "official region",
    "official district",
)

# task lines of size_groups.txt shown in the figure, with the short label used there
TASK_LINES = {
    "0 representation and administration": ("Representation and administration", "Vertretung und Verwaltung"),
    "1 public order and safety": ("Public order and safety", "Öffentliche Ordnung und Sicherheit"),
    "2 education, childcare, sport, science": ("Education, childcare, sport", "Unterricht, Kinderbetreuung, Sport"),
    "3 art, culture and worship": ("Art, culture and worship", "Kunst, Kultur und Kultus"),
    "4 social welfare and housing": ("Social welfare and housing", "Soziale Wohlfahrt und Wohnbau"),
    "5 health": ("Health", "Gesundheit"),
    "6 roads, water ways and transport": ("Roads and transport", "Straßen und Verkehr"),
    "7 economic development": ("Economic development", "Wirtschaftsförderung"),
    "8 services without fee-funded ones": ("Services without fees", "Dienstleistungen ohne Gebühren"),
    "85 fee-funded services [gross]": ("Fee-funded services (gross)", "Dienstleistungen mit Gebühren (brutto)"),
    "childcare (24)": ("Childcare", "Kinderbetreuung"),
    "water supply (850) [gross]": ("Water supply (gross)", "Wasserversorgung (brutto)"),
    "sewage (851) [gross]": ("Sewage (gross)", "Abwasser (brutto)"),
    "waste (852) [gross]": ("Waste (gross)", "Müll (brutto)"),
}


def numbers(text: str) -> list[float]:
    """All numbers in a piece of text, with thousands separators removed."""
    return [float(n.replace(",", "")) for n in re.findall(NUMBER, text) if re.search(r"\d", n)]


def lines(name: str) -> list[str]:
    return (paths.DERIVED / name).read_text(encoding="utf-8").splitlines()


def write(name: str, header: list[str], rows: list[list], delimiter: str = ",") -> None:
    """One CSV for pgfplots, which cannot read quoted cells; labels with commas need delimiter ";"."""
    out = FIG / name
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter=delimiter, quoting=csv.QUOTE_NONE, escapechar="\\")
        writer.writerow(header)
        writer.writerows(rows)
    print(f"== {name}")
    print(out.read_text(encoding="utf-8"))


def table_rows(name: str, header: str) -> dict[str, list[str]]:
    """Cells of each row of the table that follows a header line, keyed by the first cell."""
    found = {}
    inside = False
    for line in lines(name):
        if line.strip().startswith(header):
            inside = True
            continue
        if inside and not line.strip():
            if found:
                break
            continue
        if inside:
            cells = [cell.strip() for cell in line.split("|")]
            found[cells[0]] = cells
    return found


def tasks() -> None:
    """Slope of spending per inhabitant on population per task line, sorted from cheapest with size."""
    rows = []
    for line in lines("size_groups.txt"):
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] in TASK_LINES:
            slope = float(cells[4])
            low, high = numbers(cells[5])
            clear = 0 if cells[-1] == "no clear link" else 1  # the reading after the Holm correction
            rows.append([*TASK_LINES[cells[0]], slope, low, high, clear])
    rows.sort(key=lambda row: row[2], reverse=True)
    write("tasks.csv", ["en", "de", "slope", "low", "high", "clear", "y"],
          [[*row[:5], row[5], position] for position, row in enumerate(rows)], delimiter=";")


def styria_years() -> None:
    """Merged against unmerged Styrian units of the same size, per year, for 000 and 010."""
    wanted = {"elected bodies (000)": "organs", "office (010)": "office"}
    values = {}
    for line in lines("styria_long_run.txt"):
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] in wanted and cells[1].isdigit():
            effect = numbers(cells[4])[0]
            low, high = numbers(cells[5])
            values[(wanted[cells[0]], int(cells[1]))] = (effect, low, high)
    rows = []
    for year in range(2020, 2025):
        row = [year]
        for key in ("organs", "office"):
            row += list(values[(key, year)])
        rows.append(row)
    write("styria_years.csv", ["year", "organs", "organs_lo", "organs_hi", "office", "office_lo", "office_hi"], rows)


def organ_years() -> None:
    """Saving on the elected bodies per partition for each year 2020 to 2024 and the bootstrap range of 2024."""
    years = {}
    columns = {}
    ranges = {}
    for line in lines("organ_years.txt"):
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] == "Year":
            columns = {name: index for index, name in enumerate(cells)}
        if re.fullmatch(r"20\d\d", cells[0]):
            years[int(cells[0])] = {name: float(cells[columns[name]]) for name in PARTITIONS}
        if cells[0].startswith("2024, all 96"):
            all96 = {name: float(cells[columns[name]]) for name in PARTITIONS}
        if line.startswith("bootstrap range 2024"):
            for part in line.split(":", 1)[1].split(";"):
                for name in PARTITIONS:
                    if part.strip().startswith(name + " "):
                        ranges[name] = numbers(part)[-2:]
    rows = []
    for position, name in enumerate(PARTITIONS):
        y = len(PARTITIONS) - 1 - position
        rows.append([y, *[years[year][name] for year in range(2020, 2025)], all96[name], *ranges[name]])
    write("organ_years.csv", ["y", "y2020", "y2021", "y2022", "y2023", "y2024", "all96", "lo", "hi"], rows)


def mayors() -> None:
    """Saving on the mayors' pay band against the saving on the elected bodies from the curve, m per year."""
    found = table_rows("mayor_pay.txt", "Partition | mayors | band m per year")
    rows = []
    for position, name in enumerate(PARTITIONS):
        cells = found[name]
        pay_lo, pay_hi = numbers(cells[3])
        organ_lo, organ_hi = numbers(cells[4])
        rows.append([len(PARTITIONS) - 1 - position, pay_lo, pay_hi, organ_lo, organ_hi])
    write("mayors.csv", ["y", "pay_lo", "pay_hi", "organ_lo", "organ_hi"], rows)


def partners() -> None:
    """Share of loans, net assets and own levies that a merger moves between the partners, per partition."""
    loans = table_rows("debt.txt", "Partition | loans shifted")
    assets = table_rows("debt.txt", "Partition | net assets shifted")
    levies = {}
    for line in lines("fiscal_capacity.txt"):
        cells = [cell.strip() for cell in line.split("|")]
        if cells[0] == "own levies 2024" and cells[1] in PARTITIONS:
            levies[cells[1]] = numbers(cells[6])[-1]
    rows = []
    for position, name in enumerate(PARTITIONS):
        rows.append([len(PARTITIONS) - 1 - position, numbers(loans[name][2])[0], numbers(assets[name][2])[0], levies[name]])
    write("partners.csv", ["y", "loans", "assets", "levies"], rows)


def clubs() -> None:
    """Grants to clubs per inhabitant by size class, quartiles of the narrow and the wide count."""
    rows = []
    inside = False
    for line in lines("club_grants.txt"):
        if line.strip().startswith("Class | municipalities"):
            inside = True
            continue
        if inside and not line.strip():
            break
        if inside:
            cells = [cell.strip() for cell in line.split("|")]
            narrow = numbers(cells[2])
            wide = numbers(cells[3])
            rows.append([len(rows), int(cells[1]), *narrow, *wide])
    write("clubs.csv", ["x", "n", "n_q1", "n_med", "n_q3", "w_q1", "w_med", "w_q3"], rows)


def turnout_styria() -> None:
    """Mean valid turnout of merged and unchanged Styrian units per election."""
    means = {}
    for line in lines("turnout.txt"):
        match = re.match(r"\s*mean (merged|unchanged): (.*)", line)
        if match:
            pairs = re.findall(r"(20\d\d): (\d+\.\d)", match.group(2))
            means[match.group(1)] = {int(year): float(value) for year, value in pairs}
    years = sorted(means["merged"])
    write("turnout_styria.csv", ["year", "merged", "unchanged"],
          [[year, means["merged"][year], means["unchanged"][year]] for year in years])


def coop() -> None:
    """Median share of payments that goes through other municipalities and unions, by size class."""
    rows = []
    inside = False
    for line in lines("coop_spending.txt"):
        if line.startswith("Size class | municipalities"):
            inside = True
            continue
        if inside and not line.strip():
            break
        if inside:
            cells = [cell.strip() for cell in line.split("|")]
            rows.append([len(rows), int(cells[1]), numbers(cells[2])[0], numbers(cells[3])[0],
                         numbers(cells[4])[0], numbers(cells[5])[0]])
    write("coop.csv", ["x", "n", "narrow", "wide", "charges", "eur_charges"], rows)


def main() -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    tasks()
    styria_years()
    organ_years()
    mayors()
    partners()
    clubs()
    turnout_styria()
    coop()


if __name__ == "__main__":
    sys.exit(main())
