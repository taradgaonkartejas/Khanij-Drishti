"""Run the land model on every site and write app overlays (DATA_CONTRACT.md section 4) and metrics.

  m1_mine_probability   latest clear scene
  m2_change             new mine footprint where vegetation also turned to bare ground (same test as the app's AI method),
                        earliest clear dry-season scene vs the latest clear scene
  m3_riverbed_score     exposed river-sand probability x how much radar backscatter moved in the last year

The held-out scores in metrics/ come from the fold networks (each site unseen in training). The maps come from
the final network, which has seen these sites, so do not judge accuracy from the maps.
"""
import argparse
import csv
import json

import numpy as np
import common as c  # first: it repairs the PROJ path before rasterio loads
import rasterio
from matplotlib import colormaps
from PIL import Image
from rasterio.warp import Resampling, calculate_default_transform, reproject

import land_model as lm
from app import land_ai
from train_land import scores


def overlay(site, name, title, a, show, grid, date, cmap="inferno"):
    """Warp to EPSG:4326 and write a transparent PNG with its bounds."""
    b = rasterio.transform.array_bounds(grid["height"], grid["width"], grid["transform"])
    tr, w, h = calculate_default_transform(grid["crs"], "EPSG:4326", grid["width"], grid["height"], *b)
    src = np.where(show, a, np.nan).astype("float32")
    dst = np.full((h, w), np.nan, "float32")
    reproject(src, dst, src_transform=grid["transform"], src_crs=grid["crs"], dst_transform=tr, dst_crs="EPSG:4326",
              src_nodata=np.nan, dst_nodata=np.nan, resampling=Resampling.nearest)
    rgba = (colormaps[cmap](np.nan_to_num(dst).clip(0, 1)) * 255).astype("uint8")
    rgba[..., 3] = np.where(np.isfinite(dst), 210, 0)
    d = c.APP_DATA / "rasters" / site
    d.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba).save(d / f"{name}_{date}.png", optimize=True)
    meta = dict(aoi=site, kind=name, title=title, date=date, crs="EPSG:4326", simulated=False,
                bounds=[round(v, 6) for v in (tr.c, tr.f + tr.e * h, tr.c + tr.a * w, tr.f)],
                legend=dict(min=0, max=1, unit="score", colormap=cmap))
    (d / f"{name}_{date}.bounds.json").write_text(json.dumps(meta, indent=1))


def bare_gain(x0, x1):
    """The app's spectral rule: dBSI > 0.1 and dNDVI < -0.15, on reflectance without the L2A offset."""
    a, b = x0 + .1, x1 + .1
    ndvi = lambda x: (x[3] - x[2]) / (x[3] + x[2])
    bsi = lambda x: ((x[5] + x[2]) - (x[3] + x[0])) / ((x[5] + x[2]) + (x[3] + x[0]))
    return (bsi(b) - bsi(a) > .1) & (ndvi(b) - ndvi(a) < -.15)


def radar_movement(site, grid):
    """Std-dev over time of smoothed VH backscatter in dB (2025), scaled 0..1. Uses all weather, all seasons."""
    from scipy.ndimage import uniform_filter
    stack = []
    for p in sorted((c.DATA / "06_sentinel1_sar" / site).glob("S1_2025-*.tif")):
        with rasterio.open(p) as d:
            v = np.full((grid["height"], grid["width"]), np.nan, "float32")
            reproject(rasterio.band(d, 2), v, dst_crs=grid["crs"], dst_transform=grid["transform"],
                      dst_nodata=np.nan, resampling=Resampling.bilinear)
        stack.append(10 * np.log10(np.clip(uniform_filter(np.nan_to_num(v, nan=1e-3), 5), 1e-4, None)))
    return np.clip((np.std(stack, axis=0) - 1.0) / 4.0, 0, 1)


def metrics():
    rows = []
    total = {m: np.zeros((4, 4), "int64") for m in ("full", "vnir")}
    for f in sorted((c.CACHE / "folds").glob("fold*.json")):
        for site, r in json.loads(f.read_text()).items():
            for mode in total:
                cm = np.array(r[mode])
                total[mode] += cm
                for k, model in ((1, "M1"), (3, "M3")):
                    if cm[k].sum() >= 1000:
                        rows += [[model, site, f"{n}_{mode}", round(float(v), 3), int(cm[k].sum()), ""]
                                 for n, v in scores(cm, k).items()]
    for mode, cm in total.items():
        for k, model in ((1, "M1"), (3, "M3")):
            rows += [[model, "all", f"{n}_{mode}", round(float(v), 3), int(cm[k].sum()), ""] for n, v in scores(cm, k).items()]
    note = {"M1": "site unseen in training; labels: Maus 2022 / Tang & Werner 2023 polygons",
            "M3": "site unseen in training; labels: WorldCover 2021 bare ground in the river bed plus mapped channel that is dry and bare on the date (exposed sand, NOT proven mining)"}
    for model in note:
        with open(c.APP_DATA / "metrics" / f"{model.lower()}_land.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["model", "aoi", "metric", "value", "n", "notes"])
            w.writerows([*r[:5], note[model] + ("; bands under 900 nm only, as on Pixxel Firefly" if r[2].endswith("vnir") else "")]
                        for r in rows if r[0] == model)
    for r in rows:
        if r[1] == "all" or r[2] in ("F1_full", "F1_vnir"):
            print(*r[:5])


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--site", nargs="*")
    a = a.parse_args()
    (c.APP_DATA / "metrics").mkdir(parents=True, exist_ok=True)
    metrics()
    m = lm.load(c.MODELS / "khanij_land.pt", "cuda")
    for site in a.site or c.SITES:
        sc = c.scenes(site)
        d1, p1 = sc[-1]
        same_season = [s for s in sc if s[0][5:7] in ("12", "01", "03") and s[0] < "2024-06"] or sc
        d0, p0 = same_season[0]
        grid = c.grid_of(p1)
        x1, v1 = c.load_scene(p1, grid)
        x0, v0 = c.load_scene(p0, grid)
        y1, y0 = lm.predict(m, x1), lm.predict(m, x0)
        overlay(site, "m1_mine_probability", "AI: mine probability (M1)", y1[1], v1 & (y1[1] >= .3), grid, d1)
        gain = y1[1] - y0[1]
        new = v0 & v1 & bare_gain(x0, x1) & (y1[1] >= land_ai.MINE_AFTER_MIN) & (gain >= land_ai.MINE_GAIN_MIN)
        overlay(site, "m2_change", f"AI: new mine footprint since {d0} (M2)", gain, new, grid, d1, "autumn")
        s3 = y1[3] * radar_movement(site, grid)
        overlay(site, "m3_riverbed_score", "AI: riverbed sand disturbance (M3, screening)", s3, v1 & (y1[3] >= .5) & (s3 >= .1), grid, d1, "plasma")
        px = abs(grid["transform"].a * grid["transform"].e) / 1e4
        print(f"{site:28} {d0}->{d1} mine {(y1[1][v1] >= .5).sum() * px:7.0f} ha  new {new.sum() * px:6.1f} ha  "
              f"river sand {(y1[3][v1] >= .5).sum() * px:6.0f} ha", flush=True)
