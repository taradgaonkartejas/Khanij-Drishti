"""SIMULATED close-up sand-bank scenes, before and after, with vehicles for the machine detector.

Real: the river, sand bank and colours (Sentinel-2, 10 m) and every vehicle (cut out of real xView 0.3 m images).
Made up: the fine detail between the 10 m pixels, the pits, tracks and heaps, and where the vehicles stand.
Vehicles in the app scenes and in the scored scenes come from the xView TEST split, never used in training.
"""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

import common as c

GSD, SIZE = 0.3, 1100                   # 1100 px = 330 m = 33 Sentinel-2 pixels
XV = c.CACHE / "xview"
NAMES = ("excavator", "dump_truck", "loader_dozer", "truck", "boat")
PLACES = {      # site: (plain name, scene date, row, col of the window)
    "MH_Wainganga_Bhandara_sand": ("Wainganga river, Bhandara", "2025-03-13", 204, 1045),
    "MH_Tapi_Jalgaon_sand": ("Tapi river, Jalgaon", "2025-03-19", 133, 635),
}


@lru_cache
def cutouts(split: str) -> dict[int, list[tuple[np.ndarray, int, int]]]:
    """Vehicles standing alone on plain ground (or water, for boats): (picture with margin, box w, box h)."""
    out = {k: [] for k in range(5)}
    for f in sorted((XV / "labels" / split).glob("*.txt")):
        rows = np.loadtxt(f, ndmin=2)
        if not len(rows):
            continue
        im = cv2.imread(str(next((XV / "images" / split).glob(f.stem + ".*"))))
        H, W = im.shape[:2]
        for i, (k, x, y, w, h) in enumerate(rows):
            w, h, m = w * W, h * H, 7
            x0, y0, x1, y1 = (int(round(v)) for v in (x * W - w / 2 - m, y * H - h / 2 - m, x * W + w / 2 + m, y * H + h / 2 + m))
            lo = 12 if k in (0, 1, 3) else 10
            if min(w, h) < lo or max(w, h) > (85 if k == 4 else 58) or x0 < 0 or y0 < 0 or x1 > W or y1 > H:
                continue
            others = np.delete(rows, i, 0)
            if any(abs(o[1] * W - x * W) < (o[3] * W + w) / 2 + m and abs(o[2] * H - y * H) < (o[4] * H + h) / 2 + m for o in others):
                continue
            a = im[y0:y1, x0:x1]
            rim = np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3), a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)]).astype("f4")
            mean, spread = rim.mean(), rim.std(0).mean()
            inner = a[m:-m, m:-m].astype("f4")
            contrast = np.abs(inner - rim.mean(0)).mean()
            ok = (spread < 20 and contrast > 12 and mean < 85) if k == 4 else (spread < 17 and contrast > 16 and mean > 55)
            if ok:
                out[int(k)].append((a.copy(), int(round(w)), int(round(h))))
    return out


@lru_cache(maxsize=6)
def river(site: str, date: str):
    return c.load_scene(next(p for d, p in c.scenes(site) if d == date))


def noise(rng, n, cell, stretch=1.0):
    a = rng.normal(size=(max(2, int(n / cell)) + 2, max(2, int(n / (cell * stretch))) + 2)).astype("f4")
    return cv2.resize(a, (n, n), interpolation=cv2.INTER_CUBIC)


def ground(site: str, date: str, r: int, col: int, rng, n=SIZE):
    """Close-up picture (BGR float 0..1) and water / sand maps, from a real Sentinel-2 window."""
    x, _ = river(site, date)
    k = int(round(n * GSD / 10))
    up = lambda a: cv2.resize(a, (n, n), interpolation=cv2.INTER_CUBIC)
    b = [up(x[i, r:r + k, col:col + k]) for i in (0, 1, 2, 3)]
    ndwi, ndvi = (b[1] - b[3]) / (b[1] + b[3] + 1e-6), (b[3] - b[2]) / (b[3] + b[2] + 1e-6)
    edge = .03 * noise(rng, n, 25) + .02 * noise(rng, n, 8)
    water = 1 / (1 + np.exp(-(ndwi + edge - .02) * 60))
    veg = 1 / (1 + np.exp(-(ndvi + edge * 1.5 - .33) * 40))
    sand = np.clip(1 - water - veg, 0, 1)
    im = np.clip(np.dstack(b[:3]) / .32, 0, 1) ** .75
    dunes = np.sin((np.arange(n)[None] * .8 + np.arange(n)[:, None] * .35) * .11 + 2.2 * noise(rng, n, 90))
    grain = .030 * noise(rng, n, 60) + .022 * noise(rng, n, 14) + .016 * noise(rng, n, 3) + .010 * rng.normal(size=(n, n)) + .010 * dunes
    trees = np.clip(noise(rng, n, 11) * .6 + noise(rng, n, 26) * .5, -1.4, 1.4)
    im *= (1 + sand * grain * 1.7 + water * (.02 * noise(rng, n, 5, 3) + .03 * noise(rng, n, 70)) + veg * .22 * trees)[..., None]
    return np.clip(im, 0, 1).astype("f4"), water, sand


def dig(im, water, sand, rng, pits=4):
    """Pits, heaps and vehicle tracks on the sand. Returns the picture, dug area, dry sand, pits and track points."""
    n = im.shape[0]
    im, dug, wet, spots = im.copy(), np.zeros((n, n), bool), np.zeros((n, n), bool), []
    yy, xx = np.mgrid[0:n, 0:n].astype("f4")
    room = cv2.distanceTransform((sand > .8).astype("u1"), cv2.DIST_L2, 5)
    for _ in range(pits):
        ys, xs = np.where(room > max(28, .45 * room.max()))
        if not len(ys):
            break
        i = rng.integers(len(ys)); cy, cx = float(ys[i]), float(xs[i])
        rad = min(room[int(cy), int(cx)] * .8, rng.uniform(34, 74))
        th = np.arctan2(yy - cy, xx - cx)
        d = rad * (1 + sum(rng.uniform(.03, .13) * np.sin(q * th + rng.uniform(0, 6.3)) for q in (2, 3, 5))) - np.hypot(yy - cy, (xx - cx) * rng.uniform(.75, 1.2))
        inside = np.clip(d / 3, 0, 1)
        depth = np.clip(d / (rad * .55), 0, 1)
        slope = np.clip(((xx - cx) * .7 + (yy - cy) * .7) / rad, -1, 1)     # sun from the upper left
        shade = 1 - inside * (.16 + .20 * depth) + inside * (1 - depth) * .22 * slope
        rim = np.exp(-((d + 5) / 5) ** 2) * .10
        im *= (shade + rim)[..., None]
        if rng.random() < .6:                                               # ground water in the bottom of the pit
            px, py, pr = cx + rng.normal() * rad * .12, cy + rng.normal() * rad * .12, rad * rng.uniform(.28, .45)
            e = pr * (1 + .10 * np.sin(2 * th + rng.uniform(0, 6)) + .06 * np.sin(3 * th)) - np.hypot((xx - px) * .85, yy - py)
            pool = np.clip(np.minimum(e / 3, d / 6), 0, 1)[..., None] * .92
            im = im * (1 - pool) + np.array([.33, .40, .36], "f4") * (1 + .03 * noise(rng, n, 9))[..., None] * pool
            wet |= pool[..., 0] > .1
        dug |= d > 0
        room = np.minimum(room, np.clip(-d - 8, 0, None))
        spots.append((cx, cy, rad))
    for cx, cy, rad in list(spots):                                          # heaps next to the pits
        for _ in range(rng.integers(2, 5)):
            a, q = rng.uniform(0, 6.3), rng.uniform(9, 17)
            hx, hy = cx + np.cos(a) * (rad + q + 14), cy + np.sin(a) * (rad + q + 14)
            if not (30 < hx < n - 30 and 30 < hy < n - 30) or sand[int(hy), int(hx)] < .8 or dug[int(hy), int(hx)]:
                continue
            e = np.clip(1 - np.hypot(xx - hx, yy - hy) / q, 0, 1)
            im *= (1 + (e > 0) * (.10 - .24 * ((xx - hx) + (yy - hy)) / (2 * q)))[..., None]
    path = np.zeros((n, n), "f4")
    pts = [np.array(s[:2]) for s in spots]
    lines = []
    for i in range(len(pts)):
        ends = [pts[i + 1]] if i + 1 < len(pts) else []
        if i == 0:
            ys, xs = np.where((sand > .8))
            j = np.argmax(np.abs(xs - pts[0][0]) + np.abs(ys - pts[0][1])); ends.append(np.array([xs[j], ys[j]], float))
        for e in ends:
            m = (pts[i] + e) / 2 + rng.normal(size=2) * 45
            t = np.linspace(0, 1, 60)[:, None]
            cur = (1 - t) ** 2 * pts[i] + 2 * t * (1 - t) * m + t ** 2 * e
            nrm = np.gradient(cur, axis=0)[:, ::-1] * [1, -1]; nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-6
            for off in (-4, 4):
                cv2.polylines(path, [np.int32(cur + nrm * off)], False, 1.0, 3, cv2.LINE_AA)
            lines.append(cur)
    path = cv2.GaussianBlur(path, (0, 0), 1.2) * sand * ~dug
    im *= (1 - .17 * path * (1 + .4 * noise(rng, n, 12)))[..., None]
    return np.clip(im, 0, 1), dug, np.where(wet, 0, sand), spots, lines


def park(im, water, sand, spots, lines, split, rng, want=(3, 7, 2, 3, 2)):
    """Put real vehicle cut-outs on the scene. Returns the uint8 picture and [(class, x0, y0, x1, y1)]."""
    n, out, boxes = im.shape[0], (im * 255).astype("u1"), []
    cut = cutouts(split)
    deep = cv2.distanceTransform((water > .9).astype("u1"), cv2.DIST_L2, 5)
    for k, count in enumerate(want):
        for _ in range(count):
            if not cut[k]:
                continue
            for _try in range(60):
                a, w, h = cut[k][rng.integers(len(cut[k]))]
                t = int(rng.integers(4)); a = np.rot90(a, t)
                if t % 2:
                    w, h = h, w
                if rng.random() < .5:
                    a = a[:, ::-1]
                a = np.ascontiguousarray(a)
                if k == 4:
                    ys, xs = np.where((deep > 25))
                    if not len(ys):
                        break
                    i = rng.integers(len(ys)); x, y = xs[i], ys[i]
                elif k in (0, 2) or not lines:                      # diggers and loaders work at the pit edge
                    if not spots:
                        break
                    cx, cy, rad = spots[rng.integers(len(spots))]; q = rng.uniform(0, 6.3); e = rad * rng.uniform(.75, 1.3)
                    x, y = cx + np.cos(q) * e, cy + np.sin(q) * e
                else:                                               # trucks stand on the track
                    cur = lines[rng.integers(len(lines))]; x, y = cur[rng.integers(4, 56)] + rng.normal(size=2) * 9
                x, y, H, W = int(x), int(y), *a.shape[:2]
                x0, y0 = x - W // 2, y - H // 2
                if x0 < 3 or y0 < 3 or x0 + W > n - 3 or y0 + H > n - 3:
                    continue
                if k != 4 and sand[y0:y0 + H, x0:x0 + W].mean() < .9:
                    continue
                if any(abs(x - (b[1] + b[3]) / 2) < (b[3] - b[1] + W) / 2 and abs(y - (b[2] + b[4]) / 2) < (b[4] - b[2] + H) / 2 for b in boxes):
                    continue
                mask = np.zeros((H, W), "u1"); mask[3:-3, 3:-3] = 255
                out = cv2.seamlessClone(a, out, mask, (x0 + W // 2, y0 + H // 2), cv2.NORMAL_CLONE)
                boxes.append((k, x - w / 2, y - h / 2, x + w / 2, y + h / 2))
                break
    return out, boxes


def finish(im, rng):
    """Same light blur and sensor noise for every picture."""
    a = cv2.GaussianBlur(im, (0, 0), .6).astype("f4") + rng.normal(size=im.shape) * 1.6
    return np.clip(a, 0, 255).astype("u1")
