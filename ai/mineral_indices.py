"""Mineral index maps from Sentinel-2 for the app (Change review "Mineral" switch, step 2 3D drape).

    python ai/mineral_indices.py                                   # the demo pairs of all three districts
    python ai/mineral_indices.py --aoi MH_Nagpur_manganese --dates 2024-01-13 2025-12-13

Sentinel-2 is multispectral, not hyperspectral: these are standard band ratios for exposed rock and soil, a
screening layer that says where to look, never a mineral identification or grade. Reads
data/05_sentinel2/<aoi>/S2_<date>_cc*.tif (bands B02 B03 B04 B08 B8A B11 B12 SCL) and writes, per date, into
data/14_app_data/rasters/<aoi>/ one PNG + .bounds.json per index:

  s2min_ironoxide_<date>.png  kind s2_min_ironoxide  B04 / B02            ferric iron oxide (haematite, laterite, iron ore)
  s2min_ferrous_<date>.png    kind s2_min_ferrous    B12/B8A + B03/B04    ferrous iron (fresh mafic rock, some Mn ores)
  s2min_clay_<date>.png       kind s2_min_clay       B11 / B12            clay and hydroxyl-bearing alteration, sand
  s2min_darkore_<date>.png    kind s2_min_darkore    1 - (B11 + B12) / 2  dark bare ground: coal, coal dumps, Mn oxide

Only bare ground is coloured (NDVI < 0.3, not water, not cloud or shadow in SCL). Each index is stretched between
the 75th and 99.5th percentile of the bare-ground pixels of that scene and drawn with one ramp (pale yellow to dark
red) over a dimmed grey copy of the scene, so the image reads on its own and in the before/after swipe.
Values are relative within one scene; do not compare colours across districts or dates.

The API registers the PNGs on the next data load (python -m app.load, or scripts/demo_up.sh --fresh).
Imagery: Copernicus Sentinel-2 (ESA), processed.
"""
import argparse
import json
import pathlib

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import Resampling, calculate_default_transform, reproject

ROOT = pathlib.Path(__file__).resolve().parents[1]
CREDIT = "Sentinel-2 10-20 m (c) ESA Copernicus"
PAIRS = {  # the demo change pairs (scripts/demo_seed.py)
    "MH_Chandrapur_coal": ("2024-01-08", "2025-12-28"),
    "MH_Surjagarh_Gadchiroli_iron": ("2024-01-08", "2025-12-28"),
    "MH_Nagpur_manganese": ("2024-01-13", "2025-12-13"),
}
INDICES = {
    "ironoxide": "Iron oxide (B4/B2)",
    "ferrous": "Ferrous iron (B12/B8A + B3/B4)",
    "clay": "Clay / hydroxyl (B11/B12)",
    "darkore": "Dark ore / coal (low SWIR)",
}
# One sequential hue family: pale yellow (low) to dark red (high).
RAMP = np.array([[255, 237, 160], [254, 178, 76], [240, 59, 32], [165, 15, 21]], np.float32)
SCL_BAD = {0, 1, 3, 6, 8, 9, 10, 11}   # nodata, saturated, shadow, water, cloud medium/high, cirrus, snow


def _ramp(v: np.ndarray) -> np.ndarray:
    x = np.clip(v, 0, 1) * (len(RAMP) - 1)
    i = np.minimum(x.astype(int), len(RAMP) - 2)
    f = (x - i)[..., None]
    return RAMP[i] * (1 - f) + RAMP[i + 1] * f


def load(path: pathlib.Path):
    with rasterio.open(path) as s:
        t, w, h = calculate_default_transform(s.crs, "EPSG:4326", s.width, s.height, *s.bounds)
        out = np.zeros((s.count, h, w), np.float32)
        for i in range(s.count):
            reproject(rasterio.band(s, i + 1), out[i], src_transform=s.transform, src_crs=s.crs, dst_transform=t,
                      dst_crs="EPSG:4326", resampling=Resampling.nearest if i == 7 else Resampling.bilinear,
                      dst_nodata=0)
    bounds = [t.c, t.f + t.e * h, t.c + t.a * w, t.f]
    return out, [round(b, 6) for b in bounds]


def indices(cube: np.ndarray):
    e = 1e-6
    b2, b3, b4, b8, b8a, b11, b12 = (cube[i] / 10000.0 for i in range(7))
    scl = cube[7].astype(int)
    valid = (cube[:7] > 0).all(0)
    ndvi = (b8 - b4) / (b8 + b4 + e)
    ndwi = (b3 - b8) / (b3 + b8 + e)
    bare = valid & (ndvi < 0.3) & (ndwi < 0) & ~np.isin(scl, list(SCL_BAD))
    idx = {
        "ironoxide": b4 / (b2 + e),
        "ferrous": b12 / (b8a + e) + b3 / (b4 + e),
        "clay": b11 / (b12 + e),
        "darkore": 1 - (b11 + b12) / 2,
    }
    grey = np.clip((0.3 * b4 + 0.59 * b3 + 0.11 * b2) / 0.25, 0, 1)
    return idx, bare, valid, grey


def render(v: np.ndarray, bare: np.ndarray, valid: np.ndarray, grey: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(v[bare], (75, 99.5)) if bare.sum() > 100 else (0.0, 1.0)
    s = np.clip((v - lo) / max(hi - lo, 1e-6), 0, 1)
    base = np.repeat((grey * 150 + 40)[..., None], 3, -1)          # dimmed scene, 40..190
    show = bare & (s > 0)
    a = (0.35 + 0.65 * s)[..., None]
    rgb = np.where(show[..., None], _ramp(s) * a + base * (1 - a), base)
    alpha = np.where(valid, 255, 0)
    return np.dstack([rgb, alpha]).astype(np.uint8)


def run(data: pathlib.Path, aoi: str, dates: list[str]) -> list[pathlib.Path]:
    out_dir = data / "14_app_data" / "rasters" / aoi
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for d in dates:
        tifs = sorted((data / "05_sentinel2" / aoi).glob(f"S2_{d}_cc*.tif"))
        if not tifs:
            raise SystemExit(f"no Sentinel-2 scene for {aoi} on {d} in data/05_sentinel2/{aoi}/")
        cube, bounds = load(tifs[0])
        idx, bare, valid, grey = indices(cube)
        for key, title in INDICES.items():
            png = out_dir / f"s2min_{key}_{d}.png"
            Image.fromarray(render(idx[key], bare, valid, grey), "RGBA").save(png)
            png.with_suffix(".bounds.json").write_text(json.dumps({
                "aoi": aoi, "date": d, "bounds": bounds, "crs": "EPSG:4326", "simulated": False,
                "kind": f"s2_min_{key}", "source": tifs[0].name, "credit": CREDIT,
                "title": f"{title}, Sentinel-2 {d} (screening index, not a mineral identification)",
                "method": "band ratio on bare ground (NDVI < 0.3), stretched 75th-99.5th percentile of the scene",
            }, indent=1), encoding="utf-8")
            written.append(png)
        print(f"{aoi} {d}: bare ground {100 * bare.sum() / max(valid.sum(), 1):.0f}% of the scene")
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aoi", help="one AOI id; default: the three demo districts")
    ap.add_argument("--dates", nargs="+", help="scene dates; default: the demo before/after pair")
    ap.add_argument("--data", default=str(ROOT / "data"))
    a = ap.parse_args()
    data = pathlib.Path(a.data)
    for aoi in ([a.aoi] if a.aoi else list(PAIRS)):
        run(data, aoi, a.dates or list(PAIRS[aoi]))


if __name__ == "__main__":
    main()
