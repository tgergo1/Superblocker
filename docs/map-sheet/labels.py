"""Finds a free place for every name on the city map, in map millimetres, for both languages."""

import math
from collections import Counter, defaultdict

import numpy as np
import shapely
from PIL import Image, ImageDraw
from shapely.ops import linemerge

import paths
from base import X0, Y0, H, W, load, tr
from city import FH, FW, PANELS, K, L, strips
from draw import PT, width
from inset import locator
from strip import FLOWS, SC, delta

R = 5  # raster cells per mm


def f(c):
    return np.c_[(c[:, 0] - X0) / K, FH - (c[:, 1] - Y0) / K]


def P2(x, y):
    return ((x - X0) / K, FH - (y - Y0) / K)


S = paths.load(paths.RUN / "streets.pkl")
BK = paths.load(paths.RUN / "book.json")

wkb = shapely.from_wkb
hard = np.zeros((int(FH * R) + 1, int(FW * R) + 1), bool)
band = np.zeros_like(hard)

im = Image.new("1", (hard.shape[1], hard.shape[0]))
d = ImageDraw.Draw(im)
for ch in FLOWS:
    r = strips(ch, lambda F: 0 * F[:, 0], lambda F: np.abs(delta(F)), SC, K)
    if r is not None:
        d.polygon([tuple(q) for q in (f(r) * R).tolist()], fill=1)
for q, _, _ in L["main"]:
    d.line([tuple(z) for z in (f(np.asarray(q.coords)) * R).tolist()], fill=1, width=2)
band |= np.asarray(im)
im = Image.new("1", (hard.shape[1], hard.shape[0]))
d = ImageDraw.Draw(im)
for x, y, *_ in L["closures"]:
    a, b = P2(x, y)
    d.rectangle([(a - 0.55) * R, (b - 0.55) * R, (a + 0.55) * R, (b + 0.55) * R], fill=1)
cl = np.asarray(im).copy()
im = Image.new("1", (hard.shape[1], hard.shape[0]))
d = ImageDraw.Draw(im)
for p in L["water"]:
    d.polygon([tuple(q) for q in (f(np.asarray(p.exterior.coords)) * R).tolist()], fill=1)
wat = np.asarray(im).copy()
for x, y, w, h in PANELS:
    hard[int(y * R) : int((y + h) * R), int(x * R) : int((x + w) * R)] = True
x, y, w, h = locator()
for a in np.arange(0, 1, 0.002):
    for q in ((x + w * a, y), (x + w * a, y + h), (x, y + h * a), (x + w, y + h * a)):
        i, j = int(q[1] * R), int(q[0] * R)
        hard[i - 2 : i + 3, j - 2 : j + 3] = True


def look(A, pts):
    i = np.round(pts * R).astype(int)
    ok = (i[:, 0] >= 0) & (i[:, 1] >= 0) & (i[:, 0] < A.shape[1]) & (i[:, 1] < A.shape[0])
    v = np.ones(len(i), bool)
    v[ok] = A[i[ok, 1], i[ok, 0]]
    return v


def grid(cx, cy, w, h, an=0, pad=0.3):
    x = np.arange(-w / 2 - pad, w / 2 + pad + 0.01, 0.35)
    y = np.arange(-h / 2 - pad, h / 2 + pad + 0.01, 0.35)
    X, Y = np.meshgrid(x, y)
    c, s = math.cos(an), math.sin(an)
    return np.c_[(cx + X * c - Y * s).ravel(), (cy + X * s + Y * c).ravel()]


def take(pts):
    i = np.round(pts * R).astype(int)
    ok = (i[:, 0] >= 0) & (i[:, 1] >= 0) & (i[:, 0] < hard.shape[1]) & (i[:, 1] < hard.shape[0])
    i = i[ok]
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            hard[
                np.clip(i[:, 1] + a, 0, hard.shape[0] - 1),
                np.clip(i[:, 0] + b, 0, hard.shape[1] - 1),
            ] = True


out = []
missed = []
CAP = 0.66


def spot(
    x,
    y,
    lines,
    font,
    size,
    ink,
    track=0,
    reach=6,
    anchor=False,
    kind="",
    wb=1.0,
    wc=0.35,
    ww=0,
    lead=1.05,
    limit=0.45,
    step=0.7,
    halo=0.3,
):
    """puts a (multi-line) name near a point where it hides the least"""
    w = max(width(t, font, size, track) for t in lines)
    h = size * PT * (CAP + lead * (len(lines) - 1))
    best = None
    if anchor:  # beside a small symbol: eight positions
        g = 1.75
        c = [
            (g + w / 2, 0),
            (-g - w / 2, 0),
            (0, -g - h / 2),
            (0, g + h / 2),
            (g + w / 2, -g - h / 3),
            (g + w / 2, g + h / 3),
            (-g - w / 2, -g - h / 3),
            (-g - w / 2, g + h / 3),
        ]
        c = [(a, b, 0.03 * i) for i, (a, b) in enumerate(c)]
    else:
        c = [
            (r * math.cos(t), r * 0.7 * math.sin(t), 0.035 * r)
            for r in np.arange(0, reach + 0.01, step)
            for t in (np.linspace(0, 2 * math.pi, max(1, int(r * 5)), endpoint=False) if r else [0])
        ]
    for a, b, cost in c:
        p = grid(x + a, y + b, w, h)
        if (
            x + a - w / 2 < 2
            or x + a + w / 2 > FW - 2
            or y + b - h / 2 < 2
            or y + b + h / 2 > FH - 2
        ):
            continue
        if look(hard, p).any():
            continue
        q = cost + wb * look(band, p).mean() + wc * look(cl, p).mean() + ww * look(wat, p).mean()
        if best is None or q < best[0]:
            best = (q, x + a, y + b)
    if best is None or best[0] > limit:
        missed.append((kind, lines, best and round(best[0], 2)))
        return None
    q, cx, cy = best
    take(grid(cx, cy, w, h))
    out.append(
        dict(
            t="spot",
            kind=kind,
            x=cx,
            y=cy - h / 2 + size * PT * CAP,
            lines=lines,
            font=font,
            size=size,
            ink=ink,
            track=track,
            lead=lead,
            halo=halo,
        )
    )
    return cx, cy


def along(
    line,
    t,
    font,
    size,
    ink,
    track=0,
    kind="road",
    side=True,
    gap=0.45,
    every=130,
    maxn=3,
    turn=55,
    off=None,
    halo=0.3,
    limit=0.12,
    prefer=None,
):
    """puts a name along a line (mm), beside whatever is drawn on it"""
    w = width(t, font, size, track)
    h = size * PT * CAP
    P = np.asarray(line.simplify(0.12).coords)
    L_ = line.length
    done = []
    if w * 1.05 > L_:
        return 0
    ln = shapely.LineString(P)
    L_ = ln.length
    cand = []
    for s in np.arange(w / 2 + 0.3, L_ - w / 2 - 0.3, max(1.2, L_ / 400)):
        z = np.linspace(s - w / 2, s + w / 2, max(4, int(w / 1.2) + 1))
        q = np.array([ln.interpolate(v).coords[0] for v in z])
        v = np.diff(q, axis=0)
        a = np.unwrap(np.arctan2(v[:, 1], v[:, 0]))
        bend = math.degrees(np.ptp(a))
        if bend > turn or (np.abs(np.diff(a)) > math.radians(24)).any():
            continue
        cand.append(
            (
                bend / 90
                + (abs(s - L_ / 2) / L_ * 0.25 if prefer is None else abs(s / L_ - prefer) * 3),
                s,
                q,
            )
        )
    cand.sort(key=lambda c: c[0])
    n = 0
    tries = 0
    for _c, s, q in cand:
        if n >= maxn:
            break
        if any(abs(s - o) < every for o in done):
            continue
        tries += 1
        if tries > 160:
            break
        if q[-1, 0] < q[0, 0]:
            q = q[::-1]
        v = np.gradient(q, axis=0)
        v /= np.hypot(*v.T)[:, None]
        nr = np.c_[v[:, 1], -v[:, 0]]  # points up on the page
        best = None
        for sg in (1, -1) if side else (0,):
            for o in (
                (np.arange(h / 2 + gap, h / 2 + gap + 5.2, 0.4) if side else [0])
                if off is None
                else [off]
            ):
                m = q + nr * sg * o
                g = np.concatenate(
                    [grid(*m[i], 1.2, h, math.atan2(v[i, 1], v[i, 0]), 0.12) for i in range(len(m))]
                )
                if look(hard, g).any():
                    continue
                if m.min() < 1.5 or m[:, 0].max() > FW - 1.5 or m[:, 1].max() > FH - 1.5:
                    continue
                k = (
                    (look(band, g).mean() if side else 0)
                    + 0.3 * look(cl, g).mean()
                    + 0.03 * (o - h / 2)
                )
                if best is None or k < best[0]:
                    best = (k, m, g)
        if best is None or best[0] > limit:
            continue
        k, m, g = best
        take(g)
        done.append(s)
        n += 1
        a, b = m[0] - (m[1] - m[0]), m[-1] + (m[-1] - m[-2])
        out.append(
            dict(
                t="along",
                kind=kind,
                pts=np.r_[[a], m, [b]].tolist(),
                text=t,
                font=font,
                size=size,
                ink=ink,
                track=track,
                halo=halo,
            )
        )
    return n


def joined(ls):
    m = linemerge(list(ls))
    return sorted(getattr(m, "geoms", [m]), key=lambda q: -q.length)


def mm(g):
    return shapely.transform(g, f)


# --- districts
circ = {k: shapely.maximum_inscribed_circle(g, tolerance=30) for k, g in L["districts"].items()}
AT = {"V": (650400, 240000), "I": (649300, 239350)}
for k in L["districts"]:
    x, y = P2(*(AT.get(k) or circ[k].coords[0]))
    spot(
        x,
        y,
        [k],
        "semi",
        30 if k not in ("V", "I", "VI", "VII") else 20,
        "#2e2e2e",
        0.02,
        14,
        kind="district",
        wb=1.1,
        limit=0.8,
        step=1.2,
        ww=0.4,
        halo=0.5,
    )
# --- river
w = load("water")
du = [
    mm(tr(wkb(r["geometry"])).intersection(FR0))
    for r in w
    if (r["names"] or {}).get("primary") == "Duna"
    and "Line" in shapely.from_wkb(r["geometry"]).geom_type
    for FR0 in [shapely.box(X0, Y0, X0 + W, Y0 + H)]
]
dl = [q for g in du for q in getattr(g, "geoms", [g]) if q.geom_type == "LineString"]
J = joined(dl)
print("Danube lines", [round(q.length) for q in J[:6]])
for pr, sz in ((0.13, 34), (0.5, 21), (0.84, 34)):
    along(
        shapely.LineString(np.asarray(J[0].simplify(6).segmentize(3).coords)),
        "Duna",
        "waterbig",
        sz,
        "#4f7388",
        0.22,
        "river",
        False,
        maxn=1,
        turn=70,
        prefer=pr,
        halo=0,
        limit=9,
    )
rs = [
    mm(tr(wkb(r["geometry"])))
    for r in w
    if (r["names"] or {}).get("primary") in ("Ráckevei (Soroksári)-Duna", "Ráckevei-Duna-észak")
    and "Line" in shapely.from_wkb(r["geometry"]).geom_type
]
if rs:
    j = joined([q for g in rs for q in getattr(g, "geoms", [g])])[0]
    along(
        shapely.LineString(np.asarray(j.simplify(1.5).segmentize(2).coords)),
        "Ráckevei (Soroksári)-Duna",
        "water",
        9.5,
        "#4f7388",
        0.06,
        "river",
        False,
        maxn=1,
        turn=80,
        halo=0,
        limit=9,
        prefer=0.42,
    )
# --- towns around
inside = L["city"]
pop = {
    (r["names"]["primary"]): r
    for r in load("div")
    if r["subtype"] == "locality" and r["class"] in ("town", "village")
}
for n, r in sorted(pop.items(), key=lambda q: -(q[1]["population"] or 0)):
    p = tr(wkb(r["geometry"]))
    if inside.contains(p):
        continue
    x, y = P2(p.x, p.y)
    if 4 < x < FW - 4 and 4 < y < FH - 4:
        spot(
            x,
            y,
            [n],
            "medium",
            12.5 if (r["population"] or 0) > 25000 else 10.5,
            "#6b6660",
            0.03,
            9,
            kind="town",
            wb=0.3,
            limit=0.6,
        )
# --- stations and airport
ST = {
    "Budapest-Keleti": "Keleti pályaudvar",
    "Budapest-Nyugati": "Nyugati pályaudvar",
    "Budapest-Déli": "Déli pályaudvar",
    "Budapest-Kelenföld": "Kelenföld",
    "Ferencváros": "Ferencváros",
    "Rákosrendező": "Rákosrendező",
    "Kőbánya-Kispest": "Kőbánya-Kispest",
    "Rákospalota-Újpest": "Rákospalota-Újpest",
    "Óbuda": "Óbuda",
    "Rákos": "Rákos",
    "Angyalföld": "Angyalföld",
}
inf = load("infra")
sy = []
for r in inf:
    n = (r["names"] or {}).get("primary")
    if r["class"] == "railway_station" and n in ST:
        p = tr(wkb(r["geometry"])).centroid
        x, y = P2(p.x, p.y)
        sy.append((x, y))
        take(grid(x, y, 1.2, 1.2))
        if n in ("Budapest-Keleti", "Budapest-Nyugati", "Budapest-Déli", "Budapest-Kelenföld"):
            spot(x, y, [ST[n]], "semi", 7.2, "#1a1a1a", 0.01, 9, kind="station", wb=0.8, limit=0.9)
        elif 0:
            pass
        else:
            spot(
                x,
                y,
                [ST[n]],
                "medium",
                6.4,
                "#1a1a1a",
                0.01,
                5,
                kind="station",
                anchor=True,
                limit=0.5,
            )
    if r["class"] == "international_airport":
        p = tr(wkb(r["geometry"])).centroid
        x, y = P2(p.x, p.y)
        spot(
            x,
            y,
            ["Liszt Ferenc", "nemzetközi repülőtér"],
            "medium",
            10,
            "#4a4a4a",
            0.02,
            16,
            kind="airport",
        )
# --- quarters
off = {q for n in BK["neighbourhoods"] for q in n["quarters"]}
seen = set()
D = [
    r
    for r in load("div")
    if r["subtype"] in ("macrohood", "neighborhood") and r["names"]["primary"] in off
]
use = load("use")
for r in sorted(
    D,
    key=lambda r: (
        0
        if r["names"]["primary"]
        in (
            "Belváros",
            "Lipótváros",
            "Terézváros",
            "Erzsébetváros",
            "Józsefváros",
            "Ferencváros",
            "Vár",
            "Víziváros",
            "Újlipótváros",
            "Angyalföld",
            "Óbuda",
            "Újpest",
            "Rákospalota",
            "Wekerletelep",
            "Lágymányos",
            "Kelenföld",
        )
        else 1
    ),
):
    n = r["names"]["primary"]
    p = tr(wkb(r["geometry"]))
    if n in seen or not inside.contains(p) or n in ("Margitsziget", "Városliget", "Népliget"):
        continue
    seen.add(n)
    x, y = P2(p.x, p.y)
    a = n.replace("-lakótelep", "-\nlakótelep").split("\n") if len(n) > 16 else [n]
    if len(a) == 1 and len(n) > 15 and "-" in n:
        i = n.rfind("-") + 1
        a = [n[:i], n[i:]]
    elif len(a) == 1 and len(n) > 15 and " " in n:
        i = n.rfind(" ")
        a = [n[:i], n[i + 1 :]]
    spot(
        x,
        y,
        a,
        "semi",
        8.6,
        "#2b2b2b",
        0.035,
        11,
        kind="quarter",
        wb=1.0,
        wc=0.5,
        ww=0.5,
        limit=0.52,
    ) or spot(
        x,
        y,
        a,
        "semi",
        7.2,
        "#2b2b2b",
        0.01,
        12,
        kind="quarter",
        wb=1.0,
        wc=0.3,
        ww=0.5,
        limit=0.62,
    )
# --- main roads
G = defaultdict(list)
KD = defaultdict(Counter)
RK = {"motorway": 5, "trunk": 4, "primary": 3, "secondary": 2, "tertiary": 1}
for q, k, n in L["main"]:
    if n and not k.endswith("_link") and "autópálya" not in n:
        G[n].append(mm(q))
        KD[n][k] += q.length


def spine(ls):
    """one line per street: carriageways closer than 1.2 mm count once"""
    J = joined(ls)
    keep = []
    for q in J:
        if (
            keep
            and q.intersection(shapely.union_all([z.buffer(1.3) for z in keep])).length
            > 0.6 * q.length
        ):
            continue
        keep.append(q)
    return keep


order = sorted(G, key=lambda n: (-RK[KD[n].most_common(1)[0][0]], -sum(q.length for q in G[n])))
bridges = [n for n in order if n.endswith("híd") and sum(q.length for q in G[n]) > 9]
roads = {}
for n in bridges + [n for n in order if n not in bridges]:
    k = RK[KD[n].most_common(1)[0][0]]
    sz = {5: 7.4, 4: 7.4, 3: 7.4, 2: 6.8, 1: 6.0}[k]
    tot = 0
    if n in bridges:
        for q in spine(G[n])[:1]:
            tot += along(q, n, "medium", 6.2, "#1a1a1a", 0, "bridge", maxn=1, limit=0.5)
    else:
        for q in spine(G[n])[:4]:
            a = along(
                q,
                n,
                "medium" if k >= 2 else "sans",
                sz,
                "#1a1a1a",
                0.012,
                "road",
                maxn=2 if q.length > 150 else 1,
            )
            tot += a
            if not a and q.length > 8:
                a = along(
                    q,
                    n,
                    "medium" if k >= 2 else "sans",
                    max(5.4, sz - 1.2),
                    "#1a1a1a",
                    0,
                    "road",
                    maxn=1,
                    limit=0.25,
                )
                tot += a
            if not a and not tot and q.length > 7.5:
                Z = np.asarray(q.simplify(0.4).coords)
                u = Z[0] - Z[1]
                v = Z[-1] - Z[-2]
                q = shapely.LineString(
                    np.r_[
                        [Z[0] + u / np.hypot(*u) * 3],
                        np.asarray(q.coords),
                        [Z[-1] + v / np.hypot(*v) * 3],
                    ]
                )
            if not a and not tot and q.length > 9:
                tot += along(
                    q,
                    n,
                    "medium" if k >= 2 else "sans",
                    5.6,
                    "#1a1a1a",
                    0,
                    "road",
                    maxn=1,
                    limit=1.5,
                    gap=-1.1,
                )
    roads[n] = tot
print(
    "main-road names",
    len(roads),
    "placed",
    sum(v > 0 for v in roads.values()),
    "labels",
    sum(roads.values()),
)
print("not placed", [n for n, v in roads.items() if not v and sum(q.length for q in G[n]) > 12])
# --- parks, islands, lakes
GR = "#4c6a3c"
for r in use:
    n = (r["names"] or {}).get("primary")
    if n in (
        "Városliget",
        "Népliget",
        "Új Köztemető",
        "Farkasréti temető",
        "Fiumei úti sírkert",
        "Kincsem Park",
        "Óbudai-sziget",
        "Margit-sziget",
        "Megyeri temető",
        "Kozma utcai zsidó temető",
        "Népsziget park",
    ):
        g = tr(wkb(r["geometry"]))
        if g.area < 18e4:
            continue
        c = shapely.maximum_inscribed_circle(shapely.make_valid(g), tolerance=20).coords[0]
        x, y = P2(*c)
        n = n.replace("Margit-sziget", "Margitsziget").replace("Népsziget park", "Népsziget")
        spot(
            x,
            y,
            n.split(" ", 1) if " " in n and n != "Népsziget" else [n],
            "water",
            9 if g.area > 9e5 else 7.6,
            GR,
            0.03,
            8,
            kind="park",
            limit=0.6,
        )
lk = {
    "Naplás-tó",
    "Omszk-tó",
    "Lupa-tó",
    "Kavicsos-tó",
    "Feneketlen-tó",
    "Lágymányosi-öböl",
    "Merzse-mocsár",
    "Kána-tó",
    "Petróleum-öböl",
}
for r in w:
    n = (r["names"] or {}).get("primary")
    if n in lk and "Poly" in wkb(r["geometry"]).geom_type:
        lk.discard(n)
        g = tr(wkb(r["geometry"]))
        x, y = P2(g.centroid.x, g.centroid.y)
        if 5 < x < FW - 5 and 5 < y < FH - 5:
            spot(x, y, [n], "water", 6.8, "#4f7388", 0.02, 7, kind="lake", limit=0.6)
for r in load("land"):
    if r["class"] in ("island", "islet") and (r["names"] or {}).get("primary") in (
        "Molnár-sziget",
        "Háros-sziget",
        "Hunyadi-sziget",
        "Szentendrei-sziget",
    ):
        g = tr(wkb(r["geometry"])).centroid
        x, y = P2(g.x, g.y)
        if 5 < x < FW - 5 and 5 < y < FH - 5:
            spot(x, y, [r["names"]["primary"]], "water", 7, GR, 0.02, 7, kind="island", limit=0.6)
# --- hills
pk = []
for r in sorted(
    [r for r in load("land") if r["class"] in ("peak", "hill") and r["names"] and r["elevation"]],
    key=lambda r: -r["elevation"],
):
    p = tr(wkb(r["geometry"])).centroid
    x, y = P2(p.x, p.y)
    n = r["names"]["primary"]
    inn = inside.buffer(600).contains(p)
    if not (4 < x < FW - 4 and 4 < y < FH - 4) or r["elevation"] < (130 if inn else 330):
        continue
    if any(math.hypot(x - a, y - b) < (9 if inn else 20) for a, b in pk):
        continue
    if look(hard, grid(x, y, 1.4, 1.4)).any():
        continue
    take(grid(x, y, 1.2, 1.2))
    if spot(
        x,
        y,
        [f"{n} {r['elevation']}"],
        "water",
        6.6,
        "#6d5f45",
        0.01,
        4,
        anchor=True,
        kind="hill",
        limit=0.4,
    ):
        pk.append((x, y))
SYM = dict(stations=sy, hills=pk)
paths.save(dict(labels=out, sym=SYM), paths.DATA / "labels.json")
print(Counter(o["kind"] for o in out))
print("missed", missed)
