"""Real hyperspectral data for the demo districts: NASA EMIT surface reflectance (285 bands, 380-2500 nm, 60 m).

    python ai/fetch_emit.py search                     # list EMIT scenes over each AOI (no login needed)
    python ai/fetch_emit.py download --max-cloud 20    # download + clip the clearest scenes (Earthdata login)
    python ai/fetch_emit.py download --ids EMIT_L2A_RFL_001_20240312T061537_2407204_012

EMIT is an imaging spectrometer on the International Space Station. Its swaths are irregular, so some AOIs may
have few or no clear scenes; `search` says so before anything is downloaded. Data are free and open (NASA LP DAAC)
but downloads need a free NASA Earthdata account (https://urs.earthdata.nasa.gov/users/new). Give either:
  - an Earthdata token in the EARTHDATA_TOKEN environment variable (Earthdata profile > Generate Token), or
  - --user <earthdata user>; the password is asked for and never stored.

Each scene is a ~1.8 GB NetCDF (L2A reflectance). The script orthorectifies it with the scene's own geometry lookup
table (GLT), clips it to the AOI box and writes:
  data/05c_hyperspectral/<aoi>/EMIT_<date>_<granule>.tif   float32 reflectance, EPSG:4326, one band per wavelength
  data/05c_hyperspectral/<aoi>/EMIT_<date>_<granule>.json  wavelengths (nm), FWHM, good-band mask, source granule
and deletes the NetCDF unless --keep-nc. Needs: requests, numpy, rasterio, h5py (pip install h5py).
Search results go to data/05c_hyperspectral/<aoi>/search.json.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))
from app.aois import bbox  # noqa: E402

CMR = "https://cmr.earthdata.nasa.gov/search/granules.json"
SHORT_NAME, VERSION = "EMITL2ARFL", "001"
DEMO_AOIS = ["MH_Chandrapur_coal", "MH_Surjagarh_Gadchiroli_iron", "MH_Nagpur_manganese"]
OUT = ROOT / "data" / "05c_hyperspectral"


def search(aoi: str, start: str, end: str) -> list[dict]:
    import requests
    w, s, e, n = bbox(aoi)
    params = {"short_name": SHORT_NAME, "version": VERSION, "bounding_box": f"{w},{s},{e},{n}",
              "temporal": f"{start}T00:00:00Z,{end}T23:59:59Z", "page_size": 200, "sort_key": "start_date"}
    r = requests.get(CMR, params=params, timeout=60)
    r.raise_for_status()
    out = []
    for g in r.json()["feed"]["entry"]:
        urls = [l["href"] for l in g.get("links", []) if l["href"].endswith(".nc") and "RFL_" in l["href"]
                and l["href"].startswith("https://")]
        out.append({"id": g.get("producer_granule_id") or g["title"],
                    "start": g["time_start"], "cloud_pct": float(g.get("cloud_cover") or -1),
                    "url": urls[0] if urls else None,
                    "footprint": [_ring(p[0]) for p in g.get("polygons", []) if p]})
    return out


def _ring(r: str) -> list[list[float]]:
    """CMR polygon ring "lat lon lat lon ..." -> [[lon, lat], ...]."""
    v = [float(x) for x in r.split()]
    return [[lon, lat] for lat, lon in zip(v[0::2], v[1::2])]


def covers(g: dict, lon: float, lat: float) -> bool | None:
    """Whether the granule's footprint contains the point (None when CMR gave no footprint)."""
    if not g.get("footprint"):
        return None
    from matplotlib.path import Path as MPath  # no shapely needed
    return any(MPath(ring).contains_point((lon, lat)) for ring in g["footprint"])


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
    token = os.environ.get("EARTHDATA_TOKEN")
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    elif user or os.environ.get("EARTHDATA_USER"):
        user = user or os.environ["EARTHDATA_USER"]
        s.auth = (user, os.environ.get("EARTHDATA_PASSWORD") or getpass.getpass(f"Earthdata password for {user}: "))
    else:
        sys.exit("Set EARTHDATA_TOKEN, or EARTHDATA_USER (+ EARTHDATA_PASSWORD), or pass --user (free account: https://urs.earthdata.nasa.gov/users/new)")
    return s


def download(s, url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 1e8:
        return dest
    with s.get(url, stream=True, timeout=600, allow_redirects=True) as r:
        if r.status_code == 401:
            sys.exit("Earthdata refused the login (401). Check the token or password, and that LP DAAC is authorised "
                     "under Earthdata profile > Applications.")
        r.raise_for_status()
        tmp = dest.with_suffix(".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(8 << 20):
                f.write(chunk)
        tmp.replace(dest)
    return dest


def clip(nc: Path, aoi: str, out_dir: Path, granule: str, date: str) -> Path | None:
    """Orthorectify with the GLT and clip to the AOI box."""
    import h5py
    import numpy as np
    import rasterio
    from rasterio.transform import Affine

    w, s, e, n = bbox(aoi)
    with h5py.File(nc, "r") as f:
        gt = [float(v) for v in f.attrs["geotransform"]]
        glt_x, glt_y = f["location/glt_x"][()], f["location/glt_y"][()]
        wl = f["sensor_band_parameters/wavelengths"][()]
        fwhm = f["sensor_band_parameters/fwhm"][()]
        good = f["sensor_band_parameters/good_wavelengths"][()].astype(bool)
        # GLT grid window that covers the AOI box
        c0, c1 = int((w - gt[0]) / gt[1]), int(np.ceil((e - gt[0]) / gt[1]))
        r0, r1 = int((n - gt[3]) / gt[5]), int(np.ceil((s - gt[3]) / gt[5]))
        c0, r0 = max(c0, 0), max(r0, 0)
        c1, r1 = min(c1, glt_x.shape[1]), min(r1, glt_x.shape[0])
        if c1 <= c0 or r1 <= r0:
            return None
        gx, gy = glt_x[r0:r1, c0:c1].astype(int), glt_y[r0:r1, c0:c1].astype(int)
        ok = (gx > 0) & (gy > 0)
        if ok.sum() < 100:
            return None
        rows, cols = gy[ok] - 1, gx[ok] - 1
        rmin, rmax, cmin, cmax = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
        refl = f["reflectance"][rmin:rmax, cmin:cmax, :]            # (down, cross, bands): read only the window
        cube = np.full((refl.shape[2], *gx.shape), -9999.0, np.float32)
        cube[:, ok] = refl[rows - rmin, cols - cmin, :].T
    transform = Affine(gt[1], gt[2], gt[0] + c0 * gt[1], gt[4], gt[5], gt[3] + r0 * gt[5])
    out_dir.mkdir(parents=True, exist_ok=True)
    tif = out_dir / f"EMIT_{date}_{granule}.tif"
    with rasterio.open(tif, "w", driver="GTiff", height=cube.shape[1], width=cube.shape[2], count=cube.shape[0],
                       dtype="float32", crs="EPSG:4326", transform=transform, nodata=-9999.0, compress="deflate",
                       tiled=True, interleave="band") as d:
        d.write(cube)
        d.update_tags(source=granule, sensor="EMIT", product="L2A surface reflectance", licence="NASA open data")
    tif.with_suffix(".json").write_text(json.dumps({
        "granule": granule, "aoi": aoi, "date": date, "wavelength_nm": [round(float(x), 3) for x in wl],
        "fwhm_nm": [round(float(x), 3) for x in fwhm], "good_band": [bool(x) for x in good],
        "valid_pixels": int(ok.sum()), "aoi_pixels": int(ok.size),
        "credit": "NASA EMIT L2A reflectance (EMITL2ARFL.001), LP DAAC"}, indent=1), encoding="utf-8")
    return tif


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["search", "download"])
    ap.add_argument("--aoi", action="append", help="AOI id (repeatable); default: the three demo districts")
    ap.add_argument("--start", default="2022-08-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--max-cloud", type=float, default=30, help="download: skip scenes above this cloud %%")
    ap.add_argument("--max-per-aoi", type=int, default=3, help="download: clearest scenes per AOI")
    ap.add_argument("--ids", nargs="+", help="download exactly these granules (from search.json)")
    ap.add_argument("--user", help="Earthdata user name (or set EARTHDATA_TOKEN)")
    ap.add_argument("--keep-nc", action="store_true")
    ap.add_argument("--covering", help="only scenes whose footprint contains this point, LON,LAT "
                                       "(e.g. the Durgapur mine: 79.315,20.026). Saves 1.8 GB downloads that miss.")
    a = ap.parse_args()
    s = None
    for aoi in a.aoi or DEMO_AOIS:
        found = search(aoi, a.start, a.end)
        if a.covering:
            lon, lat = map(float, a.covering.split(","))
            found = [g for g in found if covers(g, lon, lat) is not False]
        d = OUT / aoi
        d.mkdir(parents=True, exist_ok=True)
        (d / "search.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        clear = [g for g in found if 0 <= g["cloud_pct"] <= a.max_cloud]
        print(f"{aoi}: {len(found)} EMIT scene(s), {len(clear)} at or under {a.max_cloud:.0f}% cloud")
        for g in found:
            print(f"    {g['start'][:10]}  cloud {g['cloud_pct']:>5.0f}%  {g['id']}")
        if a.action != "download":
            continue
        pick = [g for g in found if g["id"] in a.ids] if a.ids else \
            sorted(clear, key=lambda g: g["cloud_pct"])[:a.max_per_aoi]
        s = s or session(a.user)
        for g in pick:
            if not g["url"]:
                print(f"  {g['id']}: no download link, skipped")
                continue
            nc = d / Path(g["url"]).name
            print(f"  downloading {g['id']} (~1.8 GB) ...")
            download(s, g["url"], nc)
            tif = clip(nc, aoi, d, g["id"], g["start"][:10])
            print(f"    {'clipped: ' + tif.name if tif else 'scene does not cover the AOI box, nothing written'}")
            if not a.keep_nc:
                nc.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
