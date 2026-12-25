"""Look up single OpenStreetMap nodes in the weekly planet file, without downloading it.

The file is sorted by type and number, and Amazon serves any part of it, so a search by halves
finds a node in about twenty small requests. ``update_streets.py`` uses it for junctions that
are older than its change files.
"""

from __future__ import annotations

import bisect
import re
import struct
import threading
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HOST = "https://osm-planet-eu-central-1.s3.dualstack.eu-central-1.amazonaws.com"
# A block starts with the length of its header and, inside it, the name "OSMData".
START = re.compile(rb"\x00\x00\x00.\x0a\x07OSMData", re.DOTALL)
WINDOW = 1 << 22
FAR = 1 << 30


def newest_planet() -> str:
    """The address of the last planet file."""
    listing = f"{HOST}/?list-type=2&prefix=planet/pbf/"
    with urllib.request.urlopen(f"{listing}&delimiter=/", timeout=60) as reply:
        years = re.findall(r"<Prefix>planet/pbf/(\d{4})/</Prefix>", reply.read().decode())
    with urllib.request.urlopen(f"{listing}{max(years)}/", timeout=60) as reply:
        names = re.findall(r"<Key>([^<]*\.osm\.pbf)</Key>", reply.read().decode())
    return f"{HOST}/{max(names)}"


def fields(data: bytes, at: int = 0, end: int | None = None):
    """The fields of a protocol buffer message: number, and value or (start, end) of its bytes."""
    end = len(data) if end is None else end
    while at < end:
        tag, at = _varint(data, at)
        value, at = _varint(data, at)
        if tag & 7 == 2:
            yield tag >> 3, (at, at + value)
            at += value
        else:
            yield tag >> 3, value


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        value |= (byte & 0x7F) << shift
        at, shift = at + 1, shift + 7
        if byte < 0x80:
            return value, at


def _signed(data: bytes) -> np.ndarray:
    """A packed list of signed numbers, each stored as the step from the one before."""
    raw = np.frombuffer(data, dtype=np.uint8)
    last = np.flatnonzero(raw < 0x80)
    first = np.concatenate([[0], last[:-1] + 1])
    place = np.arange(len(raw)) - np.repeat(first, last - first + 1)
    parts = (raw & 0x7F).astype(np.uint64) << (7 * place).astype(np.uint64)
    values = np.add.reduceat(parts, first)
    steps = (values >> np.uint64(1)).astype(np.int64) ^ -(values & np.uint64(1)).astype(np.int64)
    return np.cumsum(steps)


def block_size(data: bytes, at: int = 0) -> tuple[int, int]:
    """Length of the header of the block at ``at``, and of the data after it."""
    long = 4 + struct.unpack(">I", data[at : at + 4])[0]
    sizes = dict(fields(data, at + 4, at + long))
    return long, sizes[3]


def nodes_of(blob: bytes) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Numbers, latitudes and longitudes of the nodes in a block; ways and relations are skipped."""
    packed = {number: value for number, value in fields(blob) if number in {1, 3}}
    start, end = next(iter(packed.values()))
    data = blob[start:end] if 1 in packed else zlib.decompress(blob[start:end])
    scale = {17: 100, 19: 0, 20: 0}
    groups = []
    for number, value in fields(data):
        if number == 2:
            groups.append(value)
        elif number in scale:
            scale[number] = value
    found = []
    for group in groups:
        for number, value in fields(data, *group):
            if number == 2:
                lists = {n: v for n, v in fields(data, *value) if n in {1, 8, 9}}
                found.append([_signed(data[slice(*lists[n])]) for n in (1, 8, 9)])
    if not found:
        return np.empty(0, dtype=np.int64), np.empty(0), np.empty(0)
    numbers, lats, lons = (np.concatenate(part) for part in zip(*found, strict=True))
    return (
        numbers,
        (scale[19] + scale[17] * lats) / 1e9,
        (scale[20] + scale[17] * lons) / 1e9,
    )


class Planet:
    def __init__(self, address: str) -> None:
        self.address = address
        ask = urllib.request.Request(address, method="HEAD")
        with urllib.request.urlopen(ask, timeout=60) as reply:
            size = int(reply.headers["Content-Length"])
        self.lock = threading.Lock()
        # First node, start and end of each block of nodes seen so far.
        self.seen: list[tuple[float, int, int]] = []
        self.ways = size  # where the nodes are known to have ended
        self._probe(0)

    def _read(self, start: int, length: int) -> bytes:
        ask = urllib.request.Request(
            self.address, headers={"Range": f"bytes={start}-{start + length - 1}"}
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(ask, timeout=60) as reply:
                    return reply.read()
            except OSError:
                if attempt == 3:
                    raise
        raise AssertionError

    def _probe(self, place: int):
        """Read the first block that starts at or after ``place`` and remember where it is."""
        data = self._read(place, WINDOW)
        while not (match := START.search(data)):
            data += self._read(place + len(data), WINDOW)
        at = match.start()
        head, size = block_size(data, at)
        end = at + head + size
        if len(data) < end:
            data += self._read(place + len(data), end - len(data))
        nodes = nodes_of(data[at + head : end])
        with self.lock:
            if not len(nodes[0]):
                self.ways = min(self.ways, place + at)
            elif (entry := (int(nodes[0][0]), place + at, place + end)) not in self.seen:
                bisect.insort(self.seen, entry)
        return place + at, nodes

    def node(self, number: int) -> tuple[float, float] | None:
        """Latitude and longitude, or None if the planet file has no such node."""
        ceiling = None  # no block starts between here and the next known one
        while True:
            with self.lock:
                after = bisect.bisect_right(self.seen, number, key=lambda entry: entry[0])
                first, start, end = self.seen[after - 1]
                known = after < len(self.seen)
                then, top = self.seen[after][:2] if known else (None, self.ways)
            top = min(top, ceiling or top)
            if end >= top:
                numbers, lats, lons = self._probe(start)[1]
                at = np.searchsorted(numbers, number)
                if at == len(numbers) or numbers[at] != number:
                    return None
                return round(float(lats[at]), 7), round(float(lons[at]), 7)
            # Nodes lie evenly enough to guess the place; the half keeps bad guesses from piling up.
            share = (number - first) / (then - first) if known else 0.5
            guess = end + int((top - end) * (0.5 * share + 0.25 if top - end > FAR else share))
            guess = max(end, guess - WINDOW // 2)
            place, _nodes = self._probe(guess)
            if place >= top:
                ceiling = guess if guess > end else end

    def look_up(self, numbers) -> dict[int, tuple[float, float]]:
        numbers = sorted(numbers)
        with ThreadPoolExecutor(16) as pool:
            places = pool.map(self.node, numbers)
        return {number: at for number, at in zip(numbers, places, strict=True) if at}
