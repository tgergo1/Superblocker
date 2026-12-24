"""Keep a way in and out for everyone who lives around the streets being closed."""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Collection, Mapping

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order, maximum_flow

type Streets = frozenset[int]
# From one place to another along a street, or -1 for one that stays open.
type Step = tuple[int, int, int]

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
        self.ends = [[node for node in item if node in inside] for item in streets]
        # The main network is one place, 0; no junction has that number inside.
        self.place = {node: index for index, node in enumerate(sorted(inside), start=1)}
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

    def stranded_by(self, filters: Collection[int]) -> list[Streets]:
        """Sets of ``filters`` that each cut off someone who had access."""
        closed = set(filters)
        # Whoever relied on a closed street can still get to one of its ends.
        ends = {self.place[node] for item in closed for node in self.ends[item]}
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
        ends = {self.place[node] for item in degrees for node in self.ends[item]}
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
                {self.place[node] for ends in self.ends for node in ends} & self.before[way],
            )
            for way in (0, 1)
        ]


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
