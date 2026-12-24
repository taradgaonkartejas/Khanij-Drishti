"""Clip downloaded LISS-IV scenes to our AOIs and put them on a 5 m grid that lines up with Sentinel-2.

    python ai/prepare_liss4.py                    # every AOI that has raw/*.zip from fetch_liss4.py
    python ai/prepare_liss4.py --aoi MH_Nagpur_manganese --res 5

For each product zip in <data>/05b_liss4/<aoi>/raw/ it writes
    <data>/05b_liss4/<aoi>/L4_<date>_<id>.tif        3 bands: green, red, near-infrared (raw DN, uint16, 0 = no data)
    <data>/05b_liss4/<aoi>/quicklooks/L4_<date>_<id>.png   false colour (NIR, red, green)
    <data>/05b_liss4/<aoi>/index.json                 one entry per scene: date, coverage, source, SHA-256
The grid uses the CRS of the AOI's Sentinel-2 scenes (UTM) and the AOI box, so a pixel edge falls on every 10 m S2
pixel edge. Values stay as sensor DN: LISS-IV has no short-wave infrared, so only green/red/NIR indices (NDVI, NDWI)
and the AI models' no-SWIR variant can use it. Scenes covering under --min-cover of the AOI are skipped.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject, transform_bounds

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_liss4 import AOIS, bbox, data_dir  # noqa: E402

BANDS = {2: "green", 3: "red", 4: "nir"}           # LISS-IV MX bands 2, 3, 4
_BAND_RE = re.compile(r"(?:BAND|_B)[_-]?0?([234])\b|(?:BAND|_B)[_-]?0?([234])\.", re.I)
_DATE_RE = re.compile(r"(20\d\d)[-_]?([01]\d)[-_]?([0-3]\d)")
_MON = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}


def band_files(zf: zipfile.ZipFile) -> dict[int, str]:
    tifs = [n for n in zf.namelist() if n.lower().endswith((".tif", ".tiff"))]
    found: dict[int, str] = {}
    for n in tifs:
        m = _BAND_RE.search(Path(n).name)
        if m:
            found[int(m.group(1) or m.group(2))] = n
    if set(found) >= {2, 3, 4}:
        return found
    if len(tifs) == 1:
        return {0: tifs[0]}                               # one stacked file: bands 1-3 = green, red, NIR
    raise ValueError(f"cannot find LISS-IV bands 2/3/4 in {zf.filename}: {[Path(t).name for t in tifs][:8]}")


def scene_date(zf: zipfile.ZipFile, fallback: str | None) -> str:
    if fallback:
        return fallback
    for n in zf.namelist():
        if n.lower().endswith((".txt", ".meta")) and zf.getinfo(n).file_size < 200_000:
            text = zf.read(n).decode("latin-1", "ignore")
            m = re.search(r"DateOfPass\s*=\s*(\d{1,2})-?([A-Z]{3})-?(\d{4})", text, re.I)
            if m:
                return f"{m.group(3)}-{_MON[m.group(2).upper()]:02d}-{int(m.group(1)):02d}"
    m = _DATE_RE.search(Path(zf.filename).name)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    raise ValueError(f"no acquisition date found for {zf.filename}")


def target_grid(aoi: str, res: float) -> dict:
    s2 = sorted((data_dir() / "05_sentinel2" / aoi).glob("S2_*.tif"))
    if s2:
        crs = rasterio.open(s2[0]).crs
    else:                                                  # UTM zone from the AOI centre
        lon, lat = AOIS[aoi]["center"]
        crs = CRS.from_epsg((32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1)
    w, s, e, n = transform_bounds("EPSG:4326", crs, *bbox(aoi))
    w, s = np.floor(w / 10) * 10, np.floor(s / 10) * 10   # snap to the 10 m S2 lattice
    e, n = np.ceil(e / 10) * 10, np.ceil(n / 10) * 10
    width, height = int(round((e - w) / res)), int(round((n - s) / res))
    return {"crs": crs, "transform": from_origin(w, n, res, res), "width": width, "height": height}


def warp_band(src_path: str, band: int, grid: dict) -> np.ndarray:
    out = np.zeros((grid["height"], grid["width"]), dtype="float32")
    with rasterio.open(src_path) as src:
        reproject(rasterio.band(src, band), out, src_nodata=src.nodata if src.nodata is not None else 0,
                  dst_transform=grid["transform"], dst_crs=grid["crs"], dst_nodata=0, resampling=Resampling.bilinear)
    return out


def quicklook(stack: np.ndarray, valid: np.ndarray, path: Path) -> None:
    from PIL import Image
    rgb = []
    for b in (2, 1, 0):                                   # NIR, red, green
        x = stack[b].astype("float32")
        lo, hi = np.percentile(x[valid], (2, 98)) if valid.any() else (0, 1)
        rgb.append(np.clip((x - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype("uint8"))
    img = np.dstack(rgb); img[~valid] = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img).save(path)


def prepare(zip_path: Path, aoi: str, res: float, min_cover: float, meta: dict) -> dict | None:
    with zipfile.ZipFile(zip_path) as zf:
        files = band_files(zf)
        date = scene_date(zf, meta.get("date"))
    grid = target_grid(aoi, res)
    vsi = lambda name: f"/vsizip/{zip_path.as_posix()}/{name}"  # noqa: E731
    if 0 in files:
        layers = [warp_band(vsi(files[0]), i, grid) for i in (1, 2, 3)]
    else:
        layers = [warp_band(vsi(files[b]), 1, grid) for b in (2, 3, 4)]
    stack = np.stack(layers)
    valid = (stack > 0).all(axis=0)
    cover = float(valid.mean())
    pid = zip_path.stem.split("__")[-1]
    if cover < min_cover:
        return {"id": pid, "date": date, "skipped": f"covers {cover:.0%} of the AOI"}
    stack[:, ~valid] = 0
    stack = np.clip(np.round(stack), 0, 65535).astype("uint16")
    name = f"L4_{date}_{re.sub(r'[^A-Za-z0-9]+', '', pid)[-16:]}"
    out = zip_path.parent.parent / f"{name}.tif"
    profile = {"driver": "GTiff", "dtype": "uint16", "count": 3, "nodata": 0, "crs": grid["crs"],
               "transform": grid["transform"], "width": grid["width"], "height": grid["height"],
               "tiled": True, "blockxsize": 256, "blockysize": 256, "compress": "deflate", "predictor": 2}
    with rasterio.open(out, "w", **profile) as dst:
        dst.write(stack)
        for i, b in enumerate((2, 3, 4), 1):
            dst.set_band_description(i, BANDS[b])
        dst.update_tags(sensor="ResourceSat LISS-IV", source="Bhoonidhi (NRSC/ISRO)", product_id=pid, date=date,
                        units="DN (not reflectance)", aoi=aoi)
    quicklook(stack, valid, out.parent / "quicklooks" / f"{name}.png")
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    return {"id": pid, "date": date, "file": out.name, "coverage": round(cover, 3), "res_m": res,
            "crs": grid["crs"].to_string(), "bands": ["green", "red", "nir"], "units": "DN",
            "cloud_pct": meta.get("cloud_pct"), "sha256": sha, "source": "Bhoonidhi (NRSC/ISRO), ResourceSat LISS-IV"}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--aoi", action="append")
    ap.add_argument("--res", type=float, default=5.0, help="output pixel size in metres (5 keeps a 2:1 match with S2)")
    ap.add_argument("--min-cover", type=float, default=0.2)
    args = ap.parse_args(argv)
    root = data_dir() / "05b_liss4"
    aois = args.aoi or sorted(p.name for p in root.glob("*") if (p / "raw").is_dir())
    if not aois:
        raise SystemExit(f"No downloads in {root}. Run: python ai/fetch_liss4.py download")
    for aoi in aois:
        d = root / aoi
        manifest = json.loads((d / "manifest.json").read_text()) if (d / "manifest.json").exists() else {}
        index = {}
        for z in sorted((d / "raw").glob("*.zip")):
            pid = z.stem.split("__")[-1]
            try:
                entry = prepare(z, aoi, args.res, args.min_cover, manifest.get(pid, {}))
            except (ValueError, zipfile.BadZipFile, rasterio.errors.RasterioError) as exc:
                entry = {"id": pid, "error": str(exc)}
            index[pid] = entry
            print(f"{aoi}: {pid}: " + (entry.get("file") or entry.get("skipped") or entry.get("error")), flush=True)
        (d / "index.json").write_text(json.dumps(index, indent=1))


if __name__ == "__main__":
    main()
