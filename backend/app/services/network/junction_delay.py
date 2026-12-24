"""Seconds a car loses at a junction, by its control and the turn it makes.

Speed limits alone make every trip look too fast, and side-street trips most
of all: they turn, give way and turn again. Counting turns and traffic
controls cut the error of open-data driving times from 21% to 8% in Boeing and
Zhou (International Journal of Geographical Information Science, 2026). The
shortcut search and the traffic simulation share these rules, so a route costs
the same in both. The delays are typical averages for urban junctions, not
measured at each one.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# Road rank for priority at unsignalised junctions: the lower rank gives way.
ROAD_RANK = {
    "motorway": 7,
    "motorway_link": 6,
    "trunk": 6,
    "trunk_link": 5,
    "primary": 5,
    "primary_link": 4,
    "secondary": 4,
    "secondary_link": 3,
    "tertiary": 3,
    "tertiary_link": 2,
    "unclassified": 1,
    "residential": 1,
}
STRAIGHT_DEGREES = 35.0


@dataclass(frozen=True)
class JunctionDelays:
    signal_straight_s: float = 15.0
    signal_right_s: float = 12.0
    signal_left_s: float = 25.0
    give_way_s: float = 6.0
    give_way_left_extra_s: float = 6.0
    priority_left_s: float = 3.0

    def seconds(
        self,
        bearing_in: float,
        bearing_out: float,
        *,
        rank_in: int,
        top_rank: int,
        signalised: bool,
        legs: int,
    ) -> float:
        """Delay of one movement; ``legs`` counts the directed streets that meet."""
        if legs <= 2:
            return 0.0  # a bend or a change of way, not a junction
        turn = (bearing_out - bearing_in + 540.0) % 360.0 - 180.0
        # Driving on the right: a turn to the left crosses oncoming traffic.
        straight = abs(turn) < STRAIGHT_DEGREES
        left = not straight and turn <= 0
        if signalised:
            if straight:
                return self.signal_straight_s
            return self.signal_left_s if left else self.signal_right_s
        if rank_in < top_rank:
            # From the minor road: give way to the main road's traffic.
            return self.give_way_s + (self.give_way_left_extra_s if left else 0.0)
        return self.priority_left_s if left else 0.0


def is_signalised(node_tag: object, neighbours: int, legs: Iterable[tuple[str, int]]) -> bool:
    """Whether traffic lights run a junction.

    ``legs`` are the (street name, class rank) of the streets that meet there.
    OSM tags lights on the junction node or, often, on the stop lines just
    before it, which the simplified graph drops. So a junction also counts as
    signalised where a secondary or bigger road crosses another named tertiary
    or bigger road, as in most European cities.
    """
    if "traffic_signals" in str(node_tag or ""):
        return True
    if neighbours < 3:
        return False  # fewer than three neighbouring junctions: not a crossing
    streets: dict[str, int] = {}
    for name, rank in legs:
        if rank >= 3:
            streets[name] = max(streets.get(name, 0), rank)
    ranks = sorted(streets.values(), reverse=True)
    return len(ranks) >= 2 and ranks[0] >= 4 and ranks[1] >= 3


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    east = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.degrees(math.atan2(east, b[1] - a[1])) % 360.0


def street_bearings(
    data: Mapping[str, Any], start: tuple[float, float], end: tuple[float, float]
) -> tuple[float, float]:
    """Compass bearing of a street where it leaves ``start`` and where it reaches ``end``."""
    line = data.get("geometry")
    points = [point[:2] for point in line.coords] if hasattr(line, "coords") else []
    if len(points) < 2:
        return _bearing(start, end), _bearing(start, end)
    # Shapes may run either way; orient them from start to end.
    if math.dist(points[0], end) < math.dist(points[0], start):
        points.reverse()
    return _bearing(points[0], points[1]), _bearing(points[-2], points[-1])
