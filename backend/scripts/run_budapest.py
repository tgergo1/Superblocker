"""Run the whole-Budapest plan and the impact model offline, for the paper.

Builds the drive graph from a cached Overpass response (the public Overpass
API is often unreachable from CI or containers), partitions the city with the
default settings, and runs the capacity simulator with any settings overrides.
Results are written as JSON so the paper's tables can be rebuilt.

    OVERPASS_CACHE=cache/db98d5be...json BOUNDARY_CACHE=cache/588cae8f...json \
    POPULATION_PATH=... JOBS_PATH=... python scripts/run_budapest.py plan --out runs/plan.pkl
    python scripts/run_budapest.py simulate --plan runs/plan.pkl --out runs/impact.json

``simulate`` fits the model to the published counts in ``budapest_counts.json``;
``--no-counts`` leaves them out, and ``--settings '{"signal_used_share": 0.8}'``
overrides any setting. ``--fitted impact.json`` repeats an earlier run, for example
on a new plan, without fitting again. More options:
``--scores-out scores.json`` writes per-superblock coverage scores from the run;
``--coverage 0.5 --scores scores.json`` keeps only the best-ranked half of the
superblocks (see app/services/optimization/coverage.py).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pickle
import queue
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _patch_overpass() -> None:
    import osmnx._overpass as overpass

    path = os.environ.get("OVERPASS_CACHE")
    if not path:
        return

    def cached(*_args, **_kwargs):
        with open(path, encoding="utf-8") as handle:
            yield json.load(handle)

    overpass._download_overpass_network = cached


def _boundary():
    from app.models.schemas import AdministrativeBoundary, BoundingBox

    path = os.environ["BOUNDARY_CACHE"]
    record = json.loads(Path(path).read_text(encoding="utf-8"))["data"][0]
    box = record["boundingbox"]
    bbox = BoundingBox(north=box["north"], south=box["south"], east=box["east"], west=box["west"])
    return bbox, AdministrativeBoundary.model_validate(record["boundary"])


def plan(args) -> None:
    _patch_overpass()
    from app.api.routes.analysis import _evidence_context, run_partition_sync
    from app.models.schemas import FilterDesignSettings, PartitionRequest, ShortcutSettings

    bbox, boundary = _boundary()
    filter_settings = FilterDesignSettings()
    request = PartitionRequest(
        bbox=bbox,
        boundary=boundary,
        filter_design_settings=filter_settings,
        planning_mode=args.mode,
        shortcut_settings=ShortcutSettings(
            main_road_delay_factor=args.main_road_delay,
            use_timetable_delays=not args.no_timetable,
            count_junction_delays=not args.no_junctions,
            search_rounds=args.rounds,
        ),
    )
    started = time.time()
    result = run_partition_sync(
        bbox,
        boundary,
        request.target_size_hectares,
        request.min_area_hectares,
        request.max_area_hectares,
        request.num_sectors,
        True,
        {road_type.value for road_type in request.arterial_road_types},
        [],
        [],
        None,
        False,
        _evidence_context(request),
        [],
        [],
        [],
        [],
        None,
        request.assignment_settings,
        [],
        queue.Queue(maxsize=10),
        traffic_impact_settings=request.traffic_impact_settings,
        fetch_context=True,
        filter_design_settings=filter_settings,
        public_space_settings=request.public_space_settings,
        school_street_settings=request.school_street_settings,
        planning_mode=request.planning_mode,
        shortcut_settings=request.shortcut_settings,
        workers=args.workers,
    )
    partition = result["partition"]
    with open(args.out, "wb") as handle:
        pickle.dump({"partition": partition, "graph": result["graph"]}, handle)
    print(json.dumps(_plan_summary(partition, time.time() - started), indent=1))


def _plan_summary(partition, seconds: float) -> dict:
    from collections import Counter

    kinds: Counter = Counter()
    for superblock in partition.superblocks:
        for modification in superblock.modifications:
            kinds[str(getattr(modification, "modification_type", "?"))] += 1
    return {
        "superblocks": partition.total_superblocks,
        "valid": sum(1 for s in partition.superblocks if getattr(s, "is_valid", True)),
        "modifications": dict(kinds),
        "seconds": round(seconds, 1),
    }


def _count_settings() -> dict:
    """Settings that fit the model to Budapest's published traffic figures."""
    record = json.loads(Path(__file__).with_name("budapest_counts.json").read_text("utf-8"))
    peak_share = record["assumptions"]["peak_hour_share_of_day"]
    boundary = record["people_by_car_over_the_boundary_per_day"]
    checks = [
        {key: count[key] for key in ("name", "lat", "lon", "vehicles_per_day")}
        | {"calibrate": False}
        for count in record["checks"]
    ]
    return {
        "traffic_counts": record["bridges"] + checks,
        "peak_hour_share_of_day": peak_share,
        "external_peak_trips": boundary / record["assumptions"]["people_per_car"] * peak_share,
        "target_peak_travel_time_index": record["travel_time_index"],
        "breakdown_travel_time_index": 2 * record["travel_time_index"],
        "demand_levels": [1.0],
        "zone_size_m": 400,
        "max_zones": 4_000,
        # Drivers misjudge a 10-minute route by about 13%.
        "route_perception_variance_s": 10,
        "max_iterations": 50,
        "calibration_rounds": 16,
        "max_map_links": 200_000,
        "min_map_volume_vph": 0,
    }


def _fitted_settings(impact: dict) -> dict:
    """Settings that repeat an earlier run with the values it was fitted to."""
    delays = {item["name"]: item["delay_seconds"] for item in impact["traffic_counts"]}
    return impact["settings"] | {
        "traffic_counts": [
            count | {"calibrate": False, "delay_seconds": delays.get(count["name"], 0.0)}
            for count in impact["settings"]["traffic_counts"]
        ],
        "peak_hour_trips": impact["base_peak_hour_trips"],
        "bpr_alpha": impact["bpr_alpha"],
        "external_trip_share": impact["external_trip_share"],
        "external_peak_trips": None,
    }


def simulate(args) -> None:
    from app.models.simulation import CapacitySimulationSettings
    from app.services.importers.open_data import (
        load_configured_air_quality_stations,
        load_configured_jobs,
        load_configured_turn_restrictions,
    )
    from app.services.importers.population import load_configured_population
    from app.services.simulation.capacity_simulator import CapacitySimulator

    with open(args.plan, "rb") as handle:
        stored = pickle.load(handle)
    partition, graph = stored["partition"], stored["graph"]
    fitted = json.loads(Path(args.fitted).read_text("utf-8")) if args.fitted else None
    if fitted:
        overrides = _fitted_settings(fitted)
    elif args.no_counts:
        overrides = {}
    else:
        overrides = _count_settings()
    overrides |= json.loads(args.settings or "{}")
    if overrides.get("entry_charge") and isinstance(overrides["entry_charge"].get("cordon"), str):
        ring = json.loads(Path(overrides["entry_charge"]["cordon"]).read_text(encoding="utf-8"))
        overrides["entry_charge"]["cordon"] = (
            ring.get("coordinates", ring) if isinstance(ring, dict) else ring
        )
        if overrides["entry_charge"]["cordon"] and isinstance(
            overrides["entry_charge"]["cordon"][0][0], list
        ):
            overrides["entry_charge"]["cordon"] = overrides["entry_charge"]["cordon"][0]
    settings = CapacitySimulationSettings(**overrides)
    residents = load_configured_population(partition.bbox)
    if args.coverage is not None and args.coverage < 1.0:
        from app.services.optimization.coverage import select_coverage

        scores = json.loads(Path(args.scores).read_text())
        partition = select_coverage(partition, scores, args.coverage)
    started = time.time()
    result = CapacitySimulator(
        graph,
        partition=partition,
        settings=settings,
        progress=lambda message, share: print(f"{share:5.0%} {message}", flush=True),
        residents=residents,
        jobs=load_configured_jobs(partition.bbox),
        turn_restrictions=load_configured_turn_restrictions(graph),
        stations=load_configured_air_quality_stations(),
        workers=args.workers,
    ).run()
    payload = result.model_dump(mode="json", exclude={"links"})
    if fitted:
        # The bridges stay marked as fitted: this run used their delays.
        payload["demand_calibrated"] = fitted["demand_calibrated"]
        for item, before in zip(payload["traffic_counts"], fitted["traffic_counts"], strict=True):
            item["calibrated"] = before["calibrated"]
            item["modelled_before_fit_vph"] = before["modelled_before_fit_vph"]
    payload["superblocks_simulated"] = len(partition.superblocks)
    payload["wall_seconds"] = round(time.time() - started, 1)
    payload["link_summary"] = _link_summary(result.links)
    Path(args.out).write_text(json.dumps(payload, indent=1))
    if args.scores_out:
        from app.services.optimization.coverage import superblock_scores

        links = [link.model_dump(mode="json") for link in result.links]
        Path(args.scores_out).write_text(json.dumps(superblock_scores(partition, links)))
    print("wrote", args.out)


def _link_summary(links) -> dict:
    """Totals the paper quotes: traffic on main roads and side streets, gate use, busier main roads.

    Main roads are taken by street class. ``is_boundary_road`` will not do: it marks the
    streets that enclose neighbourhoods, which leaves out motorways and trunk roads.
    """
    from app.services.simulation.capacity_simulator import MAIN_ROAD_TYPES

    out = {
        "main_vkm_today": 0.0,
        "main_vkm_plan": 0.0,
        "main_vkm_plan_response": 0.0,
        "side_vkm_today": 0.0,
        "side_vkm_plan": 0.0,
        "side_vkm_plan_response": 0.0,
        "gated_links": 0,
        "gated_vkm_plan": 0.0,
        "main_km_over_10pct": 0.0,
        "main_km_over_10pct_response": 0.0,
    }
    for link in links:
        km = link.length_m / 1000.0
        response = (
            link.planned_elastic_vph if link.planned_elastic_vph is not None else link.planned_vph
        )
        if link.highway in MAIN_ROAD_TYPES:
            out["main_vkm_today"] += link.baseline_vph * km
            out["main_vkm_plan"] += link.planned_vph * km
            out["main_vkm_plan_response"] += response * km
            if link.baseline_vph > 50 and link.planned_vph > 1.1 * link.baseline_vph:
                out["main_km_over_10pct"] += km
            if link.baseline_vph > 50 and response > 1.1 * link.baseline_vph:
                out["main_km_over_10pct_response"] += km
        else:
            out["side_vkm_today"] += link.baseline_vph * km
            out["side_vkm_plan"] += link.planned_vph * km
            out["side_vkm_plan_response"] += response * km
        if link.gated_in_plan:
            out["gated_links"] += 1
            out["gated_vkm_plan"] += link.planned_vph * km
    return {key: round(value, 1) for key, value in out.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--out", required=True)
    p.add_argument(
        "--mode",
        default="neighbourhoods",
        choices=["neighbourhoods", "superblocks", "circulation_sectors"],
    )
    p.add_argument(
        "--main-road-delay",
        type=float,
        default=1.5,
        help="how much slower than free flow main roads are when shortcuts are judged",
    )
    p.add_argument("--no-timetable", action="store_true", help="same delay on every main road")
    p.add_argument("--no-junctions", action="store_true", help="junctions and turns cost nothing")
    p.add_argument(
        "--rounds", type=int, default=40, help="rounds of the search for fewest closures"
    )
    p.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    s = sub.add_parser("simulate")
    s.add_argument("--plan", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--settings")
    s.add_argument("--no-counts", action="store_true", help="do not fit to traffic counts")
    s.add_argument("--fitted", help="an earlier run's --out: use its fitted values as they are")
    s.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    s.add_argument("--coverage", type=float)
    s.add_argument("--scores", help="superblock scores from a full run's --scores-out")
    s.add_argument("--scores-out", help="write per-superblock coverage scores here")
    args = parser.parse_args()
    {"plan": plan, "simulate": simulate}[args.command](args)


if __name__ == "__main__":
    asyncio.set_event_loop(asyncio.new_event_loop())
    main()
