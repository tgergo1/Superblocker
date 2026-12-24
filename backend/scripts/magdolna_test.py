"""Test the shortcut search on the Magdolna quarter as it was before October 2023.

    OVERPASS_CACHE=... BOUNDARY_CACHE=... python scripts/magdolna_test.py

District VIII split three junctions on Magdolna utca with diverters. This joins them
again in the cached OpenStreetMap data, lists the shortcuts through the quarter before
and after, and lets the solver design the old network. OpenStreetMap does not say which
streets were one-way before, so the old network is built three times.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections import Counter
from pathlib import Path

import run_budapest

from app.services.constraint.shortcut_solver import ShortcutSolver
from app.services.importers.open_data import load_configured_turn_restrictions
from app.services.importers.timetable_delay import load_configured_peak_delays
from app.services.osm_service import get_street_network_graph

# Half of each split junction (at Dankó, Lujza and Koszorú utca) -> the other half.
SPLIT = {11963333836: 257726572, 13602194124: 494295618, 11963333842: 257726537}
DANKO = {1218701796, 127059999}
MAGDOLNA = {1218728018, 571950544, 1218701797, 25698857, 279193887, 142172391}
KOSZORU = {1290324108, 23777435, 571950543, 1051543645}
OLD_NETWORKS = {
    "before, one-way streets as today": set(),
    "before, Dankó utca two-way": DANKO,
    "before, Dankó, Magdolna and Koszorú utca two-way": DANKO | MAGDOLNA | KOSZORU,
}
STREETS = ("Dankó utca", "Lujza utca", "Magdolna utca", "Karácsony Sándor utca")
QUARTER = (47.4885, 47.4938, 19.0788, 19.0885)
# The quarter and enough city around it for every main-road alternative.
AROUND = (47.465, 47.525, 19.035, 19.12)
MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
MAIN |= {f"{name}_link" for name in MAIN}


def _inside(node: dict, box) -> bool:
    south, north, west, east = box
    return south < node["y"] < north and west < node["x"] < east


def _names(graph, u, v) -> set[str]:
    edges = (graph.get_edge_data(u, v) or graph.get_edge_data(v, u)).values()
    name = min(edges, key=lambda edge: edge["length"]).get("name")
    return set(name) if isinstance(name, list) else {str(name)}


def _old_overpass(two_way: set[int]) -> dict:
    data = json.loads(Path(os.environ["OVERPASS_CACHE"]).read_text(encoding="utf-8"))
    for way in data["elements"]:
        if way["type"] != "way":
            continue
        nodes = [SPLIT.get(node, node) for node in way["nodes"]]
        way["nodes"] = [n for i, n in enumerate(nodes) if i == 0 or n != nodes[i - 1]]
        if way["id"] in two_way:
            way["tags"].pop("oneway", None)
    data["elements"] = [w for w in data["elements"] if w["type"] != "way" or len(w["nodes"]) > 1]
    return data


def _network(two_way: set[int] | None):
    """The streets around the quarter, and the peak delays of the city's main roads."""
    original = os.environ["OVERPASS_CACHE"]
    with tempfile.TemporaryDirectory() as folder:
        if two_way is not None:
            path = Path(folder) / "overpass.json"
            path.write_text(json.dumps(_old_overpass(two_way)), encoding="utf-8")
            os.environ["OVERPASS_CACHE"] = str(path)
        try:
            run_budapest._patch_overpass()
            bbox, boundary = run_budapest._boundary()
            graph = asyncio.run(get_street_network_graph(bbox, boundary=boundary))
        finally:
            os.environ["OVERPASS_CACHE"] = original
    delays = load_configured_peak_delays(graph)
    near = [n for n, node in graph.nodes(data=True) if _inside(node, AROUND)]
    return graph.subgraph(near).copy(), delays


def _solver(graph, delays) -> ShortcutSolver:
    main = set()
    for u, v, edge in graph.edges(data=True):
        kind = edge.get("highway")
        if (kind[0] if isinstance(kind, list) else kind) in MAIN:
            main.add((u, v))
    return ShortcutSolver(
        graph,
        main,
        turn_restrictions=load_configured_turn_restrictions(graph),
        peak_delays=delays,
    )


def main() -> None:
    for name, two_way in {**OLD_NETWORKS, "today, with the built scheme": None}.items():
        graph, delays = _network(two_way)
        found = [
            item
            for item in _solver(graph, delays).find()
            if any(
                _inside(graph.nodes[a], QUARTER) and _inside(graph.nodes[b], QUARTER)
                for a, b in item.streets
            )
        ]
        used, saved = Counter(), Counter()
        for item in found:
            for street in set().union(*(_names(graph, a, b) for a, b in item.streets)):
                used[street] += 1
                saved[street] = max(saved[street], round(item.saving_seconds))
        print(f"{name}: {len(found)} shortcuts through the quarter")
        for street in STREETS:
            print(f"  {street}: used by {used[street]}, saving up to {saved[street]} s")
        design = _solver(graph, delays).solve()
        for kind, closed in (("filter", design.filters), ("gate", design.gates)):
            for a, b in closed:
                if _inside(graph.nodes[a], QUARTER) and _inside(graph.nodes[b], QUARTER):
                    print(f"  {kind} on {' / '.join(sorted(_names(graph, a, b)))}")


if __name__ == "__main__":
    main()
