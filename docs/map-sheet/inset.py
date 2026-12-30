"""One neighbourhood at 1:5 000, today and with the plan; and the small city maps."""

import itertools
from collections import Counter, defaultdict

import numpy as np
import shapely
from shapely.geometry import shape as geom
from shapely.ops import linemerge

import paths
from base import X0, Y0, polys, tr
from city import FH, PAL, K, L, strips
from mainmap import marks
from placer import Placer
from strip import FLOWS, SC, delta

CODE = "VII-07"
k5 = 5.0
MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}
S = paths.load(paths.RUN / "streets.pkl")
BK = paths.load(paths.RUN / "book.json")
HB = paths.load(paths.DATA / "build_eov.pkl")
N = next(n for n in BK["neighbourhoods"] if n["code"] == CODE)
G = tr(geom(N["geometry"]))
cx, cy = (G.bounds[0] + G.bounds[2]) / 2, (G.bounds[1] + G.bounds[3]) / 2
rows = [(r, tr(shapely.LineString(r["pts"]))) for r in S["rows"] if len(r["pts"]) > 1]


def ismain(r):
    return r["kind"].replace("_link", "") in MAIN


def window(w, h):
    return shapely.box(cx - w * k5 / 2, cy - h * k5 / 2, cx + w * k5 / 2, cy + h * k5 / 2)


IW, IH = 245, 306  # size of each of the two maps, mm


def locator():
    """where the two maps lie on the city map: x, y, width, height in mm"""
    x0, y0, x1, y1 = window(IW, IH).bounds
    return (x0 - X0) / K, FH - (y1 - Y0) / K, (x1 - x0) / K, (y1 - y0) / K


def neighbourhood(p, ox, oy, w, h, plan):
    win = window(w, h)
    x0, _, _, y1 = win.bounds

    def f(c):
        return np.c_[(c[:, 0] - x0) / k5, (y1 - c[:, 1]) / k5]

    c = p.c
    c.save()
    c.translate(ox, oy)
    c.rectangle(0, 0, w, h)
    c.clip()
    p.ink("#ffffff")
    c.paint()
    near = win.buffer(60)
    for g in L["park"]:
        if g.intersects(near):
            p.poly(g, f)
    p.fill(PAL["park"])
    ii = np.nonzero(shapely.intersects(HB, near))[0]
    inn = shapely.contains(G.buffer(4), shapely.centroid(HB[ii]))
    for part, col in ((~inn, "#e2dfda"), (inn, "#c9c4bb")):
        for g in HB[ii[part]]:
            for q in polys(g):
                p.poly(q, f)
        p.fill(col)
    for q in L["rail"]:
        if q.intersects(near):
            p.line(q, f)
    p.stroke("#8c8c8c", 0.2)
    R = [(r, q) for r, q in rows if q.intersects(near)]
    P = Placer(w, h)
    arr = []
    for r, q in R:
        if ismain(r):
            p.line(q, f)
    p.stroke("#7a7a7a", 0.4)
    inside = {
        frozenset((r["u"], r["v"]))
        for r, q in R
        if not ismain(r) and G.contains(q.interpolate(0.5, normalized=True))
    }
    for r, q in R:
        if (
            not ismain(r)
            and frozenset((r["u"], r["v"])) not in inside
            and r["car"] not in ("closed", "permit")
        ):
            p.line(q, f)
    p.stroke("#ffffff" if False else "#bdb8b0", 0.22)
    if not plan:
        for r, q in R:
            if frozenset((r["u"], r["v"])) in inside:
                p.line(q, f)
        p.stroke("#8f8a82", 0.25)
        rt = [
            t for t, s in S["today"] if any(frozenset(e) in inside for e in itertools.pairwise(t))
        ]
        assert len(rt) == N["shortcuts"], (len(rt), N["shortcuts"])
        seg = Counter(e for t in rt for e in itertools.pairwise(t))
        gm = defaultdict(list)
        for r, q in R:
            gm[r["u"], r["v"]].append((r, q))
        shp = []
        for (a, b), n in seg.items():
            z = gm.get((a, b)) or [(r, q.reverse()) for r, q in gm.get((b, a), [])]
            if not z:
                continue
            r, q = min(z, key=lambda t: t[1].length)
            m = f(np.asarray(q.simplify(2).coords))
            shp.append((m, n))
        for m, n in shp:
            r_ = strips(
                {"pts": [m * [1, -1]], "flow": np.array([[n, n, n]], float)},
                lambda F: 0 * F[:, 0],
                lambda F: 0.14 + F[:, 0] * 0.055,
                1.0,
                1.0,
            )
            if r_ is not None:
                p.ring((r_ * [1, -1]).tolist())
                c.close_path()
                arr.append(r_ * [1, -1])
        p.fill(PAL["more"], 1, False)
    else:
        for r, q in R:
            if frozenset((r["u"], r["v"])) in inside and r["car"] not in ("closed", "permit"):
                p.line(q, f)
        p.stroke(PAL["less"], 0.5)
        for sg, col in ((-1, PAL["less"]), (1, PAL["more"])):
            for ch in FLOWS:
                if not any(near.intersects(shapely.LineString(q)) for q in ch["pts"]):
                    continue
                r_ = strips(
                    ch,
                    lambda F: 0 * F[:, 0],
                    lambda F, sg=sg: np.maximum(sg * delta(F), 0) * 2,
                    SC,
                    k5,
                )
                if r_ is not None:
                    z = f(r_)
                    p.ring(z.tolist())
                    c.close_path()
                    arr.append(z)
            p.fill(col, 1, False)
    P.band |= P.ras(
        lambda d: [d.polygon([tuple(v) for v in (z * P.R).tolist()], fill=1) for z in arr]
    )
    M = []
    if plan:
        ms = [
            (*f(np.array([[x, y]]))[0], dx, dy, k)
            for x, y, dx, dy, k, n, st in L["closures"]
            if near.contains(shapely.Point(x, y))
        ]
        own = [
            (*f(np.array([[x, y]]))[0], dx, dy, k)
            for x, y, dx, dy, k, n, st in L["closures"]
            if n == CODE
        ]
        for x, y, *_ in own:
            P.take(P.grid(x, y, 3.4, 3.4))
        M = ms
    nm = defaultdict(list)
    for r, q in R:
        z = q.intersection(win)
        if r["name"] and not r["kind"].endswith("_link") and z.length > 0:
            nm[r["name"], ismain(r)] += [
                g for g in getattr(z, "geoms", [z]) if g.geom_type == "LineString"
            ]
    miss = []
    for (n, mn), ls in sorted(nm.items(), key=lambda t: (-t[0][1], -sum(q.length for q in t[1]))):
        m = linemerge(ls)
        J = sorted(getattr(m, "geoms", [m]), key=lambda q: -q.length)
        k = 0
        for q in J[:2]:
            q = shapely.LineString(f(np.asarray(q.coords)))
            sz = 11 if mn else 8.6
            k = P.along(
                q,
                n,
                "medium" if mn else "sans",
                sz,
                "#1a1a1a",
                0.015,
                gap=0.75 if not mn else 0.9,
                limit=0.16,
            ) or P.along(
                q, n, "medium" if mn else "sans", sz * 0.86, "#1a1a1a", 0, gap=0.5, limit=0.4
            )
            if k:
                break
        if not k:
            miss.append(n)
    if M:
        marks(p, [m for m in M if m not in own], 1.7)
        marks(p, own, 3.1)
    P.draw(p)
    p.line(G.exterior, f)
    p.stroke("#1a1a1a", 0.28, dash=[1.6, 1.1], cap="butt")
    c.restore()
    c.rectangle(ox, oy, w, h)
    p.stroke("#1a1a1a", 0.35, cap="square")
    return miss


def small(p, ox, oy, w, k, kind, shades=None, labels=True):
    """the whole city at 1:k thousand"""
    b = L["city"].bounds
    h = (b[3] - b[1]) / k

    def f(c):
        return np.c_[(c[:, 0] - b[0]) / k, (b[3] - c[:, 1]) / k]

    c = p.c
    c.save()
    c.translate(ox, oy)
    city = L["city"]
    for g in L["water"]:
        q = g.intersection(city) if g.area > 3e4 else None
        if q is not None:
            for z in polys(q):
                p.poly(z.simplify(20), f)
    p.fill("#cfdde4")
    if kind == "flow":
        for q, _, _ in L["main"]:
            p.line(q.simplify(10), f)
        p.stroke("#2e2e2e", 0.07)
        for ch in FLOWS:
            r = strips(ch, lambda F: 0 * F[:, 0], lambda F: np.maximum(F[:, 0], 60), 1 / 2000.0, k)
            if r is not None:
                p.ring(f(r).tolist())
                c.close_path()
        p.fill("#2e2e2e", 1, False)
    else:
        p.poly(city.simplify(25), f)
        p.fill("#f3f2f0")
        for g in L["water"]:
            if g.area > 3e4:
                for z in polys(g.intersection(city)):
                    p.poly(z.simplify(20), f)
        p.fill("#cfdde4")
        for _code, g, st, n in L["areas"]:
            for z in polys(g):
                p.poly(z.simplify(12), f)
            p.fill(shades[st] if n else "#f3f2f0")
        for _, g, _, _ in L["areas"]:
            for z in polys(g):
                p.line(z.simplify(12).exterior, f)
        p.stroke("#ffffff", 0.14)
    p.line(city.simplify(25).exterior, f)
    p.stroke("#1a1a1a", 0.22)
    c.restore()
    return h, f
