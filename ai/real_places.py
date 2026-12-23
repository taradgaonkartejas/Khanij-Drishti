"""REAL before/after places for the app, from 5 m LISS-IV pictures (two real dates, nothing painted).

    python ai/real_places.py            # after train_liss4_change.py; adds the places to 14_app_data/before_after/index.json

The line is the mine outline from OpenStreetMap: it shows where a mine was mapped, it is not the legal lease line.
The marks are what the AI suspects. Nobody has checked them on the ground.
"""
import json

import numpy as np
from affine import Affine
from scipy.ndimage import binary_closing, binary_opening
from shapely.geometry import mapping, shape

import hyper as h
import train_liss4_change as t
from make_before_after import lonlat_picture, polygons, save_jpg

MIN_HA = 1.5          # smaller marks are left out, so the officer sees only the main ones
# id: folder, name, mineral, district, before, after, OSM outline, app id, middle of the picture (UTM metres), half width (m)
# The Durgapur picture stops before the neighbouring mine to the east.
PLACES = {
    "MH_Durgapur_coal_real": ("MH_Chandrapur_coal", "Durgapur coal mine, Chandrapur", "coal", "Chandrapur",
                              "2024-01-10", "2025-12-30", "w62114555", "MH-CHD-DURGAPUR", (323800, 2215300), 1450),
}


def outline(folder, osm_id):
    f = sorted((h.c.APP_DATA / "osm_mines" / folder).glob("*.geojson"))[-1]
    q = next(q for q in json.loads(f.read_text(encoding="utf-8"))["features"] if q["properties"].get("osm_id") == osm_id)
    g = max(getattr(shape(q["geometry"]), "geoms", [shape(q["geometry"])]), key=lambda p: p.area)
    return g, q["properties"].get("operator")


def picture(a, hi=None):
    """Natural-looking colour. LISS-IV has no blue band, so blue is estimated from green (as in liss4_overlays.py)."""
    v = np.stack([a[1], (3 * a[0] + a[2]) / 4, a[0]], -1)
    lo, hi = (np.percentile(v, 1, (0, 1)), np.percentile(v, 99.3, (0, 1))) if hi is None else hi
    return (np.clip((v - lo) / (hi - lo), 0, 1) ** .9 * 255).astype("uint8")


def place(pid, model, thr, cache={}):
    folder, name, mineral, district, d1, d2, osm, app_id, (x, y), half = PLACES[pid]
    if (folder, d1, d2) not in cache:
        a, _, g = t.read(folder, d1); b, _, _ = t.read(folder, d2)
        cache[folder, d1, d2] = a, b, g, t.predict(model, a, b)
    a, b, g, p = cache[folder, d1, d2]
    box = (x - half, y - half, x + half, y + half)
    m = 40                                          # a little extra ground, so the turned picture has no empty corners
    (c0, r0), (c1, r1) = (~g["transform"] * v for v in ((box[0], box[3]), (box[2], box[1])))
    r0, r1, c0, c1 = max(int(r0) - m, 0), min(int(r1) + m, g["height"]), max(int(c0) - m, 0), min(int(c1) + m, g["width"])
    cut, tr = (slice(None), slice(r0, r1), slice(c0, c1)), g["transform"] * Affine.translation(c0, r0)
    for nm, q in (("before", a[cut]), ("after", b[cut])):
        im, bounds = lonlat_picture(picture(q), tr, g["crs"], box, 1100)
        save_jpg(h.OUT / pid / f"{nm}.jpg", im)
    found = binary_opening(binary_closing(p[cut[1:]] > thr, iterations=2), iterations=1)
    line, operator = outline(folder, osm)
    frame = shape(dict(type="Polygon", coordinates=[[(bounds[0], bounds[1]), (bounds[2], bounds[1]), (bounds[2], bounds[3]), (bounds[0], bounds[3])]]))
    dig = []
    for geo, area in polygons(found, tr, g["crs"], int(MIN_HA * 1e4 / 25), 4):
        q = shape(geo).buffer(0)
        seen = q.intersection(frame)
        if seen.area < .7 * q.area:
            continue                                # cut by the picture edge: not shown rather than half shown
        dig.append(dict(geometry=geo, area_ha=round(area / 1e4, 1), outside_ha=round(area / 1e4 * q.difference(line.buffer(0)).area / q.area, 1)))
    credit = "LISS-IV 5 m (c) NRSC/ISRO, Bhoonidhi. Mine line (c) OpenStreetMap contributors"
    return dict(id=pid, kind="mine", name=name, mineral=mineral, district=district, state="Maharashtra", bounds=bounds,
                before=dict(photo=f"{pid}/before.jpg", date=d1, simulated=False), after=dict(photo=f"{pid}/after.jpg", date=d2, simulated=False),
                lease=dict(id=app_id, demo=False, quality="mine_footprint", operator=operator, geometry=mapping(line)),
                source=credit, bands=3, pixel_m=5.0, digging=dig, vehicles=[])


def add(sites):
    """Put the real places first in the app's list."""
    model, thr = t.load_model()
    real = [place(p, model, thr) for p in PLACES]
    for s in real:
        print(s["id"], [(d["area_ha"], d["outside_ha"]) for d in s["digging"]], flush=True)
    return real + [s for s in sites if s["id"] not in PLACES]


if __name__ == "__main__":
    f = h.OUT / "index.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    d["sites"] = add(d["sites"])
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
