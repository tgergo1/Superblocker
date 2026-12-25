"""Draw the plan book: every closure of the plan, neighbourhood by neighbourhood.

    python docs/plan-book/make_book.py runs/plan-book/book.json \
        --buildings data/buildings.parquet --out runs/plan-book/budapest-plan-book.pdf

``book.json`` comes from ``backend/scripts/describe_plan.py`` and the buildings from
``backend/scripts/fetch_open_data.py --buildings``. ``--only VIII-04,XIII-09`` draws a few sheets,
and ``--language hu`` draws the book in Hungarian.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from collections import Counter, defaultdict
from pathlib import Path
from types import ModuleType

import numpy as np
import shapely
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from shapely.geometry import box

import english
import hungarian
from names import DISTRICTS, NO_NAME, safe
from sheets import (
    BODY,
    CALM,
    CELL,
    CELL_RIGHT,
    FEW_RESIDENTS,
    FOOT,
    FULL,
    HEAD,
    HEAD_RIGHT,
    INK,
    KINDS,
    LEAST_STREET_KM,
    MUTED,
    RULE,
    SIDE,
    SMALL,
    STAGES,
    Book,
    City,
    Frame,
    metres,
    style,
)

FONTS = Path("/usr/share/fonts/truetype/lato")
LANGUAGES = {"en": english, "hu": hungarian}
AROUND = "#f7f7f7"

PRICES = {"bollards": (2500, 8000), "bus gate": (40000, 40000), "resident gate": (40000, 40000)}


def head(*words: str, left: int = 1) -> list[Paragraph]:
    return [Paragraph(w, HEAD if number < left else HEAD_RIGHT) for number, w in enumerate(words)]


def right(*words) -> list[Paragraph]:
    return [Paragraph(str(word), CELL_RIGHT) for word in words]


class WholeBook(Book):
    """The sheets, and everything around them."""

    def __init__(
        self,
        book: dict,
        city: City,
        out: Path,
        map_date: dt.date,
        say: ModuleType,
        known: dict,
    ) -> None:
        super().__init__(book, city, out, map_date, say)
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
        for colour, name in self._key():
            self.pdf.setFillColor(HexColor(colour))
            self.pdf.rect(x, self.y - 2.6 * mm, 4 * mm, 2.6 * mm, stroke=0, fill=1)
            self.pdf.setFillColor(HexColor(MUTED))
            self.pdf.setFont("Lato", 7.5)
            self.pdf.drawString(x + 5 * mm, self.y - 2.2 * mm, name)
            x += 9 * mm + pdfmetrics.stringWidth(name, "Lato", 7.5)
        self.pdf.drawString(x, self.y - 2.2 * mm, self.say.OPEN_LAND)
        self.y -= 2.6 * mm

    def _key(self) -> list[tuple[str, str]]:
        return [*((STAGES[n], self.say.stage(n)) for n in STAGES), (CALM, self.say.CALM)]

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
        say = self.say
        rows = [
            [
                Paragraph(f"<b>{page['code']}</b>", CELL),
                Paragraph(f"<b>{safe(say.title_of(page))}</b> {safe(say.between(page))}", CELL),
                *right(
                    say.count(page["residents_on_shortcuts"]),
                    len(page["closures"]),
                    say.euro(page["trial_eur"]),
                    say.euro(page["permanent_eur"]),
                    page["stage"],
                    self.known.get(page["code"], ""),
                ),
            ]
            for page in pages
        ]
        self.table(
            [0.09, 0.4, 0.1, 0.09, 0.1, 0.1, 0.06, 0.06],
            head(*say.NEIGHBOURHOOD_HEAD, left=2),
            rows,
            again,
            links=[page["code"] for page in pages],
        )

    # Before the districts

    def cover(self) -> None:
        self.new_page()
        self.y -= 6 * mm
        self.text(self.say.COVER, style(27, 32, "Lato-Bold"), gap=1 * mm)
        self.text(self.say.COVER_BELOW, style(17, 22, colour=MUTED), gap=5 * mm)
        self.text(self.say.cover_text(self.totals(self.pages)), style(11, 16), gap=5 * mm)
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
        self.text(self.say.cover_credits(self.map_date), style(8, 11, colour=MUTED))

    def how_to_use(self) -> None:
        say = self.say
        self.new_page(say.HOW_TO_USE)
        self.outline(say.HOW_TO_USE, "how")
        self.heading(say.HOW_TO_USE, 17, 3 * mm)
        for words in say.INTRODUCTION:
            self.text(words, BODY, gap=2.6 * mm)
        self.y -= 2 * mm
        self.heading(say.IN_THE_STREET)
        rows = [
            [
                Paragraph(f"<b>{say.kind(kind).capitalize()}</b>", CELL),
                Paragraph(what, CELL),
                Paragraph(who, CELL),
                Paragraph("<br/>".join(say.euro(price) for price in PRICES[kind]), CELL_RIGHT),
            ]
            for kind, (what, who) in say.CLOSURES.items()
        ]
        self.table(
            [0.14, 0.4, 0.33, 0.13],
            head(*say.CLOSURE_HEAD, left=3),
            rows,
        )
        self.y -= 3 * mm
        self.heading(say.BEFORE_BUILDING)
        points = style(9, 12.6, leftIndent=9, firstLineIndent=-9)
        for words in say.BEFORE:
            self.text(f"•  {words}", points, gap=1.6 * mm)

    def by_district(self) -> None:
        say = self.say
        self.new_page(say.BY_DISTRICT)
        self.outline(say.BY_DISTRICT, "districts")
        self.heading(say.BY_DISTRICT, 17, 3 * mm)
        self.text(say.BY_DISTRICT_TEXT, BODY, gap=3 * mm)

        def row(name: str, pages: list[dict], where, form: str = "{}") -> list:
            facts = self.totals(pages)
            cells = (
                say.part_of(facts["busy"], facts["all"]),
                say.count(facts["closures"]),
                *(say.count(facts["kinds"][kind]) for kind in KINDS),
                say.count(facts["relieved"]),
                say.euro(facts["trial"]),
                say.euro(facts["permanent"]),
                where,
            )
            return [Paragraph(f"<b>{name}</b>", CELL), *right(*(form.format(c) for c in cells))]

        rows = [
            row(
                say.district_row(district).replace("-Pestszentimre", "-<br/>Pestszentimre"),
                [page for page in self.pages if page["districts"][0] == district],
                self.known.get(f"district {district}", ""),
            )
            for district in DISTRICTS
        ]
        rows.append(row("Budapest", self.pages, "", "<b>{}</b>"))
        self.table(
            [0.2, 0.12, 0.08, 0.08, 0.07, 0.085, 0.095, 0.105, 0.11, 0.055],
            head(*say.DISTRICT_HEAD),
            rows,
            links=[*(f"district {district}" for district in DISTRICTS), ""],
        )
        self.y -= 1 * mm
        self.text(say.RELIEVED_NOTE, SMALL)

    def order(self) -> None:
        say = self.say
        self.new_page(say.ORDER_TITLE)
        self.outline(say.ORDER_TITLE, "order")
        self.heading(say.ORDER_TITLE, 17, 3 * mm)
        for words in say.ORDER:
            self.text(words, BODY, gap=2.6 * mm)
        everyone = self.totals(self.pages)["relieved"]
        spent = relieved = 0
        rows, stops = [], []
        for stage, name in say.STAGE_NAMES.items():
            facts = self.totals([page for page in self.busy if page["stage"] == stage])
            spent, relieved = spent + facts["trial"], relieved + facts["relieved"]
            stops.append((spent, relieved / everyone))
            rows.append(
                [
                    Paragraph(f"<b>{stage}</b>", CELL),
                    Paragraph(name, CELL),
                    *right(
                        facts["busy"],
                        say.count(facts["closures"]),
                        facts["cameras"],
                        say.euro(facts["trial"]),
                        say.euro(facts["permanent"]),
                        say.count(facts["relieved"]),
                        say.share(relieved / everyone),
                    ),
                ]
            )
        self.y -= 1 * mm
        self.table(
            [0.06, 0.24, 0.12, 0.08, 0.09, 0.11, 0.11, 0.1, 0.09],
            head(*say.ORDER_HEAD, left=2),
            rows,
        )
        last = self.totals([page for page in self.busy if page["stage"] == max(say.STAGE_NAMES)])
        whole = self.totals(self.busy)
        self.y -= 1 * mm
        few = self.totals(
            [page for page in self.busy if page["residents_on_shortcuts"] < FEW_RESIDENTS]
        )
        self.text(say.last_stage(last, whole, few, FEW_RESIDENTS), BODY)
        self.y -= 3 * mm
        self.curve(stops)
        self.y -= 4 * mm
        self.heading(say.PILOTS)
        self.neighbourhoods([page for page in self.busy if page["stage"] == 1])
        waiting = [page for page in self.busy if page["needs"]]
        if waiting:
            self.y -= 3 * mm
            self.heading(say.FIRST, room=34 * mm)
            self.text(say.what_comes_first(waiting), BODY)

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
        self.text(self.say.CURVE_TITLE, style(9, 12, "Lato-Bold"), gap=3 * mm)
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
            pdf.drawRightString(left - 1.5 * mm, at(0, share)[1] - 0.8 * mm, self.say.share(share))
        for value in range(0, int(cost[-1] / 1e6) + 1, 2):
            pdf.drawCentredString(at(value * 1e6, 0)[0], low - 3.8 * mm, self.say.millions(value))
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
            name = self.say.after_stage(stage)
            below = 2.4 * mm if stage > 1 else -0.6 * mm
            self.halo_text(x + 2.4 * mm, y - below, name, "Lato", 7.5, centred=False)
        self.y = low - 6 * mm

    # A district

    def chapter(self, district: str) -> None:
        pages = [page for page in self.pages if page["districts"][0] == district]
        busy = [page for page in pages if page["closures"]]
        say = self.say
        name = say.district(district)
        self.new_page(name)
        self.outline(name, f"district {district}")
        self.heading(name, 19, 3 * mm)
        facts = self.totals(pages)
        self.row_of_figures(
            list(
                zip(
                    (
                        say.part_of(facts["busy"], facts["all"]),
                        say.count(facts["closures"]),
                        say.count(facts["cameras"]),
                        say.count(facts["relieved"]),
                        say.euro(facts["trial"]),
                        say.euro(facts["permanent"]),
                    ),
                    say.DISTRICT_LABELS,
                    strict=True,
                )
            )
        )
        self.district_map(district, pages)
        self.stage_key()
        self.y -= 4 * mm
        if busy:
            continued = style(9, 12, "Lato-Bold", MUTED)
            self.neighbourhoods(busy, lambda: self.text(say.continued(name), continued, gap=2 * mm))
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
        say = self.say
        real = [page for page in pages if page["street_km"] >= LEAST_STREET_KM]
        words = []
        if real:
            items = [
                ", ".join(filter(None, (f"{page['code']} {say.title_of(page)}", say.between(page))))
                for page in real
            ]
            words.append(f"<b>{say.CALM_LIST}</b> {safe('; '.join(items))}.")
        slivers = len(pages) - len(real)
        if slivers:
            words.append(say.slivers(slivers))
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
        self.new_page(self.say.INDEX)
        self.outline(self.say.INDEX, "index")
        self.heading(self.say.INDEX, 17, 2 * mm)
        self.text(self.say.INDEX_TEXT, BODY, gap=3 * mm)
        columns, gap = 4, 4 * mm
        wide = (FULL - (columns - 1) * gap) / columns
        how = style(6.6, 8.6, leftIndent=6, firstLineIndent=-6)
        column, y = 0, self.y
        for name in sorted(found, key=self.say.order_of):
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
    parser.add_argument("--map-date", type=dt.date.fromisoformat, default=dt.date.today())
    parser.add_argument("--language", choices=LANGUAGES, default="en")
    args = parser.parse_args()
    say = LANGUAGES[args.language]
    for name, file in (("Lato", "Regular"), ("Lato-Bold", "Bold"), ("Lato-Italic", "Italic")):
        pdfmetrics.registerFont(TTFont(name, args.fonts / f"Lato-{file}.ttf"))
    pdfmetrics.registerFontFamily("Lato", "Lato", "Lato-Bold", "Lato-Italic", "Lato-Bold")
    data = json.loads(args.book.read_text(encoding="utf-8"))
    city = City(data, args.buildings)
    only = set(filter(None, args.only.split(",")))
    if only:
        book = Book(data, city, args.out, args.map_date, say)
        for page in data["neighbourhoods"]:
            if page["closures"] and page["code"] in only:
                book.sheet(page)
        book.finish()
    else:
        # The first pass finds the page numbers that the tables of the second one print.
        first = WholeBook(data, city, args.out, args.map_date, say, {})
        first.draft = True
        first.draw()
        book = WholeBook(data, city, args.out, args.map_date, say, first.page_of)
        book.draw()
    print(f"{book.number} pages, {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
