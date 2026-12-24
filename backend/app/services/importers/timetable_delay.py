"""Peak delay on each main road, read from the bus timetable.

Shortcuts appear where the main road is slow, so one citywide delay factor
misplaces them. Measured speeds are rarely open, but nearly every city
publishes a timetable, and planners give a bus more minutes where traffic holds
it up. The delay of a street here is the running time scheduled in the morning
peak less the time scheduled late in the evening, per kilometre, on the buses
and trolleybuses that use it.

What this can and cannot see:

- Timetables are written in whole minutes, and most feeds interpolate between
  timing points (Kalika and Kalika, Findings, 2026). So the times are compared
  over a window of about 3 km around each point, never stop to stop.
- A bus lane hides part of the queue that cars wait in, and fuller buses stand
  longer at stops. The first makes the delay too low, the second too high.
- Trams are left out: most run on their own tracks.
"""

from __future__ import annotations

import logging
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from app.core.config import get_settings
from app.services.network.junction_delay import ROAD_RANK

logger = logging.getLogger(__name__)

type DirectedStreet = tuple[int, int]

STREET_MODES = {"3", "11"}  # bus, trolleybus
PEAK_HOURS = (6.75, 8.75)
# Late evening and before the first rush, when streets are close to empty.
QUIET_HOURS = ((21.5, 30.0), (0.0, 4.9))
WINDOW_M = 1_500.0
MIN_SHAPE_M = 1_500.0
STEP_M = 20.0
MATCH_M = 18.0
# A bus on a parallel or crossing street is not on this one.
MIN_ALIGNMENT = 0.85
METRES_PER_DEGREE_LAT = 110_540.0
METRES_PER_DEGREE_LON = 111_320.0


@dataclass(frozen=True)
class PeakDelays:
    """Extra peak seconds per kilometre for streets with a bus, and their average."""

    seconds_per_km: dict[DirectedStreet, float] = field(default_factory=dict)
    # Length-weighted over the main streets with a timetable.
    average_seconds_per_km: float = 0.0
    covered_share: float = 0.0

    def seconds(self, u: int, v: int, length_m: float) -> float:
        """Peak delay on one street; streets without a bus get the average."""
        per_km = self.seconds_per_km.get((u, v), self.average_seconds_per_km)
        return per_km * length_m / 1000.0


def _table(archive: zipfile.ZipFile, name: str, columns: list[str]) -> pd.DataFrame:
    with archive.open(name) as handle:
        return pd.read_csv(
            handle, usecols=lambda column: column in columns, dtype=str, encoding="utf-8-sig"
        )


def _seconds(times: pd.Series) -> pd.Series:
    parts = times.str.strip().str.split(":", expand=True).astype(float)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def _weekday_services(archive: zipfile.ZipFile) -> set[str]:
    """Services that run on any Monday to Friday."""
    names = set(archive.namelist())
    services: set[str] = set()
    if "calendar.txt" in names:
        days = ["monday", "tuesday", "wednesday", "thursday", "friday"]
        table = _table(archive, "calendar.txt", ["service_id", *days])
        services |= set(table.loc[(table[days] == "1").any(axis=1), "service_id"])
    if "calendar_dates.txt" in names:
        table = _table(archive, "calendar_dates.txt", ["service_id", "date", "exception_type"])
        table = table[table["exception_type"] == "1"]
        weekday = {
            day: datetime.strptime(day, "%Y%m%d").weekday() < 5 for day in table["date"].unique()
        }
        services |= set(table.loc[table["date"].map(weekday).astype(bool), "service_id"])
    return services


def _profiles(archive: zipfile.ZipFile) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Minutes since the start of the trip at each stop, peak and quiet, per shape.

    Returns the profiles and the shapes' own points.
    """
    routes = _table(archive, "routes.txt", ["route_id", "route_type"])
    routes = set(routes.loc[routes["route_type"].str.strip().isin(STREET_MODES), "route_id"])
    trips = _table(archive, "trips.txt", ["route_id", "trip_id", "service_id", "shape_id"])
    trips = trips[
        trips["route_id"].isin(routes)
        & trips["service_id"].isin(_weekday_services(archive))
        & trips["shape_id"].notna()
    ]
    stops = _table(
        archive,
        "stop_times.txt",
        ["trip_id", "stop_sequence", "arrival_time", "departure_time", "shape_dist_traveled"],
    )
    stops = stops[stops["trip_id"].isin(set(trips["trip_id"])) & stops["arrival_time"].notna()]
    if stops.empty:
        return pd.DataFrame(), pd.DataFrame()
    stops = stops.assign(
        arrive=_seconds(stops["arrival_time"]),
        depart=_seconds(stops["departure_time"]),
        metres=stops["shape_dist_traveled"].astype(float),
        stop_sequence=stops["stop_sequence"].astype(int),
    ).sort_values(["trip_id", "stop_sequence"])
    start = stops.groupby("trip_id")["depart"].transform("first")
    hour = start / 3600.0
    period = pd.Series("", index=stops.index)
    period[hour.between(*PEAK_HOURS, inclusive="left")] = "peak"
    for low, high in QUIET_HOURS:
        period[hour.between(low, high, inclusive="left")] = "quiet"
    stops = stops.assign(period=period, elapsed=stops["arrive"].sub(start).clip(lower=0))
    stops = stops[stops["period"] != ""].merge(trips[["trip_id", "shape_id"]], on="trip_id")
    table = stops.pivot_table(
        index=["shape_id", "stop_sequence"], columns="period", values="elapsed", aggfunc="mean"
    )
    if not {"peak", "quiet"} <= set(table.columns):
        return pd.DataFrame(), pd.DataFrame()
    peak = stops[stops["period"] == "peak"].groupby(["shape_id", "stop_sequence"])
    table = table.assign(metres=peak["metres"].first(), trips=peak["trip_id"].nunique())
    table = table.dropna().reset_index()
    shapes = _table(
        archive,
        "shapes.txt",
        ["shape_id", "shape_pt_sequence", "shape_pt_lon", "shape_pt_lat"],
    )
    shapes = shapes[shapes["shape_id"].isin(set(table["shape_id"]))]
    shapes = shapes.assign(
        shape_pt_sequence=shapes["shape_pt_sequence"].astype(int),
        lon=shapes["shape_pt_lon"].astype(float),
        lat=shapes["shape_pt_lat"].astype(float),
    ).sort_values(["shape_id", "shape_pt_sequence"])
    return table, shapes


def _street_middles(
    graph: nx.MultiDiGraph, streets: list[DirectedStreet], scale: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Midpoint, direction (radians) and length of each directed street."""
    middles, angles, lengths = [], [], []
    for u, v in streets:
        data = min(graph[u][v].values(), key=lambda item: float(item.get("length", 0) or 0))
        ends = np.array([[graph.nodes[n]["x"], graph.nodes[n]["y"]] for n in (u, v)]) * scale
        line = data.get("geometry")
        points = np.array(line.coords)[:, :2] * scale if line is not None else ends
        # Shapes may run either way; orient them from u to v.
        if np.hypot(*(points[0] - ends[0])) > np.hypot(*(points[-1] - ends[0])):
            points = points[::-1]
        steps = np.hypot(*np.diff(points, axis=0).T)
        along = np.concatenate([[0.0], np.cumsum(steps)])
        part = min(int(np.searchsorted(along, along[-1] / 2, side="right")) - 1, len(steps) - 1)
        step = points[part + 1] - points[part]
        share = (along[-1] / 2 - along[part]) / max(float(steps[part]), 1e-9)
        middles.append(points[part] + share * step)
        angles.append(np.arctan2(step[1], step[0]))
        lengths.append(float(data.get("length", 0) or 0))
    return np.array(middles), np.array(angles), np.array(lengths)


def peak_delays(
    path: str | Path, graph: nx.MultiDiGraph, streets: set[DirectedStreet]
) -> PeakDelays:
    """Peak delay of the main ``streets`` of ``graph`` from a GTFS feed."""
    ordered = sorted(street for street in streets if graph.has_edge(*street))
    if not ordered:
        return PeakDelays()
    with zipfile.ZipFile(path) as archive:
        if not {"shapes.txt", "stop_times.txt", "trips.txt"} <= set(archive.namelist()):
            return PeakDelays()
        profiles, shapes = _profiles(archive)
    if profiles.empty:
        return PeakDelays()
    middle_lat = float(np.mean([graph.nodes[u]["y"] for u, _v in ordered]))
    scale = np.array(
        [METRES_PER_DEGREE_LON * np.cos(np.radians(middle_lat)), METRES_PER_DEGREE_LAT]
    )
    middles, angles, lengths = _street_middles(graph, ordered, scale)
    tree = cKDTree(middles)
    lines = {name: part[["lon", "lat"]].to_numpy() for name, part in shapes.groupby("shape_id")}
    total: dict[int, float] = defaultdict(float)
    weight: dict[int, float] = defaultdict(float)
    for shape_id, profile in profiles.groupby("shape_id"):
        line = lines.get(shape_id)
        metres = profile["metres"].to_numpy()
        if line is None or len(line) < 2 or metres[-1] < MIN_SHAPE_M:
            continue
        points = line * scale
        along = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))])
        along *= metres[-1] / max(float(along[-1]), 1.0)
        at = np.arange(STEP_M / 2, metres[-1], STEP_M)
        if at.size < 2:
            continue
        x, y = np.interp(at, along, points[:, 0]), np.interp(at, along, points[:, 1])
        heading = np.arctan2(np.gradient(y), np.gradient(x))
        low, high = np.clip(at - WINDOW_M, 0, metres[-1]), np.clip(at + WINDOW_M, 0, metres[-1])
        added = np.zeros(at.size)
        for column, sign in (("peak", 1.0), ("quiet", -1.0)):
            elapsed = profile[column].to_numpy()
            added += sign * (np.interp(high, metres, elapsed) - np.interp(low, metres, elapsed))
        per_km = added / ((high - low) / 1000.0)
        runs = float(profile["trips"].iloc[0])
        distance, nearest = tree.query(
            np.column_stack([x, y]), k=min(6, len(ordered)), distance_upper_bound=MATCH_M
        )
        for column in range(distance.shape[1] if distance.ndim > 1 else 1):
            near = distance[:, column] if distance.ndim > 1 else distance
            which = nearest[:, column] if distance.ndim > 1 else nearest
            hit = np.isfinite(near)
            hit[hit] = np.cos(heading[hit] - angles[which[hit]]) > MIN_ALIGNMENT
            for index, value in zip(which[hit].tolist(), per_km[hit].tolist(), strict=True):
                total[index] += runs * value
                weight[index] += runs
    if not weight:
        return PeakDelays()
    found = sorted(weight)
    # Slightly negative values are rounding, not streets that are faster at the peak.
    values = np.array([max(0.0, total[index] / weight[index]) for index in found])
    metres = lengths[found]
    return PeakDelays(
        seconds_per_km={
            ordered[index]: float(value) for index, value in zip(found, values, strict=True)
        },
        average_seconds_per_km=float(np.average(values, weights=np.maximum(metres, 1.0))),
        covered_share=float(metres.sum() / max(lengths.sum(), 1.0)),
    )


def _main_streets(graph: nx.MultiDiGraph) -> set[DirectedStreet]:
    """Directed streets of tertiary class and above."""
    streets = set()
    for u, v, data in graph.edges(data=True):
        kind = data.get("highway")
        rank = ROAD_RANK.get(str(kind[0] if isinstance(kind, list) else kind), 0)
        if rank >= ROAD_RANK["tertiary_link"]:
            streets.add((u, v))
    return streets


def load_configured_peak_delays(graph: nx.MultiDiGraph) -> PeakDelays | None:
    """Delays from the configured GTFS feed, or None without a usable one."""
    path = get_settings().gtfs_path
    if not path or not zipfile.is_zipfile(path):
        return None
    try:
        delays = peak_delays(path, graph, _main_streets(graph))
    except Exception as error:  # A broken layer must not block the run.
        logger.warning("Timetable delays unavailable: %s", error)
        return None
    return delays if delays.seconds_per_km else None
