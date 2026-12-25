"""Fresh streets from the change files, and the words of the plan book."""

import json
import struct
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace

import networkx as nx
import pytest
from shapely.geometry import LineString

from app.services.network.osm_extract import road_filter
from app.services.network.parallel_streets import middle_of_street, separate_streets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from describe_plan import Book, Streets, save_tables
from planet_nodes import block_size, nodes_of
from update_streets import _newest, merge, missing_inside


def node(key, lat=47.0, lon=19.0, **more):
    return {"type": "node", "id": key, "version": 1, "lat": lat, "lon": lon} | more


def way(key, *nodes, version=1, highway="residential", **more):
    tags = {"highway": highway, "name": f"Street {key}"}
    return {"type": "way", "id": key, "version": version, "nodes": list(nodes), "tags": tags} | more


SAVED = {"elements": [*(node(key) for key in range(1, 6)), way(10, 1, 2, 3), way(11, 3, 4, 5)]}


def updated(nodes=(), ways=()):
    result, report = merge(SAVED, _newest([nodes]), _newest([ways]), road_filter("drive"))
    items = {item["id"]: item for item in result["elements"]}
    return items, report


def test_the_newest_version_of_a_street_wins():
    items, report = updated(ways=[way(10, 1, 3, version=3), way(10, 1, 2, version=2)])
    assert items[10]["nodes"] == [1, 3]
    assert 2 not in items
    assert report["ways changed"] == 1


def test_streets_come_go_and_change_hands():
    items, report = updated(
        nodes=[node(6), node(3, lat=47.1)],
        ways=[
            way(12, 5, 6),
            way(11, 3, 4, 5, version=2, highway="footway"),
            way(10, version=2, deleted=True),
        ],
    )
    assert {key for key in items if key >= 10} == {12}
    assert (report["ways added"], report["ways gone"]) == (1, 2)


def test_a_corner_the_change_files_do_not_know_is_reported(tmp_path):
    changes = {12: way(12, 5, 99, 6)}
    items, report = updated(nodes=[node(6)], ways=changes.values())
    assert items[12]["nodes"] == [5, 6]
    assert report["nodes missing"] == {12: [99]}
    square = {
        "type": "Polygon",
        "coordinates": [[[18.9, 46.9], [19.1, 46.9], [19.1, 47.1], [18.9, 47.1], [18.9, 46.9]]],
    }
    boundary = tmp_path / "boundary.json"
    places = {item["id"]: item for item in SAVED["elements"] if item["type"] == "node"}
    boundary.write_text(json.dumps({"data": [{"boundary": {"geometry": square}}]}))
    assert missing_inside(report["nodes missing"], changes, places, boundary) == {99}
    far = {key: item | {"lat": 48.0} for key, item in places.items()}
    assert missing_inside(report["nodes missing"], changes, far, boundary) == set()


def varint(value):
    out = b""
    while value >= 0x80:
        out, value = out + bytes([value & 0x7F | 0x80]), value >> 7
    return out + bytes([value])


def message(*parts):
    out = b""
    for number, value in parts:
        if isinstance(value, bytes):
            out += varint(number << 3 | 2) + varint(len(value)) + value
        else:
            out += varint(number << 3) + varint(value)
    return out


def packed(*values):
    steps = [b - a for a, b in zip((0, *values), values, strict=False)]
    return b"".join(varint((step << 1) ^ (step >> 63)) for step in steps)


def test_nodes_are_read_from_a_block_of_the_planet_file():
    dense = message(
        (1, packed(5, 9, 12_000_000_000)),
        (8, packed(474_000_001, 474_000_000, -10)),
        (9, packed(190_000_000, 190_500_000, 7)),
    )
    blob = message((3, zlib.compress(message((1, b""), (2, message((2, dense)))))))
    head = message((1, b"OSMData"), (3, len(blob)))
    block = struct.pack(">I", len(head)) + head + blob
    long, size = block_size(block)
    assert (long, size) == (4 + len(head), len(blob))
    numbers, lats, lons = nodes_of(block[long:])
    assert numbers.tolist() == [5, 9, 12_000_000_000]
    assert lats.tolist() == pytest.approx([47.4000001, 47.4, -0.000001])
    assert lons.tolist() == pytest.approx([19.0, 19.05, 0.0000007])


def streets():
    """A main road from 1 to 3, a side street up from 2 and a loop between 4 and 5."""
    graph = nx.MultiDiGraph()
    places = {1: (0, 0), 2: (1, 0), 3: (2, 0), 4: (1, 1), 5: (1, 2), 6: (2, 1)}
    for key, (x, y) in places.items():
        graph.add_node(key, x=float(x), y=float(y))

    def join(u, v, name, highway="residential", length=100.0, course=None):
        for a, b in ((u, v), (v, u)):
            more = {}
            if course:
                more["geometry"] = LineString(course if a == u else course[::-1])
            graph.add_edge(a, b, highway=highway, length=length, name=name, **more)

    join(1, 2, "Main", "secondary")
    join(2, 3, "Main", "secondary")
    join(2, 4, "Side")
    join(4, 5, "Side")
    join(4, 5, "Loop", length=200.0, course=[(1, 1), (0, 1.5), (1, 2)])
    join(4, 6, "Cross")
    return graph


def test_a_closure_stands_on_its_street_where_that_bends():
    graph = streets()
    first, second = separate_streets(graph, 4, 5)
    assert [graph.edges[edge]["name"] for edge in (first, second)] == ["Side", "Loop"]
    spot = middle_of_street(graph, *second[:2], graph.edges[second])
    assert (spot.x, spot.y) == (0, 1.5)


def test_corners_are_named_as_somebody_on_site_would():
    book = Streets(streets())
    assert book.corner(2, 4, {"Side"}) == ("Main", 0.0)
    assert book.corner(4, 2, {"Side"})[0] in {"Cross", "Loop"}
    assert book.main_names(2) == "Main"
    assert book.dead_end(6)
    assert book.route_names([1, 2, 4, 6]) == ["Main", "Side", "Cross"]


def test_every_closure_becomes_a_row_and_a_point(tmp_path):
    closure = {
        "id": "I-01/1",
        "street": "Side",
        "ends": [{"corner": "Main"}, {"corner": "Cross"}],
        "block_metres": 100,
        "kind": "bus gate",
        "residents_pass": True,
        "lines": ["7", "8E"],
        "shortcuts_stopped": 2,
        "only_way_in_for": [],
        "trial_eur": 40_000.0,
        "permanent_eur": 40_000.0,
        "lat": 47.5,
        "lon": 19.05,
    }
    page = {
        "code": "I-01",
        "districts": ["I"],
        "quarters": [],
        "around": ["Main"],
        "stage": 2,
        "hectares": 1.0,
        "street_km": 0.3,
        "residents": 10,
        "residents_on_shortcuts": 5,
        "schools": 0,
        "shortcuts": 2,
        "closures": [closure],
        "trial_eur": 40_000.0,
        "permanent_eur": 40_000.0,
        "needs": [],
        "count_before": ["Side"],
        "count_after": [],
        "to_check": [],
        "geometry": {"type": "Polygon", "coordinates": []},
    }
    save_tables({"neighbourhoods": [page]}, tmp_path)
    layer = json.loads((tmp_path / "closures.geojson").read_text(encoding="utf-8"))
    assert layer["features"][0]["geometry"]["coordinates"] == [19.05, 47.5]
    assert layer["features"][0]["properties"]["bus_lines"] == "7, 8E"
    table = (tmp_path / "neighbourhoods.csv").read_text(encoding="utf-8-sig").splitlines()
    row = dict(zip(table[0].split(","), table[1].split(","), strict=True))
    assert (row["closures"], row["bus_gates"], row["bollards"]) == ("1", "1", "0")


def test_both_streets_between_two_junctions_stay_in_their_pocket():
    # Two one-way lanes around a square (streets 0 and 1) and a side street behind a closure.
    book = SimpleNamespace(
        areas=[SimpleNamespace(modifications=[SimpleNamespace(u=2, v=3)])],
        streets_in={0: [0, 1, 2, 3]},
        line_keys=[((1, 2), {}), ((1, 2), {}), ((2, 3), {}), ((3, 4), {})],
        streets=SimpleNamespace(main=set()),
    )
    assert Book.pockets(book, 0) == [[0, 1], [3]]
