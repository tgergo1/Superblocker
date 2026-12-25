"""Bring a saved Overpass street response up to date without the Overpass server.

OpenStreetMap publishes one file a day with every change made worldwide, and Amazon
hosts a copy (https://registry.opendata.aws/osm/). This script applies the files since
the response was saved, so the plan can be rebuilt on yesterday's map:

    python scripts/update_streets.py cache/db98d5be...json --boundary cache/588cae8f...json \
        --out data/streets.json

Each file is about 100 MB. They are kept in ``--downloads`` and used again. Four
months take 14 GB and about 20 minutes on four cores.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import re
import sys
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import planet_nodes

BUCKET = (
    "https://osm-planet-eu-central-1.s3.dualstack.eu-central-1.amazonaws.com/planet/replication/day"
)


def _state(name: str) -> tuple[int, dt.datetime]:
    with urllib.request.urlopen(f"{BUCKET}/{name}", timeout=60) as reply:
        text = reply.read().decode()
    sequence = int(re.search(r"sequenceNumber=(\d+)", text)[1])
    stamp = re.search(r"timestamp=(\S+)", text)[1].replace("\\", "")
    return sequence, dt.datetime.fromisoformat(stamp)


def _file_name(sequence: int) -> str:
    digits = f"{sequence:09d}"
    return f"{digits[:3]}/{digits[3:6]}/{digits[6:]}"


def _download(sequence: int, folder: Path) -> Path:
    path = folder / f"{sequence}.osc.gz"
    if not path.exists():
        part = path.with_suffix(".part")
        urllib.request.urlretrieve(f"{BUCKET}/{_file_name(sequence)}.osc.gz", part)
        part.rename(path)
    return path


def _nodes_inside(path: Path, box) -> set[int]:
    """Every node that a change file puts inside the box."""
    south, north, west, east = box
    # Most of a file is elsewhere, so look only at the whole degrees the box covers.
    degrees = "|".join(str(value) for value in range(int(south), int(north) + 1))
    place = re.compile(rf' lat="((?:{degrees})\.\d+)" lon="(-?[\d.]+)"'.encode())
    start = b'<node id="'
    found = set()
    with gzip.open(path) as handle:
        rest = b""
        while chunk := handle.read(1 << 24):
            chunk = rest + chunk
            cut = chunk.rfind(b"\n") + 1
            rest = chunk[cut:]
            for match in place.finditer(chunk, 0, cut):
                if south <= float(match[1]) <= north and west <= float(match[2]) <= east:
                    at = chunk.rfind(start, 0, match.start()) + len(start)
                    found.add(int(chunk[at : chunk.index(b'"', at)]))
    return found


_KNOWN: tuple[set[int], set[int]] = (set(), set())


def _remember(nodes: set[int], ways: set[int]) -> None:
    global _KNOWN
    _KNOWN = (nodes, ways)


def _changes(path: Path) -> tuple[list[dict], list[dict]]:
    """The changes to known nodes, to known ways and to other roads that touch a known node."""
    import osmium

    known_nodes, known_ways = _KNOWN
    nodes, ways = [], []

    class Reader(osmium.SimpleHandler):
        def node(self, node) -> None:
            if node.id not in known_nodes:
                return
            item = {"type": "node", "id": node.id, "version": node.version}
            if node.deleted or not node.location.valid():
                item["deleted"] = True
            else:
                item |= {"lat": round(node.location.lat, 7), "lon": round(node.location.lon, 7)}
                if len(node.tags):
                    item["tags"] = dict(node.tags)
            nodes.append(item)

        def way(self, way) -> None:
            known = way.id in known_ways
            if not known and "highway" not in way.tags:
                return
            refs = [ref.ref for ref in way.nodes]
            if not known and known_nodes.isdisjoint(refs):
                return
            item = {"type": "way", "id": way.id, "version": way.version, "nodes": refs}
            if way.deleted:
                item["deleted"] = True
            item["tags"] = dict(way.tags)
            ways.append(item)

    Reader().apply_file(str(path))
    return nodes, ways


def _newest(groups) -> dict[int, dict]:
    newest: dict[int, dict] = {}
    for group in groups:
        for item in group:
            if item["id"] not in newest or item["version"] >= newest[item["id"]]["version"]:
                newest[item["id"]] = item
    return newest


def merge(saved: dict, nodes: dict[int, dict], ways: dict[int, dict], keep) -> tuple[dict, dict]:
    """Apply the newest version of every node and way; returns the response and what changed.

    A street can pass through a node that no street used before and nobody touched since. The
    report lists these as missing, by way; ``planet_nodes.py`` finds them.
    """
    all_nodes = {item["id"]: item for item in saved["elements"] if item["type"] == "node"}
    all_ways = {item["id"]: item for item in saved["elements"] if item["type"] == "way"}
    before = set(all_ways)
    changed = 0
    moved = {
        key
        for key, item in nodes.items()
        if not item.get("deleted")
        and key in all_nodes
        and (item["lat"], item["lon"]) != (all_nodes[key]["lat"], all_nodes[key]["lon"])
    }
    for key, item in nodes.items():
        if not item.get("deleted"):
            all_nodes[key] = {name: item[name] for name in item if name != "version"}
    incomplete = {}
    for key, item in ways.items():
        old = all_ways.pop(key, None)
        if item.get("deleted") or not keep(item["tags"]):
            continue
        missing = [ref for ref in item["nodes"] if ref not in all_nodes]
        if missing:
            incomplete[key] = missing
        refs = [ref for ref in item["nodes"] if ref in all_nodes]
        if len(refs) < 2:
            if old is not None:
                all_ways[key] = old
            continue
        all_ways[key] = {"type": "way", "id": key, "nodes": refs, "tags": item["tags"]}
        changed += old is not None and (old["nodes"], old["tags"]) != (refs, item["tags"])
    used = {ref for way in all_ways.values() for ref in way["nodes"]}
    report = {
        "ways before": len(before),
        "ways now": len(all_ways),
        "ways added": len(set(all_ways) - before),
        "ways gone": len(before - set(all_ways)),
        "ways changed": changed,
        "nodes moved": len(moved & used),
        "nodes missing": incomplete,
    }
    elements = [item for key, item in all_nodes.items() if key in used] + list(all_ways.values())
    return saved | {"elements": elements}, report


def missing_inside(missing: dict[int, list[int]], ways: dict, places: dict, boundary: Path) -> set:
    """The missing nodes of ways that have at least one known node inside the city."""
    import shapely
    from shapely.geometry import shape

    record = json.loads(boundary.read_text(encoding="utf-8"))["data"][0]["boundary"]
    city = shape(record.get("geometry") or record)
    shapely.prepare(city)
    wanted = set()
    for key, refs in missing.items():
        known = [places[ref] for ref in ways[key]["nodes"] if "lat" in places.get(ref, {})]
        if any(shapely.contains_xy(city, item["lon"], item["lat"]) for item in known):
            wanted.update(refs)
    return wanted


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saved", type=Path, help="Overpass response of the drive network")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--downloads", type=Path, default=Path("data/osm-changes"))
    parser.add_argument("--boundary", type=Path, help="saved city boundary, to repair its streets")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    from app.services.network.osm_extract import road_filter

    saved = json.loads(args.saved.read_text(encoding="utf-8"))
    since = dt.datetime.fromisoformat(saved["osm3s"]["timestamp_osm_base"])
    last, until = _state("state.txt")
    # The file with sequence number n ends at midnight; take the first that ends after `since`.
    first = last - (until - since).days
    args.downloads.mkdir(parents=True, exist_ok=True)
    print(f"{last - first + 1} daily files, {since:%d %B %Y} to {until:%d %B %Y}", flush=True)
    with ThreadPoolExecutor(8) as pool:
        paths = list(pool.map(lambda n: _download(n, args.downloads), range(first, last + 1)))

    nodes = {item["id"]: item for item in saved["elements"] if item["type"] == "node"}
    ways = {item["id"] for item in saved["elements"] if item["type"] == "way"}
    lats = [item["lat"] for item in nodes.values()]
    lons = [item["lon"] for item in nodes.values()]
    box = (min(lats), max(lats), min(lons), max(lons))
    with ProcessPoolExecutor(args.workers) as pool:
        inside = set(nodes).union(*pool.map(_nodes_inside, paths, [box] * len(paths)))
    print(f"{len(inside) - len(nodes)} other nodes changed inside the area", flush=True)
    with ProcessPoolExecutor(args.workers, initializer=_remember, initargs=(inside, ways)) as pool:
        changes = list(pool.map(_changes, paths))

    nodes = _newest(group for group, _ in changes)
    ways = _newest(group for _, group in changes)
    result, report = merge(saved, nodes, ways, road_filter("drive"))
    if args.boundary:
        places = {item["id"]: item for item in saved["elements"] if item["type"] == "node"} | nodes
        wanted = missing_inside(report["nodes missing"], ways, places, args.boundary)
        planet = planet_nodes.Planet(planet_nodes.newest_planet())
        for key, (lat, lon) in planet.look_up(wanted).items():
            nodes[key] = {"type": "node", "id": key, "version": 0, "lat": lat, "lon": lon}
        result, report = merge(saved, nodes, ways, road_filter("drive"))
        report["nodes looked up"] = len(wanted)
        left = missing_inside(report["nodes missing"], ways, places, args.boundary)
        report["nodes missing inside the boundary"] = len(left)
    report["nodes missing"] = sum(len(refs) for refs in report["nodes missing"].values())
    result["osm3s"] = saved["osm3s"] | {"timestamp_osm_base": f"{until:%Y-%m-%dT%H:%M:%SZ}"}
    result["generator"] = f"{saved['generator']}, updated from the daily change files"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result), encoding="utf-8")
    print(json.dumps(report, indent=1))
    print("wrote", args.out)


if __name__ == "__main__":
    main()
