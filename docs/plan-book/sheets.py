"""The pages of the plan book: maps, tables and the sheet of one neighbourhood.

``make_book.py`` puts them together. Needs reportlab, shapely, pyarrow and the Lato fonts, which
the application does not use.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import shapely
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph
from shapely.geometry import LineString, Point, box, shape
from shapely.ops import linemerge

EAST, NORTH = 75_300.0, 111_200.0
WIDE, HIGH = A4
SIDE, TOP, FOOT = 15 * mm, 14 * mm, 14 * mm
FULL = WIDE - 2 * SIDE

INK, MUTED, RULE, PAPER = "#191919", "#666666", "#d9d9d9", "#f5f4f0"
MAIN, SIDE_STREET, OUTSIDE, HOUSE = "#474747", "#9a9a9a", "#d4d4d4", "#e6e2d9"
KINDS = {
    "bollards": ("#257de0", "circle"),
    "bus gate": ("#f47230", "square"),
    "resident gate": ("#00b894", "diamond"),
}
# One colour for streets that stay joined by car. Checked with the palette validator.
POCKETS = ("#6a4ce2", "#f2a600", "#008a17", "#ee7fac")
CUT = "#ec4647"
# Early stages dark, late ones light, calm ones grey: one hue, so the order shows.
STAGES = {1: "#0f4a96", 2: "#338ced", 3: "#9dc8f7", 4: "#dcebfc"}
CALM = "#ececec"
DISTRICTS = {
    "I": "Budavár",
    "II": "",
    "III": "Óbuda-Békásmegyer",
    "IV": "Újpest",
    "V": "Belváros-Lipótváros",
    "VI": "Terézváros",
    "VII": "Erzsébetváros",
    "VIII": "Józsefváros",
    "IX": "Ferencváros",
    "X": "Kőbánya",
    "XI": "Újbuda",
    "XII": "Hegyvidék",
    "XIII": "",
    "XIV": "Zugló",
    "XV": "Rákospalota, Pestújhely, Újpalota",
    "XVI": "",
    "XVII": "Rákosmente",
    "XVIII": "Pestszentlőrinc-Pestszentimre",
    "XIX": "Kispest",
    "XX": "Pesterzsébet",
    "XXI": "Csepel",
    "XXII": "Budafok-Tétény",
    "XXIII": "Soroksár",
}
NO_NAME = "a street without a name"
LONGEST_SAVING_S = 300
CLOSE_UP_M, LEAST_MAP_M = 150.0, 250.0
# Below 7 mm for 100 m a sheet also gets maps of 700 m across that show the closures.
DETAIL_BELOW, DETAIL_M = 0.07 * mm, 700.0
TILES, TILE_GAP = 5, 2 * mm
TILE_WIDE = (FULL - (TILES - 1) * TILE_GAP) / TILES
TILE_HIGH = 0.86 * TILE_WIDE
LEAST_STREET_KM = 0.3
FEW_RESIDENTS = 50


def style(size: float, lead: float, font: str = "Lato", colour: str = INK, **more):
    return ParagraphStyle(
        f"{font}{size}{colour}{more}",
        fontName=font,
        fontSize=size,
        leading=lead,
        textColor=HexColor(colour),
        **more,
    )


BODY = style(9.5, 13.5)
SMALL = style(7.6, 10)
CELL = style(7.4, 9.4)
CELL_RIGHT = style(7.4, 9.4, alignment=TA_RIGHT)
HEAD = style(7, 9, "Lato-Bold", MUTED)
HEAD_RIGHT = style(7, 9, "Lato-Bold", MUTED, alignment=TA_RIGHT)


def euro(value: float) -> str:
    return f"€{value:,.0f}"


def million(value: float) -> str:
    return f"€{value / 1e6:.1f}M"


def plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def safe(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def saving(seconds: float) -> str:
    if seconds >= LONGEST_SAVING_S:
        return "main roads offer no comparable way"
    time = f"{seconds:.0f} seconds" if seconds < 90 else f"{seconds / 60:.1f} minutes"
    return f"{time} faster than by main roads"


def flat(points) -> np.ndarray:
    return np.asarray(points, dtype=float).reshape(-1, 2) * (EAST, NORTH)


def metres(geometry: dict):
    return shapely.transform(shape(geometry), lambda points: points * (EAST, NORTH))


def title_of(page: dict) -> str:
    if page["quarters"]:
        return listed(page["quarters"][:2])
    district = page["districts"][0]
    return DISTRICTS[district] or f"District {district}"


def between(page: dict) -> str:
    names = page["around"]
    return f"between {listed(names)}" if len(names) > 1 else f"beside {names[0]}" if names else ""


class City:
    """Everything the maps are drawn from, in metres."""

    def __init__(self, book: dict, buildings: Path | None) -> None:
        self.names = [item[0] for item in book["streets"]]
        self.main = np.array([item[1] for item in book["streets"]])
        self.cuts = np.array([item[2] for item in book["streets"]])
        self.lines = [LineString(flat(item[3])) for item in book["streets"]]
        self.tree = shapely.STRtree(self.lines)
        self.houses, self.house_tree = [], None
        if buildings:
            import pyarrow.parquet as pq

            outlines = shapely.from_wkb(
                pq.read_table(buildings, columns=["geometry"])["geometry"].to_pylist()
            )
            self.houses = shapely.transform(outlines, lambda points: points * (EAST, NORTH))
            self.house_tree = shapely.STRtree(self.houses)

    def near(self, frame) -> list[int]:
        return sorted(self.tree.query(frame, predicate="intersects").tolist())


class Frame:
    """A map on the page: a rectangle of paper and the metres it shows."""

    def __init__(self, x: float, y: float, w: float, h: float, bounds, margin: float) -> None:
        self.x, self.y, self.w, self.h = x, y, w, h
        west, south, east, north = bounds
        # A tiny neighbourhood is drawn with the streets around it.
        least = LEAST_MAP_M if margin else 0
        across, up = max(east - west, least), max(north - south, least)
        self.scale = min(w / across, h / up) * (1 - margin)
        self.cx, self.cy = (west + east) / 2, (south + north) / 2
        half = w / 2 / self.scale, h / 2 / self.scale
        self.window = box(
            self.cx - half[0], self.cy - half[1], self.cx + half[0], self.cy + half[1]
        )

    def at(self, points) -> np.ndarray:
        points = np.asarray(points, dtype=float).reshape(-1, 2)
        return (points - (self.cx, self.cy)) * self.scale + (
            self.x + self.w / 2,
            self.y + self.h / 2,
        )


class Book:
    def __init__(self, book: dict, city: City, out: Path | None, map_date: str) -> None:
        self.data, self.city, self.map_date = book, city, map_date
        self.pages = book["neighbourhoods"]
        self.outlines = {page["code"]: metres(page["geometry"]) for page in self.pages}
        self.pdf = canvas.Canvas(str(out), pagesize=A4, pageCompression=1)
        self.pdf.setTitle("Superblocks for Budapest: the plan street by street")
        self.pdf.setAuthor("Gergely Varhelyi-Toth")
        self.number = 0
        self.running = ""
        self.y = HIGH - TOP
        self.page_of: dict[str, int] = {}
        self.level = 0
        self.draft = False  # leaves out what is on the maps, to find the page numbers quickly

    # Pages

    def new_page(self, running: str = "") -> None:
        if self.number:
            self._foot()
            self.pdf.showPage()
        self.number += 1
        self.running = running
        self.y = HIGH - TOP

    def _foot(self) -> None:
        pdf = self.pdf
        pdf.setFont("Lato", 7)
        pdf.setFillColor(HexColor(MUTED))
        if self.number > 1:
            pdf.drawString(SIDE, 8 * mm, self.running)
            pdf.drawRightString(WIDE - SIDE, 8 * mm, str(self.number))

    def finish(self) -> None:
        self._foot()
        self.pdf.save()

    def need(self, height: float, again=None) -> None:
        """Start a new page if the next part does not fit on this one."""
        if self.y - height < FOOT:
            self.new_page(self.running)
            if again:
                again()

    def text(self, words: str, how=BODY, x: float = SIDE, width: float = FULL, gap: float = 0):
        part = Paragraph(words, how)
        _w, height = part.wrap(width, 10_000)
        self.need(height)
        part.drawOn(self.pdf, x, self.y - height)
        self.y -= height + gap

    def heading(self, words: str, size: float = 13, gap: float = 2 * mm, room: float = 30 * mm):
        self.need(room)
        self.text(safe(words), style(size, size * 1.25, "Lato-Bold"), gap=gap)

    # Drawing on maps

    def path(self, frame: Frame, points, close: bool = False):
        path = self.pdf.beginPath()
        places = frame.at(points).round(2)
        path.moveTo(*places[0].tolist())
        for x, y in places[1:].tolist():
            path.lineTo(x, y)
        if close:
            path.close()
        return path

    def strokes(self, frame: Frame, indices, colour: str, width: float, dash=None) -> None:
        if self.draft:
            return
        pdf = self.pdf
        pdf.setStrokeColor(HexColor(colour))
        pdf.setLineWidth(width)
        pdf.setDash(*(dash or ([], 0)))
        path = pdf.beginPath()
        for index in indices:
            places = frame.at(self.city.lines[index].coords).round(2)
            path.moveTo(*places[0].tolist())
            for x, y in places[1:].tolist():
                path.lineTo(x, y)
        pdf.drawPath(path, stroke=1, fill=0)
        pdf.setDash([], 0)

    def shapes(self, frame: Frame, geometries, colour: str) -> None:
        if self.draft:
            return
        pdf = self.pdf
        pdf.setFillColor(HexColor(colour))
        path = pdf.beginPath()
        for geometry in geometries:
            for part in getattr(geometry, "geoms", [geometry]):
                if part.geom_type != "Polygon":
                    continue
                for ring in (part.exterior, *part.interiors):
                    places = frame.at(ring.coords).round(2)
                    path.moveTo(*places[0].tolist())
                    for x, y in places[1:].tolist():
                        path.lineTo(x, y)
                    path.close()
        pdf.drawPath(path, stroke=0, fill=1, fillMode=0)

    def begin_map(self, frame: Frame, background: str = "#ffffff") -> None:
        self.pdf.saveState()
        path = self.pdf.beginPath()
        path.rect(frame.x, frame.y, frame.w, frame.h)
        self.pdf.clipPath(path, stroke=0)
        self.pdf.setFillColor(HexColor(background))
        self.pdf.rect(frame.x, frame.y, frame.w, frame.h, stroke=0, fill=1)
        self.pdf.setLineCap(1)
        self.pdf.setLineJoin(1)

    def end_map(self, frame: Frame) -> None:
        self.pdf.restoreState()
        self.pdf.setStrokeColor(HexColor(RULE))
        self.pdf.setLineWidth(0.5)
        self.pdf.rect(frame.x, frame.y, frame.w, frame.h, stroke=1, fill=0)

    def halo_text(
        self, x, y, words, font, size, colour=INK, angle=0.0, centred=True, solid=False
    ) -> None:
        pdf = self.pdf
        pdf.saveState()
        pdf.translate(x, y)
        pdf.rotate(angle)
        wide = pdfmetrics.stringWidth(words, font, size)
        start = -wide / 2 if centred else 0
        if solid:  # hides the line under the text between its words too
            pdf.setFillColor(HexColor("#ffffff"))
            pdf.rect(start, -size * 0.4, wide, size * 0.8, stroke=0, fill=1)
        for mode, ink, width in ((2, "#ffffff", size * 0.28), (0, colour, 0)):
            text = pdf.beginText(start, -size * 0.33)
            text.setFont(font, size)
            text.setTextRenderMode(mode)
            pdf.setStrokeColor(HexColor(ink))
            pdf.setFillColor(HexColor(ink))
            pdf.setLineWidth(width)
            text.textOut(words)
            pdf.drawText(text)
        pdf.restoreState()

    def scale_bar(self, frame: Frame) -> None:
        metres = next(
            size
            for size in (5000, 2000, 1000, 500, 200, 100, 50, 20)
            if size * frame.scale < 0.22 * frame.w
        )
        pdf, long = self.pdf, metres * frame.scale
        x, y = frame.x + 3 * mm, frame.y + 3 * mm
        pdf.setLineCap(0)
        for colour, width in (("#ffffff", 3.5), (INK, 1.2)):
            pdf.setStrokeColor(HexColor(colour))
            pdf.setLineWidth(width)
            pdf.line(x, y, x + long, y)
        label = f"{metres // 1000} km" if metres >= 1000 else f"{metres} m"
        self.halo_text(x + long / 2, y + 2 * mm, label, "Lato", 6.5)

    def marker(self, x: float, y: float, kind: str, words: str, size: float = 2.1 * mm) -> None:
        pdf = self.pdf
        colour, form = KINDS[kind]
        pdf.setFillColor(HexColor(colour))
        pdf.setStrokeColor(HexColor("#ffffff"))
        pdf.setLineWidth(0.8)
        if form == "circle":
            pdf.circle(x, y, size, stroke=1, fill=1)
        elif form == "square":
            half = size * 0.95
            pdf.rect(x - half, y - half, 2 * half, 2 * half, stroke=1, fill=1)
        else:
            half = size * 1.3
            path = pdf.beginPath()
            path.moveTo(x, y + half)
            for dx, dy in ((half, 0), (0, -half), (-half, 0)):
                path.lineTo(x + dx, y + dy)
            path.close()
            pdf.drawPath(path, stroke=1, fill=1)
        letters = size * (1.45 if len(words) < 2 else 1.25)
        pdf.setFillColor(HexColor("#ffffff"))
        pdf.setFont("Lato-Bold", letters)
        pdf.drawCentredString(x, y - letters * 0.36, words)

    # Street names along the streets

    def label_streets(
        self, frame: Frame, indices, taken: list, first: set[str], size: float
    ) -> None:
        if self.draft:
            return
        by_name = defaultdict(list)
        for index in indices:
            if self.city.names[index]:
                by_name[self.city.names[index], bool(self.city.main[index])].append(index)
        jobs = []
        for (name, main), group in by_name.items():
            pieces = [self.city.lines[index].intersection(frame.window) for index in group]
            pieces = [
                part
                for piece in pieces
                for part in getattr(piece, "geoms", [piece])
                if part.geom_type == "LineString" and part.length > 1
            ]
            if not pieces:
                continue
            whole = linemerge(pieces) if len(pieces) > 1 else pieces[0]
            chains = sorted(getattr(whole, "geoms", [whole]), key=lambda c: -c.length)
            rank = 0 if main else 1 if name in first else 2
            jobs.append((rank, -chains[0].length, name, main, chains[:3]))
        for _rank, _long, name, main, chains in sorted(jobs, key=lambda job: job[:3]):
            font, points = ("Lato-Bold", size * 1.12) if main else ("Lato", size)
            wide = pdfmetrics.stringWidth(name, font, points)
            for chain in chains:
                if self._label(frame, chain, name, font, points, wide, main, taken):
                    break

    def _label(self, frame, chain, name, font, points, wide, main, taken) -> bool:
        long = chain.length * frame.scale
        if long < wide * (0.8 if main else 0.95):
            return False
        for share in (0.5, 0.35, 0.65, 0.22, 0.78):
            middle = share * long
            ends = [
                chain.interpolate(max(0.0, min(long, middle + side * wide / 2)) / frame.scale)
                for side in (-1, 1)
            ]
            (x1, y1), (x2, y2) = frame.at([end.coords[0] for end in ends]).tolist()
            centre = frame.at(chain.interpolate(middle / frame.scale).coords[0])[0]
            chord = np.array([(x1 + x2) / 2, (y1 + y2) / 2])
            if (
                np.hypot(*(centre - chord)) > 1.3 * points
                or math.hypot(x2 - x1, y2 - y1) < 0.6 * wide
            ):
                continue
            angle = (math.degrees(math.atan2(y2 - y1, x2 - x1)) + 90) % 180 - 90
            turn = math.radians(angle)
            # Main roads carry their name; beside a side street it leaves the colour visible.
            for lift in (0.0,) if main else (0.72 * points, -0.72 * points):
                x = centre[0] - math.sin(turn) * lift
                y = centre[1] + math.cos(turn) * lift
                shade = shapely.affinity.translate(
                    shapely.affinity.rotate(
                        box(-wide / 2, -points * 0.42, wide / 2, points * 0.42),
                        angle,
                        origin=(0, 0),
                    ),
                    x,
                    y,
                )
                if not box(frame.x, frame.y, frame.x + frame.w, frame.y + frame.h).contains(shade):
                    continue
                if any(shade.intersects(other) for other in taken):
                    continue
                taken.append(shade)
                ink = INK if main else "#333333"
                self.halo_text(x, y, name, font, points, ink, angle, solid=main)
                return True
        return False

    # One neighbourhood

    def plan_map(self, page: dict, height: float) -> bool:
        """The whole neighbourhood; says whether it is too large to read its streets."""
        area = self.outlines[page["code"]]
        frame = Frame(SIDE, self.y - height, FULL, height, area.bounds, 0.07)
        self.draw_plan(page, frame)
        self.y -= height
        return frame.scale < DETAIL_BELOW

    def detail_maps(self, page: dict) -> None:
        """The same map at a scale that shows street names, wherever there is a closure."""
        gap = 3 * mm
        wide = (FULL - gap) / 2
        high = 0.9 * wide
        size = np.array([DETAIL_M, DETAIL_M * high / wide])
        spots = np.array([flat((c["lon"], c["lat"]))[0] for c in page["closures"]])
        left, windows = np.ones(len(spots), dtype=bool), []
        while left.any():
            # Of all windows with a closure on their left and one on their lower edge, take the
            # one that shows the most closures not shown yet.
            best = max(
                (
                    (spots >= (x, y)).all(axis=1) & (spots <= np.array([x, y]) + 0.84 * size).all(1)
                    for x in spots[left][:, 0]
                    for y in spots[left][:, 1]
                ),
                key=lambda shown: int((shown & left).sum()),
            )
            windows.append((spots[best].min(axis=0) + spots[best].max(axis=0)) / 2)
            left &= ~best
        windows.sort(key=lambda spot: (-round(spot[1] / DETAIL_M), spot[0]))
        for number, centre in enumerate(windows):
            if number % 2 == 0:
                self.need(high + gap, lambda: self.again(page))
            x = SIDE + (number % 2) * (wide + gap)
            bounds = (*(centre - size / 2), *(centre + size / 2))
            self.draw_plan(page, Frame(x, self.y - high, wide, high, bounds, 0.0))
            if number % 2 or number == len(windows) - 1:
                self.y -= high + gap

    def draw_plan(self, page: dict, frame: Frame) -> None:
        area = self.outlines[page["code"]]
        near = self.city.near(frame.window)
        small = frame.scale < 0.09 * mm  # less than 9 mm for 100 m
        self.begin_map(frame)
        self.shapes(frame, [area], PAPER)
        inside = {index for group in page["streets"] for index in group}
        inside.update(page["closed_streets"])
        minor = [i for i in near if not self.city.main[i] and i not in inside]
        self.strokes(frame, minor, OUTSIDE, 0.7)
        wide = 1.1 if small else 1.9
        for colour, group in zip(POCKETS, page["streets"], strict=False):
            self.strokes(frame, group, colour, wide)
        self.strokes(frame, page["streets"][-1], SIDE_STREET, 0.7, ([2, 2], 0))
        self.strokes(frame, page["closed_streets"], SIDE_STREET, wide)
        own = {(c["street"].split(" / ")[0]) for c in page["closures"]}
        for colour, extra in (("#ffffff", 1.6), (MAIN, 0.0)):
            for link, width in ((1, 1.6 if small else 2.8), (2, 1.0 if small else 1.5)):
                group = [i for i in near if self.city.main[i] == link]
                self.strokes(frame, group, colour, width + extra)
        shown = [
            closure
            for closure in page["closures"]
            if frame.window.covers(Point(flat((closure["lon"], closure["lat"]))[0]))
        ]
        spots = frame.at([flat((c["lon"], c["lat"]))[0] for c in shown])
        places = self._apart(spots, frame, 4.6 * mm)
        taken = [Point(x, y).buffer(2.4 * mm) for x, y in places.tolist()]
        self.label_streets(
            frame, near_or(inside, near, self.city.main), taken, own, 4.6 if small else 5.6
        )
        for (x, y), (px, py) in zip(spots.tolist(), places.tolist(), strict=True):
            if math.hypot(px - x, py - y) > 0.5 * mm:
                self.pdf.setStrokeColor(HexColor(INK))
                self.pdf.setLineWidth(0.6)
                self.pdf.line(x, y, px, py)
                self.pdf.setFillColor(HexColor(INK))
                self.pdf.circle(x, y, 0.45 * mm, stroke=0, fill=1)
        for closure, (px, py) in zip(shown, places.tolist(), strict=True):
            self.marker(px, py, closure["kind"], str(closure["number"]))
        self.scale_bar(frame)
        self.end_map(frame)

    @staticmethod
    def _apart(spots: np.ndarray, frame: Frame, least: float) -> np.ndarray:
        """Push markers that overlap away from each other."""
        places = spots.copy()
        for _round in range(80):
            moved = False
            for a in range(len(places)):
                for b in range(a):
                    way = places[a] - places[b]
                    far = float(np.hypot(*way))
                    if far < least:
                        way = way / far if far > 1e-6 else np.array([1.0, 0.0])
                        push = way * (least - far) / 2 * 1.05
                        places[a] += push
                        places[b] -= push
                        moved = True
            if not moved:
                break
        edge = 3 * mm
        places[:, 0] = places[:, 0].clip(frame.x + edge, frame.x + frame.w - edge)
        places[:, 1] = places[:, 1].clip(frame.y + edge, frame.y + frame.h - edge)
        return places

    def legend(self, page: dict) -> None:
        pdf = self.pdf
        self.y -= 3.6 * mm
        x, y = SIDE, self.y
        pdf.setFont("Lato", 6.8)
        kinds = Counter(closure["kind"] for closure in page["closures"])
        for kind in KINDS:
            if kinds[kind]:
                self.marker(x + 1.4 * mm, y + 0.8 * mm, kind, "", 1.3 * mm)
                pdf.setFillColor(HexColor(MUTED))
                pdf.setFont("Lato", 6.8)
                pdf.drawString(x + 4 * mm, y, kind)
                x += 6.5 * mm + pdfmetrics.stringWidth(kind, "Lato", 6.8)
        used = [c for c, group in zip(POCKETS, page["streets"], strict=False) if group]
        for colour in used:
            pdf.setStrokeColor(HexColor(colour))
            pdf.setLineWidth(1.9)
            pdf.line(x, y + 0.8 * mm, x + 3 * mm, y + 0.8 * mm)
            x += 3.6 * mm
        pdf.setFillColor(HexColor(MUTED))
        note = "one colour: streets that stay joined by car. Between two parts, drive by the main road."
        pdf.drawString(x + 0.8 * mm, y, note)
        self.y -= 2.4 * mm

    def today_tile(self, page: dict, x: float, w: float, h: float) -> None:
        area = self.outlines[page["code"]]
        frame = Frame(x, self.y - h, w, h, area.bounds, 0.06)
        near = self.city.near(frame.window)
        self.begin_map(frame)
        self.shapes(frame, [area], PAPER)
        self.strokes(frame, [i for i in near if not self.city.main[i]], OUTSIDE, 0.4)
        self.strokes(frame, [i for i in near if self.city.main[i]], MAIN, 0.9)
        inside = [i for group in page["streets"] for i in group] + page["closed_streets"]
        busy = sorted({i for i in inside if self.city.cuts[i]}, key=lambda i: self.city.cuts[i])
        most = max((self.city.cuts[i] for i in busy), default=1)
        for index in busy:
            wide = 0.6 + 2.4 * math.sqrt(self.city.cuts[index] / most)
            self.strokes(frame, [index], CUT, wide)
        self.end_map(frame)

    def close_up(self, closure: dict, x: float, w: float, h: float) -> None:
        pdf = self.pdf
        here = flat((closure["lon"], closure["lat"]))[0]
        half = CLOSE_UP_M / 2
        frame = Frame(
            x, self.y - h, w, h, (here[0] - half, here[1] - 1, here[0] + half, here[1] + 1), 0.0
        )
        near = self.city.near(frame.window)
        self.begin_map(frame, "#fbfaf7")
        if self.city.house_tree is not None:
            houses = self.city.house_tree.query(frame.window, predicate="intersects").tolist()
            self.shapes(frame, [self.city.houses[i] for i in houses], HOUSE)
        minor = [i for i in near if not self.city.main[i]]
        major = [i for i in near if self.city.main[i]]
        self.strokes(frame, minor, "#b9b9b9", 3.4)
        self.strokes(frame, minor, "#ffffff", 2.4)
        self.strokes(frame, major, MAIN, 4.4)
        spot = Point(here)
        own = min(minor or near, key=lambda i: self.city.lines[i].distance(spot))
        line = self.city.lines[own]
        along = line.project(spot)
        a, b = (
            np.array(line.interpolate(min(max(along + step, 0), line.length)).coords[0])
            for step in (-2.0, 2.0)
        )
        way = (b - a) / max(float(np.hypot(*(b - a))), 1e-6)
        across = np.array([-way[1], way[0]]) * 1.7 * mm
        px, py = frame.at(here)[0]
        colour = KINDS[closure["kind"]][0]
        taken = [Point(px, py).buffer(2 * mm), box(x, self.y - 5 * mm, x + 5.4 * mm, self.y)]
        self.label_streets(frame, near, taken, {closure["street"].split(" / ")[0]}, 4.8)
        pdf.setLineCap(0)
        for ink, width, stretch in (("#ffffff", 3.6, 1.25), (colour, 2.2, 1.0)):
            pdf.setStrokeColor(HexColor(ink))
            pdf.setLineWidth(width)
            pdf.line(
                *((px, py) + across * stretch).tolist(), *((px, py) - across * stretch).tolist()
            )
        self.marker(
            x + 2.7 * mm, self.y - 2.7 * mm, closure["kind"], str(closure["number"]), 1.9 * mm
        )
        self.end_map(frame)
        pdf.linkURL(street_view(closure), (x, self.y - h, x + w, self.y), relative=0)

    def tiles(self, page: dict) -> None:
        w, h = TILE_WIDE, TILE_HIGH
        slot = 0

        def caption(words: str, x: float, wide: float) -> None:
            self.pdf.setFont("Lato", 6.4)
            self.pdf.setFillColor(HexColor(MUTED))
            self.pdf.drawString(x, self.y - h - 2.8 * mm, shorten(words, "Lato", 6.4, wide))

        for closure in [None, *page["closures"]]:
            if slot == 0:
                self.need(h + 5 * mm, lambda: self.again(page))
            x = SIDE + slot * (w + TILE_GAP)
            if closure is None:
                self.today_tile(page, x, 2 * w + TILE_GAP, h)
                caption("Today: streets that carry a shortcut, wider for more routes", x, 2 * w)
                slot += 2
            else:
                self.close_up(closure, x, w, h)
                caption(closure["street"], x, w)
                slot += 1
            if slot >= TILES:
                slot = 0
                self.y -= h + 5 * mm
        if slot:
            self.y -= h + 5 * mm

    def sheet(self, page: dict) -> None:
        code = page["code"]
        self.new_page(f"{code}  {title_of(page)}")
        self.page_of[code] = self.number
        self.pdf.bookmarkPage(code)
        self.pdf.addOutlineEntry(f"{code} {title_of(page)}", code, level=self.level, closed=True)
        pdf = self.pdf
        pdf.setFillColor(HexColor(STAGES[page["stage"]]))
        wide = pdfmetrics.stringWidth(code, "Lato-Bold", 13) + 6 * mm
        pdf.roundRect(SIDE, self.y - 8.2 * mm, wide, 8.2 * mm, 1.4 * mm, stroke=0, fill=1)
        pdf.setFillColor(HexColor("#ffffff" if page["stage"] < 3 else INK))
        pdf.setFont("Lato-Bold", 13)
        pdf.drawString(SIDE + 3 * mm, self.y - 5.9 * mm, code)
        left = SIDE + wide + 4 * mm
        pdf.setFillColor(HexColor(INK))
        room = FULL - wide - 4 * mm
        pdf.setFont("Lato-Bold", 13)
        pdf.drawString(
            left, self.y - 3.9 * mm, shorten(title_of(page), "Lato-Bold", 13, room - 30 * mm)
        )
        pdf.setFont("Lato", 8.5)
        pdf.setFillColor(HexColor(MUTED))
        pdf.drawString(left, self.y - 8 * mm, shorten(between(page), "Lato", 8.5, room))
        others = page["districts"][1:]
        where = f"Stage {page['stage']}"
        if others:
            where += f", also in district{'s' if len(others) > 1 else ''} {listed(others)}"
        pdf.drawRightString(WIDE - SIDE, self.y - 3.9 * mm, where)
        self.y -= 11.5 * mm
        self.figures(page)
        west, south, east, north = self.outlines[page["code"]].bounds
        aspect = (east - west) / (north - south)
        rows = math.ceil((2 + len(page["closures"])) / TILES)
        room = self.y - FOOT - 8 * mm - rows * (TILE_HIGH + 5 * mm)
        height = min(max(FULL / aspect, 88 * mm), 128 * mm)
        large = self.plan_map(page, min(height, room) if room > 78 * mm else height)
        self.legend(page)
        self.y -= 1.5 * mm
        self.tiles(page)
        if large:
            self.detail_maps(page)
        self.closure_table(page)
        self.notes(page)

    def again(self, page: dict) -> None:
        self.text(
            f"{page['code']}  {safe(title_of(page))}, continued",
            style(9, 12, "Lato-Bold", MUTED),
            gap=2 * mm,
        )

    def figures(self, page: dict) -> None:
        """The neighbourhood in six numbers."""
        count = len(page["closures"])
        facts = [
            (str(count), "closure" if count == 1 else "closures"),
            (f"{page['shortcuts']:,}", "shortcuts today"),
            (f"{page['residents']:,}", "residents"),
            (f"{page['residents_on_shortcuts']:,}", "live on a shortcut street"),
            (euro(page["trial_eur"]), "as a trial"),
            (euro(page["permanent_eur"]), "permanent"),
        ]
        self.row_of_figures(facts)

    def row_of_figures(self, facts: list[tuple[str, str]]) -> None:
        step = FULL / len(facts)
        for number, (value, label) in enumerate(facts):
            x = SIDE + number * step
            self.pdf.setFillColor(HexColor(INK))
            self.pdf.setFont("Lato-Bold", 11.5)
            self.pdf.drawString(x, self.y - 3.5 * mm, value)
            self.pdf.setFillColor(HexColor(MUTED))
            self.pdf.setFont("Lato", 7)
            self.pdf.drawString(x, self.y - 6.9 * mm, label)
        self.y -= 9.5 * mm

    def table(
        self, widths: list[float], head: list, rows: list[list], again=None, links=None
    ) -> None:
        """Rows of paragraphs with a rule under each; the head comes back on a new page."""
        columns = [w * FULL for w in widths]

        def line(cells, rule: str) -> None:
            parts = [
                (cell, cell.wrap(wide - 2 * mm, 10_000)[1])
                for cell, wide in zip(cells, columns, strict=True)
            ]
            height = max(high for _cell, high in parts)
            x = SIDE
            for (cell, high), wide in zip(parts, columns, strict=True):
                cell.drawOn(self.pdf, x, self.y - high)
                x += wide
            self.y -= height + 1.3 * mm
            self.pdf.setStrokeColor(HexColor(rule))
            self.pdf.setLineWidth(0.4)
            self.pdf.line(SIDE, self.y, WIDE - SIDE, self.y)
            self.y -= 1.2 * mm

        def start() -> None:
            line(head, "#8c8c8c")

        self.need(24 * mm, again)
        start()
        for number, cells in enumerate(rows):
            height = max(
                cell.wrap(wide - 2 * mm, 10_000)[1]
                for cell, wide in zip(cells, columns, strict=True)
            )

            def repeat() -> None:
                if again:
                    again()
                start()

            self.need(height + 3 * mm, repeat)
            top = self.y
            line(cells, RULE)
            if links and links[number]:
                self.pdf.linkRect("", links[number], (SIDE, self.y, WIDE - SIDE, top), relative=0)

    def closure_table(self, page: dict) -> None:
        self.y -= 1 * mm
        rows = []
        for closure in page["closures"]:
            corners = [end["corner"] for end in closure["ends"]]
            if corners[0] == corners[1]:
                where = f"both ends at {corners[0]}"
            else:
                where = f"between {corners[0]} and {corners[1]}"
            what = closure["kind"]
            if closure["lines"]:
                shown = closure["lines"][:6]
                more = len(closure["lines"]) - len(shown)
                what += (
                    f" for {listed(shown) if not more else ', '.join(shown) + f' and {more} more'}"
                )
            why = self.reason(closure)
            link = street_view(closure).replace("&", "&amp;")
            spot = (
                f'<a href="{link}" color="#1a5fb4">{closure["lat"]:.5f}, {closure["lon"]:.5f}</a>'
            )
            rows.append(
                [
                    Paragraph(f"<b>{closure['number']}</b>", CELL),
                    Paragraph(
                        f"<b>{safe(closure['street'])}</b><br/>{safe(where)}, "
                        f"{closure['block_metres']}&nbsp;m<br/>{spot}",
                        CELL,
                    ),
                    Paragraph(safe(what), CELL),
                    Paragraph(safe(why), CELL),
                    Paragraph(
                        f"{euro(closure['trial_eur'])}<br/>{euro(closure['permanent_eur'])}",
                        CELL_RIGHT,
                    ),
                ]
            )
        head = [
            Paragraph(words, HEAD_RIGHT if words.startswith("Trial") else HEAD)
            for words in ("", "Street to close", "How", "What it stops", "Trial, permanent")
        ]
        self.table([0.045, 0.36, 0.145, 0.34, 0.11], head, rows, lambda: self.again(page))

    @staticmethod
    def reason(closure: dict) -> str:
        words = []
        count, best = closure["shortcuts_stopped"], closure["example"]
        if best:
            by = [name for name in best["by"] if name not in {best["from"], best["to"]}][:4]
            by = f" by {listed(by)}" if by else ""
            ends = (
                f"{best['from']} to {best['to']}"
                if best["from"] != best["to"]
                else f"one end of {best['from']} to another"
            )
            words.append(
                f"{plural(count, 'shortcut')}{', the best' if count > 1 else ''} from {ends}{by}"
                f" ({saving(best['saves_seconds'])})."
            )
        else:
            words.append(
                "No route of today, but the one drivers would take once the others are closed."
            )
        if closure["only_way_in_for"]:
            words.append(
                f"Stays open to residents: only way in for {listed(closure['only_way_in_for'][:4])}."
            )
        elif closure["residents_pass"]:
            words.append("Stays open to residents, because bollards would cut somebody off.")
        return " ".join(words)

    def notes(self, page: dict) -> None:
        notes = []
        if page["residents_on_shortcuts"] < FEW_RESIDENTS:
            notes.append(
                f"<b>Little to gain.</b> Fewer than {FEW_RESIDENTS} people live on the streets that "
                "carry these shortcuts, so this neighbourhood can wait or stay as it is."
            )
        if page["needs"]:
            notes.append(
                f"<b>Needs {listed(page['needs'])}.</b> A shortcut through here is closed there, so "
                "build that one before or at the same time."
            )
        if page["count_before"]:
            words = f"<b>Count traffic</b> before and after on {safe(listed(page['count_before']))}"
            after = [name for name in page["count_after"] if name not in page["count_before"]]
            if after:
                words += (
                    f", and afterwards also on {safe(listed(after))}, where a new shortcut is "
                    "closest to being worth it"
                )
            notes.append(words + ".")
        for site in page["to_check"]:
            effect = (
                f"{plural(site['shortcuts'], 'shortcut')} would open"
                if site["shortcuts"]
                else f"{plural(site['closures_not_needed'], 'closure')} would not be needed"
            )
            link = f"https://www.openstreetmap.org/?mlat={site['lat']}&amp;mlon={site['lon']}#map=19/{site['lat']}/{site['lon']}"
            notes.append(
                f"<b>Check on site</b> near {safe(site['near'])} "
                f'(<a href="{link}" color="#1a5fb4">{site["lat"]:.5f}, {site["lon"]:.5f}</a>): '
                f"{safe(site['question'])} If the map is wrong here, {effect}."
            )
        if not notes:
            return
        self.y -= 1.5 * mm
        for words in notes:
            part = Paragraph(words, SMALL)
            height = part.wrap(FULL, 10_000)[1]
            self.need(height + 1.4 * mm, lambda: self.again(page))
            part.drawOn(self.pdf, SIDE, self.y - height)
            self.y -= height + 1.4 * mm


def near_or(inside: set[int], near: list[int], main) -> list[int]:
    """Streets to name on a neighbourhood's map: its own and the main roads around."""
    return [index for index in near if index in inside or main[index] == 1]


def street_view(closure: dict) -> str:
    return (
        "https://www.google.com/maps/@?api=1&map_action=pano"
        f"&viewpoint={closure['lat']},{closure['lon']}"
    )


def shorten(words: str, font: str, size: float, room: float) -> str:
    if pdfmetrics.stringWidth(words, font, size) <= room:
        return words
    while words and pdfmetrics.stringWidth(words + "…", font, size) > room:
        words = words[:-1]
    return words.rstrip(" ,") + "…"
