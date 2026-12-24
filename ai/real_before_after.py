"""Real before/after evidence for a mine: AVIRIS-NG hyperspectral (before) vs Sentinel-2 (after).

Both images are real. The window is centred on a real mine outline from OpenStreetMap (ai/fetch_osm_mines.py),
which also becomes the site's lease boundary (a mapped mine footprint, not the legal lease boundary).

    python ai/real_before_after.py --aoi JH_Jharia_coal
    python ai/real_before_after.py --aoi MH_Chandrapur_coal --osm-id w62114555

Inputs (all under data/):
  05c_hyperspectral/<aoi>/AVNG_<date>_<line>.tif (+ .json with wavelengths)   ai/fetch_aviris_ng.py download
  05_sentinel2/<aoi>/S2_<date>_cc<n>.tif                                     ai/fetch_s2_aws.py / the data pack
  14_app_data/osm_mines/<aoi>/osm_mines_<date>.geojson                       ai/fetch_osm_mines.py --aoi <aoi>

Both images are brought to Sentinel-2 bands (AVIRIS-NG's 425 narrow bands are averaged under each Sentinel-2
band) and classified with the same rule into water, plants, dark (coal, shadow, wet), bare rock/dump and soil.
"Dug" = ground that was green before (NDVI > 0.30) and is bare after (NDVI < 0.15), in patches of at least
--min-ha (NDVI is a ratio, so it holds up across the two sensors better than brightness). The two sensors differ (4-8 m vs 10 m, different dates and seasons), so dug patches are leads for a
person to check, not measurements.

Writes data/14_app_data/before_after/<aoi>/{before,after,infrared_*,ground_*,liss_*}.png (no data transparent) and replaces the <aoi> entry in
data/14_app_data/before_after/index.json.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
from app.aois import AOIS  # noqa: E402

DATA = ROOT / "data"
OUT = DATA / "14_app_data" / "before_after"
S2_BANDS = ("B02", "B03", "B04", "B08", "B11")
S2_CENTRE = (492.4, 559.8, 664.6, 832.8, 1613.7)
S2_FWHM = (66, 36, 31, 106, 91)
KINDS = ["water", "plants", "dark", "rock", "soil"]
COLOURS = ["#2e6eaa", "#4a8c46", "#34363c", "#c4c2ba", "#be804e"]
STATE_SHORT = {"Maharashtra": "MH", "Jharkhand": "JH", "Rajasthan": "RJ", "Odisha": "OD", "Karnataka": "KA",
               "Chhattisgarh": "CG", "Goa": "GA"}
DIST_SHORT = {"Chandrapur": "CHD", "Nagpur": "NGP", "Gadchiroli": "GAD", "Dhanbad": "DHN", "Udaipur": "UDR"}
CREDIT_AVNG = "AVIRIS-NG, NASA JPL / ISRO SAC, ORNL DAAC"
CREDIT_S2 = "Sentinel-2 L2A, contains modified Copernicus Sentinel data"
CREDIT_OSM = "Mine outline (c) OpenStreetMap contributors, ODbL"


# ---------------------------------------------------------------- inputs
def newest(paths):
    paths = sorted(paths)
    return paths[-1] if paths else None


def osm_outline(aoi: str, osm_id: str | None, footprint):
    """The mine outline to centre on: the given OSM way, else the largest open pit inside both the AVIRIS-NG line
    and the AOI box (the Sentinel-2 and LISS-IV clips only cover the AOI box)."""
    from shapely.geometry import box, shape
    from app.aois import bbox
    footprint = footprint.intersection(box(*bbox(aoi)))
    f = newest((DATA / "14_app_data" / "osm_mines" / aoi).glob("osm_mines_*.geojson"))
    if f is None:
        sys.exit(f"{aoi}: no mine outlines. Run first:  python ai/fetch_osm_mines.py --aoi {aoi}")
    feats = json.loads(f.read_text(encoding="utf-8"))["features"]
    if osm_id:
        pick = [x for x in feats if x["properties"].get("osm_id") == osm_id]
        if not pick:
            sys.exit(f"{aoi}: {osm_id} is not in {f.name}")
        return pick[0], f
    best, best_area = None, 0.0
    for x in feats:
        g = shape(x["geometry"])
        if x["properties"].get("kind") != "quarry" or g.is_empty:
            continue
        inside = g.intersection(footprint).area / g.area
        if inside >= 0.6 and g.area > best_area:
            best, best_area = x, g.area
    if best is None:
        names = ", ".join(f"{x['properties']['osm_id']} {x['properties'].get('name') or ''}".strip() for x in feats)
        sys.exit(f"{aoi}: no mapped open pit lies inside this AVIRIS-NG line. Outlines: {names or 'none'}. "
                 "Download a line that covers a mine (ai/fetch_aviris_ng.py --covering LON,LAT) or pass --osm-id.")
    return best, f


def footprint_of(ds):
    """The image's outline in lon/lat (the AVIRIS-NG line is a rotated strip)."""
    from pyproj import Transformer
    from shapely.geometry import Polygon
    t = Transformer.from_crs(ds.crs, "EPSG:4326", always_xy=True)
    w, h = ds.width, ds.height
    return Polygon([t.transform(*(ds.transform * (c, r))) for c, r in ((0, 0), (w, 0), (w, h), (0, h))])


def wavelengths(tif: Path, ds) -> np.ndarray:
    side = tif.with_suffix(".json")
    if side.exists():
        wl = json.loads(side.read_text(encoding="utf-8")).get("wavelength_nm")
        if isinstance(wl, list) and len(wl) == ds.count:
            return np.asarray(wl, "float64")
    out = []
    for d in ds.descriptions:
        m = re.search(r"([\d.]+)\s*nm", d or "")
        if not m:
            sys.exit(f"{tif.name}: no wavelengths (need {side.name} or band descriptions like '550 nm')")
        out.append(float(m.group(1)))
    return np.asarray(out)


def pick_s2(aoi: str, before_date: str) -> Path:
    """A clear Sentinel-2 scene from the latest year on file, as close as possible in season to the before date."""
    files = sorted((DATA / "05_sentinel2" / aoi).glob("S2_*_cc*.tif"))
    clear = [f for f in files if int(re.search(r"_cc(\d+)", f.name).group(1)) <= 5]
    if not clear:
        sys.exit(f"{aoi}: no clear Sentinel-2 scene in data/05_sentinel2/{aoi}. Run ai/fetch_s2_aws.py --aoi {aoi}")
    year = max(f.name[3:7] for f in clear)
    doy = date.fromisoformat(before_date).timetuple().tm_yday
    same_year = [f for f in clear if f.name[3:7] == year]
    def gap(f):
        d = abs(date.fromisoformat(f.name[3:13]).timetuple().tm_yday - doy)
        return min(d, 365 - d)
    return min(same_year, key=gap)


# ---------------------------------------------------------------- grid and resampling
def grid(outline, buffer_m: float, px: int):
    """A square lon/lat window (square on the ground) around the outline."""
    w, s, e, n = outline.bounds
    lat = (s + n) / 2
    my, mx = 111320.0, 111320.0 * math.cos(math.radians(lat))
    half = max((e - w) * mx, (n - s) * my) / 2 + buffer_m
    cx, cy = (w + e) / 2, lat
    b = (cx - half / mx, cy - half / my, cx + half / mx, cy + half / my)
    return b, 2 * half / px


def warp(ds, band_idx: list[int], weights, bounds, px: int) -> np.ndarray:
    """Weighted mean of source bands, resampled onto the px x px lon/lat grid (bilinear). NaN where no data."""
    from rasterio.transform import from_bounds
    from rasterio.warp import Resampling, reproject
    dst_t = from_bounds(*bounds, px, px)
    acc = np.zeros((px, px), "float32")
    wsum = np.zeros((px, px), "float32")
    for i, wt in zip(band_idx, weights):
        src = ds.read(i).astype("float32")
        nod = ds.nodata
        bad = (src <= 0) | ~np.isfinite(src) | ((src == nod) if nod is not None else False)
        src[bad] = np.nan
        dst = np.full((px, px), np.nan, "float32")
        reproject(src, dst, src_transform=ds.transform, src_crs=ds.crs, src_nodata=np.nan,
                  dst_transform=dst_t, dst_crs="EPSG:4326", dst_nodata=np.nan, resampling=Resampling.bilinear)
        ok = np.isfinite(dst)
        acc[ok] += wt * dst[ok]
        wsum[ok] += wt
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(wsum > 0, acc / wsum, np.nan)


def avng_bands(tif: Path, bounds, px: int) -> np.ndarray:
    import rasterio
    with rasterio.open(tif) as ds:
        wl = wavelengths(tif, ds)
        scale = 10000.0 if np.issubdtype(np.dtype(ds.dtypes[0]), np.integer) else 1.0
        out = []
        for c, f in zip(S2_CENTRE, S2_FWHM):
            sel = np.where(np.abs(wl - c) <= f / 2)[0]
            if not len(sel):
                sel = np.array([int(np.argmin(np.abs(wl - c)))])
            w = np.exp(-0.5 * ((wl[sel] - c) / (f / 2.355)) ** 2)
            out.append(warp(ds, [int(i) + 1 for i in sel], w, bounds, px) / scale)
    return np.stack(out)


def s2_bands(tif: Path, bounds, px: int) -> np.ndarray:
    import rasterio
    with rasterio.open(tif) as ds:
        desc = list(ds.descriptions)
        offset = float(ds.tags().get("l2a_offset_added", 1000))
        out = [(warp(ds, [desc.index(b) + 1], [1.0], bounds, px) - offset) / 10000.0 for b in S2_BANDS]
    return np.stack(out)


def liss_pair(aoi: str, bounds, px: int, min_cover: float = 0.8):
    """The earliest and latest LISS-IV scenes (ai/prepare_liss4.py) covering the window: false colour, 5.8 m."""
    import rasterio
    scenes = []
    for f in sorted((DATA / "05b_liss4" / aoi).glob("L4_*.tif")):
        with rasterio.open(f) as ds:
            img = np.stack([warp(ds, [i], [1.0], bounds, px) for i in (3, 2, 1)])     # NIR, red, green
        cover = float(np.isfinite(img).all(0).mean())
        if cover >= min_cover:
            scenes.append((f.name[3:13], img))
        else:
            print(f"  LISS-IV {f.name}: covers {cover:.0%} of the window, skipped")
    if len(scenes) < 2 or scenes[0][0] == scenes[-1][0]:
        return None
    return scenes[0], scenes[-1]


# ---------------------------------------------------------------- products
def classify(b: np.ndarray) -> np.ndarray:
    """0 water, 1 plants, 2 dark, 3 rock/dump, 4 soil, 255 no data. Same rule for both sensors."""
    blue, green, red, nir, swir = b
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (nir - red) / (nir + red)
        ndwi = (green - nir) / (green + nir)
        bright = (blue + green + red) / 3
        redness = red / blue
    cls = np.full(red.shape, 3, "uint8")
    cls[redness > 1.45] = 4
    cls[bright < 0.065] = 2
    cls[ndvi > 0.30] = 1
    cls[(ndwi > 0.05) & (nir < 0.15)] = 0
    cls[~np.isfinite(b).all(0)] = 255
    return cls


def smooth(cls: np.ndarray, size: int) -> np.ndarray:
    """Majority filter so single pixels from the two sensors' different sharpness don't count as change."""
    from scipy import ndimage
    votes = np.stack([ndimage.uniform_filter((cls == k).astype("float32"), size) for k in range(5)])
    out = votes.argmax(0).astype("uint8")
    out[cls == 255] = 255
    return out


def stretch(img: np.ndarray, idx: tuple[int, int, int]) -> np.ndarray:
    """2-98 % stretch per image (the sensors and seasons differ, so a shared stretch would only hide detail).
    RGBA: no-data is transparent, so the map underneath shows through outside the flight line or scene."""
    rgba = np.zeros((*img.shape[1:], 4), "uint8")
    for k, c in enumerate(idx):
        v = img[c][np.isfinite(img[c])]
        lo, hi = np.percentile(v, [2, 98]) if v.size else (0.0, 0.3)
        x = np.clip((img[c] - lo) / max(hi - lo, 1e-6), 0, 1) ** 0.8
        rgba[..., k] = np.nan_to_num(x * 255).astype("uint8")
    rgba[..., 3] = np.where(np.isfinite(img[list(idx)]).all(0), 255, 0)
    return rgba


def ground_png(cls: np.ndarray) -> np.ndarray:
    rgba = np.zeros((*cls.shape, 4), "uint8")
    for k, hexc in enumerate(COLOURS):
        rgba[cls == k] = [int(hexc[i:i + 2], 16) for i in (1, 3, 5)] + [255]
    return rgba


def ndvi(b: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        return (b[3] - b[2]) / (b[3] + b[2])


def cleared(b: np.ndarray, s: np.ndarray, cb: np.ndarray, ca: np.ndarray, k: int) -> np.ndarray:
    """Vegetation cleared to bare ground: green before (NDVI > 0.30), bare after (NDVI < 0.15), not water. NDVI is a
    ratio, so it compares across the two sensors far better than brightness does."""
    from scipy import ndimage
    nb = ndimage.uniform_filter(np.nan_to_num(ndvi(b), nan=0), k)
    na = ndimage.uniform_filter(np.nan_to_num(ndvi(s), nan=1), k)
    return (nb > 0.30) & (na < 0.15) & (cb != 0) & (ca != 0) & (cb != 255) & (ca != 255)


def dug_patches(mask: np.ndarray, bounds, px: int, min_ha: float, lease):
    from rasterio.features import shapes
    from rasterio.transform import from_bounds
    from scipy import ndimage
    import shapely
    from shapely.geometry import mapping, shape
    mask = ndimage.binary_opening(mask, iterations=2)
    t = from_bounds(*bounds, px, px)
    lat = (bounds[1] + bounds[3]) / 2
    scale = np.array([111320 * math.cos(math.radians(lat)), 111320])
    to_m = lambda g: shapely.transform(g, lambda xy: xy * scale)  # noqa: E731  (local metres)
    lease_m = to_m(lease)
    out = []
    for geom, v in shapes(mask.astype("uint8"), mask=mask, transform=t):
        g = shape(geom).simplify(2.0 * (bounds[2] - bounds[0]) / px)
        gm = to_m(g)
        ha = gm.area / 1e4
        if ha < min_ha:
            continue
        outside = gm.difference(lease_m).area / 1e4
        out.append({"geometry": mapping(g), "area_ha": round(ha, 2), "outside_ha": round(outside, 2)})
    return sorted(out, key=lambda d: -d["area_ha"])


def lease_id(aoi: str, props: dict) -> str:
    meta = AOIS[aoi]
    st = STATE_SHORT.get(meta["state"], meta["state"][:2].upper())
    ds = DIST_SHORT.get(meta["district"], meta["district"][:3].upper())
    name = (props.get("name") or "").strip()
    if name:
        return f"{st}-{ds}-{re.sub(r'[^A-Z0-9]+', '', name.split()[0].upper())}-OSM"
    return f"{st}-{ds}-OSM-{props['osm_id'].upper()}"


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aoi", required=True, action="append", help="repeatable")
    ap.add_argument("--osm-id", help="OSM way to centre on, e.g. w62114555 (default: largest pit in the line)")
    ap.add_argument("--avng", type=Path, help="AVIRIS-NG GeoTIFF (default: newest in data/05c_hyperspectral/<aoi>)")
    ap.add_argument("--s2", type=Path, help="Sentinel-2 GeoTIFF (default: clear scene closest in season)")
    ap.add_argument("--buffer-m", type=float, default=300)
    ap.add_argument("--px", type=int, default=1000)
    ap.add_argument("--min-ha", type=float, default=0.3)
    a = ap.parse_args()
    import rasterio
    from PIL import Image
    from shapely.geometry import mapping, shape

    idx_path = OUT / "index.json"
    index = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {"version": 2, "sites": []}
    for aoi in a.aoi:
        if aoi not in AOIS:
            print(f"{aoi}: unknown AOI, skipped")
            continue
        avng = a.avng or newest((DATA / "05c_hyperspectral" / aoi).glob("AVNG_*.tif"))
        if avng is None:
            print(f"{aoi}: no AVIRIS-NG image; run ai/fetch_aviris_ng.py download --aoi {aoi}")
            continue
        before_date = re.search(r"(\d{4}-\d{2}-\d{2})", avng.name).group(1)
        with rasterio.open(avng) as ds:
            foot = footprint_of(ds)
        feat, osm_file = osm_outline(aoi, a.osm_id, foot)
        outline = shape(feat["geometry"])
        s2 = a.s2 or pick_s2(aoi, before_date)
        after_date = re.search(r"(\d{4}-\d{2}-\d{2})", s2.name).group(1)
        bounds, pixel_m = grid(outline, a.buffer_m, a.px)
        print(f"{aoi}: {feat['properties'].get('name') or feat['properties']['osm_id']}  "
              f"before {avng.name}  after {s2.name}  ({pixel_m:.1f} m pixels)")
        b = avng_bands(avng, bounds, a.px)
        s = s2_bands(s2, bounds, a.px)
        covered = float(np.isfinite(b).all(0).mean())
        if covered < 0.5:
            print(f"  only {covered:.0%} of the window is inside the AVIRIS-NG line; pick another mine (--osm-id)")
        cb, ca = classify(b), classify(s)
        k = max(3, int(round(10 / pixel_m)) * 2 + 1)
        cb, ca = smooth(cb, k), smooth(ca, k)
        both = np.isfinite(b).all(0) & np.isfinite(s).all(0)
        cb[~both] = 255
        ca[~both] = 255
        digging = dug_patches(cleared(b, s, cb, ca, k), bounds, a.px, a.min_ha, outline)

        d = OUT / aoi
        d.mkdir(parents=True, exist_ok=True)
        for name, img in (("before.png", stretch(b, (2, 1, 0))), ("after.png", stretch(s, (2, 1, 0))),
                          ("infrared_before.png", stretch(b, (3, 2, 1))), ("infrared_after.png", stretch(s, (3, 2, 1)))):
            Image.fromarray(img).save(d / name)
        liss = liss_pair(aoi, bounds, a.px)
        if liss:
            for side, (dt, img) in zip(("before", "after"), liss):
                Image.fromarray(stretch(img, (0, 1, 2))).save(d / f"liss_{side}.png")
            print(f"  LISS-IV pair {liss[0][0]} -> {liss[1][0]}")
        else:
            print(f"  no LISS-IV pair covers the window (prepare_liss4.py --aoi {aoi} after downloading)")
        Image.fromarray(ground_png(cb)).save(d / "ground_before.png")
        Image.fromarray(ground_png(ca)).save(d / "ground_after.png")

        p, meta = feat["properties"], AOIS[aoi]
        mine = p.get("name") or "Unnamed open pit"
        site = {
            "id": aoi, "kind": "mine", "real": True,
            "name": f"{mine}, {meta['district']}, {meta['state']}",
            "mineral": meta["commodity"], "district": meta["district"], "state": meta["state"],
            "bounds": [round(v, 6) for v in bounds],
            "before": {"photo": f"{aoi}/before.png", "date": before_date, "simulated": False, "sensor": "AVIRIS-NG"},
            "after": {"photo": f"{aoi}/after.png", "date": after_date, "simulated": False, "sensor": "Sentinel-2"},
            "lease": {"id": lease_id(aoi, p), "demo": False, "geometry": mapping(outline),
                      "quality": "mine_footprint", "operator": p.get("operator"), "name": p.get("name"),
                      "osm_id": p["osm_id"], "as_of": p.get("as_of")},
            "source": f"Before: {CREDIT_AVNG}. After: {CREDIT_S2}. {CREDIT_OSM}.",
            "bands": 425, "pixel_m": round(pixel_m, 1),
            "digging": digging, "vehicles": [],
            "method": ("Both images brought to Sentinel-2 bands; dug = green before (NDVI > 0.30) and bare after "
                       "(NDVI < 0.15), patches of at least "
                       f"{a.min_ha} ha. Different sensors and seasons: leads to check, not measurements."),
            "hyper": {"kinds": KINDS, "colours": COLOURS,
                      "infrared": {"before": f"{aoi}/infrared_before.png", "after": f"{aoi}/infrared_after.png"},
                      "ground": {"before": f"{aoi}/ground_before.png", "after": f"{aoi}/ground_after.png"}},
            "inputs": {"before": avng.name, "after": s2.name, "outline": osm_file.name},
        }
        if liss:
            site["liss"] = {"sensor": "LISS-IV 5.8 m (ResourceSat-2/2A, ISRO NRSC Bhoonidhi), false colour",
                            "before": {"photo": f"{aoi}/liss_before.png", "date": liss[0][0], "simulated": False},
                            "after": {"photo": f"{aoi}/liss_after.png", "date": liss[1][0], "simulated": False}}
        old = next((x for x in index.get("sites", []) if x.get("id") == aoi), {})
        if "emit" in old:  # EMIT mineral maps come from ai/emit_minerals.py; keep them across reruns
            site["emit"] = old["emit"]
        index["sites"] = [x for x in index.get("sites", []) if x.get("id") != aoi] + [site]
        tot = sum(x["area_ha"] for x in digging)
        out = sum(x["outside_ha"] for x in digging)
        print(f"  lease {site['lease']['id']}  {len(digging)} dug patch(es), {tot:.1f} ha, {out:.1f} ha outside "
              f"the mapped outline  -> {d.relative_to(ROOT)}")
    index["version"] = max(int(index.get("version", 2)), 2)
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    idx_path.write_text(json.dumps(index, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
