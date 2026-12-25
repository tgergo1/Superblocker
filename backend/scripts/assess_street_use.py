"""What a saved plan does for walking, cycling, parking and deliveries.

    OVERPASS_CACHE=streets.json python scripts/assess_street_use.py runs/plan.pkl \\
        --use data/street_use.json --out runs/street_use.json

``street_use.json`` comes from ``fetch_open_data.py``. Every answer rests on open
data only, so it describes streets and distances, not how people will behave:

    walking      who lives on a street with a shortcut today, what residents have in
                 their own area without crossing a main road, and main roads with no
                 marked crossing or traffic light nearby
    cycling      how many trips to other residents within 5 km can stay on calm
                 streets, today and with the plan
    parking      how much of the kerb the map describes, and the most car spaces the
                 closures can take
    deliveries   what the closures add to a van's way to each shop and back
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import pickle
from argparse import Namespace
from collections import Counter, defaultdict
from pathlib import Path

import check_plan
import numpy as np
import shapely
from check_map_data import flat, solver_for, spot
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from shapely.geometry import LineString, shape

from app.models.schemas import VehicleClass
from app.services.constraint.shortcut_solver import street
from app.services.importers.open_data import load_configured_turn_restrictions
from app.services.importers.population import load_configured_population
from app.services.importers.timetable_delay import load_configured_peak_delays
from app.services.network.car_access import CarAccess, car_access
from app.services.network.turn_graph import edge_allows_vehicle

SEED = 2026
# Trips on foot and by bike.
WALK_M = 800.0
RIDE_M = 5_000.0
RIDE_DETOUR = 1.25
RIDERS = 500
# Cyclists count a metre beside through traffic as two, so they go out of their way to avoid it.
TRAFFIC_WEIGHT = 2.0
# A marked crossing or traffic light every 200 m leaves nobody more than 100 m away.
CROSSING_M = 100.0
ON_ROAD_M = 20.0
FRONTAGE_M = 150.0
# A van's way to a shop starts at this many places on main roads all over the city.
DEPOTS = 24
PERMIT_ONLY_S = 600.0
TURN_ROUND_S = 20.0
SPACES_PER_CLOSURE = 4
KERBS = ("both", "left", "right")
NO_BIKES = {"motorway", "trunk", "motorway_link", "trunk_link"}
WIDE = {"primary", "primary_link", "trunk", "trunk_link"}


def percent(part: float, whole: float) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


class City:
    """The plan, today's shortcuts and the residents, with everything in metres."""

    def __init__(self, plan: dict, use: dict) -> None:
        self.graph, self.partition, self.use = plan["graph"], plan["partition"], use
        self.areas = [
            shapely.transform(shape(a.geometry), flat) for a in self.partition.superblocks
        ]
        self.closures = [c for a in self.partition.superblocks for c in a.modifications]
        bans = load_configured_turn_restrictions(self.graph)
        self.bans, self.delays = bans, load_configured_peak_delays(self.graph)
        solver = solver_for(self.graph, bans, self.delays)
        self.cut_through, self.still_cut_through = (
            {item for shortcut in solver.review(closed)[0] for item in shortcut.streets}
            for closed in ((), {street(c.u, c.v) for c in self.closures})
        )
        lines = {}
        for u, v, edge in self.graph.edges(data=True):
            ends = [(self.graph.nodes[n]["x"], self.graph.nodes[n]["y"]) for n in (u, v)]
            line = edge.get("geometry") or LineString(ends)
            lines.setdefault(street(u, v), (line, check_plan.is_main(edge), edge))
        self.streets = list(lines)
        self.lines = [shapely.transform(lines[s][0], flat) for s in self.streets]
        self.main = np.array([lines[s][1] for s in self.streets])
        self.street_edge = [lines[s][2] for s in self.streets]
        self.street_tree = shapely.STRtree(self.lines)
        self.street_of_piece = {}
        for item in self.streets:
            for a, b in itertools.pairwise(lines[item][0].coords):
                self.street_of_piece[frozenset((spot(a), spot(b)))] = item
        grid = load_configured_population(self.partition.bbox)
        self.homes, self.residents = flat(np.column_stack([grid.lon, grid.lat])), grid.residents
        self.home_points = shapely.points(self.homes)
        inside = shapely.STRtree(self.areas).query(self.home_points, predicate="within")
        self.home_area = np.full(len(self.homes), -1)
        self.home_area[inside[0]] = inside[1]
        in_plan = self.home_area >= 0
        self.homes, self.residents = self.homes[in_plan], self.residents[in_plan]
        self.home_points, self.home_area = self.home_points[in_plan], self.home_area[in_plan]

    def share(self, homes: np.ndarray) -> float:
        """Percentage of residents in some of the homes."""
        return percent(float(self.residents[homes].sum()), float(self.residents.sum()))


# Walking


def in_own_area(city: City, places: np.ndarray) -> float:
    """Residents with one of the places within a short walk in their own area."""
    points = shapely.points(places)
    found = shapely.STRtree(city.areas).query(points, predicate="dwithin", distance=ON_ROAD_M)
    here = defaultdict(list)
    for place, area in found.T.tolist():
        here[area].append(place)
    near = np.zeros(len(city.homes), dtype=bool)
    # A walk is about a quarter longer than the straight line.
    for area, items in here.items():
        homes = np.nonzero(city.home_area == area)[0]
        if homes.size:
            away, _index = cKDTree(places[items]).query(city.homes[homes])
            near[homes] = away <= WALK_M / 1.25
    return city.share(near)


def crossings(city: City) -> tuple[np.ndarray, np.ndarray]:
    """Marked crossings and traffic lights, and crossings on the map without either."""
    good, rest = [], []
    for lon, lat, tags in city.use["crossing"]:
        kind, paint = tags.get("crossing", ""), tags.get("crossing:markings", "no")
        marked = any(word in kind for word in ("signals", "marked", "zebra", "uncontrolled"))
        marked = marked and kind != "unmarked"
        lights = tags.get("crossing:signals", "no") != "no"
        (good if marked or lights or paint != "no" else rest).append((lon, lat))
    lights = [
        (data["x"], data["y"])
        for _node, data in city.graph.nodes(data=True)
        if "traffic_signals" in str(data.get("highway"))
    ]
    return flat(good + lights), flat(rest)


def walking(city: City) -> dict:
    nearest = city.street_tree.nearest(city.home_points)
    on_main = city.main[nearest]
    cut, still_cut = (
        np.array([city.streets[i] in streets for i in nearest.tolist()])
        for streets in (city.cut_through, city.still_cut_through)
    )
    good, rest = crossings(city)
    tree, others = cKDTree(good), cKDTree(rest)
    people = cKDTree(city.homes)
    length = far = unmapped = 0.0
    for index in np.nonzero(city.main)[0].tolist():
        kind = str(check_plan.first(city.street_edge[index]["highway"]))
        if kind.endswith("_link") or kind in {"motorway", "trunk"}:
            continue
        line = city.lines[index]
        steps = max(1, round(line.length / 20))
        for step in range(steps):
            at = np.array(line.interpolate((step + 0.5) / steps, normalized=True).coords[0])
            if not people.query_ball_point(at, FRONTAGE_M, return_length=True):
                continue
            metres = line.length / steps
            length += metres
            if tree.query(at)[0] > CROSSING_M:
                far += metres
                unmapped += metres if others.query(at)[0] <= CROSSING_M else 0.0
    facilities = defaultdict(list)
    for kind, lon, lat in city.use["facilities"]:
        facilities[kind].append((lon, lat))
    food = [(lon, lat) for lon, lat, kind in city.use["shops"] if kind == "food"]
    return {
        "residents": round(float(city.residents.sum())),
        "residents_on_main_roads_percent": city.share(on_main),
        "residents_on_a_shortcut_today_percent": city.share(cut & ~on_main),
        "residents_on_a_shortcut_with_plan_percent": city.share(still_cut & ~on_main),
        "in_own_area_percent": {
            "food shop": in_own_area(city, flat(food)),
            **{kind: in_own_area(city, flat(items)) for kind, items in facilities.items()},
        },
        "main_road_km_with_homes": round(length / 1000, 1),
        "far_from_a_marked_crossing_percent": percent(far, length),
        "of_which_near_an_unmarked_one_percent": percent(unmapped, length),
    }


# Cycling


class Ways:
    """Every way a cyclist may take, joined by place, with what kind of way it is."""

    def __init__(self, city: City, elements: list[dict]) -> None:
        self.number: dict[tuple[int, int], int] = {}
        self.places: list[tuple[float, float]] = []
        self.arcs: list[tuple[int, int, float, str]] = []
        nodes = {item["id"]: item for item in elements if item["type"] == "node"}
        safe: set[int] = set()
        self.wide: set[int] = set()
        self.kinds = Counter()
        for way in elements:
            if way["type"] != "way" or way["tags"].get("highway") in NO_BIKES:
                continue
            tags = way["tags"]
            if tags.get("bicycle") in {"no", "use_sidepath"}:
                continue
            points = [nodes[n] for n in way["nodes"]]
            line = [self.at((node["lon"], node["lat"])) for node in points]
            if tags["highway"] in WIDE or float(tags.get("maxspeed", 50) or 50) > 50:
                self.wide.update(line)
            safe.update(
                n
                for n, node in zip(line, points, strict=True)
                if node.get("tags", {}).get("highway") in {"crossing", "traffic_signals"}
                and node["tags"].get("crossing") != "unmarked"
            )
            one_way = tags.get("oneway") in {"yes", "1", "true"} or tags.get("junction") in {
                "roundabout",
                "circular",
            }
            against = tags.get("oneway:bicycle") == "no" or any(
                str(tags.get(f"cycleway{side}", "")).startswith("opposite")
                for side in ("", ":left", ":right", ":both")
            )
            track = any(
                tags.get(f"cycleway{side}") == "track" for side in ("", ":left", ":right", ":both")
            )
            for a, b in itertools.pairwise(line):
                key = frozenset((spot(self.places[a]), spot(self.places[b])))
                item = city.street_of_piece.get(key)
                if track:
                    kind = "track"
                elif tags["highway"] in check_plan.MAIN:
                    kind = "main road"
                else:
                    kind = "calm street"
                    if item in city.cut_through:
                        kind = "still a shortcut" if item in city.still_cut_through else "shortcut"
                self.join(a, b, kind, not one_way or against)
        for path in city.use["paths"]:
            forward, backward = (rule == "open" for rule in path["bicycle"])
            if path["class"] == "steps" or not (forward or backward):
                continue
            line = [self.at(point) for point in path["points"]]
            for a, b in itertools.pairwise(line):
                if forward:
                    self.join(a, b, "path", backward)
                else:
                    self.join(b, a, "path", False)
        self.wide -= safe
        self.xy = flat(self.places)

    def at(self, point) -> int:
        """The junction at a place."""
        key = spot(point)
        if key not in self.number:
            self.number[key] = len(self.places)
            self.places.append((point[0], point[1]))
        return self.number[key]

    def join(self, a: int, b: int, kind: str, both: bool) -> None:
        metres = float(np.hypot(*np.diff(flat([self.places[a], self.places[b]]), axis=0)[0]))
        self.kinds[kind] += metres
        self.arcs.append((a, b, metres, kind))
        if both:
            self.arcs.append((b, a, metres, kind))

    def network(self, calm: set[str] | None = None, *, safe_everywhere: bool = False):
        """Metres between junctions, on calm ways only or on all of them.

        On the calm network nobody crosses a wide main road without a light or a
        marked crossing: such a junction is taken apart into one end per way.
        """
        count = len(self.places)
        tails, heads, metres = [], [], []
        apart: dict[tuple[int, int], int] = {}

        def end(node: int, other: int, kind: str) -> int:
            if calm is None or safe_everywhere or node not in self.wide or kind == "track":
                return node
            return apart.setdefault((node, other), count + len(apart))

        for a, b, length, kind in self.arcs:
            if calm is None or kind in calm:
                tails.append(end(a, b, kind))
                heads.append(end(b, a, kind))
                metres.append(max(length, 0.1))
        return joined(tails, heads, metres, count + len(apart))

    def weighed(self, calm: set[str], weight: float) -> csr_matrix:
        """Metres between junctions, with those that are not calm counted ``weight`` times."""
        tails, heads, metres, kinds = zip(*self.arcs, strict=True)
        factor = np.array([1.0 if kind in calm else weight for kind in kinds])
        return joined(tails, heads, np.maximum(metres, 0.1) * factor, len(self.places))


def joined(tails, heads, metres, size: int) -> csr_matrix:
    """Graph matrix that keeps the shortest of parallel ways."""
    order = np.lexsort((metres, heads, tails))
    pairs = np.column_stack([tails, heads])[order]
    first = np.ones(len(pairs), dtype=bool)
    first[1:] = np.any(pairs[1:] != pairs[:-1], axis=1)
    tails, heads = pairs[first].T
    return csr_matrix((np.asarray(metres)[order][first], (tails, heads)), shape=(size, size))


def cycling(city: City, elements: list[dict]) -> dict:
    ways = Ways(city, elements)
    every = ways.network()
    # Homes join the network that has a way out: the largest connected part.
    _count, part = connected_components(every, directed=True, connection="strong")
    usable = np.nonzero(part == np.argmax(np.bincount(part)))[0]
    away, index = cKDTree(ways.xy[usable]).query(city.homes)
    near = away <= 200
    people = np.bincount(usable[index[near]], city.residents[near], minlength=len(ways.places))
    chance = np.random.default_rng(SEED)
    starts = chance.choice(len(people), RIDERS, p=people / people.sum())
    calm = {"calm street", "path", "track"}
    networks = {
        "today": ways.network(calm),
        "with the plan": ways.network(calm | {"shortcut"}),
        "and safe crossings of wide main roads": ways.network(
            calm | {"shortcut"}, safe_everywhere=True
        ),
    }
    # How much the least cost grows with the weight is the distance beside traffic.
    step = 0.001
    beside_traffic = {
        name: [ways.weighed(kinds, TRAFFIC_WEIGHT + extra) for extra in (0.0, step)]
        for name, kinds in (("today", calm), ("with the plan", calm | {"shortcut"}))
    }
    homes = np.nonzero(people)[0]
    reached = dict.fromkeys(networks, 0.0)
    ridden, traffic = (dict.fromkeys(beside_traffic, 0.0) for _ in range(2))
    total = 0.0
    for batch in np.array_split(starts, max(1, RIDERS // 50)):
        direct = dijkstra(every, indices=batch, limit=RIDE_M)[:, homes]
        within = np.isfinite(direct) & (direct > 0)
        total += float((within * people[homes]).sum())
        for name, network in networks.items():
            ride = dijkstra(network, indices=batch, limit=RIDE_M * RIDE_DETOUR)[:, homes]
            fine = within & (ride <= direct * RIDE_DETOUR)
            reached[name] += float((fine * people[homes]).sum())
        for name, pair in beside_traffic.items():
            cost, more = (dijkstra(item, indices=batch)[:, homes] for item in pair)
            metres = np.where(within, (more - cost) / step, 0.0)
            whole = np.where(within, cost - (TRAFFIC_WEIGHT - 1.0) * metres, 0.0)
            traffic[name] += float((metres * people[homes]).sum())
            ridden[name] += float((whole * people[homes]).sum())
    return {
        "km": {kind: round(metres / 1000) for kind, metres in ways.kinds.items()},
        "trips_on_calm_streets_percent": {
            name: percent(value, total) for name, value in reached.items()
        },
        "distance_beside_through_traffic_percent": {
            name: percent(traffic[name], ridden[name]) for name in ridden
        },
    }


# Parking


def parking(city: City, elements: list[dict]) -> dict:
    nodes = {item["id"]: item for item in elements if item["type"] == "node"}
    length = described = sides = 0.0
    for way in elements:
        if way["type"] != "way" or way["tags"].get("highway") not in {
            "residential",
            "living_street",
            "unclassified",
        }:
            continue
        points = flat([(nodes[n]["lon"], nodes[n]["lat"]) for n in way["nodes"]])
        metres = float(np.hypot(*np.diff(points, axis=0).T).sum())
        length += metres
        kerb = {
            side: way["tags"][f"parking:{side}"]
            for side in KERBS
            if f"parking:{side}" in way["tags"]
        }
        if not kerb:
            continue
        described += metres
        both = kerb.get("both")
        used = [kerb.get(side, both) for side in ("left", "right")]
        sides += metres * sum(item not in {None, "no", "separate"} for item in used)
    line_of = dict(zip(city.streets, city.lines, strict=True))
    blocks = [line_of[street(c.u, c.v)].length for c in city.closures]
    return {
        "residential_street_km": round(length / 1000),
        "kerb_described_percent": percent(described, length),
        "sides_with_parking_where_described": round(sides / max(described, 1.0), 2),
        "closures": len(blocks),
        "spaces_lost_at_most": SPACES_PER_CLOSURE * len(blocks),
        "closed_street_median_m": round(float(np.median(blocks))),
        "closed_street_over_100_m_percent": percent(sum(b > 100 for b in blocks), len(blocks)),
        "closed_street_over_200_m_percent": percent(sum(b > 200 for b in blocks), len(blocks)),
    }


# Deliveries


class VanRoads(check_plan.Roads):
    """The road network of a van, which may also enter streets for destinations only."""

    @staticmethod
    def _open(graph):
        roads = graph.__class__()
        roads.add_nodes_from(graph.nodes(data=True))
        roads.add_edges_from(
            (u, v, key, edge)
            for u, v, key, edge in graph.edges(keys=True, data=True)
            if u != v
            and car_access(edge) in {CarAccess.OPEN, CarAccess.DESTINATION}
            and edge_allows_vehicle(edge, VehicleClass.CAR)
        )
        return roads

    def matrices(self, *, anywhere: bool) -> tuple[csr_matrix, csr_matrix]:
        """Seconds from the end of each street to the end of the next, on the way in and out.

        A van keeps to main roads until it turns into the area of the shop, and
        does the same on its way out. Where nothing else is allowed, it turns
        round. Entering a destination-only area costs so much that nobody
        drives through it. With ``anywhere`` it may also cross other areas.
        """
        number = {item: index for index, item in enumerate(self.seconds)}
        rows, columns, cost, ways_in, ways_out = [], [], [], [], []
        for before, index in number.items():
            side = not self.on_main(before)
            ways_on = [(after, self.turn(before, after)) for after in self.out[before[1]]]
            if all(loss is None for _after, loss in ways_on):
                ways_on = [(after, TURN_ROUND_S) for after, _ in ways_on if after[1] == before[0]]
            for after, loss in ways_on:
                if loss is None:
                    continue
                if self.for_visitors(after) and not self.for_visitors(before):
                    loss += PERMIT_ONLY_S
                rows.append(index)
                columns.append(number[after])
                cost.append(loss + self.seconds[after])
                side_next = not self.on_main(after)
                stays = side and side_next and before[1] not in self.junctions
                ways_in.append(anywhere or not side or stays)
                ways_out.append(anywhere or not side_next or stays)
        arcs = np.array(cost), np.array([rows, columns])
        size = (len(number), len(number))
        return tuple(
            csr_matrix((arcs[0][kept], arcs[1][:, kept]), shape=size)
            for kept in (np.array(ways_in), np.array(ways_out))
        )

    def for_visitors(self, item) -> bool:
        return car_access(self.edge[item]) == CarAccess.DESTINATION


def within_reach(roads: VanRoads) -> set:
    """The streets that a van can reach from each other, without pieces cut off by the map's edge."""
    streets = list(roads.seconds)
    _count, piece = connected_components(roads.matrices(anywhere=True)[0], connection="strong")
    return {streets[i] for i in np.flatnonzero(piece == np.bincount(piece).argmax())}


def round_trips(
    roads: VanRoads, depots: list, number: dict, *, anywhere: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """Seconds from each depot to every junction, and from there back to the depot."""
    streets = list(roads.seconds)
    along = np.array(list(roads.seconds.values()))
    here = [streets.index(item) for item in depots]
    starts, ends = (np.array([number[item[side]] for item in streets]) for side in (0, 1))
    arrive, leave = (np.full((len(depots), len(number)), np.inf) for _ in range(2))
    way_in, way_out = roads.matrices(anywhere=anywhere)
    there = dijkstra(way_in, indices=here)
    # From the start of a street to the depot: the street itself comes first.
    back = dijkstra(way_out.T.tocsr(), indices=here) + along
    for row in range(len(depots)):
        np.minimum.at(arrive[row], ends, there[row])
        np.minimum.at(leave[row], starts, back[row])
    return arrive, leave


def deliveries(city: City) -> dict:
    options = Namespace(
        main_delay=1.5, no_timetable=False, no_junctions=False, junction_link=40, ignore_bans=False
    )
    shops = flat([(lon, lat) for lon, lat, _kind in city.use["shops"]])
    kinds = np.array([kind for *_place, kind in city.use["shops"]])
    points = shapely.points(shops)
    nearest = city.street_tree.nearest(points)
    away = shapely.distance(points, np.array(city.lines)[nearest])
    covered = shapely.STRtree(city.areas).query(points, predicate="dwithin", distance=ON_ROAD_M)[0]
    kept = np.zeros(len(shops), dtype=bool)
    kept[covered] = True
    kept &= away <= 100
    nearest, kinds = nearest[kept], kinds[kept]
    number = {node: index for index, node in enumerate(city.graph.nodes)}
    # Van drivers without a permit stop at resident gates, those with one pass.
    fixed = [c for c in city.closures if VehicleClass.PERMIT not in c.allowed_vehicle_classes]
    today, planned, with_permit = (
        VanRoads(city.graph, closures, city.bans, options)
        for closures in ([], city.closures, fixed)
    )
    chance = np.random.default_rng(SEED)
    main = sorted(
        item for item in within_reach(today) & within_reach(planned) if today.on_main(item)
    )
    depots = [main[i] for i in chance.choice(len(main), DEPOTS, replace=False)]
    ways_in, ways_out = [], []
    for index in nearest.tolist():
        u, v = city.streets[index]
        here = [(a, b) for a, b in ((u, v), (v, u)) if (a, b, 0) in today.seconds] or [
            (u, v),
            (v, u),
        ]
        ways_in.append([number[here[0][0]], number[here[-1][0]]])
        ways_out.append([number[here[0][1]], number[here[-1][1]]])
    ways_in, ways_out = np.array(ways_in), np.array(ways_out)
    seconds = []
    for roads, anywhere in (
        (today, False),
        (planned, False),
        (with_permit, False),
        (with_permit, True),
    ):
        arrive, leave = round_trips(roads, depots, number, anywhere=anywhere)
        seconds.append((arrive[:, ways_in].min(axis=2) + leave[:, ways_out].min(axis=2)).T / 60)
    reached = [np.isfinite(item).all(axis=1) for item in seconds]
    fine = reached[0] & reached[1]
    whole = seconds[0][fine].mean(axis=1)
    extra = seconds[1][fine].mean(axis=1) - whole
    on_main = city.main[nearest][fine]
    closed = {street(c.u, c.v): c.filter_type for c in city.closures}
    at_closure = Counter(closed.get(city.streets[i]) for i in nearest.tolist())

    def spread(chosen: np.ndarray) -> dict:
        values = extra[chosen]
        return {
            "places": int(chosen.sum()),
            "round_trip_minutes": round(float(whole[chosen].mean()), 1),
            "mean_extra_minutes": round(float(values.mean()), 2),
            "median_extra_minutes": round(float(np.median(values)), 2),
            "over_1_minute_percent": percent(float((values > 1).sum()), values.size),
            "over_2_minutes_percent": percent(float((values > 2).sum()), values.size),
            "over_5_minutes_percent": percent(float((values > 5).sum()), values.size),
            "largest_extra_minutes": round(float(values.max()), 1),
        }

    return {
        "shops": len(nearest),
        "not_reached_today": int((~reached[0]).sum()),
        "only_through_a_resident_gate": int((reached[0] & ~reached[1] & reached[2]).sum()),
        "only_through_another_area": int((reached[0] & ~reached[2] & reached[3]).sum()),
        "no_longer_reached": int((reached[0] & ~reached[3]).sum()),
        "on_main_roads": spread(on_main),
        "on_side_streets": spread(~on_main),
        **{
            f"{kind}, side streets": spread(~on_main & (kinds[fine] == kind)) for kind in set(kinds)
        },
        "on_a_closed_street": {str(k): n for k, n in at_closure.items() if k is not None},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--use", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--only", default="walking,cycling,parking,deliveries")
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        plan = pickle.load(handle)
    use = json.loads(args.use.read_text(encoding="utf-8"))
    use["facilities"] = facilities(os.environ["FACILITIES_PATH"])
    elements = json.loads(Path(os.environ["OVERPASS_CACHE"]).read_text(encoding="utf-8"))[
        "elements"
    ]
    city = City(plan, use)
    parts = {
        "walking": lambda: walking(city),
        "cycling": lambda: cycling(city, elements),
        "parking": lambda: parking(city, elements),
        "deliveries": lambda: deliveries(city),
    }
    result = {name: parts[name]() for name in args.only.split(",")}
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


def facilities(path: str) -> list[tuple[str, float, float]]:
    import csv

    with open(path, encoding="utf-8") as handle:
        return [
            (row["kind"], float(row["lon"]), float(row["lat"]))
            for row in csv.DictReader(handle)
            if row["kind"] != "fire_station"
        ]


if __name__ == "__main__":
    main()
