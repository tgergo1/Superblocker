"""Put the plan into a spreadsheet: every closure, neighbourhood, district and place to check.

    python docs/plan-book/make_workbook.py runs/plan-book --out runs/plan-book/budapest-plan.xlsx

The folder holds what ``backend/scripts/describe_plan.py`` wrote. Needs openpyxl.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from sheets import DISTRICTS

HEAD = PatternFill("solid", fgColor="1F3A5F")
EURO, COUNT = "€#,##0", "#,##0"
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
    "what to look for": 80,
    "near": 28,
    "map": 10,
}
TITLES = {
    "trial_eur": "Trial, €",
    "permanent_eur": "Permanent, €",
    "residents_pass": "Open to residents",
    "only_way_in_for": "Only way in for",
    "count_before": "Count traffic before and after on",
    "count_after": "Count afterwards also on",
    "residents_on_shortcuts": "Residents on a shortcut street",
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


def fill(sheet, rows: list[dict]) -> dict[str, str]:
    """Write records under a heading; returns the column letter of each field."""
    fields = list(rows[0])
    sheet.append([TITLES.get(key, key.replace("_", " ").capitalize()) for key in fields])
    for row in rows:
        sheet.append([row[key] if row[key] != "" else None for key in fields])
    dress(sheet)
    letters = {key: get_column_letter(place) for place, key in enumerate(fields, start=1)}
    for key, letter in letters.items():
        sheet.column_dimensions[letter].width = WIDTHS.get(key, 13)
        form = EURO if key.endswith("_eur") else "0.00000" if key in {"lat", "lon"} else None
        for cell in sheet[letter][1:]:
            cell.number_format = form or (COUNT if isinstance(cell.value, int) else "General")
            cell.font = PLAIN
            if key == "map":
                cell.hyperlink, cell.value, cell.font = cell.value, "open", LINK
    sheet.auto_filter.ref = sheet.dimensions
    return letters


def dress(sheet) -> None:
    for cell in sheet[1]:
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.fill = HEAD
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    sheet.row_dimensions[1].height = 42
    sheet.freeze_panes = "B2"


def summary(sheet, what: str, keys: list[tuple], areas: dict, first: str) -> None:
    """Totals by district or stage, as formulas on the neighbourhoods."""
    sheet.append(
        [
            *(what, "Name", "Neighbourhoods to change", "Closures", "Bollards", "Bus gates"),
            *("Resident gates", "Residents relieved", "Trial, €", "Permanent, €"),
        ]
    )

    def area(key: str) -> str:
        return f"Neighbourhoods!${areas[key]}:${areas[key]}"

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
            cell.number_format = EURO if cell.column >= 9 else COUNT
    for letter, width in zip("ABCDEFGHIJ", (10, 36, 16, 10, 10, 10, 10, 12, 14, 14), strict=True):
        sheet.column_dimensions[letter].width = width


STAGES = [
    (1, "Pilots, with counts before and after"),
    (2, "Best value, to half of the residents"),
    (3, "Best value, to 80% of the residents"),
    (4, "The rest of the city"),
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--map-date", default=f"{dt.date.today():%-d %B %Y}")
    args = parser.parse_args()
    closures = read(args.folder / "closures.csv")
    areas = read(args.folder / "neighbourhoods.csv")
    book = json.loads((args.folder / "book.json").read_text(encoding="utf-8"))
    for row in closures:
        row["map"] = (
            f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={row['lat']},{row['lon']}"
        )
    checks = [
        {
            "neighbourhood": page["code"],
            "near": site["near"],
            "what to look for": site["question"],
            "shortcuts that would open": site["shortcuts"],
            "closures not needed": site["closures_not_needed"],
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
    about.title = "About"
    for line in (
        "Superblocks for Budapest: the plan street by street",
        f"{len(closures):,} closures. Streets as mapped on {args.map_date}.",
        "",
        "Districts and Stages: totals, calculated from the sheets after them.",
        "Neighbourhoods: every area between main roads, also those that need nothing.",
        "Closures: one row for each, with its street, the corners it lies between, type and cost.",
        "Places to check: where a mistake in the map would change the plan.",
        "",
        "Bollards: planters and a bollard that emergency services can open. Walking and cycling pass.",
        "Bus gate: sign and camera. Buses, trolleybuses, trams and emergency vehicles pass. Where "
        "the gate is somebody's only way in, residents pass too (column Open to residents).",
        "Resident gate: sign and camera. Residents, visitors and deliveries pass as well.",
        "Costs are assumed unit prices for the closure alone. Nobody has checked the plan on site.",
        "",
        "Map data © OpenStreetMap contributors (ODbL). Residents: Meta and CIESIN. Bus lines: BKK, "
        "June 2026.",
    ):
        about.append([line])
    for cell in about["A"]:
        cell.font = PLAIN
    about["A1"].font = Font(name="Calibri", size=14, bold=True)
    about.column_dimensions["A"].width = 110
    sheets = {
        name: workbook.create_sheet(name)
        for name in ("Districts", "Stages", "Neighbourhoods", "Closures", "Places to check")
    }
    in_areas = fill(sheets["Neighbourhoods"], areas)
    fill(sheets["Closures"], closures)
    if checks:
        fill(sheets["Places to check"], checks)
    districts = list(DISTRICTS.items())
    summary(sheets["Districts"], "District", districts, in_areas, "district")
    summary(sheets["Stages"], "Stage", STAGES, in_areas, "stage")
    workbook.save(args.out)
    print(len(closures), "closures,", len(areas), "neighbourhoods,", len(checks), "places to check")


if __name__ == "__main__":
    main()
