"""Sentinel-2 L2A scenes for one AOI from the AWS open-data bucket (sentinel-cogs), in the data pack's format.

Use it when Microsoft Planetary Computer (ai/fetch_sites.py) is unreachable. No account is needed.

Output matches data/05_sentinel2/<aoi>/S2_<date>_cc<N>.tif from the pack: the AOI box (centre +/- 0.06 deg) on the
10 m UTM grid, 8 bands B02 B03 B04 B08 B8A B11 B12 SCL, uint16, deflate. The bucket's COGs have the L2A offset
removed ("harmonised"), so 1000 is added back to match Planetary Computer and the pack (the API takes it out again).
cc<N> is the cloud + shadow share of the AOI from the SCL band, not the whole tile's.

    python ai/fetch_s2_aws.py --aoi MH_Nagpur_manganese --months 2024-01 2024-03 2025-12
    python ai/fetch_s2_aws.py --aoi MH_Nagpur_manganese --dates 2024-01-13 2025-12-13
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.windows import from_bounds

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
from app.aois import bbox  # noqa: E402

BUCKET = "https://sentinel-cogs.s3.us-west-2.amazonaws.com"
PREFIX = "sentinel-s2-l2a-cogs"
BANDS = ["B02", "B03", "B04", "B08", "B8A", "B11", "B12"]
L2A_OFFSET = 1000
CLOUD_SCL = {3, 8, 9, 10}          # shadow, cloud medium/high, cirrus
MGRS = {"MH_Nagpur_manganese": "44QLJ", "MH_Chandrapur_coal": "44QLH", "MH_Surjagarh_Gadchiroli_iron": "44QMG",
        "OD_Joda_Barbil_iron": "45QUE", "RJ_Zawar_zinc": "43QCG"}


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def scenes(tile: str, year: int, month: int) -> list[str]:
    zone, band, sq = tile[:2], tile[2], tile[3:]
    pre = f"{PREFIX}/{int(zone)}/{band}/{sq}/{year}/{month}/"
    xml = _get(f"{BUCKET}/?list-type=2&delimiter=/&prefix={pre}").decode()
    return [p for p in re.findall(r"<Prefix>([^<]+)</Prefix>", xml) if p != pre]


def item(prefix: str) -> dict:
    sid = prefix.rstrip("/").rsplit("/", 1)[1]
    return json.loads(_get(f"{BUCKET}/{prefix}{sid}.json"))


def grid(aoi: str, epsg: int):
    b = bbox(aoi)
    x0, y0, x1, y1 = Transformer.from_crs(4326, epsg, always_xy=True).transform_bounds(*b)
    left, right = math.floor(x0 / 10) * 10, math.floor(x1 / 10) * 10
    bottom, top = math.ceil(y0 / 10) * 10, math.ceil(y1 / 10) * 10
    return (left, bottom, right, top), (int((top - bottom) / 10), int((right - left) / 10))


def aoi_cloud(prefix: str, bounds) -> float:
    with rasterio.open(f"/vsicurl/{BUCKET}/{prefix}SCL.tif") as s:
        a = s.read(1, window=from_bounds(*bounds, s.transform))
    valid = a > 0
    return float(np.isin(a, list(CLOUD_SCL)).sum() / max(valid.sum(), 1) * 100), float(valid.mean())


def write(aoi: str, prefix: str, it: dict, out_dir: Path) -> Path:
    epsg = int(it["properties"]["proj:epsg"])
    bounds, shape = grid(aoi, epsg)
    cc, cover = aoi_cloud(prefix, bounds)
    date = it["properties"]["datetime"][:10]
    out = out_dir / f"S2_{date}_cc{round(cc)}.tif"
    stack = []
    for b in BANDS + ["SCL"]:
        with rasterio.open(f"/vsicurl/{BUCKET}/{prefix}{b}.tif") as s:
            a = s.read(1, window=from_bounds(*bounds, s.transform), out_shape=shape,
                       resampling=Resampling.nearest if b == "SCL" or s.res[0] == 10 else Resampling.bilinear,
                       boundless=True, fill_value=0)
        if b != "SCL":
            a = np.where(a > 0, a.astype(np.uint32) + L2A_OFFSET, 0).clip(0, 65535).astype(np.uint16)
        stack.append(a.astype(np.uint16))
    prof = dict(driver="GTiff", width=shape[1], height=shape[0], count=8, dtype="uint16", crs=f"EPSG:{epsg}",
                transform=from_origin(bounds[0], bounds[3], 10, 10), compress="deflate", tiled=True,
                blockxsize=256, blockysize=256)
    p = it["properties"]
    with rasterio.open(out, "w", **prof) as d:
        d.write(np.stack(stack))
        for i, b in enumerate(BANDS + ["SCL"], start=1):
            d.set_band_description(i, b)
        d.update_tags(datetime=p["datetime"], item_id=p.get("s2:product_uri", it["id"]).removesuffix(".SAFE"),
                      platform=p.get("platform", ""), source="AWS open data sentinel-cogs (Element 84)",
                      eo=f"cloud_cover={p.get('eo:cloud_cover')}", s2=f"mgrs_tile={MGRS.get(aoi, '')}",
                      aoi_cloud_pct=f"{cc:.2f}", l2a_offset_added=str(L2A_OFFSET))
    print(f"  {out.name}  AOI cloud {cc:.1f}%  coverage {cover * 100:.0f}%")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--tile", help="MGRS tile, e.g. 44QLJ (default: known tile for the AOI)")
    ap.add_argument("--months", nargs="*", default=[], help="YYYY-MM: take the clearest scene of that month")
    ap.add_argument("--dates", nargs="*", default=[], help="YYYY-MM-DD: take that exact date")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "05_sentinel2")
    a = ap.parse_args()
    tile = a.tile or MGRS[a.aoi]
    out_dir = a.out / a.aoi
    out_dir.mkdir(parents=True, exist_ok=True)
    have = {f.name[3:13] for f in out_dir.glob("S2_*.tif")}
    wanted = [(d[:4], d[5:7], d) for d in a.dates] + [(m[:4], m[5:7], None) for m in a.months]
    for y, m, day in wanted:
        cands = [p for p in scenes(tile, int(y), int(m)) if day is None or day.replace("-", "") in p]
        items = [(p, item(p)) for p in cands]
        items = [(p, i) for p, i in items if i["properties"].get("s2:nodata_pixel_percentage", 0) < 50]
        if not items:
            print(f"{day or y + '-' + m}: no scene on tile {tile}")
            continue
        # Clearest first; a scene whose files are missing from the bucket (HTTP 404) is skipped for the next one.
        for p, it in sorted(items, key=lambda t: t[1]["properties"].get("eo:cloud_cover", 100)):
            if it["properties"]["datetime"][:10] in have:
                print(f"{it['properties']['datetime'][:10]}: already there")
                break
            try:
                write(a.aoi, p, it, out_dir)
            except rasterio.errors.RasterioIOError as exc:
                print(f"{it['properties']['datetime'][:10]}: skipped ({exc})")
                continue
            have.add(it["properties"]["datetime"][:10])
            break
    (out_dir / "scenes.txt").write_text("\n".join(sorted(f.name for f in out_dir.glob("S2_*.tif"))) + "\n")


if __name__ == "__main__":
    main()
