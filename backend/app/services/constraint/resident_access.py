"""Keep a way in and out for everyone who lives around the streets being closed."""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order, maximum_flow

type Streets = frozenset[int]
# From one place to another along a street, or -1 for one that stays open.
type Step = tuple[int, int, int]
# From one junction to another, and which of the streets between them.
type DirectedStreet = tuple[int, int, int]

# One open street, in the whole numbers the minimum cut works with.
FLOW_UNIT = 10_000


class ResidentAccess:
    """Who around a block of ``streets`` can drive to and from the main network.

    ``access`` holds the directed streets residents may use, ``anchors`` the
    junctions of the main network and ``neighbours`` the junctions joined by any
    street in ``access``. A street is known by its place in ``streets``.
    """

    def __init__(
        self,
        streets: list[tuple[int, int]],
        access: set[tuple[int, int]],
        anchors: set[int],
        neighbours: dict[int, set[int]],
    ) -> None:
        number = {item: index for index, item in enumerate(streets)}
        # Junctions of the block and of what hangs on it; main roads end the walk.
        inside = {node for item in streets for node in item if node not in anchors}
        queue = sorted(inside)
        for node in queue:
            for other in sorted(neighbours.get(node, ())):
                if other not in anchors and other not in inside:
                    inside.add(other)
                    queue.append(other)
        # The main network is one place, 0; no junction has that number inside.
        self.place = {node: index for index, node in enumerate(sorted(inside), start=1)}
        # The places at either end of each street, where its users have to get by.
        self.ends = [{self.place[node] for node in item if node in inside} for item in streets]
        # More places that a closure can cut off, with the street each one is on.
        self.beside: list[dict[int, int]] = [{} for _ in streets]
        self.links: list[tuple[int, int, int]] = []
        # Ways out of each place and ways into it, as (other place, street or -1).
        # The second list holds the same steps seen from the other side.
        self.steps = [[[] for _ in range(len(inside) + 1)] for _way in (0, 1)]
        for node in sorted(inside):
            for other in sorted(neighbours.get(node, ())):
                if other in inside and other < node:
                    continue
                a, b = self.place[node], self.place.get(other, 0)
                item = number.get((min(node, other), max(node, other)), -1)
                self.links.append((a, b, item))
                for start, end, open_way in (
                    (a, b, (node, other) in access),
                    (b, a, (other, node) in access),
                ):
                    if open_way:
                        self.steps[0][start].append((end, item))
                        self.steps[1][end].append((start, item))
        self.before = [self._spread(1 - way, {0}, frozenset()) for way in (0, 1)]

    def _spread(self, way: int, start: set[int], closed: Collection[int]) -> set[int]:
        """Places reached from ``start`` along the ways out (0) or against them (1)."""
        seen = set(start)
        queue = list(start)
        steps = self.steps[way]
        for place in queue:
            for other, item in steps[place]:
                if other not in seen and item not in closed:
                    seen.add(other)
                    queue.append(other)
        return seen

    def _ends(self, closed: Collection[int]) -> set[int]:
        """Places next to some closed streets, but not on them."""
        return {place for item in closed for place in self.ends[item]} | {
            place
            for item in closed
            for place, own in self.beside[item].items()
            if own not in closed
        }

    def stranded_by(self, filters: Collection[int]) -> list[Streets]:
        """Sets of ``filters`` that each cut off someone who had access."""
        closed = set(filters)
        # Whoever relied on a closed street can still get to one of its ends.
        ends = self._ends(closed)
        found: dict[Streets, None] = {}
        for way in (0, 1):  # out to the main network, and in from it
            connected = self._spread(1 - way, {0}, closed)
            for place in sorted((ends & self.before[way]) - connected):
                # The closures around this place, then those around everything
                # that is cut off with it: usually fewer, so a stronger rule.
                near = self._spread(way, {place}, closed)
                far = set(near)
                queue = sorted(near)
                for item in queue:
                    for other, _street in self.steps[way][item]:
                        if other not in far and other not in connected:
                            far.add(other)
                            queue.append(other)
                found[self._rim(way, near)] = None
                found[self._rim(way, far)] = None
        return list(found)

    def _rim(self, way: int, area: set[int]) -> Streets:
        """Streets that lead out of an area (or into it)."""
        return frozenset(
            item for place in area for other, item in self.steps[way][place] if other not in area
        )

    def nearly_stranded_by(self, degrees: Mapping[int, float]) -> list[Streets]:
        """Sets of partly closed streets that leave less than one whole way out or in."""
        ends = self._ends(degrees)
        size = len(self.steps[0])
        found: dict[Streets, None] = {}
        for way in (0, 1):
            room: dict[tuple[int, int], int] = defaultdict(int)
            for place, steps in enumerate(self.steps[way]):
                for other, item in steps:
                    room[place, other] += round(FLOW_UNIT * max(0.0, 1 - degrees.get(item, 0.0)))
            places = np.array(sorted(room)).reshape(-1, 2)
            values = np.array([room[a, b] for a, b in places.tolist()], dtype=np.int32)
            network = csr_matrix((values, (places[:, 0], places[:, 1])), shape=(size, size))
            for place in sorted(ends & self.before[way]):
                flow = maximum_flow(network, place, 0)
                if flow.flow_value > 0.999 * FLOW_UNIT:
                    continue
                left = network - flow.flow
                left.data[left.data < 0] = 0
                left.eliminate_zeros()
                area = breadth_first_order(left, place, return_predecessors=False)
                found[self._rim(way, set(area.tolist()))] = None
        return list(found)

    def chains(self) -> list[Streets]:
        """Groups of streets of which any two filters cut someone off.

        Two streets cut a network in two exactly when every loop through one
        uses the other. Marking each loop with a random number and each street
        with the sum of its loops (exclusive or) gives such streets equal marks.
        """
        served = self.before[0] & self.before[1]
        links = [link for link in self.links if link[0] in served and link[1] in served]
        joined: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for index, (a, b, _item) in enumerate(links):
            joined[a].append((b, index))
            joined[b].append((a, index))
        parent: dict[int, tuple[int, int]] = {}
        order = [0]
        seen = {0}
        for place in order:
            for other, index in joined[place]:
                if other not in seen:
                    seen.add(other)
                    parent[other] = (place, index)
                    order.append(other)
        tree = {index for _place, index in parent.values()}
        chance = random.Random(0)
        mark = [0] * len(links)
        total: dict[int, int] = defaultdict(int)
        for index, (a, b, _item) in enumerate(links):
            if index not in tree and a in seen and b in seen:
                mark[index] = chance.getrandbits(64)
                total[a] ^= mark[index]
                total[b] ^= mark[index]
        for place in reversed(order[1:]):
            above, index = parent[place]
            mark[index] = total[place]
            total[above] ^= total[place]
        groups: dict[int, set[int]] = defaultdict(set)
        for index, (_a, _b, item) in enumerate(links):
            if item >= 0 and mark[index]:
                groups[mark[index]].add(item)
        return [frozenset(group) for group in groups.values() if len(group) > 1]

    def flows(self) -> list[tuple[list[Step], set[int]]]:
        """For each way: every step, and the places that need one whole way through."""
        return [
            (
                [
                    (place, other, item)
                    for place, steps in enumerate(self.steps[way])
                    for other, item in steps
                    if place in self.before[way] and other in self.before[way]
                ],
                {place for ends in self.ends for place in ends} & self.before[way],
            )
            for way in (0, 1)
        ]


@dataclass
class LegalTurns:
    """Directed streets, and which of them may follow which."""

    leaving: dict[int, list[DirectedStreet]] = field(default_factory=lambda: defaultdict(list))
    arriving: dict[int, list[DirectedStreet]] = field(default_factory=lambda: defaultdict(list))
    after: dict[DirectedStreet, list[DirectedStreet]] = field(default_factory=dict)
    before: dict[DirectedStreet, list[DirectedStreet]] = field(
        default_factory=lambda: defaultdict(list)
    )
    # Those that lead onto the main network, and those that may be entered from it.
    to_main: set[DirectedStreet] = field(default_factory=set)
    from_main: set[DirectedStreet] = field(default_factory=set)


class TurnAccess(ResidentAccess):
    """The same, for drivers who make only the turns that signs allow.

    Its places are directed streets, plus two for each junction: one where people
    set out, and one where they arrive.
    """

    def __init__(
        self,
        streets: list[tuple[int, int]],
        turns: LegalTurns,
        anchors: set[int],
        neighbours: dict[int, set[int]],
    ) -> None:
        super().__init__(streets, set(), anchors, neighbours)
        number = {item: index for index, item in enumerate(streets)}
        inside = sorted(self.place)
        ways = sorted({s for node in inside for s in (*turns.leaving[node], *turns.arriving[node])})
        place = {way: index for index, way in enumerate(ways, start=1)}
        begin = {node: len(ways) + 1 + index for index, node in enumerate(inside)}
        finish = {node: item + len(inside) for node, item in begin.items()}
        self.ends = [
            {point[node] for node in item if node in begin for point in (begin, finish)}
            for item in streets
        ]
        # Whoever drives up to a closed street needs another way on that is legal
        # from there, which may be less than people who set out there can choose.
        self.beside = [
            {
                place[way]: number.get((min(way[:2]), max(way[:2])), -1)
                for node in item
                for way in (*turns.arriving[node], *turns.leaving[node])
                if way in place
            }
            for item in streets
        ]
        self.steps = [[[] for _ in range(1 + len(ways) + 2 * len(inside))] for _way in (0, 1)]

        def step(start: int, end: int, item: int) -> None:
            self.steps[0][start].append((end, item))
            self.steps[1][end].append((start, item))

        for way, here in place.items():
            u, v = way[:2]
            item = number.get((min(u, v), max(u, v)), -1)
            if u in begin:
                step(begin[u], here, item)
            elif way in turns.from_main or any(other not in place for other in turns.before[way]):
                step(0, here, item)
            if v in finish:
                step(here, finish[v], -1)
            elif way in turns.to_main:
                step(here, 0, -1)
                continue
            # Where signs keep a street off the main road, go on to the next one.
            for after in turns.after.get(way, ()):
                a, b = after[:2]
                step(here, place.get(after, 0), number.get((min(a, b), max(a, b)), -1))
        self.before = [self._spread(1 - way, {0}, frozenset()) for way in (0, 1)]

    def chains(self) -> list[Streets]:
        """None: a street without turns already gives those that hold here."""
        return []


class AccessOnEach:
    """People keep the access they have today on each of several networks.

    A street behind a permit is a way in for its permit holders only, so whoever
    can do without it today must still be able to.
    """

    def __init__(self, networks: list[ResidentAccess]) -> None:
        self.networks = networks

    def stranded_by(self, filters: Collection[int]) -> list[Streets]:
        return list(dict.fromkeys(s for n in self.networks for s in n.stranded_by(filters)))

    def nearly_stranded_by(self, degrees: Mapping[int, float]) -> list[Streets]:
        return list(dict.fromkeys(s for n in self.networks for s in n.nearly_stranded_by(degrees)))

    def chains(self) -> list[Streets]:
        return list(dict.fromkeys(s for n in self.networks for s in n.chains()))

    def flows(self) -> list[tuple[list[Step], set[int]]]:
        return [way for n in self.networks for way in n.flows()]
