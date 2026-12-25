"""Propose lines that divide the very large areas of a plan into neighbourhoods.

    python scripts/propose_divisions.py runs/plan.pkl --roads data/roads.json \
        --out runs/divisions.geojson
    python scripts/propose_divisions.py runs/plan.pkl --apply runs/divisions.geojson \
        --out runs/divided.pkl

An area is everything between main roads, so where no main road crosses a forest, an
airport or the river, it can be thousands of hectares. This cuts each area over
``--limit`` hectares along lines that people already know: the borders of the city's
official quarters and the middle of a river. A piece that is still too large is cut
in the open land between its built-up parts. Pieces are then joined again where

    * a shortcut of today crosses the line, because both sides need their closures
      at the same time, or
    * many streets cross it, or one side is too small to stand alone.

No line closes a street or changes a closure. They only say which closures belong
together. ``roads.json`` comes from ``fetch_open_data.py``. Once somebody who knows
the city has approved the lines, ``--apply`` puts them into a plan. It also writes
them again beside the plan, with the closures that each piece has there.
"""

from __future__ import annotations

import argparse
import itertools
import json
import pickle
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import shapely
from check_map_data import EAST, MAIN, NORTH, flat, solver_for
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union

from app.models.schemas import CellKind
from app.services.constraint.shortcut_solver import Street, street
from app.services.importers.open_data import load_configured_turn_restrictions
from app.services.importers.population import load_configured_population
from app.services.importers.timetable_delay import load_configured_peak_delays

HECTARE = 10_000.0
# Streets this close together belong to the same built-up part.
SAME_PART_M = 200.0
# A part needs this much street to be a neighbourhood of its own.
LEAST_STREET_M = 2_000.0
# Pieces are joined over a line that more streets than this cross, or if one of them
# is smaller than this.
MANY_STREETS = 8
SMALL_HA, SMALL_KM = 60.0, 1.5
# With less street than this, in all or per hectare, and no closure there is nothing
# to design.
FEW_STREETS_KM, FEW_STREETS_M_PER_HA = 3.0, 8.0


def metres(geometry: BaseGeometry) -> BaseGeometry:
    return shapely.transform(geometry, lambda points: points * (EAST, NORTH))


def degrees(geometry: BaseGeometry) -> BaseGeometry:
    return shapely.transform(geometry, lambda points: points / (EAST, NORTH))


def parts(geometry: BaseGeometry) -> list[BaseGeometry]:
    return [item for item in getattr(geometry, "geoms", [geometry]) if item.area > HECTARE]


def between_built_up(piece: BaseGeometry, lines: list[LineString]) -> list[BaseGeometry]:
    """Cut the built-up parts of a piece off the open land around, and from each other."""
    points, metres_of_street = [], 0.0
    for line in lines:
        along = np.arange(0.0, line.length + 40.0, 40.0)
        points += [line.interpolate(min(at, line.length)).coords[0] for at in along]
        metres_of_street += line.length
    if not points:
        return [piece]
    places = np.array(points)
    pairs = cKDTree(places).query_pairs(SAME_PART_M, output_type="ndarray")
    joined = csr_matrix((np.ones(len(pairs)), pairs.T), shape=(len(places),) * 2)
    _count, group = connected_components(joined, directed=False)
    size = np.bincount(group) * metres_of_street / len(places)
    built = [number for number in range(size.size) if size[number] >= LEAST_STREET_M]
    if not built:
        return [piece]
    large = np.isin(group, built)
    places, group = places[large], group[large]
    cells = list(shapely.voronoi_polygons(shapely.MultiPoint(places), extend_to=piece).geoms)
    order = shapely.STRtree(cells).query(shapely.points(places), predicate="intersects")
    owner = dict(zip(order[1].tolist(), group[order[0]].tolist(), strict=True))
    found = []
    for number in built:
        whole = unary_union([cells[cell] for cell, at in owner.items() if at == number])
        near = shapely.MultiPoint(places[group == number]).buffer(SAME_PART_M)
        found += parts(whole.intersection(near).intersection(piece))
    return found + parts(piece.difference(unary_union(found)))


class Area:
    """One large area cut into pieces, and what links them."""

    def __init__(self, geometry, pieces, streets, shortcuts, homes) -> None:
        self.pieces = pieces
        self.tree = shapely.STRtree(pieces)
        self.whole = geometry
        ends = {node: xy for (u, v), line in streets.items() for node, xy in self._ends(u, v, line)}
        self.place = {node: int(self.tree.nearest(Point(xy))) for node, xy in ends.items()}
        self.km: Counter = Counter()
        self.links: dict[frozenset, set[Street]] = defaultdict(set)
        for (u, v), line in streets.items():
            for node in (u, v):
                self.km[self.place[node]] += line.length / 2000.0
            if self.place[u] != self.place[v]:
                self.links[frozenset((self.place[u], self.place[v]))].add((u, v))
        self.shared: Counter = Counter()
        for item in shortcuts:
            crossed = {
                frozenset((self.place[u], self.place[v]))
                for u, v in item.streets
                if (u, v) in streets and self.place[u] != self.place[v]
            }
            self.shared.update(crossed)
        points, people = homes
        point, piece = self.tree.query(shapely.points(points), predicate="intersects")
        self.people = np.bincount(piece, weights=people[point], minlength=len(pieces))
        self.groups = {number: {number} for number in range(len(pieces))}

    @staticmethod
    def _ends(u: int, v: int, line: LineString):
        first, last = line.coords[0], line.coords[-1]
        return ((u, first), (v, last))

    def size(self, group: int) -> float:
        return sum(self.pieces[item].area for item in self.groups[group]) / HECTARE

    def street_km(self, group: int) -> float:
        return sum(self.km[item] for item in self.groups[group])

    def between(self, table, a: int, b: int) -> int:
        keys = (frozenset(pair) for pair in itertools.product(self.groups[a], self.groups[b]))
        found = (table.get(key, 0) for key in keys)
        return sum(item if isinstance(item, int) else len(item) for item in found)

    def shape(self, group: int) -> BaseGeometry:
        return unary_union([self.pieces[item] for item in self.groups[group]])

    def border(self, a: int, b: int) -> float:
        return self.shape(a).buffer(0.5).intersection(self.shape(b).buffer(0.5)).area

    def join(self, limit: float) -> None:
        """Undo the lines that would not work, worst first."""
        while True:
            best = None
            for a, b in itertools.combinations(sorted(self.groups), 2):
                border = self.border(a, b)
                shortcuts = self.between(self.shared, a, b)
                if border < 5.0 or (not shortcuts and self.size(a) + self.size(b) > limit):
                    continue
                least = min(self.size(a), self.size(b))
                streets = self.between(self.links, a, b)
                short = min(self.street_km(a), self.street_km(b)) < SMALL_KM
                if shortcuts:
                    score = (3, shortcuts)
                elif streets and (streets > MANY_STREETS or least < SMALL_HA or short):
                    score = (2, streets / (least + 1.0))
                elif least < SMALL_HA:
                    score = (1, border / (least + 1.0))
                else:
                    continue
                if best is None or score > best[0]:
                    best = (score, a, b)
            if best is None:
                return
            self.groups[best[1]] |= self.groups.pop(best[2])


def divide(superblock, streets, shortcuts, homes, record, limit) -> Area:
    whole = metres(shape(superblock.geometry)).buffer(0)
    near = whole.buffer(5.0)
    lines = [metres(shapely.from_wkt(text)).boundary for _name, text in record["quarters"]]
    lines += [metres(shapely.from_wkt(text)) for text in record["rivers"]]
    cuts = [line.intersection(near) for line in lines if line.intersects(near)]
    pieces = [
        piece
        for piece in polygonize(unary_union([whole.boundary, *cuts]))
        if piece.area > 100.0 and whole.contains(piece.representative_point())
    ]
    inside = {
        key: line
        for key, line in streets.items()
        if whole.covers(line.interpolate(0.5, normalized=True))
    }
    # The shortcut that crosses a line may need two neighbours that are too large
    # together, so look for a better line in the open land around them.
    first = Area(whole, pieces, inside, shortcuts, homes)
    first.join(limit)
    final = []
    for group in first.groups:
        piece = first.shape(group)
        if first.size(group) <= limit:
            final.append(piece)
            continue
        own = [line for line in inside.values() if piece.covers(line.centroid)]
        final += between_built_up(piece, own)
    area = Area(whole, final, inside, shortcuts, homes)
    area.join(limit)
    return area


def describe(area: Area, group: int, superblock, record, names) -> dict:
    piece = area.shape(group)
    shares = []
    for name, text in record["quarters"]:
        quarter = metres(shapely.from_wkt(text))
        if quarter.intersects(piece):
            shares.append((quarter.intersection(piece).area / piece.area, name))
    shares.sort(reverse=True)
    quarters = [name for share, name in shares if share > 0.1 and not name.endswith("kerület")]
    districts = [name for share, name in shares if share > 0.1 and name.endswith("kerület")]
    closures = [
        item
        for item in superblock.modifications
        if piece.buffer(1.0).covers(
            Point(flat((item.filter_location.lon, item.filter_location.lat))[0])
        )
    ]
    longest: Counter = Counter()
    for (u, v), (name, length) in names.items():
        if group in area.groups and area.place.get(u) in area.groups[group] and v in area.place:
            longest[name] += length
    km, hectares = area.street_km(group), area.size(group)
    built_up = km >= FEW_STREETS_KM and km * 1000.0 / hectares >= FEW_STREETS_M_PER_HA
    return {
        "area": superblock.id,
        "quarters": quarters,
        "districts": districts,
        "main_streets": [name for name, _length in longest.most_common(3)],
        "hectares": round(hectares),
        "street_km": round(km, 1),
        "residents": round(sum(area.people[item] for item in area.groups[group])),
        "closures": len(closures),
        "needs_design": bool(closures) or built_up,
    }


def apply(partition, approved: dict):
    """The plan with the approved pieces in place of the areas that they divide.

    Pieces with nothing to design are open land or water and no longer count.
    """
    pieces = [shape(feature["geometry"]) for feature in approved["features"]]
    areas = []
    for area in partition.superblocks:
        whole = shape(area.geometry)
        inside = [
            index
            for index, piece in enumerate(pieces)
            if whole.covers(piece.representative_point())
        ]
        if not inside:
            areas.append(area)
            continue
        closures = defaultdict(list)
        for item in area.modifications:
            spot = Point(item.filter_location.lon, item.filter_location.lat)
            closures[min(inside, key=lambda index: pieces[index].distance(spot))].append(item)
        for number, index in enumerate(inside, start=1):
            facts = approved["features"][index]["properties"]
            facts |= {"area": f"{area.id}_{number}", "closures": len(closures[index])}
            if closures[index] or facts["needs_design"]:
                changes = {
                    "id": facts["area"],
                    "geometry": mapping(pieces[index]),
                    "area_hectares": metres(pieces[index]).area / HECTARE,
                    "modifications": closures[index],
                    "cell_kind": CellKind.SUPERBLOCK
                    if closures[index]
                    else CellKind.NATURALLY_CALM,
                }
                areas.append(area.model_copy(update=changes))
    return partition.model_copy(update={"superblocks": areas, "total_superblocks": len(areas)})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--roads", type=Path)
    what.add_argument("--apply", type=Path, help="approved lines to put into the plan")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--limit", type=float, default=1_000.0, help="hectares")
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        stored = pickle.load(handle)
    graph, partition = stored["graph"], stored["partition"]
    if args.apply:
        approved = json.loads(args.apply.read_text(encoding="utf-8"))
        stored["partition"] = apply(partition, approved)
        args.out.write_bytes(pickle.dumps(stored))
        text = json.dumps(approved, ensure_ascii=False)
        args.out.with_suffix(".geojson").write_text(text, encoding="utf-8")
        print(f"{len(partition.superblocks)} areas, now {len(stored['partition'].superblocks)}")
        return
    record = json.loads(args.roads.read_text(encoding="utf-8"))
    streets, names = {}, {}
    for u, v, data in graph.edges(data=True):
        kind = data["highway"][0] if isinstance(data["highway"], list) else data["highway"]
        if u == v or kind in MAIN or street(u, v) in streets:
            continue
        a, b = street(u, v)
        ends = [(graph.nodes[node]["x"], graph.nodes[node]["y"]) for node in (a, b)]
        streets[a, b] = LineString(flat(ends))
        if data.get("name"):
            name = data["name"][0] if isinstance(data["name"], list) else data["name"]
            names[a, b] = (name, data["length"])
    bans = load_configured_turn_restrictions(graph)
    shortcuts = solver_for(graph, bans, load_configured_peak_delays(graph)).find()
    people = load_configured_population(partition.bbox)
    homes = flat(np.column_stack([people.lon, people.lat])), people.residents

    features = []
    large = [item for item in partition.superblocks if item.area_hectares > args.limit]
    for superblock in sorted(large, key=lambda item: -item.area_hectares):
        area = divide(superblock, streets, shortcuts, homes, record, args.limit)
        crossed = sum(
            area.between(area.shared, a, b) for a, b in itertools.combinations(area.groups, 2)
        )
        linked = sum(
            area.between(area.links, a, b) for a, b in itertools.combinations(area.groups, 2)
        )
        print(
            f"\n{superblock.id}: {superblock.area_hectares:.0f} ha into {len(area.groups)};"
            f" {linked} streets and {crossed} shortcuts cross the lines"
        )
        for group in sorted(area.groups, key=lambda item: -area.size(item)):
            facts = describe(area, group, superblock, record, names)
            print("  ", json.dumps(facts, ensure_ascii=False))
            geometry = degrees(area.shape(group).simplify(3.0))
            features.append(
                {
                    "type": "Feature",
                    "properties": facts,
                    "geometry": mapping(shapely.set_precision(geometry, 1e-6)),
                }
            )
    collection = {"type": "FeatureCollection", "features": features}
    args.out.write_text(json.dumps(collection, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
