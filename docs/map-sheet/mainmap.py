"""The city map at 1:40 000. Drawn with its top left corner at (ox, oy) mm on the page."""

import math

import cairo
import numpy as np
import shapely
from PIL import Image

import paths
from base import X0, Y0, H, W, polys
from city import BU, CO, FH, FW, PAL, SH, K, L, strips
from draw import MM, PT
from strip import FLOWS, SC, delta

A = PAL


def f(c):
    return np.c_[(c[:, 0] - X0) / K, FH - (c[:, 1] - Y0) / K]


def shade(p, w, h, k=1.0):
    im = (np.clip(SH * k * 0.72, 0, 0.5) * 255).astype("uint8")
    im = np.asarray(Image.fromarray(im).resize((3204 * 5 // 4, 3008 * 5 // 4), Image.BICUBIC))
    a = im / 255.0
    arr = np.zeros((*im.shape, 4), "uint8")
    arr[..., 3] = im
    arr[..., 2], arr[..., 1], arr[..., 0] = 0x3C * a, 0x3A * a, 0x34 * a
    buf = arr.copy(order="C")
    s = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, arr.shape[1], arr.shape[0])
    c = p.c
    c.save()
    c.scale(w / arr.shape[1], h / arr.shape[0])
    c.set_source_surface(s, 0, 0)
    c.paint()
    c.restore()
    p.keep = [*getattr(p, "keep", []), buf]


def shapes(p, gs, col, a=1, f=f):
    for g in gs:
        p.poly(g, f)
    p.fill(col, a)


def lining(p):
    """water lines: parallel to the bank, wider apart and thinner towards the middle"""
    u = [g for g in L["water"] if g.area > 2.5e4]
    for d, w in ((14, 0.13), (34, 0.115), (60, 0.1), (93, 0.085), (134, 0.075), (184, 0.065)):
        for g in u:
            q = g.buffer(-d, quad_segs=6).simplify(1.5)
            for r in polys(q):
                for ring in (r.exterior, *r.interiors):
                    p.line(ring, f)
        p.stroke(A["wline"], w)


def draw(p, ox, oy, frame):
    c = p.c
    c.save()
    c.translate(ox, oy)
    c.rectangle(0, 0, FW, FH)
    c.clip()
    p.ink("#ffffff")
    c.paint()
    shapes(p, L["wood"], A["wood"])
    shapes(p, L["park"], A["park"])
    shade(p, FW, FH)
    for q in (100, 20):
        for lv, g in CO:
            if (lv % 100 == 0) == (q == 100):
                p.line(g, f)
        p.stroke(A["contour"], 0.13 if q == 100 else 0.065)
    dry = shapely.union_all([g.buffer(5) for g in L["water"] if g.area > 2e4])
    shapely.prepare(dry)
    for g in L["streams"]:
        r = g.difference(dry)
        if r.length > 250:
            p.line(r, f)
    p.stroke("#9db6c3", 0.13)
    shapes(p, L["water"], A["water"])
    lining(p)
    city = L["city"]
    shapely.prepare(city)
    hit = np.array([city.intersects(g) for g in BU])
    corner = np.array([ox, oy])

    def coarse(c):
        """to a tenth of a point, 1.4 m in the city: the houses are most of the file"""
        return np.round((f(c) + corner) * MM, 1) / MM - corner

    shapes(p, [g for g, h in zip(BU, hit, strict=True) if not h], A["buildfar"], f=coarse)
    shapes(p, [g for g, h in zip(BU, hit, strict=True) if h], A["build"], f=coarse)
    for g in L["runway"]:
        p.poly(g, f)
    p.fill("#d9d9d6")
    for k, w in (
        ("tertiary", 0.16),
        ("secondary", 0.22),
        ("primary", 0.3),
        ("trunk", 0.42),
        ("motorway", 0.42),
    ):
        for q, h in L["far"]:
            if h == k:
                p.line(q, f)
        p.stroke("#b9b4ac", w)
    for q in L["rail"]:
        p.line(q, f)
    p.stroke("#8c8c8c", 0.085)
    # neighbouring towns step back
    out = shapely.box(X0, Y0, X0 + W, Y0 + H).difference(city)
    shapes(p, polys(out), "#ffffff", 0.38)
    for g in L["districts"].values():
        p.line(
            g.exterior
            if g.geom_type == "Polygon"
            else max(polys(g), key=lambda q: q.area).exterior,
            f,
        )
    p.stroke("#6b6b6b", 0.16, dash=[0.9, 0.5], cap="butt")
    p.line(city.exterior, f)
    p.stroke("#1a1a1a", 1.5, 0.13)
    p.line(city.exterior, f)
    p.stroke("#1a1a1a", 0.32, dash=[3.2, 0.8, 0.45, 0.8], cap="butt")
    for q in L["cut"]:
        p.line(q, f)
    p.stroke(A["less"], 0.2)
    for q, _, _ in L["main"]:
        p.line(q, f)
    p.stroke("#ffffff", 0.62)
    for q, _, _ in L["main"]:
        p.line(q, f)
    p.stroke("#6f6f6f", 0.24)
    for sg, col in ((-1, A["less"]), (1, A["more"])):
        for ch in FLOWS:
            r = strips(
                ch, lambda F: 0 * F[:, 0], lambda F, sg=sg: np.maximum(sg * delta(F), 0), SC, K
            )
            if r is not None:
                p.ring(f(r).tolist())
                c.close_path()
        p.fill(col, 1, False)
    for ch in FLOWS:
        for q, v in zip(ch["pts"], delta(ch["flow"]), strict=False):
            if abs(v) >= 40:
                p.ring(f(q).tolist())
    p.stroke("#ffffff", 0.09)
    marks(p, [(*f(np.array([[x, y]]))[0], dx, dy, k) for x, y, dx, dy, k, n, st in L["closures"]])
    J = paths.load(paths.DATA / "labels.json")
    for x, y in J["sym"]["stations"]:
        c.rectangle(x - 0.55, y - 0.55, 1.1, 1.1)
    p.ink("#ffffff")
    c.fill_preserve()
    p.stroke("#1a1a1a", 0.28)
    for x, y in J["sym"]["hills"]:
        p.ring([(x, y - 0.62), (x + 0.6, y + 0.45), (x - 0.6, y + 0.45)])
        c.close_path()
    p.fill("#6d5f45")
    for o in J["labels"]:
        if o["t"] == "along":
            p.curve(
                o["pts"],
                o["text"],
                o["font"],
                o["size"],
                o["ink"],
                o["track"],
                halo="#ffffff" if o["halo"] else None,
                hw=o["halo"] or 0.3,
                up=-o["size"] * PT * 0.33,
            )
        else:
            for i, t in enumerate(o["lines"]):
                p.text(
                    o["x"],
                    o["y"] + i * o["size"] * PT * o["lead"],
                    t,
                    o["font"],
                    o["size"],
                    o["ink"],
                    "c",
                    o["track"],
                    "#ffffff",
                    o["halo"],
                )
    c.rectangle(*frame)
    p.stroke("#ffffff", 1.3)
    c.rectangle(*frame)
    p.stroke("#1a1a1a", 0.5, cap="butt")
    c.restore()
    # frame with the kilometre grid of EOV
    c.rectangle(ox, oy, FW, FH)
    p.stroke("#1a1a1a", 0.35, cap="square")
    for e in range(math.ceil(X0 / 2000) * 2, int((X0 + W) / 1000) + 1, 2):
        x = ox + (e * 1000 - X0) / K
        for y0, s in ((oy, -1), (oy + FH, 1)):
            c.move_to(x, y0)
            c.line_to(x, y0 + 1.6 * s)
        p.stroke("#1a1a1a", 0.2, cap="butt")
        p.text(x, oy - 2.4, str(e), "sans", 6.2, "#5a5a5a", "c")
        p.text(x, oy + FH + 4.2, str(e), "sans", 6.2, "#5a5a5a", "c")
    for n in range(math.ceil(Y0 / 2000) * 2, int((Y0 + H) / 1000) + 1, 2):
        y = oy + FH - (n * 1000 - Y0) / K
        for x0, s in ((ox, -1), (ox + FW, 1)):
            c.move_to(x0, y)
            c.line_to(x0 + 1.6 * s, y)
        p.stroke("#1a1a1a", 0.2, cap="butt")
        p.text(ox - 2.2, y, str(n), "sans", 6.2, "#5a5a5a", "c", angle=-90)
        p.text(ox + FW + 2.2, y, str(n), "sans", 6.2, "#5a5a5a", "c", angle=90)


def marks(p, M, s=1.0):
    """bollards: a bar across the street; bus gate: ring; resident gate: open square"""
    c = p.c
    w = 0.56 * s
    for col, lw in (("#ffffff", 0.5 * s), ("#111111", 0.25 * s)):
        for x, y, dx, dy, k in M:
            if k == "bollards":
                c.move_to(x + dy * w, y + dx * w)
                c.line_to(x - dy * w, y - dx * w)
        p.stroke(col, lw, cap="butt")
    for x, y, _, _, k in M:
        if k == "bus gate":
            c.new_sub_path()
            c.arc(x, y, 0.52 * s, 0, 7)
        elif k != "bollards":
            c.rectangle(x - 0.48 * s, y - 0.48 * s, 0.96 * s, 0.96 * s)
    p.ink("#ffffff")
    c.fill_preserve()
    p.stroke("#111111", 0.24 * s)
