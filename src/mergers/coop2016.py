"""Parse the cooperation table of the 2016 study into records and memberships.

Source: Bussjaeger, Hornsteiner, Keuschnigg (2016), study on inter-municipal
cooperation in Vorarlberg, table appendix on PDF pages 79 to 116 (266 records).

The table has no ruling lines and every cell is vertically centred on its row,
so lines of a long cell sit above and below the row number. Records are found
by vertical whitespace instead: across all columns the line pitch inside a
record is at most 12 pt, the gap between records is 16 pt (measured over all
38 pages). A block without a record number continues the last record of the
previous page.

Reads data/raw/ikz_study_2016.pdf and data/raw/vbg_regional_divisions.csv.
Writes data/derived/coop2016.json, coop2016_members.csv and coop2016_corrections.csv.
"""

import csv
import json
import re
import sys

import pdfplumber
from mergers import paths

# left and right edge of each table column in pt
COLS = {
    "id": (55, 105),
    "name": (105, 225),
    "type": (225, 290),
    "short": (290, 410),
    "legal_form": (410, 555),
    "municipalities": (555, 900),
}
PAGES = range(78, 116)  # zero based, PDF pages 79 to 116
FIRST_PAGE = 78
FIRST_PAGE_TABLE_TOP = 110  # pt; on the first page only words below this belong to the table
FOOTER_HEIGHT = 60  # pt from the foot of the page, where the page number stands
LINE_TOLERANCE = 3  # pt; words whose tops differ by less are on one text line
GAP = 14  # pt; line pitch inside a record is 6 to 12, between records 16
COL_MUNICIPALITY = "gemeinde"  # municipality name column in vbg_regional_divisions.csv of data.vorarlberg.gv.at
# member cell text in the study that means the members keep changing
CHANGING_MEMBERS = "wechseln ständig"
# separators in the member column: comma and the German word for "and"
MEMBER_SEPARATORS = r",|\bund\b"

# Spelling in the source that maps to an official name (vbg_regional_divisions.csv).
# Each entry was checked by hand against the PDF.
ALIAS = {
    "St.Anton i. M": "St. Anton im Montafon",
    "St. Anton i. M": "St. Anton im Montafon",
    "St. Anton i.M": "St. Anton im Montafon",
    "St. Abnton i.M": "St. Anton im Montafon",
    "St.Anton": "St. Anton im Montafon",
    "St. Anton": "St. Anton im Montafon",
    "St. Anton im Montafon": "St. Anton im Montafon",
    "St Gallenkirch": "St. Gallenkirch",
    "St.Gallenkirch": "St. Gallenkirch",
    "St Gerold": "St. Gerold",
    "St.Gerold": "St. Gerold",
    "Langen": "Langen bei Bregenz",
    "Langen b. Bregenz": "Langen bei Bregenz",
    "Langen b. Br": "Langen bei Bregenz",
    "Klösterle am Arlberg": "Klösterle",
    "Warth am Arlberg": "Warth",
    "Schwarzenberg im Bregenzerwald": "Schwarzenberg",
    "Mittelberg-Riezlern": "Mittelberg",
    "Frstanz": "Frastanz",
    "Bartolomähberg": "Bartholomäberg",
    "Langegg": "Langenegg",
    "Sibragsgfäll": "Sibratsgfäll",
    "Thrüingerberg": "Thüringerberg",
    "Bürerberg": "Bürserberg",
    "Rötzis": "Röthis",  # alphabetical position between Reuthe and Satteins; Götzis is listed separately
    "Eichenb erg": "Eichenberg",
    "Zwischenwasse": "Zwischenwasser",
    "St. Anton iM": "St. Anton im Montafon",
    "Fontanella- Faschina": "Fontanella",
    "Raggal-Marul": "Raggal",
    # villages named instead of their municipality
    "Braz": "Innerbraz",
    "Riezlern": "Mittelberg",
    "Hirschegg": "Mittelberg",
}

# Members that are organisations, not municipalities. They are dropped and logged.
NOT_MUNICIPAL = {
    "Regionalentwicklung Bregenzerwald GmbH",
    "Regio Bregenzerwald",
    "Regio Vorderland",
    "LEADER Region",
    "ARA Meiningen",
    "Finanzverwaltung Vorderland",
    CHANGING_MEMBERS,
}

# Records whose member list is not in the member column. Read by hand from the PDF.
OVERRIDE = {
    263: (["Bregenz", "Lauterach", "Bludenz", "Nüziders", "Bürs"], "members only in the short description, examples: Bregenz for Lauterach, Bludenz for Nüziders and Dürs (= Bürs)"),
}
# member cell texts in the study that mean every municipality
ALL_MUNICIPALITIES = {"alle Gemeinden", "Vorarlberger Gemeindeverband (=alle Gemeinden)"}
STAND_MONTAFON = 198  # record whose member list defines "Stand Montafon"


def lines(words, lo, hi):
    """Words in [lo, hi) grouped into text lines by their top coordinate."""
    in_column = sorted((word for word in words if lo <= word["x0"] < hi), key=lambda word: (round(word["top"]), word["x0"]))
    out = []
    for word in in_column:
        if out and abs(out[-1]["top"] - word["top"]) < LINE_TOLERANCE:
            out[-1]["text"] += " " + word["text"]
        else:
            out.append({"top": word["top"], "text": word["text"]})
    return out


def segments(words):
    """Split a page into records at vertical gaps wider than GAP across all columns."""
    by_top = sorted(words, key=lambda word: word["top"])
    out = []
    for word in by_top:
        if out and word["top"] - out[-1][-1]["top"] <= GAP:
            out[-1].append(word)
        else:
            out.append([word])
    return out


def join(grp):
    """Text lines of one cell as one string; a word split by a hyphen at the line end is joined."""
    text = ""
    for line in grp:
        line_text = line["text"]
        if text.endswith("-") and line_text[:1].islower():
            text = text[:-1] + line_text
        else:
            text = (text + " " + line_text).strip()
    return text


def split_missing_commas(p, known):
    """'Feldkirch Frastanz' -> ['Feldkirch', 'Frastanz'] if every piece is known."""
    for separator in (". ", " "):
        if separator not in p:
            continue
        found = []
        current = ""
        for token in p.split(separator):
            current = (current + " " + token).strip() if current else token
            name = ALIAS.get(current, current)
            if name in known:
                found.append(name)
                current = ""
        if not current and len(found) > 1:
            return found
    return None


def members(rec, known, by_id, log):
    """Member municipalities of a record and the parts of its member cell that match none."""
    if rec["id"] in OVERRIDE:
        names, reason = OVERRIDE[rec["id"]]
        log.append((rec["id"], "override", reason))
        return names, []
    text = re.sub(r";", ",", rec["municipalities"]).replace("St, ", "St. ")  # record 84
    found = []
    unknown = []
    for part in re.split(MEMBER_SEPARATORS, text):
        piece = re.sub(r"\s+", " ", part).strip(" .")
        if not piece:
            continue
        if piece in ALL_MUNICIPALITIES or rec["municipalities"].strip() in ALL_MUNICIPALITIES:
            log.append((rec["id"], "all", piece))
            return sorted(known), []
        if piece == "Stand Montafon":
            log.append((rec["id"], "stand_montafon", f"members as record {STAND_MONTAFON}"))
            found.extend(by_id[STAND_MONTAFON])
            continue
        if piece in NOT_MUNICIPAL:
            log.append((rec["id"], "not_municipality", piece))
            continue
        name = ALIAS.get(piece, piece)
        if name != piece:
            log.append((rec["id"], "alias", f"{piece} -> {name}"))
        if name in known:
            found.append(name)
            continue
        pieces = split_missing_commas(piece, known)
        if pieces:
            log.append((rec["id"], "comma", f"{piece} -> {pieces}"))
            found.extend(pieces)
        else:
            unknown.append(piece)
    # drop repeated names, keep the order
    return list(dict.fromkeys(found)), unknown


def page_words(page, page_number: int) -> list:
    words = [word for word in page.extract_words() if word["top"] > FIRST_PAGE_TABLE_TOP or page_number != FIRST_PAGE]
    return [word for word in words if word["top"] < page.height - FOOTER_HEIGHT]


def read_records(pdf) -> list[dict]:
    """Records of the table, one dict per record number with the text of each column."""
    records = []
    for page_number in PAGES:
        page = pdf.pages[page_number]
        for segment in segments(page_words(page, page_number)):
            id_low, id_high = COLS["id"]
            ids = [word for word in segment if id_low <= word["x0"] < id_high and re.fullmatch(r"\d{1,3}", word["text"])]
            if len(ids) > 1:
                raise SystemExit(f"page {page_number + 1}: several IDs in one block: {[word['text'] for word in ids]}")
            cells = {column: join(lines(segment, low, high)) for column, (low, high) in COLS.items() if column != "id"}
            if ids:
                records.append({"id": int(ids[0]["text"]), "page": page_number + 1, **cells})
            elif records:  # record continued from the previous page
                for column, value in cells.items():
                    records[-1][column] = (records[-1][column] + " " + value).strip()
                records[-1].setdefault("continued", []).append(page_number + 1)
    return records


def resolve_members(records: list, known: dict) -> tuple[list, list]:
    """Set members and unknown on each record; returns the correction log and the records with problems."""
    problems = []
    log = []
    by_id = {}
    order = sorted(records, key=lambda record: record["id"] != STAND_MONTAFON)  # resolve the reference first
    for record in order:
        names, unknown = members(record, known, by_id, log)
        record["members"] = names
        record["unknown"] = unknown
        by_id[record["id"]] = names
        if unknown or len(names) < 2:
            problems.append(record)
    return log, problems


def write_tables(records: list, known: dict, log: list) -> None:
    with (paths.DERIVED / "coop2016_members.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["coop_id", "gkz", "municipality"])
        for record in records:
            for name in record["members"]:
                writer.writerow([record["id"], known[name], name])
    with (paths.DERIVED / "coop2016_corrections.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["coop_id", "kind", "detail"])
        writer.writerows(sorted(log, key=lambda entry: entry[0]))
    (paths.DERIVED / "coop2016.json").write_text(json.dumps(records, ensure_ascii=False, indent=1))


def main() -> None:
    divisions = csv.DictReader((paths.RAW / "vbg_regional_divisions.csv").open(encoding="utf-8"), delimiter=";")
    known = {row[COL_MUNICIPALITY]: row["gkz"] for row in divisions}
    pdf = pdfplumber.open(paths.RAW / "ikz_study_2016.pdf")
    records = read_records(pdf)
    paths.DERIVED.mkdir(parents=True, exist_ok=True)
    log, problems = resolve_members(records, known)
    write_tables(records, known, log)
    problems.sort(key=lambda record: record["id"])
    ids = [record["id"] for record in records]
    print("records", len(records), "IDs without gaps", ids == list(range(1, len(records) + 1)))
    print("corrections", len(log), "memberships", sum(len(record["members"]) for record in records))
    print("problems", len(problems))
    for record in problems:
        print(f" {record['id']:>3} p.{record['page']} {record['name'][:40]!r} | {record['municipalities'][:90]!r} | unknown {record['unknown']}")


if __name__ == "__main__":
    sys.exit(main())
