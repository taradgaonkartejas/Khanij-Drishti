"""Real hyperspectral data for the demo districts: EnMAP L2A surface reflectance (DLR, 224 bands, 420-2450 nm, 30 m).

    python ai/fetch_enmap.py search                          # list EnMAP scenes over each AOI (no login)
    python ai/fetch_enmap.py download --user <dlr user>      # download + clip the clearest scenes
    python ai/fetch_enmap.py download --ids ENMAP01-____L2A-DT0000012345_20240305T053012Z_001_V010402_...

Search uses DLR's public STAC catalogue (https://geoservice.dlr.de/eoc/ogc/stac/v1, collection ENMAP_HSI_L2A).
Downloads need a free DLR EnMAP account (register at https://planning.enmap.org, then accept the data licence;
scientific use). The password is asked for and never stored. If the catalogue lists a scene but the download
answers 401/403, the scene is in the archive but must be ordered through the EOWEB GeoPortal
(https://eoweb.dlr.de) with the same account: order it there and re-run with --ids once it is delivered.

Each scene's SPECTRAL_IMAGE (cloud-optimised GeoTIFF, UTM) is read only over the AOI box and written to:
  data/05c_hyperspectral/<aoi>/ENMAP_<date>_<scene>.tif   int16 reflectance x 10000, the scene's UTM CRS
  data/05c_hyperspectral/<aoi>/ENMAP_<date>_<scene>.json  wavelengths (nm), FWHM when the item lists them, source
Search results go to data/05c_hyperspectral/<aoi>/enmap_search.json. Needs: requests, rasterio.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))
from app.aois import bbox  # noqa: E402

STAC = "https://geoservice.dlr.de/eoc/ogc/stac/v1"
COLLECTION = "ENMAP_HSI_L2A"
DEMO_AOIS = ["MH_Chandrapur_coal", "MH_Surjagarh_Gadchiroli_iron", "MH_Nagpur_manganese"]
OUT = ROOT / "data" / "05c_hyperspectral"


def search(aoi: str, start: str, end: str) -> list[dict]:
    import requests
    body = {"collections": [COLLECTION], "bbox": bbox(aoi), "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
            "limit": 200}
    r = requests.post(f"{STAC}/search", json=body, timeout=60)
    if r.status_code in (404, 405):        # some STAC servers only support GET search
        r = requests.get(f"{STAC}/search", params={"collections": COLLECTION, "bbox": ",".join(map(str, bbox(aoi))),
                                                   "datetime": body["datetime"], "limit": 200}, timeout=60)
    r.raise_for_status()
    out = []
    for it in r.json().get("features", []):
        p = it.get("properties", {})
        assets = it.get("assets", {})
        img = next((a for k, a in assets.items() if "SPECTRAL_IMAGE" in k.upper()
                    or "SPECTRAL_IMAGE" in a.get("href", "").upper()), None)
        out.append({"id": it["id"], "date": (p.get("datetime") or p.get("start_datetime") or "")[:10],
                    "cloud_pct": p.get("eo:cloud_cover", -1), "image": img.get("href") if img else None,
                    "bands": [{"nm": b.get("center_wavelength"), "fwhm": b.get("full_width_half_max")}
                              for b in (img or {}).get("eo:bands", [])],
                    "assets": sorted(assets)})
    return sorted(out, key=lambda g: g["date"])


def clip(sess, item: dict, aoi: str, out_dir: Path) -> Path | None:
    import rasterio
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds

    href = item["image"]
    env = {"GDAL_HTTP_AUTH": "BASIC", "GDAL_HTTP_USERPWD": ":".join(sess.auth)} if sess.auth else {}
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", **env):
        try:
            src = rasterio.open(href)
        except rasterio.errors.RasterioIOError as exc:
            print(f"    cannot open the scene ({exc}). If it says 401/403, order it in EOWEB GeoPortal first.")
            return None
        with src:
            w, s, e, n = transform_bounds("EPSG:4326", src.crs, *bbox(aoi))
            win = from_bounds(w, s, e, n, src.transform).round_offsets().round_lengths()
            win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
            data = src.read(window=win)
            meta = src.profile | {"driver": "GTiff", "height": data.shape[1], "width": data.shape[2],
                                  "transform": src.window_transform(win), "compress": "deflate", "tiled": True}
    if (data != meta.get("nodata", -32768)).sum() < 100 * data.shape[0]:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    tif = out_dir / f"ENMAP_{item['date']}_{item['id']}.tif"
    with rasterio.open(tif, "w", **meta) as d:
        d.write(data)
        d.update_tags(source=item["id"], sensor="EnMAP HSI", product="L2A surface reflectance x 10000")
    tif.with_suffix(".json").write_text(json.dumps({
        "scene": item["id"], "aoi": aoi, "date": item["date"], "cloud_pct": item["cloud_pct"],
        "wavelength_nm": [b["nm"] for b in item["bands"]], "fwhm_nm": [b["fwhm"] for b in item["bands"]],
        "credit": "EnMAP data (c) DLR, licensed for scientific use"}, indent=1), encoding="utf-8")
    return tif


def main() -> int:
    import requests
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["search", "download"])
    ap.add_argument("--aoi", action="append", help="AOI id (repeatable); default: the three demo districts")
    ap.add_argument("--start", default="2022-11-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--max-cloud", type=float, default=20)
    ap.add_argument("--max-per-aoi", type=int, default=3)
    ap.add_argument("--ids", nargs="+")
    ap.add_argument("--user", help="DLR EnMAP account user name")
    a = ap.parse_args()
    sess = None
    for aoi in a.aoi or DEMO_AOIS:
        found = search(aoi, a.start, a.end)
        d = OUT / aoi
        d.mkdir(parents=True, exist_ok=True)
        (d / "enmap_search.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        clear = [g for g in found if 0 <= (g["cloud_pct"] or 0) <= a.max_cloud]
        print(f"{aoi}: {len(found)} EnMAP scene(s), {len(clear)} at or under {a.max_cloud:.0f}% cloud")
        for g in found:
            print(f"    {g['date']}  cloud {g['cloud_pct']:>5}  {g['id']}")
        if a.action != "download":
            continue
        if sess is None:
            if not a.user:
                sys.exit("Pass --user <DLR EnMAP account> (register at https://planning.enmap.org)")
            sess = requests.Session()
            sess.auth = (a.user, getpass.getpass(f"DLR password for {a.user}: "))
        pick = [g for g in found if g["id"] in a.ids] if a.ids else \
            sorted(clear, key=lambda g: g["cloud_pct"])[:a.max_per_aoi]
        for g in pick:
            if not g["image"]:
                print(f"  {g['id']}: no spectral image asset listed ({', '.join(g['assets'])}), skipped")
                continue
            print(f"  reading {g['id']} over the AOI ...")
            tif = clip(sess, g, aoi, d)
            print(f"    {'written: ' + tif.name if tif else 'nothing written'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
