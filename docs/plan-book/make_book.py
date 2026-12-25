"""Draw the plan book: every closure of the plan, neighbourhood by neighbourhood.

    python docs/plan-book/make_book.py runs/plan-book/book.json \
        --buildings data/buildings.parquet --out runs/plan-book/budapest-plan-book.pdf

``book.json`` comes from ``backend/scripts/describe_plan.py`` and the buildings from
``backend/scripts/fetch_open_data.py --buildings``. ``--only VIII-04,XIII-09`` draws a few sheets.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import shapely
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from shapely.geometry import box

from sheets import (
    BODY,
    CALM,
    CELL,
    CELL_RIGHT,
    DISTRICTS,
    FEW_RESIDENTS,
    FOOT,
    FULL,
    HEAD,
    HEAD_RIGHT,
    INK,
    KINDS,
    LEAST_STREET_KM,
    MUTED,
    NO_NAME,
    RULE,
    SIDE,
    SMALL,
    STAGES,
    Book,
    City,
    Frame,
    between,
    euro,
    listed,
    metres,
    plural,
    safe,
    style,
    title_of,
)

FONTS = Path("/usr/share/fonts/truetype/lato")
AROUND = "#f7f7f7"

INTRODUCTION = (
    "This book is the whole plan at the level of single streets. It covers every neighbourhood of "
    "Budapest: those where drivers can save time by cutting through, and those that are calm "
    "already. The paper explains the method and tests it. This book says what to put where.",
    "<b>A neighbourhood</b> is the area between main roads. Its code gives the district and a "
    "number, such as VIII-04. The table by district and the map at the start of each district lead "
    "to it.",
    "<b>A shortcut</b> is a way along side streets, from one main-road junction to another, that is "
    "at least 10 seconds faster than the main roads in the morning peak. The plan leaves none. Each "
    "sheet counts today's shortcuts by the pairs of junctions that they join.",
    "<b>On each sheet</b> the large map shows the closures. Streets in one colour stay joined by "
    "car. To get from one colour to another, a driver goes back to the main road. Grey streets have "
    "a closure in the block and are reached from either end. The small maps show each closure up "
    "close, 150 m wide, north up.",
    "<b>The table</b> names the two corners between which the street is closed. The closure can "
    "stand anywhere in that block and the plan still works, so the exact spot is free: beside a "
    "lamp, clear of driveways, or right at a corner so that nobody has to turn round. The "
    "coordinates mark the middle of the block and open Google Street View when clicked.",
)
CLOSURES = {
    "bollards": (
        "Planters, and a bollard that can be unlocked or lowered. The street becomes two dead ends, "
        "with a dead-end sign at each entry.",
        "People on foot, in wheelchairs and on bikes. Emergency services open the bollard.",
        "€2,500<br/>€8,000",
    ),
    "bus gate": (
        "A sign and a camera on a street with a bus, trolleybus or tram.",
        "As above, and public transport and emergency vehicles without stopping. Residents too, "
        "where the sheet says that it stays open to them.",
        "€40,000<br/>€40,000",
    ),
    "resident gate": (
        "A “destination traffic only” sign with a camera, where bollards would cut somebody off.",
        "As above, and residents, their visitors and deliveries.",
        "€40,000<br/>€40,000",
    ),
}
BEFORE = (
    "Look at each spot. The plan comes from a map and nobody has checked it on site. Where a "
    "mistake in the map would change the plan, the sheet says what to look for.",
    "Build a neighbourhood in one step. Closing only some of its streets sends the traffic into the "
    "next one, as happened in Síp utca and Karácsony Sándor utca.",
    "Count traffic for two weeks before and again after three months, on the streets that the sheet "
    "names and on the main roads around.",
    "Agree on bus gates and on junctions with main roads with BKK, and on every bollard with the "
    "fire service, the ambulance service and refuse collection.",
    "Check the bus lines. They are those of BKK's timetable of June 2026.",
    "Ask the people who live there. No resident, district or engineer has reviewed this plan.",
)
ORDER = (
    "Each neighbourhood works on its own, apart from the few listed below, so the order is free. "
    "This one starts with five pilots and then goes where a euro relieves the most people.",
    "<b>Stage 1</b> takes the best areas of the tool's pilot ranking, one per district. The ranking "
    "weighs through traffic, schools, density, space and safety. <b>Stage 2</b> ends when half of "
    "all residents on a shortcut street are relieved, <b>stage 3</b> at 80%, and <b>stage 4</b> "
    "covers the rest. Read the counts of stage 1 before fixing stage 2: main roads get busier, and "
    "the traffic model cannot say by how much on each of them.",
)
STAGE_NAMES = {
    1: "Pilots, with counts before and after",
    2: "Best value, to half of the residents",
    3: "Best value, to 80% of the residents",
    4: "The rest of the city",
}


def hungarian(words: str) -> tuple[str, str]:
    """Sort key that puts accents after the plain letter only when all else is equal."""
    return words.lower().translate(str.maketrans("áéíóöőúüű", "aeiooouuu")), words


def head(*words: str, left: int = 1) -> list[Paragraph]:
    return [Paragraph(w, HEAD if number < left else HEAD_RIGHT) for number, w in enumerate(words)]


def right(*words) -> list[Paragraph]:
    return [Paragraph(str(word), CELL_RIGHT) for word in words]


class WholeBook(Book):
    """The sheets, and everything around them."""

    def __init__(self, book: dict, city: City, out: Path, map_date: str, known: dict) -> None:
        super().__init__(book, city, out, map_date)
        self.known = known
        self.districts = {name: metres(outline) for name, outline in book["districts"].items()}
        self.busy = [page for page in self.pages if page["closures"]]

    # Parts that several pages share

    def edge(self, frame: Frame, geometry, colour: str, width: float) -> None:
        self.pdf.setStrokeColor(HexColor(colour))
        self.pdf.setLineWidth(width)
        for part in getattr(geometry, "geoms", [geometry]):
            self.pdf.drawPath(self.path(frame, part.exterior.coords, True), stroke=1, fill=0)

    def by_stage(self, frame: Frame, pages: list[dict]) -> None:
        """Neighbourhoods in the colour of their stage."""
        groups = defaultdict(list)
        for page in pages:
            colour = STAGES[page["stage"]] if page["closures"] else CALM
            groups[colour].append(self.outlines[page["code"]])
        for colour, shapes in groups.items():
            self.shapes(frame, shapes, colour)
            for geometry in shapes:
                self.edge(frame, geometry, "#ffffff", 0.4)

    def stage_key(self) -> None:
        x = SIDE
        for colour, name in [(STAGES[n], f"Stage {n}") for n in STAGES] + [(CALM, "Already calm")]:
            self.pdf.setFillColor(HexColor(colour))
            self.pdf.rect(x, self.y - 2.6 * mm, 4 * mm, 2.6 * mm, stroke=0, fill=1)
            self.pdf.setFillColor(HexColor(MUTED))
            self.pdf.setFont("Lato", 7.5)
            self.pdf.drawString(x + 5 * mm, self.y - 2.2 * mm, name)
            x += 9 * mm + pdfmetrics.stringWidth(name, "Lato", 7.5)
        self.pdf.drawString(x, self.y - 2.2 * mm, "White: river, forest and other open land")
        self.y -= 2.6 * mm

    def outline(self, words: str, key: str, level: int = 0) -> None:
        self.page_of[key] = self.number
        self.pdf.bookmarkPage(key)
        self.pdf.addOutlineEntry(words, key, level=level, closed=True)

    @staticmethod
    def totals(pages: list[dict]) -> dict:
        kinds = Counter(closure["kind"] for page in pages for closure in page["closures"])
        busy = [page for page in pages if page["closures"]]
        return {
            "all": len(pages),
            "busy": len(busy),
            "closures": sum(kinds.values()),
            "kinds": kinds,
            "cameras": kinds["bus gate"] + kinds["resident gate"],
            "relieved": sum(page["residents_on_shortcuts"] for page in busy),
            "trial": sum(page["trial_eur"] for page in busy),
            "permanent": sum(page["permanent_eur"] for page in busy),
        }

    def neighbourhoods(self, pages: list[dict], again=None) -> None:
        rows = [
            [
                Paragraph(f"<b>{page['code']}</b>", CELL),
                Paragraph(f"<b>{safe(title_of(page))}</b> {safe(between(page))}", CELL),
                *right(
                    f"{page['residents_on_shortcuts']:,}",
                    len(page["closures"]),
                    euro(page["trial_eur"]),
                    euro(page["permanent_eur"]),
                    page["stage"],
                    self.known.get(page["code"], ""),
                ),
            ]
            for page in pages
        ]
        self.table(
            [0.09, 0.4, 0.1, 0.09, 0.1, 0.1, 0.06, 0.06],
            head(
                *("Code", "Neighbourhood", "Residents relieved", "Closures"),
                *("Trial", "Permanent", "Stage", "Page"),
                left=2,
            ),
            rows,
            again,
            links=[page["code"] for page in pages],
        )

    # Before the districts

    def cover(self) -> None:
        self.new_page()
        self.y -= 6 * mm
        self.text("Superblocks for Budapest", style(27, 32, "Lato-Bold"), gap=1 * mm)
        self.text("The plan street by street", style(17, 22, colour=MUTED), gap=5 * mm)
        facts = self.totals(self.pages)
        self.text(
            f"{facts['busy']} neighbourhoods in {len(DISTRICTS)} districts and "
            f"{facts['closures']:,} closures, each with its street, its place on the map, what it "
            "stops and what it costs. Together they take through traffic off the home streets of "
            f"{facts['relieved']:,} people.",
            style(11, 16),
            gap=5 * mm,
        )
        high = 162 * mm
        bounds = shapely.total_bounds(list(self.districts.values()))
        frame = Frame(SIDE, self.y - high, FULL, high, bounds, 0.02)
        self.pdf.saveState()
        self.pdf.setLineJoin(1)
        self.by_stage(frame, self.pages)
        for outline in self.districts.values():
            self.edge(frame, outline, INK, 0.9)
        for name, outline in self.districts.items():
            spot = shapely.maximum_inscribed_circle(outline).coords[0]
            self.halo_text(*frame.at(spot)[0].tolist(), name, "Lato-Bold", 9)
        self.scale_bar(frame)
        self.pdf.restoreState()
        self.y -= high + 4 * mm
        self.stage_key()
        self.y -= 5 * mm
        self.text(
            f"Gergely Varhelyi-Toth. Streets as mapped on {self.map_date}. Companion to the paper "
            "“Superblocks for Budapest: automated design of whole neighbourhoods and a test against "
            "two built schemes”. Maps © OpenStreetMap contributors (ODbL), buildings also © Overture "
            "Maps Foundation, residents from Meta and CIESIN, bus lines from BKK.",
            style(8, 11, colour=MUTED),
        )

    def how_to_use(self) -> None:
        self.new_page("How to use this book")
        self.outline("How to use this book", "how")
        self.heading("How to use this book", 17, 3 * mm)
        for words in INTRODUCTION:
            self.text(words, BODY, gap=2.6 * mm)
        self.y -= 2 * mm
        self.heading("What stands in the street")
        rows = [
            [
                Paragraph(f"<b>{kind.capitalize()}</b>", CELL),
                Paragraph(what, CELL),
                Paragraph(who, CELL),
                Paragraph(price, CELL_RIGHT),
            ]
            for kind, (what, who, price) in CLOSURES.items()
        ]
        self.table(
            [0.14, 0.4, 0.33, 0.13],
            head("Closure", "What it is", "Who passes", "Trial, permanent", left=3),
            rows,
        )
        self.y -= 3 * mm
        self.heading("Before anything is built")
        points = style(9, 12.6, leftIndent=9, firstLineIndent=-9)
        for words in BEFORE:
            self.text(f"•  {words}", points, gap=1.6 * mm)

    def by_district(self) -> None:
        self.new_page("The plan by district")
        self.outline("The plan by district", "districts")
        self.heading("The plan by district", 17, 3 * mm)
        self.text(
            "A neighbourhood that lies in two districts counts in the one that holds most of its "
            "land and closures. "
            "Costs are assumed unit prices for the closures alone, without paving, trees or "
            "consultation.",
            BODY,
            gap=3 * mm,
        )

        def row(name: str, pages: list[dict], where, form: str = "{}") -> list:
            facts = self.totals(pages)
            cells = (
                f"{facts['busy']} of {facts['all']}",
                f"{facts['closures']:,}",
                *(f"{facts['kinds'][kind]:,}" for kind in KINDS),
                f"{facts['relieved']:,}",
                euro(facts["trial"]),
                euro(facts["permanent"]),
                where,
            )
            return [Paragraph(f"<b>{name}</b>", CELL), *right(*(form.format(c) for c in cells))]

        rows = [
            row(
                f"{district} {name}".replace("-Pestszentimre", "-<br/>Pestszentimre"),
                [page for page in self.pages if page["districts"][0] == district],
                self.known.get(f"district {district}", ""),
            )
            for district, name in DISTRICTS.items()
        ]
        rows.append(row("Budapest", self.pages, "", "<b>{}</b>"))
        self.table(
            [0.2, 0.12, 0.08, 0.08, 0.07, 0.085, 0.095, 0.105, 0.11, 0.055],
            head(
                *("District", "Neighbourhoods to change", "Closures", "Bollards", "Bus gates"),
                *("Resident gates", "Residents relieved", "Trial", "Permanent", "Page"),
            ),
            rows,
            links=[*(f"district {district}" for district in DISTRICTS), ""],
        )
        self.y -= 1 * mm
        self.text(
            "Residents relieved: people who live on a side street that carries a shortcut today. "
            "With the plan no side street carries one.",
            SMALL,
        )

    def order(self) -> None:
        self.new_page("Building order")
        self.outline("Building order", "order")
        self.heading("Building order", 17, 3 * mm)
        for words in ORDER:
            self.text(words, BODY, gap=2.6 * mm)
        everyone = self.totals(self.pages)["relieved"]
        spent = relieved = 0
        rows, stops = [], []
        for stage, name in STAGE_NAMES.items():
            facts = self.totals([page for page in self.busy if page["stage"] == stage])
            spent, relieved = spent + facts["trial"], relieved + facts["relieved"]
            stops.append((spent, relieved / everyone))
            rows.append(
                [
                    Paragraph(f"<b>{stage}</b>", CELL),
                    Paragraph(name, CELL),
                    *right(
                        facts["busy"],
                        f"{facts['closures']:,}",
                        facts["cameras"],
                        euro(facts["trial"]),
                        euro(facts["permanent"]),
                        f"{facts['relieved']:,}",
                        f"{relieved / everyone:.0%}",
                    ),
                ]
            )
        self.y -= 1 * mm
        self.table(
            [0.06, 0.24, 0.12, 0.08, 0.09, 0.11, 0.11, 0.1, 0.09],
            head(
                *("Stage", "What", "Neighbourhoods", "Closures", "With a camera"),
                *("Trial", "Permanent", "Residents relieved", "Share so far"),
                left=2,
            ),
            rows,
        )
        last = self.totals([page for page in self.busy if page["stage"] == max(STAGE_NAMES)])
        whole = self.totals(self.busy)
        self.y -= 1 * mm
        few = self.totals(
            [page for page in self.busy if page["residents_on_shortcuts"] < FEW_RESIDENTS]
        )
        self.text(
            f"The last stage takes {last['trial'] / whole['trial']:.0%} of the money and relieves "
            f"{last['relieved'] / whole['relieved']:.0%} of the residents. In {few['busy']} "
            f"neighbourhoods fewer than {FEW_RESIDENTS} people live on a shortcut street. They cost "
            f"{euro(few['trial'])} as trials, mostly for {few['cameras']} camera gates, and can wait "
            "or be left out. Leaving one out opens no shortcut in another, apart from those listed "
            "below.",
            BODY,
        )
        self.y -= 3 * mm
        self.curve(stops)
        self.y -= 4 * mm
        self.heading("The pilots")
        self.neighbourhoods([page for page in self.busy if page["stage"] == 1])
        waiting = [page for page in self.busy if page["needs"]]
        if waiting:
            self.y -= 3 * mm
            self.heading("What has to come first", room=20 * mm)
            self.text(
                f"{len(waiting)} neighbourhoods have a shortcut that only a closure in another one "
                "stops. Build that one before them or at the same time: "
                f"{listed([f'{page["code"]} needs {listed(page["needs"])}' for page in waiting])}.",
                BODY,
            )

    def curve(self, stops: list[tuple[float, float]]) -> None:
        """Residents relieved against money spent, neighbourhood by neighbourhood."""
        pages = sorted(
            self.busy,
            key=lambda p: (p["stage"], -p["residents_on_shortcuts"] / p["trial_eur"], p["code"]),
        )
        cost = np.cumsum([page["trial_eur"] for page in pages]).tolist()
        people = np.cumsum([page["residents_on_shortcuts"] for page in pages]).tolist()
        high = 46 * mm
        self.need(high + 14 * mm)
        self.text(
            "Share of residents relieved by money spent on trials",
            style(9, 12, "Lato-Bold"),
            gap=3 * mm,
        )
        pdf, left, wide = self.pdf, SIDE + 10 * mm, FULL - 34 * mm
        low = self.y - high

        def at(money: float, share: float) -> tuple[float, float]:
            return left + money / cost[-1] * wide, low + share * high

        for share in (0, 0.25, 0.5, 0.75, 1):
            pdf.setStrokeColor(HexColor(RULE if share else "#8c8c8c"))
            pdf.setLineWidth(0.4)
            pdf.line(*at(0, share), *at(cost[-1], share))
            pdf.setFillColor(HexColor(MUTED))
            pdf.setFont("Lato", 7)
            pdf.drawRightString(left - 1.5 * mm, at(0, share)[1] - 0.8 * mm, f"{share:.0%}")
        for value in range(0, int(cost[-1] / 1e6) + 1, 2):
            pdf.drawCentredString(at(value * 1e6, 0)[0], low - 3.8 * mm, f"€{value}M")
        path = pdf.beginPath()
        path.moveTo(*at(0, 0))
        for money, count in zip(cost, people, strict=True):
            path.lineTo(*at(money, count / people[-1]))
        pdf.setStrokeColor(HexColor(STAGES[2]))
        pdf.setLineWidth(2)
        pdf.setLineJoin(1)
        pdf.drawPath(path, stroke=1, fill=0)
        for stage, stop in enumerate(stops, start=1):
            x, y = at(*stop)
            pdf.setFillColor(HexColor(STAGES[2]))
            pdf.setStrokeColor(HexColor("#ffffff"))
            pdf.setLineWidth(1.5)
            pdf.circle(x, y, 1.5 * mm, stroke=1, fill=1)
            name = f"after stage {stage}"
            below = 2.4 * mm if stage > 1 else -0.6 * mm
            self.halo_text(x + 2.4 * mm, y - below, name, "Lato", 7.5, centred=False)
        self.y = low - 6 * mm

    # A district

    def chapter(self, district: str) -> None:
        pages = [page for page in self.pages if page["districts"][0] == district]
        busy = [page for page in pages if page["closures"]]
        name = f"District {district}" + (f", {DISTRICTS[district]}" if DISTRICTS[district] else "")
        self.new_page(name)
        self.outline(name, f"district {district}")
        self.heading(name, 19, 3 * mm)
        facts = self.totals(pages)
        self.row_of_figures(
            [
                (f"{facts['busy']} of {facts['all']}", "neighbourhoods change"),
                (f"{facts['closures']:,}", "closures"),
                (str(facts["cameras"]), "of them with a camera"),
                (f"{facts['relieved']:,}", "residents relieved"),
                (euro(facts["trial"]), "as a trial"),
                (euro(facts["permanent"]), "permanent"),
            ]
        )
        self.district_map(district, pages)
        self.stage_key()
        self.y -= 4 * mm
        if busy:
            continued = style(9, 12, "Lato-Bold", MUTED)
            self.neighbourhoods(
                busy, lambda: self.text(f"{name}, continued", continued, gap=2 * mm)
            )
        self.calm([page for page in pages if not page["closures"]])

    def district_map(self, district: str, pages: list[dict]) -> None:
        shapes = [self.outlines[page["code"]] for page in pages]
        west, south, east, north = shapely.total_bounds(shapes)
        high = min(max(FULL * (north - south) / (east - west), 100 * mm), 150 * mm)
        frame = Frame(SIDE, self.y - high, FULL, high, (west, south, east, north), 0.05)
        self.begin_map(frame)
        around = [page for page in self.pages if page["districts"][0] != district]
        self.shapes(frame, [self.outlines[page["code"]] for page in around], AROUND)
        self.by_stage(frame, pages)
        major = [i for i in self.city.near(frame.window) if self.city.main[i] == 1]
        self.strokes(frame, major, "#8a8a8a", 0.5)
        self.edge(frame, self.districts[district], INK, 1.2)
        taken: list = []
        for page in sorted(pages, key=lambda p: (not p["closures"], -p["hectares"])):
            if not page["closures"] and page["street_km"] < LEAST_STREET_KM:
                continue
            outline = self.outlines[page["code"]]
            part = max(getattr(outline, "geoms", [outline]), key=lambda piece: piece.area)
            x, y = frame.at(shapely.maximum_inscribed_circle(part).coords[0])[0].tolist()
            room = box(x - 2.2 * mm, y - 1.4 * mm, x + 2.2 * mm, y + 1.4 * mm)
            if any(room.intersects(other) for other in taken):
                continue
            taken.append(room)
            font, ink = ("Lato-Bold", INK) if page["closures"] else ("Lato", MUTED)
            self.halo_text(x, y, page["code"].split("-")[1], font, 7, ink)
            if page["closures"]:
                self.pdf.linkRect("", page["code"], room.bounds, relative=0)
        self.label_streets(frame, major, taken, set(), 4.4)
        self.scale_bar(frame)
        self.end_map(frame)
        self.y -= high + 2.5 * mm

    def calm(self, pages: list[dict]) -> None:
        """Neighbourhoods with nothing to close, so that the chapter covers the whole district."""
        real = [page for page in pages if page["street_km"] >= LEAST_STREET_KM]
        words = []
        if real:
            items = [
                ", ".join(filter(None, (f"{page['code']} {title_of(page)}", between(page))))
                for page in real
            ]
            words.append(f"<b>Already calm, nothing to close:</b> {safe('; '.join(items))}.")
        slivers = len(pages) - len(real)
        if slivers:
            words.append(
                f"{plural(slivers, 'small piece')} of land between main roads "
                f"{'has' if slivers == 1 else 'have'} hardly any side streets."
            )
        if words:
            self.y -= 2 * mm
            self.text(" ".join(words), SMALL)

    # After the districts

    def index(self) -> None:
        """Every street with a closure, and where to find it."""
        found = defaultdict(list)
        for page in self.busy:
            for closure in page["closures"]:
                for name in closure["street"].split(" / "):
                    if name != NO_NAME:
                        found[name].append(closure["id"])
        self.new_page("Streets with a closure")
        self.outline("Streets with a closure", "index")
        self.heading("Streets with a closure", 17, 2 * mm)
        self.text(
            "The code gives the neighbourhood and the number of the closure on its sheet.",
            BODY,
            gap=3 * mm,
        )
        columns, gap = 4, 4 * mm
        wide = (FULL - (columns - 1) * gap) / columns
        how = style(6.6, 8.6, leftIndent=6, firstLineIndent=-6)
        column, y = 0, self.y
        for name in sorted(found, key=hungarian):
            places = ", ".join(found[name])
            words = Paragraph(f"{safe(name)} <font color='{MUTED}'>{places}</font>", how)
            height = words.wrap(wide, 10_000)[1]
            if y - height < FOOT:
                column, y = column + 1, self.y
                if column == columns:
                    self.new_page(self.running)
                    column, y = 0, self.y
            words.drawOn(self.pdf, SIDE + column * (wide + gap), y - height)
            y -= height + 0.6 * mm

    def draw(self) -> None:
        self.cover()
        self.how_to_use()
        self.by_district()
        self.order()
        self.level = 1
        for district in DISTRICTS:
            self.chapter(district)
            for page in self.busy:
                if page["districts"][0] == district:
                    self.sheet(page)
        self.index()
        self.finish()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", type=Path)
    parser.add_argument("--buildings", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="", help="comma-separated codes")
    parser.add_argument("--fonts", type=Path, default=FONTS)
    parser.add_argument("--map-date", default=f"{dt.date.today():%-d %B %Y}")
    args = parser.parse_args()
    for name, file in (("Lato", "Regular"), ("Lato-Bold", "Bold"), ("Lato-Italic", "Italic")):
        pdfmetrics.registerFont(TTFont(name, args.fonts / f"Lato-{file}.ttf"))
    pdfmetrics.registerFontFamily("Lato", "Lato", "Lato-Bold", "Lato-Italic", "Lato-Bold")
    data = json.loads(args.book.read_text(encoding="utf-8"))
    city = City(data, args.buildings)
    only = set(filter(None, args.only.split(",")))
    if only:
        book = Book(data, city, args.out, args.map_date)
        for page in data["neighbourhoods"]:
            if page["closures"] and page["code"] in only:
                book.sheet(page)
        book.finish()
    else:
        # The first pass finds the page numbers that the tables of the second one print.
        first = WholeBook(data, city, args.out, args.map_date, {})
        first.draft = True
        first.draw()
        book = WholeBook(data, city, args.out, args.map_date, first.page_of)
        book.draw()
    print(f"{book.number} pages, {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
