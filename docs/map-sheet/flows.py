"""Main-road traffic as strips beside the centre line, on the right-hand side of each direction."""

from collections import defaultdict

import numpy as np
import shapely

import paths
from base import T

D = paths.load(paths.RUN / "links.pkl")
m = np.nonzero(D["is_main"])[0]
X, Y = T.transform(np.array(D["lon"]), np.array(D["lat"]))
tail, head = np.array(D["tail"]), np.array(D["head"])
geo = {}
for e in m:
    c = D["coords"][e]
    if c is None:
        p = np.array([(X[tail[e]], Y[tail[e]]), (X[head[e]], Y[head[e]])])
    else:
        c = np.array(c)
        p = np.array(T.transform(c[:, 0], c[:, 1])).T
        if np.hypot(*(p[0] - (X[tail[e]], Y[tail[e]]))) > np.hypot(
            *(p[-1] - (X[tail[e]], Y[tail[e]]))
        ):
            p = p[::-1]
    geo[e] = p[np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 0.05]]
geo = {e: p for e, p in geo.items() if len(p) > 1}


def heading(p, end, d=25):
    q = p if end else p[::-1]
    s = 0
    i = len(q) - 1
    while i > 0 and s < d:
        s += np.hypot(*(q[i] - q[i - 1]))
        i -= 1
    v = q[-1] - q[i]
    v = v / np.hypot(*v)
    return v if end else -v


hs = {e: heading(p, False) for e, p in geo.items()}
he = {e: heading(p, True) for e, p in geo.items()}
outs = defaultdict(list)
ins = defaultdict(list)
for e in geo:
    outs[tail[e]].append(e)
    ins[head[e]].append(e)


def score(e, f):
    return (
        hs[f] @ he[e]
        + (0.25 if D["name"][e] and D["name"][e] == D["name"][f] else 0)
        - (3 if head[f] == tail[e] else 0)
    )


nx = {}
for v in outs:
    pairs = sorted(((score(e, f), e, f) for e in ins[v] for f in outs[v]), reverse=True)
    a = set()
    b = set()
    for s, e, f in pairs:
        if s < 0.55:
            break
        if e in a or f in b:
            continue
        nx[e] = f
        a.add(e)
        b.add(f)
pv = {f: e for e, f in nx.items()}
chains = []
seen = set()
for e in list(geo):
    if e in seen:
        continue
    s = e
    while s in pv and pv[s] != e:
        s = pv[s]
    c = []
    while s is not None and s not in seen:
        c.append(s)
        seen.add(s)
        s = nx.get(s)
    chains.append(c)
print("links", len(geo), "chains", len(chains))
out = []
for c in chains:
    P = []
    F = []
    for e in c:
        p = shapely.LineString(geo[e]).simplify(2.5)
        p = np.array(p.coords)
        P.append(p)
        F.append((D["base_flows"][e], D["plan_flows"][e], D["resp_flows"][e]))
    out.append(
        {
            "links": c,
            "pts": P,
            "flow": np.array(F),
            "name": [D["name"][e] for e in c],
            "kind": [D["highway"][e] for e in c],
        }
    )
paths.save(out, paths.DATA / "flows.pkl")
