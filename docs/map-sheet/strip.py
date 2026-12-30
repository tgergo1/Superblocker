"""Change of traffic on main roads, averaged over 200 m of road.

Otherwise single short links would stand out."""

import numpy as np

from city import FL

CARS = 300.0  # cars in the peak hour per mm of band
SC = 1 / CARS


def smooth(ch, half=200.0):
    length = np.array([max(1.0, np.hypot(*np.diff(p, axis=0).T).sum()) for p in ch["pts"]])
    s = np.cumsum(length) - length / 2
    F = ch["flow"].astype(float)
    G = F.copy()
    for i in range(len(length)):
        w = np.maximum(0, 1 - np.abs(s - s[i]) / half) * length
        w[i] = max(w[i], length[i])
        G[i] = (w[:, None] * F).sum(0) / w.sum()
    c = dict(ch)
    c["flow"] = G
    return c


FLOWS = [smooth(c) for c in FL]


def delta(F):
    d = F[:, 1] - F[:, 0]
    return np.where(np.abs(d) < 15, 0, d)
