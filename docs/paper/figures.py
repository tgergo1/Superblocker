"""Draw the paper's maps from a plan saved by ``backend/scripts/run_budapest.py plan``.

    python docs/paper/figures.py --plan runs/plan.pkl

Needs matplotlib, which the application itself does not use.
"""

from __future__ import annotations

import argparse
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
from shapely.geometry import shape

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

INK, MUTED, GRID = "#191919", "#666666", "#c2c2c2"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
CALM, STEPS = "#ececec", ("#9dc8f7", "#338ced", "#0f4a96")
MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
MAIN |= {f"{name}_link" for name in MAIN}

# Diverters the district built on Magdolna utca in October 2023, at Koszorú, Dankó and
# Lujza utca: (lat, lon) of the junction each one splits in OpenStreetMap. A label is a
# street name placed automatically, or (name, lat, lon, side) placed by hand.
BUILT = ((47.49007, 19.08034), (47.49032, 19.08314), (47.49140, 19.08579))
QUARTERS = (
    (
        "Magdolna quarter (district VIII)",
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
        "Belső-Erzsébetváros (district VII)",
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
            Patch(color=CALM, label="Already calm"),
            Patch(color=STEPS[0], label="1 to 3 closures"),
            Patch(color=STEPS[1], label="4 to 10 closures"),
            Patch(color=STEPS[2], label="More than 10 closures"),
            Line2D([], [], color="#474747", lw=0.8, label="Main road"),
        ],
        loc="upper right",
        frameon=False,
        fontsize=7.5,
    )
    figure.savefig(HERE / "figures" / "city-map.pdf", dpi=300, bbox_inches="tight", pad_inches=0.02)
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
        ax.set_title(title, fontsize=8.5, loc="left", color=INK)
    figure.legend(
        handles=[
            Line2D([], [], color="#474747", lw=2.4, label="Main road"),
            Line2D([], [], color="#b5b5b5", lw=1.0, label="Residential street"),
            Line2D([], [], marker="o", color=BLUE, lw=0, label="Planned filter"),
            Line2D([], [], marker="s", color=ORANGE, lw=0, label="Planned camera gate"),
            Line2D([], [], marker="D", color=AQUA, lw=0, label="Built in 2023"),
        ],
        loc="lower center",
        ncol=5,
        frameon=False,
        fontsize=7.5,
        handletextpad=0.5,
        columnspacing=1.4,
    )
    figure.subplots_adjust(left=0.01, right=0.99, top=0.93, bottom=0.09, wspace=0.04)
    figure.savefig(HERE / "figures" / "quarters-map.pdf", bbox_inches="tight", pad_inches=0.02)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        saved = pickle.load(handle)
    city_map(saved["partition"], saved["graph"])
    quarter_maps(saved["partition"], saved["graph"])


if __name__ == "__main__":
    main()
