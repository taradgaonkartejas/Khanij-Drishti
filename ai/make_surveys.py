"""SIMULATED yearly survey elevation models for one demo lease per district, and the volume series measured from them.

No recent survey exists, and the stored global models end in 2015. Each surface starts from the real Copernicus model at
5 m; a pit is then cut whose volume equals that year's total in l2/survey_volumes.csv, with 0.15 m noise. Leases planted as
outside_boundary get a quarter of the 2025 pit outside the lease. The app then measures the volume without knowing it.

    python ai/make_surveys.py            # writes 14_app_data/l2/surveys/<lease>/SIMULATED_*.tif
    python ai/make_surveys.py --upload   # also loads them into the running app, measures, writes l2/volume_series.csv
"""
import argparse
import json
import os
import urllib.request
import uuid

import geopandas as gpd
import numpy as np
import pandas as pd
import common as c
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from shapely.geometry import shape

from app.leases import lease_features

LEASES = ("MH-CHD-ML-101", "MH-GAD-ML-202", "MH-NGP-ML-303")
DATES = ("2023-12-31", "2024-12-31", "2025-12-31")
RES, MEAN_DEPTH, NOISE = 5.0, 8.0, 0.15
API = os.environ.get("KD_API", "http://localhost:8000")
OUT = c.APP_DATA / "l2" / "surveys"


def pit(z, xy, zone, centre, volume):
    """Cut a smooth bowl of exactly `volume` m3 at `centre`, kept inside `zone`."""
    d = np.where(zone, np.hypot(xy[0] - centre[0], xy[1] - centre[1]), np.inf)
    depth = min(MEAN_DEPTH, max(3.0, (volume / 5000) ** .5))
    n = max(int(volume / depth / RES ** 2), 50)
    r = np.partition(d.ravel(), n)[n]
    if not np.isfinite(r):
        raise SystemExit("the pit does not fit in its zone")
    shape_ = np.where(d <= r, (1 - (d / r) ** 2).clip(0) ** .5 + .15, 0)
    return z - shape_ * volume / (shape_.sum() * RES ** 2)


def build(lid, vols):
    f = next(f for f in lease_features() if f["properties"]["lease_id"] == lid)
    site, scenario = f["properties"]["aoi_id"], f["properties"]["planted_scenario"]
    crs = c.grid_of(c.scenes(site)[0][1])["crs"]
    lease = gpd.GeoSeries([shape(f["geometry"])], crs=4326).to_crs(crs)
    ring = lease.buffer(500)
    w, s, e, n = lease.buffer(900).total_bounds
    g = dict(crs=crs, transform=from_origin(np.floor(w), np.ceil(n), RES, RES), width=int((e - w) / RES), height=int((n - s) / RES))
    z = np.zeros((g["height"], g["width"]), "float32")
    with rasterio.open(c.DATA / "04_dem" / site / f"{site}_COPDEM30_DSM_2011-2015.tif") as d:
        reproject(rasterio.band(d, 1), z, dst_crs=crs, dst_transform=g["transform"], resampling=Resampling.cubic_spline)
    inside = c.burn(gpd.GeoDataFrame(geometry=lease.buffer(-15)), g)
    outside = c.burn(gpd.GeoDataFrame(geometry=ring.buffer(-15).difference(lease.buffer(15))), g)
    col, row = np.meshgrid(np.arange(g["width"]), np.arange(g["height"]))
    xy = (g["transform"].c + (col + .5) * RES, g["transform"].f - (row + .5) * RES)
    b, rng = lease.total_bounds, np.random.default_rng(int(lid[-3:]))
    cx, cy, wd, hg = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b[2] - b[0], b[3] - b[1]
    (OUT / lid).mkdir(parents=True, exist_ok=True)
    truth = []
    for i, date in enumerate(DATES):
        if i:
            v = vols[date[:4]]
            out = v * .25 if scenario == "outside_boundary" and date > "2025" else 0
            z = pit(z, xy, inside, (cx + (.12 if i == 1 else -.12) * wd, cy + (.15 if i == 1 else -.15) * hg), v - out)
            if out:
                z = pit(z, xy, outside, (b[2] + 200 if lid == "MH-CHD-ML-101" else b[0] - 200, b[3] - .3 * hg), out)   # the side with real clearing
            truth.append((date, v - out, out))
        p = OUT / lid / f"SIMULATED_SURVEY_{lid}_{date}.tif"
        with rasterio.open(p, "w", driver="GTiff", dtype="float32", count=1, compress="deflate", predictor=3, tiled=True, nodata=-9999, **g) as d:
            d.write((z + rng.normal(0, NOISE, z.shape)).round(2).astype("float32"), 1)
            d.update_tags(SIMULATED="true", survey_date=date, note="Made by ai/make_surveys.py. Not a real survey.")
    return truth


def call(method, path, body=None, headers=None):
    with urllib.request.urlopen(urllib.request.Request(API + path, data=body, method=method, headers=headers or {}), timeout=300) as r:
        return json.loads(r.read())


def upload(lid, date):
    p = OUT / lid / f"SIMULATED_SURVEY_{lid}_{date}.tif"
    dems = call("GET", f"/leases/{lid}/dems")
    for d in dems["dems"] if isinstance(dems, dict) else dems:
        if d.get("filename") == p.name:
            return d["name"]
    b, parts = uuid.uuid4().hex, []
    for k, v in dict(survey_date=date, officer="SIMULATED survey generator", vertical_datum="EGM2008 (from Copernicus DEM)").items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="dem"; filename="{p.name}"\r\nContent-Type: image/tiff\r\n\r\n'.encode()
                 + p.read_bytes() + f"\r\n--{b}--\r\n".encode())
    return call("POST", f"/leases/{lid}/survey-dems", b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={b}"})["name"]


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--upload", action="store_true")
    a = a.parse_args()
    sv = pd.read_csv(c.APP_DATA / "l2" / "survey_volumes.csv", dtype={"month": str})
    rows, met = [], []
    for lid in LEASES:
        x = sv[sv.lease_id == lid]
        truth = build(lid, x.groupby(x.month.str[:4]).volume_m3.sum().astype(float).to_dict())
        print(lid, [(d, round(i), round(o)) for d, i, o in truth])
        if not a.upload:
            continue
        names = [upload(lid, d) for d in DATES]
        for k, (date, tin, tout) in enumerate(truth):
            r = call("POST", f"/leases/{lid}/volume", json.dumps(dict(before=names[k], after=names[k + 1], officer="SIMULATED survey generator")).encode(),
                     {"Content-Type": "application/json"})
            zl, zr = r["zones"]["lease"], r["zones"]["ring"]
            rows.append(dict(lease_id=lid, period_start=DATES[k], period_end=date, planted_inside_m3=round(tin), measured_inside_m3=zl["cut_m3"],
                             inside_unc_m3_1sigma=zl["cut_unc_m3"], planted_outside_m3=round(tout), measured_outside_m3=zr["cut_m3"],
                             outside_unc_m3_1sigma=zr["cut_unc_m3"], simulated=True))
            met.append(["M5", next(f["properties"]["aoi_id"] for f in lease_features() if f["properties"]["lease_id"] == lid),
                        f"{lid}_{date[:4]}_error_pct", round(100 * (zl["cut_m3"] + zr["cut_m3"]) / (tin + tout) - 100, 2), 1,
                        "SIMULATED surveys; measured minus planted volume, percent"])
            print("  ", rows[-1])
    if rows:
        pd.DataFrame(rows).to_csv(c.APP_DATA / "l2" / "volume_series.csv", index=False)
        pd.DataFrame(met, columns=["model", "aoi", "metric", "value", "n", "notes"]).to_csv(c.APP_DATA / "metrics" / "m5_volume.csv", index=False)
