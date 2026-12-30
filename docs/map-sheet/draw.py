"""Drawing helpers: cairo PDF in millimetres, text shaped with HarfBuzz so that kerning and real text are kept."""

import math
import os
import re

import cairo
import numpy as np
import pymupdf
import uharfbuzz as hb

import paths

MM = 72 / 25.4
PT = 25.4 / 72
_hb = {}
_cf = {}


def _font(n):
    if n not in _hb:
        f = hb.Font(hb.Face(hb.Blob.from_file_path(paths.FONTS / f"{n}.ttf")))
        _hb[n] = (f, f.face.upem)
        _cf[n] = cairo.ToyFontFace("Sheet" + n)
    return _hb[n]


def shape(t, font, size, track=0, feat=None):
    """glyphs as (id, x, y, cluster) in mm and the width; size in points"""
    f, u = _font(font)
    if not t:
        return [], 0
    b = hb.Buffer()
    b.add_str(t)
    b.guess_segment_properties()
    hb.shape(f, b, {"liga": track == 0, "clig": track == 0, **(feat or {})})
    k = size * PT / u
    x = 0
    out = []
    for i, p in zip(b.glyph_infos, b.glyph_positions, strict=False):
        out.append((i.codepoint, x + p.x_offset * k, -p.y_offset * k, i.cluster))
        x += p.x_advance * k + track * size * PT
    return out, x - track * size * PT


def width(t, font, size, track=0, feat=None):
    return shape(t, font, size, track, feat)[1]


def rgb(c):
    return tuple(int(c[i : i + 2], 16) / 255 for i in (1, 3, 5))


class Page:
    def __init__(s, path, w, h, meta=None):
        s.path = path
        s.s = cairo.PDFSurface(path, w * MM, h * MM)
        s.s.restrict_to_version(cairo.PDFVersion.VERSION_1_6) if hasattr(
            cairo.PDFVersion, "VERSION_1_6"
        ) else None
        for k, v in (meta or {}).items():
            s.s.set_metadata(k, v)
        s.c = cairo.Context(s.s)
        s.c.scale(MM, MM)
        s.w, s.h = w, h
        o = cairo.FontOptions()
        o.set_hint_style(cairo.HINT_STYLE_NONE)
        o.set_hint_metrics(cairo.HINT_METRICS_OFF)
        s.c.set_font_options(o)

    def ink(s, c, a=1):
        s.c.set_source_rgba(*rgb(c), a)

    def ring(s, p):
        if len(p) < 2:
            return
        c = s.c
        c.move_to(*p[0])
        for q in p[1:]:
            c.line_to(*q)

    def poly(s, g, f):
        """adds a shapely polygon to the path; f turns map metres into page mm"""
        for r in (g.exterior, *g.interiors):
            s.ring(f(np.asarray(r.coords)[:-1]).tolist())
            s.c.close_path()

    def line(s, g, f):
        for q in g.geoms if hasattr(g, "geoms") else [g]:
            if q.geom_type in ("LineString", "LinearRing") and not q.is_empty:
                s.ring(f(np.asarray(q.coords)[:, :2]).tolist())
            elif hasattr(q, "geoms"):
                s.line(q, f)

    def fill(s, c, a=1, even=True):
        s.ink(c, a)
        s.c.set_fill_rule(cairo.FILL_RULE_EVEN_ODD if even else cairo.FILL_RULE_WINDING)
        s.c.fill()

    def stroke(s, c, w, a=1, cap="round", dash=None):
        s.ink(c, a)
        s.c.set_line_width(w)
        s.c.set_line_cap({"round": 1, "butt": 0, "square": 2}[cap])
        s.c.set_line_join(cairo.LINE_JOIN_ROUND)
        s.c.set_dash(dash or [])
        s.c.stroke()
        s.c.set_dash([])

    def _show(s, t, g, font, size, ink, halo, hw, a=1):
        c = s.c
        _font(font)
        c.set_font_face(_cf[font])
        c.set_font_size(size * PT)
        G = [cairo.Glyph(i, x, y) for i, x, y, _ in g]
        if halo:
            c.new_path()
            c.glyph_path(G)
            s.stroke(halo, hw * 2)
            c.new_path()
        s.ink(ink, a)
        # clusters: characters behind each glyph, so that text can be searched and copied
        cl = [k for *_, k in g]
        n = len(t)
        B = [len(q.encode()) for q in t]
        C = []
        i = 0
        while i < len(g):
            j = i + 1
            while j < len(g) and cl[j] == cl[i]:
                j += 1
            e = cl[j] if j < len(g) else n
            C.append(cairo.TextCluster(sum(B[cl[i] : e]), j - i))
            i = j
        c.show_text_glyphs(t, G, C, 0) if t else None

    def text(
        s,
        x,
        y,
        t,
        font="sans",
        size=9,
        ink="#1a1a1a",
        align="l",
        track=0,
        halo=None,
        hw=0.35,
        angle=0,
        feat=None,
        a=1,
    ):
        g, w = shape(t, font, size, track, feat)
        c = s.c
        c.save()
        c.translate(x, y)
        if angle:
            c.rotate(math.radians(angle))
        c.translate({"l": 0, "c": -w / 2, "r": -w}[align], 0)
        s._show(t, g, font, size, ink, halo, hw, a)
        c.restore()
        return w

    def curve(s, P, t, font, size, ink, track=0, halo=None, hw=0.3, start=None, up=0):
        """text set along a line P (mm), centred or from a distance; the line must already read left to right"""
        g, w = shape(t, font, size, track)
        P = np.asarray(P)
        d = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        o = (d[-1] - w) / 2 if start is None else start
        adv = [g[i + 1][1] - g[i][1] if i + 1 < len(g) else w - g[i][1] for i in range(len(g))]
        M = []
        for (i, x, y, k), q in zip(g, adv, strict=False):
            m = o + x + q / 2
            e = max(0.5, size * PT * 0.35)
            A = [np.interp(m - e, d, P[:, j]) for j in (0, 1)]
            B = [np.interp(m + e, d, P[:, j]) for j in (0, 1)]
            Z = [np.interp(m, d, P[:, j]) for j in (0, 1)]
            M.append((i, math.atan2(B[1] - A[1], B[0] - A[0]), Z, q, y, k))
        for ps in (0, 1) if halo else (1,):
            for i, an, Z, q, y, k in M:
                s.c.save()
                s.c.translate(*Z)
                s.c.rotate(an)
                s._show(
                    t[k] if ps else "",
                    [(i, -q / 2, y - up, 0)],
                    font,
                    size,
                    ink,
                    halo if not ps else None,
                    hw,
                ) if ps else s._halo(i, -q / 2, y - up, font, size, halo, hw)
                s.c.restore()
        return w

    def _halo(s, i, x, y, font, size, halo, hw):
        _font(font)
        s.c.set_font_face(_cf[font])
        s.c.set_font_size(size * PT)
        s.c.new_path()
        s.c.glyph_path([cairo.Glyph(i, x, y)])
        s.stroke(halo, hw * 2)

    def para(
        s, x, y, w, t, font="serif", size=11, lead=None, ink="#1a1a1a", bold="serifb", hyph=None
    ):
        """ragged-right paragraph; **bold** allowed; returns the y after the last line"""
        lead = (lead or size * 1.32) * PT
        toks = []
        b = False
        for part in t.replace("**", "\x00").split("\x00"):
            for i, wd in enumerate(part.split(" ")):
                if i:
                    toks.append(" ")
                if wd:
                    toks.append((wd, b))
            b = not b
        words = []
        cur = []
        for k in [*toks, " "]:
            if k == " ":
                if cur:
                    words.append(cur)
                    cur = []
            else:
                cur.append(k)
        sp = width(" ", font, size)
        lines = [[]]
        lw = 0

        def W(q):
            return sum(width(a, bold if z else font, size) for a, z in q)

        for q in words:
            ww = W(q)
            if lines[-1] and lw + sp + ww > w:
                lines.append([])
                lw = 0
            lw += (sp if lines[-1] else 0) + ww
            lines[-1].append(q)
        for L in lines:
            cx = x
            run = ""
            rb = None
            seq = []
            for i, q in enumerate(L):
                if i:
                    seq.append((" ", seq[-1][1] if seq else False))
                seq += q
            for a_, z in [*seq, (None, None)]:
                if z != rb or a_ is None:
                    if run:
                        cx += s.text(cx, y, run, bold if rb else font, size, ink)
                    run = ""
                    rb = z
                if a_:
                    run += a_
            y += lead
        return y

    def done(s):
        """closes the file and shortens it: cairo writes a thousandth of a point"""
        s.s.finish()
        with pymupdf.open(s.path) as pdf:
            for xref in pdf[0].get_contents():
                pdf.update_stream(xref, PATH.sub(shorter, pdf.xref_stream(xref)))
            pdf.save(s.path + ".tmp", garbage=1, deflate=True)
        os.replace(s.path + ".tmp", s.path)


PATH = re.compile(rb"((?:-?[\d.]+\s+){2,6})(m|l|c|re)(?=\s)")


def shorter(match):
    """the numbers of one path step in hundredths of a point, 0.004 mm"""
    numbers = (b"%.2f" % float(value) for value in match[1].split())
    short = (value.rstrip(b"0").rstrip(b".") for value in numbers)
    return b" ".join(b"0" if value == b"-0" else value for value in short) + b" " + match[2]
