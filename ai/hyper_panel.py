"""Pictures for the 2D hyperspectral panel in the app, and the demo lease line of each before/after place.

For each mine: an infrared picture (plants bright red) and a map of ground types (plain rules on the light, not an AI).
The lease lines are DEMO lines drawn for these pictures. They are not real leases.
"""
import json

import numpy as np
from PIL import Image
from shapely.geometry import shape

import hyper as h

# district, state, demo lease id, lease corners as (across, down) shares of the picture
LEASES = {
    "MH_Chandrapur_coal": ("Chandrapur", "Maharashtra", "MH-CHD-D01", [(.27, .47), (.60, .46), (.64, .80), (.30, .83)]),
    "JH_Jharia_coal": ("Dhanbad", "Jharkhand", "JH-DHN-D01",
                       [(.02, .44), (.30, .40), (.62, .415), (.77, .50), (.74, .66), (.84, .80), (.70, .975), (.02, .985)]),
    "RJ_Zawar_zinc": ("Udaipur", "Rajasthan", "RJ-UDR-D01", [(.45, .27), (.71, .30), (.73, .56), (.46, .55)]),
    "MH_Wainganga_Bhandara_sand": ("Bhandara", "Maharashtra", "MH-BHN-D01", [(.30, .04), (.82, .03), (.84, .37), (.28, .36)]),
    "MH_Tapi_Jalgaon_sand": ("Jalgaon", "Maharashtra", "MH-JLG-D01", [(.24, .30), (.46, .28), (.74, .56), (.74, .76), (.47, .77), (.24, .50)]),
}
DEFAULT = [(.30, .45), (.64, .44), (.66, .80), (.32, .82)]
KINDS = ["water", "plants", "dark", "rock", "soil"]
COLOURS = np.array([(46, 110, 170), (74, 140, 70), (52, 54, 60), (196, 194, 186), (190, 128, 78)], "uint8")


def add_lease(site):
    """Demo lease line, and how much of each suspected digging is outside it."""
    w, s, e, n = site["bounds"]
    district, state, lid, pts = LEASES.get(site["id"], (site["name"], "", f"{site['id']}-D01", DEFAULT))
    ring = [[round(w + x * (e - w), 6), round(n - y * (n - s), 6)] for x, y in (*pts, pts[0])]
    site.update(district=district, state=state, lease=dict(id=lid, demo=True, geometry=dict(type="Polygon", coordinates=[ring])))
    line = shape(site["lease"]["geometry"])
    for d in site["digging"]:
        g = shape(d["geometry"]).buffer(0)
        d["outside_ha"] = round(d["area_ha"] * g.difference(line).area / g.area, 2)
    return site


def kinds(x):
    """Ground type per pixel from (bands, H, W) reflectance x 10000."""
    b = {nm: x[h.band(nm)].astype("f4") + 1 for nm in (475, 550, 650, 850, 1650)}
    ndvi, wet = (b[850] - b[650]) / (b[850] + b[650]), (b[550] - b[850]) / (b[550] + b[850])
    vis = (b[475] + b[550] + b[650]) / 3
    grey = b[650] / b[475] < 1.78          # bare soil is much redder than rock, coal and mine ground
    return np.select([(wet > .12) & (b[1650] < 1200), ndvi > .33, grey & (vis < 620), grey], [0, 1, 2, 3], 4).astype("uint8")


def write(site_id, a, b, warp, nearest):
    """a, b: (bands, H, W) reflectance x 10000 for before and after. warp(picture, pixels, resampling) -> north-up picture."""
    out = h.OUT / site_id
    for name, x in (("before", a), ("after", b)):
        ir = np.asarray(x[[h.band(850), h.band(650), h.band(550)]], "f4")
        if name == "before":
            hi = np.percentile(ir, 99, axis=(1, 2))
        ir = (np.clip(ir / hi[:, None, None], 0, 1) ** .75 * 255).astype("uint8").transpose(1, 2, 0)
        Image.fromarray(warp(ir, 1100, None)).save(out / f"infrared_{name}.jpg", quality=88)
        k = warp(kinds(x)[..., None], 1100, nearest)[..., 0]
        Image.fromarray(COLOURS[k]).save(out / f"ground_{name}.png", optimize=True)
    return dict(kinds=KINDS, colours=["#%02x%02x%02x" % tuple(int(q) for q in c) for c in COLOURS],
                infrared={n: f"{site_id}/infrared_{n}.jpg" for n in ("before", "after")},
                ground={n: f"{site_id}/ground_{n}.png" for n in ("before", "after")})


if __name__ == "__main__":        # redraw only the lease lines
    f = h.OUT / "index.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    d["sites"] = [add_lease(s) if s.get("lease", {}).get("demo", True) else s for s in d["sites"]]
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    for s in d["sites"]:
        print(s["lease"]["id"], [(q["area_ha"], q["outside_ha"]) for q in s["digging"]])
