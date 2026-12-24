"""Check a saved plan with a route search written separately from the solver.

    python scripts/check_plan.py runs/plan.pkl

Searches the planned network from every main-road junction for residential routes
that beat the main roads, and counts the junctions residents can no longer reach.
Unlike the solver it ignores turn bans, so the two do not share their mistakes.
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
from app.services.network.car_access import CarAccess, car_access
from app.services.network.turn_graph import (
    TurnGraphBuilder,
    _travel_time_seconds,
    edge_allows_vehicle,
)

MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
MAIN |= {f"{name}_link" for name in MAIN}


def is_main(edge: dict) -> bool:
    value = edge.get("highway")
    return (value[0] if isinstance(value, list) else value) in MAIN


def fastest(streets: dict, start: int, stop=frozenset(), limit: float = float("inf")) -> dict:
    """Seconds from ``start`` to every junction, not driving on through ``stop``."""
    best, settled, queue = {start: 0.0}, {}, [(0.0, start)]
    while queue:
        seconds, node = heapq.heappop(queue)
        if node in settled or seconds > limit:
            continue
        settled[node] = seconds
        if node != start and node in stop:
            continue
        for other, cost in streets.get(node, {}).items():
            if seconds + cost < best.get(other, float("inf")):
                best[other] = seconds + cost
                heapq.heappush(queue, (best[other], other))
    return settled


def shortcuts(graph, changes, delay: float, saving: float, junction_m: float) -> tuple[int, list]:
    """Pairs of main-road junctions tested, and those a residential route joins faster."""
    main = {(u, v) for u, v, edge in graph.edges(data=True) if is_main(edge)}
    main |= {(v, u) for u, v in main}
    junctions = {node for pair in main for node in pair}
    for u, v, edge in graph.edges(data=True):
        if u in junctions and v in junctions and float(edge.get("length", 0)) < junction_m:
            main |= {(u, v), (v, u)}
    planned = TurnGraphBuilder(graph)._prepare_graph(VehicleClass.CAR, changes)
    main_streets, minor_streets = defaultdict(dict), defaultdict(dict)
    for u, v, edge in planned.edges(data=True):
        if car_access(edge) != CarAccess.OPEN or not edge_allows_vehicle(edge, VehicleClass.CAR):
            continue
        streets, factor = (main_streets, delay) if (u, v) in main else (minor_streets, 1.0)
        seconds = max(0.5, _travel_time_seconds(edge)) * factor
        streets[u][v] = min(seconds, streets[u].get(v, float("inf")))
    tested, found = 0, []
    for start in junctions:
        targets = {
            node: seconds
            for node, seconds in fastest(minor_streets, start, junctions).items()
            if node in junctions and node != start
        }
        if not targets:
            continue
        by_main = fastest(main_streets, start, limit=max(targets.values()) + 300)
        tested += len(targets)
        for node, seconds in targets.items():
            gain = by_main.get(node, seconds + 300) - seconds
            if gain >= saving:
                found.append((round(gain), start, node))
    return tested, sorted(found, reverse=True)


def cut_off(graph, changes) -> tuple[int, int]:
    """Junctions residents reach today, and how many of those the plan cuts off."""
    builder = TurnGraphBuilder(graph)

    def reachable(planned) -> set:
        roads = nx.DiGraph(builder.road_graph(VehicleClass.PERMIT, planned))
        return max(nx.strongly_connected_components(roads), key=len)

    today = reachable([])
    return len(today), len(today - reachable(changes))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--main-delay", type=float, default=1.5)
    parser.add_argument("--min-saving", type=float, default=10.0)
    parser.add_argument("--junction-link", type=float, default=40.0)
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        saved = pickle.load(handle)
    graph = saved["graph"]
    changes = [change for area in saved["partition"].superblocks for change in area.modifications]
    tested, found = shortcuts(graph, changes, args.main_delay, args.min_saving, args.junction_link)
    print(f"{len(found)} of {tested} pairs of main-road junctions keep a shortcut")
    for gain, start, end in found[:20]:
        print(f"  {gain} s from node {start} to node {end}")
    today, lost = cut_off(graph, changes)
    print(f"{lost} of {today} junctions can no longer be reached by residents")


if __name__ == "__main__":
    main()
