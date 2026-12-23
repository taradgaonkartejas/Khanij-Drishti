"""Make the "Before and after" data for the app: mines (hyperspectral) and sand banks (close-up, with vehicles).

    python ai/make_before_after.py                  # every site; new cubes in "data/new data" are picked up
    python ai/make_before_after.py --only JH_Jharia_coal

Mines: "before" is the REAL AVIRIS-NG image, "after" is SIMULATED (hyper_synth.py).
Sand:  both close-ups are SIMULATED from a real Sentinel-2 scene (sand_scene.py); vehicles are real cut-outs.
The marks are what the AI found, not what was painted. The painted truth is only used for the score in the index.
Writes 14_app_data/before_after/ (app) and 15_synthetic_before_after/ (full-band GeoTIFF pairs for more training).
"""
import argparse
import json

import cv2
import numpy as np
import torch
from PIL import Image

import common as c
import hyper as h
import hyper_panel as hp
import hyper_synth as hs
import sand_scene as s
from affine import Affine
from pyproj import Transformer
from rasterio.features import shapes
from rasterio.warp import Resampling, reproject, transform_geom
from scipy.ndimage import binary_closing, binary_opening, label
import rasterio
from shapely.geometry import mapping, shape

VERSION = 2
# New digging, then harmless changes: (across, down, radius px), as a share of the picture shown in the app.
PLAN = {"MH_Chandrapur_coal": ([(.62, .36, 44), (.44, .63, 32)], [(.22, .30, 28)]),
        "JH_Jharia_coal": ([(.25, .93, 21), (.585, .325, 19)], [(.79, .13, 20)]),
        "RJ_Zawar_zinc": ([(.56, .42, 30), (.36, .68, 22)], [(.70, .60, 22)])}
DEFAULT = ([(.62, .36, 38), (.40, .63, 30)], [(.22, .30, 26)])


def polygons(mask, transform, crs, min_px, simplify):
    """[(polygon in lon/lat, area m2)], biggest first."""
    out, px = [], abs(transform.determinant)
    lab, n = label(mask)
    for i in range(1, n + 1):
        m = lab == i
        if m.sum() < min_px:
            continue
        g = max((shape(x) for x, _ in shapes(m.astype("uint8"), m, transform=transform)), key=lambda q: q.area)
        out.append((transform_geom(crs, "EPSG:4326", mapping(g.simplify(simplify)), precision=6), float(m.sum() * px)))
    return sorted(out, key=lambda v: -v[1])


def lonlat_picture(im, transform, crs, box, px, how=Resampling.cubic):
    """Warp a (H, W, channels) picture to a north-up lon/lat rectangle `box` (projected x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    t = Transformer.from_crs(crs, 4326, always_xy=True)
    lon, lat = t.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    w, e, so, n = max(lon[0], lon[2]), min(lon[1], lon[3]), max(lat[0], lat[1]), min(lat[2], lat[3])
    W = px
    H = int(round(W * (n - so) / ((e - w) * np.cos(np.radians((n + so) / 2)))))
    dst = Affine((e - w) / W, 0, w, 0, -(n - so) / H, n)
    out = np.zeros((im.shape[2], H, W), "uint8")
    for i in range(im.shape[2]):
        reproject(im[..., i], out[i], src_transform=transform, src_crs=crs, dst_transform=dst, dst_crs="EPSG:4326",
                  resampling=how)
    return out.transpose(1, 2, 0), [round(v, 6) for v in (w, so, e, n)]


def save_jpg(path, im):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(im).save(path, quality=90)


def mine_site(S, model, thr, site):
    grid, meta, path = S.info[site]
    r, k = hs.DEMO.get(site) or S.pick(site, hs.N, "train", torch.Generator().manual_seed(4))
    g = torch.Generator().manual_seed(sum(map(ord, site)))
    real = S.cut(site, r, k, hs.N)
    t = grid["transform"] * Affine.translation(k, r)
    # biggest north-up square that fits in the (turned) window
    cx, cy = t * (hs.N / 2, hs.N / 2)
    px = abs(t.determinant) ** .5
    co, si = abs(t.a) / px, abs(t.b) / px
    half = hs.N * px / (co + si) / 2 - px
    box = (cx - half, cy - half, cx + half, cy + half)

    def spot(v):
        x, y = ~t * (box[0] + v[0] * 2 * half, box[3] - v[1] * 2 * half)
        return y, x, v[2]
    digs, harmless = ([spot(v) for v in q] for q in PLAN.get(site, DEFAULT))
    after, truth = real, torch.zeros(hs.N, hs.N, dtype=torch.bool, device=S.dev)
    for y, x, rad in harmless:
        after, _ = hs.add_harmless(S, after, site, g, "test", y, x, rad)
    for y, x, rad in digs:
        after, m = hs.add_mine(S, after, site, g, "test", y, x, rad)
        truth |= m
    after = hs.nuisance(after, g, .7)
    with torch.no_grad():
        p = model(real[None], after[None]).float().sigmoid()[0]
    found = binary_opening(binary_closing((p > thr).cpu().numpy(), iterations=2), iterations=2)
    a, b = real.cpu().numpy() * h.SCALE, after.cpu().numpy() * h.SCALE
    ia, hi = h.rgb(a); ib, _ = h.rgb(b, hi)
    pa, bounds = lonlat_picture(ia, t, grid["crs"], box, 1100)
    pb, _ = lonlat_picture(ib, t, grid["crs"], box, 1100)
    save_jpg(h.OUT / site / "before.jpg", pa); save_jpg(h.OUT / site / "after.jpg", pb)
    marks = polygons(found, t, grid["crs"], 60, px * .8)
    hyper = hp.write(site, a, b, lambda im, n, how: lonlat_picture(im, t, grid["crs"], box, n, Resampling.cubic if how is None else how)[0],
                     Resampling.nearest)
    tr = truth.cpu().numpy()
    # full-band pair for more training
    d = h.CUBES / "mines" / site; d.mkdir(parents=True, exist_ok=True)
    prof = dict(driver="GTiff", height=hs.N, width=hs.N, crs=grid["crs"], transform=t, compress="deflate", predictor=2,
                tiled=True)
    for name, cube in ((f"before_REAL_{meta['date']}", a), ("after_SIMULATED", b)):
        with rasterio.open(d / f"{name}.tif", "w", count=len(cube), dtype="uint16", **prof) as f:
            f.write(np.clip(cube, 0, 65535).astype("uint16"))
            f.descriptions = tuple(f"{v:.0f} nm" for v in h.BANDS_NM)
            f.update_tags(simulated=str(name.startswith("after")), units="reflectance x 10000", source=path.name)
    with rasterio.open(d / "truth_new_digging_SIMULATED.tif", "w", count=1, dtype="uint8", **prof) as f:
        f.write(tr.astype("uint8"), 1)
    name, mineral = h.PLACES.get(site, (site, "mineral"))
    return dict(id=site, kind="mine", name=name, mineral=mineral, bounds=bounds,
                before=dict(photo=f"{site}/before.jpg", date=meta["date"], simulated=False),
                after=dict(photo=f"{site}/after.jpg", date=None, simulated=True),
                source=meta.get("credit", ""), bands=len(meta["wavelength_nm"]), pixel_m=round(px, 1), hyper=hyper,
                digging=[dict(geometry=q, area_ha=round(v / 1e4, 1)) for q, v in marks], vehicles=[],
                check=dict(painted_ha=round(float(tr.sum()) * px * px / 1e4, 1),
                           overlap=round(float((found & tr).sum() / max((found | tr).sum(), 1)), 2)))


GROUP = {"excavator": "digger", "loader_dozer": "loader", "dump_truck": "truck", "truck": "truck", "boat": "boat"}


def sand_site(det, site):
    name, date, r, k = s.PLACES[site]
    rng = np.random.default_rng([3, r])
    im, water, sand = s.ground(site, date, r, k, rng)
    before = s.finish((im * 255).astype("u1"), rng)
    im, dug, dry, spots, lines = s.dig(im, water, sand, rng)
    after, placed = s.park(im, water, dry, spots, lines, "test", rng)
    after = s.finish(after, rng)
    g = c.grid_of(next(p for d, p in c.scenes(site) if d == date))
    t = g["transform"] * Affine.translation(k, r) * Affine.scale(s.GSD / 10)
    n = s.SIZE
    box = (t.c, t.f + n * t.e, t.c + n * t.a, t.f)
    d = h.CUBES / "sand" / site; d.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(d / "before_SIMULATED.jpg"), before); cv2.imwrite(str(d / "after_SIMULATED.jpg"), after)
    (d / "vehicles_SIMULATED.json").write_text(json.dumps([dict(type=s.NAMES[b[0]], box_px=[round(float(v), 1) for v in b[1:]]) for b in placed], indent=1))
    for nm, q in (("before", before), ("after", after)):
        pic, bounds = lonlat_picture(q[..., ::-1], t, g["crs"], box, 1400)
        save_jpg(h.OUT / site / f"{nm}.jpg", pic)
    found = []
    for q in (before, after):
        o = det.predict(q, imgsz=1120, conf=.35, iou=.4, agnostic_nms=True, verbose=False)[0].boxes
        found.append([(int(z), *map(float, xy), float(cf)) for z, xy, cf in zip(o.cls, o.xyxy, o.conf)])
    # dug ground: darker than before, on dry sand, in one large piece (a plain rule on the two pictures)
    ga, gb = (cv2.GaussianBlur(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY).astype("f4"), (0, 0), 4) for q in (before, after))
    mask = binary_opening((gb < ga * .88) & (sand > .5), iterations=9)
    marks = polygons(mask, t, g["crs"], 1500, .6)
    to = Transformer.from_crs(g["crs"], 4326, always_xy=True)

    def geo(b):
        x, y = zip(*(t * p for p in ((b[1], b[2]), (b[3], b[2]), (b[3], b[4]), (b[1], b[4]), (b[1], b[2]))))
        lon, lat = to.transform(x, y)
        return dict(type="Polygon", coordinates=[[[round(a, 7), round(o, 7)] for a, o in zip(lon, lat)]])

    def over(a, b):
        w, v = min(a[3], b[3]) - max(a[1], b[1]), min(a[4], b[4]) - max(a[2], b[2])
        i = max(w, 0) * max(v, 0)
        return i / ((a[3] - a[1]) * (a[4] - a[2]) + (b[3] - b[1]) * (b[4] - b[2]) - i)
    hit = sum(any(over(f, b) > .4 for f in found[1]) for b in placed)
    return dict(id=site, kind="sand", name=name, mineral="sand", bounds=bounds,
                before=dict(photo=f"{site}/before.jpg", date=date, simulated=True),
                after=dict(photo=f"{site}/after.jpg", date=None, simulated=True),
                source="Contains modified Copernicus Sentinel data; vehicles from xView", bands=3, pixel_m=s.GSD,
                digging=[dict(geometry=q, area_ha=round(v / 1e4, 2)) for q, v in marks],
                vehicles=[dict(type=GROUP[s.NAMES[f[0]]], score=round(f[5], 2), geometry=geo(f)) for f in found[1]],
                check=dict(vehicles_placed=len(placed), vehicles_found=hit, false_marks=len(found[1]) - sum(
                    any(over(f, b) > .4 for b in placed) for f in found[1]), marks_on_before=len(found[0]),
                    painted_ha=round(float(dug.sum()) * s.GSD ** 2 / 1e4, 2)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--only", nargs="*")
    want = ap.parse_args().only
    idx = h.OUT / "index.json"
    old = {v["id"]: v for v in json.loads(idx.read_text(encoding="utf-8"))["sites"]} if idx.is_file() else {}
    mines = [m for m in h.scenes() if not want or m in want]
    if mines:
        from train_hyper_change import load_model
        S = hs.Scenes(); model, thr = load_model()
        for m in mines:
            old[m] = mine_site(S, model, thr, m); print(m, old[m]["check"], [q["area_ha"] for q in old[m]["digging"]], flush=True)
    sand = [m for m in s.PLACES if not want or m in want]
    if sand:
        from ultralytics import YOLO
        det = YOLO(str(c.MODELS / "khanij_sand_machines.pt"))
        for m in sand:
            old[m] = sand_site(det, m); print(m, old[m]["check"], [q["area_ha"] for q in old[m]["digging"]], flush=True)
    real = [v for v in old.values() if not v.get("lease", {}).get("demo", True)]          # made by real_places.py, kept as they are
    old = {k: hp.add_lease(v) for k, v in old.items() if v not in real}
    order = [*h.PLACES, *[m for m in old if m not in h.PLACES and m not in s.PLACES], *s.PLACES]
    h.OUT.mkdir(parents=True, exist_ok=True)
    idx.write_text(json.dumps(dict(version=VERSION, simulated=True, sites=[*real, *(old[m] for m in order if m in old)]),
                              ensure_ascii=False), encoding="utf-8")
    print("wrote", idx)
