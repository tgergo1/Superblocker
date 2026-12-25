"""Compare the traffic model's queues on main roads with BKK's timetable.

    python scripts/check_queues.py runs/plan.pkl runs/impact.json

The timetable was not used to fit the traffic model, so it tests where the model
puts its congestion. Solves today's peak hour once with the fitted values saved in
``impact.json`` and compares the seconds lost per kilometre with those that buses
are given (``app/services/importers/timetable_delay.py``). Both are averaged over
1 km around each street, because a timetable cannot be read more finely.
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from scipy.stats import spearmanr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.simulation import CapacitySimulationSettings
from app.services.importers.open_data import load_configured_jobs, load_configured_turn_restrictions
from app.services.importers.population import load_configured_population
from app.services.importers.timetable_delay import load_configured_peak_delays
from app.services.simulation.capacity_simulator import CapacitySimulator

RADIUS_M = 1_000.0


def _base_year(plan: dict, impact: dict, workers: int):
    """Network, flows and times of today's peak hour, with the fitted values."""
    graph, partition = plan["graph"], plan["partition"]
    model = CapacitySimulator(
        graph,
        partition=partition,
        modifications=[],
        settings=CapacitySimulationSettings(**impact["settings"]),
        residents=load_configured_population(partition.bbox),
        jobs=load_configured_jobs(partition.bbox),
        turn_restrictions=load_configured_turn_restrictions(graph),
        workers=workers,
    )
    network = model._build_network()
    one_each = np.ones((network.zone_count,) * 2)
    minutes = model._all_or_nothing(
        network, False, network.links.free_time, one_each, skims=True
    ).skims
    model._external_share = impact["external_trip_share"]
    model._alpha = impact["bpr_alpha"]
    network.demand = model._gravity_shares(minutes)
    model._counts = model._counted_streets(network)
    # A run with ``--fitted`` no longer fits its counts, but keeps their delays.
    delays = {
        item["name"]: item["delay_seconds"]
        for item in impact["traffic_counts"]
        if item["calibrated"]
    }
    fitted = [item for item in model._counts if item.count.name in delays]
    for item in fitted:
        item.delay_s = delays[item.count.name]
    model._apply_count_delays(network, fitted, network.arcs.delay.copy())
    trips = impact["base_peak_hour_trips"]
    return network, model._equilibrium(network, False, network.demand * trips, None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("impact")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with open(args.plan, "rb") as handle:
        plan = pickle.load(handle)
    impact = json.loads(Path(args.impact).read_text(encoding="utf-8"))
    timetable = load_configured_peak_delays(plan["graph"])
    network, today = _base_year(plan, impact, args.workers)

    links = network.links
    nodes = np.asarray(network.node_ids)
    streets = list(zip(nodes[links.tail].tolist(), nodes[links.head].tolist(), strict=True))
    known = np.array([street in timetable.seconds_per_km for street in streets])
    known &= links.is_main & links.enabled_base & (links.length_m > 0)
    seen = np.nonzero(known)[0]
    length = links.length_m[seen]
    modelled = (today.times - links.free_time)[seen] / length * 1000.0
    scheduled = np.array([timetable.seconds_per_km[streets[index]] for index in seen])

    x = network.lon * 111_320.0 * np.cos(np.radians(network.lat.mean()))
    places = np.column_stack([x, network.lat * 110_540.0])
    middle = (places[links.tail] + places[links.head])[seen] / 2
    near = cKDTree(middle).query_ball_point(middle, RADIUS_M)
    around = [
        np.array([np.average(values[group], weights=length[group]) for group in near])
        for values in (modelled, scheduled)
    ]
    print(f"{length.sum() / 1000:.0f} km of main road with a timetable")
    for name, values in (("model", modelled), ("timetable", scheduled)):
        print(f"{name}: {np.average(values, weights=length):.1f} s/km lost on average")
    print(f"rank correlation street by street: {spearmanr(modelled, scheduled)[0]:.2f}")
    print(f"rank correlation over 1 km around each street: {spearmanr(*around)[0]:.2f}")
    lost = np.where(links.enabled_base, (today.times - links.free_time) * today.flows, 0.0)
    worst = np.sort(lost)[::-1]
    print(f"share of all queueing on the 20 worst streets: {worst[:20].sum() / worst.sum():.0%}")


if __name__ == "__main__":
    main()
