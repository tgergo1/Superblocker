import math
from types import SimpleNamespace

import networkx as nx
import numpy as np
import pytest

from app.models.schemas import (
    ModificationType,
    StreetModification,
    TurnRestriction,
    VehicleClass,
)
from app.models.simulation import CapacitySimulationSettings, TrafficCount
from app.services.importers.population import PopulationGrid
from app.services.simulation.capacity_simulator import (
    CapacitySimulator,
    _CountedStreet,
    _entering,
    _tree_loads,
)

STEP = 0.0009  # about 100 m


def grid_city(size: int = 13, arterial_every: int = 4) -> nx.MultiDiGraph:
    """A grid with secondary roads every few blocks and residential streets between."""
    graph = nx.MultiDiGraph()
    for row in range(size):
        for column in range(size):
            graph.add_node(row * size + column, x=19.0 + column * STEP * 1.48, y=47.5 + row * STEP)
    osm_id = 1
    for row in range(size):
        for column in range(size):
            node = row * size + column
            for d_row, d_column in ((0, 1), (1, 0)):
                other_row, other_column = row + d_row, column + d_column
                if other_row >= size or other_column >= size:
                    continue
                other = other_row * size + other_column
                line = row if d_row == 0 else column
                highway = "secondary" if line % arterial_every == 0 else "residential"
                for u, v in ((node, other), (other, node)):
                    graph.add_edge(u, v, key=0, osmid=osm_id, highway=highway, length=100.0)
                osm_id += 1
    return graph


def superblock_filters(graph: nx.MultiDiGraph, size: int = 13, every: int = 4):
    """Filter interior streets where they cross the middle of each cell."""
    modifications = []
    for u, v, data in graph.edges(data=True):
        if data["highway"] != "residential" or u > v:
            continue
        row_u, column_u = divmod(u, size)
        row_v, column_v = divmod(v, size)
        crossing_column = row_u == row_v and {column_u % every, column_v % every} == {1, 2}
        crossing_row = column_u == column_v and {row_u % every, row_v % every} == {1, 2}
        if crossing_column or crossing_row:
            modifications.append(
                StreetModification(
                    u=u,
                    v=v,
                    osm_id=data["osmid"],
                    modification_type=ModificationType.MODAL_FILTER,
                )
            )
    return modifications


def simulate(**overrides):
    graph = grid_city()
    options = {"zone_size_m": 250, "demand_levels": [0.5, 1.0, 2.0, 3.0, 4.0], **overrides}
    settings = CapacitySimulationSettings(**options)
    return CapacitySimulator(
        graph, modifications=superblock_filters(graph), settings=settings
    ).run()


def test_tree_loads_push_destination_trips_to_the_origin():
    # Tree from origin 0: 0 -> 1 -> 2, 1 -> 3.
    predecessors = np.array([[-9999, 0, 1, 1]])
    loads = np.array([[0.0, 0.0, 5.0, 2.0]])
    child, parent, carried = _tree_loads(predecessors, loads)
    by_edge = {
        (int(p), int(c)): float(value) for c, p, value in zip(child, parent, carried, strict=True)
    }
    assert by_edge == {(0, 1): 7.0, (1, 2): 5.0, (1, 3): 2.0}


def test_simulation_compares_both_networks_across_demand_levels():
    result = simulate()

    assert result.zone_count >= 4
    assert result.links_closed_by_plan > 0
    assert result.demand_calibrated
    for scenario in (result.baseline, result.planned):
        assert [level.demand_multiplier for level in scenario.levels] == [0.5, 1.0, 2.0, 3.0, 4.0]
        indexes = [level.travel_time_index for level in scenario.levels]
        assert indexes == sorted(indexes)
        assert all(level.blocked_trips == pytest.approx(0.0) for level in scenario.levels)
    # Same trips on both networks; the plan removes shortcuts, so trips are not shorter.
    base_one = result.baseline.levels[1]
    plan_one = result.planned.levels[1]
    assert plan_one.trips == pytest.approx(base_one.trips)
    assert plan_one.vehicle_km >= base_one.vehicle_km * 0.999
    assert result.planned.drivable_km < result.baseline.drivable_km
    assert result.links
    assert any(link.closed_in_plan for link in result.links)


def test_calibration_hits_the_target_peak_travel_time_index():
    light = simulate(demand_levels=[1.0], target_peak_travel_time_index=1.2)
    heavy = simulate(demand_levels=[1.0], target_peak_travel_time_index=1.5)
    assert heavy.base_peak_hour_trips > light.base_peak_hour_trips > 0
    assert light.baseline.levels[0].travel_time_index == pytest.approx(1.2, abs=0.05)
    assert heavy.baseline.levels[0].travel_time_index == pytest.approx(1.5, abs=0.05)


def test_junctions_the_plan_cuts_off_carry_no_trips():
    graph = grid_city(9)
    # A dead-end spur off a residential street, closed by a filter on its only section.
    graph.add_node(999, x=19.0 + 2 * STEP * 1.48, y=47.5 - STEP)
    graph.add_edge(2, 999, key=0, osmid=9_999, highway="residential", length=100.0)
    graph.add_edge(999, 2, key=0, osmid=9_999, highway="residential", length=100.0)
    closure = StreetModification(
        u=2, v=999, osm_id=9_999, modification_type=ModificationType.MODAL_FILTER
    )
    settings = CapacitySimulationSettings(zone_size_m=150, demand_levels=[1.0])
    result = CapacitySimulator(graph, modifications=[closure], settings=settings).run()
    assert result.junctions_cut_off_by_plan == 1
    assert result.planned.levels[0].blocked_trips == pytest.approx(0.0)
    assert any("junctions have no car route" in note for note in result.limitations)


def test_explicit_trip_total_skips_calibration_and_capacity_is_found():
    result = simulate(peak_hour_trips=40_000)
    assert not result.demand_calibrated
    assert result.base_peak_hour_trips == 40_000
    assert result.baseline.capacity_reached
    assert result.baseline.capacity_multiplier is not None
    assert result.capacity_change_percent is not None


async def _bypass_guard():
    yield


@pytest.fixture
def api_client(monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.routes import analysis, simulation
    from app.core.workload import guard_expensive_request
    from app.main import app

    async def fake_graph(*_args, **_kwargs):
        return grid_city(9)

    monkeypatch.setattr(simulation, "get_street_network_graph", fake_graph)
    app.dependency_overrides[guard_expensive_request] = _bypass_guard
    analysis.partition_store._entries.clear()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    analysis.partition_store._entries.clear()


def _partition_payload():
    from app.models.schemas import BoundingBox, CityPartition

    return CityPartition(
        superblocks=[],
        arterial_network=[],
        bbox=BoundingBox(north=47.51, south=47.5, east=19.02, west=19.0),
        total_area_hectares=0,
        coverage_percent=0,
        total_superblocks=0,
        total_modal_filters=0,
        total_one_way_conversions=0,
        total_street_cuts=0,
        total_unreachable_addresses=0,
    ).model_dump(mode="json")


def test_capacity_endpoints_return_the_comparison(api_client):
    payload = {
        "partition": _partition_payload(),
        "settings": {"zone_size_m": 250, "demand_levels": [1.0, 2.0]},
    }
    response = api_client.post("/api/v1/simulation/capacity", json=payload)
    assert response.status_code == 200
    body = response.json()
    # A plan with no street changes leaves the network as it is.
    assert body["links_closed_by_plan"] == 0
    assert body["vehicle_km_change_percent"] == pytest.approx(0.0, abs=1e-6)

    response = api_client.post("/api/v1/simulation/capacity/stream", json=payload)
    assert response.status_code == 200
    assert '"type": "progress"' in response.text
    assert '"type": "complete"' in response.text

    payload["settings"]["demand_levels"] = [-1]
    assert api_client.post("/api/v1/simulation/capacity", json=payload).status_code == 422


def _base_and_plan(result):
    return result.baseline.levels[0], result.planned.levels[0]


def test_camera_gates_stay_open_to_destination_traffic():
    graph = grid_city()
    gates = [
        modification.model_copy(
            update={
                "filter_type": "camera_gate",
                "allowed_vehicle_classes": [VehicleClass.PERMIT, VehicleClass.EMERGENCY],
            }
        )
        for modification in superblock_filters(graph)
    ]
    settings = CapacitySimulationSettings(zone_size_m=250, demand_levels=[1.0])
    walls = CapacitySimulator(
        graph, modifications=superblock_filters(graph), settings=settings
    ).run()
    open_gates = CapacitySimulator(graph, modifications=gates, settings=settings).run()

    assert open_gates.destination_gates > 0 and walls.destination_gates == 0
    assert open_gates.links_closed_by_plan == 0
    gated = [link for link in open_gates.links if link.gated_in_plan]
    assert gated and not any(link.closed_in_plan for link in gated)
    # Through traffic avoids the gates: they carry far less than today.
    assert sum(link.planned_vph for link in gated) < 0.5 * sum(link.baseline_vph for link in gated)
    _base, planned = _base_and_plan(open_gates)
    assert planned.blocked_trips == pytest.approx(0.0)


def test_turn_restrictions_remove_movements():
    graph = grid_city(9)
    centre = 4 * 9 + 4
    rules = []
    for _u, _v, data in graph.in_edges(centre, data=True):
        for _c, _w, out in graph.out_edges(centre, data=True):
            if out["osmid"] != data["osmid"]:
                rules.append(
                    TurnRestriction(
                        restriction_id=f"{data['osmid']}-{out['osmid']}",
                        from_osm_id=data["osmid"],
                        via_node_id=centre,
                        to_osm_id=out["osmid"],
                        kind="no_turn",
                        source="test",
                    )
                )
    settings = CapacitySimulationSettings(zone_size_m=200, demand_levels=[1.0])
    free = CapacitySimulator(graph, settings=settings).run()
    restricted = CapacitySimulator(graph, settings=settings, turn_restrictions=rules).run()
    assert free.turn_restrictions_applied == 0
    assert restricted.turn_restrictions_applied == len(rules)
    assert restricted.movements == free.movements - len(rules)


def test_trips_follow_residents_and_jobs_and_enter_through_gateways():
    graph = grid_city(21)
    # Primary roads that reach the edge make gateways.
    for _u, _v, data in graph.edges(data=True):
        if data["highway"] == "secondary":
            data["highway"] = "primary"
    lon = np.array([19.0 + 1 * STEP * 1.48, 19.0 + 11 * STEP * 1.48])
    lat = np.array([47.5 + 1 * STEP, 47.5 + 11 * STEP])
    residents = PopulationGrid(lon=lon[:1], lat=lat[:1], residents=np.array([5_000.0]), source="t")
    jobs = PopulationGrid(lon=lon[1:], lat=lat[1:], residents=np.array([3_000.0]), source="j")
    settings = CapacitySimulationSettings(
        zone_size_m=250, demand_levels=[1.0], gateway_band_m=150, turn_model=False
    )
    result = CapacitySimulator(graph, settings=settings, residents=residents, jobs=jobs).run()
    assert result.demand_source == "residents (t) and jobs (j)"
    assert result.gateway_count > 0
    assert result.external_trip_share == pytest.approx(settings.external_trip_share)


def test_gateways_sit_where_main_roads_leave_the_area():
    graph = grid_city(21)
    for u, v, data in graph.edges(data=True):
        if data["highway"] == "secondary":
            data["highway"] = "primary" if u % 21 == v % 21 == 4 else "tertiary"
    simulator = CapacitySimulator(
        graph, settings=CapacitySimulationSettings(zone_size_m=250, gateway_band_m=150)
    )
    network = simulator._build_network()
    # One primary road runs south to north through column 4; it leaves twice.
    assert len(simulator._gateway_weights) == 2
    assert network.zone_count == simulator._production.size + 2


def test_the_two_carriageways_of_a_motorway_make_one_gateway():
    graph = grid_city(21)
    for _u, _v, data in graph.edges(data=True):
        if data["highway"] == "secondary":
            data["highway"] = "tertiary"
    # Two one-way carriageways that end at the edge of the map, 150 m apart.
    for node, column in ((900, 10), (901, 11)):
        graph.add_node(node, x=19.0 + column * STEP * 1.48, y=47.5 - 4 * STEP)
    graph.add_edge(900, 94, key=0, osmid=9_000, highway="motorway", length=800.0)
    graph.add_edge(95, 901, key=0, osmid=9_001, highway="motorway", length=800.0)
    simulator = CapacitySimulator(
        graph, settings=CapacitySimulationSettings(zone_size_m=250, gateway_band_m=150)
    )
    network = simulator._build_network()
    assert network.gateway_count == 1
    entrances = network.connectors[network.connector_zones == network.zone_count - 1]
    assert {network.node_ids[node] for node in entrances} == {900, 901}


def test_an_entrance_gets_what_the_roads_behind_it_can_carry():
    # Two wide roads enter at 0 and 1. Behind 0 the road narrows to 500 an hour.
    # Both end at 4, deep inside, over a last road that 0 and 1 share.
    links = SimpleNamespace(
        tail=np.array([0, 2, 1, 3]),
        head=np.array([2, 3, 3, 4]),
        capacity=np.array([4000.0, 500.0, 4000.0, 3000.0]),
        enabled_base=np.ones(4, dtype=bool),
        is_main=np.ones(4, dtype=bool),
    )
    entering = _entering(
        links, [np.array([0]), np.array([1])], np.array([4000.0, 4000.0]), np.array([4])
    )
    assert entering == pytest.approx([500.0, 2500.0], rel=0.05)
    # Without a middle to reach, the roads count by their own capacity.
    nowhere = _entering(links, [np.array([0])], np.array([4000.0]), np.array([], dtype=int))
    assert nowhere == pytest.approx([4000.0])


def test_crossing_streets_share_the_green_time():
    graph = grid_city()
    for node in (4 * 13 + 4, 4 * 13 + 6, 4 * 13 + 8):
        graph.nodes[node]["highway"] = "traffic_signals"
    # The last light only has a pedestrian crossing: no street crosses there.
    graph.remove_edges_from(
        [(u, v) for u, v in graph.edges() if u // 13 != v // 13 and 60 in (u, v)]
    )
    network = CapacitySimulator(graph)._build_network()
    links = network.links

    def capacity(u: int, v: int) -> float:
        return float(links.capacity[(links.tail == u) & (links.head == v)][0])

    # Two secondary roads halve the 1,710 cars an hour that a lane passes in the
    # 90% of the cycle left for driving.
    assert capacity(55, 56) == capacity(43, 56) == pytest.approx(855)
    # A secondary road (1,300 a lane) gets more than a residential street (700).
    assert capacity(57, 58) == pytest.approx(1_710 * 1_300 / 2_000)
    assert capacity(45, 58) == pytest.approx(1_710 * 700 / 2_000)
    assert capacity(59, 60) == pytest.approx(1_710 * 0.75)
    # Elsewhere a street carries what its class allows.
    assert capacity(14, 15) == 700


def test_worker_processes_give_the_same_flows():
    graph = grid_city()
    simulator = CapacitySimulator(graph, settings=CapacitySimulationSettings(zone_size_m=150))
    network = simulator._build_network()
    demand = np.random.default_rng(1).random((network.zone_count,) * 2)
    times = network.links.free_time
    alone = simulator._all_or_nothing(network, False, times, demand, skims=True)
    simulator.workers = 2
    shared = simulator._all_or_nothing(network, False, times, demand, skims=True)
    assert network.zone_count > 48  # more than one batch of origins
    assert np.allclose(alone.flows, shared.flows)
    assert np.array_equal(alone.skims, shared.skims)


def test_drivers_who_misjudge_streets_spread_over_more_of_them():
    def base_year(variance: float, workers: int = 1):
        settings = CapacitySimulationSettings(
            zone_size_m=150, route_perception_variance_s=variance, relative_gap=0.005
        )
        simulator = CapacitySimulator(grid_city(), settings=settings, workers=workers)
        network = simulator._build_network()
        demand = np.full((network.zone_count,) * 2, 0.5)
        return simulator._equilibrium(network, False, demand, None)

    exact, spread = base_year(0.0), base_year(10.0)
    assert (spread.flows > 1.0).sum() > (exact.flows > 1.0).sum()
    assert spread.gap < 0.005
    assert spread.served == pytest.approx(exact.served)
    # The errors belong to the drivers, so another run meets the same ones.
    assert np.allclose(spread.flows, base_year(10.0, workers=2).flows)


def test_elastic_demand_drops_trips_when_the_plan_slows_them():
    fixed = simulate(demand_levels=[1.0], demand_elasticity=0.0)
    elastic = simulate(demand_levels=[1.0], demand_elasticity=-0.5)
    assert fixed.planned_elastic is None and fixed.trips_not_made_share is None
    assert elastic.planned_elastic is not None
    assert 0.0 < elastic.trips_not_made_share < 0.5
    _base, planned = _base_and_plan(elastic)
    assert elastic.planned_elastic.trips < planned.trips
    assert elastic.planned_elastic.vehicle_km < planned.vehicle_km
    assert elastic.elastic_vehicle_km_change_percent < elastic.vehicle_km_change_percent


def test_external_share_counts_each_trip_once():
    simulator = CapacitySimulator(grid_city(5), settings=CapacitySimulationSettings())
    simulator._production = np.array([0.5, 0.5])
    simulator._attraction = np.array([0.2, 0.8])
    simulator._gateway_weights = np.array([1.0])
    simulator._external_share = 0.15
    minutes = np.array([[0.0, 5.0, 3.0], [5.0, 0.0, 4.0], [3.0, 4.0, 0.0]])
    shares = simulator._gravity_shares(minutes)
    assert shares.sum() == pytest.approx(1.0)
    external = shares[2, :].sum() + shares[:, 2].sum()
    assert external == pytest.approx(0.15)
    assert shares[2, 2] == 0.0


def test_simulation_models_air_and_noise_with_stations_and_residents():
    from app.services.importers.open_data import AirQualityStation

    graph = grid_city()
    lon = 19.0 + np.arange(1, 12, 2) * STEP * 1.48
    lat = 47.5 + np.arange(1, 12, 2) * STEP
    mesh_lon, mesh_lat = np.meshgrid(lon, lat)
    residents = PopulationGrid(
        lon=mesh_lon.ravel(), lat=mesh_lat.ravel(), residents=np.full(mesh_lon.size, 100.0)
    )
    stations = [
        AirQualityStation("a", lon[0], lat[0], 20.0),
        AirQualityStation("b", lon[2], lat[2], 26.0),
        AirQualityStation("c", lon[4], lat[3], 23.0),
        AirQualityStation("d", lon[5], lat[5], 18.0),
    ]
    settings = CapacitySimulationSettings(zone_size_m=250, demand_levels=[1.0])
    result = CapacitySimulator(
        graph,
        modifications=superblock_filters(graph),
        settings=settings,
        residents=residents,
        stations=stations,
    ).run()
    environment = result.environment
    assert environment is not None
    assert set(environment.scenarios) == {"today", "plan", "plan_with_response"}
    assert environment.residents == pytest.approx(3600.0)
    assert len(environment.stations) == 4


def _centre_cordon(size: int = 13, inner: tuple[int, int] = (4, 8)):
    """A square zone around the grid's middle cells, a little inside the main roads."""
    low, high = inner
    west = 19.0 + (low - 0.5) * STEP * 1.48
    east = 19.0 + (high + 0.5) * STEP * 1.48
    south = 47.5 + (low - 0.5) * STEP
    north = 47.5 + (high + 0.5) * STEP
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def test_entry_charge_cuts_entries_and_moves_through_traffic_round_the_zone():
    from app.models.simulation import EntryChargeSettings

    charge = EntryChargeSettings(
        cordon=_centre_cordon(), charge=2_000, value_of_time_per_hour=3_000, ring_band_m=150
    )
    result = simulate(demand_levels=[1.0], entry_charge=charge)
    summary = result.entry_charge
    assert summary is not None
    assert summary.cordon_links > 0 and summary.zones_inside > 0
    assert 0.1 < summary.area_km2 < 1.0
    scenarios = summary.scenarios
    assert {"today", "plan", "charge", "plan_with_charge"} <= set(scenarios)
    assert {"charge_low", "charge_high", "plan_with_charge_low", "plan_with_charge_high"} <= set(
        scenarios
    )
    today, charged = scenarios["today"], scenarios["charge"]
    assert charged.cordon_entries < today.cordon_entries
    assert charged.cordon_entries_change_percent < 0
    assert charged.trips < today.trips
    assert charged.revenue_per_peak_hour > 0 and today.revenue_per_peak_hour == 0
    # A stronger response takes more trips off the road.
    assert scenarios["charge_high"].trips < charged.trips < scenarios["charge_low"].trips
    # Together with the plan, fewer trips than the plan alone and fewer entries.
    assert scenarios["plan_with_charge"].trips < scenarios["plan"].trips
    assert scenarios["plan_with_charge"].cordon_entries < scenarios["plan"].cordon_entries
    links = [link for link in result.links if link.charged_vph is not None]
    assert links and any(link.inside_cordon for link in result.links)


def test_residents_inside_the_zone_do_not_respond_to_the_charge():
    from app.models.simulation import EntryChargeSettings

    graph = grid_city()
    charge = EntryChargeSettings(cordon=_centre_cordon(), charge=2_000)
    simulator = CapacitySimulator(
        graph,
        settings=CapacitySimulationSettings(
            zone_size_m=250, demand_levels=[1.0], entry_charge=charge
        ),
    )
    simulator.run()
    assert simulator._base_costs.shape[0] == simulator._base_costs.shape[1]
    from app.services.simulation.capacity_simulator import _Assignment

    zones = simulator._base_costs.shape[0]
    crossings = np.ones((zones, zones))
    assignment = _Assignment(
        flows=np.zeros(1),
        arc_flows=np.zeros(1),
        times=np.zeros(1),
        served=0.0,
        blocked=0.0,
        gap=0.0,
        iterations=0,
        crossings=crossings,
    )
    network = simulator._network
    factor = simulator._charge_factor(network, assignment, -1.0)
    inside = network.zone_inside
    assert inside.any()
    assert np.all(factor[inside] == 1.0)
    assert np.all(factor[~inside] < 1.0)


def test_a_road_on_the_cordon_line_is_free_to_drive_along():
    from app.models.simulation import EntryChargeSettings

    # The cordon is drawn about 10 m outside the main roads at rows and
    # columns 4 and 8, as a hand-drawn ring around real streets would be.
    cordon = _centre_cordon(inner=(4.4, 7.6))

    def ring_links_charged(tolerance: float) -> int:
        charge = EntryChargeSettings(cordon=cordon, charge=2_000, boundary_tolerance_m=tolerance)
        simulator = CapacitySimulator(
            grid_city(),
            settings=CapacitySimulationSettings(zone_size_m=250, entry_charge=charge),
        )
        network = simulator._build_network()
        simulator._mark_cordon(network)
        col = np.rint((network.lon - 19.0) / (STEP * 1.48)).astype(int)
        row = np.rint((network.lat - 47.5) / STEP).astype(int)
        on_ring = (np.isin(col, (4, 8)) & (row >= 4) & (row <= 8)) | (
            np.isin(row, (4, 8)) & (col >= 4) & (col <= 8)
        )
        links = network.links
        along = on_ring[links.tail] & on_ring[links.head]
        assert along.any() and network.link_entering.any()
        return int((along & (network.link_inside | network.link_entering)).sum())

    # Read literally, the ring road is inside the zone: driving onto it pays.
    assert ring_links_charged(0.0) > 0
    # Junctions on the line count as outside, so the ring road stays free.
    assert ring_links_charged(30.0) == 0


def test_named_bridges_are_charged_once_per_crossing_even_outside_the_zone():
    from app.models.simulation import EntryChargeSettings

    graph = grid_city()
    # Two consecutive links of the secondary road along row 0, far outside the
    # zone, become one bridge.
    bridge = {(0, 1), (1, 0), (1, 2), (2, 1)}
    for u, v, data in graph.edges(data=True):
        if (u, v) in bridge:
            data.update(bridge="yes", name="Próba híd")
    charge = EntryChargeSettings(
        cordon=_centre_cordon(), charge=2_000, charged_bridge_names=["híd"]
    )
    simulator = CapacitySimulator(
        graph, settings=CapacitySimulationSettings(zone_size_m=250, entry_charge=charge)
    )
    network = simulator._build_network()
    simulator._mark_cordon(network)
    links = network.links
    on_bridge = np.array(
        [(int(t), int(h)) in bridge for t, h in zip(links.tail, links.head, strict=True)]
    )
    assert network.link_entering[on_bridge].all()
    arcs = network.arcs
    into_bridge = (arcs.link >= 0) & on_bridge[np.maximum(arcs.link, 0)]
    from_bridge = (arcs.tail < len(links.tail)) & on_bridge[
        np.minimum(arcs.tail, len(links.tail) - 1)
    ]
    # Driving onto the bridge pays; moving along it from bridge to bridge does not.
    assert (arcs.toll[into_bridge & ~from_bridge] > 0).all()
    assert (arcs.toll[into_bridge & from_bridge] == 0).all()


def test_coverage_keeps_the_superblocks_with_most_benefit_per_boundary_burden():
    from app.models.schemas import CityPartition, EnforcedSuperblock
    from app.services.optimization.coverage import select_coverage, superblock_scores

    def square(x0):
        return {
            "type": "Polygon",
            "coordinates": [[[x0, 0], [x0 + 1, 0], [x0 + 1, 1], [x0, 1], [x0, 0]]],
        }

    def block(sid, x0):
        return {
            "id": sid,
            "geometry": square(x0),
            "area_hectares": 12.0,
            "num_sectors": 4,
            "boundary_roads": [],
            "entry_points": [],
            "modifications": [],
            "constraint_validated": True,
            "interior_roads_count": 1,
            "modal_filter_count": 0,
            "one_way_conversion_count": 0,
            "street_cut_count": 0,
        }

    partition = CityPartition.model_construct(
        superblocks=[
            EnforcedSuperblock.model_validate(block(s, x)) for s, x in (("a", 0), ("b", 2))
        ]
    )
    links = [
        # Interior streets: "a" loses 300 vph over 1 km, "b" 100 vph.
        {
            "coordinates": [[0.2, 0.5], [0.8, 0.5]],
            "length_m": 1000,
            "baseline_vph": 400,
            "planned_vph": 100,
            "is_boundary_road": False,
        },
        {
            "coordinates": [[2.2, 0.5], [2.8, 0.5]],
            "length_m": 1000,
            "baseline_vph": 200,
            "planned_vph": 100,
            "is_boundary_road": False,
        },
        # A boundary road along "a" gains 500 vph over 1 km.
        {
            "coordinates": [[0, 0], [1, 0]],
            "length_m": 1000,
            "baseline_vph": 500,
            "planned_vph": 1000,
            "is_boundary_road": True,
        },
    ]
    scores = superblock_scores(partition, links)
    assert scores["a"]["interior_vkm_removed"] == pytest.approx(300)
    assert scores["a"]["boundary_vkm_added"] == pytest.approx(500)
    assert scores["b"]["boundary_vkm_added"] == 0
    # "b" removes less but costs its boundary nothing, so it ranks first.
    assert scores["b"]["score"] > scores["a"]["score"]
    half = select_coverage(partition, scores, 0.5)
    assert [sb.id for sb in half.superblocks] == ["b"]
    assert len(partition.superblocks) == 2
    with pytest.raises(ValueError):
        select_coverage(partition, scores, 0)


def test_counts_set_trips_congestion_and_street_delays():
    graph = grid_city()
    for u, v, data in graph.edges(data=True):
        data["name"] = f"street {data['osmid']}"
        if data["highway"] == "secondary" and u // 13 == v // 13:
            data["name"] = f"row {u // 13}"
    middle = 19.0 + 5.5 * STEP * 1.48
    counts = [
        # Two parallel streets that the model on its own loads about equally.
        {"name": "row 4", "lat": 47.5 + 4 * STEP, "lon": middle, "vehicles_per_day": 24_000},
        {"name": "row 8", "lat": 47.5 + 8 * STEP, "lon": middle, "vehicles_per_day": 16_000},
        {
            "name": "row 0",
            "lat": 47.5,
            "lon": middle,
            "vehicles_per_day": 5_000,
            "calibrate": False,
        },
        {"name": "nowhere", "lat": 47.5, "lon": middle, "vehicles_per_day": 1_000},
    ]
    settings = CapacitySimulationSettings(
        zone_size_m=200,
        demand_levels=[1.0],
        demand_elasticity=0.0,
        traffic_counts=counts,
        turn_model=False,
        peak_hour_share_of_day=0.1,
        target_peak_travel_time_index=1.3,
        max_iterations=25,
        convergence_gap=0.001,
        calibration_rounds=25,
    )
    result = CapacitySimulator(graph, settings=settings).run()
    first, second, check = result.traffic_counts  # the unknown street is left out
    assert result.demand_calibrated
    assert first.modelled_vph == pytest.approx(2_400, rel=0.1)
    assert second.modelled_vph == pytest.approx(1_600, rel=0.1)
    assert first.delay_seconds == 0.0 < second.delay_seconds
    assert abs(first.modelled_before_fit_vph - 2_400) > abs(first.modelled_vph - 2_400)
    assert not check.calibrated and check.modelled_before_fit_vph is None
    assert result.baseline.levels[0].travel_time_index == pytest.approx(1.3, abs=0.06)
    assert any("fitted to their traffic counts" in note for note in result.limitations)

    # The fitted values give the same traffic again, without another fit.
    again = settings.model_copy(
        update={
            "peak_hour_trips": result.base_peak_hour_trips,
            "bpr_alpha": result.bpr_alpha,
            "external_trip_share": result.external_trip_share,
            "external_peak_trips": None,
            "traffic_counts": [
                TrafficCount(
                    **count,
                    **{"calibrate": False, "delay_seconds": item.delay_seconds},
                )
                for count, item in zip(counts[:2], (first, second), strict=True)
            ],
        }
    )
    repeated = CapacitySimulator(graph, settings=again).run()
    assert [item.modelled_vph for item in repeated.traffic_counts] == pytest.approx(
        [first.modelled_vph, second.modelled_vph], rel=1e-6
    )
    indices = [item.baseline.levels[0].travel_time_index for item in (result, repeated)]
    assert indices[1] == pytest.approx(indices[0], rel=1e-6)


def test_counts_can_be_fitted_without_trips_from_outside():
    graph = grid_city()
    for u, _v, data in graph.edges(data=True):
        data["name"] = f"row {u // 13}" if data["highway"] == "secondary" else "side street"
    middle = 19.0 + 5.5 * STEP * 1.48
    count = {"name": "row 4", "lat": 47.5 + 4 * STEP, "lon": middle, "vehicles_per_day": 9_000}
    settings = CapacitySimulationSettings(
        zone_size_m=250,
        demand_levels=[1.0],
        demand_elasticity=0.0,
        traffic_counts=[count],
        external_peak_trips=0,
        target_peak_travel_time_index=1.3,
        calibration_rounds=6,
    )
    result = CapacitySimulator(graph, settings=settings).run()
    assert result.external_trip_share == 0.0


def test_count_delay_search_does_not_overshoot():
    # Traffic falls slowly at first and then collapses, as on a bridge that
    # drivers leave all at once when the next one becomes quicker.
    street = _CountedStreet(
        count=TrafficCount(name="bridge", lat=47.5, lon=19.05, vehicles_per_day=8_000),
        links=np.array([0]),
        counted_vph=600.0,
    )

    def traffic(delay: float) -> float:
        return 3_000.0 / (1.0 + math.exp((delay - 400.0) / 15.0)) + 1.0

    flows = []
    for _ in range(16):
        flows.append(traffic(street.delay_s))
        street.delay_s = street.next_delay(math.log(flows[-1] / street.counted_vph))
        street.shift(1.0)  # moving all delays together must not disturb the search
        street.shift(-1.0)
    assert min(flows) < 300.0  # it did run past the count on the way
    assert flows[-1] == pytest.approx(600.0, rel=0.1)
    assert flows[-1] == flows[-2]
