"""Read who may drive on a street from its OpenStreetMap access tags.

Many streets are already closed to through traffic by a sign: "behajtani tilos,
kivéve célforgalom" (destination traffic only) or a resident permit. Losing
those tags makes a street look open to everybody, so the plan would close it a
second time and the traffic model would send cars over a bus-only bridge.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

import networkx as nx
import osmnx as ox

# Most specific first: "vehicle=no, motorcar=destination" lets cars in.
CAR_ACCESS_TAGS = ("motorcar", "motor_vehicle", "vehicle", "access")
CAR_ACCESS_ATTRIBUTE = "car_access"


class CarAccess(StrEnum):
    OPEN = "open"
    DESTINATION = "destination"  # Only to reach an address in the street
    PERMIT = "permit"  # Only residents and other permit holders
    CLOSED = "closed"


_MEANING = {
    **dict.fromkeys(("yes", "permissive", "designated", "public"), CarAccess.OPEN),
    **dict.fromkeys(("destination", "delivery", "customers"), CarAccess.DESTINATION),
    **dict.fromkeys(("permit", "private", "residents", "employees"), CarAccess.PERMIT),
    **dict.fromkeys(
        ("no", "agricultural", "forestry", "psv", "bus", "emergency", "official"),
        CarAccess.CLOSED,
    ),
}
_STRICTNESS = list(CarAccess)


def car_access(data: Mapping[str, Any]) -> CarAccess:
    """Who may drive an ordinary car on a street with these attributes."""
    known = data.get(CAR_ACCESS_ATTRIBUTE)
    if known:
        return CarAccess(known)
    for tag in CAR_ACCESS_TAGS:
        value = data.get(tag)
        if not value:
            continue
        values = value if isinstance(value, (list, tuple, set)) else [value]
        meanings = [
            _MEANING[token.strip()]
            for item in values
            for token in str(item).lower().split(";")
            if token.strip() in _MEANING
        ]
        if meanings:
            # A street merged from several ways is as open as its strictest part.
            return max(meanings, key=_STRICTNESS.index)
    return CarAccess.OPEN


def keep_access_tags() -> None:
    """Make OSMnx keep the tags read here; by default it drops most of them."""
    missing = [tag for tag in CAR_ACCESS_TAGS if tag not in ox.settings.useful_tags_way]
    ox.settings.useful_tags_way = [*ox.settings.useful_tags_way, *missing]


def simplify_by_access(graph: nx.MultiDiGraph) -> nx.MultiDiGraph:
    """Merge the pieces of each street, but not across a change of car access."""
    for _u, _v, data in graph.edges(data=True):
        data[CAR_ACCESS_ATTRIBUTE] = car_access(data).value
    return ox.simplify_graph(graph, edge_attrs_differ=[CAR_ACCESS_ATTRIBUTE])
