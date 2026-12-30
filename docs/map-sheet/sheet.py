"""The whole sheet: ``python sheet.py en`` or ``python sheet.py hu``."""

import sys

import cairo

import inset
import mainmap
import paths
from city import FW, PAL, PANELS, L
from draw import PT, Page, width
from inset import IH, IW
from strip import CARS
from words import EN, HU

lang = sys.argv[1]
T = {"en": EN, "hu": HU}[lang]
RED, BLUE, INK, GREY = PAL["more"], PAL["less"], "#1a1a1a", "#5a5a5a"
p = Page(
    str(paths.OUT / paths.SHEETS[lang]),
    841,
    1189,
    {
        cairo.PDFMetadata.TITLE: T["meta_title"],
        cairo.PDFMetadata.AUTHOR: T["author"],
        cairo.PDFMetadata.CREATOR: "Superblocker",
    },
)
c = p.c
OX, OY = 20, 20
mainmap.draw(p, OX, OY, inset.locator())


def panel(b):
    x, y, w, h = b
    c.rectangle(OX + x, OY + y, w, h)
    p.fill("#ffffff")
    c.move_to(OX + x, OY + y if y > 1 else OY)
    c.rectangle(OX + x, OY + y, w, h)
    p.stroke(INK, 0.35, cap="square")


for b in PANELS:
    panel(b)
# --- title
x, y, w, h = PANELS[0]
x += OX + 11
y += OY
size = 90
while max(width(t, "semi", size, -0.012) for t in T["title"]) > w - 22:
    size -= 1
ty = y + 12 + size * PT * 0.66
for t in T["title"]:
    p.text(x - size * PT * 0.045, ty, t, "semi", size, INK, track=-0.012)
    ty += size * PT * 1.02
ty = ty - size * PT * 1.02 + 15
end = p.para(x, ty, w - 22, T["lead"], "sans", 17, 22.5, INK, "bold")
print("lead ends", end - y, "of", h)
# --- legend
x, y, w, h = PANELS[1]
x += OX + 8
y += OY
W_ = w - 16


def sample(y, col):  # widths to scale
    xx = x
    for n, s in zip((150, 300, 600, 1200), T["cars"], strict=False):
        c.rectangle(xx, y - n / CARS / 2, 19, n / CARS)
        p.fill(col)
        p.text(xx + 9.5, y + 5.4, s, "sans", 10, INK, "c")
        xx += 21.5
    return xx


LS = 11.4
yy = y + 11.5
p.text(x, yy, T["L_more"], "semi", LS + 0.8)
sample(yy + 5.2, RED)
yy += 18.5
p.text(x, yy, T["L_less"], "semi", LS + 0.8)
sample(yy + 5.2, BLUE)
yy += 20


def item(draw, t, yy):
    draw(x, yy - 1.15)
    return p.para(x + 21, yy, W_ - 21, t, "sans", LS, 14.6, INK) + 1.5


def ln(col, w_, dash=None):
    def d(x, y):
        c.move_to(x, y)
        c.line_to(x + 17, y)
        p.stroke(col, w_, cap="butt", dash=dash)

    return d


def mk(k):
    def d(x, y):
        ln(BLUE, 0.3)(x, y)
        mainmap.marks(p, [(x + 8.5, y, 1, 0, k)], 2.2)

    return d


yy = item(ln(BLUE, 0.3), T["L_cut"], yy)


def mr(x, y):
    ln("#6f6f6f", 0.3)(x, y)


yy = item(mr, T["L_main"], yy)
yy = item(mk("bollards"), T["L_boll"], yy)
yy = item(mk("bus gate"), T["L_bus"], yy)
yy = item(mk("resident gate"), T["L_res"], yy)


def lc(x, y):
    c.rectangle(x + 4, y - 2, 9, 4)
    p.stroke(INK, 0.45, cap="butt")


yy = item(lc, T["L_loc"], yy)
y2 = yy
ln(INK, 0.4, [3.2, 0.8, 0.45, 0.8])(x, yy - 1.15)
p.text(x + 21, yy, T["L_city"], "sans", LS)
hx = x + W_ / 2 + 2
ln("#6b6b6b", 0.2, [0.9, 0.5])(hx, yy - 1.15)
p.text(hx + 21, yy, T["L_dist"], "sans", LS)
yy += 6.65
for i in range(3):
    ln("#8c8c8c", 0.12)(x, yy - 1.5 + i * 0.35)
c.rectangle(x + 7.6, yy - 2.0, 1.7, 1.7)
p.ink("#ffffff")
c.fill_preserve()
p.stroke(INK, 0.35)
p.text(x + 21, yy, T["L_rail"], "sans", LS)
yy += 6.65


def hl(x, y):
    for i in (-1, 1):
        c.move_to(x, y + i * 0.9)
        c.curve_to(x + 5, y + i * 0.9 - 1.2, x + 11, y + i * 0.9 + 1.2, x + 17, y + i * 0.9 - 0.4)
    p.stroke(PAL["contour"], 0.13)
    p.ring([(x + 8.5, y - 1.1), (x + 9.6, y + 0.8), (x + 7.4, y + 0.8)])
    c.close_path()
    p.fill("#6d5f45")


yy = item(hl, T["L_hill"], yy)
yy += 1.5
yy = p.para(x, yy, W_, T["warn"], "sansit", LS, 14.6, INK, "semi")
# scale bar and north
sy = y + h - 9
for i in range(4):
    c.rectangle(x + i * 25, sy, 25, 1.5)
    p.fill(INK if i % 2 == 0 else "#ffffff")
    c.rectangle(x + i * 25, sy, 25, 1.5)
    p.stroke(INK, 0.22, cap="butt")
for i in range(5):
    p.text(
        x + i * 25,
        sy - 1.6,
        str(i) + (" " + T["km"] if i == 4 else ""),
        "sans",
        8.6,
        INK,
        "c" if i < 4 else "l" if False else "c",
    )
p.text(x + 112, sy + 1.7, T["scale"], "semi", 11)
nx = x + W_ - 4
p.ring([(nx, sy - 10), (nx + 2.3, sy + 1.5), (nx, sy - 0.6), (nx - 2.3, sy + 1.5)])
c.close_path()
p.fill(INK)
p.text(nx, sy - 11.6, T["north"], "semi", 10, INK, "c")
print("legend ends", yy - y, "scale at", sy - y)
# --- one neighbourhood
HB = 791
TOP = 803
HS = 23


def head(x, t, s=None, w=None):
    a = p.text(x, HB, t, "semi", HS, INK, track=-0.004)
    if s:
        p.text(x + a + 5, HB, s, "sans", 11, GREY)


head(OX, T["H1"])
p.text(OX, HB + 7, T["S1"], "sans", 12.5, GREY)
x2 = OX + IW + 10
for xx, plan, t in ((OX, False, T["C1a"]), (x2, True, T["C1b"])):
    print("names left out", len(inset.neighbourhood(p, xx, TOP, IW, IH, plan)))
    p.para(xx, TOP + IH + 7.8, IW - 6, t, "sans", 14, 18.8, INK, "bold")
# --- two small maps of the city
RX = x2 + IW + 14
RW = OX + FW - RX
SW = (RW - 10) / 2
k = L["city"].bounds
k = 225.0
ST = {1: "#0b2f5c", 2: "#2c6cb5", 3: "#86b1dc", 4: "#cfe0f0"}
p.text(RX, HB, T["H2"], "semi", HS, INK, track=-0.004)
h_, fm = inset.small(p, RX, TOP, SW, k, "flow")
X3 = RX + SW + 10
p.text(X3, HB, T["H3"], "semi", HS, INK, track=-0.004)
inset.small(p, X3, TOP, SW, k, "stage", ST)
cy = TOP + h_ + 6
p.para(RX, cy, SW - 4, T["C2"], "sans", 12, 16, INK)
yy = cy
for i, t in enumerate(T["C3"]):
    col = [ST[1], ST[2], ST[3], ST[4], "#f3f2f0"][i]
    c.rectangle(X3, yy - 2.7, 6, 3.3)
    p.fill(col)
    if i == 4:
        c.rectangle(X3, yy - 2.7, 6, 3.3)
        p.stroke("#b5b2ad", 0.15)
    p.text(X3 + 8.5, yy, (f"{i + 1}.  " if i < 4 else "") + t, "sans", 12, INK)
    yy += 5.9
# --- table
ty = yy + 13
p.text(RX, ty, T["H4"], "semi", HS, INK, track=-0.004)
ty += 9


def rule(y, w=0.18, col=INK):
    c.move_to(RX, y)
    c.line_to(RX + RW, y)
    p.stroke(col, w, cap="butt")


FS = 13.2
RH = 8.05
c1, c2, c3 = RX + RW * 0.545, RX + RW * 0.765, RX + RW
rule(ty - 5.2, 0.45)
p.text(RX, ty, T["T1"], "semi", FS)
for cx, t in zip((c1, c2, c3), T["cols"], strict=False):
    p.text(cx, ty, t, "semi", FS - 0.8, INK, "r")
rule(ty + 2.3, 0.18)
ty += RH + 0.4
TN = {"tnum": True}
for r in T["R1"]:
    p.text(RX, ty, r[0], "sans", FS)
    p.text(c1, ty, r[1], "sans", FS, INK, "r", feat=TN)
    for cx, a, b in ((c2, r[2], r[3]), (c3, r[4], r[5])):
        if b:
            p.text(cx, ty, b, "semi", FS, INK, "r", feat=TN)
            p.text(cx - 15, ty, a, "sans", FS, INK, "r", feat=TN)
        else:
            p.text(cx, ty, a, "semi", FS, INK, "r", feat=TN)
    rule(ty + 2.2, 0.1, "#9a9a9a")
    ty += RH
ty += 3.6
rule(ty - 5.2, 0.45)
p.text(RX, ty, T["T2"], "semi", FS)
p.text(c2, ty, T["cols2"][0], "semi", FS - 0.8, INK, "r")
p.text(c3, ty, T["cols2"][1], "semi", FS - 0.8, INK, "r")
rule(ty + 2.3, 0.18)
ty += RH + 0.4
for a, b, d in T["R2"]:
    p.text(RX, ty, a, "sans", FS)
    p.text(c2, ty, b, "sans", FS, INK, "r", feat=TN)
    p.text(c3, ty, d, "semi", FS, INK, "r", feat=TN)
    rule(ty + 2.2, 0.1, "#9a9a9a")
    ty += RH
ty += 1.2
ty = p.para(
    RX, ty, RW, "**" + T["T3"] + ".** " + T["air"] + " " + T["fewer"], "sans", 12, 16, INK, "semi"
)
print("table ends", ty, "maps end", TOP + IH)
# --- sources
yb = 1151
c.move_to(OX, yb - 6.2)
c.line_to(OX + FW, yb - 6.2)
p.stroke(INK, 0.35, cap="butt")
e = p.para(OX, yb, FW, T["src"], "sans", 9.4, 12.6, GREY, "semi")
p.text(OX + FW, 1170, T["sign"], "semi", 9.6, INK, "r")
print("sources end", e)
p.done()
