"""Offline checks for fetch_liss4.py and prepare_liss4.py: a fake Bhoonidhi API and a synthetic LISS-IV zip.

    python -m pytest ai/test_liss4.py -q
"""
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

AOI = "MH_Chandrapur_coal"


def _zip(path: Path, date: str = "08-JAN-2025") -> Path:
    import fetch_liss4
    w, s, e, n = transform_bounds("EPSG:4326", "EPSG:32644", *fetch_liss4.bbox(AOI))
    res, width, height = 5.8, int((e - w) / 5.8) + 40, int((n - s) / 5.8) + 40
    tr = from_origin(w - 100, n + 100, res, res)
    with zipfile.ZipFile(path, "w") as zf:
        for b in (2, 3, 4):
            arr = np.full((height, width), 100 * b, dtype="uint16")
            arr[: height // 2, : width // 2] += 50          # a feature in the north-west quarter
            tif = path.parent / f"BAND{b}.tif"
            with rasterio.open(tif, "w", driver="GTiff", width=width, height=height, count=1, dtype="uint16",
                               crs="EPSG:32644", transform=tr, nodata=0) as d:
                d.write(arr, 1)
            zf.write(tif, f"PRODUCT/BAND{b}.tif"); tif.unlink()
        zf.writestr("PRODUCT/BAND_META.txt", f"DateOfPass={date}\nSatID=IRS-R2A\n")
    return path


class _Fake(BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        self.send_response(code); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.calls.append((self.path, body))
        if self.path == "/auth/token":
            ok = body.get("password") == "pw" or body.get("grant_type") == "refresh_token"
            return self._send(200 if ok else 401, json.dumps({"access_token": "T", "refresh_token": "R", "expires_in": 3600}).encode())
        if self.path == "/data/search":
            assert self.headers["Authorization"] == "Bearer T"
            feats = [{"id": f"L4_{m}", "collection": "ResourceSat-2A_LISS4-MX70_L2",
                      "properties": {"datetime": f"2025-{m:02d}-10T05:00:00Z", "Cloud_Cover": str(c), "Online": "Y"}}
                     for m, c in ((1, 5), (1, 2), (3, 0), (5, 40))]
            return self._send(200, json.dumps({"features": feats, "links": []}).encode())
        self._send(404, b"{}")

    def do_GET(self):
        _Fake.calls.append((self.path, None))
        if self.path.startswith("/download"):
            return self._send(200, Path(self.server.zip_path).read_bytes(), "application/zip")
        self._send(404, b"{}")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    (tmp_path / "data" / "05_sentinel2").mkdir(parents=True)
    monkeypatch.setenv("KHANIJ_DATA", str(tmp_path / "data"))
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    srv.zip_path = _zip(tmp_path / "product.zip")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    import fetch_liss4
    monkeypatch.setattr(fetch_liss4, "API", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setattr(fetch_liss4, "TOKEN_FILE", tmp_path / ".auth" / "t.json")
    monkeypatch.setattr(fetch_liss4, "SEARCH_GAP_S", 0); monkeypatch.setattr(fetch_liss4, "DOWNLOAD_GAP_S", 0)
    _Fake.calls = []
    yield tmp_path
    srv.shutdown()


def test_search_picks_clearest_scene_per_month_and_downloads(env):
    import fetch_liss4
    fetch_liss4.main(["download", "--aoi", AOI, "--max-per-aoi", "2", "--user", "u", "--password", "pw"])
    d = env / "data" / "05b_liss4" / AOI
    manifest = json.loads((d / "manifest.json").read_text())
    assert sorted(v["date"] for v in manifest.values()) == ["2025-01-10", "2025-03-10"]
    assert manifest["L4_1"]["cloud_pct"] == 2.0           # the clearer of the two January scenes
    assert all(v["status"] == "ok" for v in manifest.values())
    search = [b for p, b in _Fake.calls if p == "/data/search"][0]
    assert search["filter"] == {"op": "eq", "args": [{"property": "Online"}, "Y"]}
    assert search["intersects"]["type"] == "Polygon"
    # second run skips finished files
    fetch_liss4.main(["download", "--aoi", AOI, "--max-per-aoi", "2", "--user", "u", "--password", "pw"])
    assert "skipped" in json.loads((d / "manifest.json").read_text())["L4_1"]["status"]


def test_prepare_aligns_to_grid(env):
    import prepare_liss4
    raw = env / "data" / "05b_liss4" / AOI / "raw"; raw.mkdir(parents=True)
    _zip(raw / "ResourceSat-2A_LISS4-MX70_L2__ABC123.zip")
    prepare_liss4.main(["--aoi", AOI])
    index = json.loads((raw.parent / "index.json").read_text())["ABC123"]
    assert index["date"] == "2025-01-08" and index["coverage"] > 0.95
    with rasterio.open(raw.parent / index["file"]) as ds:
        assert ds.count == 3 and ds.res == (5.0, 5.0) and ds.crs.to_epsg() == 32644
        assert ds.transform.c % 10 == 0 and ds.transform.f % 10 == 0   # on the S2 10 m lattice
        green, nir = ds.read(1), ds.read(3)
        assert green[5, 5] == 250 and nir[-5, -5] == 400
    assert (raw.parent / "quicklooks" / (Path(index["file"]).stem + ".png")).exists()


def test_pick_without_cloud_cover_spreads_dry_months():
    import fetch_liss4
    items = [{"id": f"S{y}{m:02d}", "bbox": [79.0, 21.6, 79.9, 20.8],
              "properties": {"datetime": f"{y}-{m:02d}-05T00:00:00Z", "Online": "Y"}}
             for y in (2024, 2025) for m in range(1, 13)]
    chosen = fetch_liss4.pick(items, 3, AOI)
    dates = [fetch_liss4.when(i) for i in chosen]
    assert dates[0] == "2024-01-05" and dates[-1] == "2025-12-05"     # spans the whole period
    assert all(int(d[5:7]) not in (6, 7, 8, 9) for d in dates)       # no monsoon scenes
    assert fetch_liss4.cloud_label(chosen[0]) == "cloud not reported"


def test_download_exact_ids(env):
    import fetch_liss4
    fetch_liss4.main(["download", "--aoi", AOI, "--ids", "L4_5", "--user", "u", "--password", "pw"])
    manifest = json.loads((env / "data" / "05b_liss4" / AOI / "manifest.json").read_text())
    assert list(manifest) == ["L4_5"]
