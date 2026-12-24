"""Citywide traffic simulator: network capacity with and without superblocks.

The simulator answers two questions: how does peak car traffic move once the
plan's filters, gates and one-way changes are in place, and how much traffic
can the street network carry before it jams, today and with the plan?

It is a macroscopic static assignment, the method city transport models use
for strategic tests:

1. Demand. The area is cut into square zones. With a population grid and a
   jobs layer, a zone produces morning-peak trips from its residents and
   attracts them to its jobs, shops and schools; without them, both follow the
   street length inside the zone. Trips are spread with a gravity model over
   free-flow travel time. A share of trips enters or leaves the area through
   gateway zones where its motorways, trunk and primary roads cross the edge.
   Each zone joins the streets at several junctions on its local streets, so
   trips start and end inside superblocks and spread over their exits.
2. Junctions. Routes are found movement by movement on a turn-expanded graph:
   OSM turn restrictions apply, U-turns are allowed only at dead ends, and each
   movement pays a fixed delay for the junction's control (signals or
   priority). Destination-only gates stay open to cars in the plan behind a
   routing penalty, so through traffic avoids them and residents still drive in.
3. Level. Demand level 1.0 is calibrated so today's average trip takes
   ``target_peak_travel_time_index`` times its empty-street time (or taken
   from ``peak_hour_trips``).
4. Assignment. Trips are assigned to user equilibrium with Frank-Wolfe and
   BPR volume-delay curves on both networks: today's, and the planned one.
5. Response. With a demand elasticity, trips between each pair of zones then
   scale with the plan's change in their travel time, and the planned network
   is assigned again until the two agree.
6. Capacity. The fixed-demand assignment is repeated at higher demand levels.
   A network is full when the average trip takes
   ``breakdown_travel_time_index`` times as long as it does on today's empty
   network; the demand level where that happens is the network's capacity.

Shortest paths run in scipy's compiled Dijkstra over batches of origins; flows
are pushed up each shortest-path tree level by level with numpy, so a whole
city of tens of thousands of junctions is tractable without SUMO.
"""

from __future__ import annotations

import logging
import math
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import numpy as np
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import (
    breadth_first_order,
    connected_components,
    dijkstra,
    maximum_flow,
)
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point, box, shape
from shapely.geometry.base import BaseGeometry

from app.models.schemas import (
    CityPartition,
    StreetModification,
    TurnRestriction,
    VehicleClass,
)
from app.models.simulation import (
    CapacitySimulationResult,
    CapacitySimulationSettings,
    ChargeScenarioResult,
    EntryChargeSummary,
    EnvironmentScenario,
    EnvironmentStationFit,
    EnvironmentSummary,
    SimulatedLink,
    SimulationLevelResult,
    SimulationScenarioSummary,
    TrafficCount,
    TrafficCountFit,
)
from app.services.assignment.network_assignment import _edge_capacity_vph
from app.services.importers.open_data import AirQualityStation
from app.services.importers.population import PopulationGrid
from app.services.network.car_access import car_lanes
from app.services.network.junction_delay import (
    ROAD_RANK,
    JunctionDelays,
    is_signalised,
    street_bearings,
)
from app.services.network.turn_graph import (
    TurnGraphBuilder,
    _class_matches,
    _osm_ids,
    _travel_time_seconds,
    edge_allows_vehicle,
)
from app.services.parallel import spread

logger = logging.getLogger(__name__)

MAIN_ROAD_TYPES = {
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "tertiary",
    "tertiary_link",
}
# Roads that carry traffic into and out of the area at its edge.
GATEWAY_ROAD_TYPES = {"motorway", "trunk", "primary", "motorway_link", "trunk_link"}
# Crossings this close together, such as the two carriageways of a motorway, are
# one gateway.
GATEWAY_GAP_M = 1_000.0
# Traffic has entered the area once it is this far from the edge. A ring road
# that runs along the edge has not brought it in.
GATEWAY_DEPTH_M = 3_000.0
# How much a metre of street generates trips: homes and shops line local and
# main streets; motorways and their ramps have no frontage.
ACTIVITY_WEIGHT = {
    "motorway": 0.0,
    "motorway_link": 0.0,
    "trunk": 0.2,
    "trunk_link": 0.0,
    "primary": 0.6,
    "primary_link": 0.0,
    "secondary": 0.7,
    "secondary_link": 0.0,
    "tertiary": 0.8,
    "tertiary_link": 0.0,
}
ORIGIN_BATCH = 48
# Neighbouring origins whose drivers misjudge streets alike.
MISJUDGING_BATCH = 16
# A count belongs to the nearest street of its name within this distance.
COUNT_MATCH_M = 120.0
# Counted streets may miss their counts by this much. The first step moves a
# street's delay by this share of the average trip per e-fold of the miss, about
# two minutes in a large city. A new delay on one street hardly shows in the
# citywide gap, so drivers always get this many steps to react to it.
COUNT_FIT_TOLERANCE = 0.1
COUNT_DELAY_STEP_SHARE = 0.13
COUNT_FIT_ITERATIONS = 12
METRES_PER_DEGREE_LAT = 110_540.0
METRES_PER_DEGREE_LON = 111_320.0

ProgressCallback = Callable[[str, float], None]


def _first(value: Any, default: Any = None) -> Any:
    if isinstance(value, (list, tuple, set)):
        return next(iter(value), default)
    return default if value is None else value


def _highway(data: Mapping[str, Any]) -> str:
    return str(_first(data.get("highway"), "residential"))


def _osm_id(data: Mapping[str, Any]) -> int:
    try:
        return max(0, int(_first(data.get("osmid"), 0)))
    except (TypeError, ValueError):
        return 0


def _lanes(data: Mapping[str, Any]) -> float:
    try:
        return max(1.0, float(str(_first(data.get("lanes"), 1)).split(";")[0]))
    except (TypeError, ValueError):
        return 1.0


# Street link flows, routing arc flows and misjudged seconds: what the search for
# the equilibrium mixes.
type _State = tuple[np.ndarray, np.ndarray, float]


@dataclass
class _Links:
    """Directed street links shared by both network states, one per node pair."""

    tail: np.ndarray
    head: np.ndarray
    free_time: np.ndarray
    capacity: np.ndarray
    length_m: np.ndarray
    is_main: np.ndarray
    rank: np.ndarray
    activity: np.ndarray
    enabled_base: np.ndarray
    enabled_plan: np.ndarray
    # Open in the plan only to destination traffic (camera gates).
    gated: np.ndarray
    start_bearing: np.ndarray
    end_bearing: np.ndarray
    osm_ids: list[set[int]]
    data: list[dict[str, Any]]


@dataclass
class _Arcs:
    """Arcs of the routing graph.

    Routing nodes are street links (a car on a link), then one source and one
    sink per zone. An arc into a street link costs that link's travel time
    plus a fixed junction delay; ``link`` is -1 for arcs into a sink.
    """

    tail: np.ndarray
    head: np.ndarray
    link: np.ndarray
    delay: np.ndarray
    enabled_base: np.ndarray
    enabled_plan: np.ndarray
    penalty_plan: np.ndarray
    # Entry charge: seconds of value of time an arc into the zone costs, and
    # 1.0 on those arcs (to count crossings).
    toll: np.ndarray = field(default_factory=lambda: np.zeros(0))
    cordon: np.ndarray = field(default_factory=lambda: np.zeros(0))


@dataclass
class _Assignment:
    flows: np.ndarray  # street link flows, vehicles per hour
    arc_flows: np.ndarray
    times: np.ndarray
    served: float
    blocked: float
    gap: float
    iterations: int
    # Seconds that drivers misjudge their routes by, summed over all of them.
    misjudged: float = 0.0
    # Zone-to-zone travel minutes on the final routes (penalties excluded).
    skims: np.ndarray | None = None
    # Zone-to-zone count of charged entries into the cordon on those routes.
    crossings: np.ndarray | None = None

    @property
    def state(self) -> _State:
        return self.flows, self.arc_flows, self.misjudged


@dataclass
class _CountedStreet:
    """The links of one street count and how the model was fitted to it."""

    count: TrafficCount
    links: np.ndarray
    counted_vph: float
    before_fit_vph: float | None = None
    delay_s: float = 0.0
    # The search for the delay: the first step and the present one, in seconds
    # per e-fold, the last delay tried with the log of modelled over counted
    # traffic it gave, and the delays known to leave too much and too little
    # traffic.
    first_step_s: float = 120.0
    step_s: float = 120.0
    last_delay_s: float = 0.0
    last_level: float = 0.0
    too_short_s: float | None = None
    too_long_s: float | None = None

    def next_delay(self, level: float) -> float:
        """The delay to try next, given the log of modelled over counted traffic."""
        delay = self.delay_s
        moved, gained = delay - self.last_delay_s, self.last_level - level
        first = self.first_step_s
        if self.last_level and abs(moved) > 0.04 * first and gained * moved > 0:
            # Seconds per e-fold of traffic, from the last round's response.
            self.step_s = min(max(moved / gained, 0.25 * first), 5.0 * first)
        self.last_delay_s, self.last_level = delay, level
        if abs(math.expm1(level)) <= COUNT_FIT_TOLERANCE:
            return delay  # Chasing the last few percent would only push the others away.
        if level > 0:
            self.too_short_s = delay
            if self.too_long_s is not None and self.too_long_s <= delay:
                self.too_long_s = None  # The other streets have changed since.
        else:
            self.too_long_s = delay
            if self.too_short_s is not None and self.too_short_s >= delay:
                self.too_short_s = None
        following = delay + min(max(self.step_s * level, -1.5 * first), 1.5 * first)
        low, high = self.too_short_s, self.too_long_s
        if low is not None and high is not None:
            if high - low < 0.01 * first:
                # Nothing is left between them, yet the count does not fit: they
                # were found before the other streets and the trips changed.
                self.too_short_s = self.too_long_s = None
            elif not low < following < high:
                return (low + high) / 2.0
        return following

    def forget_levels(self) -> None:
        """Start the search again from the present delay."""
        self.last_level = 0.0
        self.too_short_s = self.too_long_s = None

    def shift(self, seconds: float) -> None:
        """Take the same seconds off every delay; only differences matter."""
        self.delay_s -= seconds
        self.last_delay_s -= seconds
        if self.too_short_s is not None:
            self.too_short_s -= seconds
        if self.too_long_s is not None:
            self.too_long_s -= seconds


@dataclass
class _Network:
    """Fixed inputs of one simulation run."""

    node_ids: list[int]
    lon: np.ndarray
    lat: np.ndarray
    links: _Links
    arcs: _Arcs
    connectors: np.ndarray
    zone_count: int
    sources: np.ndarray
    sinks: np.ndarray
    node_count: int
    # demand[i, j]: share of all trips going from zone i to zone j.
    demand: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    gateway_count: int = 0
    movements: int = 0
    restrictions_applied: int = 0
    signalised: int = 0
    # Zone of each connector junction.
    connector_zones: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))
    # Entry charge geometry: links inside, links entering, main roads on the
    # ring outside it, zones inside.
    link_inside: np.ndarray | None = None
    link_entering: np.ndarray | None = None
    link_ring: np.ndarray | None = None
    zone_inside: np.ndarray | None = None


class CapacitySimulator:
    """Compare the plan's network with today's under rising demand."""

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        partition: CityPartition | None = None,
        modifications: Iterable[StreetModification] | None = None,
        settings: CapacitySimulationSettings | None = None,
        progress: ProgressCallback | None = None,
        residents: PopulationGrid | None = None,
        jobs: PopulationGrid | None = None,
        turn_restrictions: Iterable[TurnRestriction] = (),
        stations: Iterable[AirQualityStation] = (),
        workers: int = 1,
    ) -> None:
        self.graph = graph
        # Processes that search routes; more than one only from the command line.
        self.workers = workers
        # NO2 measuring stations; with residents, the run also models air and noise.
        self.stations = list(stations)
        self.partition = partition
        if modifications is None:
            modifications = [
                modification
                for superblock in (partition.superblocks if partition else [])
                for modification in superblock.modifications
            ]
        self.modifications = list(modifications)
        self.settings = settings or CapacitySimulationSettings()
        self._progress = progress
        self.residents = residents if residents is not None and residents.residents.size else None
        self.jobs = jobs if jobs is not None and jobs.residents.size else None
        self.turn_restrictions = list(turn_restrictions)
        if partition is not None:
            self.turn_restrictions += list(partition.turn_restrictions)
        self._cut_off = 0
        self._external_share = 0.0
        self._alpha = self.settings.bpr_alpha
        self._counts: list[_CountedStreet] = []
        self._land_use_dropped = 0.0

    # ------------------------------------------------------------------ public

    def run(self) -> CapacitySimulationResult:
        started = time.monotonic()
        settings = self.settings
        self._report("Building the street network", 0.0)
        network = self._build_network()
        self._mark_cordon(network)
        self._network = network
        links = network.links
        self._report("Building demand", 0.05)
        reference_seconds, base_trips, calibrated = self._build_demand(network)

        boundary_ids = set(self.partition.arterial_network) if self.partition else set()
        levels = settings.demand_levels
        summaries: dict[str, SimulationScenarioSummary] = {}
        detail: dict[str, _Assignment] = {}
        elastic = settings.demand_elasticity < 0
        total_runs = 2 * len(levels) + (settings.elastic_iterations if elastic else 0)
        done = 0
        for name, plan in (("without_superblocks", False), ("with_superblocks", True)):
            results: list[SimulationLevelResult] = []
            warm: _State | None = None
            previous_level = None
            for level in levels:
                self._report(
                    f"Simulating {'with' if plan else 'without'} superblocks at {level:g}x demand",
                    0.1 + 0.85 * done / total_runs,
                )
                start = (
                    tuple(part * (level / previous_level) for part in warm)
                    if warm is not None and previous_level
                    else None
                )
                demand = network.demand * base_trips * level
                assignment = self._equilibrium(
                    network, plan, demand, start, skims=math.isclose(level, 1.0)
                )
                results.append(self._level_result(level, float(demand.sum()), assignment, network))
                results[-1].travel_time_index = (
                    results[-1].mean_trip_minutes * 60.0 / reference_seconds
                    if reference_seconds > 0
                    else 0.0
                )
                if math.isclose(level, 1.0):
                    detail[name] = assignment
                warm, previous_level = assignment.state, level
                done += 1
            capacity = self._capacity_multiplier(results)
            enabled = links.enabled_plan if plan else links.enabled_base
            summaries[name] = SimulationScenarioSummary(
                name=name,
                levels=results,
                capacity_multiplier=capacity[0],
                capacity_trips=(capacity[0] * base_trips if capacity[0] is not None else None),
                capacity_reached=capacity[1],
                drivable_km=float(links.length_m[enabled].sum() / 1000.0),
            )

        baseline, planned = summaries["without_superblocks"], summaries["with_superblocks"]
        base_one = next(i for i in baseline.levels if math.isclose(i.demand_multiplier, 1.0))
        plan_one = next(i for i in planned.levels if math.isclose(i.demand_multiplier, 1.0))

        elastic_result: SimulationLevelResult | None = None
        elastic_assignment: _Assignment | None = None
        if elastic:
            elastic_assignment, trips = self._elastic(
                network,
                base_trips,
                detail["without_superblocks"],
                detail["with_superblocks"],
                lambda k: self._report(
                    f"Letting trips respond to the plan (round {k})",
                    0.1 + 0.85 * (done + k) / total_runs,
                ),
            )
            elastic_result = self._level_result(1.0, trips, elastic_assignment, network)
            elastic_result.travel_time_index = (
                elastic_result.mean_trip_minutes * 60.0 / reference_seconds
                if reference_seconds > 0
                else 0.0
            )

        charge_summary: EntryChargeSummary | None = None
        charged: dict[str, _Assignment] = {}
        if settings.entry_charge is not None:
            charge_summary, charged = self._charge_scenarios(
                network,
                base_trips,
                detail["without_superblocks"],
                elastic_assignment,
                trips if elastic else base_trips,
                lambda message: self._report(message, 0.95),
            )

        capacity_change = None
        if baseline.capacity_multiplier and planned.capacity_multiplier is not None:
            capacity_change = (
                planned.capacity_multiplier / baseline.capacity_multiplier - 1.0
            ) * 100.0

        result = CapacitySimulationResult(
            settings=settings,
            base_peak_hour_trips=base_trips,
            demand_calibrated=calibrated,
            zone_count=network.zone_count,
            connector_count=int(network.connectors.size),
            node_count=len(network.node_ids),
            link_count=int(links.enabled_base.sum()),
            links_closed_by_plan=int((links.enabled_base & ~links.enabled_plan).sum()),
            junctions_cut_off_by_plan=self._cut_off,
            baseline=baseline,
            planned=planned,
            capacity_change_percent=capacity_change,
            mean_trip_minutes_change_percent=_change(
                base_one.mean_trip_minutes, plan_one.mean_trip_minutes
            ),
            vehicle_km_change_percent=_change(base_one.vehicle_km, plan_one.vehicle_km),
            vehicle_hours_change_percent=_change(base_one.vehicle_hours, plan_one.vehicle_hours),
            planned_elastic=elastic_result,
            trips_not_made_share=(
                max(0.0, 1.0 - elastic_result.trips / base_one.trips)
                if elastic_result is not None and base_one.trips > 0
                else None
            ),
            elastic_mean_trip_minutes_change_percent=(
                _change(base_one.mean_trip_minutes, elastic_result.mean_trip_minutes)
                if elastic_result is not None
                else None
            ),
            elastic_vehicle_km_change_percent=(
                _change(base_one.vehicle_km, elastic_result.vehicle_km)
                if elastic_result is not None
                else None
            ),
            demand_source=self._demand_source(),
            external_trip_share=self._external_share,
            gateway_count=network.gateway_count,
            turn_model=settings.turn_model,
            movements=network.movements,
            turn_restrictions_applied=network.restrictions_applied,
            signalised_junctions=network.signalised,
            destination_gates=int((links.gated & links.enabled_plan).sum()),
            links=self._map_links(
                network,
                detail["without_superblocks"],
                detail["with_superblocks"],
                elastic_assignment,
                boundary_ids,
                charged=charged,
            ),
            entry_charge=charge_summary,
            bpr_alpha=self._alpha,
            traffic_counts=self._count_fits(
                detail["without_superblocks"], detail["with_superblocks"]
            ),
            limitations=self._limitations(calibrated, baseline, planned),
        )
        result.environment = self._environment(
            network,
            detail["without_superblocks"],
            detail["with_superblocks"],
            elastic_assignment,
            boundary_ids,
            charged,
        )
        result.processing_time_seconds = time.monotonic() - started
        self._report("Simulation complete", 1.0)
        return result

    # ----------------------------------------------------------- network build

    def _build_network(self) -> _Network:
        settings = self.settings
        builder = TurnGraphBuilder(self.graph)
        base_graph = builder.road_graph(VehicleClass.CAR, [])
        plan_graph = builder.road_graph(VehicleClass.CAR, self.modifications)
        # Residents' network: destination-only gates are open to them.
        permit_graph = builder.road_graph(VehicleClass.PERMIT, self.modifications)

        node_ids = [
            int(node) for node, data in self.graph.nodes(data=True) if "x" in data and "y" in data
        ]
        if len(node_ids) < 2:
            raise ValueError("the street network has too few junctions to simulate")
        index = {node: position for position, node in enumerate(node_ids)}
        lon = np.array([float(self.graph.nodes[node]["x"]) for node in node_ids])
        lat = np.array([float(self.graph.nodes[node]["y"]) for node in node_ids])

        records: dict[tuple[int, int], dict[str, Any]] = {}
        for state, graph in (("base", base_graph), ("plan", plan_graph), ("permit", permit_graph)):
            for u, v, data in graph.edges(data=True):
                if u == v or u not in index or v not in index:
                    continue
                if not edge_allows_vehicle(data, VehicleClass.CAR):
                    continue
                pair = (index[u], index[v])
                travel = max(0.5, _travel_time_seconds(data))
                record = records.get(pair)
                if record is None:
                    record = records[pair] = {
                        "time": travel,
                        "data": data,
                        "capacity": {},
                        "base": False,
                        "plan": False,
                        "permit": False,
                    }
                elif travel < record["time"]:
                    record["time"], record["data"] = travel, data
                record[state] = True
                # Parallel ways between the same junctions add their capacity.
                record["capacity"].setdefault(state, 0.0)
                record["capacity"][state] += _edge_capacity_vph(data)
        # A permit-only link must exist today too; anything else is a two-way
        # change already in the plan state.
        records = {
            pair: record for pair, record in records.items() if record["base"] or record["plan"]
        }
        if not records:
            raise ValueError("the street network has no drivable links")

        pairs = list(records)
        values = [records[pair] for pair in pairs]
        data_list = [record["data"] for record in values]
        highways = [_highway(data) for data in data_list]
        lengths = np.array([max(1.0, float(data.get("length", 0) or 0)) for data in data_list])
        tail = np.array([pair[0] for pair in pairs], dtype=np.int64)
        head = np.array([pair[1] for pair in pairs], dtype=np.int64)
        enabled_plan = np.array([record["plan"] for record in values])
        gated = np.array([record["permit"] and not record["plan"] for record in values])
        start_bearing, end_bearing = self._bearings(data_list, tail, head, lon, lat)
        links = _Links(
            tail=tail,
            head=head,
            free_time=np.array([record["time"] for record in values]),
            capacity=np.array(
                [
                    max(
                        record["capacity"].get("base", 0.0),
                        record["capacity"].get("plan", 0.0),
                        record["capacity"].get("permit", 0.0),
                        50.0,
                    )
                    for record in values
                ]
            ),
            length_m=lengths,
            is_main=np.array([highway in MAIN_ROAD_TYPES for highway in highways]),
            rank=np.array([ROAD_RANK.get(highway, 0) for highway in highways]),
            activity=lengths
            * np.array([ACTIVITY_WEIGHT.get(highway, 1.0) for highway in highways]),
            enabled_base=np.array([record["base"] for record in values]),
            enabled_plan=enabled_plan | gated,
            gated=gated,
            start_bearing=start_bearing,
            end_bearing=end_bearing,
            osm_ids=[_osm_ids(data.get("osmid")) for data in data_list],
            data=data_list,
        )
        street_nodes = len(node_ids)
        movements, restricted, signals = self._movements(links, street_nodes)

        zones, connectors, gateways = self._zones(street_nodes, lon, lat, links, movements)
        if settings.turn_model:
            self._limit_at_lights(links, signals)
        zone_count = int(zones.max()) + 1
        link_count = links.tail.size
        sources = link_count + np.arange(zone_count)
        sinks = link_count + zone_count + np.arange(zone_count)

        # Arcs: movements between street links, zone sources onto the links
        # leaving a connector, links arriving at a connector into zone sinks.
        out_links: dict[int, list[int]] = defaultdict(list)
        in_links: dict[int, list[int]] = defaultdict(list)
        for link in range(link_count):
            out_links[int(links.tail[link])].append(link)
            in_links[int(links.head[link])].append(link)
        source_tail, source_head = [], []
        sink_tail, sink_head = [], []
        for zone, node in zip(zones.tolist(), connectors.tolist(), strict=True):
            for link in out_links.get(node, []):
                source_tail.append(sources[zone])
                source_head.append(link)
            for link in in_links.get(node, []):
                sink_tail.append(link)
                sink_head.append(sinks[zone])
        m_from, m_to, m_delay = movements
        arc_tail = np.concatenate([m_from, np.array(source_tail, dtype=np.int64), sink_tail])
        arc_head = np.concatenate([m_to, np.array(source_head, dtype=np.int64), sink_head])
        arc_link = np.concatenate(
            [m_to, np.array(source_head, dtype=np.int64), np.full(len(sink_tail), -1)]
        ).astype(np.int64)
        arc_delay = np.concatenate([m_delay, np.zeros(len(source_tail) + len(sink_tail))])
        from_link = np.concatenate(
            [m_from, np.full(len(source_tail), -1), np.array(sink_tail, dtype=np.int64)]
        ).astype(np.int64)

        def state(enabled: np.ndarray) -> np.ndarray:
            into = np.where(arc_link >= 0, enabled[np.maximum(arc_link, 0)], True)
            out_of = np.where(from_link >= 0, enabled[np.maximum(from_link, 0)], True)
            return into & out_of

        penalty = np.where(
            arc_link >= 0, links.gated[np.maximum(arc_link, 0)] * settings.gate_penalty_s, 0.0
        )
        # A route already on a gated link does not pay again to continue on it.
        same_gate = (from_link >= 0) & links.gated[np.maximum(from_link, 0)]
        penalty = np.where(same_gate, 0.0, penalty)
        arcs = _Arcs(
            tail=arc_tail.astype(np.int64),
            head=arc_head.astype(np.int64),
            link=arc_link,
            delay=arc_delay,
            enabled_base=state(links.enabled_base),
            enabled_plan=state(links.enabled_plan),
            penalty_plan=penalty,
        )
        return _Network(
            node_ids=node_ids,
            lon=lon,
            lat=lat,
            links=links,
            arcs=arcs,
            connectors=connectors,
            zone_count=zone_count,
            sources=sources,
            sinks=sinks,
            node_count=link_count + 2 * zone_count,
            gateway_count=gateways,
            movements=int(m_from.size),
            restrictions_applied=restricted,
            signalised=len(signals),
            connector_zones=zones,
        )

    @staticmethod
    def _bearings(
        data_list: list[dict[str, Any]],
        tail: np.ndarray,
        head: np.ndarray,
        lon: np.ndarray,
        lat: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Compass bearing of each link where it leaves and where it arrives."""
        start = np.zeros(tail.size)
        end = np.zeros(tail.size)
        for position, data in enumerate(data_list):
            start[position], end[position] = street_bearings(
                data,
                (float(lon[tail[position]]), float(lat[tail[position]])),
                (float(lon[head[position]]), float(lat[head[position]])),
            )
        return start, end

    def _movements(
        self, links: _Links, node_count: int
    ) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray], int, set[int]]:
        """Legal movements between links at every junction, and the signalised ones."""
        settings = self.settings
        out_links: dict[int, list[int]] = defaultdict(list)
        in_links: dict[int, list[int]] = defaultdict(list)
        for link in range(links.tail.size):
            if links.enabled_base[link] or links.enabled_plan[link]:
                out_links[int(links.tail[link])].append(link)
                in_links[int(links.head[link])].append(link)

        rules: dict[tuple[int, int], list[TurnRestriction]] = defaultdict(list)
        seen: set[tuple[int, int, int, str]] = set()
        for rule in self.turn_restrictions:
            key = (rule.from_osm_id, rule.via_node_id, rule.to_osm_id, rule.kind)
            if key in seen or not _class_matches(rule, VehicleClass.CAR):
                continue
            seen.add(key)
            rules[(rule.from_osm_id, int(rule.via_node_id))].append(rule)
        node_ids = [int(node) for node, data in self.graph.nodes(data=True) if "x" in data]
        signals = self._signalised(links, node_ids, in_links, out_links)
        delays = JunctionDelays(
            signal_straight_s=settings.signal_delay_straight_s,
            signal_right_s=settings.signal_delay_right_s,
            signal_left_s=settings.signal_delay_left_s,
            give_way_s=settings.give_way_delay_s,
            give_way_left_extra_s=settings.give_way_left_extra_s,
            priority_left_s=settings.priority_left_delay_s,
        )

        from_list: list[int] = []
        to_list: list[int] = []
        delay_list: list[float] = []
        restricted = 0
        for node in range(node_count):
            incoming = in_links.get(node)
            outgoing = out_links.get(node)
            if not incoming or not outgoing:
                continue
            signalised = node in signals
            top_rank = max(int(links.rank[link]) for link in incoming)
            for a in incoming:
                a_rules = []
                if rules:
                    via = node_ids[node]
                    for osm in links.osm_ids[a]:
                        a_rules.extend(rules.get((osm, via), ()))
                choices = [b for b in outgoing if links.head[b] != links.tail[a]]
                dead_end = not choices
                if dead_end:
                    choices = [b for b in outgoing]
                for b in choices:
                    if a_rules:
                        blocked = False
                        for rule in a_rules:
                            target = rule.to_osm_id in links.osm_ids[b]
                            if (rule.kind == "no_turn" and target) or (
                                rule.kind == "only_turn" and not target
                            ):
                                blocked = True
                                break
                        if blocked:
                            restricted += 1
                            continue
                    if not settings.turn_model:
                        delay = 0.0
                    elif dead_end:
                        delay = settings.dead_end_u_turn_s
                    else:
                        delay = delays.seconds(
                            float(links.end_bearing[a]),
                            float(links.start_bearing[b]),
                            rank_in=int(links.rank[a]),
                            top_rank=top_rank,
                            signalised=signalised,
                            legs=len(incoming) + len(outgoing),
                        )
                    from_list.append(a)
                    to_list.append(b)
                    delay_list.append(delay)
        return (
            (
                np.array(from_list, dtype=np.int64),
                np.array(to_list, dtype=np.int64),
                np.array(delay_list),
            ),
            restricted,
            signals,
        )

    def _signalised(
        self,
        links: _Links,
        node_ids: list[int],
        in_links: Mapping[int, list[int]],
        out_links: Mapping[int, list[int]],
    ) -> set[int]:
        """Junctions run by traffic lights."""
        signals: set[int] = set()
        for position, node in enumerate(node_ids):
            legs = in_links.get(position, []) + out_links.get(position, [])
            ends = {int(links.tail[leg]) for leg in legs} | {int(links.head[leg]) for leg in legs}
            streets = [
                (
                    str(_first(links.data[leg].get("name")) or _osm_id(links.data[leg])),
                    int(links.rank[leg]),
                )
                for leg in legs
            ]
            if is_signalised(self.graph.nodes[node].get("highway"), len(ends) - 1, streets):
                signals.add(position)
        return signals

    def _limit_at_lights(self, links: _Links, signals: set[int]) -> None:
        """Cut the capacity of streets that end at traffic lights to their green time.

        Lights are set so that every phase clears its own traffic, so a street
        and the busiest street it crosses share the green in proportion to the
        traffic that each carries per lane (Webster 1958), read here from their
        road classes. Where cars cross no other street, only pedestrians stop
        them. A queue leaves at the saturation flow, and no street passes more
        than it can carry between junctions.
        """
        settings = self.settings
        per_lane = np.array([_edge_capacity_vph(data) / car_lanes(data) for data in links.data])
        lanes = links.capacity / per_lane
        incoming: dict[int, list[int]] = defaultdict(list)
        for link in np.nonzero(links.enabled_base | links.enabled_plan)[0].tolist():
            if int(links.head[link]) in signals:
                incoming[int(links.head[link])].append(link)
        for approaches in incoming.values():
            bearings = links.end_bearing[approaches]
            for own, bearing in zip(approaches, bearings, strict=True):
                angle = np.abs(bearings - bearing) % 180.0
                crossing = per_lane[approaches][(angle > 45.0) & (angle < 135.0)]
                share = (
                    per_lane[own] / (per_lane[own] + crossing.max())
                    if crossing.size
                    else 1.0 - settings.signal_pedestrian_share
                )
                passes = lanes[own] * settings.signal_saturation_flow_vph
                passes *= settings.signal_used_share * share
                links.capacity[own] = min(links.capacity[own], passes)

    def _zones(
        self,
        node_count: int,
        lon: np.ndarray,
        lat: np.ndarray,
        links: _Links,
        movements: tuple[np.ndarray, np.ndarray, np.ndarray],
    ) -> tuple[np.ndarray, np.ndarray, int]:
        """Grid zones over junctions every car can reach and leave in both networks.

        Trips start and end only where both networks connect (residents may
        pass gates). Junctions that only a closed filter or closure cuts off
        are counted for the report. Gateway zones sit where main roads cross
        the edge of the area.
        """
        settings = self.settings

        def core(enabled: np.ndarray) -> np.ndarray:
            matrix = csr_matrix(
                (np.ones(int(enabled.sum())), (links.tail[enabled], links.head[enabled])),
                shape=(node_count, node_count),
            )
            _count, labels = connected_components(matrix, directed=True, connection="strong")
            return labels == np.bincount(labels).argmax()

        base_core = core(links.enabled_base)
        in_core = base_core & core(links.enabled_plan)
        self._cut_off = int((base_core & ~in_core).sum())
        if in_core.sum() < 2:
            in_core = base_core

        activity = np.zeros(node_count)
        base = links.enabled_base
        np.add.at(activity, links.tail[base], links.activity[base] / 2.0)
        np.add.at(activity, links.head[base], links.activity[base] / 2.0)
        local = np.zeros(node_count, dtype=bool)
        local_links = base & ~links.is_main & (links.activity > 0)
        local[links.tail[local_links]] = True
        local[links.head[local_links]] = True

        lat0 = float(lat[in_core].mean())
        x0, y0 = float(lon[in_core].min()), float(lat[in_core].min())
        scale_x = METRES_PER_DEGREE_LON * math.cos(math.radians(lat0))

        def project(lon_values, lat_values):
            return (np.asarray(lon_values) - x0) * scale_x, (
                np.asarray(lat_values) - y0
            ) * METRES_PER_DEGREE_LAT

        x, y = project(lon, lat)
        candidates = np.nonzero(in_core)[0]

        land_use = self.residents is not None
        if land_use:
            px, py = project(self.residents.lon, self.residents.lat)
            jobs = self.jobs if self.jobs is not None else self.residents
            jx, jy = project(jobs.lon, jobs.lat)

        size = settings.zone_size_m
        for _attempt in range(30):
            node_cell = _cell_key(x[candidates], y[candidates], size)
            cells, cell_index = np.unique(node_cell, return_inverse=True)
            if land_use:
                production, attraction = self._land_use_weights(
                    cells,
                    _cell_key(px, py, size),
                    self.residents.residents,
                    _cell_key(jx, jy, size),
                    jobs.residents,
                    x[candidates],
                    y[candidates],
                    cell_index,
                    size,
                )
                weights = production + attraction
            else:
                weights = np.bincount(
                    cell_index, weights=activity[candidates], minlength=cells.size
                )
            if np.count_nonzero(weights) <= settings.max_zones:
                break
            size *= math.sqrt(np.count_nonzero(weights) / settings.max_zones) * 1.02

        connectors: list[int] = []
        zone_of: list[int] = []
        zone_production: list[float] = []
        zone_attraction: list[float] = []
        zone = 0
        order = np.argsort(cell_index, kind="stable")
        boundaries = np.searchsorted(cell_index[order], np.arange(cells.size + 1))
        for cell_number in range(cells.size):
            if weights[cell_number] <= 0:
                continue
            members = candidates[order[boundaries[cell_number] : boundaries[cell_number + 1]]]
            preferred = members[local[members]]
            pool = preferred if preferred.size else members
            centre_x = np.average(x[members], weights=activity[members] + 1e-9)
            centre_y = np.average(y[members], weights=activity[members] + 1e-9)
            chosen = [int(pool[np.argmin((x[pool] - centre_x) ** 2 + (y[pool] - centre_y) ** 2)])]
            # Farthest-point picks spread the remaining connectors over the zone.
            while len(chosen) < min(settings.connectors_per_zone, pool.size):
                distance = np.min(
                    [(x[pool] - x[node]) ** 2 + (y[pool] - y[node]) ** 2 for node in chosen],
                    axis=0,
                )
                chosen.append(int(pool[np.argmax(distance)]))
            connectors.extend(chosen)
            zone_of.extend([zone] * len(chosen))
            if land_use:
                zone_production.append(float(production[cell_number]))
                zone_attraction.append(float(attraction[cell_number]))
            else:
                zone_production.append(float(weights[cell_number]))
                zone_attraction.append(float(weights[cell_number]))
            zone += 1
        internal = zone
        if internal < 2:
            raise ValueError("the area is too small to build at least two demand zones")

        production = np.array(zone_production)
        attraction = np.array(zone_attraction)
        production /= production.sum()
        attraction /= attraction.sum()
        if self.partition is not None and self.partition.boundary is not None:
            area = shapely.transform(
                shape(self.partition.boundary.model_dump()),
                lambda lonlat: np.column_stack(project(lonlat[:, 0], lonlat[:, 1])),
            )
        else:
            area = box(x[in_core].min(), y[in_core].min(), x[in_core].max(), y[in_core].max())
        inner = area.buffer(-settings.gateway_band_m)
        both = links.enabled_base & links.enabled_plan
        leads_in = _reached(in_core, links.head[both], links.tail[both])
        led_to = _reached(in_core, links.tail[both], links.head[both])
        gateways = self._gateways(links, x, y, leads_in, led_to, inner)
        share = settings.external_trip_share if gateways else 0.0
        self._external_share = share
        capacity = np.array([weight for _nodes, weight in gateways])
        if gateways:
            capacity /= capacity.sum()
            for nodes, _weight in gateways:
                connectors.extend(nodes)
                zone_of.extend([zone] * len(nodes))
                zone += 1
        self._production, self._attraction = production, attraction
        self._gateway_weights = capacity
        return (
            np.array(zone_of, dtype=np.int64),
            np.array(connectors, dtype=np.int64),
            len(gateways),
        )

    def _land_use_weights(
        self,
        cells: np.ndarray,
        home_cells: np.ndarray,
        homes: np.ndarray,
        job_cells: np.ndarray,
        jobs: np.ndarray,
        node_x: np.ndarray,
        node_y: np.ndarray,
        node_cell_index: np.ndarray,
        size: float,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Residents and jobs per zone cell; cells without junctions pass theirs to the nearest."""
        position = {int(cell): index for index, cell in enumerate(cells.tolist())}
        centres_x = np.bincount(node_cell_index, weights=node_x, minlength=cells.size)
        centres_y = np.bincount(node_cell_index, weights=node_y, minlength=cells.size)
        counts = np.maximum(np.bincount(node_cell_index, minlength=cells.size), 1)
        tree = cKDTree(np.column_stack([centres_x / counts, centres_y / counts]))

        def gather(point_cells: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, float]:
            out = np.zeros(cells.size)
            mapped = np.array([position.get(int(cell), -1) for cell in point_cells.tolist()])
            inside = mapped >= 0
            np.add.at(out, mapped[inside], values[inside])
            dropped = 0.0
            if (~inside).any():
                column, row = _cell_position(point_cells[~inside])
                cx, cy = (column + 0.5) * size, (row + 0.5) * size
                distance, nearest = tree.query(np.column_stack([cx, cy]))
                # Homes far from any drivable junction (islands, forest) drop out.
                near = distance <= 2.0 * size
                np.add.at(out, nearest[near], values[~inside][near])
                dropped = float(values[~inside][~near].sum())
            return out, dropped

        production, dropped = gather(home_cells, homes)
        attraction, _ = gather(job_cells, jobs)
        self._land_use_dropped = dropped / max(float(homes.sum()), 1e-9)
        return production, attraction

    @staticmethod
    def _gateways(
        links: _Links,
        x: np.ndarray,
        y: np.ndarray,
        leads_in: np.ndarray,
        led_to: np.ndarray,
        inner: BaseGeometry,
    ) -> list[tuple[list[int], float]]:
        """Where main roads leave ``inner``, the area less a band along its edge.

        Returns, for each group of crossings, its junctions just outside
        ``inner`` and the vehicles an hour that can enter there. ``leads_in`` and
        ``led_to`` mark the junctions with a way into and out of the connected
        network: a one-way carriageway cut off at the edge has only one of them.
        """
        if inner.is_empty:
            return []
        inside = shapely.contains_xy(inner, x, y)
        gateway_highways = np.array([_highway(data) in GATEWAY_ROAD_TYPES for data in links.data])
        usable = gateway_highways & links.enabled_base
        enters = usable & ~inside[links.tail] & inside[links.head] & leads_in[links.head]
        leaves = usable & inside[links.tail] & ~inside[links.head] & led_to[links.tail]
        inward, outward = np.zeros(x.size), np.zeros(x.size)
        np.add.at(inward, links.tail[enters], links.capacity[enters])
        np.add.at(outward, links.head[leaves], links.capacity[leaves])
        outer = np.nonzero(inward + outward)[0]
        if not outer.size:
            return []
        places = np.column_stack([x[outer], y[outer]])
        pairs = cKDTree(places).query_pairs(GATEWAY_GAP_M, output_type="ndarray")
        near = csr_matrix((np.ones(len(pairs)), pairs.T), shape=(outer.size,) * 2)
        _count, group = connected_components(near, directed=False)
        clusters = [outer[group == number] for number in range(group.max() + 1)]
        clusters = [nodes for nodes in clusters if inward[nodes].any() and outward[nodes].any()]
        if not clusters:
            return []
        weights = _entering(
            links,
            [nodes[inward[nodes] > 0] for nodes in clusters],
            np.array([inward[nodes].sum() for nodes in clusters]),
            np.nonzero(shapely.contains_xy(inner.buffer(-GATEWAY_DEPTH_M), x, y))[0],
        )
        gateways = []
        for nodes, weight in zip(clusters, weights.tolist(), strict=True):
            if weight > 0:
                ways_in = nodes[np.argsort(-inward[nodes], kind="stable")][:2]
                ways_out = nodes[np.argsort(-outward[nodes], kind="stable")][:2]
                gateways.append((sorted({*ways_in.tolist(), *ways_out.tolist()}), weight))
        return gateways

    # ------------------------------------------------------------------ demand

    def _demand_source(self) -> str:
        if self.residents is None:
            return "street length"
        return f"residents ({self.residents.source})" + (
            f" and jobs ({self.jobs.source})" if self.jobs is not None else ""
        )

    def _build_demand(self, network: _Network) -> tuple[float, float, bool]:
        """Gravity demand shares, the level-1.0 trip total and the reference trip time."""
        settings = self.settings
        free = self._all_or_nothing(
            network,
            False,
            network.links.free_time,
            np.ones((network.zone_count,) * 2),
            skims=True,
        )
        minutes = free.skims

        shares = self._gravity_shares(minutes)
        network.demand = shares

        unit = self._all_or_nothing(network, False, network.links.free_time, shares)
        reference_seconds = unit.cost / max(unit.served, 1e-12)
        self._reference_seconds = reference_seconds
        self._counts = self._counted_streets(network)
        for item in self._counts:
            network.arcs.delay[np.isin(network.arcs.link, item.links)] += item.delay_s
        if settings.peak_hour_trips is not None:
            return reference_seconds, float(settings.peak_hour_trips), False
        fitted = [item for item in self._counts if item.count.calibrate]
        if fitted:
            trips = self._fit_to_counts(network, minutes, fitted)
            return self._reference_seconds, trips, True
        links = network.links
        enabled = links.enabled_base
        main = enabled & links.is_main
        pool = main if links.length_m[main].sum() > 0 else enabled
        ratio = unit.flows[pool] / links.capacity[pool]
        mean_load = float(np.average(ratio, weights=links.length_m[pool]))
        if mean_load <= 0:
            raise ValueError("no trips reach the main roads; the area is too small to simulate")
        trips = 0.5 / mean_load
        return reference_seconds, self._calibrate(network, reference_seconds, trips), True

    def _gravity_shares(self, minutes: np.ndarray) -> np.ndarray:
        """Share of all trips from each zone to each other zone.

        Trips between the area's own zones follow residents to jobs with a
        gravity model. The external share is split evenly between trips that
        enter through a gateway (to jobs, by the same gravity) and trips that
        leave through one (from homes, to gateways weighted by road capacity),
        so exactly that share of trips has an end outside the area.
        """
        decay = self.settings.distance_decay_per_minute
        inner = self._production.size
        share = self._external_share
        with np.errstate(over="ignore", invalid="ignore"):
            friction = np.exp(-decay * minutes)
        friction[~np.isfinite(friction)] = 0.0
        np.fill_diagonal(friction, 0.0)

        def spread(origins: np.ndarray, weights: np.ndarray, rows, columns) -> np.ndarray:
            pull = friction[rows][:, columns] * weights[None, :]
            totals = pull.sum(axis=1, keepdims=True)
            out = np.divide(pull, totals, out=np.zeros_like(pull), where=totals > 0)
            out *= origins[:, None]
            return out / max(out.sum(), 1e-12)

        zones = friction.shape[0]
        shares = np.zeros((zones, zones))
        internal = slice(0, inner)
        shares[internal, internal] = (1 - share) * spread(
            self._production, self._attraction, internal, internal
        )
        if share > 0:
            gateway = slice(inner, zones)
            gates = self._gateway_weights
            shares[gateway, internal] = (share / 2) * spread(
                gates, self._attraction, gateway, internal
            )
            shares[internal, gateway] = (share / 2) * spread(
                self._production, gates, internal, gateway
            )
        return shares / max(shares.sum(), 1e-12)

    def _calibrate(self, network: _Network, reference_seconds: float, trips: float) -> float:
        """Find the trip total at which today's peak trip takes the target index.

        The excess delay (index - 1) grows roughly as a power of demand, so the
        search is a secant on log(index - 1) against log(trips), on
        equilibria warm-started from the previous guess.
        """
        target = self.settings.target_peak_travel_time_index
        iterations = self.settings.max_iterations
        points: list[tuple[float, float]] = []
        start: _State | None = None
        best = (math.inf, trips)
        for _attempt in range(6):
            if start is not None and points:
                factor = trips / points[-1][0]
                start = tuple(part * factor for part in start)
            assignment = self._equilibrium(
                network, False, network.demand * trips, start, max_iterations=iterations
            )
            start = assignment.state
            index = self._real_cost(network, False, assignment) / max(assignment.served, 1e-9)
            index /= reference_seconds
            if abs(index - target) < best[0]:
                best = (abs(index - target), trips)
            if abs(index - target) <= 0.02:
                break
            excess = max(index - 1.0, 1e-4)
            points.append((trips, math.log(excess)))
            if len(points) >= 2:
                (t0, e0), (t1, e1) = points[-2], points[-1]
                slope = (e1 - e0) / (math.log(t1) - math.log(t0)) if t1 != t0 else 2.0
                slope = min(max(slope, 0.5), 8.0)
            else:
                slope = 2.0
            factor = math.exp((math.log(target - 1.0) - math.log(excess)) / slope)
            trips *= min(max(factor, 0.1), 10.0)
        return best[1]

    def _counted_streets(self, network: _Network) -> list[_CountedStreet]:
        """Find the links each traffic count was taken on, one per direction."""
        links = network.links
        found = []
        for count in self.settings.traffic_counts:
            name = count.name.casefold()
            scale_x = METRES_PER_DEGREE_LON * math.cos(math.radians(count.lat))
            near: list[tuple[float, int]] = []
            for link in np.nonzero(links.enabled_base)[0]:
                names = links.data[link].get("name")
                names = names if isinstance(names, (list, tuple, set)) else [names]
                if name not in {str(item).casefold() for item in names}:
                    continue
                line = links.data[link].get("geometry")
                if line is None:
                    ends = (int(links.tail[link]), int(links.head[link]))
                    line = LineString([(network.lon[node], network.lat[node]) for node in ends])
                local = shapely.transform(
                    line,
                    lambda c, at=count, scale=scale_x: np.column_stack(
                        [(c[:, 0] - at.lon) * scale, (c[:, 1] - at.lat) * METRES_PER_DEGREE_LAT]
                    ),
                )
                distance = float(shapely.distance(local, Point(0, 0)))
                if distance <= COUNT_MATCH_M:
                    near.append((distance, int(link)))
            if not near:
                logger.warning("No open street named %s near its traffic count", count.name)
                continue
            near.sort()
            first = near[0][1]
            chosen = [first]
            for _distance, link in near[1:]:
                turn = abs(links.start_bearing[link] - links.end_bearing[first]) % 360.0
                if min(turn, 360.0 - turn) > 120.0:
                    chosen.append(link)
                    break
            found.append(
                _CountedStreet(
                    count=count,
                    links=np.array(chosen),
                    counted_vph=count.vehicles_per_day * self.settings.peak_hour_share_of_day,
                    delay_s=0.0 if count.calibrate else count.delay_seconds,
                )
            )
        return found

    def _fit_to_counts(
        self, network: _Network, minutes: np.ndarray, fitted: list[_CountedStreet]
    ) -> float:
        """Set trips, congestion and street delays so that the model meets the counts.

        The number of trips makes the counted streets together carry their
        counted traffic, so the split between them tests the route choice.
        The strength of congestion (BPR alpha) makes the average trip take the
        target travel time index. Then each counted street gets a constant
        delay until its own traffic fits; only differences between these
        delays matter, so the smallest is zero.

        Rounds that go on from the last flows are quick, but some drivers stay
        on the routes of an earlier delay. So once the counts fit, the last
        rounds solve the network afresh, the way the simulation itself does,
        and the best of those is kept.
        """
        settings = self.settings
        counted = sum(item.counted_vph for item in fitted)
        free = network.links.free_time
        delay = network.arcs.delay.copy()
        trips = 5.0 * counted  # any start will do: the first round rescales it
        start: _State | None = None
        fresh = False
        best: tuple[tuple[bool, float], float, float, list[float], float] | None = None
        rounds = settings.calibration_rounds
        steps = min(settings.max_iterations, COUNT_FIT_ITERATIONS)
        for number in range(rounds):
            if settings.external_peak_trips is not None:
                share = min(0.8, settings.external_peak_trips / trips)
                if number < 3 or abs(share - self._external_share) > 0.005 * share:
                    # Changes the pattern of trips, so the old flows cannot be reused.
                    self._external_share = share
                    network.demand = self._gravity_shares(minutes)
                    start = None
            assignment = self._equilibrium(
                network,
                False,
                network.demand * trips,
                None if fresh else start,
                max_iterations=None if fresh else steps,
                min_iterations=0 if fresh or fitted[0].before_fit_vph is None else steps,
            )
            unit = self._all_or_nothing(network, False, free, network.demand)
            self._reference_seconds = unit.cost / max(unit.served, 1e-12)
            index = self._real_cost(network, False, assignment) / max(assignment.served, 1e-9)
            index /= self._reference_seconds
            flows = [float(assignment.flows[item.links].sum()) for item in fitted]
            worst = max(
                abs(flow / item.counted_vph - 1.0) for flow, item in zip(flows, fitted, strict=True)
            )
            logger.info(
                "Counts round %d%s: %.0f trips, index %.2f, alpha %.3f, worst street %.0f%%",
                *(number + 1, " (fresh)" if fresh else "", trips, index, self._alpha, worst * 100),
            )
            if number == 0:
                for item in fitted:
                    item.first_step_s = item.step_s = (
                        COUNT_DELAY_STEP_SHARE * self._reference_seconds
                    )
            if number >= 2 and abs(index - settings.target_peak_travel_time_index) < 0.05:
                for item, flow in zip(fitted, flows, strict=True):
                    if item.before_fit_vph is None:
                        item.before_fit_vph = flow * counted / max(sum(flows), 1e-9)
                if best is None or (not fresh, worst) < best[0]:
                    delays = [item.delay_s for item in fitted]
                    best = ((not fresh, worst), trips, self._alpha, delays, self._external_share)
                if not settings.fit_count_delays or (fresh and worst <= COUNT_FIT_TOLERANCE):
                    break
                if worst <= COUNT_FIT_TOLERANCE or (not fresh and number >= rounds - 5):
                    fresh = True
                    for item in fitted:
                        item.forget_levels()
                    continue
            if number == rounds - 1:
                break
            factor = counted / max(sum(flows), 1e-9)
            trips *= factor
            start = tuple(part * factor for part in assignment.state)
            excess = (settings.target_peak_travel_time_index - 1.0) / max(index - 1.0, 1e-3)
            self._alpha *= min(max(excess, 0.3), 3.0)
            if fitted[0].before_fit_vph is None:
                continue
            for item, flow in zip(fitted, flows, strict=True):
                item.delay_s = item.next_delay(math.log(max(flow, 1.0) / item.counted_vph))
            self._apply_count_delays(network, fitted, delay)
        if best is not None:
            _rank, trips, self._alpha, delays, share = best
            if share != self._external_share:
                self._external_share = share
                network.demand = self._gravity_shares(minutes)
            for item, seconds in zip(fitted, delays, strict=True):
                item.delay_s = seconds
            self._apply_count_delays(network, fitted, delay)
        for item in fitted:
            if item.before_fit_vph is None:
                item.before_fit_vph = float(assignment.flows[item.links].sum())
        return trips

    @staticmethod
    def _apply_count_delays(
        network: _Network, fitted: list[_CountedStreet], delay: np.ndarray
    ) -> None:
        """Put the counted streets' delays on top of the network's own ``delay``."""
        least = min(item.delay_s for item in fitted)
        network.arcs.delay = delay.copy()
        for item in fitted:
            item.shift(least)
            network.arcs.delay[np.isin(network.arcs.link, item.links)] += item.delay_s

    def _count_fits(self, baseline: _Assignment, planned: _Assignment) -> list[TrafficCountFit]:
        return [
            TrafficCountFit(
                name=item.count.name,
                calibrated=item.count.calibrate,
                counted_vph=item.counted_vph,
                modelled_before_fit_vph=item.before_fit_vph,
                modelled_vph=float(baseline.flows[item.links].sum()),
                planned_vph=float(planned.flows[item.links].sum()),
                delay_seconds=item.delay_s,
            )
            for item in self._counts
        ]

    def _elastic(
        self,
        network: _Network,
        base_trips: float,
        baseline: _Assignment,
        planned: _Assignment,
        report: Callable[[int], None],
        plan: bool = True,
        charge: bool = False,
        price_elasticity: float | None = None,
    ) -> tuple[_Assignment, float]:
        """Equilibrium once zone-to-zone trips respond to their new travel times.

        Trips between zones i and j become T0 * (t_new / t_today) ** e, with
        the times taken on the new state's own equilibrium (``planned``, the
        first guess). With the entry charge, trips whose route pays it are
        further scaled by the charge's share of their cost (``_charge_factor``).
        The demand and the assignment are iterated with averaging until they
        agree.
        """
        settings = self.settings
        reference = network.demand * base_trips
        today = baseline.skims
        current = planned
        demand = reference.copy()
        with np.errstate(divide="ignore", invalid="ignore"):
            for round_number in range(1, settings.elastic_iterations + 1):
                report(round_number)
                ratio = np.where(
                    (today > 0) & np.isfinite(today) & np.isfinite(current.skims),
                    current.skims / today,
                    1.0,
                )
                target = reference * np.power(np.maximum(ratio, 1e-3), settings.demand_elasticity)
                if charge and current.crossings is not None and price_elasticity is not None:
                    target = target * self._charge_factor(network, current, price_elasticity)
                target = np.where(np.isfinite(current.skims), target, 0.0)
                demand = demand + (target - demand) / (round_number + 1)
                # The demand changed shape, so the old flows are no feasible start.
                current = self._equilibrium(network, plan, demand, None, skims=True, charge=charge)
        return current, float(demand.sum())

    # ------------------------------------------------------------ entry charge

    def _mark_cordon(self, network: _Network) -> None:
        """Find the links inside, into and around the charged zone."""
        charge = self.settings.entry_charge
        if charge is None:
            return
        from shapely import contains_xy
        from shapely.geometry import Polygon

        polygon = Polygon([(float(p[0]), float(p[1])) for p in charge.cordon])
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        lat0 = math.radians(float(network.lat.mean()))
        scale = METRES_PER_DEGREE_LON * math.cos(lat0) / METRES_PER_DEGREE_LAT
        # Distance in metres from each junction to the cordon line, in a
        # locally metric frame (longitude scaled to latitude metres).
        from shapely import distance as shapely_distance
        from shapely import points
        from shapely.affinity import scale as shapely_scale

        boundary = shapely_scale(polygon.exterior, xfact=scale, yfact=1.0, origin=(0, 0))
        node_distance = (
            shapely_distance(boundary, points(network.lon * scale, network.lat))
            * METRES_PER_DEGREE_LAT
        )
        # Junctions on the cordon line count as outside, so the boundary road
        # itself stays free to drive along, as London's Inner Ring Road and
        # Stockholm's Essingeleden do. Without this, a ring road drawn a few
        # metres either side of the line would pay at every other junction.
        node_inside = contains_xy(polygon, network.lon, network.lat)
        node_inside &= node_distance > charge.boundary_tolerance_m
        links = network.links
        inside = node_inside[links.tail] & node_inside[links.head]
        entering = ~node_inside[links.tail] & node_inside[links.head]
        near = node_distance <= charge.ring_band_m
        ring = links.is_main & ~node_inside[links.tail] & ~node_inside[links.head]
        ring &= near[links.tail] & near[links.head]

        connector_inside = node_inside[network.connectors]
        zone_inside = np.zeros(network.zone_count, dtype=bool)
        counts = np.bincount(network.connector_zones, minlength=network.zone_count)
        share = np.bincount(
            network.connector_zones, weights=connector_inside, minlength=network.zone_count
        ) / np.maximum(counts, 1)
        zone_inside[: counts.size] = share > 0.5

        if charge.charged_bridge_names:
            patterns = [name.casefold() for name in charge.charged_bridge_names]
            bridge = np.array(
                [
                    bool(_first(data.get("bridge")))
                    and _first(data.get("bridge")) != "no"
                    and any(
                        pattern in str(_first(data.get("name")) or "").casefold()
                        for pattern in patterns
                    )
                    for data in links.data
                ],
                dtype=bool,
            )
            # Charge a bridge once per crossing: only on bridge links entered
            # from a link that is not part of the same bridge.
            charged_bridge = bridge & links.is_main
            entering = entering | charged_bridge
        arcs = network.arcs
        into = np.where(arcs.link >= 0, entering[np.maximum(arcs.link, 0)], False)
        if charge.charged_bridge_names:
            from_link = np.full(arcs.tail.shape, -1)
            # Arc tails are routing nodes; street-link nodes share the link index.
            street_tail = arcs.tail < len(links.tail)
            from_link[street_tail] = arcs.tail[street_tail]
            previous_bridge = np.where(
                from_link >= 0, charged_bridge[np.maximum(from_link, 0)], False
            )
            target_bridge = np.where(
                arcs.link >= 0, charged_bridge[np.maximum(arcs.link, 0)], False
            )
            into &= ~(target_bridge & previous_bridge)
        seconds = charge.charge * (1.0 - charge.exempt_share) / charge.value_of_time_per_hour
        arcs.cordon = into.astype(float)
        arcs.toll = arcs.cordon * seconds * 3600.0
        network.link_inside = inside
        network.link_entering = entering
        network.link_ring = ring
        network.zone_inside = zone_inside
        self._cordon_area_km2 = float(
            shapely_scale(polygon, xfact=scale, yfact=1.0, origin=(0, 0)).area
            * METRES_PER_DEGREE_LAT**2
            / 1e6
        )

    def _trip_costs(self, network: _Network, baseline: _Assignment) -> np.ndarray:
        """Today's generalised cost of every zone pair, in the charge's currency."""
        charge = self.settings.entry_charge
        assert charge is not None
        loaded = self._all_or_nothing(
            network, False, baseline.times, np.zeros_like(network.demand), distances=True
        )
        minutes = np.where(np.isfinite(baseline.skims), baseline.skims, 0.0)
        km = np.where(np.isfinite(loaded.distances), loaded.distances, 0.0)
        inner = self._production.size
        external = np.zeros(network.demand.shape, dtype=bool)
        external[inner:, :] = True
        external[:, inner:] = True
        minutes = minutes + external * charge.external_access_minutes
        km = km + external * charge.external_access_km
        return charge.value_of_time_per_hour * minutes / 60.0 + charge.running_cost_per_km * km

    def _charge_factor(
        self, network: _Network, assignment: _Assignment, elasticity: float
    ) -> np.ndarray:
        """How many of each pair's trips are still made once the charge applies."""
        charge = self.settings.entry_charge
        assert charge is not None and assignment.crossings is not None
        paying = assignment.crossings >= 0.5
        if charge.residents_exempt and network.zone_inside is not None:
            paying &= ~network.zone_inside[:, None]
        cost = np.maximum(self._base_costs, 1.0)
        response = np.power((cost + charge.charge) / cost, elasticity)
        response = charge.exempt_share + (1.0 - charge.exempt_share) * response
        return np.where(paying, response, 1.0)

    def _charge_scenarios(
        self,
        network: _Network,
        base_trips: float,
        baseline: _Assignment,
        plan_response: _Assignment | None,
        plan_trips: float,
        progress: Callable[[str], None],
    ) -> tuple[EntryChargeSummary, dict[str, _Assignment]]:
        """The charge alone and with the plan, each with trips responding."""
        charge = self.settings.entry_charge
        assert charge is not None and network.link_inside is not None
        assert baseline.crossings is not None
        self._today_flows = baseline.flows
        self._base_costs = self._trip_costs(network, baseline)
        reference = network.demand * base_trips
        entering = baseline.crossings >= 0.5
        if charge.residents_exempt and network.zone_inside is not None:
            entering &= ~network.zone_inside[:, None]
        weights = reference * entering
        mean_cost = (
            float((self._base_costs * weights).sum() / weights.sum()) if weights.sum() > 0 else 0.0
        )

        elasticities = {"": charge.price_elasticity}
        if charge.elasticity_range is not None:
            low, high = charge.elasticity_range
            elasticities.update({"_low": low, "_high": high})
        states: dict[str, _Assignment] = {}
        trips: dict[str, float] = {}
        used: dict[str, float] = {}
        for suffix, elasticity in elasticities.items():
            for name, plan in (("charge", False), ("plan_with_charge", True)):
                key = name + suffix
                used[key] = elasticity
                start = self._equilibrium(network, plan, reference, None, skims=True, charge=True)
                states[key], trips[key] = self._elastic(
                    network,
                    base_trips,
                    baseline,
                    start,
                    lambda k, key=key: progress(f"Entry charge: {key} (round {k})"),
                    plan=plan,
                    charge=True,
                    price_elasticity=elasticity,
                )

        scenarios = {"today": self._charge_result("today", baseline, base_trips, None, network)}
        scenarios["today"].revenue_per_peak_hour = 0.0
        if plan_response is not None:
            scenarios["plan"] = self._charge_result(
                "plan", plan_response, plan_trips, None, network, scenarios["today"], base_trips
            )
        for key, state in states.items():
            scenarios[key] = self._charge_result(
                key, state, trips[key], used[key], network, scenarios["today"], base_trips, True
            )
        summary = EntryChargeSummary(
            name=charge.name,
            charge=charge.charge,
            currency=charge.currency,
            area_km2=self._cordon_area_km2,
            cordon_links=int(network.link_entering.sum()),
            zones_inside=int(network.zone_inside.sum()),
            price_elasticity=charge.price_elasticity,
            elasticity_range=charge.elasticity_range,
            value_of_time_per_hour=charge.value_of_time_per_hour,
            exempt_share=charge.exempt_share,
            mean_entering_trip_cost=mean_cost,
            scenarios=scenarios,
            limitations=self._charge_limitations(),
        )
        return summary, {"charge": states["charge"], "plan_with_charge": states["plan_with_charge"]}

    def _charge_result(
        self,
        name: str,
        assignment: _Assignment,
        trips: float,
        elasticity: float | None,
        network: _Network,
        today: ChargeScenarioResult | None = None,
        base_trips: float | None = None,
        charged: bool = False,
    ) -> ChargeScenarioResult:
        charge = self.settings.entry_charge
        assert charge is not None
        links = network.links
        flows = assignment.flows
        km = links.length_m / 1000.0
        level = self._level_result(1.0, trips, assignment, network)
        entries = float(flows[network.link_entering].sum())
        inside = float((flows * km)[network.link_inside].sum())
        outside = float((flows * km)[~network.link_inside].sum())
        ring = float((flows * km)[network.link_ring].sum())
        result = ChargeScenarioResult(
            name=name,
            elasticity=elasticity,
            trips=trips,
            mean_trip_minutes=level.mean_trip_minutes,
            vehicle_km=level.vehicle_km,
            vehicle_hours=level.vehicle_hours,
            cordon_entries=entries,
            inside_vehicle_km=inside,
            outside_vehicle_km=outside,
            ring_vehicle_km=ring,
            congested_km=level.congested_km,
        )
        if charged:
            result.charged_entries = entries * (1.0 - charge.exempt_share)
            result.revenue_per_peak_hour = result.charged_entries * charge.charge
            result.revenue_per_year = (
                result.revenue_per_peak_hour
                / charge.peak_hour_share_of_day
                * charge.charging_days_per_year
            )
        if today is not None:
            result.trips_not_made_share = max(0.0, 1.0 - trips / max(base_trips or 0.0, 1e-9))
            for field_name in (
                "mean_trip_minutes",
                "vehicle_km",
                "vehicle_hours",
                "cordon_entries",
                "inside_vehicle_km",
                "outside_vehicle_km",
                "ring_vehicle_km",
            ):
                setattr(
                    result,
                    f"{field_name}_change_percent",
                    _change(getattr(today, field_name), getattr(result, field_name)),
                )
            before = self._today_flows
            # Both directions of a street count once per direction-link.
            grown = (flows > before * 1.1) & (flows - before >= 50.0)
            fallen = (flows < before / 1.1) & (before - flows >= 50.0)
            result.main_road_km_busier = float(km[grown & links.is_main].sum())
            result.minor_street_km_busier = float(km[grown & ~links.is_main].sum())
            result.main_road_km_quieter = float(km[fallen & links.is_main].sum())
        return result

    def _charge_limitations(self) -> list[str]:
        charge = self.settings.entry_charge
        assert charge is not None
        notes = [
            f"Routes weigh the charge at {charge.value_of_time_per_hour:,.0f} "
            f"{charge.currency} an hour of time, averaged over paying and exempt cars "
            f"({charge.exempt_share:.0%} exempt).",
            "Trips that pay respond with a constant elasticity on their generalised cost "
            f"({charge.price_elasticity:g}"
            + (
                f", range {charge.elasticity_range[0]:g} to {charge.elasticity_range[1]:g}"
                if charge.elasticity_range
                else ""
            )
            + "), transferred from measured cordon schemes; trips not made switch to "
            "transit, walking, cycling, another time or another destination, which is "
            "not modelled further.",
            "The charge is paid once per peak-hour trip into the zone; a daily charge "
            "paid once for several trips would weigh less per trip.",
        ]
        if charge.residents_exempt:
            notes.append("Trips starting inside the zone do not pay.")
        return notes

    # -------------------------------------------------------------- assignment

    def _arc_costs(
        self, network: _Network, plan: bool, link_times: np.ndarray, charge: bool = False
    ) -> np.ndarray:
        arcs = network.arcs
        costs = np.where(arcs.link >= 0, link_times[np.maximum(arcs.link, 0)], 0.0) + arcs.delay
        return np.maximum(costs + self._steering(network, plan, charge), 1e-3)

    @staticmethod
    def _steering(network: _Network, plan: bool, charge: bool) -> np.ndarray | float:
        """Route costs that are not time: gate penalties and the entry charge."""
        arcs = network.arcs
        extra: np.ndarray | float = arcs.penalty_plan if plan else 0.0
        if charge and arcs.toll.size:
            extra = extra + arcs.toll
        return extra

    @dataclass
    class _Loaded:
        flows: np.ndarray
        arc_flows: np.ndarray
        cost: float
        served: float
        blocked: float
        misjudged: float
        skims: np.ndarray | None
        crossings: np.ndarray | None = None
        distances: np.ndarray | None = None

    def _all_or_nothing(
        self,
        network: _Network,
        plan: bool,
        link_times: np.ndarray,
        demand: np.ndarray,
        skims: bool = False,
        charge: bool = False,
        distances: bool = False,
        misjudge: bool = False,
    ) -> _Loaded:
        """Load every trip on its current shortest path.

        With ``misjudge`` each batch of neighbouring origins takes the path that
        looks shortest to its drivers (``_misjudgement``).
        """
        arcs = network.arcs
        size = network.node_count
        enabled = arcs.enabled_plan if plan else arcs.enabled_base
        costs = self._arc_costs(network, plan, link_times, charge)
        arc_ids = np.nonzero(enabled)[0]
        matrix = csr_matrix(
            (costs[arc_ids], (arcs.tail[arc_ids], arcs.head[arc_ids])), shape=(size, size)
        )
        misjudge = misjudge and self.settings.route_perception_variance_s > 0
        origins_together = MISJUDGING_BATCH if misjudge else ORIGIN_BATCH
        keys = arcs.tail[arc_ids] * size + arcs.head[arc_ids]
        key_order = np.argsort(keys)
        sorted_keys = keys[key_order]
        steering = self._steering(network, plan, charge)
        # Penalties and charges paid on the way to each routing node are taken
        # off, to report real times.
        penalised = (
            steering if skims and isinstance(steering, np.ndarray) and steering.any() else None
        )
        counting = skims and arcs.cordon.size > 0
        lengths = (
            np.where(arcs.link >= 0, network.links.length_m[np.maximum(arcs.link, 0)], 0.0)
            if distances
            else None
        )

        def path_sums(predecessors: np.ndarray, values: np.ndarray) -> np.ndarray:
            return _tree_path_sums(
                predecessors,
                lambda parent, child: _lookup(
                    sorted_keys, key_order, arc_ids, size, parent, child, values
                ),
            )[:, sinks]

        sinks = network.sinks

        def load(zones: np.ndarray) -> tuple:
            """Route one batch of origins; returns its flows, totals and skims."""
            seen, error = matrix, None
            if misjudge:
                error = self._misjudgement(network, int(zones[0]) // origins_together)
                seen = csr_matrix(
                    (
                        np.maximum(costs[arc_ids] + error[arc_ids], 1e-3),
                        (arcs.tail[arc_ids], arcs.head[arc_ids]),
                    ),
                    shape=(size, size),
                )
            from_origin, predecessors = dijkstra(
                seen, directed=True, indices=network.sources[zones], return_predecessors=True
            )
            to_sinks = from_origin[:, sinks]
            minutes = crossed = driven = None
            if skims:
                real = to_sinks
                hidden = penalised
                if error is not None:
                    hidden = error if penalised is None else penalised + error
                if hidden is not None:
                    real = to_sinks - path_sums(predecessors, hidden)
                minutes = real / 60.0
            if counting:
                crossed = path_sums(predecessors, arcs.cordon)
            if distances:
                driven = np.where(
                    np.isfinite(to_sinks), path_sums(predecessors, lengths) / 1000.0, np.inf
                )
            reach = np.isfinite(to_sinks)
            trips = np.where(reach, demand[zones], 0.0)
            missing = float(demand[zones][~reach].sum())
            spent = float((trips * np.where(reach, to_sinks, 0.0)).sum())
            loads = np.zeros((zones.size, size))
            loads[:, sinks] = trips
            child, parent, carried = _tree_loads(predecessors, loads)
            position = np.searchsorted(sorted_keys, parent * size + child)
            part = np.bincount(
                arc_ids[key_order[position]], weights=carried, minlength=arcs.tail.size
            )
            wrong = float((part * error).sum()) if error is not None else 0.0
            return part, spent, float(trips.sum()), missing, wrong, minutes, crossed, driven

        batches = [
            np.arange(start, min(start + origins_together, network.zone_count))
            for start in range(0, network.zone_count, origins_together)
        ]
        arc_flows = np.zeros(arcs.tail.size)
        cost = served = blocked = misjudged = 0.0
        parts = [], [], []
        for part, spent, made, missing, wrong, *tables in spread(load, batches, self.workers):
            arc_flows += part
            cost += spent
            served += made
            blocked += missing
            misjudged += wrong
            for kept, table in zip(parts, tables, strict=True):
                if table is not None:
                    kept.append(table)
        skim, crossings, distance = (np.vstack(kept) if kept else None for kept in parts)
        flows = self._link_flows(network, arc_flows)
        return self._Loaded(
            flows=flows,
            arc_flows=arc_flows,
            cost=cost,
            served=served,
            blocked=blocked,
            misjudged=misjudged,
            skims=skim,
            crossings=crossings,
            distances=distance,
        )

    def _misjudgement(self, network: _Network, group: int) -> np.ndarray:
        """Seconds by which a group of drivers misjudges each routing arc.

        Drivers do not all know the fastest route, nor agree on it. Each street
        looks longer or shorter by a random error whose variance is in
        proportion to its time (Nielsen, European Transport Forum, 1997), drawn
        from a gamma distribution so that no time goes negative. The draw
        belongs to the group and stays the same in every round and with every
        plan, so the flows still have one equilibrium, found by the same method.
        """
        spread = self.settings.route_perception_variance_s
        links, arcs = network.links, network.arcs
        chance = np.random.default_rng([self.settings.route_perception_seed, group])
        error = chance.gamma(links.free_time / spread, spread) - links.free_time
        return np.where(arcs.link >= 0, error[np.maximum(arcs.link, 0)], 0.0)

    @staticmethod
    def _link_flows(network: _Network, arc_flows: np.ndarray) -> np.ndarray:
        arcs = network.arcs
        into = arcs.link >= 0
        return np.bincount(
            arcs.link[into], weights=arc_flows[into], minlength=network.links.tail.size
        )

    def _bpr(self, links: _Links, flows: np.ndarray) -> np.ndarray:
        ratio = flows / links.capacity
        return links.free_time * (1.0 + self._alpha * ratio**self.settings.bpr_beta)

    def _equilibrium(
        self,
        network: _Network,
        plan: bool,
        demand: np.ndarray,
        start: _State | None,
        max_iterations: int | None = None,
        skims: bool = False,
        charge: bool = False,
        min_iterations: int = 0,
    ) -> _Assignment:
        """User equilibrium by bi-conjugate Frank-Wolfe with an exact line search.

        Plain Frank-Wolfe zigzags near the solution. Each target here mixes the
        new shortest-path loading with the last two targets, weighted so that
        the step does not undo the previous ones (Mitradjieva and Lindberg,
        Transportation Science 47(2), 2013).
        """
        settings = self.settings
        links = network.links
        arcs = network.arcs
        constant = arcs.delay + self._steering(network, plan, charge)
        if start is None:
            loaded = self._all_or_nothing(
                network, plan, links.free_time, demand, charge=charge, misjudge=True
            )
            flows, arc_flows, misjudged = loaded.flows, loaded.arc_flows, loaded.misjudged
        else:
            enabled = arcs.enabled_plan if plan else arcs.enabled_base
            arc_flows = np.where(enabled, start[1], 0.0)
            flows, misjudged = self._link_flows(network, arc_flows), start[2]
        gap = float("inf")
        iterations = 0
        served = blocked = 0.0
        limit = max_iterations or settings.max_iterations
        # The last two targets, newest first, as (link flows, arc flows).
        past: list[_State] = []
        step = 0.0
        for iteration in range(1, limit + 1):
            iterations = iteration
            times = self._bpr(links, flows)
            loaded = self._all_or_nothing(
                network, plan, times, demand, charge=charge, misjudge=True
            )
            served, blocked = loaded.served, loaded.blocked
            total = float((flows * times).sum() + (arc_flows * constant).sum()) + misjudged
            gap = max(0.0, (total - loaded.cost) / total) if total > 0 else 0.0
            if gap <= settings.convergence_gap and iteration > min_iterations:
                break
            shares = self._conjugate_shares(links, flows, loaded.flows, past, step)
            target = tuple(
                shares[0] * new
                + sum(share * old[i] for share, old in zip(shares[1:], past, strict=True))
                for i, new in enumerate((loaded.flows, loaded.arc_flows, loaded.misjudged))
            )
            direction, arc_direction = target[0] - flows, target[1] - arc_flows
            fixed = float((arc_direction * constant).sum()) + target[2] - misjudged
            slope = float((direction * times).sum()) + fixed
            if past and slope >= 0:  # not downhill: start again from plain Frank-Wolfe
                target = (loaded.flows, loaded.arc_flows, loaded.misjudged)
                direction, arc_direction = target[0] - flows, target[1] - arc_flows
                fixed = float((arc_direction * constant).sum()) + target[2] - misjudged
                past = []
            step = self._line_search(links, flows, direction, fixed)
            flows = flows + step * direction
            arc_flows = arc_flows + step * arc_direction
            misjudged += step * (target[2] - misjudged)
            past = [] if step > 0.99 else [target, *past[:1]]
        times = self._bpr(links, flows)
        skim = crossing = None
        if skims:
            final = self._all_or_nothing(
                network, plan, times, demand, skims=True, charge=charge, misjudge=True
            )
            skim, crossing = final.skims, final.crossings
        return _Assignment(
            flows=flows,
            arc_flows=arc_flows,
            times=times,
            served=served,
            blocked=blocked,
            gap=gap,
            iterations=iterations,
            misjudged=misjudged,
            skims=skim,
            crossings=crossing,
        )

    def _conjugate_shares(
        self,
        links: _Links,
        flows: np.ndarray,
        new: np.ndarray,
        past: list[_State],
        step: float,
    ) -> list[float]:
        """Weights of the new loading and of the past targets in the next target."""
        if not past:
            return [1.0]
        beta = self.settings.bpr_beta
        # Slope of each street's travel time at its present flow.
        slope = links.free_time * self._alpha * beta / links.capacity
        slope = slope * (flows / links.capacity) ** (beta - 1.0)
        towards = (new - flows) * slope
        last = past[0][0] - flows
        size = float((last * last * slope).sum())
        nu = -float((last * towards).sum()) / size if size > 0 else 0.0
        if len(past) == 1:
            nu = max(0.0, nu)
            return [1.0 / (1.0 + nu), nu / (1.0 + nu)]
        older = step * past[0][0] + (1.0 - step) * past[1][0] - flows
        size = float((older * (past[1][0] - past[0][0]) * slope).sum())
        mu = max(0.0, -float((older * towards).sum()) / size) if size else 0.0
        nu = max(0.0, nu + mu * step / (1.0 - step))
        whole = 1.0 + mu + nu
        return [1.0 / whole, nu / whole, mu / whole]

    def _line_search(
        self, links: _Links, flows: np.ndarray, direction: np.ndarray, fixed_slope: float
    ) -> float:
        low, high = 0.0, 1.0
        if float((direction * self._bpr(links, flows + direction)).sum()) + fixed_slope <= 0:
            return 1.0
        for _ in range(24):
            middle = (low + high) / 2
            slope = float((direction * self._bpr(links, flows + middle * direction)).sum())
            if slope + fixed_slope > 0:
                high = middle
            else:
                low = middle
        return (low + high) / 2

    def _real_cost(self, network: _Network, plan: bool, assignment: _Assignment) -> float:
        """Vehicle-seconds on links and at junctions; gate penalties are not real time."""
        return float(
            (assignment.flows * assignment.times).sum()
            + (assignment.arc_flows * network.arcs.delay).sum()
        )

    # ----------------------------------------------------------------- results

    def _level_result(
        self,
        level: float,
        trips: float,
        assignment: _Assignment,
        network: _Network,
    ) -> SimulationLevelResult:
        links = network.links
        flows, _times = assignment.flows, assignment.times
        vehicle_seconds = self._real_cost(network, False, assignment)
        vehicle_km = float((flows * links.length_m).sum() / 1000.0)
        vehicle_hours = vehicle_seconds / 3600.0
        ratio = flows / links.capacity
        mean_seconds = vehicle_seconds / assignment.served if assignment.served > 0 else 0.0
        return SimulationLevelResult(
            demand_multiplier=level,
            trips=trips,
            served_trips=assignment.served,
            blocked_trips=assignment.blocked,
            vehicle_km=vehicle_km,
            vehicle_hours=vehicle_hours,
            mean_trip_minutes=mean_seconds / 60.0,
            mean_speed_kph=vehicle_km / vehicle_hours if vehicle_hours > 0 else 0.0,
            travel_time_index=0.0,
            congested_km=float(
                links.length_m[ratio > self.settings.congested_volume_capacity_ratio].sum() / 1000
            ),
            over_capacity_km=float(links.length_m[ratio > 1.0].sum() / 1000),
            relative_gap=assignment.gap if math.isfinite(assignment.gap) else 1.0,
            iterations=assignment.iterations,
        )

    def _capacity_multiplier(
        self, results: list[SimulationLevelResult]
    ) -> tuple[float | None, bool]:
        threshold = self.settings.breakdown_travel_time_index
        previous: SimulationLevelResult | None = None
        for item in results:
            if item.travel_time_index >= threshold:
                if previous is None:
                    return item.demand_multiplier, True
                span = item.travel_time_index - previous.travel_time_index
                share = (threshold - previous.travel_time_index) / span if span > 0 else 0.0
                return (
                    previous.demand_multiplier
                    + share * (item.demand_multiplier - previous.demand_multiplier),
                    True,
                )
            previous = item
        return None, False

    def _environment(
        self,
        network: _Network,
        baseline: _Assignment,
        planned: _Assignment,
        elastic: _Assignment | None,
        boundary_ids: set[int],
        charged: Mapping[str, _Assignment] | None = None,
    ) -> EnvironmentSummary | None:
        """Air and noise over every street that carries traffic in any state."""
        if len(self.stations) < 3 or self.residents is None:
            return None
        from app.services.impact.environment import SCENARIOS, EnvironmentModel

        self._report("Modelling air and noise", 0.97)
        every = self.settings.model_copy(update={"max_map_links": 200_000, "min_map_volume_vph": 0})
        links = self._map_links(
            network, baseline, planned, elastic, boundary_ids, every, charged=charged
        )
        scenarios = SCENARIOS + (tuple(charged) if charged else ())
        try:
            outcome = EnvironmentModel(links, self.stations, self.residents).run(scenarios)
        except ValueError as error:
            logger.warning("Air and noise model skipped: %s", error)
            return None
        return EnvironmentSummary(
            background_no2=outcome.background_no2,
            near_coefficient=outcome.near_coefficient,
            urban_coefficient=outcome.urban_coefficient,
            r_squared=outcome.r_squared,
            rmse=outcome.rmse,
            leave_one_out_rmse=outcome.leave_one_out_rmse,
            residents=outcome.residents,
            scenarios={
                name: EnvironmentScenario(**vars(scenario))
                for name, scenario in outcome.scenarios.items()
            },
            stations=[EnvironmentStationFit(**vars(station)) for station in outcome.stations],
            no2_better_residents=outcome.no2_better_residents,
            no2_worse_residents=outcome.no2_worse_residents,
            noise_better_residents=outcome.noise_better_residents,
            noise_worse_residents=outcome.noise_worse_residents,
            limitations=outcome.limitations,
        )

    def _map_links(
        self,
        network: _Network,
        baseline: _Assignment,
        planned: _Assignment,
        elastic: _Assignment | None,
        boundary_ids: set[int],
        settings: CapacitySimulationSettings | None = None,
        charged: Mapping[str, _Assignment] | None = None,
    ) -> list[SimulatedLink]:
        settings = settings or self.settings
        charged = charged or {}
        with_charge = charged.get("charge")
        plan_charge = charged.get("plan_with_charge")
        if settings.max_map_links == 0:
            return []
        links = network.links
        grouped: dict[tuple[int, int], list[int]] = {}
        for link in range(links.tail.size):
            if not links.enabled_base[link] and not links.enabled_plan[link]:
                continue
            tail, head = int(links.tail[link]), int(links.head[link])
            grouped.setdefault((min(tail, head), max(tail, head)), []).append(link)

        def speed(members: list[int], times: np.ndarray, flows: np.ndarray) -> float:
            # Flow-weighted over directions; an unused section shows its free speed.
            weights = flows[members] + 1e-6
            seconds = float(np.average(times[members], weights=weights))
            return float(links.length_m[members[0]] / max(seconds, 1e-3) * 3.6)

        rows: list[tuple[float, SimulatedLink]] = []
        for (first, second), members in grouped.items():
            base_volume = float(baseline.flows[members].sum())
            plan_volume = float(planned.flows[members].sum())
            elastic_volume = float(elastic.flows[members].sum()) if elastic is not None else None
            charge_volume = (
                float(with_charge.flows[members].sum()) if with_charge is not None else None
            )
            plan_charge_volume = (
                float(plan_charge.flows[members].sum()) if plan_charge is not None else None
            )
            closed = all(
                links.enabled_base[link] and not links.enabled_plan[link] for link in members
            )
            gated = any(links.gated[link] for link in members)
            if (
                max(
                    base_volume,
                    plan_volume,
                    elastic_volume or 0.0,
                    charge_volume or 0.0,
                    plan_charge_volume or 0.0,
                )
                < settings.min_map_volume_vph
                and not closed
                and not gated
            ):
                continue
            capacities = links.capacity[members]
            data = links.data[members[0]]
            rows.append(
                (
                    max(base_volume, plan_volume, abs(plan_volume - base_volume)),
                    SimulatedLink(
                        coordinates=self._coordinates(network, data, first, second),
                        osm_id=_osm_id(data),
                        name=(str(_first(data.get("name"))) if data.get("name") else None),
                        highway=_highway(data),
                        baseline_vph=round(base_volume, 1),
                        planned_vph=round(plan_volume, 1),
                        planned_elastic_vph=(
                            round(elastic_volume, 1) if elastic_volume is not None else None
                        ),
                        capacity_vph=float(capacities.max()),
                        baseline_vc=round(float((baseline.flows[members] / capacities).max()), 3),
                        planned_vc=round(float((planned.flows[members] / capacities).max()), 3),
                        closed_in_plan=closed,
                        gated_in_plan=gated,
                        is_boundary_road=_osm_id(data) in boundary_ids,
                        lanes=_lanes(data),
                        length_m=round(float(links.length_m[members[0]]), 1),
                        free_speed_kph=round(
                            float(links.length_m[members[0]] / links.free_time[members[0]] * 3.6),
                            1,
                        ),
                        baseline_speed_kph=round(speed(members, baseline.times, baseline.flows), 1),
                        planned_speed_kph=round(speed(members, planned.times, planned.flows), 1),
                        planned_elastic_speed_kph=(
                            round(speed(members, elastic.times, elastic.flows), 1)
                            if elastic is not None
                            else None
                        ),
                        charged_vph=(
                            round(charge_volume, 1) if charge_volume is not None else None
                        ),
                        charged_speed_kph=(
                            round(speed(members, with_charge.times, with_charge.flows), 1)
                            if with_charge is not None
                            else None
                        ),
                        planned_charged_vph=(
                            round(plan_charge_volume, 1) if plan_charge_volume is not None else None
                        ),
                        planned_charged_speed_kph=(
                            round(speed(members, plan_charge.times, plan_charge.flows), 1)
                            if plan_charge is not None
                            else None
                        ),
                        inside_cordon=bool(
                            network.link_inside is not None and network.link_inside[members].all()
                        ),
                    ),
                )
            )
        rows.sort(key=lambda item: item[0], reverse=True)
        return [link for _score, link in rows[: settings.max_map_links]]

    @staticmethod
    def _coordinates(
        network: _Network, data: Mapping[str, Any], first: int, second: int
    ) -> list[list[float]]:
        geometry = data.get("geometry")
        if geometry is not None and hasattr(geometry, "coords"):
            return [[round(x, 6), round(y, 6)] for x, y in geometry.coords]
        return [
            [round(float(network.lon[first]), 6), round(float(network.lat[first]), 6)],
            [round(float(network.lon[second]), 6), round(float(network.lat[second]), 6)],
        ]

    def _limitations(
        self,
        calibrated: bool,
        baseline: SimulationScenarioSummary,
        planned: SimulationScenarioSummary,
    ) -> list[str]:
        settings = self.settings
        notes = [
            "Static peak-hour equilibrium with BPR link delays and fixed junction delays: "
            "queues spilling back between junctions are not modelled (export to SUMO for that).",
        ]
        if self.residents is None:
            notes.append(
                "Trips are generated from street length per zone; supply a population grid "
                "and a jobs layer to generate them from homes and jobs."
            )
        elif self._land_use_dropped > 0.01:
            notes.append(
                f"{self._land_use_dropped:.0%} of residents live too far from a drivable "
                "junction to be given a zone and generate no car trips."
            )
        if self._external_share > 0:
            notes.append(
                f"{self._external_share:.0%} of peak trips enter or leave through the area's "
                "main-road gateways; that share is an input, not a result."
            )
        if settings.demand_elasticity < 0:
            notes.append(
                "Trips between zones respond to the plan's change in their travel time with "
                f"an elasticity of {settings.demand_elasticity:g}; trips not made are counted "
                "as switching mode, time or destination, which is not modelled further."
            )
        else:
            notes.append(
                "Demand is the same with and without the plan; trips that would vanish or "
                "switch to walking, cycling or transit are not subtracted, so the plan's "
                "effect on car traffic is a worst case."
            )
        if settings.turn_model:
            notes.append(
                "Junction delays are typical values by control type (signals or priority), "
                "not timed signal plans; turn restrictions come only from the supplied data."
            )
        fitted = [item for item in self._counts if item.count.calibrate]
        if calibrated and fitted:
            notes.append(
                f"Trips, congestion and a constant delay on each of {len(fitted)} counted "
                "streets are fitted to their traffic counts and to a travel time index of "
                f"{settings.target_peak_travel_time_index:g}. Other streets are not checked, "
                "and trips inside one zone are left out, so traffic on a single residential "
                "street is not a forecast."
            )
        elif calibrated:
            notes.append(
                "Demand level 1.0 is calibrated so the average trip today takes "
                f"{settings.target_peak_travel_time_index:g}x as long as on empty streets; "
                "set traffic_counts or peak_hour_trips to anchor it to counted traffic."
            )
        if self._cut_off:
            notes.append(
                f"{self._cut_off:,} junctions have no car route in and out once the plan's "
                "closures are in place; trips start and end only at junctions both networks "
                "reach."
            )
        if not baseline.capacity_reached or not planned.capacity_reached:
            notes.append(
                "At least one network never reached the breakdown threshold in the tested "
                "range; its capacity is higher than the largest demand level."
            )
        if any(item.blocked_trips > 0 for item in planned.levels):
            notes.append("Some trips have no legal route in the planned network.")
        return notes

    def _report(self, message: str, share: float) -> None:
        if self._progress is not None:
            self._progress(message, share)


CELL_OFFSET = 1 << 20


def _reached(start: np.ndarray, tail: np.ndarray, head: np.ndarray) -> np.ndarray:
    """Junctions that some ``start`` junction leads to, itself included."""
    size = start.size
    firsts = np.nonzero(start)[0]
    steps = csr_matrix(
        (
            np.ones(tail.size + firsts.size),
            (np.concatenate([tail, np.full(firsts.size, size)]), np.concatenate([head, firsts])),
        ),
        shape=(size + 1,) * 2,
    )
    reached = np.zeros(size + 1, dtype=bool)
    reached[breadth_first_order(steps, size, return_predecessors=False)] = True
    return reached[:size]


def _entering(
    links: _Links, gateways: list[np.ndarray], capacity: np.ndarray, deep: np.ndarray
) -> np.ndarray:
    """Vehicles an hour that can reach ``deep`` through each gateway, all at once.

    A wide road counts for little when the streets behind it are narrow. Every
    gateway sends the same share of its road capacity until the roads behind it
    are full (maximum flow on the main roads); the others then go on.
    """
    main = links.enabled_base & links.is_main
    nodes = int(max(links.tail.max(), links.head.max())) + 1
    reached = deep[np.isin(deep, links.head[main])]
    if not reached.size:
        return capacity  # too small an area to have a middle
    source, target, first = nodes, nodes + 1, nodes + 2
    entries = np.concatenate(gateways)
    entry_of = np.repeat(np.arange(len(gateways)), [item.size for item in gateways])
    without_limit = np.full(entries.size + reached.size, 1_000_000)
    tail = np.concatenate(
        [links.tail[main], first + entry_of, reached, np.full(len(gateways), source)]
    )
    head = np.concatenate(
        [
            links.head[main],
            entries,
            np.full(reached.size, target),
            first + np.arange(len(gateways)),
        ]
    )
    roads = np.concatenate([links.capacity[main].astype(np.int64), without_limit])

    def fits(sent: np.ndarray) -> bool:
        limits = np.concatenate([roads, sent]).astype(np.int32)
        graph = csr_matrix((limits, (tail, head)), shape=(first + len(gateways),) * 2)
        return maximum_flow(graph, source, target).flow_value >= int(sent.sum())

    wanted = capacity.astype(np.int64)
    sent = np.zeros(wanted.size, dtype=np.int64)
    growing = np.ones(wanted.size, dtype=bool)
    while growing.any():
        low, high = 0.0, 1.0
        if fits(np.where(growing, wanted, sent)):
            low = 1.0
        while high - low > 0.01:
            middle = (low + high) / 2
            if fits(np.where(growing, (middle * wanted).astype(np.int64), sent)):
                low = middle
            else:
                high = middle
        sent = np.where(growing, (low * wanted).astype(np.int64), sent)
        if low == 1.0:
            break
        more = np.maximum((0.02 * wanted).astype(np.int64), 1)
        full = [
            index
            for index in np.nonzero(growing)[0]
            if not fits(sent + np.where(np.arange(sent.size) == index, more, 0))
        ]
        # Each step fills at least one road; stop if rounding hides which.
        if not full:
            break
        growing[full] = False
    return sent.astype(float)


def _cell_key(xs: np.ndarray, ys: np.ndarray, size: float) -> np.ndarray:
    """One integer per grid cell of ``size`` metres."""
    column = np.floor(np.asarray(xs) / size).astype(np.int64) + CELL_OFFSET
    row = np.floor(np.asarray(ys) / size).astype(np.int64) + CELL_OFFSET
    return (column << 32) | row


def _cell_position(keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return ((keys >> 32) - CELL_OFFSET).astype(float), ((keys & 0xFFFFFFFF) - CELL_OFFSET).astype(
        float
    )


def _change(before: float, after: float) -> float:
    return (after / before - 1.0) * 100.0 if before > 0 else 0.0


def _lookup(
    sorted_keys: np.ndarray,
    key_order: np.ndarray,
    arc_ids: np.ndarray,
    size: int,
    parent: np.ndarray,
    child: np.ndarray,
    values: np.ndarray,
) -> np.ndarray:
    position = np.searchsorted(sorted_keys, parent * size + child)
    position = np.minimum(position, sorted_keys.size - 1)
    return values[arc_ids[key_order[position]]]


def _depths(predecessors: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Flattened parent pointers and depth of every node in each shortest-path tree."""
    origins, size = predecessors.shape
    flat_parent = predecessors.astype(np.int64).ravel()
    valid = flat_parent >= 0
    offsets = np.repeat(np.arange(origins, dtype=np.int64) * size, size)
    parent = np.where(valid, flat_parent + offsets, -1)
    depth = valid.astype(np.int64)
    jump = parent.copy()
    while True:
        active = np.nonzero(jump >= 0)[0]
        if active.size == 0:
            break
        targets = jump[active]
        # Both right-hand sides read the arrays before this round's writes.
        depth[active] += depth[targets]
        jump[active] = jump[targets]
    return parent, depth


def _tree_path_sums(
    predecessors: np.ndarray,
    arc_value: Callable[[np.ndarray, np.ndarray], np.ndarray],
) -> np.ndarray:
    """Sum an arc value along each tree path from the origin to every node."""
    origins, size = predecessors.shape
    parent, depth = _depths(predecessors)
    total = np.zeros(origins * size)
    members = np.nonzero(parent >= 0)[0]
    if members.size == 0:
        return total.reshape(origins, size)
    by_depth = members[np.argsort(depth[members], kind="stable")]
    depths = depth[by_depth]
    for level in np.split(by_depth, np.flatnonzero(np.diff(depths)) + 1):
        values = arc_value(parent[level] % size, level % size)
        total[level] = total[parent[level]] + values
    return total.reshape(origins, size)


def _first_of_each(items: np.ndarray, stamp: np.ndarray) -> np.ndarray:
    """Drop repeated entries without sorting; ``stamp`` is scratch space."""
    order = np.arange(items.size)
    stamp[items] = order
    return items[stamp[items] == order]


def _tree_loads(
    predecessors: np.ndarray, loads: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Push node demand up shortest-path trees.

    ``predecessors`` and ``loads`` are (origins, nodes). Returns, for every tree
    edge that carries traffic, its child node, parent node and the trips that
    cross it. Only the branches that end in demand are visited: a first walk
    up from the loaded nodes counts each node's loaded branches, and a second
    passes a node's trips on once all its branches have arrived.
    """
    origins, size = predecessors.shape
    offsets = np.repeat(np.arange(origins, dtype=np.int64) * size, size)
    parent = predecessors.astype(np.int64).ravel()
    parent = np.where(parent >= 0, parent + offsets, -1)
    carried = loads.ravel().copy()
    branches = np.zeros(carried.size, dtype=np.int64)
    seen = np.zeros(carried.size, dtype=bool)
    stamp = np.zeros(carried.size, dtype=np.int64)

    frontier = np.nonzero((carried > 0) & (parent >= 0))[0]
    visited = [frontier]
    seen[frontier] = True
    while frontier.size:
        above = parent[frontier]
        np.add.at(branches, above, 1)
        frontier = _first_of_each(above[(parent[above] >= 0) & ~seen[above]], stamp)
        seen[frontier] = True
        visited.append(frontier)
    used = np.concatenate(visited)

    level = used[branches[used] == 0]
    while level.size:
        above = parent[level]
        np.add.at(carried, above, carried[level])
        np.subtract.at(branches, above, 1)
        level = _first_of_each(above[(parent[above] >= 0) & (branches[above] == 0)], stamp)
    return used % size, parent[used] % size, carried[used]
