"""Generate the cover image for each project listing card.

One shared visual language for every cover:
  * warm paper background, no text
  * one dark "subject" mark (INK)
  * amber for the key finding
  * blues for everything else

Each project gets its own motif function below. Shapes are illustrative
(deterministic, seeded) rather than plotted data; the chart on the page is the
evidence, the cover is the invitation.

Run from the repo root:  python scripts/make_covers.py
Writes projects/<slug>/cover.svg
"""
from __future__ import annotations

import math
import random
from pathlib import Path

W, H = 1200, 675
PAPER = "#f1ece2"
INK = "#1f2a37"
BLUE = "#3b6ea5"
LIGHT = "#9bb7d4"
PALE = "#c9d6e4"
AMBER = "#e8a33d"
RED = "#c0504d"

ROOT = Path(__file__).resolve().parents[1]


def svg(body: str, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
        f'width="{W}" height="{H}" role="img" aria-label="{title}">\n'
        f'<rect width="{W}" height="{H}" fill="{PAPER}"/>\n{body}\n</svg>\n'
    )


def circle(x, y, r, fill, extra=""):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{fill}" {extra}/>'


# ---------------------------------------------------------------------------
# Motifs
# ---------------------------------------------------------------------------

def plastic_exports() -> str:
    """One origin, arcs to destinations that keep shifting: the old route fades,
    the new main route is amber."""
    ox, oy = 230, 470
    parts = []
    flows = [  # (end x, end y, width, colour, opacity, lift)
        (1010, 170, 46, RED, 0.25, 140),     # China & Hong Kong: the route that closed
        (1050, 310, 30, LIGHT, 1.0, 170),    # other Asia
        (1000, 430, 58, AMBER, 1.0, 150),    # Türkiye: today's main route
        (900, 560, 18, BLUE, 1.0, 60),       # EU
        (760, 610, 8, PALE, 1.0, -40),       # rest of world
    ]
    for ex, ey, w, col, op, lift in flows:
        cx = (ox + ex) / 2
        cy = min(oy, ey) - lift
        parts.append(
            f'<path d="M{ox} {oy} Q{cx:.0f} {cy:.0f} {ex} {ey}" fill="none" '
            f'stroke="{col}" stroke-width="{w}" stroke-linecap="round" opacity="{op}"/>'
        )
        parts.append(circle(ex, ey, w * 0.55 + 6, col, f'opacity="{op}"'))
    parts.append(circle(ox, oy, 38, INK))
    return svg("\n".join(parts), "Arcs of plastic waste leaving one origin for shifting destinations")


def waste_operators() -> str:
    """Many small operator names on the left converge on a few parent groups."""
    rng = random.Random(11)
    groups = [(960, 190, 70, INK), (1010, 360, 50, AMBER), (950, 515, 38, BLUE)]
    parts = []
    dots = []
    for i in range(46):
        x = rng.uniform(110, 430)
        y = rng.uniform(70, 605)
        g = groups[rng.choices([0, 1, 2], weights=[5, 3, 2])[0]]
        dots.append((x, y, rng.uniform(5, 11), g))
    for x, y, r, (gx, gy, gr, _) in dots:
        c1 = x + (gx - x) * 0.55
        parts.append(
            f'<path d="M{x:.0f} {y:.0f} C{c1:.0f} {y:.0f} {c1:.0f} {gy} {gx - gr} {gy}" '
            f'fill="none" stroke="{LIGHT}" stroke-width="2.2" opacity="0.8"/>'
        )
    for x, y, r, _ in dots:
        parts.append(circle(x, y, r, BLUE))
    for gx, gy, gr, col in groups:
        parts.append(circle(gx, gy, gr, col))
    return svg("\n".join(parts), "Many small operators converging on a few parent groups")


def party_funding() -> str:
    """One very large donor beside a field of small ones."""
    rng = random.Random(5)
    parts = [circle(370, 345, 205, AMBER)]
    placed = []
    while len(placed) < 150:
        x = rng.uniform(640, 1130)
        y = rng.uniform(55, 620)
        r = rng.choice([4, 5, 6, 7, 9, 12])
        if all(math.hypot(x - px, y - py) > r + pr + 6 for px, py, pr in placed):
            placed.append((x, y, r))
    for i, (x, y, r) in enumerate(placed):
        parts.append(circle(x, y, r, BLUE if r < 9 else INK if i % 5 == 0 else BLUE))
    parts.append(circle(590, 120, 24, INK))
    parts.append(circle(615, 560, 16, LIGHT))
    return svg("\n".join(parts), "One large donor circle beside many small donor dots")


def party_funding_companies() -> str:
    """A register of numbers: most check out, some don't match, one is missing."""
    rng = random.Random(3)
    cols, rows, size, gap = 18, 9, 44, 14
    x0 = (W - (cols * size + (cols - 1) * gap)) / 2
    y0 = (H - (rows * size + (rows - 1) * gap)) / 2
    parts = []
    for r in range(rows):
        for c in range(cols):
            x = x0 + c * (size + gap)
            y = y0 + r * (size + gap)
            u = rng.random()
            if u < 0.035:
                parts.append(f'<rect x="{x:.0f}" y="{y:.0f}" width="{size}" height="{size}" rx="6" fill="{AMBER}"/>')
            elif u < 0.045:
                parts.append(
                    f'<rect x="{x + 3:.0f}" y="{y + 3:.0f}" width="{size - 6}" height="{size - 6}" rx="5" '
                    f'fill="none" stroke="{INK}" stroke-width="5"/>'
                    f'<path d="M{x + 13:.0f} {y + 13:.0f} L{x + size - 13:.0f} {y + size - 13:.0f} '
                    f'M{x + size - 13:.0f} {y + 13:.0f} L{x + 13:.0f} {y + size - 13:.0f}" '
                    f'stroke="{INK}" stroke-width="5" stroke-linecap="round"/>'
                )
            else:
                fill = PALE if rng.random() < 0.8 else LIGHT
                parts.append(f'<rect x="{x:.0f}" y="{y:.0f}" width="{size}" height="{size}" rx="6" fill="{fill}"/>')
    return svg("\n".join(parts), "A grid of registration numbers, a few flagged as wrong or missing")


def hero() -> str:
    """Site emblem: scattered data (left) is shaped into an ordered grid (middle)
    and resolves into one decision (amber, right). Square, for the home page."""
    S = 600
    rng = random.Random(21)
    parts = [f'<rect width="{S}" height="{S}" rx="28" fill="{PAPER}"/>']
    gx0, gy0, size, gap, rows, cols = 248, 168, 26, 14, 7, 3
    row_y = [gy0 + r * (size + gap) + size / 2 for r in range(rows)]
    grid_right = gx0 + cols * size + (cols - 1) * gap
    target = (468, 300, 66)
    # lines from grid rows to the decision
    for y in row_y:
        c1 = grid_right + 50
        parts.append(f'<path d="M{grid_right + 6} {y:.0f} C{c1} {y:.0f} {c1} {target[1]} {target[0] - target[2]} {target[1]}" '
                     f'fill="none" stroke="{LIGHT}" stroke-width="3"/>')
    # scattered dots and their lines into the grid
    dots = []
    while len(dots) < 30:
        x, y, r = rng.uniform(62, 180), rng.uniform(110, 490), rng.choice([5, 6, 8, 10, 12])
        if all(math.hypot(x - a, y - b) > r + c + 8 for a, b, c in dots):
            dots.append((x, y, r))
    for x, y, r in dots:
        ty = min(row_y, key=lambda v: abs(v - y))
        parts.append(f'<path d="M{x:.0f} {y:.0f} C{x + 45:.0f} {y:.0f} {gx0 - 45} {ty:.0f} {gx0 - 6} {ty:.0f}" '
                     f'fill="none" stroke="{PALE}" stroke-width="2"/>')
    for x, y, r in dots:
        parts.append(circle(x, y, r, BLUE if r >= 8 else LIGHT))
    for r_i in range(rows):
        for c in range(cols):
            fill = BLUE if (r_i + c) % 3 == 0 else LIGHT
            parts.append(f'<rect x="{gx0 + c * (size + gap)}" y="{gy0 + r_i * (size + gap)}" width="{size}" height="{size}" rx="5" fill="{fill}"/>')
    parts.append(circle(*target, AMBER))
    parts.append(circle(target[0], target[1], 14, INK))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}" role="img" '
            f'aria-label="Scattered data points shaped into an ordered grid and resolved into one decision">\n'
            + "\n".join(parts) + "\n</svg>\n")


def grid_constraints() -> str:
    """Power held back north of a dashed boundary (pale, with stopped flows), and
    expensive replacement power to the south (blues, one large amber)."""
    rng = random.Random(7)
    parts = []
    # boundary: a gently sloping dashed line, like B6 across the country
    y_at = lambda x: 300 - (x - 100) * 0.08  # noqa: E731
    # northern generation: many pale dots, flows that stop at the boundary
    north = []
    while len(north) < 34:
        x, y, r = rng.uniform(140, 1080), rng.uniform(50, 230), rng.choice([7, 9, 11, 14, 18])
        if y < y_at(x) - 50 and all(math.hypot(x - a, y - b) > r + c + 10 for a, b, c in north):
            north.append((x, y, r))
    for x, y, r in north:
        stop = y_at(x) - 16
        if r >= 11:
            parts.append(f'<path d="M{x:.0f} {y + r + 4:.0f} L{x:.0f} {stop:.0f}" stroke="{PALE}" '
                         f'stroke-width="4" stroke-linecap="round"/>')
            parts.append(f'<path d="M{x - 9:.0f} {stop - 9:.0f} L{x:.0f} {stop:.0f} L{x + 9:.0f} {stop - 9:.0f}" '
                         f'fill="none" stroke="{PALE}" stroke-width="4" stroke-linecap="round"/>')
    for x, y, r in north:
        parts.append(circle(x, y, r, LIGHT if r >= 11 else PALE))
    parts.append(f'<path d="M60 {y_at(60):.0f} L1140 {y_at(1140):.0f}" stroke="{INK}" stroke-width="7" '
                 f'stroke-dasharray="26 16" stroke-linecap="round"/>')
    # southern replacement: a few large blue units and one amber, the most expensive
    south = [(260, 500, 46, BLUE), (470, 590, 34, BLUE), (690, 470, 40, BLUE), (930, 560, 64, AMBER), (1080, 430, 28, BLUE)]
    for x, y, r, col in south:
        parts.append(circle(x, y, r, col))
    return svg("\n".join(parts), "Power held back above a dashed boundary, replaced by large units below it")


def forecast_errors() -> str:
    """A forecast (dark dashed line) running left to right, with the spread of misses
    around it (a pale band) widening over time, and a few large misses in amber."""
    rng = random.Random(11)
    parts = []
    x0, x1 = 80, 1120
    base = lambda x: 360 - 70 * math.sin((x - x0) / 170) - 0.05 * (x - x0)  # noqa: E731
    half = lambda x: 26 + 120 * ((x - x0) / (x1 - x0)) ** 1.4  # noqa: E731
    xs = [x0 + i * (x1 - x0) / 120 for i in range(121)]
    top = " ".join(f"L{x:.0f} {base(x) - half(x):.0f}" for x in xs)
    bottom = " ".join(f"L{x:.0f} {base(x) + half(x):.0f}" for x in reversed(xs))
    parts.append(f'<path d="M{x0} {base(x0) - half(x0):.0f} {top} {bottom} Z" fill="{PALE}" opacity="0.85"/>')
    # outturn: dots scattered inside the band, spreading out as it widens
    for i in range(70):
        x = x0 + 15 + i * (x1 - x0 - 30) / 69
        y = base(x) + max(-0.85, min(0.85, rng.gauss(0, 0.45))) * half(x)
        parts.append(circle(x, y, 7, LIGHT if abs(y - base(x)) < 0.6 * half(x) else BLUE))
    # the forecast itself
    line = " ".join(f"L{x:.0f} {base(x):.0f}" for x in xs[1:])
    parts.append(f'<path d="M{x0} {base(x0):.0f} {line}" fill="none" stroke="{INK}" stroke-width="7" '
                 f'stroke-dasharray="26 16" stroke-linecap="round"/>')
    # the biggest misses, late on: outside the band
    for x, side, r in [(880, 1, 15), (985, -1, 19), (1075, 1, 24)]:
        parts.append(circle(x, base(x) + side * (half(x) + 34 + r), r, AMBER))
    return svg("\n".join(parts), "A dashed forecast line with a widening band of misses around it and a few large misses outside")


def interconnectors() -> str:
    """Britain (the dark mark) linked to the Continent (blues, right) and Ireland
    (pale, left), with Norway as a reservoir running low (amber, top right)."""
    gx, gy, gr = 540, 410, 60
    parts = []
    # Ireland: pale links out to the west
    for x, y, r in [(150, 330, 24), (120, 480, 20), (230, 600, 16)]:
        c = (x + gx) / 2
        parts.append(f'<path d="M{gx} {gy} Q{c:.0f} {(y + gy) / 2 - 30:.0f} {x} {y}" fill="none" '
                     f'stroke="{PALE}" stroke-width="9" stroke-linecap="round"/>')
        parts.append(circle(x, y, r, PALE))
    # the Continent: blue links of different weights
    for x, y, r, w in [(1010, 360, 34, 16), (1080, 480, 26, 11), (990, 585, 30, 13), (840, 640, 20, 8)]:
        c = (x + gx) / 2
        parts.append(f'<path d="M{gx} {gy} Q{c:.0f} {(y + gy) / 2 + 40:.0f} {x} {y}" fill="none" '
                     f'stroke="{BLUE}" stroke-width="{w}" stroke-linecap="round"/>')
        parts.append(circle(x, y, r, BLUE))
    # Norway: a reservoir, filled well below its usual level
    tx, ty, tw, th = 860, 60, 230, 190
    level = 0.42
    water_y = ty + th * (1 - level)
    parts.append(f'<path d="M{tx + 20} {ty + th} Q{(tx + gx) / 2:.0f} {ty + th - 20} {gx + 30} {gy - 52}" '
                 f'fill="none" stroke="{AMBER}" stroke-width="14" stroke-linecap="round"/>')
    parts.append(f'<rect x="{tx}" y="{water_y:.0f}" width="{tw}" height="{ty + th - water_y:.0f}" rx="10" fill="{AMBER}"/>')
    parts.append(f'<path d="M{tx} {ty + th * 0.2:.0f} L{tx + tw} {ty + th * 0.2:.0f}" stroke="{LIGHT}" '
                 f'stroke-width="5" stroke-dasharray="16 12" stroke-linecap="round"/>')
    parts.append(f'<rect x="{tx}" y="{ty}" width="{tw}" height="{th}" rx="14" fill="none" '
                 f'stroke="{LIGHT}" stroke-width="8"/>')
    parts.append(circle(gx, gy, gr, INK))
    return svg("\n".join(parts), "Britain linked to the Continent and Ireland, with a half-empty Norwegian reservoir")


def grid_queue() -> str:
    """A long queue winding back from one connection point (the dark bar). Almost
    every place is a hollow ring, a position held; only the front few are solid,
    and amber marks the tiny part actually being built."""
    parts = []
    gx, gy = 150, 337
    parts.append(f'<rect x="{gx - 18}" y="{gy - 88}" width="36" height="176" rx="10" fill="{INK}"/>')
    # a winding path, sampled at even spacing so the places don't overlap
    dense = []
    for i in range(4001):
        t = i / 4000
        x = gx + 70 + t * 960
        y = gy + math.sin(t * math.pi * 3.4) * (40 + 210 * t)
        dense.append((x, y))
    pts, acc, spacing = [dense[0]], 0.0, 34
    for (x0, y0), (x1, y1) in zip(dense, dense[1:]):
        acc += math.hypot(x1 - x0, y1 - y0)
        if acc >= spacing:
            pts.append((x1, y1))
            acc = 0.0
    n = len(pts)
    for i, (x, y) in enumerate(pts):
        r = 14 - 6 * i / n
        if i < 2:
            parts.append(circle(x, y, r + 2, AMBER))
        elif i < 5:
            parts.append(circle(x, y, r, BLUE))
        else:
            col = LIGHT if i < 16 else PALE
            parts.append(circle(x, y, r - 1.5, "none", f'stroke="{col}" stroke-width="3.5"'))
    return svg("\n".join(parts), "A long winding queue of hollow rings behind one connection point, only the front few solid")


def b6_winter() -> str:
    """A winter of days as a row of stacked bars standing on a dashed boundary: mostly
    blue (wind) and pale (other); on about one day in five, gas (amber) leads."""
    rng = random.Random(26)
    parts = []
    y_at = lambda x: 575 - (x - 60) * 0.06  # noqa: E731  gently sloping, like B6
    n, x0, x1 = 38, 90, 1110
    step = (x1 - x0) / (n - 1)
    bw = step * 0.62
    for i in range(n):
        x = x0 + i * step
        base = y_at(x) - 22
        gas_day = rng.random() < 0.2
        total = rng.choice([60, 90, 120, 160, 220, 300, 380]) if not gas_day else rng.choice([70, 100, 140])
        if gas_day:
            segs = [(total * 0.55, AMBER), (total * 0.25, BLUE), (total * 0.2, PALE)]
        else:
            segs = [(total * 0.75, BLUE), (total * 0.1, LIGHT), (total * 0.15, PALE)]
        y = base
        for h, col in segs:
            parts.append(f'<rect x="{x - bw / 2:.1f}" y="{y - h:.1f}" width="{bw:.1f}" height="{h:.1f}" fill="{col}"/>')
            y -= h
    parts.append(f'<path d="M40 {y_at(40):.0f} L1160 {y_at(1160):.0f}" stroke="{INK}" stroke-width="7" '
                 f'stroke-dasharray="26 16" stroke-linecap="round"/>')
    return svg("\n".join(parts), "A winter of days as stacked bars above a dashed boundary, mostly blue with some amber")

def classroom_to_career() -> str:
    """An exam clock (dark) with an extra quarter in amber, beside rows of desks: most
    pale, some blue, a few amber."""
    rng = random.Random(4)
    cx, cy, r = 330, 337, 190
    parts = [circle(cx, cy, r, "none", f'stroke="{INK}" stroke-width="26"')]
    # the extra quarter: a wedge from 12 to 3 o'clock, reaching beyond the clock face
    R = r + 62
    parts.append(f'<path d="M{cx} {cy} L{cx} {cy - R} A{R} {R} 0 0 1 {cx + R} {cy} Z" fill="{AMBER}"/>')
    parts.append(f'<path d="M{cx} {cy} L{cx} {cy - r + 48}" stroke="{INK}" stroke-width="16" stroke-linecap="round"/>')
    parts.append(f'<path d="M{cx} {cy} L{cx + 92} {cy}" stroke="{INK}" stroke-width="16" stroke-linecap="round"/>')
    parts.append(circle(cx, cy, 18, INK))
    # desks: a table top with a seat behind it
    cols, rows, w, h, gx, gy = 5, 5, 62, 34, 30, 62
    x0, y0 = 690, 112
    amber = {(1, 3), (3, 1), (4, 4)}
    for i in range(rows):
        for j in range(cols):
            x, y = x0 + j * (w + gx), y0 + i * (h + gy)
            col = AMBER if (i, j) in amber else rng.choices([PALE, LIGHT, BLUE], weights=[5, 3, 2])[0]
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="{col}"/>')
            parts.append(circle(x + w / 2, y + h + 17, 10, col))
    return svg("\n".join(parts), "An exam clock with an extra quarter marked in amber, beside rows of desks")


def christmas_dinner() -> str:
    """An ordinary winter day (blue, peaking at teatime) behind Christmas Day (amber,
    peaking at lunchtime), with dinner under a dark serving dome on top of the peak."""
    base, x0, x1 = 600, 70, 1130

    def curve(bumps, floor):
        pts = []
        for i in range(161):
            t = i / 160
            y = floor + sum(h * math.exp(-((t - c) / w) ** 2) for c, h, w in bumps)
            pts.append((x0 + t * (x1 - x0), base - y))
        return pts

    def area(pts, fill, extra=""):
        line = " ".join(f"L{x:.1f} {y:.1f}" for x, y in pts)
        return f'<path d="M{x0} {base} {line} L{x1} {base} Z" fill="{fill}" {extra}/>'

    usual = curve([(0.40, 150, 0.17), (0.74, 330, 0.13)], 90)
    xmas = curve([(0.47, 275, 0.17), (0.80, 60, 0.14)], 55)
    parts = [area(usual, LIGHT), area(xmas, AMBER)]
    parts.append(f'<path d="M{x0 - 20} {base} L{x1 + 20} {base}" stroke="{BLUE}" stroke-width="7" stroke-linecap="round"/>')
    cx, top = min(xmas, key=lambda p: p[1])
    py = top - 26                                   # the plate, just above the peak
    parts.append(f'<path d="M{cx - 92:.0f} {py - 14:.0f} A92 92 0 0 1 {cx + 92:.0f} {py - 14:.0f} Z" fill="{INK}"/>')
    parts.append(circle(cx, py - 116, 13, INK))
    parts.append(f'<path d="M{cx - 118:.0f} {py:.0f} L{cx + 118:.0f} {py:.0f}" stroke="{INK}" stroke-width="13" stroke-linecap="round"/>')
    return svg("\n".join(parts), "A lunchtime peak in amber with a serving dome on top, in front of a taller teatime peak in blue")


def wind_shortfall() -> str:
    """Strong wind (blue streaks) sweeping past turbines that stand still: dark towers,
    with the power they could have made as amber discs."""
    rng = random.Random(24)
    parts = []
    for _ in range(46):                               # wind, all blowing the same way
        x, y, n = rng.uniform(-60, 1120), rng.uniform(40, 560), rng.uniform(90, 260)
        col, w = rng.choice([(PALE, 5), (LIGHT, 6), (BLUE, 7)])
        parts.append(f'<path d="M{x:.0f} {y:.0f} q{n / 2:.0f} -34 {n:.0f} -18" fill="none" stroke="{col}" '
                     f'stroke-width="{w}" stroke-linecap="round"/>')
    base = 625
    for x, y, r, turn in [(255, 330, 118, 8), (600, 235, 158, 50), (960, 345, 112, 95)]:
        parts.append(circle(x, y, r, AMBER))
        parts.append(f'<path d="M{x - 7} {y} L{x + 7} {y} L{x + 12} {base} L{x - 12} {base} Z" fill="{INK}"/>')
        for k in range(3):
            a = math.radians(turn + 120 * k)
            parts.append(f'<path d="M{x} {y} L{x + r * .93 * math.sin(a):.0f} {y - r * .93 * math.cos(a):.0f}" '
                         f'stroke="{INK}" stroke-width="13" stroke-linecap="round"/>')
        parts.append(circle(x, y, 14, INK))
    parts.append(f'<path d="M50 {base} L1150 {base}" stroke="{INK}" stroke-width="7" stroke-linecap="round"/>')
    return svg("\n".join(parts), "Turbines standing still in a strong wind, each with an amber disc")


def grid_2050() -> str:
    """One pylon between two rows of the same houses on a snowy night: fully lit on one side, a few windows dark on the other."""
    ground, cx = 560, W / 2
    parts = [f'<rect x="0" y="{ground}" width="{W}" height="{H - ground}" fill="{PALE}"/>']

    def house(x, w, h, wall, windows):
        top, roof = ground - h, 0.55 * w
        out = [f'<rect x="{x}" y="{top}" width="{w}" height="{h}" fill="{wall}"/>',
               f'<path d="M{x - 14} {top} L{x + w / 2} {top - roof:.0f} L{x + w + 14} {top} Z" fill="{wall}"/>']
        size = w * 0.24
        for n, (i, j) in enumerate([(0.18, 0.16), (0.58, 0.16), (0.18, 0.56), (0.58, 0.56)]):
            window = windows[n]
            out.append(f'<rect x="{x + i * w:.0f}" y="{top + j * h:.0f}" width="{size:.0f}" height="{size:.0f}" fill="{window}"/>')
        return out
    sizes = [(60, 110, 130), (195, 125, 165), (345, 105, 120)]              # distance from the edge, width, height
    for k, (x, w, h) in enumerate(sizes):
        parts += house(x, w, h, BLUE, [AMBER] * 4)
        parts += house(W - x - w, w, h, BLUE, [INK if n == (2, 1, 3)[k] else AMBER for n in range(4)])
    arms = [(190, 78), (265, 112), (340, 78)]
    for y, reach in arms:                                                   # the same wires run to both sides
        for side in (-1, 1):
            x0, x1 = cx + side * reach, cx + side * (cx + 20)
            parts.append(f'<path d="M{x0:.0f} {y + 16} Q{(x0 + x1) / 2:.0f} {y + 92} {x1:.0f} {y - 14}" fill="none" stroke="{LIGHT}" stroke-width="5"/>')
    leg = f'fill="none" stroke="{INK}" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"'
    parts.append(f'<path d="M{cx - 74} {ground} L{cx - 20} 190 L{cx} 120 L{cx + 20} 190 L{cx + 74} {ground}" {leg}/>')
    parts.append(f'<path d="M{cx - 60} 480 L{cx + 40} 340 M{cx + 60} 480 L{cx - 40} 340 M{cx - 40} 340 L{cx + 28} 225 M{cx + 40} 340 L{cx - 28} 225" '
                 f'fill="none" stroke="{INK}" stroke-width="7" stroke-linecap="round"/>')
    for y, reach in arms:
        parts.append(f'<path d="M{cx - reach} {y} L{cx + reach} {y}" {leg}/>')
        parts += [circle(cx + side * reach, y + 14, 8, INK) for side in (-1, 1)]
    return svg("\n".join(parts), "One pylon between two identical rows of houses, with every window lit on one side and a few dark on the other")


COVERS = {
    "plastic-exports": plastic_exports,
    "waste-operators": waste_operators,
    "party-funding": party_funding,
    "party-funding-companies": party_funding_companies,
    "grid-constraints": grid_constraints,
    "forecast-errors": forecast_errors,
    "interconnectors-dunkelflaute": interconnectors,
    "grid-queue": grid_queue,
    "b6-winter": b6_winter,
    "classroom-to-career": classroom_to_career,
    "christmas-dinner": christmas_dinner,
    "wind-shortfall": wind_shortfall,
    "grid-2050": grid_2050,
}

if __name__ == "__main__":
    for slug, fn in COVERS.items():
        out = ROOT / "projects" / slug / "cover.svg"
        out.write_text(fn(), encoding="utf-8")
        print("wrote", out.relative_to(ROOT))
    (ROOT / "hero.svg").write_text(hero(), encoding="utf-8")
    print("wrote hero.svg")
