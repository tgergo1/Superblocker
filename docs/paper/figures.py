"""Draw the paper's maps from a plan saved by ``backend/scripts/run_budapest.py plan``.

    python docs/paper/figures.py --plan runs/plan.pkl [--divisions runs/divisions.geojson]
        [--language hu]

``--divisions`` also draws the lines that ``propose_divisions.py`` suggests. ``--language hu``
writes the maps with Hungarian words into ``figures/hu``.

Needs matplotlib, which the application itself does not use.
"""

from __future__ import annotations

import argparse
import json
import math
import pickle
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.patheffects import withStroke
from shapely import maximum_inscribed_circle
from shapely.geometry import LineString, shape
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

INK, MUTED, GRID = "#191919", "#666666", "#c2c2c2"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
ROMAN = "I II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI XVII XVIII XIX XX XXI XXII XXIII"
ROMAN = ROMAN.split()
CALM, STEPS = "#ececec", ("#9dc8f7", "#338ced", "#0f4a96")
MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
MAIN |= {f"{name}_link" for name in MAIN}

# Diverters the district built on Magdolna utca in October 2023, at Koszorú, Dankó and
# Lujza utca: (lat, lon) of the junction each one splits in OpenStreetMap. A label is a
# street name placed automatically, or (name, lat, lon, side) placed by hand.
BUILT = ((47.49007, 19.08034), (47.49032, 19.08314), (47.49140, 19.08579))
QUARTERS = (
    (
        "magdolna",
        (47.4872, 47.4946, 19.0762, 19.0885),
        BUILT,
        (
            "Baross utca",
            "Népszínház utca",
            "Fiumei út",
            "Magdolna utca",
            "Dankó utca",
            "Lujza utca",
            "Karácsony Sándor utca",
            "Szerdahelyi utca",
            ("Koszorú utca ", 47.48955, 19.0802, "right"),
        ),
    ),
    (
        "erzsebetvaros",
        (47.4957, 47.5040, 19.0565, 19.0703),
        (),
        (
            "Erzsébet körút",
            "Rákóczi út",
            "Király utca",
            "Dob utca",
            "Dohány utca",
            "Kazinczy utca",
            "Wesselényi utca",
            "Akácfa utca",
            ("Károly körút", 47.4974, 19.0566, "left"),
            ("Síp utca", 47.4962, 19.06265, "left"),
        ),
    ),
)

ENGLISH = {
    "calm": "Already calm",
    "few": "1 to 3 closures",
    "some": "4 to 10 closures",
    "many": "More than 10 closures",
    "main": "Main road",
    "residential": "Residential street",
    "magdolna": "Magdolna quarter (district VIII)",
    "erzsebetvaros": "Belső-Erzsébetváros (district VII)",
    "filter": "Planned filter",
    "gate": "Planned camera gate",
    "built": "Built in 2023",
    "and more": " and more",
    "and district": ", ",
    "district": "District {}",
    "closure": "{} ha, {} closure",
    "closures": "{} ha, {} closures",
    "empty": "{} ha, hardly any streets",
    "area": "District {}: {} ha into {}",
    "areas": "Districts {}: {} ha into {}",
    "line": "Dividing line",
    "edge": "Main road or city limit",
    "a closure": "Closure",
    "neighbourhood": "Neighbourhood",
    "hardly any": "Hardly any streets",
}
HUNGARIAN = {
    "calm": "Már ma is nyugodt",
    "few": "1\u20133 lezárás",
    "some": "4\u201310 lezárás",
    "many": "10-nél több lezárás",
    "main": "Főút",
    "residential": "Lakóutca",
    "magdolna": "Magdolna negyed (VIII. kerület)",
    "erzsebetvaros": "Belső-Erzsébetváros (VII. kerület)",
    "filter": "Tervezett szűrő",
    "gate": "Tervezett kamerás kapu",
    "built": "2023-ban épült",
    "and more": " és mások",
    "and district": "., ",
    "district": "{}. kerület",
    "closure": "{} ha, {} lezárás",
    "closures": "{} ha, {} lezárás",
    "empty": "{} ha, alig van utca",
    "area": "{}. kerület: {} ha, {} részre osztva",
    "areas": "{}. kerület: {} ha, {} részre osztva",
    "line": "Elválasztó vonal",
    "edge": "Főút vagy városhatár",
    "a closure": "Lezárás",
    "neighbourhood": "Környék",
    "hardly any": "Alig van utca",
}


class Say:
    """The words on the maps, and where the maps of a language go."""

    words, folder = ENGLISH, HERE / "figures"

    @classmethod
    def choose(cls, language: str) -> None:
        if language == "hu":
            cls.words, cls.folder = HUNGARIAN, HERE / "figures" / "hu"
        cls.folder.mkdir(exist_ok=True)

    @classmethod
    def number(cls, value: int) -> str:
        if cls.words is HUNGARIAN:
            return f"{value:,}".replace(",", "\u00a0") if value >= 10_000 else str(value)
        return f"{value:,}"


def say(key: str, *values) -> str:
    return Say.words[key].format(*values)


plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.size": 8,
        "text.color": INK,
        "axes.labelcolor": MUTED,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.edgecolor": GRID,
        "pdf.fonttype": 42,
    }
)


def _road_class(edge: dict) -> str:
    value = edge.get("highway")
    return value[0] if isinstance(value, list) else value


def _names(edge: dict) -> set[str]:
    value = edge.get("name")
    return set(value) if isinstance(value, list) else {value} - {None}


def _line(graph, u, v, edge) -> list[tuple[float, float]]:
    if edge.get("geometry") is not None:
        return [(x, y) for x, y, *_ in edge["geometry"].coords]
    return [(graph.nodes[n]["x"], graph.nodes[n]["y"]) for n in (u, v)]


def _roads(graph, main: bool, box=None) -> list:
    lines = []
    for u, v, edge in graph.edges(data=True):
        if (_road_class(edge) in MAIN) != main:
            continue
        if box is not None:
            south, north, west, east = box
            y, x = graph.nodes[u]["y"], graph.nodes[u]["x"]
            y2, x2 = graph.nodes[v]["y"], graph.nodes[v]["x"]
            if max(y, y2) < south or min(y, y2) > north or max(x, x2) < west or min(x, x2) > east:
                continue
        lines.append(_line(graph, u, v, edge))
    return lines


def _map_axes(ax, south: float, north: float) -> None:
    ax.set_aspect(1 / math.cos(math.radians((south + north) / 2)))
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)


def _scale_bar(ax, metres: int, label: str) -> None:
    west, east = ax.get_xlim()
    south, north = ax.get_ylim()
    length = metres / (111_320 * math.cos(math.radians(south)))
    x, y = west + 0.03 * (east - west), south + 0.03 * (north - south)
    halo = [withStroke(linewidth=4, foreground="white")]
    ax.plot(
        [x, x + length],
        [y, y],
        color=INK,
        lw=1.5,
        solid_capstyle="butt",
        zorder=9,
        path_effects=halo,
    )
    ax.text(
        x + length / 2,
        y + 0.015 * (north - south),
        label,
        ha="center",
        va="bottom",
        fontsize=7,
        zorder=9,
        path_effects=halo,
    )


def city_map(partition, graph) -> None:
    figure, ax = plt.subplots(figsize=(6.3, 6.0))
    groups: dict[str, list] = {CALM: [], **{colour: [] for colour in STEPS}}
    for area in partition.superblocks:
        count = len(area.modifications)
        colour = CALM if not count else STEPS[0 if count <= 3 else 1 if count <= 10 else 2]
        geometry = shape(area.geometry)
        for part in getattr(geometry, "geoms", [geometry]):
            groups[colour].append(list(part.exterior.coords))
    for colour, polygons in groups.items():
        ax.add_collection(PolyCollection(polygons, facecolors=colour, edgecolors="none"))
    ax.add_collection(
        LineCollection(_roads(graph, main=True), colors="white", linewidths=0.9, rasterized=True)
    )
    ax.add_collection(
        LineCollection(_roads(graph, main=True), colors="#474747", linewidths=0.35, rasterized=True)
    )
    ax.autoscale_view()
    south, north = ax.get_ylim()
    _map_axes(ax, south, north)
    _scale_bar(ax, 5000, "5 km")
    ax.legend(
        handles=[
            Patch(color=CALM, label=say("calm")),
            Patch(color=STEPS[0], label=say("few")),
            Patch(color=STEPS[1], label=say("some")),
            Patch(color=STEPS[2], label=say("many")),
            Line2D([], [], color="#474747", lw=0.8, label=say("main")),
        ],
        loc="upper right",
        frameon=False,
        fontsize=7.5,
    )
    figure.savefig(Say.folder / "city-map.pdf", dpi=300, bbox_inches="tight", pad_inches=0.02)
    plt.close(figure)


def _street_label(ax, graph, name: str, box, taken: list[tuple[float, float]]) -> None:
    """Write a street's name along a long block inside the map, clear of ``taken`` points."""
    south, north, west, east = box
    margin = 0.08 * (north - south)
    stretch = math.cos(math.radians(south))
    best = None
    for u, v, edge in graph.edges(data=True):
        if _names(edge) != {name}:
            continue
        line = _line(graph, u, v, edge)
        (x1, y1), (x2, y2) = line[0], line[-1]
        length = math.hypot((x2 - x1) * stretch, y2 - y1)
        for part in (0.35, 0.5, 0.65):
            x, y = x1 + part * (x2 - x1), y1 + part * (y2 - y1)
            if not (south + margin < y < north - margin and west + margin < x < east - margin):
                continue
            clear = min((math.hypot((x - a) * stretch, y - b) for a, b in taken), default=1.0)
            score = min(length, 0.0015) + 2 * min(clear, 0.0011)
            if best is None or score > best[0]:
                angle = math.degrees(math.atan2(y2 - y1, (x2 - x1) * stretch))
                best = (score, x, y, angle)
    if best is None:
        return
    _, x, y, angle = best
    taken.append((x, y))
    text = ax.text(
        x,
        y,
        name,
        fontsize=5.6,
        color=INK,
        ha="center",
        va="center",
        zorder=4,
        rotation=(angle + 90) % 180 - 90,
        rotation_mode="anchor",
    )
    text.set_path_effects([withStroke(linewidth=1.8, foreground="white")])


def quarter_maps(partition, graph) -> None:
    figure, axes = plt.subplots(1, 2, figsize=(6.3, 3.5))
    changes = [change for area in partition.superblocks for change in area.modifications]
    for ax, (title, box, built, labels) in zip(axes, QUARTERS, strict=True):
        south, north, west, east = box
        ax.add_collection(
            LineCollection(_roads(graph, False, box), colors="#b5b5b5", linewidths=1.0)
        )
        ax.add_collection(
            LineCollection(_roads(graph, True, box), colors="#474747", linewidths=2.4)
        )
        inside = [
            c
            for c in changes
            if south < c.filter_location.lat < north and west < c.filter_location.lon < east
        ]
        for bus, marker, colour in ((False, "o", BLUE), (True, "s", ORANGE)):
            points = [
                c.filter_location for c in inside if (c.filter_type != "emergency_bollard") == bus
            ]
            ax.scatter(
                [p.lon for p in points],
                [p.lat for p in points],
                s=34,
                marker=marker,
                color=colour,
                edgecolors="white",
                linewidths=1.0,
                zorder=5,
            )
        ax.scatter(
            [lon for _, lon in built],
            [lat for lat, _ in built],
            s=38,
            marker="D",
            color=AQUA,
            edgecolors="white",
            linewidths=1.0,
            zorder=6,
        )
        taken = [(c.filter_location.lon, c.filter_location.lat) for c in inside]
        taken += [(lon, lat) for lat, lon in built]
        for label in labels:
            if isinstance(label, str):
                _street_label(ax, graph, label, box, taken)
            else:
                name, lat, lon, side = label
                ax.text(
                    lon,
                    lat,
                    name,
                    fontsize=5.6,
                    color=INK,
                    ha=side,
                    va="center",
                    zorder=4,
                    path_effects=[withStroke(linewidth=1.8, foreground="white")],
                )
        ax.set_xlim(west, east)
        ax.set_ylim(south, north)
        _map_axes(ax, south, north)
        _scale_bar(ax, 200, "200 m")
        ax.set_title(say(title), fontsize=8.5, loc="left", color=INK)
    figure.legend(
        handles=[
            Line2D([], [], color="#474747", lw=2.4, label=say("main")),
            Line2D([], [], color="#b5b5b5", lw=1.0, label=say("residential")),
            Line2D([], [], marker="o", color=BLUE, lw=0, label=say("filter")),
            Line2D([], [], marker="s", color=ORANGE, lw=0, label=say("gate")),
            Line2D([], [], marker="D", color=AQUA, lw=0, label=say("built")),
        ],
        loc="lower center",
        ncol=5,
        frameon=False,
        fontsize=7.5,
        handletextpad=0.5,
        columnspacing=1.4,
    )
    figure.subplots_adjust(left=0.01, right=0.99, top=0.93, bottom=0.09, wspace=0.04)
    figure.savefig(Say.folder / "quarters-map.pdf", bbox_inches="tight", pad_inches=0.02)
    plt.close(figure)


def _piece_name(facts: dict) -> str:
    """What a resident would call the piece."""
    if facts["quarters"]:
        first, *others = facts["quarters"]
        if len(others) == 1 and len(first + others[0]) < 32:
            return f"{first}, {others[0]}"
        return first + (say("and more") if others else "")
    around = "".join(f", {name}" for name in facts["main_streets"][:1])
    return say("district", facts["districts"][0].removesuffix(". kerület")) + around


def division_maps(partition, graph, divisions: dict) -> None:
    """The very large areas, one map each, with the lines that divide them."""
    groups: dict[str, list[dict]] = {}
    for piece in divisions["features"]:
        groups.setdefault(piece["properties"]["area"].rpartition("_")[0], []).append(piece)
    figure, axes = plt.subplots(4, 2, figsize=(8.2, 10.6))
    for ax, (key, pieces) in zip(axes.flat, groups.items(), strict=True):
        shapes = [shape(piece["geometry"]) for piece in pieces]
        whole = unary_union([geometry.buffer(1e-4) for geometry in shapes]).buffer(-1e-4)
        west, south, east, north = whole.bounds
        stretch = math.cos(math.radians((south + north) / 2))
        near = whole.buffer(0.0004)
        for piece, geometry in zip(pieces, shapes, strict=True):
            rings = [list(part.exterior.coords) for part in getattr(geometry, "geoms", [geometry])]
            colour = STEPS[0] if piece["properties"]["needs_design"] else CALM
            ax.add_collection(
                PolyCollection(rings, facecolors=colour, alpha=0.5, edgecolors="none")
            )
        edge = [list(part.exterior.coords) for part in getattr(whole, "geoms", [whole])]
        ax.add_collection(LineCollection(edge, colors="#474747", linewidths=0.9))
        streets = [
            line
            for line in _roads(graph, False, (south, north, west, east))
            if near.contains(LineString(line))
        ]
        ax.add_collection(LineCollection(streets, colors="#8a8a8a", linewidths=0.35))
        inner = [geometry.boundary.difference(whole.boundary.buffer(0.0004)) for geometry in shapes]
        lines = [
            list(part.coords)
            for item in inner
            for part in getattr(item, "geoms", [item])
            if part.geom_type == "LineString"
        ]
        ax.add_collection(LineCollection(lines, colors=ORANGE, linewidths=1.5, zorder=4))
        spots = [
            change.filter_location
            for area in partition.superblocks
            if area.id.rpartition("_")[0] == key
            for change in area.modifications
        ]
        ax.scatter(
            [spot.lon for spot in spots],
            [spot.lat for spot in spots],
            s=12,
            color=BLUE,
            edgecolors="white",
            linewidths=0.6,
            zorder=5,
        )
        listing = []
        for number, (piece, geometry) in enumerate(zip(pieces, shapes, strict=True), start=1):
            facts = piece["properties"]
            place = max(getattr(geometry, "geoms", [geometry]), key=lambda part: part.area)
            place = maximum_inscribed_circle(place).interpolate(0)
            ax.text(
                place.x,
                place.y,
                str(number),
                ha="center",
                va="center",
                fontsize=7,
                fontweight="bold",
                color=INK,
                zorder=7,
                path_effects=[withStroke(linewidth=2.2, foreground="white")],
            )
            closures = facts["closures"]
            size = Say.number(facts["hectares"])
            detail = say("closure" if closures == 1 else "closures", size, closures)
            if not facts["needs_design"]:
                detail = say("empty", size)
            listing.append(f"{number}  {_piece_name(facts)}\n    {detail}")
        # The map fills the left of its panel, whatever its shape, and the list the right.
        height = max(north - south, (east - west) * stretch / 0.95) * 1.04
        ax.set_ylim((south + north - height) / 2, (south + north + height) / 2)
        ax.set_xlim(west - 0.01 * height, west + 1.62 * height / stretch)
        _map_axes(ax, south, north)
        _scale_bar(ax, 1000, "1 km")
        ax.text(
            0.645,
            0.97,
            "\n".join(listing),
            transform=ax.transAxes,
            ha="left",
            va="top",
            fontsize=5.8,
            linespacing=1.25,
        )
        districts = {name for item in pieces for name in item["properties"]["districts"]}
        order = sorted(districts, key=lambda name: ROMAN.index(name.removesuffix(". kerület")))
        names = say("and district").join(name.removesuffix(". kerület") for name in order)
        size = sum(item["properties"]["hectares"] for item in pieces)
        ax.set_title(
            say("areas" if len(districts) > 1 else "area", names, Say.number(size), len(pieces)),
            fontsize=8,
            loc="left",
            color=INK,
        )
    figure.legend(
        handles=[
            Line2D([], [], color=ORANGE, lw=1.6, label=say("line")),
            Line2D([], [], color="#474747", lw=1.2, label=say("edge")),
            Line2D([], [], color="#8a8a8a", lw=0.7, label=say("residential")),
            Line2D([], [], marker="o", color=BLUE, lw=0, markersize=4, label=say("a closure")),
            Patch(color=STEPS[0], alpha=0.5, label=say("neighbourhood")),
            Patch(color=CALM, label=say("hardly any")),
        ],
        loc="lower center",
        ncol=6,
        frameon=False,
        fontsize=7.5,
        handletextpad=0.5,
        columnspacing=1.4,
    )
    figure.subplots_adjust(left=0.01, right=0.99, top=0.975, bottom=0.035, wspace=0.03, hspace=0.1)
    for name, dpi in (("divisions-map.pdf", 300), ("divisions-map.png", 200)):
        figure.savefig(Say.folder / name, dpi=dpi, bbox_inches="tight", pad_inches=0.05)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument(
        "--divisions", type=Path, help="the .geojson that propose_divisions.py --apply writes"
    )
    parser.add_argument("--language", choices=("en", "hu"), default="en")
    args = parser.parse_args()
    Say.choose(args.language)
    with open(args.plan, "rb") as handle:
        saved = pickle.load(handle)
    if args.divisions:
        divisions = json.loads(args.divisions.read_text(encoding="utf-8"))
        division_maps(saved["partition"], saved["graph"], divisions)
    city_map(saved["partition"], saved["graph"])
    quarter_maps(saved["partition"], saved["graph"])


if __name__ == "__main__":
    main()
