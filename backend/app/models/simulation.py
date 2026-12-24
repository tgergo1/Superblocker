"""Request and result models for the citywide capacity simulator."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.schemas import CityPartition


class EntryChargeSettings(BaseModel):
    """A charge on cars driving into a zone (a cordon or area toll).

    Routes avoid the charge at ``value_of_time_per_hour``, so traffic through
    the zone can go round it. Trips that still cross the cordon respond with a
    constant elasticity on their generalised cost: trips scale with
    ``((cost + charge) / cost) ** price_elasticity`` for the share of cars
    that pay, where cost is the trip's time at the value of time plus its
    running cost per km. ``docs/research/congestion-charging.md`` derives the
    elasticity range from London, Stockholm, Gothenburg, Milan and New York.
    """

    name: str = Field(default="Inner-city entry charge", max_length=120)
    # Closed ring of [lon, lat] points; the zone is everything inside it.
    cordon: list[list[float]] = Field(min_length=4, max_length=20_000)
    # Charged once per trip that drives into the zone, in ``currency``.
    charge: float = Field(gt=0, le=1_000_000)
    currency: str = Field(default="HUF", max_length=8)
    # Share of cars entering that pay nothing (disabled badges, taxis,
    # deliveries with permits, exempt vehicles); they neither reroute nor respond.
    exempt_share: float = Field(default=0.2, ge=0, lt=1)
    # Residents of the zone do not pay for driving back in.
    residents_exempt: bool = True
    value_of_time_per_hour: float = Field(default=3_000.0, gt=0)
    running_cost_per_km: float = Field(default=60.0, ge=0)
    # Gateway trips continue outside the simulated area; their cost counts
    # this much more time and distance, so a charge is a smaller share of it.
    external_access_minutes: float = Field(default=20.0, ge=0, le=300)
    external_access_km: float = Field(default=15.0, ge=0, le=500)
    price_elasticity: float = Field(default=-0.7, ge=-5, lt=0)
    # Extra runs with the low and high ends of the elasticity range.
    elasticity_range: tuple[float, float] | None = (-0.5, -1.2)
    # Morning-peak share of a weekday's charged entries, and charging days a
    # year, to turn the peak hour into an annual revenue estimate.
    peak_hour_share_of_day: float = Field(default=0.12, gt=0, le=1)
    charging_days_per_year: int = Field(default=250, ge=1, le=366)
    # Main roads this close outside the cordon count as its ring road.
    ring_band_m: float = Field(default=400.0, ge=0, le=5_000)
    # Junctions this close to the cordon line count as outside it, so the
    # boundary road is free to drive along and a ring drawn a little off the
    # street does not charge at every other junction.
    boundary_tolerance_m: float = Field(default=60.0, ge=0, le=1_000)
    # Also charge every main-road bridge whose name matches one of these
    # patterns (case-insensitive substrings of the OSM name), in both
    # directions and wherever it is. A cordon whose ring and end bridges stay
    # free moves cross-river traffic onto them; charging the bridges closes
    # that bypass. For Budapest's Danube bridges use ["híd"].
    charged_bridge_names: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("cordon")
    @classmethod
    def _valid_ring(cls, ring: list[list[float]]) -> list[list[float]]:
        if any(len(point) < 2 for point in ring):
            raise ValueError("cordon points must be [lon, lat]")
        if ring[0][:2] != ring[-1][:2]:
            ring = [*ring, ring[0]]
        return ring


class TrafficCount(BaseModel):
    """Motor vehicles counted on one street, both directions together."""

    name: str = Field(min_length=1, max_length=200, description="Street name as in OpenStreetMap")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    vehicles_per_day: float = Field(gt=0)
    # Fit the model to this count; otherwise it only checks the result.
    calibrate: bool = True
    # A delay fitted by an earlier run, to repeat it without fitting again.
    delay_seconds: float = Field(default=0.0, ge=0, le=3_600)


class CapacitySimulationSettings(BaseModel):
    """Assumptions for the synthetic peak-hour demand and the assignment."""

    zone_size_m: float = Field(default=800.0, ge=150.0, le=5_000.0)
    # Fewer zones than the area needs make every zone larger than zone_size_m.
    max_zones: int = Field(default=1_000, ge=4, le=4_000)
    connectors_per_zone: int = Field(default=8, ge=1, le=30)
    # Peak-hour car trips at demand level 1.0. Left empty, the level is
    # calibrated so today's average trip takes ``target_peak_travel_time_index``
    # times its empty-street time, a typical European capital at peak.
    peak_hour_trips: float | None = Field(default=None, gt=0, le=10_000_000)
    target_peak_travel_time_index: float = Field(default=1.3, gt=1, le=5)
    # Street counts, for example a city's bridges. Where some are to be fitted,
    # they set the number of trips, the travel time index sets how strongly
    # traffic slows streets down, and a constant delay at each counted street
    # stands for what makes drivers avoid it and the map does not show.
    traffic_counts: list[TrafficCount] = Field(default_factory=list, max_length=500)
    peak_hour_share_of_day: float = Field(default=0.07, gt=0, le=1)
    fit_count_delays: bool = True
    calibration_rounds: int = Field(default=10, ge=2, le=40)
    # Gravity model: share of trips falls by exp(-decay * free-flow minutes).
    distance_decay_per_minute: float = Field(default=0.12, ge=0, le=2)
    demand_levels: list[float] = Field(
        default_factory=lambda: [0.5, 1.0, 1.5, 2.0, 3.0],
        min_length=1,
        max_length=12,
    )
    max_iterations: int = Field(default=6, ge=1, le=50)
    convergence_gap: float = Field(default=0.005, gt=0, le=1)
    # Variance of a driver's error about a street's time, per second of that
    # time: 10 makes the spread between routes of 15 minutes about 95 seconds.
    # Zero sends everyone along the fastest route.
    route_perception_variance_s: float = Field(default=0.0, ge=0, le=120)
    # Another number draws other errors, to see how much the result owes to chance.
    route_perception_seed: int = Field(default=2026, ge=0, le=2**31)
    # How a street slows down as it fills. The values are those that Transport
    # for London fitted to its own counts (Casey and others 2020). The usual
    # 0.15 and 4 describe American freeways, where traffic flows freely until
    # the road is nearly full.
    bpr_alpha: float = Field(default=1.0, ge=0, le=10)
    bpr_beta: float = Field(default=2.0, ge=1, le=10)
    # A street that ends at traffic lights passes this many cars an hour and lane
    # while the light is green. The crossing streets share the part of the cycle
    # that is not lost between phases. Where cars cross no other street, a
    # pedestrian phase takes its share.
    signal_saturation_flow_vph: float = Field(default=1_900.0, ge=500, le=2_500)
    signal_used_share: float = Field(default=0.9, gt=0, le=1)
    signal_pedestrian_share: float = Field(default=0.25, ge=0, lt=1)
    # The network is "full" when the average trip takes this many times as
    # long as on today's empty streets.
    breakdown_travel_time_index: float = Field(default=2.0, gt=1, le=10)
    congested_volume_capacity_ratio: float = Field(default=0.9, gt=0, le=5)
    max_map_links: int = Field(default=6_000, ge=0, le=200_000)
    min_map_volume_vph: float = Field(default=20.0, ge=0)
    # Junctions. Routes are found movement by movement, so OSM turn
    # restrictions apply, U-turns are only allowed at dead ends, and every
    # movement pays a fixed delay that depends on how the junction is
    # controlled: traffic signals (OSM highway=traffic_signals) or priority
    # (the lower road class gives way). The delays are typical averages for
    # urban junctions, not measured at each one.
    turn_model: bool = True
    signal_delay_straight_s: float = Field(default=15.0, ge=0, le=300)
    signal_delay_right_s: float = Field(default=12.0, ge=0, le=300)
    signal_delay_left_s: float = Field(default=25.0, ge=0, le=300)
    give_way_delay_s: float = Field(default=6.0, ge=0, le=300)
    give_way_left_extra_s: float = Field(default=6.0, ge=0, le=300)
    priority_left_delay_s: float = Field(default=3.0, ge=0, le=300)
    dead_end_u_turn_s: float = Field(default=20.0, ge=0, le=300)
    # Destination-only ("kivéve célforgalom") gates stay open to cars in the
    # plan, but a route through one costs this much extra, so through traffic
    # avoids them while trips to and from the streets behind still use them.
    # The penalty steers routes only; it is not counted in reported trip times.
    gate_penalty_s: float = Field(default=600.0, ge=0, le=7_200)
    # Share of peak car trips that start or end outside the simulated area and
    # enter or leave on its motorways, trunk and primary roads.
    external_trip_share: float = Field(default=0.15, ge=0, le=0.8)
    # The same as a number of vehicles in the peak hour, where the traffic over
    # the edge is known; it replaces the share when trips follow counts.
    external_peak_trips: float | None = Field(default=None, ge=0)
    gateway_band_m: float = Field(default=300.0, ge=50, le=5_000)
    # How car trips between two zones respond to the plan's change in their
    # travel time: trips scale with (time with plan / time today) ** elasticity.
    # 0 keeps demand fixed (the worst case for the plan).
    demand_elasticity: float = Field(default=-0.5, ge=-3, le=0)
    elastic_iterations: int = Field(default=4, ge=1, le=20)
    # Optional charge for driving into a zone, tested on today's network and
    # together with the plan; both runs let trips respond.
    entry_charge: EntryChargeSettings | None = None

    @model_validator(mode="after")
    def _breakdown_above_calibration(self) -> CapacitySimulationSettings:
        if self.breakdown_travel_time_index <= self.target_peak_travel_time_index:
            raise ValueError(
                "breakdown_travel_time_index must exceed target_peak_travel_time_index"
            )
        return self

    @field_validator("demand_levels")
    @classmethod
    def _sorted_positive_levels(cls, levels: list[float]) -> list[float]:
        cleaned = sorted({round(float(level), 4) for level in levels})
        if any(level <= 0 or level > 20 for level in cleaned):
            raise ValueError("demand levels must be between 0 and 20")
        if 1.0 not in cleaned:
            cleaned.append(1.0)
            cleaned.sort()
        return cleaned


class CapacitySimulationRequest(BaseModel):
    """A plan to test; the street network is reloaded or taken from the cache."""

    partition: CityPartition
    settings: CapacitySimulationSettings = Field(default_factory=CapacitySimulationSettings)


class TrafficCountFit(BaseModel):
    """Modelled peak-hour traffic beside the count on one street."""

    name: str
    calibrated: bool
    counted_vph: float
    # Before each counted street got its own constant delay.
    modelled_before_fit_vph: float | None = None
    modelled_vph: float
    planned_vph: float
    delay_seconds: float = 0.0


class SimulationLevelResult(BaseModel):
    """Equilibrium network performance at one demand level."""

    demand_multiplier: float
    trips: float = Field(ge=0)
    served_trips: float = Field(ge=0)
    blocked_trips: float = Field(ge=0)
    vehicle_km: float = Field(ge=0)
    vehicle_hours: float = Field(ge=0)
    mean_trip_minutes: float = Field(ge=0)
    mean_speed_kph: float = Field(ge=0)
    travel_time_index: float = Field(ge=0)
    congested_km: float = Field(ge=0)
    over_capacity_km: float = Field(ge=0)
    relative_gap: float = Field(ge=0)
    iterations: int = Field(ge=0)


class SimulationScenarioSummary(BaseModel):
    """One network state across every tested demand level."""

    name: Literal["without_superblocks", "with_superblocks"]
    levels: list[SimulationLevelResult]
    # Demand multiplier at which the travel-time index reaches the breakdown
    # threshold; ``None`` when it is never reached in the tested range.
    capacity_multiplier: float | None = None
    capacity_trips: float | None = None
    capacity_reached: bool = False
    drivable_km: float = Field(default=0.0, ge=0)


class SimulatedLink(BaseModel):
    """Both directions of one street section at demand level 1.0."""

    coordinates: list[list[float]]
    osm_id: int
    name: str | None = None
    highway: str
    baseline_vph: float = Field(ge=0)
    planned_vph: float = Field(ge=0)
    capacity_vph: float = Field(gt=0)
    baseline_vc: float = Field(ge=0)
    planned_vc: float = Field(ge=0)
    closed_in_plan: bool = False
    gated_in_plan: bool = False
    is_boundary_road: bool = False
    planned_elastic_vph: float | None = Field(default=None, ge=0)
    lanes: float = Field(default=1.0, gt=0)
    length_m: float = Field(default=0.0, ge=0)
    free_speed_kph: float = Field(default=0.0, ge=0)
    baseline_speed_kph: float = Field(default=0.0, ge=0)
    planned_speed_kph: float = Field(default=0.0, ge=0)
    planned_elastic_speed_kph: float | None = Field(default=None, ge=0)
    # With the entry charge (central elasticity), on today's network and with the plan.
    charged_vph: float | None = Field(default=None, ge=0)
    charged_speed_kph: float | None = Field(default=None, ge=0)
    planned_charged_vph: float | None = Field(default=None, ge=0)
    planned_charged_speed_kph: float | None = Field(default=None, ge=0)
    inside_cordon: bool = False


class EnvironmentScenario(BaseModel):
    """Exhaust, air and noise at residents' homes in one traffic state."""

    name: str
    vehicle_km: float
    nox_kg_per_hour: float
    population_weighted_no2: float
    residents_no2_over_40: float
    residents_no2_over_20: float
    residents_no2_over_10: float
    population_weighted_noise_db: float
    residents_noise_over_55: float
    residents_noise_over_65: float
    residents_noise_over_70: float


class EnvironmentStationFit(BaseModel):
    name: str
    lon: float
    lat: float
    measured: float
    modelled: float
    left_out: float


class EnvironmentSummary(BaseModel):
    """NO2 fitted to measuring stations and peak-hour noise, today and with the plan.

    Scenarios are ``today``, ``plan`` (same trips) and ``plan_with_response``,
    plus ``charge`` and ``plan_with_charge`` when an entry charge is tested.
    """

    background_no2: float
    near_coefficient: float
    urban_coefficient: float
    r_squared: float
    rmse: float
    leave_one_out_rmse: float
    residents: float
    scenarios: dict[str, EnvironmentScenario]
    stations: list[EnvironmentStationFit]
    no2_better_residents: dict[str, float] = Field(default_factory=dict)
    no2_worse_residents: dict[str, float] = Field(default_factory=dict)
    noise_better_residents: dict[str, float] = Field(default_factory=dict)
    noise_worse_residents: dict[str, float] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)


class ChargeScenarioResult(BaseModel):
    """One traffic state at today's demand once trips have responded."""

    name: str
    elasticity: float | None = None
    trips: float = Field(ge=0)
    # Against today's trips.
    trips_not_made_share: float = 0.0
    mean_trip_minutes: float = Field(ge=0)
    mean_trip_minutes_change_percent: float = 0.0
    vehicle_km: float = Field(ge=0)
    vehicle_km_change_percent: float = 0.0
    vehicle_hours: float = Field(ge=0)
    vehicle_hours_change_percent: float = 0.0
    # Cars driving into the zone in the peak hour, and the change against today.
    cordon_entries: float = Field(ge=0)
    cordon_entries_change_percent: float = 0.0
    inside_vehicle_km: float = Field(ge=0)
    inside_vehicle_km_change_percent: float = 0.0
    outside_vehicle_km: float = Field(ge=0)
    outside_vehicle_km_change_percent: float = 0.0
    # Main roads within ``ring_band_m`` outside the cordon: where diverted
    # through traffic goes.
    ring_vehicle_km: float = Field(ge=0)
    ring_vehicle_km_change_percent: float = 0.0
    # Main-road kilometres carrying 10% (and at least 50 vehicles an hour) more
    # than today, and residential street kilometres doing the same.
    main_road_km_busier: float = Field(default=0.0, ge=0)
    minor_street_km_busier: float = Field(default=0.0, ge=0)
    main_road_km_quieter: float = Field(default=0.0, ge=0)
    congested_km: float = Field(default=0.0, ge=0)
    charged_entries: float = Field(default=0.0, ge=0)
    revenue_per_peak_hour: float = Field(default=0.0, ge=0)
    revenue_per_year: float = Field(default=0.0, ge=0)


class EntryChargeSummary(BaseModel):
    """The entry charge alone, the plan alone and both, against today."""

    name: str
    charge: float
    currency: str
    area_km2: float = Field(ge=0)
    cordon_links: int = Field(ge=0)
    zones_inside: int = Field(ge=0)
    price_elasticity: float
    elasticity_range: tuple[float, float] | None = None
    value_of_time_per_hour: float
    exempt_share: float
    # Mean generalised cost of today's trips into the zone, and the charge as a share of it.
    mean_entering_trip_cost: float = Field(default=0.0, ge=0)
    # Keys: today, plan (trips respond), charge, plan_with_charge, and
    # charge_low/charge_high/plan_with_charge_low/plan_with_charge_high for the range.
    scenarios: dict[str, ChargeScenarioResult]
    limitations: list[str] = Field(default_factory=list)


class CapacitySimulationResult(BaseModel):
    """With and without superblocks: travel times, loads and network capacity."""

    method: str = "static_user_equilibrium_frank_wolfe"
    settings: CapacitySimulationSettings
    base_peak_hour_trips: float = Field(ge=0)
    demand_calibrated: bool
    zone_count: int = Field(ge=0)
    connector_count: int = Field(ge=0)
    node_count: int = Field(ge=0)
    link_count: int = Field(ge=0)
    links_closed_by_plan: int = Field(ge=0)
    junctions_cut_off_by_plan: int = Field(default=0, ge=0)
    baseline: SimulationScenarioSummary
    planned: SimulationScenarioSummary
    # Relative change of the planned network against the baseline at level 1.0.
    capacity_change_percent: float | None = None
    mean_trip_minutes_change_percent: float = 0.0
    vehicle_km_change_percent: float = 0.0
    vehicle_hours_change_percent: float = 0.0
    # The plan at today's demand once trips respond to the change in travel
    # time (``settings.demand_elasticity``); ``None`` when demand is fixed.
    planned_elastic: SimulationLevelResult | None = None
    trips_not_made_share: float | None = Field(default=None, ge=0, le=1)
    elastic_mean_trip_minutes_change_percent: float | None = None
    elastic_vehicle_km_change_percent: float | None = None
    demand_source: str = "street length"
    external_trip_share: float = Field(default=0.0, ge=0, le=1)
    gateway_count: int = Field(default=0, ge=0)
    turn_model: bool = False
    movements: int = Field(default=0, ge=0)
    turn_restrictions_applied: int = Field(default=0, ge=0)
    signalised_junctions: int = Field(default=0, ge=0)
    destination_gates: int = Field(default=0, ge=0)
    links: list[SimulatedLink] = Field(default_factory=list)
    # Air and noise from this run's traffic, when stations and residents are given.
    environment: EnvironmentSummary | None = None
    entry_charge: EntryChargeSummary | None = None
    # Congestion strength the run used, and how it compares with street counts.
    bpr_alpha: float = 0.15
    traffic_counts: list[TrafficCountFit] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    processing_time_seconds: float = Field(default=0.0, ge=0)
