"""M1 on Gadchiroli and Nagpur, two sites no network was trained on, against the mapped mines there."""
import csv

import geopandas as gpd
import numpy as np

import common as c
import land_model as lm

m = lm.load(c.MODELS / "khanij_land.pt", "cuda")
rows = []
for site in c.UNSEEN_SITES:
    date, p = c.scenes(site)[-1]
    g = c.grid_of(p)
    x, ok = c.load_scene(p, g)
    truth = c.static_labels(site, g)["mine"]
    src = "Maus 2022 / Tang & Werner 2023"
    if not truth.any():
        o = gpd.read_file(c.DATA / "02_mining_footprints" / "india_osm_quarries_mines.gpkg", bbox=tuple(c.bbox(site)))
        truth, src = c.burn(o[o.geometry.type.isin(["Polygon", "MultiPolygon"])], g), "OpenStreetMap mine outline"
    for mode in ("full", "vnir"):
        pred = lm.predict(m, x, drop_swir=mode == "vnir")[1] >= .5
        tp, fp, fn = ((a & ok).sum() for a in (pred & truth, pred & ~truth, ~pred & truth))
        for k, v in (("precision", tp / max(tp + fp, 1)), ("recall", tp / max(tp + fn, 1)), ("F1", 2 * tp / max(2 * tp + fp + fn, 1))):
            rows.append(["M1", site, f"{k}_{mode}", round(float(v), 3), int((truth & ok).sum()), f"never in training; {date}; labels: {src}"])
            print(*rows[-1][1:5])
with open(c.APP_DATA / "metrics" / "m1_unseen_sites.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["model", "aoi", "metric", "value", "n", "notes"])
    w.writerows(rows)
