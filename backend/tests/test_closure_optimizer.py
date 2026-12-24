import itertools
import random

import pytest

from app.services.constraint.closure_optimizer import BlockProblem, cheapest_closures
from app.services.constraint.resident_access import ResidentAccess


def residents(streets, *, one_way=(), main=(0,)):
    access = {pair for u, v in streets for pair in ((u, v), (v, u))} - set(one_way)
    neighbours = {}
    for u, v in access:
        neighbours.setdefault(u, set()).add(v)
        neighbours.setdefault(v, set()).add(u)
    return ResidentAccess(list(streets), access, set(main), neighbours)


def test_two_streets_that_are_the_only_ways_home_cannot_both_close():
    # 1 and 2 hang on the main road (0) by two streets.
    around = residents([(0, 1), (1, 2), (0, 2)])
    assert around.stranded_by((0,)) == []
    assert frozenset({0, 1}) in around.stranded_by((0, 1))
    assert set().union(*around.chains()) == {0, 1, 2}


def test_a_one_way_street_can_be_the_only_way_in():
    # Both streets lead home but one of them only out.
    around = residents([(0, 1), (0, 2), (1, 2)], one_way={(0, 2), (2, 0)})
    assert around.stranded_by((0,)) == [frozenset({0})]
    around = residents([(0, 1), (0, 2), (1, 2)], one_way={(0, 2)})
    assert around.stranded_by((0,)) == [frozenset({0})]
    assert around.stranded_by((1,)) == []


def test_half_closed_streets_leave_too_little_room():
    around = residents([(0, 1), (1, 2), (0, 2)])
    assert around.nearly_stranded_by({0: 0.5, 2: 0.4}) == []
    found = around.nearly_stranded_by({0: 0.6, 2: 0.6})
    assert found and all(cut <= {0, 1, 2} and len(cut) == 2 for cut in found)


def _random_block(seed):
    chance = random.Random(seed)
    streets = sorted(
        {tuple(sorted(chance.sample(range(5), 2))) for _ in range(chance.randint(6, 9))}
    )[:7]
    one_way = {street for street in streets if chance.random() < 0.25}
    around = residents(streets, one_way=one_way)
    routes = [
        (
            frozenset(chance.sample(range(len(streets)), chance.randint(1, min(4, len(streets))))),
            chance.randint(0, 2),
        )
        for _ in range(6)
    ]

    def shortcuts(closed):
        # Slower routes only show once as many faster ones are closed.
        stopped = sum(1 for route, _rank in routes if route & set(closed))
        return [route for route, rank in routes if not route & set(closed) and rank <= stopped]

    costs = [chance.choice([1.0, 1.0, 3.0]) for _ in streets]
    return BlockProblem(costs, [cost + 4 for cost in costs], shortcuts, around)


@pytest.mark.parametrize("seed", range(25))
def test_the_answer_is_as_cheap_as_trying_every_plan(seed):
    problem = _random_block(seed)
    count = len(problem.filter_cost)
    cheapest = float("inf")
    for choice in itertools.product((0, 1, 2), repeat=count):
        filters = {item for item in range(count) if choice[item] == 1}
        gates = {item for item in range(count) if choice[item] == 2}
        cost = sum(problem.filter_cost[item] for item in filters)
        cost += sum(problem.gate_cost[item] for item in gates)
        if cost >= cheapest or problem.shortcuts(filters | gates):
            continue
        if not problem.residents.stranded_by(filters):
            cheapest = cost
    plan = cheapest_closures(problem)
    assert not problem.shortcuts(plan.closed)
    assert not problem.residents.stranded_by(plan.filters)
    assert plan.cost == plan.lower_bound == cheapest


def test_without_rounds_the_plan_still_works_but_proves_nothing():
    problem = _random_block(1)
    plan = cheapest_closures(problem, max_rounds=0)
    assert not problem.shortcuts(plan.closed)
    assert plan.lower_bound == 0
