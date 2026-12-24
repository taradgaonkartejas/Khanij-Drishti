"""Airborne hyperspectral data: AVIRIS-NG flight lines over Indian mining belts (ISRO-NASA campaigns 2016, 2018).

    python ai/fetch_aviris_ng.py search                       # flight lines over every mining AOI (no login)
    python ai/fetch_aviris_ng.py download --aoi JH_Jharia_coal --max-per-aoi 1 --user <earthdata user>
    python ai/fetch_aviris_ng.py download --aoi MH_Chandrapur_coal --ids ang20180404t061027 --user <earthdata user>

AVIRIS-NG: 425 bands, 380-2510 nm, 4-8 m pixels. NASA archives every flight line, India included, at the ORNL DAAC
("AVIRIS-NG L2 Surface Reflectance"). Search goes through NASA's public CMR catalogue; downloads need a free
Earthdata account (https://urs.earthdata.nasa.gov/users/new): set EARTHDATA_TOKEN, or pass --user (password asked,
never stored). Flight lines are 5-14 GB each, but only the rows over the AOI are fetched (HTTP range request), usually a
fraction of that.

The 2016 and 2018 India campaigns flew mostly other mining belts than the DGM Nagpur districts, so the search also
covers the data pack's mining AOIs (Jharia and Korba coal, Joda-Barbil, Bellary-Sandur and Goa iron ore) and two
extra belts flown in 2016 (Hutti gold, Zawar zinc-lead). Each download is clipped to its AOI box and written to:
  data/05c_hyperspectral/<aoi>/AVNG_<date>_<line>.tif    float32 reflectance, the flight line's UTM CRS
  data/05c_hyperspectral/<aoi>/AVNG_<date>_<line>.json   wavelengths (nm), FWHM, source granule
Search results go to data/05c_hyperspectral/<aoi>/aviris_ng_search.json. Needs: requests, rasterio.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))
from app.aois import AOIS, bbox  # noqa: E402

CMR = "https://cmr.earthdata.nasa.gov/search"
KEYWORD = "AVIRIS-NG L2 Surface Reflectance"
OUT = ROOT / "data" / "05c_hyperspectral"
HALF = 0.08
EXTRA = {  # belts flown in the 2016 India campaign that are not data-pack AOIs (centre lon, lat)
    "KA_Hutti_gold": (76.650, 16.200),
}
MINING_AOIS = ["MH_Chandrapur_coal", "MH_Surjagarh_Gadchiroli_iron", "MH_Nagpur_manganese", "JH_Jharia_coal",
               "CG_Korba_Gevra_coal", "OD_Joda_Barbil_iron", "KA_Bellary_Sandur_iron", "GA_Bicholim_iron",
               "RJ_Zawar_zinc", *EXTRA]


WIDEN = 0.0  # --widen: extra degrees around each AOI box when searching (district-scale look)


def box(aoi: str) -> list[float]:
    if aoi in EXTRA:
        lon, lat = EXTRA[aoi]
        w, s, e, n = lon - HALF, lat - HALF, lon + HALF, lat + HALF
    else:
        w, s, e, n = bbox(aoi)
    return [w - WIDEN, s - WIDEN, e + WIDEN, n + WIDEN]


def collection() -> str:
    import requests
    r = requests.get(f"{CMR}/collections.json", params={"keyword": KEYWORD, "page_size": 20}, timeout=60)
    r.raise_for_status()
    hits = [c for c in r.json()["feed"]["entry"] if "reflectance" in c["title"].lower() and "AVIRIS-NG" in c["title"]
            and "SHIFT" not in c["title"]]
    if not hits:
        sys.exit("AVIRIS-NG reflectance collection not found in CMR")
    print(f"collection: {hits[0]['title']} ({hits[0]['id']})")
    return hits[0]["id"]


LINE = re.compile(r"(ang\d{8}t\d{6})_corr_\w+?_img\.(bin|hdr)$")


def coverage(g: dict, aoi: str) -> float | None:
    """Share of the AOI box inside the granule footprint (CMR polygon), or None without shapely."""
    try:
        from shapely.geometry import Polygon, box as sbox
    except ImportError:
        return None
    rings = [p[0] for p in g.get("polygons", [])]
    if not rings:
        return None
    a = sbox(*box(aoi))
    best = 0.0
    for poly in footprints(g):
        best = max(best, poly.intersection(a).area / a.area)
    return best


def footprints(g: dict) -> list:
    from shapely.geometry import Polygon
    out = []
    for r in (p[0] for p in g.get("polygons", [])):
        v = [float(x) for x in r.split()]
        out.append(Polygon(list(zip(v[1::2], v[0::2]))).buffer(0))
    return out


def search(concept: str, aoi: str) -> list[dict]:
    """One entry per flight line: the reflectance image (.bin), its header (.hdr), size and AOI coverage."""
    import requests
    w, s, e, n = box(aoi)
    r = requests.get(f"{CMR}/granules.json", params={"collection_concept_id": concept,
                                                     "bounding_box": f"{w},{s},{e},{n}", "page_size": 500}, timeout=60)
    r.raise_for_status()
    lines: dict[str, dict] = {}
    for g in r.json()["feed"]["entry"]:
        m = LINE.search(g["title"])
        if not m:
            continue                                   # skip the water-vapour (h2o) products
        line, ext = m.groups()
        d = lines.setdefault(line, {"id": line, "date": f"{line[3:7]}-{line[7:9]}-{line[9:11]}", "size_mb": 0.0,
                                    "coverage": None})
        url = next((l["href"] for l in g.get("links", []) if l["href"].startswith("https://")
                    and l["href"].endswith("." + ext)), None)
        d[ext] = url
        if ext == "bin":
            d["size_mb"] = float(g.get("granule_size") or 0)
            d["coverage"] = coverage(g, aoi)
            try:
                d["footprint"] = [list(p.exterior.coords) for p in footprints(g)]
            except ImportError:
                pass
    return sorted(lines.values(), key=lambda d: (-(d["coverage"] or 0), d["id"]))


def _earthdata_session():
    """requests drops the login on cross-host redirects; NASA's sign-in redirects to urs.earthdata.nasa.gov and back,
    so keep it for hops to or from that host (NASA's recommended pattern)."""
    import requests
    from urllib.parse import urlparse

    class EarthdataSession(requests.Session):
        AUTH_HOST = "urs.earthdata.nasa.gov"

        def rebuild_auth(self, prepared, response):
            if "Authorization" in prepared.headers:
                a, b = urlparse(response.request.url).hostname, urlparse(prepared.url).hostname
                if a != b and self.AUTH_HOST not in (a, b):
                    del prepared.headers["Authorization"]

    return EarthdataSession()


def session(user: str | None):
    import requests
    s = _earthdata_session()
    if os.environ.get("EARTHDATA_TOKEN"):
        s.headers["Authorization"] = f"Bearer {os.environ['EARTHDATA_TOKEN']}"
    elif user or os.environ.get("EARTHDATA_USER"):
        user = user or os.environ["EARTHDATA_USER"]
        s.auth = (user, os.environ.get("EARTHDATA_PASSWORD") or getpass.getpass(f"Earthdata password for {user}: "))
    else:
        sys.exit("Set EARTHDATA_TOKEN, or EARTHDATA_USER (+ EARTHDATA_PASSWORD), or pass --user (free account: https://urs.earthdata.nasa.gov/users/new)")
    return s


def get(s, url: str, **kw):
    r = s.get(url, timeout=900, **kw)
    if r.status_code == 401:
        sys.exit("Earthdata refused the login (401): check the token/password, and approve the ORNL DAAC "
                 "application once at https://urs.earthdata.nasa.gov (Applications > Authorized Apps).")
    r.raise_for_status()
    return r


def header(text: str) -> dict:
    h = {}
    for k, v in re.findall(r"^\s*([\w ]+?)\s*=\s*(\{[^}]*\}|[^\n]*)", text, re.M):
        h[k.strip().lower()] = v.strip()
    return h


def download_line(s, line: dict, aoi: str, out_dir: Path) -> Path | None:
    """Fetch only the image rows over the AOI (HTTP range request on the BIL file) and write a GeoTIFF."""
    import numpy as np
    import rasterio
    from rasterio.warp import transform_bounds

    raw = out_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    text = get(s, line["hdr"]).text
    h = header(text)
    samples, nlines, bands = int(h["samples"]), int(h["lines"]), int(h["bands"])
    if h.get("interleave", "").lower() != "bil" or h.get("data type") != "4":
        sys.exit(f"{line['id']}: expected float32 BIL, got interleave={h.get('interleave')} type={h.get('data type')}")
    off = int(h.get("header offset", 0))
    nums = lambda k: [float(x) for x in re.findall(r"[-\d.]+", h.get(k, ""))]

    # Let GDAL read the georeferencing (ENVI map info may be rotated): a 1-row stand-in file with the same header.
    stub = raw / f"{line['id']}_stub.bin"
    stub.with_suffix(".hdr").write_text(re.sub(r"(?m)^\s*lines\s*=.*$", "lines = 1", text), encoding="utf-8")
    stub.write_bytes(b"\0" * (off + samples * bands * 4))
    with rasterio.open(stub) as st:
        T, crs = st.transform, st.crs
    w, so, e, n = transform_bounds("EPSG:4326", crs, *box(aoi))
    inv = ~T
    cols, rows = zip(*[inv * (x, y) for x in (w, e) for y in (so, n)])
    c0, c1 = max(0, int(min(cols))), min(samples, int(max(cols)) + 1)
    r0, r1 = max(0, int(min(rows))), min(nlines, int(max(rows)) + 1)
    if c0 >= c1 or r0 >= r1:
        print(f"    {line['id']}: does not cross the AOI box")
        return None
    row_bytes = samples * bands * 4
    mb = (r1 - r0) * row_bytes / 1e6
    print(f"    reading rows {r0}-{r1} of {nlines}, columns {c0}-{c1} of {samples} (about {mb:,.0f} MB)")

    tif = out_dir / f"AVNG_{line['date']}_{line['id']}.tif"
    profile = {"driver": "GTiff", "dtype": "float32", "count": bands, "width": c1 - c0, "height": r1 - r0,
               "crs": crs, "transform": T * rasterio.Affine.translation(c0, r0), "nodata": -9999.0,
               "compress": "deflate", "predictor": 3, "tiled": True, "interleave": "band", "BIGTIFF": "IF_SAFER"}
    rng = f"bytes={off + r0 * row_bytes}-{off + r1 * row_bytes - 1}"
    strip, done = 64, 0
    with get(s, line["bin"], headers={"Range": rng}, stream=True) as r, rasterio.open(tif, "w", **profile) as dst:
        if r.status_code != 206:
            print("    server ignored the range request: streaming the whole file, this will take longer")
            skip = off + r0 * row_bytes
        else:
            skip = 0
        it = r.iter_content(1 << 20)
        buf = bytearray()
        row = r0
        while row < r1:
            need = skip + min(strip, r1 - row) * row_bytes
            while len(buf) < need:
                chunk = next(it, None)
                if chunk is None:
                    sys.exit("    download ended early; run the command again")
                buf += chunk
            k = min(strip, r1 - row)
            a = np.frombuffer(bytes(buf[skip:need]), dtype="<f4").reshape(k, bands, samples)[:, :, c0:c1]
            del buf[:need]
            skip = 0
            dst.write(np.ascontiguousarray(a.transpose(1, 0, 2)),
                      window=rasterio.windows.Window(0, row - r0, c1 - c0, k))
            row += k
            done += k
            print(f"\r    {100 * done / (r1 - r0):5.1f}%", end="", flush=True)
        dst.update_tags(source=line["id"], sensor="AVIRIS-NG", product="L2 surface reflectance")
    print()
    stub.unlink(missing_ok=True)
    stub.with_suffix(".hdr").unlink(missing_ok=True)
    tif.with_suffix(".json").write_text(json.dumps({
        "flight_line": line["id"], "aoi": aoi, "date": line["date"], "wavelength_nm": nums("wavelength"),
        "fwhm_nm": nums("fwhm"), "credit": "AVIRIS-NG, NASA JPL / ISRO SAC, ORNL DAAC"}, indent=1), encoding="utf-8")
    return tif


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["search", "download"])
    ap.add_argument("--aoi", action="append", help=f"AOI id (repeatable); default: {', '.join(MINING_AOIS)}")
    ap.add_argument("--max-per-aoi", type=int, default=1, help="lines to download per AOI, best coverage first")
    ap.add_argument("--ids", nargs="+", help="flight lines to download (from aviris_ng_search.json)")
    ap.add_argument("--user")
    ap.add_argument("--covering", help="only lines over this point, LON,LAT (e.g. a mine: 79.315,20.0)")
    ap.add_argument("--widen", type=float, default=0.0,
                    help="search this many extra degrees around the AOI box (e.g. 0.5 for district scale)")
    a = ap.parse_args()
    global WIDEN
    WIDEN = a.widen
    concept = collection()
    s = None
    for aoi in a.aoi or MINING_AOIS:
        if aoi not in AOIS and aoi not in EXTRA:
            print(f"{aoi}: unknown AOI, skipped")
            continue
        found = search(concept, aoi)
        if a.covering:
            from shapely.geometry import Point, Polygon
            pt = Point(*map(float, a.covering.split(",")))
            found = [g for g in found if any(Polygon(f).contains(pt) for f in g.get("footprint", []))]
        d = OUT / aoi
        d.mkdir(parents=True, exist_ok=True)
        (d / "aviris_ng_search.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        print(f"{aoi}: {len(found)} AVIRIS-NG flight line(s)")
        for g in found:
            cov = "" if g["coverage"] is None else f"covers {100 * g['coverage']:3.0f}% of the area"
            print(f"    {g['date']}  {g['size_mb'] / 1024:5.1f} GB full line  {cov:24s} {g['id']}")
        if a.action != "download":
            continue
        pick = [g for g in found if g["id"] in a.ids] if a.ids else found[:a.max_per_aoi]
        s = s or session(a.user)
        for g in pick:
            if not (g.get("bin") and g.get("hdr")):
                print(f"  {g['id']}: download links missing, skipped")
                continue
            print(f"  {g['id']} ({g['date']}):")
            tif = download_line(s, g, aoi, d)
            if tif:
                print(f"    saved {tif.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
