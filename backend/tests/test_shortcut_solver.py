import networkx as nx
import pytest
from shapely.geometry import LineString, Point

from app.models.schemas import BoundingBox, ModificationType, TurnRestriction, VehicleClass
from app.services.constraint.shortcut_solver import ShortcutSolver
from app.services.importers.timetable_delay import PeakDelays
from app.services.network.junction_delay import JunctionDelays
from app.services.network.turn_graph import TurnGraphBuilder
from app.services.partitioning.city_partitioner import CityPartitioner

MAIN = [(1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 1)]


def network(*residential, main=MAIN, length=100.0, main_length=400.0):
    """A ring of main roads (junctions 1-6) with residential streets inside it."""
    places = {1: (0, 0), 2: (0, 4), 3: (4, 4), 4: (8, 4), 5: (8, 0), 6: (4, 0)}
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node, (x, y) in places.items():
        graph.add_node(node, x=x / 1000, y=y / 1000)
    for index, node in enumerate(
        sorted({n for street in residential for n in street} - set(places))
    ):
        graph.add_node(node, x=(1 + index) / 1000, y=0.002)
    for osm_id, (u, v) in enumerate([*main, *residential], start=100):
        is_main = (u, v) in main
        for a, b in ((u, v), (v, u)):
            graph.add_edge(
                a,
                b,
                0,
                osmid=osm_id,
                highway="secondary" if is_main else "residential",
                length=main_length if is_main else length,
            )
    return graph


def solve(graph, **options):
    return ShortcutSolver(graph, MAIN, **options).solve()


def test_shortcut_between_two_main_roads_is_closed_with_one_filter():
    design = solve(network((1, 10), (10, 11), (11, 4)))
    assert design.shortcuts_before == 2  # both directions
    assert len(design.filters) == 1
    assert design.gates == [] and design.remaining == []


def test_one_filter_goes_where_it_stops_the_most_shortcuts():
    # Four arms meet in a street that every shortcut uses.
    design = solve(
        network((1, 10), (2, 10), (10, 11), (11, 4), (11, 5)),
        min_saving_seconds=30.0,
        junction_delays=None,
    )
    assert design.filters == [(10, 11)]


def test_slow_route_past_the_main_road_is_left_open():
    graph = network((1, 10), (10, 11), (11, 2), length=600.0)
    assert solve(graph).filters == []


def test_a_detour_slower_than_a_long_main_road_is_left_open():
    # The quick way through takes 24 seconds, the main road about 520, and the
    # ways round either half of the quick one over 600. So one closure is enough.
    slow = [(1, 11), (11, 10), (10, 12), (12, 4)]
    graph = network((1, 10), (10, 4), *slow, main_length=2_400.0)
    for a, b in slow:
        graph.edges[a, b, 0]["length"] = graph.edges[b, a, 0]["length"] = 2_500.0
    design = solve(graph, main_delay_factor=1.0, junction_delays=None)
    assert design.shortcuts_before == 2
    assert design.cost == design.lower_bound == len(design.filters) == 1


def test_shortcuts_appear_when_main_roads_slow_down():
    # 30 km/h for 3 x 110 m against 50 km/h for 400 m: slower at night, faster at the peak.
    graph = network((1, 10), (10, 11), (11, 2), length=110.0)
    assert solve(graph, main_delay_factor=1.0, junction_delays=None).filters == []
    assert len(solve(graph, main_delay_factor=2.0, junction_delays=None).filters) == 1


def test_the_timetable_decides_which_main_road_drivers_avoid():
    # The same side street beside two main roads; only the first one queues.
    graph = network((1, 10), (10, 11), (11, 2), (4, 12), (12, 13), (13, 5), length=110.0)
    queue = PeakDelays({(1, 2): 100.0, (2, 1): 100.0, (4, 5): 0.0, (5, 4): 0.0})
    design = solve(graph, peak_delays=queue, junction_delays=None)
    assert design.shortcuts_before == 2
    assert len(design.filters) == 1
    assert set(design.filters[0]) <= {1, 2, 10, 11}


def test_giving_way_and_turning_make_a_side_street_slower():
    # 1-2 has no junction on the way; the side street gives way where it ends.
    graph = network((1, 10), (10, 11), (11, 2), length=70.0)
    plain = ShortcutSolver(graph, MAIN, main_delay_factor=1.3, junction_delays=None).find()
    assert {(item.path[0], item.path[-1]) for item in plain} == {(1, 2), (2, 1)}
    costly = JunctionDelays(give_way_s=30.0, signal_straight_s=0, signal_right_s=0, signal_left_s=0)
    for node in graph:
        graph.nodes[node]["highway"] = ""
    for _u, _v, data in graph.edges(data=True):
        data["name"] = data["highway"]  # one main road round the block: no lights
    slowed = ShortcutSolver(graph, MAIN, main_delay_factor=1.3, junction_delays=costly).find()
    assert slowed == []


def test_a_turn_ban_on_a_side_street_ends_its_shortcut():
    graph = network((1, 10), (10, 11), (11, 4))
    ban = TurnRestriction(
        restriction_id="ban",
        from_osm_id=106,
        to_osm_id=107,
        via_node_id=10,
        kind="no_turn",
        source="test",
    )
    found = ShortcutSolver(graph, MAIN, turn_restrictions=[ban]).find()
    assert [item.path for item in found] == [(4, 11, 10, 1)]


def test_a_street_nobody_may_turn_into_is_no_shortcut():
    graph = network((1, 10), (10, 4))
    bans = [
        TurnRestriction(
            restriction_id=f"ban-{main}",
            from_osm_id=main,
            to_osm_id=106,
            via_node_id=1,
            kind="no_turn",
            source="test",
        )
        for main in (100, 105)
    ]
    found = ShortcutSolver(graph, MAIN, turn_restrictions=bans).find()
    assert [item.path for item in found] == [(4, 10, 1)]


def test_the_design_says_how_good_it_can_get():
    design = solve(network((1, 10), (10, 11), (11, 4), (10, 3), (11, 6), (11, 12)))
    assert design.blocks == design.blocks_proven == 1
    assert design.cost == design.lower_bound == len(design.filters)


def test_link_between_the_carriageways_of_one_road_is_never_closed():
    graph = network((1, 4), length=20.0)
    design = solve(graph)
    assert design.filters == [] and design.remaining == []


def test_street_that_is_the_only_way_home_gets_a_gate():
    # 10 can only be reached one way in and one way out, so closing either strands it.
    graph = network((1, 10), (10, 4))
    graph.remove_edge(10, 1)
    graph.remove_edge(4, 10)
    design = solve(graph)
    assert design.filters == []
    assert len(design.gates) == 1
    assert design.remaining == []


@pytest.mark.parametrize(("end", "main_streets"), [(1, (100, 105)), (4, (102, 103))])
def test_a_way_out_through_a_banned_turn_is_no_way_out(end, main_streets):
    # Junction 10 lies between 1 and 4, but signs let nobody turn onto the main
    # road at one of the two. The closure belongs there, not at the other end.
    graph = network((1, 10), (10, 4))
    side_street = graph.edges[end, 10, 0]["osmid"]
    bans = [
        TurnRestriction(
            restriction_id=f"ban-{number}",
            from_osm_id=side_street,
            via_node_id=end,
            to_osm_id=number,
            kind="no_turn",
            source="test",
        )
        for number in main_streets
    ]
    # An iterator can be read only once, and both searches need the bans.
    design = solve(graph, turn_restrictions=iter(bans))
    assert design.filters == [tuple(sorted((end, 10)))]


def test_a_permit_street_is_no_way_home_for_those_without_a_permit():
    graph = network((1, 10), (10, 4), (10, 6))
    graph.remove_edge(10, 1)
    graph.remove_edge(4, 10)
    for a, b in ((10, 6), (6, 10)):
        graph.edges[a, b, 0]["access"] = "private"
    design = solve(graph)
    assert design.filters == []
    assert len(design.gates) == 1


def test_a_signed_street_beside_an_open_one_does_not_hide_the_shortcut():
    graph = network((1, 10), (10, 11), (11, 4))
    for a, b in ((10, 11), (11, 10)):
        graph.add_edge(
            a, b, 1, osmid=900, highway="living_street", length=250.0, access="destination"
        )
    assert solve(graph).shortcuts_before == 2


def test_a_turn_ban_on_the_main_road_creates_a_shortcut():
    # Without the turn at 2, the main-road way from 1 to 3 is the long way round.
    graph = network((1, 10), (10, 11), (11, 3), length=200.0)
    assert solve(graph, main_delay_factor=1.0).shortcuts_before == 0
    ban = TurnRestriction(
        restriction_id="ban",
        from_osm_id=100,
        to_osm_id=101,
        via_node_id=2,
        kind="no_turn",
        source="test",
    )
    design = solve(graph, main_delay_factor=1.0, turn_restrictions=[ban])
    assert design.shortcuts_before == 1
    assert design.remaining == []


def test_expensive_street_is_avoided():
    graph = network((1, 10), (10, 11), (11, 4))
    design = solve(graph, closure_cost=lambda u, v: 1.0 if {u, v} == {11, 4} else 5.0)
    assert design.filters == [(4, 11)]


def test_closures_no_shortcut_needs_are_taken_out_again():
    graph = network((1, 10), (2, 10), (10, 11), (11, 12), (12, 4), (12, 5), (11, 3))
    solver = ShortcutSolver(graph, MAIN)
    design = solver.solve()
    assert design.remaining == []
    for item in design.filters:
        others = [street for street in design.filters if street != item]
        reduced = graph.copy()
        for u, v in others:
            reduced.remove_edges_from([(u, v), (v, u)])
        assert ShortcutSolver(reduced, MAIN).find()


@pytest.mark.parametrize("method", ["shortcuts", "sectors"])
def test_plan_leaves_no_shortcut_and_strands_nobody(method):
    graph = network((1, 10), (10, 11), (11, 4), (10, 3), (11, 6), (11, 12))
    partitioner = CityPartitioner(
        graph,
        BoundingBox(north=0.0041, south=-0.0001, east=0.0081, west=-0.0001),
        arterial_road_types={"secondary"},
        use_centrality_boundaries=False,
        design_method=method,
        min_area_ha=1,
        max_area_ha=100,
    )
    plan = partitioner.partition()
    assert plan.remaining_shortcuts == 0
    assert plan.stranded_junctions == 0
    changes = [item for sb in plan.superblocks for item in sb.modifications]
    assert changes
    cars = TurnGraphBuilder(graph).road_graph(VehicleClass.CAR, changes)
    assert ShortcutSolver(cars, MAIN).find() == []
    assert all(sb.constraint_validated for sb in plan.superblocks)
    if method == "shortcuts":
        assert plan.total_superblocks == 1
        assert {item.modification_type for item in changes} == {ModificationType.MODAL_FILTER}
        assert plan.shortcut_filters == len(changes)


def test_two_streets_between_the_same_junctions_get_a_closure_each():
    graph = network((1, 10), (10, 11), (11, 4))
    start, end = (Point(graph.nodes[node]["x"], graph.nodes[node]["y"]) for node in (10, 11))
    bend = Point((start.x + end.x) / 2, start.y + 0.0003)
    around = LineString([start, bend, end])
    # A square: one street straight on, another around it, both between junctions 10 and 11.
    for u, v, course in ((10, 11, around), (11, 10, around.reverse())):
        graph.add_edge(u, v, 1, highway="residential", length=120.0, geometry=course, name="Round")
    partitioner = CityPartitioner(
        graph,
        BoundingBox(north=0.0041, south=-0.0001, east=0.0081, west=-0.0001),
        arterial_road_types={"secondary"},
        use_centrality_boundaries=False,
        design_method="shortcuts",
        min_area_ha=1,
        max_area_ha=100,
    )
    partitioner._closure_cost = lambda u, v: 1.0 if {u, v} == {10, 11} else 50.0
    plan = partitioner.partition()
    changes = [item for sb in plan.superblocks for item in sb.modifications]
    assert [{item.u, item.v} for item in changes] == [{10, 11}, {10, 11}]
    assert plan.shortcut_filters == 2
    # Each stands on its own street, also where that bends.
    spots = [Point(item.filter_location.lon, item.filter_location.lat) for item in changes]
    assert sorted(spot.distance(around) < 1e-9 for spot in spots) == [False, True]
    assert any(spot.distance(LineString([start, end])) < 1e-9 for spot in spots)


def test_a_review_finds_open_shortcuts_and_idle_closures():
    solver = ShortcutSolver(network((1, 10), (10, 11), (11, 4), (11, 12)), MAIN)
    left, idle = solver.review({(10, 11), (11, 12)})
    assert left == [] and idle == {(11, 12)}  # 12 is a dead end
    left, idle = solver.review({(11, 12)})
    assert len(left) == 2 and idle == {(11, 12)}
