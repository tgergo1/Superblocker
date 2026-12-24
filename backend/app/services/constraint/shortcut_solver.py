"""Find and close the routes that make a residential street worth cutting through.

A driver cuts through a neighbourhood when the residential route between two
main-road junctions is faster than staying on the main roads. This module
searches for exactly those routes over the whole network, whichever cell or
entry side they use, and closes them with as few filters as it can.

It works on road times alone. Main roads are slowed by a delay factor for
queues and signals, because rat runs appear at the peak and not at 3 a.m.
"""

from __future__ import annotations

import heapq
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import networkx as nx

from app.models.schemas import TurnRestriction, VehicleClass
from app.services.network.car_access import CarAccess, car_access
from app.services.network.turn_graph import (
    TurnGraphBuilder,
    _travel_time_seconds,
    edge_allows_vehicle,
)

type Street = tuple[int, int]

# A street this short between two main-road junctions is part of one junction,
# such as the crossing between the carriageways of a boulevard. A filter there
# would block turns on the main road, not a shortcut.
JUNCTION_LINK_MAX_M = 40.0
# How much longer than the residential route the main-road search looks before
# it reports the main-road route as missing.
MISSING_MAIN_ROUTE_S = 300.0


def street(u: int, v: int) -> Street:
    """Undirected key of the street between two junctions."""
    return (u, v) if u < v else (v, u)


@dataclass(frozen=True)
class Shortcut:
    """A residential route between two main-road junctions that beats the main roads."""

    path: tuple[int, ...]
    minor_seconds: float
    saving_seconds: float

    @property
    def streets(self) -> list[Street]:
        return [street(a, b) for a, b in zip(self.path, self.path[1:], strict=False)]


@dataclass
class ShortcutDesign:
    """Streets to close, and what is left afterwards."""

    # Closed to all cars; every street keeps another way in and out.
    filters: list[Street] = field(default_factory=list)
    # Closed to through traffic only: the street is some residents' only way.
    gates: list[Street] = field(default_factory=list)
    shortcuts_before: int = 0
    remaining: list[Shortcut] = field(default_factory=list)


class ShortcutSolver:
    """Closes every residential shortcut between main-road junctions.

    ``car`` is the network open to any car and ``access`` the one open to
    residents (who may pass destination-only gates), both as planned so far.
    ``main_streets`` are the directed node pairs of the main roads. With
    ``obey_signs`` off, drivers ignore "destination only" signs.
    """

    def __init__(
        self,
        car: nx.MultiDiGraph,
        main_streets: Iterable[Street],
        *,
        access: nx.MultiDiGraph | None = None,
        turn_restrictions: Iterable[TurnRestriction] = (),
        main_delay_factor: float = 1.5,
        min_saving_seconds: float = 10.0,
        obey_signs: bool = True,
        closure_cost: Callable[[int, int], float] | None = None,
    ) -> None:
        self.main_delay_factor = main_delay_factor
        self.min_saving_seconds = min_saving_seconds
        self._closure_cost = closure_cost or (lambda _u, _v: 1.0)
        self._costs: dict[Street, float] = {}
        # Streets through traffic may already not use: signed "destination only",
        # permit streets and bus-only roads. A shortcut along one is a matter
        # for enforcement, and a main road that is one gives no main-road route.
        allowed = {CarAccess.OPEN} if obey_signs else {CarAccess.OPEN, CarAccess.DESTINATION}
        # Two streets can join the same junctions; the open one keeps the pair open.
        roads = [(u, v, data) for u, v, data in car.edges(data=True) if car_access(data) in allowed]
        barred = {(u, v) for u, v in car.edges()} - {(u, v) for u, v, _data in roads}
        main = {(u, v) for u, v in main_streets} | {(v, u) for u, v in main_streets}
        main -= barred
        self.main_nodes = {node for pair in main for node in pair}
        for u, v, data in roads:
            if (
                (u, v) not in main
                and u in self.main_nodes
                and v in self.main_nodes
                and float(data.get("length", 0) or 0) < JUNCTION_LINK_MAX_M
            ):
                main |= {(u, v), (v, u)} - barred
        self._main = main
        self._minor: dict[int, dict[int, float]] = defaultdict(dict)
        for u, v, data in roads:
            if u == v or (u, v) in main:
                continue
            seconds = max(0.5, _travel_time_seconds(data))
            self._minor[u][v] = min(seconds, self._minor[u].get(v, float("inf")))
        self._access_out: dict[int, set[int]] = defaultdict(set)
        self._access_in: dict[int, set[int]] = defaultdict(set)
        for u, v, data in (access if access is not None else car).edges(data=True):
            if u != v and edge_allows_vehicle(data, VehicleClass.PERMIT):
                self._access_out[u].add(v)
                self._access_in[v].add(u)
        self._build_main_roads(car, list(turn_restrictions))
        self._sources_by_part = self._minor_parts()
        self._had_access: dict[int, bool] = {}

    def _build_main_roads(self, car: nx.MultiDiGraph, restrictions: list[TurnRestriction]) -> None:
        roads = nx.MultiDiGraph()
        roads.add_nodes_from((node, car.nodes[node]) for node in self.main_nodes if node in car)
        for u, v, key, data in car.edges(keys=True, data=True):
            if (u, v) in self._main:
                roads.add_edge(u, v, key, **data)
        turns = TurnGraphBuilder(roads, restrictions).build(VehicleClass.CAR).graph
        self._main_seconds = {
            state: max(0.5, float(data["travel_time_s"])) * self.main_delay_factor
            for state, data in turns.nodes(data=True)
        }
        self._main_next = {state: list(turns.successors(state)) for state in turns}
        self._main_from: dict[int, list] = defaultdict(list)
        for state in turns:
            self._main_from[state[0]].append(state)
        components = nx.strongly_connected_components(nx.DiGraph(roads))
        # Residents have access when they can reach the connected main network,
        # not merely a stub of main road inside their own neighbourhood.
        self._anchors = max(components, key=len, default=set())

    def _minor_parts(self) -> dict[int, list[int]]:
        """Main-road junctions around each block of connected residential streets."""
        joined: dict[int, set[int]] = defaultdict(set)
        for u, targets in self._minor.items():
            for v in targets:
                joined[u].add(v)
                joined[v].add(u)
        part: dict[int, int] = {}
        sources: dict[int, set[int]] = defaultdict(set)
        for start in sorted(joined):
            if start in part or start in self.main_nodes:
                continue
            index = len(sources) + 1
            part[start] = index
            queue = [start]
            for node in queue:
                for other in joined[node]:
                    if other in self.main_nodes:
                        sources[index].add(other)
                    elif other not in part:
                        part[other] = index
                        queue.append(other)
        self._part = part
        return {index: sorted(nodes) for index, nodes in sources.items()}

    def _sources_near(self, item: Street) -> list[int]:
        """Junctions whose shortcuts could use ``item``."""
        for node in item:
            if node in self._part:
                return self._sources_by_part.get(self._part[node], [])
        return list(item)

    def _minor_routes(self, start: int) -> tuple[dict[int, float], dict[int, int]]:
        """Fastest residential routes from a main-road junction to other ones."""
        best = {start: 0.0}
        parent: dict[int, int] = {}
        settled: dict[int, float] = {}
        queue = [(0.0, start)]
        while queue:
            seconds, node = heapq.heappop(queue)
            if node in settled:
                continue
            settled[node] = seconds
            if node != start and node in self.main_nodes:
                continue
            for other, cost in self._minor.get(node, {}).items():
                if seconds + cost < best.get(other, float("inf")):
                    best[other] = seconds + cost
                    parent[other] = node
                    heapq.heappush(queue, (seconds + cost, other))
        return (
            {n: s for n, s in settled.items() if n in self.main_nodes and n != start},
            parent,
        )

    def _main_routes(self, start: int, targets: set[int], limit: float) -> dict[int, float]:
        """Main-road seconds from ``start`` to each target within ``limit``."""
        found: dict[int, float] = {}
        best: dict[tuple, float] = {}
        queue = []
        for state in self._main_from.get(start, ()):
            best[state] = self._main_seconds[state]
            queue.append((best[state], state))
        heapq.heapify(queue)
        settled = set()
        while queue and len(found) < len(targets):
            seconds, state = heapq.heappop(queue)
            if seconds > limit:
                break
            if state in settled:
                continue
            settled.add(state)
            if state[1] in targets:
                found.setdefault(state[1], seconds)
            for following in self._main_next[state]:
                total = seconds + self._main_seconds[following]
                if total < best.get(following, float("inf")):
                    best[following] = total
                    heapq.heappush(queue, (total, following))
        return found

    def shortcuts_from(self, start: int, *, exact: bool = False) -> list[Shortcut]:
        """Residential routes out of ``start`` that save at least the minimum time.

        Without ``exact`` a saving is only a lower bound, which is enough to
        decide what to close and much cheaper to compute.
        """
        minor, parent = self._minor_routes(start)
        if not minor:
            return []
        margin = MISSING_MAIN_ROUTE_S if exact else self.min_saving_seconds
        main = self._main_routes(start, set(minor), max(minor.values()) + margin)
        result = []
        for target, seconds in minor.items():
            # No main-road route within reach always counts as a shortcut.
            saving = main[target] - seconds if target in main else margin
            if saving < self.min_saving_seconds:
                continue
            path = [target]
            while path[-1] != start:
                path.append(parent[path[-1]])
            result.append(Shortcut(tuple(reversed(path)), seconds, saving))
        return result

    def find(self) -> list[Shortcut]:
        """Every shortcut in the network as it stands, largest saving first."""
        found = [
            item
            for start in sorted(self.main_nodes)
            if self._minor.get(start)
            for item in self.shortcuts_from(start, exact=True)
        ]
        return sorted(found, key=lambda item: (-item.saving_seconds, item.path))

    def _cost(self, item: Street) -> float:
        if item not in self._costs:
            self._costs[item] = self._closure_cost(*item)
        return self._costs[item]

    def _close(self, item: Street) -> tuple:
        u, v = item
        removed = []
        for a, b in ((u, v), (v, u)):
            seconds = self._minor.get(a, {}).pop(b, None)
            had_access = b in self._access_out.get(a, ())
            if had_access:
                self._access_out[a].discard(b)
                self._access_in[b].discard(a)
            removed.append((a, b, seconds, had_access))
        return tuple(removed)

    def _open(self, removed: tuple, *, cars: bool = True, residents: bool = True) -> None:
        for a, b, seconds, had_access in removed:
            if cars and seconds is not None:
                self._minor[a][b] = seconds
            if residents and had_access:
                self._access_out[a].add(b)
                self._access_in[b].add(a)

    def _reaches_main(self, node: int) -> bool:
        """Whether a resident at ``node`` can drive to and from the main network."""
        for neighbours in (self._access_out, self._access_in):
            seen = {node}
            queue = [node]
            for current in queue:
                if current in self._anchors:
                    break
                for other in neighbours.get(current, ()):
                    if other not in seen:
                        seen.add(other)
                        queue.append(other)
            else:
                return False
        return True

    def _strands(self, item: Street, removed: tuple) -> bool:
        """Whether closing ``item`` (already closed) cut off either of its ends.

        Any junction that relied on the street can still get to one of its
        ends, so checking the two ends covers all of them.
        """
        for node in item:
            if self._reaches_main(node):
                continue
            if node not in self._had_access:
                self._open(removed, cars=False)
                self._had_access[node] = self._reaches_main(node)
                for a, b, _seconds, had_access in removed:
                    if had_access:
                        self._access_out[a].discard(b)
                        self._access_in[b].discard(a)
            if self._had_access[node]:
                return True
        return False

    def solve(self) -> ShortcutDesign:
        """Close every shortcut, each time on the street that stops the most.

        Streets some residents depend on are left for last and get a gate that
        lets residents through. Closures made unnecessary by later ones are
        taken out again at the end.
        """
        design = ShortcutDesign()
        routes: dict[int, list[Shortcut]] = {
            start: self.shortcuts_from(start)
            for start in sorted(self.main_nodes)
            if self._minor.get(start)
        }
        design.shortcuts_before = sum(map(len, routes.values()))
        users: dict[Street, set[tuple[int, int]]] = defaultdict(set)

        def index(start: int, *, add: bool) -> None:
            for item in routes.get(start, ()):
                for used in item.streets:
                    if add:
                        users[used].add((start, item.path[-1]))
                    else:
                        users[used].discard((start, item.path[-1]))

        for start in routes:
            index(start, add=True)

        closed: dict[Street, tuple] = {}
        needed: set[Street] = set()
        for gates in (False, True):
            queue = [
                (-len(pairs) / self._cost(item), item) for item, pairs in users.items() if pairs
            ]
            heapq.heapify(queue)
            while queue:
                priority, item = heapq.heappop(queue)
                count = len(users[item])
                if not count or (not gates and item in needed):
                    continue
                current = -count / self._cost(item)
                if current != priority:
                    heapq.heappush(queue, (current, item))
                    continue
                removed = self._close(item)
                if gates:
                    self._open(removed, cars=False)
                    design.gates.append(item)
                elif self._strands(item, removed):
                    self._open(removed)
                    needed.add(item)
                    continue
                else:
                    design.filters.append(item)
                closed[item] = removed
                for start in sorted({start for start, _target in users[item]}):
                    index(start, add=False)
                    routes[start] = self.shortcuts_from(start)
                    index(start, add=True)
                    for shortcut in routes[start]:
                        for used in shortcut.streets:
                            heapq.heappush(queue, (-len(users[used]) / self._cost(used), used))

        self._drop_unneeded(design, closed)
        design.remaining = self.find()
        return design

    def _drop_unneeded(self, design: ShortcutDesign, closed: dict[Street, tuple]) -> None:
        """Reopen each closure that no shortcut needs any more, gates first."""
        for items in (design.gates, design.filters):
            for item in list(items):
                self._open(closed[item])
                if any(self.shortcuts_from(start) for start in self._sources_near(item)):
                    self._close(item)
                    if items is design.gates:
                        self._open(closed[item], cars=False)
                else:
                    items.remove(item)
