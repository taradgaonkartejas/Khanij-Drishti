"""L5: vegetation, forest, bare-ground and water change in the 500 m ring around each lease (other leases left out).

Writes 14_app_data/l5/env_change.csv (DATA_CONTRACT.md section 13) from real Sentinel-2 scenes. The lease outlines are
SIMULATED, the change is not; real leases with a published outline (app/reference_leases) are measured the same way.
Sites without Sentinel-2 scenes or a WorldCover tile in 07_landcover_water are skipped. Rules, on the earliest and latest clear dry-season scenes:

  vegetation loss  ESA WorldCover tree, shrub or grass; NDVI fell by more than 0.15 to below 0.45; the ground is not farmland
  forest loss      the same, tree class only
  new bare ground  bare-soil index up more than 0.1 and NDVI down more than 0.15; farmland left out
  water change     open water (NDWI > 0) gained or lost

A pixel counts only in a patch of at least 0.5 ha (the FAO minimum for forest). Farmland is left out because fallow fields look like clearing;
its change is listed in its own column. This is screening, not a compliance finding.
"""
import csv

import geopandas as gpd
import numpy as np
import rasterio
from scipy.ndimage import label
from shapely.geometry import shape

import common as c
from app.lease_import import bundled_features, footprint_features
from app.leases import lease_features

RING_M, MIN_HA = 500, 0.5
NATURAL, TREE, CROP = (10, 20, 30, 90, 95), 10, 40


def patches(m, px_ha):
    lab, n = label(m, np.ones((3, 3)))
    size = np.bincount(lab.ravel()) * px_ha
    keep = size >= MIN_HA
    keep[0] = False
    return keep[lab]


def site_change(site):
    ok = c.scenes(site)
    dry = [s for s in ok if s[0][5:7] in ("12", "01")]
    (d0, p0), (d1, p1) = dry[0], dry[-1]
    g = c.grid_of(p0)
    (x0, v0), (x1, v1) = c.load_scene(p0, g), c.load_scene(p1, g)
    e = 1e-6
    ndvi = lambda x: (x[3] - x[2]) / (x[3] + x[2] + e)
    ndwi = lambda x: (x[1] - x[3]) / (x[1] + x[3] + e)
    bsi = lambda x: ((x[5] + x[2]) - (x[3] + x[0])) / ((x[5] + x[2]) + (x[3] + x[0]) + e)
    wc = c.warp_to(c.DATA / "07_landcover_water" / f"{site}_ESA_WorldCover_2021.tif", g)
    ok, dn = v0 & v1, ndvi(x1) - ndvi(x0)
    ha = abs(g["transform"].a * g["transform"].e) / 1e4
    loss = ok & (dn < -.15) & (ndvi(x1) < .45)
    bare = ok & (bsi(x1) - bsi(x0) > .1) & (dn < -.15)
    ids = []
    for p in (p0, p1):
        with rasterio.open(p) as d:
            ids.append(d.tags().get("item_id") or p.stem)
    return dict(grid=g, ha=ha, d0=d0, d1=d1, scenes=ids, layers=dict(
        veg_loss_outside_ha=patches(loss & np.isin(wc, NATURAL), ha), forest_loss_outside_ha=patches(loss & (wc == TREE), ha),
        new_bare_outside_ha=patches(bare & (wc != CROP), ha), water_change_ha=patches(ok & ((ndwi(x0) > 0) != (ndwi(x1) > 0)), ha),
        farmland_change_ha=patches(bare & (wc == CROP), ha)))


def main():
    out, sites = [], {}
    have = {a for a in c.SITES if (c.DATA / "07_landcover_water" / f"{a}_ESA_WorldCover_2021.tif").is_file()}
    real = bundled_features()[0]
    prints = footprint_features(real)            # REAL_LEASE_DISTRICTS: mapped mine outlines as real leases
    ids = {f["properties"]["lease_id"] for f in prints}
    real = [f for f in real if f["properties"]["lease_id"] not in ids] + prints
    leases = [f for f in lease_features() + real if f["properties"].get("aoi_id") in have]
    every = gpd.GeoSeries([shape(f["geometry"]) for f in leases], crs=4326)
    for f in leases:
        p = f["properties"]
        s = sites.setdefault(p["aoi_id"], None) or site_change(p["aoi_id"])
        sites[p["aoi_id"]] = s
        geom = gpd.GeoSeries([shape(f["geometry"])], crs=4326).to_crs(s["grid"]["crs"])
        ring = c.burn(gpd.GeoDataFrame(geometry=geom.buffer(RING_M).difference(every.to_crs(geom.crs).union_all()), crs=geom.crs), s["grid"])
        row = {k: round(float((m & ring).sum() * s["ha"]), 2) for k, m in s["layers"].items()}
        out.append(dict(lease_id=p["lease_id"], **row, before_date=s["d0"], after_date=s["d1"], scenes=";".join(s["scenes"]),
                        simulated="false", record_id=f"L5-S2-{p['lease_id']}"))
        print(p["lease_id"], row)
    d = c.APP_DATA / "l5"
    d.mkdir(exist_ok=True)
    with open(d / "env_change.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, out[0].keys())
        w.writeheader()
        w.writerows(out)


if __name__ == "__main__":
    main()
