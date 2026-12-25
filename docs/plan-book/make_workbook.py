"""Put the plan into a spreadsheet: every closure, neighbourhood, district and place to check.

    python docs/plan-book/make_workbook.py runs/plan-book --out runs/plan-book/budapest-plan.xlsx

The folder holds what ``backend/scripts/describe_plan.py`` wrote. Needs openpyxl.
``--language hu`` writes it in Hungarian.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
from pathlib import Path
from types import ModuleType

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import english
import hungarian
from names import DISTRICTS

HEAD = PatternFill("solid", fgColor="1F3A5F")
LANGUAGES = {"en": english, "hu": hungarian}
COUNT = "#,##0"
LINK = Font(name="Calibri", size=10, color="1A5FB4", underline="single")
PLAIN, BOLD = Font(name="Calibri", size=10), Font(name="Calibri", size=10, bold=True)
WIDTHS = {
    "closure": 11,
    "neighbourhood": 14,
    "districts": 11,
    "stage": 7,
    "street": 30,
    "from": 26,
    "to": 26,
    "kind": 14,
    "bus_lines": 22,
    "residents_pass": 14,
    "only_way_in_for": 34,
    "quarters": 32,
    "between": 48,
    "build_after_or_with": 18,
    "count_before": 44,
    "count_after": 44,
    "question": 80,
    "near": 28,
    "map": 10,
}


def number(text: str):
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return text


def read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return [{key: number(text) for key, text in row.items()} for row in csv.DictReader(handle)]


def fill(sheet, rows: list[dict], say: ModuleType) -> dict[str, str]:
    """Write records under a heading; returns the column letter of each field."""
    fields = list(rows[0])
    sheet.append([say.field(key) for key in fields])
    for row in rows:
        sheet.append([row[key] if row[key] != "" else None for key in fields])
    dress(sheet)
    letters = {key: get_column_letter(place) for place, key in enumerate(fields, start=1)}
    for key, letter in letters.items():
        sheet.column_dimensions[letter].width = WIDTHS.get(key, 13)
        form = (
            say.EURO_FORM if key.endswith("_eur") else "0.00000" if key in {"lat", "lon"} else None
        )
        for cell in sheet[letter][1:]:
            cell.number_format = form or (COUNT if isinstance(cell.value, int) else "General")
            cell.font = PLAIN
            if key == "map":
                cell.hyperlink, cell.value, cell.font = cell.value, say.OPEN, LINK
    sheet.auto_filter.ref = sheet.dimensions
    return letters


def dress(sheet) -> None:
    for cell in sheet[1]:
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.fill = HEAD
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    sheet.row_dimensions[1].height = 42
    sheet.freeze_panes = "B2"


def summary(sheet, what: str, keys: list[tuple], areas: dict, first: str, say: ModuleType) -> None:
    """Totals by district or stage, as formulas on the neighbourhoods."""
    sheet.append([say.SUMMARY_OF[what], *say.SUMMARY_HEAD])
    source = say.SHEETS["neighbourhoods"]

    def area(key: str) -> str:
        return f"'{source}'!${areas[key]}:${areas[key]}"

    for row, (key, name) in enumerate(keys, start=2):
        change = f'{area(first)},$A{row},{area("closures")},">0"'
        sheet.append(
            [
                key,
                name,
                f"=COUNTIFS({change})",
                f"=SUMIFS({area('closures')},{change})",
                f"=SUMIFS({area('bollards')},{change})",
                f"=SUMIFS({area('bus_gates')},{change})",
                f"=SUMIFS({area('resident_gates')},{change})",
                f"=SUMIFS({area('residents_on_shortcuts')},{change})",
                f"=SUMIFS({area('trial_eur')},{change})",
                f"=SUMIFS({area('permanent_eur')},{change})",
            ]
        )
    last = len(keys) + 1
    sheet.append(
        ["Budapest", "", *(f"=SUM({c}2:{c}{last})" for c in "CDEFGHIJ")],
    )
    dress(sheet)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.font = BOLD if cell.row == last + 1 else PLAIN
            cell.number_format = say.EURO_FORM if cell.column >= 9 else COUNT
    for letter, width in zip("ABCDEFGHIJ", (10, 36, 16, 10, 10, 10, 10, 12, 14, 14), strict=True):
        sheet.column_dimensions[letter].width = width


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--map-date", type=dt.date.fromisoformat, default=dt.date.today())
    parser.add_argument("--language", choices=LANGUAGES, default="en")
    args = parser.parse_args()
    say = LANGUAGES[args.language]
    closures = read(args.folder / "closures.csv")
    areas = read(args.folder / "neighbourhoods.csv")
    book = json.loads((args.folder / "book.json").read_text(encoding="utf-8"))
    for row in closures:
        row["map"] = (
            f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={row['lat']},{row['lon']}"
        )
        row["street"], row["from"], row["to"] = map(
            say.name, (row["street"], row["from"], row["to"])
        )
        row["kind"] = say.kind(row["kind"])
        row["residents_pass"] = say.YES if row["residents_pass"] else ""
    checks = [
        {
            "neighbourhood": page["code"],
            "near": site["near"],
            "question": say.question(site["question"]),
            "shortcuts_that_would_open": site["shortcuts"],
            "closures_not_needed": site["closures_not_needed"],
            "lat": site["lat"],
            "lon": site["lon"],
            "map": f"https://www.openstreetmap.org/?mlat={site['lat']}&mlon={site['lon']}"
            f"#map=19/{site['lat']}/{site['lon']}",
        }
        for page in book["neighbourhoods"]
        for site in page["to_check"]
    ]
    for row in areas:
        row["district"] = str(row["districts"]).split(", ")[0]

    workbook = Workbook()
    about = workbook.active
    about.title = say.SHEETS["about"]
    for line in say.about(len(closures), args.map_date):
        about.append([line])
    for cell in about["A"]:
        cell.font = PLAIN
    about["A1"].font = Font(name="Calibri", size=14, bold=True)
    about.column_dimensions["A"].width = 110
    sheets = {
        key: workbook.create_sheet(name) for key, name in say.SHEETS.items() if key != "about"
    }
    in_areas = fill(sheets["neighbourhoods"], areas, say)
    fill(sheets["closures"], closures, say)
    if checks:
        fill(sheets["checks"], checks, say)
    districts, stages = list(DISTRICTS.items()), list(say.STAGE_NAMES.items())
    summary(sheets["districts"], "districts", districts, in_areas, "district", say)
    summary(sheets["stages"], "stages", stages, in_areas, "stage", say)
    workbook.save(args.out)
    print(len(closures), "closures,", len(areas), "neighbourhoods,", len(checks), "places to check")


if __name__ == "__main__":
    main()
