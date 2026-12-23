"""Train the "new digging" AI for REAL 5 m LISS-IV picture pairs (GPU). Writes models/khanij_liss4_change.pt and metrics.

    python ai/train_liss4_change.py --steps 3000

Pictures: "data/new data/05b_liss4/<site>/L4_<date>_*.tif" (green, red, near-infrared; ai/prepare_liss4.py).
How it learns: each training pair is two REAL dates of the same place, so crops, haze and season are real changes it must
ignore. New digging is painted in from real mine ground in the same pictures (hyper_synth.paint). Many pairs also get a pit
that is there on both dates: only its growth counts as new. Ground near a known mine
is not used as "nothing happened" between two dates, because digging there may be real. There are no hand-checked labels
of real digging, so the scores are for painted digging. On real pairs we can only report where the marks fall.
"""
from __future__ import annotations

import argparse
import csv
import json
import time

import numpy as np
import torch
from torch import nn

import hyper as h
import hyper_synth as hs
import rasterio
from rasterio.features import rasterize
from rasterio.warp import transform_bounds, transform_geom
from train_hyper_change import HyperChange, scores

ROOT = h.NEW / "05b_liss4"
MODEL = h.c.MODELS / "khanij_liss4_change.pt"
DATES = {"MH_Chandrapur_coal": ["2024-01-10", "2025-12-30"],          # cloudy Nagpur dates (2024-01) are left out
         "MH_Nagpur_manganese": ["2024-03-17", "2024-05-04", "2025-02-09", "2025-02-28", "2025-12-01"],
         "MH_Surjagarh_Gadchiroli_iron": ["2025-12-23"]}              # the 2024 picture does not reach the mine
# Real mine ground used as paint: (site, left, bottom, right, top) in UTM metres. Test ground is never used in training.
MINE = {"train": [("MH_Chandrapur_coal", 323300, 2214500, 324700, 2215800), ("MH_Surjagarh_Gadchiroli_iron", 432300, 2169400, 434200, 2171200),
                  ("MH_Nagpur_manganese", 319950, 2368200, 320450, 2368700)],
        "test": [("MH_Chandrapur_coal", 325450, 2215250, 326350, 2216200)]}
HOLD = {"MH_Chandrapur_coal": 1900, "MH_Nagpur_manganese": 1900}      # rows below this are for scoring only


def read(site, date):
    """(3, H, W) 0..1 per picture (1st to 99th percentile), valid mask, grid."""
    with rasterio.open(sorted((ROOT / site).glob(f"L4_{date}_*.tif"))[0]) as s:
        a, grid = s.read().astype("f4"), dict(crs=s.crs, transform=s.transform, height=s.height, width=s.width)
    ok = (a > 0).all(0)
    lo, hi = np.percentile(a[:, ok], (1, 99), axis=1)
    return np.clip((a - lo[:, None, None]) / (hi - lo)[:, None, None] * .7 + .1, 0, 1.4) * ok, ok, grid


def mines(grid, buffer_m=300):
    """True near any mapped mine or quarry (OpenStreetMap, Maus 2022, the app's mine outlines)."""
    import geopandas as gpd
    box = transform_bounds(grid["crs"], "EPSG:4326", *rasterio.transform.array_bounds(grid["height"], grid["width"], grid["transform"]))
    geo = []
    for f in ("india_osm_quarries_mines.gpkg", "india_mining_polygons_maus2022.gpkg"):
        g = gpd.read_file(h.c.DATA / "02_mining_footprints" / f, bbox=box).to_crs(grid["crs"])
        geo += [q for q in g.geometry.buffer(buffer_m) if not q.is_empty]
    for f in sorted((h.c.APP_DATA / "osm_mines").rglob("*.geojson")):
        g = gpd.read_file(f, bbox=box).to_crs(grid["crs"])
        geo += [q for q in g.geometry.buffer(buffer_m) if not q.is_empty]
    if not geo:
        return np.zeros((grid["height"], grid["width"]), bool)
    return rasterize(geo, (grid["height"], grid["width"]), transform=grid["transform"], dtype="uint8").astype(bool)


class Pairs:
    def __init__(self):
        self.x, self.ok, self.near, self.grid = {}, {}, {}, {}
        for s, dates in DATES.items():
            for d in dates:
                a, ok, g = read(s, d)
                self.x[s, d], self.ok[s, d] = torch.from_numpy(a.astype("f4")).cuda(), ok
            self.grid[s], self.near[s] = g, mines(g)
        self.paint = {k: [] for k in MINE}
        for k, boxes in MINE.items():
            for s, l, b, r, t in boxes:
                (c0, r0), (c1, r1) = (~self.grid[s]["transform"] * p for p in ((l, t), (r, b)))
                self.paint[k] += [self.x[s, d][:, int(r0):int(r1), int(c0):int(c1)] for d in DATES[s]]

    def spot(self, s, days, n, split, g, far):
        H, W = self.near[s].shape
        lo, hi = (0, HOLD[s] - n) if split == "train" else (HOLD[s], H - n)
        for _ in range(4000):
            r, c = int(torch.randint(lo, hi, (1,), generator=g)), int(torch.randint(0, W - n, (1,), generator=g))
            if all(self.ok[s, d][r:r + n, c:c + n].mean() > .98 for d in days) and not (far and self.near[s][r:r + n, c:c + n].any()):
                return r, c
        raise RuntimeError(f"no room in {s}")

    def sample(self, n, split, g, site=None):
        """before, after, new digging, and where the answer is known."""
        s = site or list(HOLD)[int(torch.randint(0, 2, (1,), generator=g))]
        pick = lambda: DATES[s][int(torch.randint(0, len(DATES[s]), (1,), generator=g))]        # noqa: E731
        d1 = pick(); d2 = pick()
        while split != "train" and d2 == d1:
            d2 = pick()
        r, c = self.spot(s, (d1, d2), n, split, g, False)
        a, b = self.x[s, d1][:, r:r + n, c:c + n], self.x[s, d2][:, r:r + n, c:c + n]
        known = torch.ones(n, n, device="cuda", dtype=torch.bool)
        if d1 != d2:
            known &= ~torch.from_numpy(self.near[s][r:r + n, c:c + n]).cuda()
        y = torch.zeros_like(known)
        for _ in range(int(torch.randint(0, 3, (1,), generator=g))):       # harmless: a field, roofs or scrub from elsewhere
            q, w = self.spot(s, (d2,), 48, "train", g, True)
            soft, dep = hs.blob(n, hs.u(g, 0, n), hs.u(g, 0, n), hs.u(g, 5, 36), g, "cuda", square=hs.u(g, 0, 1) < .6)
            b = hs.paint(b, self.x[s, d2][:, q:q + 48, w:w + 48], soft, dep, g, False)
            known |= dep > 0
        src = lambda: self.paint[split][int(torch.randint(0, len(self.paint[split]), (1,), generator=g))]        # noqa: E731
        old, cy, cx, rad = torch.zeros_like(y), 0., 0., 0.
        if hs.u(g, 0, 1) < .55:                     # a pit that was already there: its rock moves around, but it is not new
            cy, cx, rad = hs.u(g, 0, n), hs.u(g, 0, n), hs.u(g, 14, 70)
            soft, dep = hs.blob(n, cy, cx, rad, g, "cuda")
            a, b = hs.paint(a, src(), soft, dep, g, True), hs.paint(b, src(), soft, dep, g, True)
            old = dep > 0; known |= old
        for _ in range(int(torch.tensor([0, 1, 1, 2])[torch.randint(0, 4, (1,), generator=g)])):
            r2, at = hs.u(g, 5, 40), hs.u(g, 0, 6.28)
            grow = rad > 0 and hs.u(g, 0, 1) < .65  # the old pit grows on one side; otherwise a new pit anywhere
            y0, x0 = (cy + rad * np.sin(at), cx + rad * np.cos(at)) if grow else (hs.u(g, 0, n), hs.u(g, 0, n))
            soft, dep = hs.blob(n, y0, x0, r2, g, "cuda")
            b = hs.paint(b, src(), soft, dep, g, True)
            y |= (dep > 0) & ~old; known |= dep > 0
        return hs.nuisance(a, g, .8), hs.nuisance(b, g, .8), y, known

    def batch(self, n, split, g, size, site=None):
        return [torch.stack(v) for v in zip(*(self.sample(n, split, g, site) for _ in range(size)))]


def load_model():
    k = torch.load(MODEL, map_location="cuda", weights_only=True)
    m = HyperChange(3).cuda().eval(); m.load_state_dict(k["state"])
    return m, k["threshold"]


def predict(m, a, b, n=512, pad=64):
    """Probability of new digging for a whole picture pair (3, H, W numpy, from read())."""
    H, W = a.shape[1:]
    A, B = (torch.nn.functional.pad(torch.from_numpy(v.astype("f4"))[None], (pad, pad + n, pad, pad + n), mode="replicate")[0].cuda() for v in (a, b))
    out = torch.zeros(H + n, W + n)
    with torch.no_grad():
        for r in range(0, H, n):
            for c in range(0, W, n):
                k = (slice(None), slice(r, r + n + 2 * pad), slice(c, c + n + 2 * pad))
                out[r:r + n, c:c + n] = m(A[k][None], B[k][None]).sigmoid()[0, pad:-pad, pad:-pad].float().cpu()
    return out[:H, :W].numpy()


def simple(a, b):
    """Plain rule to compare with: plants gone and the ground brighter."""
    v = lambda x: (x[:, 2] - x[:, 1]) / (x[:, 2] + x[:, 1] + .05)       # noqa: E731
    return (v(a) - v(b)).clamp(0) + (b[:, :2].mean(1) - a[:, :2].mean(1)).clamp(0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--steps", type=int, default=3000); ap.add_argument("--batch", type=int, default=16)
    a = ap.parse_args(); torch.manual_seed(0)
    P, m = Pairs(), HyperChange(3).cuda()
    opt = torch.optim.AdamW(m.parameters(), 2e-3, weight_decay=1e-3)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, 2e-3, a.steps)
    g, t0 = torch.Generator().manual_seed(1), time.time()
    for i in range(a.steps):
        x, z, y, k = P.batch(128, "train", g, a.batch)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            o = m(x, z)
        o, t, k = o.float(), y.float(), k.float()
        p = o.sigmoid() * k
        bce = (nn.functional.binary_cross_entropy_with_logits(o, t, reduction="none") * k).sum() / k.sum().clamp(min=1)
        loss = bce + 1 - (2 * (p * t).sum() + 1) / (p.sum() + t.sum() + 1)
        opt.zero_grad(); loss.backward(); nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); sch.step()
        if i % 250 == 0 or i == a.steps - 1:
            print(f"step {i} loss {loss.item():.3f} {time.time() - t0:.0f}s", flush=True)
    m.eval()

    def run(split, seed, site=None, count=10):
        g = torch.Generator().manual_seed(seed); O, R, Y = [], [], []
        for _ in range(count):
            x, z, y, k = P.batch(128, split, g, 16, site)
            with torch.no_grad():
                O.append(m(x, z).float().sigmoid()[k]); R.append(simple(x, z)[k]); Y.append(y[k])
        return torch.cat(O), torch.cat(R), torch.cat(Y)
    O, R, Y = run("train", 77)
    thr = max(np.arange(.3, .95, .05), key=lambda q: scores(O > q, Y)[2])
    cut = max(np.arange(.05, 1, .025), key=lambda q: scores(R > q, Y)[2])
    torch.save(dict(state=m.state_dict(), threshold=float(thr), bands=["green", "red", "nir"], painted_digging=True), MODEL)
    rows = []
    for s in HOLD:
        O, R, Y = run("test", 5, s)
        for name, q in (("AI", O > thr), ("simple_rule", R > cut)):
            rows += [[f"LISS4_{name}", s, k, round(v, 3), len(Y), "painted digging on real 5 m pairs, ground kept out of training"]
                     for k, v in zip(("precision", "recall", "F1"), scores(q, Y))]
    f = h.c.APP_DATA / "metrics" / "liss4_change.csv"; f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(["model", "aoi", "metric", "value", "n", "notes"]); w.writerows(rows)
    print("cut-offs", thr, cut); print(f.read_text())
