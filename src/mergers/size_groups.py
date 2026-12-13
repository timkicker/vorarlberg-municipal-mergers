"""Net spending per inhabitant against population, by task group, Vorarlberg 2024.

Net spending is operating payments (MVAG 32) minus operating receipts (MVAG 31) per budget
sub-section, for all 96 municipalities: 88 from the offenerhaushalt files and eight from their
own closing accounts (municipal_accounts_pdf.py). Groups follow the first digit of the
sub-section; group 8 is split into the fee-funded services (85) and the rest, and six services
stand on their own. For each line the slope of log net spending per inhabitant on log population
is fitted over the municipalities with positive net spending, with a bootstrap interval and a
Holm correction over all lines; Spearman's rank correlation uses every municipality.

Reads the offenerhaushalt files of 2024, data/derived/municipal_accounts_pdf_2024.csv and the
population of fag.py. Writes data/derived/size_groups.txt and data/derived/figures/size_groups.csv.
"""

import collections
import csv
import sys

import numpy as np
from scipy import stats

from mergers import fag
from mergers import municipal_accounts_pdf
from mergers import organ_curve
from mergers import paths
from mergers import personnel

YEAR = 2024
COL_MUNICIPALITY_CODE = "Gemeindekennziffer"  # municipality code
COL_SUBSECTION = "Ansatz-Uab"  # budget sub-section
COL_MVAG = "Mvag"  # MVAG code
COL_VALUE = "Wert"  # amount
SPENDING, RECEIPTS = "32", "31"
ALPHA = 0.05

# line name -> test on the three-digit sub-section
LINES = (
    ("0 representation and administration", lambda s: s[0] == "0"),
    ("1 public order and safety", lambda s: s[0] == "1"),
    ("2 education, childcare, sport, science", lambda s: s[0] == "2"),
    ("3 art, culture and worship", lambda s: s[0] == "3"),
    ("4 social welfare and housing", lambda s: s[0] == "4"),
    ("5 health", lambda s: s[0] == "5"),
    ("6 roads, water ways and transport", lambda s: s[0] == "6"),
    ("7 economic development", lambda s: s[0] == "7"),
    ("8 services without fee-funded ones", lambda s: s[0] == "8" and s[:2] != "85"),
    ("85 fee-funded services", lambda s: s[:2] == "85"),
    ("compulsory schools (21)", lambda s: s[:2] == "21"),
    ("childcare (24)", lambda s: s[:2] == "24"),
    ("building yard (617)", lambda s: s == "617"),
    ("water supply (850)", lambda s: s == "850"),
    ("sewage (851)", lambda s: s == "851"),
    ("waste (852)", lambda s: s == "852"),
)
FINANCE = ("9 finance", lambda s: s[0] == "9")
# lines whose costs are covered by fees or charged on internally: net is about zero by design,
# so the slope uses gross operating payments
GROSS_LINES = ("85 fee-funded services", "building yard (617)", "water supply (850)", "sewage (851)", "waste (852)")


def by_subsection(gross: bool = False) -> dict[str, dict[str, float]]:
    """Municipality code -> sub-section -> net (or gross) operating spending, EUR."""
    out = collections.defaultdict(lambda: collections.defaultdict(float))
    pattern = f"offenerhaushalt_*_{YEAR}_ra_fhh_gemeinde.csv"
    for path in paths.require(paths.RAW / "offenerhaushalt", pattern):
        code = path.name.split("_")[1]
        out[code]  # a municipality with no rows still counts
        with open(path, encoding="utf-8-sig") as file:
            for row in csv.DictReader(file, delimiter=";"):
                group = row[COL_MVAG][:2]
                if group == SPENDING:
                    out[code][row[COL_SUBSECTION]] += personnel.parse_number(row[COL_VALUE])
                elif group == RECEIPTS and not gross:
                    out[code][row[COL_SUBSECTION]] -= personnel.parse_number(row[COL_VALUE])
    for code, cells in municipal_accounts_pdf.cash_table().items():
        if code in out:
            continue
        for subsection in {subsection for subsection, _ in cells}:
            receipts = 0.0 if gross else cells.get((subsection, RECEIPTS), 0.0)
            out[code][subsection] = cells.get((subsection, SPENDING), 0.0) - receipts
    return out


def slope(x: np.ndarray, y: np.ndarray) -> float:
    """Least squares slope, NaN when a draw has no spread in x."""
    spread = x - x.mean()
    denominator = (spread ** 2).sum()
    return float((spread * (y - y.mean())).sum() / denominator) if denominator > 0 else float("nan")


def bootstrap(x: np.ndarray, y: np.ndarray, rng) -> np.ndarray:
    n = len(x)
    draws = np.empty(organ_curve.DRAWS)
    for i in range(organ_curve.DRAWS):
        pick = rng.integers(0, n, n)
        draws[i] = slope(x[pick], y[pick])
    return draws


def holm(p_values: list[float]) -> list[float]:
    """Holm adjusted p-values in the original order."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(p_values) - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def main() -> None:
    population = fag.load_population()
    net = by_subsection()
    gross = by_subsection(gross=True)
    codes = sorted(net)
    inhabitants = np.array([population[code] for code in codes], dtype=float)
    rng = np.random.default_rng(organ_curve.SEED)
    results = []
    for name, test in LINES:
        source = gross if name in GROSS_LINES else net
        totals = np.array([sum(v for s, v in source[code].items() if test(s)) for code in codes])
        per_head = totals / inhabitants
        positive = totals > 0
        x, y = np.log(inhabitants[positive]), np.log(per_head[positive])
        estimate = slope(x, y)
        draws = bootstrap(x, y, rng)
        draws = draws[~np.isnan(draws)]
        low, high = np.percentile(draws, [2.5, 97.5])
        p_value = min(1.0, 2 * min((draws <= 0).mean(), (draws >= 0).mean()))
        rho = stats.spearmanr(inhabitants, per_head).statistic
        results.append((name + (" [gross]" if name in GROSS_LINES else ""), totals.sum(), np.median(per_head), int(positive.sum()), estimate, low, high, p_value, rho))
    adjusted = holm([row[7] for row in results])
    finance = sum(sum(v for s, v in net[code].items() if FINANCE[1](s)) for code in codes)
    out = ["Net spending per inhabitant against population by task group, Vorarlberg 2024 (size_groups.py)",
           f"{len(codes)} municipalities; net = operating payments minus operating receipts; slope of log per inhabitant on log population",
           f"bootstrap {organ_curve.DRAWS} draws over municipalities, seed {organ_curve.SEED}, 95 % interval, Holm over {len(results)} lines",
           "",
           "Line | net (or gross) m | median per inhabitant | n positive | slope | 95 % | Holm p | Spearman | reading"]
    rows = []
    for (name, total, median, n_positive, estimate, low, high, _, rho), p_holm in zip(results, adjusted):
        if p_holm < ALPHA:
            reading = "cheaper with size" if estimate < 0 else "dearer with size"
        else:
            reading = "no clear link"
        out.append(f"  {name} | {total / 1e6:,.1f} | {median:,.0f} | {n_positive} | {estimate:+.2f} | [{low:+.2f}, {high:+.2f}] | "
                   f"{p_holm:.3f} | {rho:+.2f} | {reading}")
        rows.append({"line": name, "slope": f"{estimate:.4f}", "lower": f"{low:.4f}", "upper": f"{high:.4f}",
                     "holm_p": f"{p_holm:.4f}", "n_positive": n_positive})
    out += ["", f"  {FINANCE[0]} | {finance / 1e6:,.1f} | net receipts, no slope",
            "",
            "[gross]: operating payments without receipts, because fees or internal charges cover these costs.",
            "Slope -0.3 means a municipality ten times larger spends about half as much per inhabitant (10^-0.3);",
            "this is a cross-section of today's municipalities, not the effect of a merger."]
    text = "\n".join(out)
    print(text)
    (paths.DERIVED / "size_groups.txt").write_text(text + "\n")
    (paths.DERIVED / "figures").mkdir(exist_ok=True)
    with open(paths.DERIVED / "figures" / "size_groups.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    sys.exit(main())
