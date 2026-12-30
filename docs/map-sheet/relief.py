"""Hill shading and contours from the Copernicus 30 m model, smoothed.

The model includes roofs and tree tops."""

import numpy as np
import rasterio
import shapely
from matplotlib.figure import Figure
from rasterio.merge import merge
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy.ndimage import gaussian_filter, grey_opening

import paths
from base import X0, Y0, H, W

a, t = merge(
    [rasterio.open(paths.DATA / f"N47_00_E0{i}.tif") for i in (18, 19)],
    bounds=(18.8, 47.28, 19.46, 47.69),
)
R = 10.0
m = 600
w, h = int((W + 2 * m) / R), int((H + 2 * m) / R)
z = np.zeros((h, w), "float32")
reproject(
    a[0],
    z,
    src_transform=t,
    src_crs="EPSG:4326",
    dst_transform=from_origin(X0 - m, Y0 + H + m, R, R),
    dst_crs="EPSG:23700",
    resampling=Resampling.cubic,
)
g = grey_opening(z, size=(7, 7))  # takes roofs and single trees off
b = gaussian_filter(g, 12)
gy, gx = np.gradient(b, R)
st = np.clip((np.hypot(gx, gy) - 0.035) / 0.07, 0, 1)
st = gaussian_filter(st, 6)
s = st * gaussian_filter(g, 3.6) + (1 - st) * b  # finer where it is steep, calm on the plain
gy, gx = np.gradient(s, R)
ex = 1.7


def light(az, alt):
    az, alt = np.radians(az), np.radians(alt)
    lx, ly, lz = np.cos(alt) * np.sin(az), np.cos(alt) * np.cos(az), np.sin(alt)
    n = np.sqrt((ex * gx) ** 2 + (ex * gy) ** 2 + 1)
    return (-ex * gx * lx + ex * gy * ly + lz) / n


f = np.sin(np.radians(45))
sh = 0.65 * light(315, 45) + 0.2 * light(275, 45) + 0.15 * light(355, 45)
dark = np.clip((f - sh) / f - 0.02, 0, 1)
k = int(m / R)
dark = dark[k:-k, k:-k]
np.save(paths.DATA / "shade.npy", dark.astype("float32"))
print("z", s.min(), s.max(), "dark", np.percentile(dark, [50, 90, 99, 100]))

c = gaussian_filter(g, 7)
x = X0 - m + R / 2 + np.arange(w) * R
y = Y0 + H + m - R / 2 - np.arange(h) * R
cs = Figure().subplots().contour(x, y, c, levels=np.arange(120, 560, 20))
out = []
fr = shapely.box(X0, Y0, X0 + W, Y0 + H)
for lv, seg in zip(cs.levels, cs.allsegs, strict=False):
    for q in seg:
        if len(q) < 8:
            continue
        line = shapely.LineString(q)
        if line.length < 700:
            continue
        line = line.simplify(2.5).intersection(fr)
        for p in getattr(line, "geoms", [line]):
            if p.geom_type == "LineString" and p.length > 150:
                out.append((int(lv), p))
paths.save(out, paths.DATA / "contours.pkl")
print(len(out), sum(shapely.get_num_coordinates(p) for _, p in out))
