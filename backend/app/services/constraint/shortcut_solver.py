"""Find and close the routes that make a residential street worth cutting through.

A driver cuts through a neighbourhood when the residential route between two
main-road junctions is faster than staying on the main roads. This module
searches for exactly those routes over the whole network, whichever cell or
entry side they use, and closes them with as few filters as it can.

Times are those of the morning peak, because rat runs appear then and not at
3 a.m. Every route pays its speed limits and the usual delay of each junction
and turn it makes, and obeys turn bans. Main roads also pay for queues: each its
own where a timetable shows them, else the same factor everywhere.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field

import networkx as nx
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from app.models.schemas import TurnRestriction, VehicleClass
from app.services.constraint.closure_optimizer import (
    MAX_ROUNDS,
    BlockProblem,
    Closures,
    cheapest_closures,
)
from app.services.constraint.resident_access import (
    AccessOnEach,
    LegalTurns,
    ResidentAccess,
    Streets,
    TurnAccess,
)
from app.services.importers.timetable_delay import PeakDelays
from app.services.network.car_access import CarAccess, car_access
from app.services.network.junction_delay import (
    ROAD_RANK,
    JunctionDelays,
    is_signalised,
    street_bearings,
)
from app.services.network.turn_graph import (
    TurnGraphBuilder,
    _travel_time_seconds,
    edge_allows_vehicle,
)
from app.services.parallel import spread

type Street = tuple[int, int]
# One direction of one street: from junction, to junction, edge key.
type State = tuple[int, int, int]

# A street this short between two main-road junctions is part of one junction,
# such as the crossing between the carriageways of a boulevard. A filter there
# would block turns on the main road, not a shortcut.
JUNCTION_LINK_MAX_M = 40.0
# How much longer than the residential route the main-road search looks before
# it reports the main-road route as missing.
MISSING_MAIN_ROUTE_S = 300.0
# What it costs to let residents through a closure, in ordinary closures: a
# camera and a permit list instead of a bollard.
RESIDENT_GATE_EXTRA_COST = 16.0
# Longer than any route, for a street that is closed.
CLOSED_S = 1e9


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
    # Cost of the closures, and the least any plan without shortcuts can cost.
    cost: float = 0.0
    lower_bound: float = 0.0
    # Blocks of streets that needed closures, and those with a proven best plan.
    blocks: int = 0
    blocks_proven: int = 0


@dataclass
class _Block:
    """Residential streets whose closures can affect one another.

    Route searches run on a graph whose points are, in order, the directed
    streets, a start and an end for each main-road junction around the block.
    """

    streets: list[Street]
    junctions: list[int]
    states: list[State]
    routes: csr_matrix
    seconds: np.ndarray
    # Which street each step of the route graph enters, or -1.
    street_of_step: np.ndarray
    street_of_state: np.ndarray
    # Main-road seconds between the junctions around the block, and how far the
    # search for them went. A longer route shows as infinite.
    by_main: np.ndarray | None = None
    main_horizon_s: float = 0.0

    @property
    def first_start(self) -> int:
        return len(self.states)

    @property
    def first_end(self) -> int:
        return len(self.states) + len(self.junctions)


class ShortcutSolver:
    """Closes every residential shortcut between main-road junctions.

    ``car`` is the network open to any car and ``access`` the one open to
    residents (who may pass destination-only gates), both as planned so far.
    ``main_streets`` are the directed node pairs of the main roads. Main roads
    are slowed by ``peak_delays`` where given, else by ``main_delay_factor``.
    Without ``junction_delays`` junctions cost nothing. With ``obey_signs`` off,
    drivers ignore "destination only" signs.
    """

    def __init__(
        self,
        car: nx.MultiDiGraph,
        main_streets: Iterable[Street],
        *,
        access: nx.MultiDiGraph | None = None,
        turn_restrictions: Iterable[TurnRestriction] = (),
        main_delay_factor: float = 1.5,
        peak_delays: PeakDelays | None = None,
        junction_delays: JunctionDelays | None = JunctionDelays(),  # noqa: B008 - frozen
        min_saving_seconds: float = 10.0,
        obey_signs: bool = True,
        closure_cost: Callable[[int, int], float] | None = None,
    ) -> None:
        self.main_delay_factor = main_delay_factor
        self.peak_delays = peak_delays
        self.junction_delays = junction_delays
        self.min_saving_seconds = min_saving_seconds
        self._closure_cost = closure_cost or (lambda _u, _v: 1.0)
        # Streets through traffic may already not use: signed "destination only",
        # permit streets and bus-only roads. A shortcut along one is a matter
        # for enforcement, and a main road that is one gives no main-road route.
        allowed = {CarAccess.OPEN} if obey_signs else {CarAccess.OPEN, CarAccess.DESTINATION}
        # Two streets can join the same junctions; the open one keeps the pair open.
        roads = nx.MultiDiGraph()
        roads.add_nodes_from(car.nodes(data=True))
        roads.add_edges_from(
            (u, v, key, data)
            for u, v, key, data in car.edges(keys=True, data=True)
            if u != v and car_access(data) in allowed
        )
        barred = set(car.edges()) - set(roads.edges())
        main = {(u, v) for u, v in main_streets} | {(v, u) for u, v in main_streets}
        main -= barred
        self.main_nodes = {node for pair in main for node in pair}
        for u, v, data in roads.edges(data=True):
            if (
                (u, v) not in main
                and u in self.main_nodes
                and v in self.main_nodes
                and float(data.get("length", 0) or 0) < JUNCTION_LINK_MAX_M
            ):
                main |= {(u, v), (v, u)} - barred
        self._main = main
        restrictions = list(turn_restrictions)
        self._read_roads(roads, restrictions)
        self._read_access(car, access if access is not None else car, restrictions)
        self._build_main_routes()
        self.blocks = self._build_blocks()

    # Reading the network

    def _read_roads(self, roads: nx.MultiDiGraph, restrictions: list[TurnRestriction]) -> None:
        """Directed streets with their seconds, and legal movements with their delay."""
        turns = TurnGraphBuilder(roads, restrictions).build(VehicleClass.CAR).graph
        self._states: list[State] = sorted(turns)
        number = {state: index for index, state in enumerate(self._states)}
        arriving: dict[int, list[State]] = defaultdict(list)
        leaving: dict[int, list[State]] = defaultdict(list)
        bearings: dict[State, tuple[float, float]] = {}
        ranks: dict[State, int] = {}
        names: dict[State, str] = {}
        self._seconds = np.zeros(len(self._states))
        for state in self._states:
            u, v, key = state
            data = roads[u][v][key]
            arriving[v].append(state)
            leaving[u].append(state)
            kind = data.get("highway")
            ranks[state] = ROAD_RANK.get(str(kind[0] if isinstance(kind, list) else kind), 0)
            label = data.get("name") or data.get("osmid")
            names[state] = str(label[0] if isinstance(label, list) else label)
            ends = [
                (float(roads.nodes[n].get("x", 0.0)), float(roads.nodes[n].get("y", 0.0)))
                for n in (u, v)
            ]
            bearings[state] = street_bearings(data, *ends)
            seconds = max(0.5, _travel_time_seconds(data))
            if (u, v) in self._main:
                if self.peak_delays is not None:
                    seconds += self.peak_delays.seconds(u, v, float(data.get("length", 0) or 0))
                else:
                    seconds *= self.main_delay_factor
            self._seconds[number[state]] = seconds

        self._moves: list[tuple[int, int, float]] = []
        # Least delay of getting into each street, and out of it: from or to a
        # main road (first row), else any street (second). A street no legal
        # movement leads into cannot start a shortcut.
        way_in = np.full((2, len(self._states)), np.inf)
        way_out = np.full((2, len(self._states)), np.inf)
        for node in sorted(set(arriving) | set(leaving)):
            legs = arriving[node] + leaving[node]
            top_rank = max(ranks[leg] for leg in legs)
            signalised = is_signalised(
                roads.nodes[node].get("highway"),
                len({other for leg in legs for other in leg[:2]} - {node}),
                ((names[leg], ranks[leg]) for leg in legs),
            )
            for before in arriving[node]:
                for after in turns.successors(before):
                    delay = 0.0
                    if self.junction_delays is not None:
                        delay = self.junction_delays.seconds(
                            bearings[before][1],
                            bearings[after][0],
                            rank_in=ranks[before],
                            top_rank=top_rank,
                            signalised=signalised,
                            legs=len(legs),
                        )
                    a, b = number[before], number[after]
                    self._moves.append((a, b, delay))
                    row = int(before[:2] not in self._main)
                    way_in[row, b] = min(way_in[row, b], delay)
                    row = int(after[:2] not in self._main)
                    way_out[row, a] = min(way_out[row, a], delay)
            for state in legs:
                # Where a road simply begins or ends there is no movement to ban.
                index = number[state]
                u, v = state[:2]
                if u == node and all(other[0] == v for other in arriving[node]):
                    way_in[0, index] = 0.0
                if v == node and all(other[1] == u for other in leaving[node]):
                    way_out[0, index] = 0.0
        self._way_in = np.where(np.isfinite(way_in[0]), way_in[0], way_in[1])
        self._way_out = np.where(np.isfinite(way_out[0]), way_out[0], way_out[1])

    def _read_access(
        self,
        car: nx.MultiDiGraph,
        access: nx.MultiDiGraph,
        restrictions: list[TurnRestriction],
    ) -> None:
        self._joined: dict[int, dict[int, set[int]]] = {}
        self._access: set[Street] = {
            (u, v)
            for u, v, data in access.edges(data=True)
            if u != v and edge_allows_vehicle(data, VehicleClass.PERMIT)
        }
        # The same without the streets that need a permit.
        self._access_for_all = {
            (u, v)
            for u, v, data in car.edges(data=True)
            if u != v and car_access(data) in {CarAccess.OPEN, CarAccess.DESTINATION}
        }
        # Residents have access when they can reach the connected main network,
        # not merely a stub of main road inside their own neighbourhood.
        roads = nx.DiGraph()
        roads.add_nodes_from(self.main_nodes)
        roads.add_edges_from(state[:2] for state in self._states if state[:2] in self._main)
        self._anchors: set[int] = max(
            nx.strongly_connected_components(roads), key=len, default=set()
        )
        turns = TurnGraphBuilder(access, restrictions).build(VehicleClass.PERMIT).graph
        self._turns = [
            self._legal_turns(turns, {way for way in turns if way[:2] in ways})
            for ways in (self._access, self._access_for_all)
        ]

    def _legal_turns(self, turns: nx.DiGraph, ways: set[State]) -> LegalTurns:
        """The turns signs allow between some streets; on a side street anyone may turn round."""
        found = LegalTurns()
        main = {way for way in ways if way[:2] in self._main and self._anchors.issuperset(way[:2])}
        back = {way[1::-1]: way for way in sorted(ways, reverse=True)}
        for way in sorted(ways):
            u, v = way[:2]
            found.leaving[u].append(way)
            found.arriving[v].append(way)
            found.after[way] = [after for after in turns.successors(way) if after in ways]
            if way[:2] not in self._main and (u, v) in back:
                found.after[way].append(back[u, v])
            for after in found.after[way]:
                found.before[after].append(way)
            if main.intersection(found.after[way]):
                found.to_main.add(way)
            if way in main:
                found.from_main.update(found.after[way])
        return found

    def _build_main_routes(self) -> None:
        """The main-road network, with a start and an end point at each junction."""
        main = [i for i, state in enumerate(self._states) if state[:2] in self._main]
        number = {state: index for index, state in enumerate(main)}
        junctions = sorted(self.main_nodes)
        self._main_junction = {node: index for index, node in enumerate(junctions)}
        size = len(main) + 2 * len(junctions)
        steps: list[tuple[int, int, float]] = [
            (number[a], number[b], delay + self._seconds[b])
            for a, b, delay in self._moves
            if a in number and b in number
        ]
        for state, index in number.items():
            u, v, _key = self._states[state]
            begin = len(main) + self._main_junction[u]
            end = len(main) + len(junctions) + self._main_junction[v]
            steps.append((begin, index, self._entry(state)))
            steps.append((index, end, self._way_out[state]))
        self._main_states = len(main)
        self._main_routes = _matrix(steps, size)

    def _entry(self, state: int) -> float:
        return float(self._way_in[state] + self._seconds[state])

    def _build_blocks(self) -> list[_Block]:
        """Split the residential streets into blocks that can be solved one by one.

        Streets share a block when a route or a resident's way out can use both
        without touching the connected main network.
        """
        group: dict[int, int] = {}

        def find(node: int) -> int:
            while group.setdefault(node, node) != node:
                group[node] = group[group[node]]
                node = group[node]
            return node

        minor = [i for i, state in enumerate(self._states) if state[:2] not in self._main]
        for u, v in [*self._access, *(self._states[i][:2] for i in minor)]:
            if u not in self._anchors and v not in self._anchors:
                a, b = sorted((find(u), find(v)))
                group[b] = a
        members: dict[Street, list[int]] = defaultdict(list)
        for index in minor:
            u, v, _key = self._states[index]
            inside = [node for node in (u, v) if node not in self._anchors]
            # A street from main road to main road is a block of its own.
            members[(find(inside[0]), -1) if inside else street(u, v)].append(index)
        block_of = {index: key for key, indices in members.items() for index in indices}
        moves: dict[Street, list[tuple[int, int, float]]] = defaultdict(list)
        for a, b, delay in self._moves:
            # Routes that touch a main road on the way are two shortcuts, not one.
            if a in block_of and b in block_of and self._states[a][1] not in self.main_nodes:
                moves[block_of[a]].append((a, b, delay))
        return [self._block(members[key], moves[key]) for key in sorted(members)]

    def _block(self, members: list[int], moves: list[tuple[int, int, float]]) -> _Block:
        states = [self._states[index] for index in members]
        number = {index: position for position, index in enumerate(members)}
        streets = sorted({street(u, v) for u, v, _key in states})
        street_number = {item: index for index, item in enumerate(streets)}
        junctions = sorted({n for state in states for n in state[:2] if n in self.main_nodes})
        junction = {node: index for index, node in enumerate(junctions)}
        steps = [(number[a], number[b], delay + self._seconds[b]) for a, b, delay in moves]
        for index, position in number.items():
            u, v, _key = self._states[index]
            if u in junction and np.isfinite(self._way_in[index]):
                steps.append((len(states) + junction[u], position, self._entry(index)))
            if v in junction and np.isfinite(self._way_out[index]):
                end = len(states) + len(junctions) + junction[v]
                steps.append((position, end, float(self._way_out[index])))
        routes = _matrix(steps, len(states) + 2 * len(junctions))
        of_state = np.array([street_number[street(u, v)] for u, v, _key in states], dtype=int)
        # Points past the directed streets are junctions, which stay open.
        of_point = np.concatenate([of_state, np.full(2 * len(junctions), -1)])
        return _Block(
            streets=streets,
            junctions=junctions,
            states=states,
            routes=routes,
            seconds=routes.data.copy(),
            street_of_step=of_point[routes.indices],
            street_of_state=of_state,
        )

    # Searching

    def _search(
        self, block: _Block, closed: Collection[int]
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Residential seconds and main-road savings between junctions, and the way there."""
        shut = np.zeros(len(block.streets) + 1, dtype=bool)  # last: steps into no street
        shut[list(closed)] = True
        block.routes.data[:] = np.where(shut[block.street_of_step], CLOSED_S, block.seconds)
        count = len(block.junctions)
        starts = np.arange(block.first_start, block.first_start + count)
        seconds, before = dijkstra(
            block.routes, indices=starts, return_predecessors=True, limit=CLOSED_S / 2
        )
        minor = seconds[:, block.first_end :]
        np.fill_diagonal(minor, np.inf)
        reached = np.isfinite(minor)
        needed = float(minor[reached].max(initial=0.0)) + MISSING_MAIN_ROUTE_S
        if block.by_main is None or needed > block.main_horizon_s:
            # Closures lengthen residential routes. Look further than needed, so
            # that the next longer one seldom starts another search.
            block.main_horizon_s = 2.0 * needed
            block.by_main = self._by_main(block)
        saving = np.full(minor.shape, -np.inf)
        saving[reached] = np.minimum(block.by_main[reached] - minor[reached], MISSING_MAIN_ROUTE_S)
        return minor, saving, before

    def _by_main(self, block: _Block) -> np.ndarray:
        numbers = np.array([self._main_junction[node] for node in block.junctions])
        first_end = self._main_states + len(self._main_junction)
        return dijkstra(
            self._main_routes, indices=self._main_states + numbers, limit=block.main_horizon_s
        )[:, first_end + numbers]

    def _found(
        self, block: _Block, closed: Collection[int]
    ) -> Iterable[tuple[list[int], float, float]]:
        """States, seconds and saving of each shortcut left with some streets closed."""
        if len(block.junctions) < 2:
            return
        minor, saving, before = self._search(block, closed)
        for start, end in np.argwhere(saving >= self.min_saving_seconds).tolist():
            row = before[start]
            path = []
            point = int(row[block.first_end + end])
            while point < block.first_start:
                path.append(point)
                point = int(row[point])
            yield path[::-1], float(minor[start, end]), float(saving[start, end])

    def _shortcuts(self, block: _Block, closed: Collection[int] = ()) -> list[Shortcut]:
        found = []
        for path, seconds, saving in self._found(block, closed):
            states = [block.states[index] for index in path]
            nodes = (states[0][0], *(state[1] for state in states))
            found.append(Shortcut(nodes, seconds, saving))
        return found

    def find(self) -> list[Shortcut]:
        """Every shortcut in the network as it stands, largest saving first."""
        found = [item for block in self.blocks for item in self._shortcuts(block)]
        return sorted(found, key=lambda item: (-item.saving_seconds, item.path))

    def review(self, closed: Collection[Street]) -> tuple[list[Shortcut], set[Street]]:
        """Shortcuts left with these streets closed, and the closures that stop none."""
        left: list[Shortcut] = []
        idle: set[Street] = set()
        for block in self.blocks:
            shut = {index for index, item in enumerate(block.streets) if item in closed}
            found = self._shortcuts(block, shut)
            left += found
            idle |= {
                block.streets[item]
                for item in shut
                if len(list(self._found(block, shut - {item}))) <= len(found)
            }
        return left, idle

    # Closing

    def solve(self, *, max_rounds: int = MAX_ROUNDS, workers: int = 1) -> ShortcutDesign:
        """Close every shortcut as cheaply as possible without cutting anyone off.

        More rounds prove more blocks best; ``workers`` solves blocks side by side.
        """
        design = ShortcutDesign()
        busy = [
            (index, len(list(self._found(block, ())))) for index, block in enumerate(self.blocks)
        ]
        busy = [(index, count) for index, count in busy if count]
        # The hardest blocks first, so that no worker is left alone at the end.
        busy.sort(key=lambda item: (-len(self.blocks[item[0]].streets), item))
        plans = dict(
            spread(
                lambda index: (index, self._solve_block(self.blocks[index], max_rounds)),
                [index for index, _count in busy],
                workers,
            )
        )
        for index, count in sorted(busy):
            block, plan = self.blocks[index], plans[index]
            design.shortcuts_before += count
            design.filters += [block.streets[item] for item in sorted(plan.filters)]
            design.gates += [block.streets[item] for item in sorted(plan.gates)]
            design.cost += plan.cost
            design.lower_bound += plan.lower_bound
            design.blocks += 1
            design.blocks_proven += plan.lower_bound >= plan.cost
            design.remaining += self._shortcuts(block, plan.closed)
        return design

    def _solve_block(self, block: _Block, max_rounds: int = MAX_ROUNDS) -> Closures:
        cost = [float(self._closure_cost(*item)) for item in block.streets]

        def shortcuts(closed: Collection[int]) -> list[Streets]:
            return [
                frozenset(block.street_of_state[path].tolist())
                for path, _seconds, _saving in self._found(block, closed)
            ]

        networks: list[ResidentAccess] = []
        for ways, turns in zip((self._access, self._access_for_all), self._turns, strict=True):
            around = self._anchors, self._neighbours(ways)
            for network in (
                ResidentAccess(block.streets, ways, *around),
                TurnAccess(block.streets, turns, *around),
            ):
                if all(
                    (network.place, network.steps) != (other.place, other.steps)
                    for other in networks
                ):
                    networks.append(network)
        return cheapest_closures(
            BlockProblem(
                filter_cost=cost,
                gate_cost=[item + RESIDENT_GATE_EXTRA_COST for item in cost],
                shortcuts=shortcuts,
                residents=AccessOnEach(networks) if len(networks) > 1 else networks[0],
            ),
            max_rounds,
        )

    def _neighbours(self, ways: set[Street]) -> dict[int, set[int]]:
        """Junctions joined by a street in ``ways``, in either direction."""
        if id(ways) not in self._joined:
            joined = self._joined[id(ways)] = defaultdict(set)
            for u, v in ways:
                joined[u].add(v)
                joined[v].add(u)
        return self._joined[id(ways)]


def _matrix(steps: list[tuple[int, int, float]], size: int) -> csr_matrix:
    """Graph matrix that keeps the fastest of parallel steps."""
    best: dict[tuple[int, int], float] = {}
    for a, b, seconds in steps:
        if np.isfinite(seconds):
            # A zero would read as "no step" in a sparse matrix.
            best[a, b] = min(best.get((a, b), np.inf), max(float(seconds), 1e-6))
    places = np.array(sorted(best), dtype=np.int32).reshape(-1, 2)
    values = np.array([best[a, b] for a, b in places.tolist()], dtype=float)
    matrix = csr_matrix((values, (places[:, 0], places[:, 1])), shape=(size, size))
    matrix.sort_indices()
    return matrix
