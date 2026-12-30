"""Free places for names on a small map; the same rules as labels.py."""

import math

import numpy as np
import shapely
from PIL import Image, ImageDraw

from draw import PT, width


class Placer:
    R = 5
    CAP = 0.66

    def __init__(s, w, h):
        s.w, s.h = w, h
        s.hard = np.zeros((int(h * s.R) + 1, int(w * s.R) + 1), bool)
        s.band = np.zeros_like(s.hard)
        s.out = []

    def ras(s, fn):
        im = Image.new("1", (s.hard.shape[1], s.hard.shape[0]))
        fn(ImageDraw.Draw(im))
        return np.asarray(im).copy()

    def look(s, A, pts):
        i = np.round(pts * s.R).astype(int)
        ok = (i[:, 0] >= 0) & (i[:, 1] >= 0) & (i[:, 0] < A.shape[1]) & (i[:, 1] < A.shape[0])
        v = np.ones(len(i), bool)
        v[ok] = A[i[ok, 1], i[ok, 0]]
        return v

    def grid(s, cx, cy, w, h, an=0, pad=0.3):
        x = np.arange(-w / 2 - pad, w / 2 + pad + 0.01, 0.35)
        y = np.arange(-h / 2 - pad, h / 2 + pad + 0.01, 0.35)
        X, Y = np.meshgrid(x, y)
        c, q = math.cos(an), math.sin(an)
        return np.c_[(cx + X * c - Y * q).ravel(), (cy + X * q + Y * c).ravel()]

    def take(s, pts):
        i = np.round(pts * s.R).astype(int)
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                s.hard[
                    np.clip(i[:, 1] + a, 0, s.hard.shape[0] - 1),
                    np.clip(i[:, 0] + b, 0, s.hard.shape[1] - 1),
                ] = True

    def along(
        s,
        line,
        t,
        font,
        size,
        ink,
        track=0,
        gap=0.5,
        every=90,
        maxn=1,
        turn=45,
        halo=0.3,
        limit=0.12,
        far=4.5,
        edge=2.0,
        sides=(1, -1),
    ):
        w = width(t, font, size, track)
        h = size * PT * s.CAP
        P = np.asarray(line.simplify(0.15).coords)
        ln = shapely.LineString(P)
        T = ln.length
        done = []
        cand = []
        if w * 1.02 > T:
            return 0
        for m in np.arange(w / 2 + 0.2, T - w / 2 - 0.2, max(1.2, T / 300)):
            z = np.linspace(m - w / 2, m + w / 2, max(4, int(w / 1.2) + 1))
            q = np.array([ln.interpolate(v).coords[0] for v in z])
            v = np.diff(q, axis=0)
            a = np.unwrap(np.arctan2(v[:, 1], v[:, 0]))
            b = math.degrees(np.ptp(a))
            if (
                b <= turn
                and q.min() > edge
                and q[:, 0].max() < s.w - edge
                and q[:, 1].max() < s.h - edge
            ):
                cand.append((b / 90 + abs(m - T / 2) / T * 0.25, m, q))
        n = 0
        for _c, m, q in sorted(cand, key=lambda c: c[0]):
            if n >= maxn:
                break
            if any(abs(m - o) < every for o in done):
                continue
            if q[-1, 0] < q[0, 0]:
                q = q[::-1]
            v = np.gradient(q, axis=0)
            v /= np.hypot(*v.T)[:, None]
            nr = np.c_[v[:, 1], -v[:, 0]]
            best = None
            for sg in sides:
                for o in np.arange(h / 2 + gap, h / 2 + gap + far, 0.4):
                    k_ = q + nr * sg * o
                    g = np.concatenate(
                        [
                            s.grid(*k_[i], 1.2, h, math.atan2(v[i, 1], v[i, 0]), 0.12)
                            for i in range(len(k_))
                        ]
                    )
                    if s.look(s.hard, g).any():
                        continue
                    k = s.look(s.band, g).mean() + 0.03 * (o - h / 2)
                    if best is None or k < best[0]:
                        best = (k, k_, g)
            if best is None or best[0] > limit:
                continue
            k, k_, g = best
            s.take(g)
            done.append(m)
            n += 1
            a, b = k_[0] - (k_[1] - k_[0]), k_[-1] + (k_[-1] - k_[-2])
            s.out.append((np.r_[[a], k_, [b]], t, font, size, ink, track, halo))
        return n

    def draw(s, p):
        for P, t, font, size, ink, track, halo in s.out:
            p.curve(
                P,
                t,
                font,
                size,
                ink,
                track,
                halo="#ffffff" if halo else None,
                hw=halo or 0.3,
                up=-size * PT * 0.33,
            )
