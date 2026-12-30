"""Everything drawn on the city map, as shapes in EOV metres."""

from collections import defaultdict

import numpy as np
import shapely
from shapely import from_wkb, make_valid
from shapely.geometry import shape
from shapely.ops import linemerge

import paths
from base import FR, T, load, polys, tr

L = {}


def geo(rows):
    g = make_valid(tr(from_wkb(np.array([r["geometry"] for r in rows], dtype=object))))
    return g


def area(rows, simp, minarea, grow=0):
    g = geo(rows)
    g = g[(shapely.area(g) > 0) & shapely.intersects(g, FR)]
    u = (
        shapely.union_all(shapely.buffer(g, grow + 0.5))
        .buffer(-grow - 0.5)
        .intersection(FR)
        .simplify(simp)
    )
    out = []
    for p in polys(u):
        if p.area < minarea:
            continue
        out.append(
            shapely.Polygon(
                p.exterior, [i for i in p.interiors if shapely.Polygon(i).area > minarea / 2]
            )
        )
    return out


def name(r):
    return (r["names"] or {}).get("primary")


w = load("water")
river = [
    r
    for r in w
    if r["subtype"] in ("river", "lake", "reservoir", "canal")
    or r["class"] in ("water", "pond", "oxbow", "bay")
]
L["water"] = area(river, 2.0, 1200)
st = [r for r in w if r["class"] in ("stream", "canal", "river")]
g = geo(st)
g = g[np.isin(shapely.get_type_id(g), [1, 5]) & shapely.intersects(g, FR)]
ln = linemerge([q for x in g for q in (x.geoms if hasattr(x, "geoms") else [x])])
L["streams"] = [q.simplify(5) for q in ln.geoms if q.length > 400]
land = load("land")
u = load("use")
L["wood"] = area([r for r in land if r["subtype"] == "forest"], 7, 9000, 4)
L["park"] = area(
    [
        r
        for r in u
        if r["class"] in ("park", "cemetery", "golf_course", "grave_yard") or r["subtype"] == "golf"
    ],
    3,
    3500,
    1,
)
rail = load("rail")


def fl(r):
    return " ".join(v for q in (r["rail_flags"] or []) for v in q["values"])


ok = [
    r
    for r in rail
    if r["class"] in ("standard_gauge", "light_rail")
    and not any(x in fl(r) for x in ("abandoned", "disused", "construction", "tunnel"))
]
g = geo(ok)
g = g[shapely.intersects(g, FR)]
ln = linemerge(list(g))
L["rail"] = [q.simplify(2) for q in getattr(ln, "geoms", [ln])]
inf = load("infra")
rw = [r for r in inf if r["class"] in ("runway",)]
g = geo(rw)
L["runway"] = [
    (x.buffer(28, cap_style="flat") if x.length and not x.area else x)
    for x in g
    if x.intersects(FR)
]
B = paths.load(paths.RUN / "book.json")
D = {k: make_valid(tr(shape(v))) for k, v in B["districts"].items()}
city = shapely.union_all([d.buffer(3) for d in D.values()]).buffer(-3)
city = max(polys(city), key=lambda p: p.area)
L["city"] = city
L["districts"] = D
print("city km2", city.area / 1e6, city.bounds)
# side streets that carry a shortcut today
S = paths.load(paths.RUN / "streets.pkl")
MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
cut = []
rest = []
mainroads = []
for r in S["rows"]:
    q = tr(shapely.LineString(r["pts"])) if len(r["pts"]) > 1 else None
    if q is None:
        continue
    if r["kind"].replace("_link", "") in MAIN:
        mainroads.append((q, r["kind"], r["name"]))
        continue
    (cut if r["cuts"] > 0 else rest).append(q)
print(
    "shortcut km",
    sum(q.length for q in cut) / 1000,
    "other side km",
    sum(q.length for q in rest) / 1000,
    "main",
    sum(q[0].length for q in mainroads) / 1000,
)


def merge(x):
    m = linemerge(x)
    return [q.simplify(1.5) for q in getattr(m, "geoms", [m])]


L["cut"] = merge(cut)
L["rest"] = merge(rest)
L["main"] = mainroads
# roads outside the city, for orientation
rd = load("roads")
far = [r for r in rd if r["class"] in ("motorway", "trunk", "primary", "secondary", "tertiary")]
g = geo(far)
out = FR.difference(city.buffer(60))
L["far"] = [
    (q, r["class"])
    for x, r in zip(g, far, strict=False)
    for q in [x.intersection(out)]
    if q.length > 20
]
# closures
ln = [(r, tr(shapely.LineString(r["pts"]))) for r in S["rows"]]
by = defaultdict(list)
for i, (r, _) in enumerate(ln):
    by[frozenset((r["u"], r["v"]))].append(i)
tree = shapely.STRtree([q for _, q in ln])
C = []
for n in B["neighbourhoods"]:
    for c in n["closures"]:
        p = shapely.Point(*T.transform(c["lon"], c["lat"]))
        idx = by.get(frozenset((c["u"], c["v"])))
        j = min(idx, key=lambda k: ln[k][1].distance(p)) if idx else int(tree.nearest(p))
        q = ln[j][1]
        s = q.project(p)
        a, b = q.interpolate(max(0, s - 4)), q.interpolate(min(q.length, s + 4))
        h = np.hypot(b.x - a.x, b.y - a.y) or 1
        C.append(
            (p.x, p.y, (b.x - a.x) / h, (b.y - a.y) / h, c["kind"], n["code"], n.get("stage") or 0)
        )
L["closures"] = C
print("closures", len(C), {k: sum(c[4] == k for c in C) for k in {c[4] for c in C}})
L["areas"] = [
    (n["code"], tr(shape(n["geometry"])), n.get("stage") or 0, len(n["closures"]))
    for n in B["neighbourhoods"]
]
paths.save(L, paths.DATA / "layers.pkl")
print({k: len(v) for k, v in L.items() if hasattr(v, "__len__")})
