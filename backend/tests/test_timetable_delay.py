import zipfile

import networkx as nx
import pytest

from app.services.importers.timetable_delay import PeakDelays, peak_delays

LAT = 47.5
DEGREE_M = 111_320 * 0.6755902  # metres in a degree of longitude at this latitude


def feed(path, *, peak_minutes=(0, 5, 10), quiet_minutes=(0, 3, 6), route_type=3):
    """One bus line of 3 km: a trip in the morning peak and one late in the evening."""

    def rows(trip, hour, minutes):
        return [
            f"{trip},{number},{hour}:{minute:02d}:00,{hour}:{minute:02d}:00,{number * 1500}"
            for number, minute in enumerate(minutes)
        ]

    files = {
        "routes.txt": ["route_id,route_type", f"r,{route_type}"],
        "trips.txt": ["route_id,trip_id,service_id,shape_id", "r,early,wk,s", "r,late,wk,s"],
        "calendar_dates.txt": ["service_id,date,exception_type", "wk,20261216,1"],
        "stop_times.txt": [
            "trip_id,stop_sequence,arrival_time,departure_time,shape_dist_traveled",
            *rows("early", 7, peak_minutes),
            *rows("late", 22, quiet_minutes),
        ],
        "shapes.txt": [
            "shape_id,shape_pt_sequence,shape_pt_lon,shape_pt_lat",
            f"s,1,19.0,{LAT}",
            f"s,2,{19.0 + 3000 / DEGREE_M},{LAT}",
        ],
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, lines in files.items():
            archive.writestr(name, "\n".join(lines))
    return path


def network():
    """A main road of two 1.5 km sections along the line, and a crossing one."""
    graph = nx.MultiDiGraph()
    for node, metres in ((1, 0), (2, 1500), (3, 3000)):
        graph.add_node(node, x=19.0 + metres / DEGREE_M, y=LAT)
    graph.add_node(4, x=graph.nodes[2]["x"], y=LAT + 0.01)
    for u, v, length in ((1, 2, 1500), (2, 3, 1500), (2, 4, 1100)):
        for a, b in ((u, v), (v, u)):
            graph.add_edge(a, b, 0, highway="secondary", length=float(length))
    return graph


def test_the_extra_peak_minutes_of_the_bus_become_the_delay(tmp_path):
    graph = network()
    delays = peak_delays(feed(tmp_path / "gtfs.zip"), graph, set(graph.edges()))
    # Ten minutes in the peak against six late in the evening, over 3 km.
    assert delays.seconds(1, 2, 1000.0) == pytest.approx(80.0, abs=2)
    assert delays.seconds(2, 3, 500.0) == pytest.approx(40.0, abs=1)
    # No bus runs back or on the crossing road: they get the average.
    assert set(delays.seconds_per_km) == {(1, 2), (2, 3)}
    assert delays.seconds(2, 4, 1000.0) == pytest.approx(delays.average_seconds_per_km)
    assert delays.covered_share == pytest.approx(3000 / 8200)


def test_a_faster_peak_is_rounding_not_a_gain(tmp_path):
    graph = network()
    path = feed(tmp_path / "gtfs.zip", peak_minutes=(0, 3, 5))
    assert peak_delays(path, graph, set(graph.edges())).seconds(1, 2, 1000.0) == 0.0


def test_trams_say_nothing_about_the_queue_beside_them(tmp_path):
    graph = network()
    path = feed(tmp_path / "gtfs.zip", route_type=0)
    assert peak_delays(path, graph, set(graph.edges())) == PeakDelays()
