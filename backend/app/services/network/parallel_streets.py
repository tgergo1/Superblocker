"""Where a street runs, and which separate streets join the same two junctions.

A loop, a square or a pair of one-way lanes can join two junctions twice. A route
search knows only the pair of junctions, but a closure stands on one street, so each
of the streets needs its own.
"""

from __future__ import annotations

import networkx as nx
from shapely.geometry import LineString, Point

type StreetKey = tuple[int, int, int]


def street_line(graph: nx.MultiDiGraph, u: int, v: int, data: dict) -> LineString:
    """The course of a street from u to v, straight where the map gives no shape."""
    shape = data.get("geometry")
    if shape is not None:
        return LineString([point[:2] for point in shape.coords])
    return LineString(
        [
            (float(graph.nodes[node].get("x", 0.0)), float(graph.nodes[node].get("y", 0.0)))
            for node in (u, v)
        ]
    )


def middle_of_street(graph: nx.MultiDiGraph, u: int, v: int, data: dict) -> Point:
    """The point halfway along a street, which on a bend is not halfway between its ends."""
    return street_line(graph, u, v, data).interpolate(0.5, normalized=True)


def separate_streets(graph: nx.MultiDiGraph, u: int, v: int) -> list[StreetKey]:
    """One edge for each street that joins two junctions, shortest first.

    The two directions of a street are one street.
    """
    found: dict[frozenset, tuple[float, StreetKey]] = {}
    for a, b in ((u, v), (v, u)):
        for key, data in sorted((graph.get_edge_data(a, b) or {}).items()):
            course = frozenset(street_line(graph, a, b, data).coords)
            length = float(data.get("length", 0) or 0)
            found.setdefault(course, (length, (a, b, key)))
    return [edge for _length, edge in sorted(found.values())]
