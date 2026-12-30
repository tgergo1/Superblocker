"""Ground layers in the Hungarian national grid (EOV, metres), clipped to the frame of the city map."""

from multiprocessing import Pool

import numpy as np
import pyproj
import shapely
from shapely import from_wkb, make_valid

import paths

X0, Y0, W, H = 640210.0, 222460.0, 32040.0, 30080.0
FR = shapely.box(X0 - 200, Y0 - 200, X0 + W + 200, Y0 + H + 200)
T = pyproj.Transformer.from_crs(4326, 23700, always_xy=True)


def tr(g):
    return shapely.transform(g, lambda c: np.array(T.transform(c[:, 0], c[:, 1])).T)


def load(n):
    return paths.load(paths.DATA / f"{n}.pkl")


def polys(g):
    if g.geom_type == "Polygon":
        return [g]
    return [p for q in getattr(g, "geoms", []) for p in polys(q)]


def tile(a):
    box, gs = a
    u = shapely.union_all(shapely.buffer(gs, 1.6, join_style="mitre")).buffer(
        -1.6, join_style="mitre"
    )
    u = u.simplify(1.3).intersection(box)
    return [p for p in polys(u) if p.area > 35]


if __name__ == "__main__":
    b = load("build")
    g = from_wkb(np.array([r["geometry"] for r in b], dtype=object))
    g = tr(g)
    g = make_valid(g)
    g = g[shapely.intersects(g, FR)]
    g = g[shapely.area(g) > 30]
    print("buildings", len(g))
    paths.save(g, paths.DATA / "build_eov.pkl")
    tree = shapely.STRtree(g)
    jobs = []
    S = 1000
    for x in np.arange(FR.bounds[0], FR.bounds[2], S):
        for y in np.arange(FR.bounds[1], FR.bounds[3], S):
            bx = shapely.box(x, y, x + S, y + S)
            i = tree.query(bx)
            if len(i):
                jobs.append((bx, g[i]))
    with Pool(4) as p:
        r = [q for part in p.imap_unordered(tile, jobs, 8) for q in part]
    print("merged", len(r), "points", sum(shapely.get_num_coordinates(q) for q in r))
    paths.save(r, paths.DATA / "l_build.pkl")
