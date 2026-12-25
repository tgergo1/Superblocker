"""Check a saved plan with a route search written separately from the solver.

    python scripts/check_plan.py runs/plan.pkl

Drives the planned network junction by junction from every main-road junction,
looks for residential routes that beat the main roads, and counts the junctions
residents can no longer reach. It shares the input data and the rules for a
junction's delay with the solver, but not the search: the solver works on one
matrix per block of streets, this walks the whole network with a queue. With
``--ignore-bans`` drivers also disobey turn bans on residential streets.
"""

from __future__ import annotations

import argparse
import heapq
import pickle
import sys
from collections import defaultdict
from pathlib import Path

import networkx as nx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.schemas import VehicleClass
from app.services.importers.open_data import load_configured_turn_restrictions
from app.services.importers.timetable_delay import load_configured_peak_delays
from app.services.network.car_access import CarAccess, car_access
from app.services.network.junction_delay import (
    ROAD_RANK,
    JunctionDelays,
    is_signalised,
    street_bearings,
)
from app.services.network.turn_graph import (
    TurnGraphBuilder,
    _osm_ids,
    _travel_time_seconds,
    edge_allows_vehicle,
)

MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
MAIN |= {f"{name}_link" for name in MAIN}


def first(value):
    return value[0] if isinstance(value, list) else value


def is_main(edge: dict) -> bool:
    return first(edge.get("highway")) in MAIN


class Roads:
    """Directed streets open to cars, with what a driver loses at each junction."""

    def __init__(self, graph, changes, bans, args) -> None:
        self.main = {(u, v) for u, v, edge in graph.edges(data=True) if is_main(edge)}
        self.main |= {(v, u) for u, v in self.main}
        self.junctions = {node for pair in self.main for node in pair}
        for u, v, edge in graph.edges(data=True):
            if {u, v} <= self.junctions and float(edge.get("length", 0)) < args.junction_link:
                self.main |= {(u, v), (v, u)}
        peak = None if args.no_timetable else load_configured_peak_delays(graph)
        self.delays = None if args.no_junctions else JunctionDelays()
        self.bans = defaultdict(list)
        for ban in bans:
            if not ban.time_windows and VehicleClass.CAR not in ban.except_classes:
                self.bans[ban.via_node_id].append(ban)
        self.obey = not args.ignore_bans
        # Junction delays are those of today's streets, as in the solver.
        self.today = self._open(graph)
        self.legs = defaultdict(list)
        for u, v, key, edge in self.today.edges(keys=True, data=True):
            self.legs[u].append((u, v, key, edge))
            self.legs[v].append((u, v, key, edge))
        self.junction = {}
        self.out = defaultdict(list)
        self.into = defaultdict(list)
        self.edge, self.seconds, self.bearing = {}, {}, {}
        # What a driver loses at either end of a route, too: a closure next to
        # the end must not make the main road look slower than it is today.
        self.out_today, self.into_today = defaultdict(list), defaultdict(list)
        for u, v, key, edge in self.today.edges(keys=True, data=True):
            self._read(graph, (u, v, key), edge)
            self.out_today[u].append((u, v, key))
            self.into_today[v].append((u, v, key))
        planned = self._open(TurnGraphBuilder(graph)._prepare_graph(VehicleClass.CAR, changes))
        for u, v, key, edge in planned.edges(keys=True, data=True):
            street = (u, v, key)
            seconds = max(0.5, _travel_time_seconds(edge))
            if (u, v) in self.main:
                length = float(edge.get("length", 0) or 0)
                seconds = (
                    seconds * args.main_delay
                    if peak is None
                    else (seconds + peak.seconds(u, v, length))
                )
            self._read(graph, street, edge)
            self.seconds[street] = seconds
            self.out[u].append(street)
            self.into[v].append(street)

    def _read(self, graph, street, edge) -> None:
        ends = [(graph.nodes[node]["x"], graph.nodes[node]["y"]) for node in street[:2]]
        self.edge[street], self.bearing[street] = edge, street_bearings(edge, *ends)

    @staticmethod
    def _open(graph):
        roads = nx.MultiDiGraph()
        roads.add_nodes_from(graph.nodes(data=True))
        roads.add_edges_from(
            (u, v, key, edge)
            for u, v, key, edge in graph.edges(keys=True, data=True)
            if u != v
            and car_access(edge) == CarAccess.OPEN
            and edge_allows_vehicle(edge, VehicleClass.CAR)
        )
        return roads

    def on_main(self, street) -> bool:
        return street[:2] in self.main

    def turn(self, before, after) -> float | None:
        """Seconds lost between two streets, or None where the turn is not allowed."""
        node = before[1]
        if after[1] == before[0]:
            return None
        if self.obey or (self.on_main(before) and self.on_main(after)):
            come, go = (
                _osm_ids(self.edge[before].get("osmid")),
                _osm_ids(self.edge[after].get("osmid")),
            )
            for ban in self.bans.get(node, ()):
                if ban.from_osm_id in come and (ban.to_osm_id in go) == (ban.kind == "no_turn"):
                    return None
        if self.delays is None:
            return 0.0
        if node not in self.junction:
            legs = self.legs[node]
            ranks = [ROAD_RANK.get(str(first(edge.get("highway"))), 0) for *_ends, edge in legs]
            names = [str(first(edge.get("name") or edge.get("osmid"))) for *_ends, edge in legs]
            others = {end for u, v, _key, _edge in legs for end in (u, v)} - {node}
            lights = is_signalised(
                self.today.nodes[node].get("highway"), len(others), zip(names, ranks, strict=True)
            )
            self.junction[node] = (max(ranks), lights, len(legs))
        top, lights, legs = self.junction[node]
        return self.delays.seconds(
            self.bearing[before][1],
            self.bearing[after][0],
            rank_in=ROAD_RANK.get(str(first(self.edge[before].get("highway"))), 0),
            top_rank=top,
            signalised=lights,
            legs=legs,
        )

    def least(self, movements: list) -> float | None:
        """Least seconds lost in the legal ones of some movements, main roads first."""
        for from_or_to_main in (True, False):
            losses = [
                loss
                for before, after, main in movements
                if main == from_or_to_main and (loss := self.turn(before, after)) is not None
            ]
            if losses:
                return min(losses)
        return None if movements else 0.0

    def way_in(self, street) -> float | None:
        """Seconds lost getting into a street, None if nothing may turn into it."""
        others = [item for item in self.into_today[street[0]] if item[0] != street[1]]
        return self.least([(item, street, self.on_main(item)) for item in others])

    def way_out(self, street) -> float | None:
        others = [item for item in self.out_today[street[1]] if item[1] != street[0]]
        return self.least([(street, item, self.on_main(item)) for item in others])

    def fastest(self, start: int, *, main: bool, limit: float = float("inf")) -> dict:
        """Seconds from a junction to the main-road junctions, on one kind of street."""
        queue, settled, arrived = [], set(), {}
        for street in self.out[start]:
            if self.on_main(street) == main and (loss := self.way_in(street)) is not None:
                heapq.heappush(queue, (loss + self.seconds[street], street))
        while queue:
            seconds, street = heapq.heappop(queue)
            if seconds > limit:
                break
            if street in settled:
                continue
            settled.add(street)
            end = street[1]
            if end in self.junctions:
                if (loss := self.way_out(street)) is not None:
                    arrived[end] = min(arrived.get(end, float("inf")), seconds + loss)
                if not main:
                    continue  # past a main road it is another route
            for after in self.out[end]:
                if self.on_main(after) == main and after not in settled:
                    loss = self.turn(street, after)
                    if loss is not None:
                        heapq.heappush(queue, (seconds + loss + self.seconds[after], after))
        arrived.pop(start, None)
        return arrived


def shortcuts(roads: Roads, saving: float) -> tuple[int, list]:
    """Pairs of main-road junctions tested, and those a residential route joins faster."""
    tested, found = 0, []
    for start in sorted(roads.junctions):
        targets = roads.fastest(start, main=False)
        if not targets:
            continue
        by_main = roads.fastest(start, main=True, limit=max(targets.values()) + 300)
        tested += len(targets)
        for node, seconds in targets.items():
            gain = by_main.get(node, seconds + 300) - seconds
            if gain >= saving:
                found.append((round(gain), start, node))
    return tested, sorted(found, reverse=True)


def cut_off(graph, changes, bans, permits: bool) -> tuple[int, list]:
    """Junctions residents drive to and from today, and those the plan cuts off.

    They obey turn bans and one-way streets, and may turn round on a side street.
    Without ``permits``, only on streets that need none today.
    """
    builder = TurnGraphBuilder(graph)
    free = {CarAccess.OPEN, CarAccess.DESTINATION}
    banned = defaultdict(list)
    for ban in bans:
        if not ban.time_windows and VehicleClass.PERMIT not in ban.except_classes:
            banned[ban.via_node_id].append(ban)

    def served(planned) -> set:
        streets = {
            (u, v, key): edge
            for u, v, key, edge in builder.road_graph(VehicleClass.PERMIT, planned).edges(
                keys=True, data=True
            )
            if u != v
            and edge_allows_vehicle(edge, VehicleClass.PERMIT)
            and (permits or car_access(edge) in free)
        }
        leaving = defaultdict(list)
        for street in streets:
            leaving[street[0]].append(street)
        roads = nx.DiGraph()
        roads.add_nodes_from(streets)
        for street, edge in streets.items():
            come = _osm_ids(edge.get("osmid"))
            for after in leaving[street[1]]:
                go = _osm_ids(streets[after].get("osmid"))
                if after[1] == street[0]:
                    legal = not is_main(edge)
                else:
                    legal = not any(
                        ban.from_osm_id in come and (ban.to_osm_id in go) == (ban.kind == "no_turn")
                        for ban in banned.get(street[1], ())
                    )
                if legal:
                    roads.add_edge(street, after)
        city = max(nx.strongly_connected_components(roads), key=len)
        some = next(iter(city))
        out = {street[0] for street in nx.ancestors(roads, some) | {some}}
        into = {street[1] for street in nx.descendants(roads, some) | {some}}
        return out & into

    today = served([])
    return len(today), sorted(today - served(changes))


def without_permits(changes) -> list:
    """The plan with every gate shut to residents."""
    return [
        change.model_copy(
            update={
                "allowed_vehicle_classes": [
                    kind for kind in change.allowed_vehicle_classes if kind != VehicleClass.PERMIT
                ]
            }
        )
        for change in changes
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--main-delay", type=float, default=1.5, help="without a timetable")
    parser.add_argument("--no-timetable", action="store_true", help="same delay on every main road")
    parser.add_argument("--no-junctions", action="store_true", help="junctions cost nothing")
    parser.add_argument("--ignore-bans", action="store_true", help="on residential streets")
    parser.add_argument("--min-saving", type=float, default=10.0)
    parser.add_argument("--junction-link", type=float, default=40.0)
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        saved = pickle.load(handle)
    graph = saved["graph"]
    changes = [change for area in saved["partition"].superblocks for change in area.modifications]
    bans = load_configured_turn_restrictions(graph)
    for name, plan in (("today", []), ("with the plan", changes)):
        tested, found = shortcuts(Roads(graph, plan, bans, args), args.min_saving)
        print(f"{name}: {len(found)} of {tested} pairs of main-road junctions have a shortcut")
    for gain, start, end in found[:20]:
        print(f"  {gain} s from node {start} to node {end}")
    for who, permits in (("residents", True), ("residents without a permit", False)):
        today, lost = cut_off(graph, changes, bans, permits)
        print(f"{len(lost)} of {today} junctions lose every legal way in or out for {who}")
        if lost:
            print("  " + ", ".join(map(str, lost[:20])))
    today, lost = cut_off(graph, without_permits(changes), bans, True)
    print(
        f"{len(lost)} of {today} junctions are reached only through a gate that residents may pass"
    )


if __name__ == "__main__":
    main()
