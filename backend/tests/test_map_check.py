"""The edits that make the map wrong on purpose."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_map_data import Map, on_streets, with_gates_shut, with_newer_map


def way(number, nodes, **tags):
    tags = {"highway": "residential", "name": f"Street {number}", **tags}
    return {"type": "way", "id": number, "nodes": nodes, "tags": tags}


def newer(points, forward="open", backward="open"):
    return {
        "source": "OpenStreetMap",
        "class": "residential",
        "name": "",
        "points": points,
        "forward": forward,
        "backward": backward,
    }


def test_the_newer_map_changes_streets_and_loses_none():
    place = {number: (19.0 + number / 1000, 47.5) for number in range(1, 8)}
    nodes = [{"type": "node", "id": n, "lon": x, "lat": y} for n, (x, y) in place.items()]
    streets = [
        way(10, [1, 2]),
        way(11, [2, 3]),
        way(12, [3, 4, 5]),
        way(13, [5, 6]),
        way(14, [6, 7]),
    ]
    city = Map([*nodes, *streets])
    record = {
        "roads": [
            newer([place[1], place[2]], backward="closed"),
            newer([place[2], place[3]], forward="closed"),
            newer([place[3], place[4]]),
            newer([place[4], place[5]], "destination", "destination"),
            newer([place[5], place[6]]),
            # Nothing is left of the last street.
        ],
        "barriers": [],
    }
    with_newer_map(city, record)

    drawn = sorted(sorted(item["nodes"]) for item in city.ways.values())
    assert drawn == [[1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7]]
    tags = {tuple(sorted(item["nodes"])): item["tags"] for item in city.ways.values()}
    assert tags[1, 2]["oneway"] == "yes" and tags[2, 3]["oneway"] == "-1"
    assert tags[4, 5]["motor_vehicle"] == "destination" and "motor_vehicle" not in tags[3, 4]
    assert tags[6, 7]["motor_vehicle"] == "no"
    assert len(city.doubts) == 4


def test_a_gate_in_doubt_is_kept_with_the_streets_of_the_city():
    nodes = [{"type": "node", "id": n, "lon": 19.0 + n / 1000, "lat": 47.5} for n in (1, 2, 3)]
    nodes[1]["tags"] = {"barrier": "swing_gate"}
    city = Map([*nodes, way(10, [1, 2, 3])])
    with_gates_shut(city)
    assert city.nodes[2]["tags"]["motor_vehicle"] == "no"

    (gate,) = city.doubts.values()
    city.doubts |= {10: gate, 99: gate}
    kept = on_streets(city.doubts, {10})
    assert len(kept) == 2 and 10 in kept and 99 not in kept
