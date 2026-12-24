"""Mineral maps from a NASA EMIT before/after pair (same sensor, 285 bands, 60 m) for the Hyperspectral check.

    python ai/emit_minerals.py                                  # every site that has EMIT scenes on two dates
    python ai/emit_minerals.py --aoi JH_Jharia_coal --before 2024-04-20 --after 2025-02-03

Reads data/05c_hyperspectral/<aoi>/EMIT_<date>_*.tif (+ .json) from ai/fetch_emit.py. Strips from the same date are
mosaicked. Each date is cut to the site window in data/14_app_data/before_after/index.json and classified per pixel
from absorption features (continuum-removed band depth), the usual screening approach for imaging spectrometers:

  water      NIR below green and dark
  plants     NDVI > 0.30
  coal/dark  mean reflectance < 0.09                  (coal, burnt ground, wet dumps; also deep shadow)
  carbonate  band depth at 2335 nm > 0.08 and deeper than the clay band   (dolomite / calcite: Zawar host rock)
  clay       band depth at 2205 nm > 0.10             (Al-OH clays, weathered overburden; also clay-rich soils)
  iron oxide band depth at 900 nm  > 0.08             (hematite / goethite, laterite)
  bare       anything else

These are screening labels, not assays: 60 m pixels mix several surfaces and the thresholds are generic. A pixel that
was plants, water or other bare ground before and is coal, clay, carbonate or iron oxide after counts as "newly
exposed" (plants -> bare alone is left out, because crops do that every season).

Writes data/14_app_data/before_after/<site>/emit_{before,after}.png (class map, no data transparent) and
emit_min_{before,after}.png (R = iron oxide, G = clay, B = carbonate band depth), and adds an "emit" block to the
site's entry in index.json (other keys untouched). Needs: numpy, rasterio, pillow.
"""
from __future__ import annotations

import argparse
import json
import warnings
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.windows import from_bounds

warnings.filterwarnings("ignore", message="Mean of empty slice")
ROOT = Path(__file__).resolve().parents[1]
HYPER = ROOT / "data" / "05c_hyperspectral"
OUT = ROOT / "data" / "14_app_data" / "before_after"
# EMIT folder -> before/after site id. Chandrapur's real site is the Durgapur mine.
SITES = {"JH_Jharia_coal": "JH_Jharia_coal", "RJ_Zawar_zinc": "RJ_Zawar_zinc", "MH_Chandrapur_coal": "MH_Durgapur_coal_real"}

CLASSES = [  # key, label, RGBA; order = class code 1..n
    ("water", "Water", (37, 99, 235, 255)),
    ("plants", "Plants", (34, 139, 34, 255)),
    ("coal", "Coal / dark ground", (30, 30, 30, 255)),
    ("carbonate", "Carbonate (dolomite, calcite)", (125, 211, 252, 255)),
    ("clay", "Clay", (236, 72, 153, 255)),
    ("iron", "Iron oxide", (194, 65, 12, 255)),
    ("bare", "Other bare ground", (214, 196, 160, 255)),
]
CODE = {k: i + 1 for i, (k, _, _) in enumerate(CLASSES)}
# "Bare" is left out: crops and seasonal dry-down turn plants into bare soil without any digging.
EXPOSED = ("coal", "carbonate", "clay", "iron")
DATE_RE = re.compile(r"EMIT_(\d{4}-\d{2}-\d{2})_")


def scenes(aoi: str) -> dict[str, list[Path]]:
    by_date: dict[str, list[Path]] = defaultdict(list)
    for tif in sorted((HYPER / aoi).glob("EMIT_*.tif")):
        m = DATE_RE.match(tif.name)
        if m and tif.with_suffix(".json").exists():
            by_date[m.group(1)].append(tif)
    return dict(by_date)


def read_date(tifs: list[Path], bounds: list[float]) -> tuple[np.ndarray, np.ndarray, rasterio.Affine]:
    """Mosaic same-date strips over the site window: first valid value wins. Returns cube (bands, h, w), wavelengths."""
    cube = transform = None
    for tif in tifs:
        with rasterio.open(tif) as src:
            win = from_bounds(*bounds, transform=src.transform).round_offsets().round_lengths()
            arr = src.read(window=win, boundless=True, fill_value=src.nodata).astype("float32")
            arr[(arr == src.nodata) | ~np.isfinite(arr) | (arr < -0.05)] = np.nan
            if cube is None:
                cube, transform = arr, src.window_transform(win)
            else:
                fill = np.isnan(cube[0]) & np.isfinite(arr[0])
                cube[:, fill] = arr[:, fill]
    meta = json.loads(tifs[0].with_suffix(".json").read_text(encoding="utf-8"))
    wl = np.asarray(meta["wavelength_nm"], "float32")
    good = np.asarray(meta.get("good_band", [1] * len(wl)), bool)
    cube[~good] = np.nan
    return cube, wl, transform


def band(cube: np.ndarray, wl: np.ndarray, nm: float, half: float = 12) -> np.ndarray:
    sel = np.abs(wl - nm) <= half
    return np.nanmean(cube[sel], axis=0) if sel.any() else np.full(cube.shape[1:], np.nan, "float32")


def depth(cube, wl, centre, left, right) -> np.ndarray:
    """Continuum-removed band depth: 1 - R(centre) / straight line between the two shoulders."""
    rl, rc, rr = band(cube, wl, left), band(cube, wl, centre), band(cube, wl, right)
    cont = rl + (rr - rl) * (centre - left) / (right - left)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.clip(1 - rc / cont, -1, 1)


def classify(cube: np.ndarray, wl: np.ndarray) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    green, red, nir = band(cube, wl, 560), band(cube, wl, 660), band(cube, wl, 860)
    vis_swir = (wl >= 450) & (wl <= 2400)
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (nir - red) / (nir + red)
        albedo = np.nanmean(cube[vis_swir], axis=0)
    feats = {"clay": depth(cube, wl, 2205, 2140, 2250), "carbonate": depth(cube, wl, 2335, 2280, 2390),
             "iron": depth(cube, wl, 900, 760, 1020)}
    valid = np.isfinite(ndvi) & np.isfinite(albedo)
    cls = np.zeros(ndvi.shape, "uint8")
    rules = [  # later rules do not overwrite earlier ones
        ("water", (green > nir) & (nir < 0.08)),
        ("plants", ndvi > 0.30),
        ("coal", albedo < 0.09),
        ("carbonate", (feats["carbonate"] > 0.08) & (feats["carbonate"] > feats["clay"])),
        ("clay", feats["clay"] > 0.10),
        ("iron", feats["iron"] > 0.08),
        ("bare", np.ones_like(valid)),
    ]
    for key, mask in rules:
        cls[(cls == 0) & valid & np.nan_to_num(mask).astype(bool)] = CODE[key]
    return cls, feats


def pixel_ha(transform, shape, lat: float) -> float:
    m_lon = abs(transform.a) * 111320 * np.cos(np.radians(lat))
    m_lat = abs(transform.e) * 110540
    return m_lon * m_lat / 1e4


def save_classes(cls: np.ndarray, path: Path, scale: int) -> None:
    lut = np.zeros((256, 4), "uint8")
    for k, _, rgba in CLASSES:
        lut[CODE[k]] = rgba
    img = Image.fromarray(lut[cls], "RGBA")
    img.resize((cls.shape[1] * scale, cls.shape[0] * scale), Image.NEAREST).save(path)


def save_minerals(feats: dict[str, np.ndarray], valid: np.ndarray, path: Path, scale: int) -> None:
    rgba = np.zeros((*valid.shape, 4), "uint8")
    for i, k in enumerate(("iron", "clay", "carbonate")):
        rgba[..., i] = (np.clip(np.nan_to_num(feats[k]) / 0.15, 0, 1) * 255).astype("uint8")
    rgba[..., 3] = np.where(valid, 255, 0)
    img = Image.fromarray(rgba, "RGBA")
    img.resize((valid.shape[1] * scale, valid.shape[0] * scale), Image.NEAREST).save(path)


def run(aoi: str, before: str | None, after: str | None, index: dict) -> bool:
    site_id = SITES.get(aoi, aoi)
    site = next((s for s in index["sites"] if s["id"] == site_id), None)
    if site is None:
        print(f"{aoi}: no before/after site '{site_id}' in index.json (run ai/real_before_after.py first)")
        return False
    found = scenes(aoi)
    dates = sorted(found)
    before = before or (dates[0] if dates else None)
    after = after or (dates[-1] if dates else None)
    if not before or not after or before == after or before not in found or after not in found:
        print(f"{aoi}: needs EMIT scenes on two dates (have: {', '.join(dates) or 'none'})")
        return False
    bounds = site["bounds"]
    lat = (bounds[1] + bounds[3]) / 2
    d = OUT / site_id
    d.mkdir(parents=True, exist_ok=True)
    maps, areas, px_ha = {}, {}, None
    for side, date in (("before", before), ("after", after)):
        cube, wl, transform = read_date(found[date], bounds)
        cls, feats = classify(cube, wl)
        if (cls > 0).mean() < 0.3:
            print(f"{aoi}: the {date} scene covers only {(cls > 0).mean():.0%} of the site window; pick another date "
                  f"with --{side} (have: {', '.join(dates)})")
            return False
        px_ha = pixel_ha(transform, cls.shape, lat)
        scale = max(1, round(600 / max(cls.shape)))
        save_classes(cls, d / f"emit_{side}.png", scale)
        save_minerals(feats, cls > 0, d / f"emit_min_{side}.png", scale)
        maps[side] = cls
        areas[side] = {k: round(float((cls == CODE[k]).sum() * px_ha), 1) for k, _, _ in CLASSES}
        valid_frac = float((cls > 0).mean())
        print(f"  {side} {date}: {cls.shape[1]}x{cls.shape[0]} px, {valid_frac:.0%} valid, "
              + ", ".join(f"{k} {v} ha" for k, v in areas[side].items() if v))
    b, a = maps["before"], maps["after"]
    both = (b > 0) & (a > 0)
    green_before = np.isin(b, [CODE["plants"], CODE["water"], CODE["bare"]])
    exposed_after = np.isin(a, [CODE[k] for k in EXPOSED])
    newly = both & green_before & exposed_after
    by_kind = {k: round(float((newly & (a == CODE[k])).sum() * px_ha), 1) for k in EXPOSED}
    site["emit"] = {
        "sensor": "EMIT L2A reflectance (NASA JPL / LP DAAC), 285 bands, 60 m",
        "before": {"date": before, "photo": f"{site_id}/emit_before.png", "minerals": f"{site_id}/emit_min_before.png",
                   "granules": [p.stem for p in found[before]]},
        "after": {"date": after, "photo": f"{site_id}/emit_after.png", "minerals": f"{site_id}/emit_min_after.png",
                  "granules": [p.stem for p in found[after]]},
        "classes": [{"key": k, "label": label, "color": "#%02x%02x%02x" % rgba[:3]} for k, label, rgba in CLASSES],
        "area_ha": areas,
        "newly_exposed_ha": round(float(newly.sum() * px_ha), 1),
        "newly_exposed_by_kind_ha": by_kind,
        "pixel_m": 60,
        "method": "Per-pixel band depth at 900 nm (iron oxide), 2205 nm (clay) and 2335 nm (carbonate), NDVI and mean "
                  "reflectance; screening labels, not assays. Newly exposed = plants, water or bare soil before, coal or mineral "
                  "ground after; plants turning into plain bare soil is not counted (crops do that every season).",
        "credit": "EMIT data: NASA JPL, distributed by the LP DAAC (public domain).",
    }
    print(f"{aoi} -> {site_id}: newly exposed {site['emit']['newly_exposed_ha']} ha "
          f"({', '.join(f'{k} {v}' for k, v in by_kind.items() if v)})")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aoi", action="append", help="EMIT folder under data/05c_hyperspectral (repeatable)")
    ap.add_argument("--before", help="YYYY-MM-DD (default: earliest EMIT date)")
    ap.add_argument("--after", help="YYYY-MM-DD (default: latest EMIT date)")
    args = ap.parse_args()
    idx_path = OUT / "index.json"
    if not idx_path.exists():
        sys.exit(f"{idx_path} not found: run ai/real_before_after.py first.")
    index = json.loads(idx_path.read_text(encoding="utf-8"))
    aois = args.aoi or [p.name for p in sorted(HYPER.iterdir()) if p.is_dir() and any(p.glob("EMIT_*.tif"))]
    done = [a for a in aois if run(a, args.before, args.after, index)]
    if done:
        idx_path.write_text(json.dumps(index, indent=1), encoding="utf-8")
        print(f"updated {idx_path} for {', '.join(done)}")
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
