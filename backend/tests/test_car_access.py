import networkx as nx
import pytest

from app.models.schemas import VehicleClass
from app.services.constraint.shortcut_solver import ShortcutSolver
from app.services.network.car_access import CarAccess, car_access, simplify_by_access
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


def test_signed_street_is_a_shortcut_only_for_drivers_who_ignore_the_sign():
    graph = network((1, 10), (10, 11), (11, 4))
    for a, b in ((10, 11), (11, 10)):
        graph.edges[a, b, 0]["motor_vehicle"] = "destination"
    assert ShortcutSolver(graph, MAIN).find() == []
    assert len(ShortcutSolver(graph, MAIN, obey_signs=False).find()) == 2
