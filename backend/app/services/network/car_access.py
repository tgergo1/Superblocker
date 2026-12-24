"""Read from OpenStreetMap tags who may drive on a street, and on how many lanes.

Many streets are already closed to through traffic by a sign: "behajtani tilos,
kivéve célforgalom" (destination traffic only) or a resident permit. Losing
those tags makes a street look open to everybody, so the plan would close it a
second time and the traffic model would send cars over a bus-only bridge. The
"lanes" tag counts both directions and the bus lanes too, so it cannot be read
as the number of lanes a driver has.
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
CAR_LANES_ATTRIBUTE = "car_lanes"
# "psv:lanes=yes|designated" lists the lanes one by one; "lanes:psv=1" counts them.
LISTED_LANE_TAGS = ("access:lanes", "vehicle:lanes", "psv:lanes", "bus:lanes")
COUNTED_BUS_LANE_TAGS = ("lanes:psv", "lanes:bus")
LANE_TAGS = tuple(
    f"{tag}{direction}"
    for tag in ("lanes", *LISTED_LANE_TAGS, *COUNTED_BUS_LANE_TAGS)
    for direction in ("", ":forward", ":backward")
)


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


def _number(value: Any) -> float | None:
    try:
        number = float(str(value).split(";")[0])
    except ValueError:
        return None
    return number if number > 0 else None


def car_lanes(data: Mapping[str, Any]) -> float:
    """Lanes open to cars in the direction of this edge.

    Half a lane means that both directions share the middle one.
    """
    known = _number(data.get(CAR_LANES_ATTRIBUTE))
    if known:
        return known
    value = data.get("lanes")
    # A street merged from several ways is as wide as its narrowest part.
    counts = [_number(item) for item in (value if isinstance(value, list) else [value])]
    total = min((count for count in counts if count), default=None)
    if data.get("oneway") is True:
        lanes, directions = total or 1.0, ("", ":forward")
    else:
        direction = ":backward" if data.get("reversed") is True else ":forward"
        lanes = _number(data.get(f"lanes{direction}")) or (total or 2.0) / 2
        directions = (direction,)
    bus_lanes = [0.0]
    for suffix in directions:
        bus_lanes += [_number(data.get(tag + suffix)) or 0.0 for tag in COUNTED_BUS_LANE_TAGS]
        for tag in LISTED_LANE_TAGS:
            reserved = "no" if tag in {"access:lanes", "vehicle:lanes"} else "designated"
            bus_lanes.append(float(str(data.get(tag + suffix, "")).split("|").count(reserved)))
    return max(1.0, lanes - max(bus_lanes))


def keep_access_tags() -> None:
    """Make OSMnx keep the tags read here; by default it drops most of them."""
    wanted = (*CAR_ACCESS_TAGS, *LANE_TAGS)
    missing = [tag for tag in wanted if tag not in ox.settings.useful_tags_way]
    ox.settings.useful_tags_way = [*ox.settings.useful_tags_way, *missing]


def simplify_by_access(graph: nx.MultiDiGraph) -> nx.MultiDiGraph:
    """Merge the pieces of each street, but not across a change of car access."""
    for _u, _v, data in graph.edges(data=True):
        data[CAR_ACCESS_ATTRIBUTE] = car_access(data).value
        data[CAR_LANES_ATTRIBUTE] = car_lanes(data)
        for tag in LANE_TAGS:
            if tag != "lanes":
                data.pop(tag, None)
    return ox.simplify_graph(
        graph,
        edge_attrs_differ=[CAR_ACCESS_ATTRIBUTE],
        edge_attr_aggs={"length": sum, "travel_time": sum, CAR_LANES_ATTRIBUTE: min},
    )
