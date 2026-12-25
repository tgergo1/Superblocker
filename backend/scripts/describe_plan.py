"""Write a plan out street by street: every neighbourhood, every closure and why it is there.

    python scripts/describe_plan.py runs/plan.pkl --roads data/roads.json \
        --sites runs/sites.csv --out runs/plan-book

The plan itself only knows junction numbers. This turns it into what somebody needs who
stands in the street: the closed street, the two cross streets, how far from the corner,
which cut-through it stops, which streets hang on a gate, what to check and what to count.
Neighbourhoods get a code from their district and their place in it, such as VIII-04, and
closures a number within the neighbourhood.

Writes ``book.json`` for ``docs/plan-book/make_book.py``, and the same content as
``closures.csv``, ``neighbourhoods.csv``, ``closures.geojson`` and
``neighbourhoods.geojson``. ``roads.json`` comes from ``fetch_open_data.py`` and
``sites.csv`` from ``check_map_data.py``. Takes about a minute.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import pickle
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx
import numpy as np
import shapely
from check_map_data import EAST, MAIN, NORTH, flat, solver_for
from shapely.geometry import LineString, Point, mapping, shape

from app.models.schemas import VehicleClass
from app.services.constraint.shortcut_solver import MISSING_MAIN_ROUTE_S, Street, street
from app.services.design.pilot_plan import build_cost, trial_cost
from app.services.importers.open_data import load_configured_turn_restrictions
from app.services.importers.population import load_configured_population
from app.services.importers.timetable_delay import load_configured_peak_delays
from app.services.network.car_access import CarAccess, car_access
from app.services.network.parallel_streets import separate_streets, street_line
from app.services.network.turn_graph import TurnGraphBuilder, edge_allows_vehicle

ROMAN = "I II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI XVII XVIII XIX XX XXI XXII XXIII"
ROMAN = ROMAN.split()
KINDS = {"bus_gate": "bus gate", "camera_gate": "resident gate"}
NO_NAME = "a street without a name"
# How far to follow a street to its next named corner.
NEXT_CORNER_M = 600.0
# After the closures, a route this close to being worth it is a street to count.
NEARLY_WORTH_IT_S = -15.0
# A main road this close to a neighbourhood's edge bounds it.
BESIDE_M = 25.0
# Streets that stay joined get one colour; this many are enough to tell neighbours apart.
POCKET_COLOURS = 4
CLOSE_M = 80.0
# Neighbourhoods are numbered in rows of this height, from the north-west.
ROW_M = 900.0
SMALL_MAIN = {name for name in MAIN if name.endswith("_link")}
# The first stage is this many pilots. Each later one ends when this share of the
# residents on a street with a shortcut has been relieved.
PILOTS = 5
STAGE_SHARES = (0.5, 0.8, 1.01)


def names_of(data: dict) -> list[str]:
    value = data.get("name")
    return list(value) if isinstance(value, list) else [value] if value else []


def road_number(data: dict) -> list[str]:
    value = data.get("ref")
    return [f"road {value[0] if isinstance(value, list) else value}"] if value else []


def kind_of(data: dict) -> str:
    value = data.get("highway")
    return value[0] if isinstance(value, list) else value


def residents_pass(closure) -> bool:
    """Whether residents, their visitors and deliveries may drive through a closure."""
    return VehicleClass.PERMIT in closure.allowed_vehicle_classes


def joined(names: list[str]) -> str:
    return " / ".join(names) if names else NO_NAME


class Streets:
    """The street graph with names, as somebody on site would read them."""

    def __init__(self, graph) -> None:
        self.graph = graph
        self.around: dict[int, list[tuple[int, dict]]] = defaultdict(list)
        seen = set()
        for u, v, data in graph.edges(data=True):
            course = frozenset(street_line(graph, u, v, data).coords)
            if (street(u, v), course) in seen or u == v:
                continue
            seen.add((street(u, v), course))
            self.around[u].append((v, data))
            self.around[v].append((u, data))
        self.main = {n for u, v, d in graph.edges(data=True) if kind_of(d) in MAIN for n in (u, v)}

    def others(self, node: int, own: set[str]) -> list[str]:
        """Names of the other streets at a junction, main roads first."""
        found: dict[str, tuple] = {}
        for _other, data in self.around[node]:
            for name in names_of(data):
                if name not in own:
                    rank = (kind_of(data) not in MAIN, -float(data["length"]), name)
                    found[name] = min(found.get(name, rank), rank)
        return sorted(found, key=found.get)

    def corner(self, node: int, back: int, own: set[str]) -> tuple[str | None, float]:
        """The first named cross street from a junction on along the same street."""
        metres, before = 0.0, back
        while True:
            others = self.others(node, own)
            if others:
                return others[0], metres
            ahead = [(other, data) for other, data in self.around[node] if other != before]
            same = [item for item in ahead if own & set(names_of(item[1]))] or ahead
            if len(same) != 1 or metres > NEXT_CORNER_M:
                return None, metres
            before, node = node, same[0][0]
            metres += float(same[0][1]["length"])

    def dead_end(self, node: int) -> bool:
        return len(self.around[node]) == 1

    def main_names(self, node: int) -> str:
        found = Counter()
        for _other, data in self.around[node]:
            if kind_of(data) in MAIN:
                for name in names_of(data) or road_number(data):
                    found[name] += float(data["length"])
        return found.most_common(1)[0][0] if found else "a main road without a name"

    def route_names(self, path) -> list[str]:
        """The streets of a route in order, without repeats."""
        names: list[str] = []
        for u, v in itertools.pairwise(path):
            edges = [
                data
                for a, b in ((u, v), (v, u))
                for data in (self.graph.get_edge_data(a, b) or {}).values()
            ]
            for name in names_of(min(edges, key=lambda data: data["length"])):
                if name not in names:
                    names.append(name)
        return names


class Book:
    def __init__(self, plan: dict, roads: dict, sites: list[dict]) -> None:
        self.graph, self.partition = plan["graph"], plan["partition"]
        self.streets = Streets(self.graph)
        self.areas = list(self.partition.superblocks)
        self.shapes = [shapely.transform(shape(area.geometry), flat) for area in self.areas]
        self.sites = sites
        self.quarters = [
            (name, shapely.transform(shapely.from_wkt(text), flat))
            for name, text in roads["quarters"]
        ]
        self.pieces: dict[str, list] = defaultdict(list)
        for road in roads["roads"]:
            if road["name"]:
                self.pieces[road["name"]].append(road["points"])
        self.owner: dict[Street, set[int]] = defaultdict(set)
        for number, area in enumerate(self.areas):
            for item in area.modifications:
                self.owner[street(item.u, item.v)].add(number)
        self._read_streets()
        self._find_shortcuts()
        self._name_areas()

    # What the plan stops

    def _read_streets(self) -> None:
        lines, keys, length = [], [], []
        # One line for both directions of a street, and one for each of two streets, such as
        # the one-way lanes on either side of a square, that join the same junctions.
        for pair in dict.fromkeys(street(u, v) for u, v in self.graph.edges() if u != v):
            for u, v, key in separate_streets(self.graph, *pair):
                data = self.graph.edges[u, v, key]
                lines.append(shapely.transform(street_line(self.graph, u, v, data), flat))
                keys.append((pair, data))
                length.append(float(data["length"]))
        self.lines, self.line_keys = lines, keys
        self.lines_between: dict[Street, list[int]] = defaultdict(list)
        for index, (key, _data) in enumerate(keys):
            self.lines_between[key].append(index)
        self.line_tree = shapely.STRtree(lines)
        middles = shapely.line_interpolate_point(lines, 0.5, normalized=True)
        inside = shapely.STRtree(self.shapes).query(middles, predicate="within")
        self.streets_in: dict[int, list[int]] = defaultdict(list)
        self.main_beside: dict[int, Counter] = defaultdict(Counter)
        for index, area in inside.T.tolist():
            if kind_of(keys[index][1]) not in MAIN:
                self.streets_in[area].append(index)
        edges = shapely.STRtree([item.boundary for item in self.shapes])
        near = edges.query(middles, predicate="dwithin", distance=BESIDE_M)
        for index, area in near.T.tolist():
            if kind_of(keys[index][1]) in MAIN and not kind_of(keys[index][1]).endswith("_link"):
                for name in names_of(keys[index][1])[:1]:
                    self.main_beside[area][name] += length[index]

    def _find_shortcuts(self) -> None:
        bans = load_configured_turn_restrictions(self.graph)
        solver = solver_for(self.graph, bans, load_configured_peak_delays(self.graph))
        closed = set(self.owner)
        self.today = solver.find()
        self.stops: dict[Street, list] = defaultdict(list)
        self.of_area: dict[int, list] = defaultdict(list)
        for item in self.today:
            met = closed.intersection(item.streets)
            for key in met:
                self.stops[key].append(item)
            for number in {number for key in met for number in self.owner[key]}:
                self.of_area[number].append(item)
        # An area needs another if its own closures leave a shortcut through it that the other stops.
        inside = {
            self.line_keys[index][0]: number
            for number, indices in self.streets_in.items()
            for index in indices
        }
        self.needs: dict[int, set[int]] = defaultdict(set)
        for block in solver.blocks:
            homes = {inside[key] for key in block.streets if key in inside}
            if len(homes) < 2:
                continue
            for number in homes:
                own = {
                    n for n, key in enumerate(block.streets) if number in self.owner.get(key, ())
                }
                for item in solver._shortcuts(block, own):
                    if any(inside.get(key) == number for key in item.streets):
                        for key in closed.intersection(item.streets):
                            self.needs[number] |= self.owner[key] - {number}
        solver.min_saving_seconds = NEARLY_WORTH_IT_S
        self.nearly: dict[Street, int] = Counter()
        for block in solver.blocks:
            shut = {index for index, key in enumerate(block.streets) if key in closed}
            if shut:
                for item in solver._shortcuts(block, shut):
                    self.nearly.update(set(item.streets))

    # Names and numbers

    def _name_areas(self) -> None:
        self.facts = []
        for number, area in enumerate(self.areas):
            whole = self.shapes[number].buffer(0)
            weight = {"district": Counter(), "quarter": Counter()}
            for name, quarter in self.quarters:
                if quarter.intersects(whole):
                    kind = "district" if name.endswith("kerület") else "quarter"
                    weight[kind][name] = quarter.intersection(whole).area / whole.area
                    # Closures and homes say more about where an area belongs than its land.
                    spots = [
                        Point(flat((c.filter_location.lon, c.filter_location.lat))[0])
                        for c in area.modifications
                    ]
                    inside = sum(quarter.covers(spot) for spot in spots)
                    weight[kind][name] += inside / max(len(spots), 1)
            districts = [
                name.removesuffix(". kerület")
                for name, _w in weight["district"].most_common()
                if _w > 0.1 or name == weight["district"].most_common(1)[0][0]
            ]
            quarters = [name for name, share in weight["quarter"].most_common(2) if share > 0.25]
            quarters = quarters or [name for name, _w in weight["quarter"].most_common(1)]
            around = [
                name for name, metres in self.main_beside[number].most_common(4) if metres > 60
            ]
            self.facts.append({"districts": districts, "quarters": quarters, "around": around})
        order: dict[str, list[int]] = defaultdict(list)
        for number, facts in enumerate(self.facts):
            order[facts["districts"][0]].append(number)
        for district, numbers in order.items():

            def place(number: int) -> tuple:
                centre = self.shapes[number].representative_point()
                return (-round(centre.y / ROW_M), centre.x)

            for count, number in enumerate(sorted(numbers, key=place), start=1):
                self.facts[number]["code"] = f"{district}-{count:02d}"

    def _closure_order(self, area) -> list:
        """The closures as a walk from the north-west, always on to the nearest one."""
        left = [
            (flat((c.filter_location.lon, c.filter_location.lat))[0], c) for c in area.modifications
        ]
        if not left:
            return []
        west = min(item[0][0] for item in left)
        north = max(item[0][1] for item in left)
        here, found = np.array([west, north]), []
        while left:
            best = min(range(len(left)), key=lambda i: float(np.hypot(*(left[i][0] - here))))
            here, item = left.pop(best)
            found.append(item)
        return found

    # One closure

    def name_at(self, names: list[str], lon: float, lat: float) -> str:
        """Which of a street's names it bears here: it can change between two junctions."""
        spot = Point(flat((lon, lat))[0])
        away = {
            name: min(LineString(flat(points)).distance(spot) for points in self.pieces[name])
            for name in names
            if len(names) > 1 and self.pieces.get(name)
        }
        return min(away, key=away.get) if away else joined(names)

    def closure(self, number: int, item, code: str) -> dict:
        data = self.graph[item.u][item.v][item.key]
        own = set(names_of(data))
        key = street(item.u, item.v)
        half = float(data["length"]) / 2
        ends = []
        for node, back in ((item.u, item.v), (item.v, item.u)):
            name, metres = self.streets.corner(node, back, own)
            if name is None:
                name = "the end of the street" if self.streets.dead_end(node) else NO_NAME
            ends.append({"corner": name, "metres": round(metres + half)})
        ends.sort(
            key=lambda end: (end["corner"] in {NO_NAME, "the end of the street"}, end["metres"])
        )
        stopped = sorted(self.stops[key], key=lambda s: (-s.saving_seconds, s.path))
        example = None
        if stopped:
            # Where main roads offer no way at all the saving means nothing: show another.
            best = next((s for s in stopped if s.saving_seconds < MISSING_MAIN_ROUTE_S), stopped[0])
            example = {
                "from": self.streets.main_names(best.path[0]),
                "to": self.streets.main_names(best.path[-1]),
                "by": self.streets.route_names(best.path),
                "saves_seconds": round(best.saving_seconds),
            }
        return {
            "id": f"{code}/{number}",
            "number": number,
            "kind": KINDS.get(item.filter_type, "bollards"),
            "street": self.name_at(
                names_of(data), item.filter_location.lon, item.filter_location.lat
            ),
            "ends": ends,
            "block_metres": round(float(data["length"])),
            "lat": round(item.filter_location.lat, 6),
            "lon": round(item.filter_location.lon, 6),
            "lines": sorted(
                {ref.split(" ", 1)[1] for ref in item.transit_route_refs}, key=_natural
            ),
            "one_way": not (
                self.graph.has_edge(item.u, item.v) and self.graph.has_edge(item.v, item.u)
            ),
            "shortcuts_stopped": len(stopped),
            "example": example,
            "trial_eur": round(trial_cost(item)),
            "permanent_eur": round(build_cost(item)),
            "u": item.u,
            "v": item.v,
            "osm_way": item.osm_id,
        }

    def pockets(self, number: int) -> list[list[int]]:
        """Side streets that stay joined by car inside the area, without the main roads."""
        closed = {street(c.u, c.v) for c in self.areas[number].modifications}
        inner = nx.MultiGraph()  # two streets can join the same junctions
        for index in self.streets_in[number]:
            (u, v), data = self.line_keys[index]
            if (u, v) in closed or car_access(data) == CarAccess.CLOSED:
                continue
            # A main-road junction does not join the side streets that meet there.
            a, b = ((n, index) if n in self.streets.main else (n, 0) for n in (u, v))
            inner.add_edge(a, b, index=index)
        groups = [
            sorted(data["index"] for *_e, data in inner.subgraph(nodes).edges(data=True))
            for nodes in nx.connected_components(inner)
        ]
        return sorted(groups, key=lambda group: (-len(group), group))

    def pocket_colours(self, number: int) -> list[list[int]]:
        """The streets of each pocket under one of a few colours; neighbours differ.

        The last list holds the streets that cars may not use today.
        """
        pockets = self.pockets(number)
        within = {index: count for count, group in enumerate(pockets) for index in group}
        meets = nx.Graph()
        meets.add_nodes_from(range(len(pockets)))
        inside = sorted(within)
        if not inside:
            return [[] for _ in range(POCKET_COLOURS + 1)]
        tree = shapely.STRtree([self.lines[index] for index in inside])
        # Pockets on two sides of a closure, or a few houses apart, must look different.
        reach = [self.lines[index].buffer(CLOSE_M) for index in inside]
        for a, b in tree.query(reach, predicate="intersects").T.tolist():
            if within[inside[a]] != within[inside[b]]:
                meets.add_edge(within[inside[a]], within[inside[b]])
        for item in self.areas[number].modifications:
            sides = {
                within[index]
                for index in inside
                if {item.u, item.v} & set(self.line_keys[index][0]) - self.streets.main
            }
            meets.add_edges_from(itertools.combinations(sorted(sides), 2))
        size = {count: len(group) for count, group in enumerate(pockets)}
        order = sorted(meets, key=lambda count: (-meets.degree(count), -size[count], count))
        colour: dict[int, int] = {}
        for count in order:
            taken = Counter(colour[other] for other in meets[count] if other in colour)
            colour[count] = min(range(POCKET_COLOURS), key=lambda c: (taken[c], c))
        found: list[list[int]] = [[] for _ in range(POCKET_COLOURS + 1)]
        for index, count in within.items():
            found[colour[count]].append(index)
        closed = {street(c.u, c.v) for c in self.areas[number].modifications}
        for index in self.streets_in[number]:
            key, data = self.line_keys[index]
            if key not in closed and car_access(data) == CarAccess.CLOSED:
                found[-1].append(index)
        return found

    def closed_lines(self, area) -> list[int]:
        """The streets that the closures of an area stand on."""
        found = []
        for item in area.modifications:
            spot = Point(flat((item.filter_location.lon, item.filter_location.lat))[0])
            lines = self.lines_between[street(item.u, item.v)]
            found.append(min((self.lines[i].distance(spot), i) for i in lines)[1])
        return sorted(found)

    def behind_gates(self) -> dict[Street, list[str]]:
        """For each gate, the streets whose residents have no way in without passing one."""
        changes = [item for area in self.areas for item in area.modifications]
        solid = [
            item.model_copy(update={"allowed_vehicle_classes": []})
            if item.filter_type in {"camera_gate", "bus_gate"}
            else item
            for item in changes
        ]

        def served(items) -> tuple[set, nx.DiGraph]:
            roads = nx.DiGraph(
                (u, v)
                for u, v, data in TurnGraphBuilder(self.graph)
                .road_graph(VehicleClass.PERMIT, items)
                .edges(data=True)
                if u != v and edge_allows_vehicle(data, VehicleClass.PERMIT)
            )
            return max(nx.strongly_connected_components(roads), key=len), roads

        lost = served([])[0] - served(solid)[0]
        found: dict[Street, list[str]] = {}
        graph = nx.Graph(
            (u, v) for u, v in self.graph.edges() if u in lost and v in lost and u != v
        )
        graph.add_nodes_from(lost)
        gates = {street(c.u, c.v) for c in changes if residents_pass(c)}
        for pocket in nx.connected_components(graph):
            names = Counter()
            for u, v in self.graph.edges(pocket):
                for data in self.graph[u][v].values():
                    if kind_of(data) not in MAIN:
                        for name in names_of(data):
                            names[name] += float(data["length"])
            at = [gate for gate in gates if pocket & set(gate)]
            for gate in at:
                found[gate] = [name for name, _m in names.most_common(6)]
        return found

    # Everything

    def write(self) -> dict:
        people = load_configured_population(self.partition.bbox)
        homes = flat(np.column_stack([people.lon, people.lat]))
        cut_through = {key for item in self.today for key in item.streets}
        nearest = self.line_tree.nearest(shapely.points(homes))
        on_shortcut = np.array(
            [
                kind_of(self.line_keys[i][1]) not in MAIN and self.line_keys[i][0] in cut_through
                for i in nearest.tolist()
            ]
        )
        found = shapely.STRtree(self.shapes).query(shapely.points(homes), predicate="within")
        residents = np.bincount(found[1], people.residents[found[0]], len(self.areas))
        freed = np.bincount(
            found[1], people.residents[found[0]] * on_shortcut[found[0]], len(self.areas)
        )
        behind = self.behind_gates()
        schools = Counter(
            school.superblock_id
            for school in self.partition.school_streets.schools
            if school.superblock_id and school.setting == "interior"
        )
        site_of = defaultdict(list)
        outlines = shapely.STRtree(self.shapes)
        for site in self.sites:
            here = Point(flat((float(site["lon"]), float(site["lat"])))[0])
            site_of[int(outlines.nearest(here))].append(site)

        pages = []
        for number, area in enumerate(self.areas):
            facts = self.facts[number]
            closures = []
            for count, item in enumerate(self._closure_order(area), start=1):
                record = self.closure(count, item, facts["code"])
                record["residents_pass"] = residents_pass(item)
                record["only_way_in_for"] = behind.get(street(item.u, item.v), [])
                closures.append(record)
            routes = Counter()
            worst: dict[tuple, float] = defaultdict(float)
            for item in self.of_area[number]:
                ends = tuple(
                    sorted(self.streets.main_names(node) for node in (item.path[0], item.path[-1]))
                )
                routes[ends] += 1
                worst[ends] = max(worst[ends], item.saving_seconds)
            busiest = Counter()
            for item in self.of_area[number]:
                for name in self.streets.route_names(item.path):
                    busiest[name] += 1
            watch = Counter()
            for index in self.streets_in[number]:
                key, data = self.line_keys[index]
                if key in self.nearly and key not in self.owner:
                    for name in names_of(data)[:1]:
                        watch[name] = max(watch[name], self.nearly[key])
            pages.append(
                {
                    **facts,
                    "area_id": area.id,
                    "hectares": round(self.shapes[number].area / 10_000, 1),
                    "street_km": round(
                        sum(float(self.line_keys[i][1]["length"]) for i in self.streets_in[number])
                        / 1000,
                        1,
                    ),
                    "residents": round(float(residents[number])),
                    "residents_on_shortcuts": round(float(freed[number])),
                    "schools": schools[area.id],
                    "shortcuts": len(self.of_area[number]),
                    "routes": [
                        {"ends": list(ends), "count": count, "saves_seconds": round(worst[ends])}
                        for ends, count in routes.most_common(4)
                    ],
                    "closures": closures,
                    "trial_eur": sum(item["trial_eur"] for item in closures),
                    "permanent_eur": sum(item["permanent_eur"] for item in closures),
                    "needs": sorted(self.facts[n]["code"] for n in self.needs[number]),
                    "count_before": [name for name, _n in busiest.most_common(4)],
                    "count_after": [name for name, _n in watch.most_common(4)],
                    "to_check": [
                        {
                            "question": site["question"],
                            "near": site["near"],
                            "lat": float(site["lat"]),
                            "lon": float(site["lon"]),
                            "shortcuts": int(site["shortcuts_that_would_open"]),
                            "closures_not_needed": int(site["closures_not_needed"]),
                        }
                        for site in site_of[number]
                    ],
                    "streets": self.pocket_colours(number),
                    "closed_streets": self.closed_lines(area),
                    "geometry": mapping(
                        shapely.set_precision(shape(area.geometry).simplify(2e-5), 1e-6)
                    ),
                }
            )
        pages.sort(key=lambda page: (ROMAN.index(page["districts"][0]), page["code"]))
        self._stages(pages)
        cuts = Counter(key for item in self.today for key in item.streets)
        return {
            "neighbourhoods": pages,
            "shortcuts_today": len(self.today),
            "districts": {
                name.removesuffix(". kerület"): mapping(
                    shapely.set_precision(shapely.transform(outline, _degrees).simplify(5e-5), 1e-6)
                )
                for name, outline in self.quarters
                if name.endswith("kerület")
            },
            # name, main road or not, shortcuts along it today, course
            "streets": [
                [
                    " / ".join(names_of(data)[:1]),
                    int(kind_of(data) in MAIN) + int(kind_of(data) in SMALL_MAIN),
                    0 if kind_of(data) in MAIN else cuts[key],
                    [
                        round(value, 6)
                        for point in _degrees(np.asarray(line.simplify(1.0).coords)).tolist()
                        for value in point
                    ],
                ]
                for line, (key, data) in zip(self.lines, self.line_keys, strict=True)
            ],
        }

    def _stages(self, pages: list[dict]) -> None:
        """Say when to build each neighbourhood: a few pilots, then the best value first."""
        by_code = {page["code"]: page for page in pages if page["closures"]}
        joined_up = nx.Graph()
        joined_up.add_nodes_from(by_code)
        joined_up.add_edges_from(
            (code, other) for code, page in by_code.items() for other in page["needs"]
        )
        groups = [sorted(group) for group in nx.connected_components(joined_up)]
        by_area = {page["area_id"]: page for page in by_code.values()}
        pilots: list[str] = []
        for item in self.partition.pilot_plan.candidates:
            page = by_area.get(item.superblock_id)
            if page is None or joined_up.degree(page["code"]):
                continue
            if page["districts"][0] not in {by_code[code]["districts"][0] for code in pilots}:
                pilots.append(page["code"])
            if len(pilots) == PILOTS:
                break

        def total(group: list[str], what: str) -> float:
            return sum(by_code[code][what] for code in group)

        everyone = total(list(by_code), "residents_on_shortcuts")
        relieved = total(pilots, "residents_on_shortcuts")
        for code in pilots:
            by_code[code]["stage"] = 1
        rest = [group for group in groups if group[0] not in pilots]
        rest.sort(
            key=lambda group: (
                -total(group, "residents_on_shortcuts") / total(group, "trial_eur"),
                group,
            )
        )
        for group in rest:
            share = relieved / everyone
            stage = next(
                number for number, limit in enumerate(STAGE_SHARES, start=2) if share < limit
            )
            for code in group:
                by_code[code]["stage"] = stage
            relieved += total(group, "residents_on_shortcuts")


def _degrees(points):
    return points / (EAST, NORTH)


def _natural(text: str) -> tuple:
    digits = "".join(itertools.takewhile(str.isdigit, text))
    return (int(digits) if digits else math.inf, text)


def closure_rows(book: dict) -> list[dict]:
    """One flat record for every closure, for a table or a map."""
    return [
        {
            "closure": item["id"],
            "neighbourhood": page["code"],
            "districts": ", ".join(page["districts"]),
            "stage": page["stage"],
            "street": item["street"],
            "from": item["ends"][0]["corner"],
            "to": item["ends"][1]["corner"],
            "block_metres": item["block_metres"],
            "kind": item["kind"],
            "bus_lines": ", ".join(item["lines"]),
            "shortcuts_stopped": item["shortcuts_stopped"],
            "residents_pass": "yes" if item["residents_pass"] else "",
            "only_way_in_for": ", ".join(item["only_way_in_for"]),
            "trial_eur": round(item["trial_eur"]),
            "permanent_eur": round(item["permanent_eur"]),
            "lat": item["lat"],
            "lon": item["lon"],
        }
        for page in book["neighbourhoods"]
        for item in page["closures"]
    ]


def neighbourhood_rows(book: dict) -> list[dict]:
    """One flat record for every neighbourhood, calm ones included."""
    return [
        {
            "neighbourhood": page["code"],
            "districts": ", ".join(page["districts"]),
            "quarters": ", ".join(page["quarters"]),
            "between": ", ".join(page["around"]),
            "stage": page.get("stage", ""),
            "hectares": page["hectares"],
            "street_km": page["street_km"],
            "residents": page["residents"],
            "residents_on_shortcuts": page["residents_on_shortcuts"],
            "schools": page["schools"],
            "shortcuts_today": page["shortcuts"],
            "closures": len(page["closures"]),
            **{
                name: sum(item["kind"] == kind for item in page["closures"])
                for name, kind in (
                    ("bollards", "bollards"),
                    ("bus_gates", "bus gate"),
                    ("resident_gates", "resident gate"),
                )
            },
            "trial_eur": round(page["trial_eur"]),
            "permanent_eur": round(page["permanent_eur"]),
            "build_after_or_with": ", ".join(page["needs"]),
            "count_before": ", ".join(page["count_before"]),
            "count_after": ", ".join(page["count_after"]),
            "places_to_check": len(page["to_check"]),
        }
        for page in book["neighbourhoods"]
    ]


def save_tables(book: dict, folder: Path) -> None:
    """The closures and neighbourhoods as tables, and as layers for a map program."""
    closures, neighbourhoods = closure_rows(book), neighbourhood_rows(book)
    spots = [{"type": "Point", "coordinates": [row["lon"], row["lat"]]} for row in closures]
    outlines = [page["geometry"] for page in book["neighbourhoods"]]
    for name, rows, shapes in (
        ("closures", closures, spots),
        ("neighbourhoods", neighbourhoods, outlines),
    ):
        with open(folder / f"{name}.csv", "w", encoding="utf-8-sig", newline="") as handle:
            table = csv.DictWriter(handle, rows[0], lineterminator="\n")
            table.writeheader()
            table.writerows(rows)
        layer = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": row, "geometry": geometry}
                for row, geometry in zip(rows, shapes, strict=True)
            ],
        }
        (folder / f"{name}.geojson").write_text(
            json.dumps(layer, ensure_ascii=False), encoding="utf-8"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--roads", required=True, type=Path)
    parser.add_argument("--sites", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        plan = pickle.load(handle)
    roads = json.loads(args.roads.read_text(encoding="utf-8"))
    sites = []
    if args.sites:
        with open(args.sites, encoding="utf-8") as handle:
            sites = list(csv.DictReader(handle))
    book = Book(plan, roads, sites).write()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "book.json").write_text(json.dumps(book, ensure_ascii=False), encoding="utf-8")
    save_tables(book, args.out)
    pages = book["neighbourhoods"]
    print(len(pages), "neighbourhoods,", sum(len(page["closures"]) for page in pages), "closures")


if __name__ == "__main__":
    main()
