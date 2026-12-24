"""Search and download free ResourceSat LISS-IV scenes (5.8 m) from ISRO's Bhoonidhi for our AOIs.

LISS-IV gives green, red and near-infrared at 5.8 m, about 3x sharper than Sentinel-2's 10 m, which should help
with small pits (Nagpur manganese) and sand. Under India's 2023 space policy, imagery of 5 m and coarser is free.
You need a free Bhoonidhi account: https://bhoonidhi.nrsc.gov.in/bhoonidhi/login.html

    set BHOONIDHI_USER=...        (Windows; use export on Linux/WSL)
    set BHOONIDHI_PASS=...        (or leave it out and type it when asked)
    python ai/fetch_liss4.py list-collections                 # check the LISS-IV collection ids on the live API
    python ai/fetch_liss4.py search                           # all 13 AOIs, 2024-2025; writes the search results only
    python ai/fetch_liss4.py search --aoi MH_Nagpur_manganese --start 2025-01-01 --end 2025-05-31
    python ai/fetch_liss4.py download --max-per-aoi 4         # least cloudy scenes per AOI; finished files are skipped
    python ai/fetch_liss4.py thumbs --aoi MH_Nagpur_manganese # small quicklooks in <aoi>/thumbs/ to check cloud by eye
    python ai/fetch_liss4.py download --aoi MH_Nagpur_manganese --ids <scene id> ...   # exactly these scenes
    python ai/prepare_liss4.py                                # then clip and align them to our grids

API (Bhoonidhi, NRSC): POST /auth/token, POST /data/search (STAC + CQL2-JSON), GET /download?id=&collection=.
The API limits search to about 3 requests a second and download starts to 2 a minute; this script stays under both.
Only scenes marked Online=Y can be downloaded; others must be ordered on the Bhoonidhi website.
Output: <data>/05b_liss4/<aoi>/raw/<collection>__<id>.zip, plus search.json and manifest.json per AOI.
Stdlib only, so it runs without the AI environment.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
from datetime import date, timedelta
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
from app.aois import AOIS, bbox  # noqa: E402

API = os.environ.get("BHOONIDHI_API", "https://bhoonidhi-api.nrsc.gov.in")
COLLECTIONS = ["ResourceSat-2_LISS4-MX70_L2", "ResourceSat-2A_LISS4-MX70_L2"]
TOKEN_FILE = ROOT / "ai" / ".auth" / "bhoonidhi_token.json"   # gitignored; the password is never stored
SEARCH_GAP_S = 0.4
DOWNLOAD_GAP_S = 31.0
UA = "khanij-drishti-liss4/1"


def data_dir() -> Path:
    env = os.environ.get("KHANIJ_DATA")
    for p in ([Path(env)] if env else []) + [ROOT / "data" / "Data", ROOT / "data"]:
        if (p / "05_sentinel2").is_dir():
            return p
    return ROOT / "data"


def log(msg: str) -> None:
    print(msg, flush=True)


def _call(url: str, body: dict | None = None, token: str | None = None, timeout: int = 120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("User-Agent", UA)
    req.add_header("Accept", "application/json")
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class Session:
    def __init__(self, user: str | None, password: str | None):
        self.user = user or os.environ.get("BHOONIDHI_USER") or input("Bhoonidhi user id: ").strip()
        self._password = password or os.environ.get("BHOONIDHI_PASS")
        self.token = self._token()

    def _save(self, tok: dict) -> None:
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        tok = {**tok, "user": self.user, "expires_at": time.time() + int(tok.get("expires_in", 3600))}
        TOKEN_FILE.write_text(json.dumps(tok))
        try:
            os.chmod(TOKEN_FILE, 0o600)
        except OSError:
            pass

    def _token(self, force: bool = False) -> str:
        cache = {}
        if TOKEN_FILE.exists() and not force:
            cache = json.loads(TOKEN_FILE.read_text())
            if cache.get("user") != self.user:
                cache = {}
        if cache.get("access_token") and cache.get("expires_at", 0) > time.time() + 60:
            return cache["access_token"]
        if cache.get("refresh_token"):
            st, raw = _call(f"{API}/auth/token", {"userId": self.user, "refresh_token": cache["refresh_token"],
                                                   "grant_type": "refresh_token"})
            if st == 200 and json.loads(raw).get("access_token"):
                tok = json.loads(raw); self._save(tok); return tok["access_token"]
        if not self._password:
            self._password = getpass.getpass(f"Bhoonidhi password for {self.user}: ")
        st, raw = _call(f"{API}/auth/token", {"userId": self.user, "password": self._password, "grant_type": "password"})
        if st != 200 or not json.loads(raw or b"{}").get("access_token"):
            raise SystemExit(f"Bhoonidhi login failed (HTTP {st}): {raw[:300]!r}")
        tok = json.loads(raw); self._save(tok)
        return tok["access_token"]

    def call(self, url: str, body: dict | None = None) -> dict:
        for attempt in range(6):
            st, raw = _call(url, body, self.token)
            if st == 200:
                return json.loads(raw)
            if st == 401:
                self.token = self._token(force=True); continue
            if st in (429, 503, 504):
                time.sleep(10 * (attempt + 1)); continue
            raise SystemExit(f"Bhoonidhi request failed (HTTP {st}) {url}: {raw[:300]!r}")
        raise SystemExit(f"Bhoonidhi kept refusing {url}; try again later.")


def polygon(aoi: str) -> dict:
    w, s, e, n = bbox(aoi)
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def query(aoi: str, start: str, end: str, collections: list[str], online_only: bool, max_cloud: float | None) -> dict:
    q = {"collections": collections, "intersects": polygon(aoi), "limit": 200,
         "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z", "filter-lang": "cql2-json"}
    filters = []
    if online_only:
        filters.append({"op": "eq", "args": [{"property": "Online"}, "Y"]})
    # Cloud cover is not filtered on the server: LISS-IV items do not carry Cloud_Cover, so a server-side
    # filter would drop every scene. --max-cloud is applied locally, to scenes that report it.
    if filters:
        q["filter"] = filters[0] if len(filters) == 1 else {"op": "and", "args": filters}
    return q


def cloud(item: dict) -> float | None:
    """Reported cloud cover in percent, or None (Bhoonidhi LISS-IV items do not report it)."""
    p = item.get("properties", {})
    for k in ("Cloud_Cover", "eo:cloud_cover", "cloud_cover"):
        try:
            return float(p[k])
        except (KeyError, TypeError, ValueError):
            pass
    return None


# Typical cloud over Vidarbha by month (%), used only to rank scenes that report no cloud cover:
# the dry season (November to April) first, the monsoon (June to September) last.
SEASON_CLOUD = {1: 10, 2: 10, 3: 15, 4: 20, 5: 30, 6: 80, 7: 90, 8: 90, 9: 75, 10: 40, 11: 15, 12: 10}
DRY_MAX = 30


def cloud_rank(item: dict) -> float:
    c = cloud(item)
    if c is not None:
        return c
    m = when(item)[5:7]
    return SEASON_CLOUD.get(int(m), 100) if m.isdigit() else 100


def cloud_label(item: dict) -> str:
    c = cloud(item)
    return f"{c:.0f}% cloud" if c is not None else "cloud not reported"


def coverage(item: dict, aoi: str) -> float:
    """Share of the AOI box inside the scene's bounding box (0..1)."""
    b = item.get("bbox") or []
    if len(b) != 4:
        return 1.0
    w, e, s_, n = min(b[0], b[2]), max(b[0], b[2]), min(b[1], b[3]), max(b[1], b[3])
    aw, as_, ae, an = bbox(aoi)
    ix = max(0.0, min(e, ae) - max(w, aw)); iy = max(0.0, min(n, an) - max(s_, as_))
    return round(ix * iy / ((ae - aw) * (an - as_)), 3)


def when(item: dict) -> str:
    p = item.get("properties", {})
    return str(p.get("datetime") or p.get("start_datetime") or p.get("DOP") or "")[:10]


MAX_RANGE_DAYS = 360   # Bhoonidhi refuses a search window longer than 366 days (HTTP 406)


def windows(start: str, end: str) -> list[tuple[str, str]]:
    """Split [start, end] into consecutive windows the API accepts."""
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    if s > e:
        raise SystemExit("--start must not be after --end")
    out = []
    while s <= e:
        w_end = min(e, s + timedelta(days=MAX_RANGE_DAYS - 1))
        out.append((s.isoformat(), w_end.isoformat()))
        s = w_end + timedelta(days=1)
    return out


def search(sess: Session, aoi: str, args) -> list[dict]:
    items: list[dict] = []
    seen: set[str] = set()
    for w_start, w_end in windows(args.start, args.end):
        q = query(aoi, w_start, w_end, args.collections, not args.include_offline, args.max_cloud)
        got = 0
        while True:
            time.sleep(SEARCH_GAP_S)
            doc = sess.call(f"{API}/data/search", q)
            feats = doc.get("features", [])
            for f in feats:
                key = f'{f.get("collection")}|{f.get("id")}|{when(f)}|{cloud(f)}'   # windows may overlap at the edges
                if args.max_cloud is not None and cloud(f) is not None and cloud(f) >= args.max_cloud:
                    continue
                if key not in seen:
                    seen.add(key); items.append(f)
            got += len(feats)
            nxt = next((l.get("href") for l in doc.get("links", []) if l.get("rel") == "next"), None)
            if not feats or not nxt or got >= 1000:
                break
            q = {**q, "token": urllib.parse.parse_qs(urllib.parse.urlparse(nxt).query).get("token", [""])[0]}
    items.sort(key=lambda i: (-coverage(i, aoi), cloud_rank(i), when(i)))
    return items


def pick(items: list[dict], n: int, aoi: str | None = None) -> list[dict]:
    """At most one scene per month (the best-covering, clearest). When cloud cover is reported, take the n
    clearest months. When it is not, take dry-season months spread evenly from first to last, so the set
    spans the whole period (a before and an after for change detection)."""
    best: dict[str, dict] = {}
    for it in sorted(items, key=lambda i: (-(coverage(i, aoi) if aoi else 1.0), cloud_rank(i), when(i))):
        best.setdefault(when(it)[:7], it)
    months = list(best.values())
    if all(cloud(i) is not None for i in months):
        return sorted(sorted(months, key=lambda i: (cloud_rank(i), when(i)))[:n], key=when)
    full = [i for i in months if not aoi or coverage(i, aoi) >= 0.9] or months
    dry = sorted([i for i in full if cloud_rank(i) <= DRY_MAX] or full, key=when)
    if len(dry) <= n:
        return dry
    if n == 1:
        return [dry[-1]]
    idx = sorted({round(k * (len(dry) - 1) / (n - 1)) for k in range(n)})
    return [dry[k] for k in idx]


def save_thumbs(items: list[dict], aoi: str, dest: Path, min_coverage: float) -> None:
    """Save Bhoonidhi's small quicklook JPEGs (public, about 100 kB each) so cloud can be checked by eye
    before the 500 MB downloads. File names start with the date, then the scene id to pass to --ids."""
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for it in sorted(items, key=when):
        if coverage(it, aoi) < min_coverage:
            continue
        href = ((it.get("assets") or {}).get("thumbnail") or {}).get("href")
        out = dest / f"{when(it)}_{it.get('id')}.jpg"
        if not href or out.exists():
            continue
        try:
            with urllib.request.urlopen(urllib.request.Request(href, headers={"User-Agent": UA}), timeout=60) as r:
                out.write_bytes(r.read())
            n += 1
        except (urllib.error.URLError, OSError) as e:
            log(f"  thumbnail failed for {it.get('id')}: {e}")
        time.sleep(SEARCH_GAP_S)
    log(f"  {n} new thumbnail(s) in {dest}")


def download(sess: Session, item: dict, dest_dir: Path) -> str:
    dest = dest_dir / f"{item['collection']}__{item['id']}.zip"
    if dest.exists() and dest.stat().st_size > 0:
        return "skipped (already downloaded)"
    url = f"{API}/download?id={urllib.parse.quote(item['id'])}&collection={urllib.parse.quote(item['collection'])}"
    for attempt in range(1, 6):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {sess.token}", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                part = dest.with_suffix(".zip.part")
                with open(part, "wb") as fh:
                    while chunk := r.read(1 << 20):
                        fh.write(chunk)
                part.replace(dest)
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 401:
                sess.token = sess._token(force=True); continue
            if e.code == 404:
                return "not online (order it on the Bhoonidhi website)"
            if e.code in (412, 429, 504):
                log(f"    busy (HTTP {e.code}); waiting"); time.sleep(60 * attempt); continue
            return f"failed (HTTP {e.code})"
        except (urllib.error.URLError, TimeoutError) as e:
            log(f"    network error {e}; retrying"); time.sleep(30)
    return "failed after retries"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=["list-collections", "search", "thumbs", "download"])
    ap.add_argument("--aoi", action="append", help="AOI id (repeatable); default: all AOIs")
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default="2025-12-31")
    ap.add_argument("--max-cloud", type=float, default=None, help="drop scenes at or above this cloud %% (API filter)")
    ap.add_argument("--max-per-aoi", type=int, default=4, help="scenes to download per AOI (least cloudy, one per month)")
    ap.add_argument("--collections", nargs="+", default=COLLECTIONS)
    ap.add_argument("--include-offline", action="store_true", help="also list scenes that must be ordered")
    ap.add_argument("--ids", nargs="+", help="download exactly these scene ids (from search.json or thumbs/)")
    ap.add_argument("--min-coverage", type=float, default=0.9, help="thumbs: only scenes covering this share of the AOI")
    ap.add_argument("--user"); ap.add_argument("--password")
    args = ap.parse_args(argv)

    sess = Session(args.user, args.password)
    if args.action == "list-collections":
        doc = sess.call(f"{API}/data/collections")
        for c in doc.get("collections", []):
            mark = "  <- LISS-IV" if "LISS4" in c.get("id", "") else ""
            log(f"{c.get('id')}{mark}")
        return

    out_root = data_dir() / "05b_liss4"
    for aoi in args.aoi or list(AOIS):
        if aoi not in AOIS:
            raise SystemExit(f"Unknown AOI {aoi}. Choose from: {', '.join(AOIS)}")
        d = out_root / aoi
        d.mkdir(parents=True, exist_ok=True)
        items = search(sess, aoi, args)
        (d / "search.json").write_text(json.dumps(items, indent=1))
        online = [i for i in items if str(i.get("properties", {}).get("Online", "Y")) == "Y"]
        log(f"{aoi}: {len(items)} scene(s), {len(online)} online")
        if args.ids:
            chosen = sorted([i for i in online if i.get("id") in set(args.ids)], key=when)
            missing = set(args.ids) - {i.get("id") for i in chosen}
            if missing:
                log(f"  not found online for {aoi}: {', '.join(sorted(missing))}")
        else:
            chosen = pick(online, args.max_per_aoi, aoi)
        if args.action == "thumbs":
            save_thumbs(online, aoi, d / "thumbs", args.min_coverage)
            continue
        log("  would download: " if args.action != "download" else "  downloading: ")
        for i in chosen:
            log(f"    {when(i)}  {cloud_label(i)}, covers {coverage(i, aoi):.0%} of the AOI  {i['id']}")
        if any(cloud(i) is None for i in chosen):
            log("  Cloud cover is not reported: dry-season months are preferred. Check the quicklooks after prepare_liss4.py.")
        if args.action != "download":
            continue
        manifest_path = d / "manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        (d / "raw").mkdir(exist_ok=True)
        for it in chosen:
            log(f"  downloading {when(it)} {it['id']} ...")
            status = download(sess, it, d / "raw")
            log(f"    {status}")
            manifest[it["id"]] = {"collection": it["collection"], "date": when(it), "cloud_pct": cloud(it),
                                  "status": status, "source": "Bhoonidhi (NRSC/ISRO)", "checked_at": time.strftime("%Y-%m-%d")}
            manifest_path.write_text(json.dumps(manifest, indent=1))
            if status == "ok":
                time.sleep(DOWNLOAD_GAP_S)


if __name__ == "__main__":
    main()
