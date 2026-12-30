"""Shared data, colours and measures of the city map."""

import numpy as np

import paths
from base import H, W

L = paths.load(paths.DATA / "layers.pkl")
BU = paths.load(paths.DATA / "l_build.pkl")
FL = paths.load(paths.DATA / "flows.pkl")
CO = paths.load(paths.DATA / "contours.pkl")
SH = np.load(paths.DATA / "shade.npy")
K = 40.0  # metres per mm, 1:40 000
FW, FH = W / K, H / K
# Parts of the map kept free for the title and the legend: x, y, width, height in mm.
PANELS = [(511, 0, 290, 112), (611, 606, 190, 146)]
PAL = dict(
    water="#dbe5ea",
    wline="#7f9aa8",
    wood="#e6ebdf",
    park="#dfe8d5",
    build="#cdc8c0",
    buildfar="#e3e0db",
    contour="#b9a98c",
    more="#d3232a",
    less="#1f5fa8",
)


def strips(ch, a, b, scale, S):
    """polygons between the offsets a(flow) and b(flow) to the right of a chain"""
    P = np.concatenate(ch["pts"])
    n = [len(p) for p in ch["pts"]]
    F = np.repeat(ch["flow"], n, axis=0)
    P = P / S
    keep = np.r_[True, np.hypot(*np.diff(P, axis=0).T) > 1e-4]
    idx = np.cumsum(keep) - 1
    Q = P[keep]
    if len(Q) < 2:
        return None
    d = np.diff(Q, axis=0)
    d /= np.hypot(*d.T)[:, None]
    nr = np.c_[d[:, 1], -d[:, 0]]
    m = np.r_[nr[:1], nr[:-1] + nr[1:], nr[-1:]]
    q = np.hypot(*m.T)
    q[q < 0.2] = 0.2
    m /= q[:, None]
    k = np.ones(len(Q))
    k[1:-1] = np.clip(1 / np.maximum((m[1:-1] * nr[1:]).sum(1), 0.3), 1, 1.6)
    m = m * k[:, None]
    A = P + m[idx] * (a(F) * scale)[:, None]
    B = P + m[idx] * (b(F) * scale)[:, None]
    return np.r_[A, B[::-1]] * S
