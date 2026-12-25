import networkx as nx
import pytest

from app.models.schemas import VehicleClass
from app.services.constraint.shortcut_solver import ShortcutSolver
from app.services.network.car_access import (
    CarAccess,
    barrier_access,
    car_access,
    car_lanes,
    simplify_by_access,
)
from app.services.network.turn_graph import edge_allows_vehicle
from tests.test_shortcut_solver import MAIN, network


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({}, CarAccess.OPEN),
        ({"vehicle": "no", "psv": "yes"}, CarAccess.CLOSED),  # Lánchíd
        ({"motor_vehicle": "destination"}, CarAccess.DESTINATION),
        ({"vehicle": "permit"}, CarAccess.PERMIT),
        ({"access": "no", "motor_vehicle": "destination"}, CarAccess.DESTINATION),
        ({"vehicle": "no", "motorcar": "yes"}, CarAccess.OPEN),
        ({"vehicle": ["destination", "no"]}, CarAccess.CLOSED),
        ({"access": "something else"}, CarAccess.OPEN),
    ],
)
def test_access_tags_say_who_may_drive(tags, expected):
    assert car_access(tags) == expected


def test_permit_streets_are_for_residents_only():
    data = {"vehicle": "permit"}
    assert not edge_allows_vehicle(data, VehicleClass.CAR)
    assert edge_allows_vehicle(data, VehicleClass.PERMIT)
    assert not edge_allows_vehicle({"vehicle": "no"}, VehicleClass.PERMIT)


def test_simplifying_keeps_the_point_where_access_changes():
    graph = nx.MultiDiGraph(crs="EPSG:4326", simplified=False)
    for node in range(1, 5):
        graph.add_node(node, x=node / 1000, y=0.0)
    for u, v, tags in ((1, 2, {}), (2, 3, {}), (3, 4, {"vehicle": "no"})):
        for a, b in ((u, v), (v, u)):
            graph.add_edge(a, b, osmid=u, highway="residential", length=80.0, **tags)
    result = simplify_by_access(graph)
    assert set(result.nodes) == {1, 3, 4}
    assert car_access(result.edges[1, 3, 0]) == CarAccess.OPEN
    assert car_access(result.edges[3, 4, 0]) == CarAccess.CLOSED


def test_merged_tags_always_come_in_the_same_order():
    graph = nx.MultiDiGraph(crs="EPSG:4326", simplified=False)
    for node in range(1, 5):
        graph.add_node(node, x=node / 1000, y=0.0)
    pieces = (("residential", "B utca"), ("tertiary", "C utca"), ("living_street", "A utca"))
    for u, (highway, name) in enumerate(pieces, start=1):
        for a, b in ((u, u + 1), (u + 1, u)):
            graph.add_edge(a, b, osmid=u, highway=highway, name=name, length=80.0)
    for _u, _v, data in simplify_by_access(graph).edges(data=True):
        assert data["highway"] == ["tertiary", "residential", "living_street"]
        assert data["name"] == ["A utca", "B utca", "C utca"]


def test_signed_street_is_a_shortcut_only_for_drivers_who_ignore_the_sign():
    graph = network((1, 10), (10, 11), (11, 4))
    for a, b in ((10, 11), (11, 10)):
        graph.edges[a, b, 0]["motor_vehicle"] = "destination"
    assert ShortcutSolver(graph, MAIN).find() == []
    assert len(ShortcutSolver(graph, MAIN, obey_signs=False).find()) == 2


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"oneway": True, "lanes": "2"}, 2),
        ({"oneway": False, "lanes": "4"}, 2),  # the tag counts both directions
        ({"oneway": False, "lanes": "3"}, 1.5),
        ({}, 1),
        ({"oneway": False, "lanes": "7", "lanes:forward": "3", "lanes:psv:forward": "1"}, 2),
        ({"oneway": False, "lanes": "7", "lanes:backward": "4", "reversed": True}, 4),
        ({"oneway": True, "lanes": "3", "psv:lanes": "yes|yes|designated"}, 2),
        ({"oneway": True, "lanes": "3", "access:lanes": "yes|yes|no", "lanes:psv": "1"}, 2),
        ({"oneway": True, "lanes": ["3", "2"]}, 2),
        ({"oneway": True, "lanes": "1", "lanes:psv": "1"}, 1),
    ],
)
def test_car_lanes_leave_out_the_other_direction_and_bus_lanes(tags, expected):
    assert car_lanes(tags) == expected


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({}, CarAccess.OPEN),
        ({"barrier": "bollard"}, CarAccess.CLOSED),
        ({"barrier": "bollard", "motor_vehicle": "permit"}, CarAccess.PERMIT),
        ({"barrier": "block", "access": "yes", "motor_vehicle": "no"}, CarAccess.CLOSED),
        ({"barrier": "gate"}, CarAccess.OPEN),
        ({"barrier": "lift_gate", "access": "private"}, CarAccess.PERMIT),
        ({"barrier": "height_restrictor"}, CarAccess.OPEN),
        ({"barrier": "toll_booth", "access": "no"}, CarAccess.OPEN),
    ],
)
def test_barriers_say_who_may_pass(tags, expected):
    assert barrier_access(tags) == expected


def test_a_bollard_shuts_the_street_but_leaves_both_ends_open():
    graph = nx.MultiDiGraph(crs="EPSG:4326", simplified=False)
    for node in range(1, 5):
        graph.add_node(node, x=node / 1000, y=0.0)
    graph.nodes[3]["barrier"] = "bollard"
    for u, v, length in ((1, 2, 80.0), (2, 3, 80.0), (3, 4, 20.0)):
        for a, b in ((u, v), (v, u)):
            graph.add_edge(a, b, osmid=7, highway="residential", length=length)
    result = simplify_by_access(graph)
    assert set(result.nodes) == {1, 3, 4}
    for a, b in ((1, 3), (3, 1)):
        assert car_access(result.edges[a, b, 0]) == CarAccess.OPEN
    for a, b in ((3, 4), (4, 3)):
        assert car_access(result.edges[a, b, 0]) == CarAccess.CLOSED


def test_a_rule_for_one_direction_holds_for_that_direction_only():
    tags = {"vehicle:backward": "no", "vehicle": "destination"}
    assert car_access(tags) == CarAccess.DESTINATION
    assert car_access({**tags, "reversed": True}) == CarAccess.CLOSED
