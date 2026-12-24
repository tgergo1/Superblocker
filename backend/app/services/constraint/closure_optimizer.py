"""Fewest closures that stop every shortcut in a block of streets, with proof.

Choosing streets so that each shortcut meets a closure is a minimum hitting set,
except that closing a street creates new shortcuts, so the full list is unknown
at the start. The implicit hitting set method (Moreno-Centeno and Karp,
Operations Research, 2013) handles that: solve an integer programme for the
shortcuts known so far, search the closed network for ones it missed, add them
and repeat. Nothing it has not seen can make a plan cheaper, so each answer is a
lower bound, and the first answer without a missed shortcut is the best plan.

Closures must also leave every resident a way in and out. That is added the same
way: a set of closures that strands someone becomes a rule that at least one of
them stays open, or lets residents through. Such rules are found early, on the
relaxed programme where a street can be partly closed, by a minimum cut.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, OptimizeResult, milp
from scipy.sparse import csr_matrix

from app.services.constraint.resident_access import AccessOnEach, ResidentAccess, Streets

# Limits on work, not on time, so that every run gives the same plan.
MAX_ROUNDS = 12
MAX_BRANCHES = 200
MAX_RELAXED_ROUNDS = 10
NEW_ROWS = 100
ROUNDS_BEFORE_ROUTING = 6
MAX_STREETS_TO_ROUTE = 100
# Tries to better a plan that is not proven best, by redoing a random part of it.
REPAIR_TRIES = 400
REPAIR_SHARE = 0.3
# Extra ways to complete each answer, to learn more shortcuts per round.
VARIATIONS = 4


@dataclass
class Closures:
    """Streets closed to all cars, and streets closed to all but residents."""

    filters: set[int] = field(default_factory=set)
    gates: set[int] = field(default_factory=set)
    cost: float = 0.0
    # No plan can cost less; equal to ``cost`` when this one is proven best.
    lower_bound: float = 0.0
    rounds: int = 0

    @property
    def closed(self) -> set[int]:
        return self.filters | self.gates


@dataclass
class BlockProblem:
    """One block of streets, numbered from 0, with whole-number costs.

    ``shortcuts`` lists the streets of each shortcut left with some closed.
    """

    filter_cost: Sequence[float]
    gate_cost: Sequence[float]
    shortcuts: Callable[[Collection[int]], list[Streets]]
    residents: ResidentAccess | AccessOnEach


def _cost(problem: BlockProblem, plan: Closures) -> float:
    return sum(problem.filter_cost[item] for item in plan.filters) + sum(
        problem.gate_cost[item] for item in plan.gates
    )


class _Rules:
    """Rows of the integer programme, without duplicates.

    Most known shortcuts are stopped by closures that others already force, so
    the programme holds only the ``active`` ones and takes in more as it breaks
    them. That keeps it small.
    """

    def __init__(self, problem: BlockProblem) -> None:
        self.problem = problem
        self.stop: dict[Streets, None] = {}
        self.active: dict[Streets, None] = {}
        self.keep: dict[Streets, None] = {}
        residents = problem.residents
        self.only_ways_home = {
            item for item in range(len(problem.filter_cost)) if residents.stranded_by((item,))
        }
        self.chains = residents.chains()
        # Whether the programme itself routes every resident, which is slower
        # than rules that forbid the closures seen to strand someone.
        self.route_residents = False

    def add_shortcuts(self, found: Iterable[Streets]) -> None:
        self.stop.update(dict.fromkeys(found))

    def _activate(self, closed: np.ndarray) -> bool:
        """Take in known shortcuts that ``closed``, per street, does not stop."""
        paths = list(self.stop)
        sizes = np.array([len(path) for path in paths])
        items = np.fromiter((item for path in paths for item in path), dtype=int)
        stopped = np.add.reduceat(closed[items], np.cumsum(sizes) - sizes)
        missed = np.flatnonzero(stopped < 1 - 1e-6)
        # Least stopped first, and short ones first, which say the most.
        order = np.lexsort((missed, sizes[missed], np.round(stopped[missed], 3)))
        for index in missed[order[:NEW_ROWS]].tolist():
            self.active[paths[index]] = None
        return bool(missed.size)

    def add_stranding(self, found: Iterable[Streets]) -> bool:
        """Whether any of the rules is new."""
        known = len(self.keep)
        self.keep.update(dict.fromkeys(found))
        return len(self.keep) > known

    def tighten(self) -> None:
        """Add the stranding rules that partly closed streets already break."""
        for _ in range(MAX_RELAXED_ROUNDS):
            streets, result = self._solve(whole=False)
            if result.x is None:
                return
            degrees = {
                item: float(share)
                for item, share in zip(streets, result.x, strict=False)
                if share > 1e-6
            }
            if not self.add_stranding(self.problem.residents.nearly_stranded_by(degrees)):
                return

    def cheapest(self, upper: float) -> tuple[Closures, float] | None:
        """Best plan for the rules so far and a bound no plan can beat."""
        # Costs are whole, so a gap under one unit already proves the best plan.
        streets, result = self._solve(whole=True, gap=0.9 / max(upper, 1.0))
        if result.x is None:
            return None
        count = len(streets)
        chosen = np.flatnonzero(result.x[: 2 * count] > 0.5)
        plan = Closures(
            filters={streets[item] for item in chosen if item < count},
            gates={streets[item - count] for item in chosen if item >= count},
        )
        plan.filters -= plan.gates
        bound = result.mip_dual_bound if result.mip_dual_bound is not None else 0.0
        return plan, math.ceil(bound - 1e-6)

    def _solve(self, *, whole: bool, gap: float = 0.0) -> tuple[list[int], OptimizeResult]:
        """Solve for the filter, then the gate, of each street some shortcut uses."""
        streets = sorted(set().union(*self.stop))
        if not self.active:
            self._activate(np.zeros(len(self.problem.filter_cost)))
        while True:
            result = self._solve_active(streets, whole=whole, gap=gap)
            if result.x is None:
                return streets, result
            closed = np.zeros(len(self.problem.filter_cost))
            closed[streets] = result.x[: len(streets)] + result.x[len(streets) : 2 * len(streets)]
            if not self._activate(closed):
                return streets, result

    def _solve_active(self, streets: list[int], *, whole: bool, gap: float) -> OptimizeResult:
        column = {item: index for index, item in enumerate(streets)}
        count = len(streets)
        cost = [self.problem.filter_cost[item] for item in streets]
        cost += [self.problem.gate_cost[item] for item in streets]
        most = [float(item not in self.only_ways_home) for item in streets] + [1.0] * count
        rows: list[int] = []
        columns: list[int] = []
        values: list[float] = []
        low: list[float] = []
        high: list[float] = []

        def add(items: Iterable[int], least: float, limit: float, by: float = 1.0) -> None:
            for item in items:
                rows.append(len(low))
                columns.append(item)
                values.append(by)
            low.append(least)
            high.append(limit)

        for path in self.active:
            closed = [column[item] for item in path]
            add([*closed, *(count + item for item in closed)], 1, np.inf)
        for group in self.keep:
            if group <= column.keys():
                add((column[item] for item in group), -np.inf, len(group) - 1)
        for group in self.chains:
            known = [column[item] for item in group if item in column]
            if len(known) > 1:
                add(known, -np.inf, 1)
        if self.route_residents and whole:
            for steps, places in self.problem.residents.flows():
                # Everyone sends one unit to the main network; a filter stops it.
                total = float(len(places))
                balance: dict[int, list[tuple[int, float]]] = defaultdict(list)
                for start, end, item in steps:
                    step = len(cost)
                    cost.append(0.0)
                    most.append(total)
                    balance[start].append((step, 1.0))
                    balance[end].append((step, -1.0))
                    if item in column:
                        rows += [len(low)] * 2
                        columns += [step, column[item]]
                        values += [1.0, total]
                        low.append(-np.inf)
                        high.append(total)
                for place, terms in sorted(balance.items()):
                    if place == 0:
                        continue
                    rows += [len(low)] * len(terms)
                    columns += [step for step, _sign in terms]
                    values += [sign for _step, sign in terms]
                    low.append(float(place in places))
                    high.append(np.inf)
        matrix = csr_matrix((values, (rows, columns)), shape=(len(low), len(cost)))
        integrality = np.zeros(len(cost))
        integrality[: 2 * count] = int(whole)
        return milp(
            np.array(cost),
            constraints=LinearConstraint(matrix, low, high),
            integrality=integrality,
            bounds=Bounds(0, most),
            options={"mip_rel_gap": gap, "node_limit": MAX_BRANCHES},
        )


def _completed(
    problem: BlockProblem, start: Closures, rules: _Rules, chance: random.Random | None = None
) -> Closures:
    """Turn ``start`` into a plan that works, closing the busiest street each time.

    Every shortcut met on the way becomes a rule, which is what makes the
    integer programme catch up in a few rounds. ``chance`` varies the order, to
    meet other shortcuts.
    """

    def left(closed: Collection[int]) -> list[Streets]:
        found = problem.shortcuts(closed)
        rules.add_shortcuts(found)
        return found

    def rank(users: dict[int, int], cost: Sequence[float]) -> list[int]:
        weight = {
            item: count / cost[item] * (chance.random() if chance else 1.0)
            for item, count in sorted(users.items())
        }
        return sorted(weight, key=lambda item: (-weight[item], item))

    plan = Closures(gates=set(start.gates))
    if problem.residents.stranded_by(start.filters):
        left(start.closed)
        order = sorted(start.filters)
        if chance:
            chance.shuffle(order)
        for item in order:
            if not problem.residents.stranded_by(plan.filters | {item}):
                plan.filters.add(item)
    else:
        plan.filters = set(start.filters)
    needed = set(rules.only_ways_home)
    while found := left(plan.closed):
        users: dict[int, int] = {}
        for path in found:
            for item in path:
                users[item] = users.get(item, 0) + 1
        for item in rank(users, problem.filter_cost):
            if item in needed:
                continue
            if problem.residents.stranded_by(plan.filters | {item}):
                needed.add(item)
                continue
            plan.filters.add(item)
            break
        else:
            # Every street left is some residents' only way: let them through.
            plan.gates.add(rank(users, problem.gate_cost)[0])
    for kind in (plan.gates, plan.filters):
        for item in sorted(kind, key=lambda item: (-problem.filter_cost[item], item)):
            kind.remove(item)
            if left(plan.closed):
                kind.add(item)
    plan.cost = _cost(problem, plan)
    return plan


def _repaired(
    problem: BlockProblem, best: Closures, rules: _Rules, chance: random.Random, enough: float
) -> Closures:
    """Reopen a random part of the best plan and close it again, many times."""

    def kept(items: set[int]) -> set[int]:
        return {item for item in sorted(items) if chance.random() > REPAIR_SHARE}

    for _ in range(REPAIR_TRIES):
        if best.cost <= enough:
            break
        start = Closures(kept(best.filters), kept(best.gates))
        candidate = _completed(problem, start, rules, chance)
        if candidate.cost <= best.cost:
            best = candidate
    return best


def cheapest_closures(problem: BlockProblem, max_rounds: int = MAX_ROUNDS) -> Closures:
    """The cheapest working plan for one block, or the best found and its bound.

    Blocks of more than 100 streets get fewer rounds, as each takes longer.
    """
    max_rounds = math.ceil(max_rounds * min(1.0, 100 / max(len(problem.filter_cost), 1)))
    first = problem.shortcuts(())
    if not first:
        return Closures()
    rules = _Rules(problem)
    rules.add_shortcuts(first)
    best = _completed(problem, Closures(), rules)
    chance = random.Random(0)
    bound = 0.0
    rounds = 0
    while bound < best.cost and rounds < max_rounds:
        rounds += 1
        rules.tighten()
        known = len(rules.stop) + len(rules.keep)
        answer = rules.cheapest(best.cost)
        if answer is None:
            break
        plan, answer_bound = answer
        bound = max(bound, answer_bound)
        rules.add_stranding(problem.residents.stranded_by(plan.filters))
        for order in (None, *[chance] * VARIATIONS):
            candidate = _completed(problem, plan, rules, order)
            if candidate.cost < best.cost:
                best = candidate
            if candidate.closed == plan.closed:
                break  # nothing was missed
        if len(rules.stop) + len(rules.keep) == known and rules.route_residents:
            break  # out of branches: a further round would give the same answer
        rules.route_residents = (
            rounds >= ROUNDS_BEFORE_ROUTING and len(problem.filter_cost) <= MAX_STREETS_TO_ROUTE
        )
    if bound < best.cost:
        best = _repaired(problem, best, rules, chance, bound)
    best.lower_bound = min(bound, best.cost)
    best.rounds = rounds
    return best
