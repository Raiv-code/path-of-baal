"""Draws the carved stone and bronze window frame: app/frame/<percent>/<piece>.png. Run after changing the design.

Shapes are rounded strokes in a height map, lit from the top left, so each side is drawn for its own direction.
"""
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from app import icons  # noqa: E402

BORDER, CORNER, TILE = 14, 44, 56      # at 100% display scaling
FINE = 4                               # drawn this many times larger, then shrunk
SCALES = (100, 125, 150, 175, 200)
STONE, VINE, BRONZE, GLOW = (44, 42, 35), (92, 86, 66), (142, 103, 58), (196, 142, 74)


def stroke(points, start, end, colour, steps=1):
    """Capsules along points, with the thickness going from start to end."""
    last = max(1, len(points) - 1)
    size = lambda i: start + (end - start) * i / last
    return [(*points[i], size(i), *points[i + 1], size(i + 1), colour) for i in range(last)]


def spiral(cx, cy, outer, turns, angle, way=1, steps=30):
    return [(cx + outer * (1 - .86 * i / steps) * math.cos(angle + way * turns * math.tau * i / steps),
             cy + outer * (1 - .86 * i / steps) * math.sin(angle + way * turns * math.tau * i / steps)) for i in range(steps + 1)]


def curve(a, b, c, d, steps=12):
    out = []
    for i in range(steps + 1):
        t, u = i / steps, 1 - i / steps
        out.append(tuple(u ** 3 * a[k] + 3 * u * u * t * b[k] + 3 * u * t * t * c[k] + t ** 3 * d[k] for k in (0, 1)))
    return out


def leaf(x, y, angle, size, colour):
    """A plump leaf: two strokes that swell, then end in a point."""
    tip = (x + size * math.cos(angle), y + size * math.sin(angle))
    mid = (x + size * .4 * math.cos(angle), y + size * .4 * math.sin(angle))
    return stroke([(x, y), mid], size * .1, size * .24, colour) + stroke([mid, tip], size * .24, size * .04, colour)


def side():
    """One repeat of the top edge, wider than the tile so it joins up."""
    parts = []
    for shift in (-TILE, 0, TILE):
        wave = [(shift + i * TILE / 28, 7.2 + 1.9 * math.sin(i / 28 * math.tau)) for i in range(29)]
        parts += stroke(wave, 1.05, 1.05, VINE)
        for x, up in ((TILE * .25, -1), (TILE * .75, 1)):
            parts += stroke(spiral(shift + x, 7.2 - up * .7, 3.1, 1.15, up * math.pi / 2, up, 16), 1.05, .55, VINE)
            for lean in (-1, 1):
                parts += leaf(shift + x + lean * 4.5, 7.2 + up * -.2, math.pi / 2 + lean * -1.15 if up < 0 else -math.pi / 2 + lean * 1.15, 6.5, VINE)
        parts += stroke([(shift, 7.2), (shift + .01, 7.2)], 1.9, 1.9, BRONZE)
    long = [(-TILE, 0), (2 * TILE, 0)]
    parts += stroke([(x, 1.3) for x, _ in long], 1.25, 1.25, BRONZE) + stroke([(x, 12.6) for x, _ in long], 1.05, 1.05, BRONZE)
    return parts


def corner():
    """The top left corner, the same on both sides of its diagonal."""
    half = stroke([(-4, 1.3), (60, 1.3)], 1.25, 1.25, BRONZE) + stroke([(12.6, 12.6), (60, 12.6)], 1.05, 1.05, BRONZE)
    half += stroke(curve((15, 8), (23, 3), (31, 4), (33.5, 9)), 1.9, 1.5, BRONZE)       # the big scroll
    half += stroke(spiral(28.8, 10.6, 5.2, 1.35, -.35), 1.6, .7, BRONZE)
    half += leaf(22, 6.6, 1.25, 6, VINE) + leaf(33.5, 8.2, -.35, 8.5, VINE) + leaf(33.5, 11, .55, 8, VINE)
    half += stroke(curve((19, 17), (24, 17), (29, 19), (31, 23.5)), 1.5, .5, VINE)       # vines reaching inwards
    half += stroke(spiral(28.4, 23.4, 2.7, 1.1, 0), .95, .5, VINE)
    half += leaf(24, 17.6, .1, 9, VINE)
    whole = half + [(y1, x1, r1, y2, x2, r2, c) for x1, y1, r1, x2, y2, r2, c in half]
    whole += leaf(17, 17, math.pi / 4, 15, BRONZE)
    ring = [(10.5 + 7 * math.cos(i / 24 * math.tau), 10.5 + 7 * math.sin(i / 24 * math.tau)) for i in range(25)]
    whole += stroke(ring, 1.7, 1.7, BRONZE)
    for i in range(8):
        a = i / 8 * math.tau + math.tau / 16
        whole += leaf(10.5 + 1.8 * math.cos(a), 10.5 + 1.8 * math.sin(a), a, 4.2, VINE)
    return whole + [(10.5, 10.5, 2.3, 10.51, 10.5, 2.3, GLOW)]


def turned(parts, piece, width, height):
    """Parts drawn for the top or top left -> the same for another side."""
    def move(x, y):
        if piece in ("left", "right"):
            x, y = y, x
        if piece in ("right", "ne", "se"):
            x = width - x
        if piece in ("bottom", "sw", "se"):
            y = height - y
        return x, y
    return [(*move(x1, y1), r1, *move(x2, y2), r2, c) for x1, y1, r1, x2, y2, r2, c in parts]


def noise(x, y, cell, wrap=None):
    def value(i, j):
        if wrap:
            i, j = i % max(1, round(wrap / cell)), j % max(1, round(wrap / cell))
        return random.Random(i * 7919 + j * 104729 + int(cell * 31)).random()
    i, j = math.floor(x / cell), math.floor(y / cell)
    u, v = x / cell - i, y / cell - j
    u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
    return (value(i, j) * (1 - u) + value(i + 1, j) * u) * (1 - v) + (value(i, j + 1) * (1 - u) + value(i + 1, j + 1) * u) * v


def draw(piece):
    if piece in ("top", "bottom"):
        width, height = TILE, BORDER
    elif piece in ("left", "right"):
        width, height = BORDER, TILE
    else:
        width = height = CORNER
    is_corner = width == height
    parts = turned(corner() if is_corner else side(), piece, width, height)
    w, h, pad = width * FINE, height * FINE, 1
    heights, seen = {}, {}
    for py in range(-pad, h + pad):
        for px in range(-pad, w + pad):
            x, y = (px + .5) / FINE, (py + .5) / FINE
            best, near, colour = 0.0, 99.0, None
            for x1, y1, r1, x2, y2, r2, c in parts:
                dx, dy = x2 - x1, y2 - y1
                along = dx * dx + dy * dy
                t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / along)) if along else 0
                gap, r = math.hypot(x - x1 - t * dx, y - y1 - t * dy), r1 + (r2 - r1) * t
                near = min(near, gap - r)
                if gap < r:
                    up = math.sqrt(r * r - gap * gap) + .25 * r
                    if up > best:
                        best, colour = up, c
            wrap = None if is_corner else TILE
            grain = .5 * noise(x, y, 3.5, wrap) + .3 * noise(x, y, 1.75, wrap) + .2 * noise(x, y, .875, wrap)
            heights[px, py] = best + (.55 if colour is None else .16) * grain
            seen[px, py] = near, colour, grain
    out = bytearray(w * h * 4)
    for py in range(h):
        for px in range(w):
            near, colour, grain = seen[px, py]
            sx = (heights[px + 1, py] - heights[px - 1, py]) * FINE / 2
            sy = (heights[px, py + 1] - heights[px, py - 1]) * FINE / 2
            size = math.sqrt(sx * sx + sy * sy + 1)
            light = max(0, (sx * .55 + sy * .65 + .53) / size)      # from the top left
            x, y = (px + .5) / FINE, (py + .5) / FINE
            fx = width - x if piece in ("right", "ne", "se") else x
            fy = height - y if piece in ("bottom", "sw", "se") else y
            alpha = 255
            if colour is None:
                shade = (.35 + .75 * light) * (.62 + .6 * grain) * min(1, .38 + .3 * max(0, near))
                rgb = [v * shade for v in STONE]
                if is_corner and fx > BORDER - .4 and fy > BORDER - .4:   # beyond the frame: only a soft shadow
                    rgb, alpha = [6, 5, 4], int(170 * max(0, 1 - max(0, near) / 2.2))
            else:
                shade = .22 + 1.0 * light
                gloss = 95 * max(0, light - .8) ** 1.5 * 5
                worn = .8 + .4 * grain
                rgb = [v * shade * worn + gloss * g for v, g in zip(colour, (1, .85, .6))]
            edge = min(fx, fy) if is_corner else fy if piece in ("top", "bottom") else fx
            if edge < .5:
                rgb = [v * .35 for v in rgb]
            at = (py * w + px) * 4
            out[at:at + 4] = bytes([*(max(0, min(255, round(v))) for v in rgb), alpha])
    return piece, w, h, bytes(out)


def resized(w, h, rgba, new_w, new_h):
    columns, out = list(icons._spans(w, new_w)), bytearray()
    for rows in icons._spans(h, new_h):
        for cols in columns:
            total, area = [0.0] * 4, 0.0
            for j, tall in rows:
                for i, wide in cols:
                    at, part = (j * w + i) * 4, tall * wide
                    alpha = rgba[at + 3] * part
                    total = [total[0] + rgba[at] * alpha, total[1] + rgba[at + 1] * alpha, total[2] + rgba[at + 2] * alpha,
                             total[3] + alpha]
                    area += part
            out += bytes(min(255, round(v / total[3])) for v in total[:3]) + bytes([round(total[3] / area)]) if total[3] else b"\0" * 4
    return bytes(out)


def make(piece):
    piece, w, h, rgba = draw(piece)
    for scale in SCALES:
        nw, nh = round(w / FINE * scale / 100), round(h / FINE * scale / 100)
        folder = APP / "app/frame" / str(scale)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{piece}.png").write_bytes(icons.encode(nw, nh, resized(w, h, rgba, nw, nh)))
    return piece


if __name__ == "__main__":
    wanted = sys.argv[1:] or ("nw", "ne", "sw", "se", "top", "bottom", "left", "right")
    with ProcessPoolExecutor(4) as pool:
        print(*pool.map(make, wanted))
