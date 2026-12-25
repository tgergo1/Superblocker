"""Find the closures and shortcuts that depend on doubtful map data.

    OVERPASS_CACHE=... BOUNDARY_CACHE=... python scripts/check_map_data.py runs/plan.pkl \
        --roads data/roads.json --out runs/sites.csv

The plan holds on the map it was made from. This makes the map wrong in the ways it
can be wrong, one at a time, and searches again with the plan's closures in place:

    newer map      what mappers changed since the plan's map was downloaded; left out if the
                   plan's streets are the newer ones
    service roads  car parks, yards and alleys that the plan leaves out
    TomTom roads   roads that TomTom knows and OpenStreetMap does not
    gaps           streets that end within 30 m of another one with nothing between
    gates          gates without a word on who may pass, taken as shut, not open
    rough streets  unpaved or broken surfaces, driven at 15 km/h
    turn bans      junctions where the bans leave no way on: each way on in turn

A doubt that opens a shortcut or leaves a closure with nothing to stop is worth a
visit. The rest changes nothing in the plan. ``roads.json`` comes from
``fetch_open_data.py``. Takes about ten minutes on four cores.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import itertools
import json
import os
import pickle
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import run_budapest
import shapely
from shapely.geometry import LineString, Point, shape

from app.services.constraint.shortcut_solver import ShortcutSolver, Street, street
from app.services.importers import open_data
from app.services.importers.timetable_delay import load_configured_peak_delays
from app.services.network.car_access import GATES, car_access
from app.services.osm_service import get_street_network_graph
from app.services.parallel import spread

MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
MAIN |= {f"{name}_link" for name in MAIN}
STREETS = {"residential", "living_street", "unclassified"}
# Metres per degree around Budapest, for distances over a few streets.
EAST, NORTH = 75_300.0, 111_200.0
GAP_M = 30.0
# A street moved by less than this is the same street, drawn better.
MOVED_M = 8.0
ROUGH_KPH = 15
ROUGH_SURFACES = {
    *("unpaved", "ground", "dirt", "earth", "mud", "sand", "grass", "gravel", "fine_gravel"),
    *("pebblestone", "compacted", "rock"),
}
ROUGH_SMOOTHNESS = {"bad", "very_bad", "horrible", "very_horrible", "impassable"}
# New ways get ids that OpenStreetMap does not use.
FIRST_NEW_WAY, FIRST_NEW_NODE = 9_000_000_000_000, 9_500_000_000_000


@dataclass
class Doubt:
    """One thing to look at on site."""

    kind: str
    question: str
    lat: float
    lon: float
    # What the question is about, in metres; one point for a gate or a junction.
    places: list[tuple[float, float]] = field(default_factory=list)


def flat(points) -> np.ndarray:
    return np.asarray(points, dtype=float).reshape(-1, 2) * (EAST, NORTH)


def spot(point) -> tuple[int, int]:
    """A place to about 10 cm, to match the points of two downloads."""
    return round(point[0] * 1e6), round(point[1] * 1e6)


class Map:
    """The cached Overpass response, to be edited and turned into a street graph."""

    def __init__(self, elements: list[dict]) -> None:
        self.nodes = {item["id"]: dict(item) for item in elements if item["type"] == "node"}
        self.ways = {
            item["id"]: {**item, "nodes": list(item["nodes"]), "tags": dict(item["tags"])}
            for item in elements
            if item["type"] == "way"
        }
        self.at = {spot((n["lon"], n["lat"])): i for i, n in self.nodes.items()}
        self.doubts: dict[int, Doubt] = {}
        self.new_ways = itertools.count(FIRST_NEW_WAY)
        self._pieces: list[tuple[int, int, int]] = []
        self._tree: shapely.STRtree | None = None

    def place(self, node: int) -> tuple[float, float]:
        return self.nodes[node]["lon"], self.nodes[node]["lat"]

    def node_at(self, point) -> int | None:
        x, y = spot(point)
        return next(
            (
                self.at[x + dx, y + dy]
                for dx in (0, -1, 1)
                for dy in (0, -1, 1)
                if (x + dx, y + dy) in self.at
            ),
            None,
        )

    def add_node(self, point) -> int:
        node = FIRST_NEW_NODE + len(self.nodes)
        self.nodes[node] = {"type": "node", "id": node, "lon": point[0], "lat": point[1]}
        self.at[spot(point)] = node
        return node

    def join(self, point, reach_m: float) -> int | None:
        """The node at a point, put into the street that passes within reach if need be."""
        known = self.node_at(point)
        if known is not None:
            return known
        if self._tree is None:
            self._pieces = [
                (way["id"], a, b)
                for way in self.ways.values()
                for a, b in zip(way["nodes"], way["nodes"][1:], strict=False)
            ]
            ends = flat([[self.place(a), self.place(b)] for _way, a, b in self._pieces])
            self._tree = shapely.STRtree(shapely.linestrings(ends.reshape(-1, 2, 2)))
        here = Point(flat(point)[0])
        for index in self._tree.query(here, predicate="dwithin", distance=reach_m).tolist():
            way, a, b = self._pieces[index]
            nodes = self.ways[way]["nodes"]
            for i, pair in enumerate(itertools.pairwise(nodes)):
                if pair == (a, b):
                    node = self.add_node(point)
                    nodes.insert(i + 1, node)
                    return node
        return None

    def add_way(self, nodes: list[int], tags: dict, doubt: Doubt | None) -> None:
        way = next(self.new_ways)
        self.ways[way] = {"type": "way", "id": way, "nodes": nodes, "tags": tags}
        if doubt:
            doubt.places = [tuple(p) for p in flat([self.place(node) for node in nodes])]
            self.doubts[way] = doubt

    def graph(self):
        used = {node for way in self.ways.values() for node in way["nodes"]}
        elements = [self.nodes[node] for node in sorted(used)]
        elements += [way for way in self.ways.values() if len(way["nodes"]) > 1]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "overpass.json"
            path.write_text(json.dumps({"elements": elements}), encoding="utf-8")
            original = os.environ["OVERPASS_CACHE"]
            os.environ["OVERPASS_CACHE"] = str(path)
            try:
                run_budapest._patch_overpass()
                bbox, boundary = run_budapest._boundary()
                return asyncio.run(get_street_network_graph(bbox, boundary=boundary))
            finally:
                os.environ["OVERPASS_CACHE"] = original


def way_tags(road: dict) -> dict:
    """OpenStreetMap tags for a road of ``roads.json``."""
    tags = {"highway": road["class"]}
    if road["class"] in {"unknown", "track", "pedestrian"}:
        tags["highway"] = "service"
    if road["class"] == "track":
        tags["maxspeed"] = "10"
    if road["name"]:
        tags["name"] = road["name"]
    if road["backward"] == "closed" and road["forward"] != "closed":
        tags["oneway"] = "yes"
    elif road["forward"] == "closed" and road["backward"] != "closed":
        tags["oneway"] = "-1"
    access = road["backward"] if tags.get("oneway") == "-1" else road["forward"]
    meaning = {"destination": "destination", "permit": "permit", "closed": "no"}
    if access in meaning:
        tags["motor_vehicle"] = meaning[access]
    return tags


def label(road: dict) -> str:
    return road.get("name") or "a road without a name"


def add_roads(city: Map, roads: list[dict], barriers: dict, kind: str, question: str) -> None:
    """Join roads to the map where they meet a street of it or one another."""
    for road in roads:
        points = road["points"]
        nodes = []
        for i, point in enumerate(points):
            end = i in (0, len(points) - 1)
            node = city.join(point, 1.0) if end else city.node_at(point)
            node = city.add_node(point) if node is None else node
            tags = barriers.get(spot(point))
            if tags and "tags" not in city.nodes[node]:
                # A gate without a word on who may pass a yard is most likely shut.
                shut = {"motor_vehicle": "no"} if tags.get("barrier") in GATES else {}
                city.nodes[node]["tags"] = {**shut, **tags}
            if not nodes or node != nodes[-1]:
                nodes.append(node)
        middle = LineString(points).interpolate(0.5, normalized=True)
        doubt = Doubt(kind, question.format(label(road)), middle.y, middle.x)
        if len(nodes) > 1:
            city.add_way(nodes, way_tags(road), doubt)


def with_newer_map(city: Map, record: dict) -> None:
    """Bring the streets up to date with the newer download."""
    known: dict[frozenset, tuple[dict, bool]] = {}
    newer = [road for road in record["roads"] if road["source"] == "OpenStreetMap"]
    lines = shapely.STRtree([LineString(flat(road["points"])) for road in newer])
    for road in newer:
        ids = [city.node_at(point) for point in road["points"]]
        for a, b in itertools.pairwise(ids):
            if a is not None and b is not None:
                known.setdefault(frozenset((a, b)), (road, True) if a < b else (road, False))
    old_lines = shapely.STRtree(
        [LineString(flat([city.place(n) for n in way["nodes"]])) for way in city.ways.values()]
    )

    def change(way: dict, a: int, b: int) -> tuple[tuple[str, str], ...]:
        """Tags that the piece of street from a to b has now and did not have."""
        tags = way["tags"]
        if tags["highway"] not in STREETS | MAIN or tags.get("junction"):
            return ()
        found = known.get(frozenset((a, b)))
        if found is None:
            middle = Point(flat([city.place(a), city.place(b)]).mean(axis=0))
            if lines.query(middle, predicate="dwithin", distance=MOVED_M).size:
                return ()
            return (("motor_vehicle", "no"),)
        road, up = found
        changes = {}
        if road["class"] in {"service", "track", "pedestrian", "unknown"}:
            changes["motor_vehicle"] = "no"
        elif (road["class"] in MAIN) != (tags["highway"] in MAIN):
            changes["highway"] = road["class"]
        along = road["forward"], road["backward"]
        if up != (a < b):
            along = along[::-1]
        old = car_access(tags).value
        direction = {"yes": 1, "true": 1, "1": 1, "-1": -1}.get(tags.get("oneway", "no"), 0)
        now = 0 if (along[0] == "closed") == (along[1] == "closed") else 1
        now = -1 if now and along[0] == "closed" else now
        if old != "closed" and direction != now:
            changes["oneway"] = {0: "no", 1: "yes", -1: "-1"}[now]
        access = along[0] if now >= 0 else along[1]
        if access != old and not (access == "open" and old == "closed" and tags.get("psv")):
            meaning = {"open": "yes", "closed": "no"}
            changes.setdefault("motor_vehicle", meaning.get(access, access))
        return tuple(sorted(changes.items()))

    for way in list(city.ways.values()):
        nodes = way["nodes"]
        runs: list[tuple[tuple, list[int]]] = []
        for a, b in itertools.pairwise(nodes):
            tags = change(way, a, b)
            if runs and runs[-1][0] == tags:
                runs[-1][1].append(b)
            else:
                runs.append((tags, [a, b]))
        if all(not tags for tags, _run in runs):
            continue
        del city.ways[way["id"]]
        for tags, run in runs:
            if not tags and way["id"] not in city.ways:
                city.ways[way["id"]] = {**way, "nodes": run}
                continue
            changes = dict(tags)
            lon, lat = city.place(run[len(run) // 2])
            text = ", ".join(f"{key} is now {value}" for key, value in changes.items())
            question = f"{way['tags'].get('name', 'Street')}: {text} since the plan"
            merged = {**way["tags"], **changes}
            if "motor_vehicle" in changes:
                for tag in ("motorcar", "vehicle", "access"):
                    merged.pop(tag, None)
            city.add_way(run, merged, Doubt("newer map", question, lat, lon) if tags else None)

    fresh = []
    for road in newer:
        if road["class"] in STREETS | MAIN:
            middle = LineString(flat(road["points"])).interpolate(0.5, normalized=True)
            if not old_lines.query(middle, predicate="dwithin", distance=MOVED_M).size:
                fresh.append(road)
    add_roads(city, fresh, {}, "newer map", "{}: new on the map, or opened to cars, since the plan")


def with_byways(city: Map, record: dict, source: str) -> None:
    """Add open service roads and tracks, or the roads only TomTom has."""
    barriers = {spot((b["lon"], b["lat"])): b["tags"] for b in record["barriers"]}
    if source == "TomTom":
        chosen = [road for road in record["roads"] if road["source"] == source]
        text = "Does {} exist, and can cars drive through?"
        add_roads(city, chosen, barriers, "TomTom roads", text)
        return
    chosen = [
        road
        for road in record["roads"]
        if road["source"] == source
        and road["class"] in {"service", "track"}
        and road["subclass"] not in {"parking_aisle", "driveway"}
        and "open" in (road["forward"], road["backward"])
    ]
    text = "Can cars drive through the yard, car park or alley ({})?"
    add_roads(city, chosen, barriers, "service roads", text)


def with_gaps_closed(city: Map, record: dict) -> None:
    """Join street ends to the nearest other street when nothing stands between."""
    streets = [road for road in record["roads"] if road["class"] in STREETS | MAIN]
    lines = [LineString(flat(road["points"])) for road in streets]
    tree = shapely.STRtree(lines)
    solid = [
        shapely.transform(shapely.from_wkt(text), lambda c: c * (EAST, NORTH))
        for text in record["obstacles"]
    ]
    walls = shapely.STRtree(solid)
    for end in record["street_ends"]:
        start = city.node_at(end)
        if start is None:
            continue
        here = Point(flat(end)[0])
        links = []
        for index in tree.query(here, predicate="dwithin", distance=GAP_M).tolist():
            if here.distance(lines[index]) < 0.5:
                continue  # its own street
            there = lines[index].interpolate(lines[index].project(here))
            links.append((here.distance(there), index, there))
        for metres, index, there in sorted(links, key=lambda item: item[:2])[:1]:
            link = LineString([here, there])
            if walls.query(link, predicate="intersects").size:
                continue
            point = (there.x / EAST, there.y / NORTH)
            node = city.join(point, 1.0)
            if node is None or node == start:
                continue
            question = (
                f"Is there a way for cars over the {metres:.0f} m between the end of a street "
                f"and {label(streets[index])}?"
            )
            tags = {"highway": "residential"}
            city.add_way([start, node], tags, Doubt("gaps", question, end[1], end[0]))


def with_gates_shut(city: Map) -> None:
    for number, node in enumerate(city.nodes.values()):
        tags = node.get("tags") or {}
        if tags.get("barrier") not in GATES or any(
            tag in tags for tag in ("motorcar", "motor_vehicle", "vehicle", "access")
        ):
            continue
        node["tags"] = {**tags, "motor_vehicle": "no"}
        question = f"Is the {tags['barrier'].replace('_', ' ')} on this street shut to cars?"
        city.doubts[-1 - number] = Doubt("gates", question, node["lat"], node["lon"])


def with_rough_streets_slow(city: Map) -> None:
    for way in city.ways.values():
        tags = way["tags"]
        rough = tags.get("surface") in ROUGH_SURFACES or tags.get("smoothness") in ROUGH_SMOOTHNESS
        if rough and tags["highway"] in STREETS:
            state = tags["surface"] if tags.get("surface") in ROUGH_SURFACES else "broken"
            question = f"{tags.get('name', 'Street')} ({state}): do cars cut through at speed?"
            tags["maxspeed"] = str(ROUGH_KPH)
            lon, lat = city.place(way["nodes"][len(way["nodes"]) // 2])
            places = [tuple(p) for p in flat([city.place(node) for node in way["nodes"]])]
            city.doubts[way["id"]] = Doubt("rough streets", question, lat, lon, places)


def impossible_bans(graph) -> tuple[list, dict[int, list]]:
    """Every usable turn ban, and those at junctions where they leave no way on."""
    every: list = []
    sort_out = open_data._without_dead_ends
    open_data._without_dead_ends = lambda rules, _graph: every.extend(rules) or rules
    try:
        path = os.environ["TURN_RESTRICTIONS_PATH"]
        open_data.match_turn_restrictions(open_data.read_turn_restriction_rows(path), graph)
    finally:
        open_data._without_dead_ends = sort_out
    good = sort_out(every, graph)
    kept = {id(rule) for rule in good}
    wrong = defaultdict(list)
    for rule in every:
        if id(rule) not in kept:
            wrong[rule.via_node_id].append(rule)
    return good, wrong


def solver_for(graph, bans, delays) -> ShortcutSolver:
    main = set()
    for u, v, edge in graph.edges(data=True):
        kind = edge.get("highway")
        if (kind[0] if isinstance(kind, list) else kind) in MAIN:
            main.add((u, v))
    return ShortcutSolver(graph, main, turn_restrictions=bans, peak_delays=delays)


def line_of(graph, u: int, v: int, data: dict) -> LineString:
    shape = data.get("geometry")
    if shape is None:
        return LineString(flat([(graph.nodes[n]["x"], graph.nodes[n]["y"]) for n in (u, v)]))
    return LineString(flat(shape.coords))


def closed_streets(graph, closures: list) -> dict[Street, list[int]]:
    """The street of ``graph`` that each closure, a point and its OSM ways, stands on."""
    streets, lines, ways = [], [], []
    for u, v, data in graph.edges(data=True):
        if u != v and (u < v or not graph.has_edge(v, u)):
            streets.append(street(u, v))
            lines.append(line_of(graph, u, v, data))
            ids = data.get("osmid")
            ways.append(set(ids if isinstance(ids, list) else [ids]))
    tree = shapely.STRtree(lines)
    found = defaultdict(list)
    for number, (place, names) in enumerate(closures):
        near = tree.query(place, predicate="dwithin", distance=5.0).tolist()
        near = near or [int(tree.nearest(place))]
        best = min(near, key=lambda i: (not names & ways[i], lines[i].distance(place)))
        found[streets[best]].append(number)
    return found


def standing_places(graph, closures: list) -> list[tuple[Point, set[int]]]:
    """The middle of the street that each closure of the plan shuts, and its ways."""
    found = []
    for item in closures:
        data = min(graph[item.u][item.v].values(), key=lambda data: data["length"])
        ids = data["osmid"]
        middle = line_of(graph, item.u, item.v, data).interpolate(0.5, normalized=True)
        found.append((middle, set(ids if isinstance(ids, list) else [ids])))
    return found


def on_streets(doubts: dict[int, Doubt], ways: set[int]) -> dict[int, Doubt]:
    """The doubts about these ways, and all about points, which have negative numbers.

    The newer map reaches beyond the city, so some of its ways are not in the graph.
    """
    return {number: doubt for number, doubt in doubts.items() if number < 0 or number in ways}


def survey(name: str, city: Map | None, graph, closures: list, bans=None, doubts=None):
    """Doubts of one kind that matter, with what they do to the plan."""
    if city is not None:
        graph = city.graph()
        doubts = city.doubts
    bans = open_data.load_configured_turn_restrictions(graph) if bans is None else bans
    solver = solver_for(graph, bans, load_configured_peak_delays(graph))
    closed = closed_streets(graph, closures)
    left, idle = solver.review(closed)
    ways: dict[Street, set[int]] = defaultdict(set)
    for u, v, data in graph.edges(data=True):
        ids = data.get("osmid")
        ways[street(u, v)] |= set(ids if isinstance(ids, list) else [ids])
    if city is not None:
        doubts = on_streets(doubts, set().union(*ways.values()))
    return {
        "name": name,
        "doubts": doubts,
        "left": [
            (
                item.saving_seconds,
                [ways[s] for s in item.streets],
                [(graph.nodes[n]["x"], graph.nodes[n]["y"]) for n in item.path],
            )
            for item in left
        ],
        "idle": sorted(number for s in idle for number in closed[s]),
        "missing": len(closures) - sum(len(items) for items in closed.values()),
    }


def street_lines(graph) -> dict[Street, LineString]:
    return {
        street(u, v): line_of(graph, u, v, data) for u, v, data in graph.edges(data=True) if u != v
    }


def sites(result: dict, planned: dict, streets: dict, reasons: dict[int, set[Street]]):
    """The doubts of one survey that would change the plan, largest effect first.

    A shortcut may cross several doubtful places. The place that explains most of
    those still unexplained comes first, so that the list stays short.
    """
    doubts = result["doubts"]
    effect: dict[int, tuple[list, list]] = defaultdict(lambda: ([], []))
    open_now = [
        (saving, set().union(*ways) & set(doubts), path) for saving, ways, path in result["left"]
    ]
    if result["name"] == "turn bans":
        only = next(iter(doubts))
        open_now = [(saving, {only}, path) for saving, _ways, path in open_now]
    unexplained = sum(1 for _saving, places, _path in open_now if not places)
    waiting = [item for item in open_now if item[1]]
    while waiting:
        count = Counter(place for _saving, places, _path in waiting for place in places)
        place = max(sorted(count), key=count.get)
        effect[place][0].extend(item for item in waiting if place in item[1])
        waiting = [item for item in waiting if place not in item[1]]

    lines = {
        key: LineString(doubt.places)
        if len(doubt.places) > 1
        else Point(*flat((doubt.lon, doubt.lat)))
        for key, doubt in doubts.items()
    }
    keys = sorted(lines)
    tree = shapely.STRtree([lines[key] for key in keys])
    for number in sorted(set(result["idle"]) - set(planned["idle"])):
        on_route = Counter()
        for item in reasons.get(number, ()):
            line = streets[item]
            for index in tree.query(line, predicate="dwithin", distance=1.0).tolist():
                shared = line.buffer(1.0).intersection(lines[keys[index]])
                if shared.geom_type == "Point" or shared.length > 5.0:
                    on_route[keys[index]] += 1 + shared.length
        if result["name"] == "turn bans":
            on_route[next(iter(doubts))] += 1
        if on_route:
            effect[max(sorted(on_route), key=on_route.get)][1].append(number)
        else:
            unexplained += 1
    return [(doubts[key], *found) for key, found in effect.items()], unexplained


def reasons_for(numbers: set[int], graph, closures: list, bans) -> dict[int, set[Street]]:
    """The streets of the shortcuts that each of these closures alone stops today."""
    solver = solver_for(graph, bans, load_configured_peak_delays(graph))
    closed = closed_streets(graph, closures)
    block_of = {item: block for block in solver.blocks for item in block.streets}
    found = {}
    for here, there in closed.items():
        if not numbers & set(there):
            continue
        others = set(closed) - {here}
        block = block_of[here]
        shut = {i for i, item in enumerate(block.streets) if item in others}
        routes = {s for item in solver._shortcuts(block, shut) for s in item.streets}
        found.update(dict.fromkeys(there, routes))
    return found


def rows_for(found: list, record: dict, partition, closures: list) -> list[dict]:
    from app.services.design.pilot_plan import trial_cost

    areas = [(area.id, shape(area.geometry)) for area in partition.superblocks]
    rank = {item.superblock_id: item.rank for item in partition.pilot_plan.candidates}
    named = [road for road in record["roads"] if road["name"]]
    tree = shapely.STRtree([LineString(flat(road["points"])) for road in named])

    districts = [
        (name, shapely.from_wkt(text))
        for name, text in record["quarters"]
        if name.endswith("kerület")
    ]
    rows = []
    for doubt, opened, idle in found:
        here = Point(doubt.lon, doubt.lat)
        costs = sum(trial_cost(closures[number]) for number in idle)
        inside = next((name for name, area in areas if area.covers(here)), "")
        rows.append(
            {
                "doubt": doubt.kind,
                "question": doubt.question,
                "near": named[tree.nearest(Point(*flat((doubt.lon, doubt.lat))))]["name"],
                "district": next((name for name, area in districts if area.covers(here)), ""),
                "lat": round(doubt.lat, 5),
                "lon": round(doubt.lon, 5),
                "shortcuts_that_would_open": len(opened),
                "largest_saving_s": round(max((item[0] for item in opened), default=0)),
                "closures_not_needed": len(idle),
                "their_streets": "; ".join(sorted({closures[n].name or "?" for n in idle})),
                "their_trial_cost_eur": round(costs),
                "area": inside,
                "pilot_rank": rank.get(inside, ""),
                "map": f"https://www.openstreetmap.org/?mlat={doubt.lat:.5f}&mlon={doubt.lon:.5f}"
                f"#map=19/{doubt.lat:.5f}/{doubt.lon:.5f}",
            }
        )
    rows.sort(
        key=lambda row: (
            -row["shortcuts_that_would_open"],
            -row["their_trial_cost_eur"],
            row["question"],
        )
    )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--roads", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument(
        "--reuse", action="store_true", help="list the sites again from the last run's results"
    )
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        stored = pickle.load(handle)
    today, partition = stored["graph"], stored["partition"]
    closures = [item for area in partition.superblocks for item in area.modifications]
    record = json.loads(args.roads.read_text(encoding="utf-8"))
    streets = json.loads(Path(os.environ["OVERPASS_CACHE"]).read_text(encoding="utf-8"))
    raw = streets["elements"]

    edits = {
        "newer map": lambda city: with_newer_map(city, record),
        "service roads": lambda city: with_byways(city, record, "OpenStreetMap"),
        "TomTom roads": lambda city: with_byways(city, record, "TomTom"),
        "gaps": lambda city: with_gaps_closed(city, record),
        "gates": with_gates_shut,
        "rough streets": with_rough_streets_slow,
    }
    newest = max(road["updated"] for road in record["roads"])
    if newest <= streets.get("osm3s", {}).get("timestamp_osm_base", ""):
        # The plan's own streets are the newer map (update_streets.py).
        del edits["newer map"]
    places = standing_places(today, closures)
    good, wrong = impossible_bans(today)
    jobs: list[tuple] = [("as planned", None, None), *((name, None, None) for name in edits)]
    for via, rules in sorted(wrong.items()):
        for ban in rules:
            others = [rule for rule in rules if rule is not ban]
            jobs.append(("turn bans", via, good + others))

    def work(job):
        name, via, bans = job
        if name in edits:
            city = Map(raw)
            edits[name](city)
            return survey(name, city, None, places)
        doubts = {}
        if via is not None:
            node = today.nodes[via]
            question = "Which turns are allowed here? The map bans every way on."
            doubts = {via: Doubt(name, question, node["y"], node["x"])}
        return survey(name, None, today, places, bans, doubts)

    saved = args.out.with_suffix(".pkl")
    if args.reuse:
        results = pickle.loads(saved.read_bytes())
    else:
        results = list(spread(work, jobs, args.workers))
        saved.write_bytes(pickle.dumps(results))
    planned = results[0]
    print(f"as planned: {len(planned['left'])} shortcuts, {len(planned['idle'])} idle closures")
    changed = {n for item in results[1:] for n in item["idle"]} - set(planned["idle"])
    reasons = reasons_for(changed, today, places, good)
    lines = street_lines(today)
    # Several ways on were tried at each junction with impossible bans.
    found, unexplained = [], Counter()
    for result in results[1:]:
        here, missing = sites(result, planned, lines, reasons)
        found += here
        unexplained[result["name"]] += missing
    rows = rows_for(found, record, partition, closures)
    print("effects without a place:", dict(+unexplained))
    with open(args.out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    counts = Counter(row["doubt"] for row in rows)
    print(f"{len(rows)} sites: " + ", ".join(f"{n} {kind}" for kind, n in counts.most_common()))


if __name__ == "__main__":
    main()
