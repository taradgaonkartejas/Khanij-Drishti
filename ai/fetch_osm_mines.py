"""Mine and quarry outlines from OpenStreetMap as they stood on given dates (Overpass "attic" queries).

No .osh history file is needed: Overpass keeps OSM history and answers a query for any past date.

    python ai/fetch_osm_mines.py                                   # Chandrapur, Gadchiroli, Nagpur; 2024-01-01 and 2025-12-31
    python ai/fetch_osm_mines.py --aoi MH_Nagpur_manganese --dates 2023-01-01 2024-06-30

Writes data/14_app_data/osm_mines/<aoi>/osm_mines_<date>.geojson (EPSG:4326) and a summary of what was added,
removed or changed between the dates. Features are mine FOOTPRINTS mapped by volunteers (landuse=quarry,
industrial=mine, spoil heaps, mining landfills), not legal lease boundaries.
Data (c) OpenStreetMap contributors, ODbL 1.0.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
from app.aois import bbox  # noqa: E402

ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
DEMO_AOIS = ["MH_Chandrapur_coal", "MH_Surjagarh_Gadchiroli_iron", "MH_Nagpur_manganese"]
SELECTORS = ['["landuse"="quarry"]', '["industrial"="mine"]', '["man_made"="spoil_heap"]',
             '["landuse"="landfill"]["landfill"~"mine|overburden"]', '["landuse"="industrial"]["name"~"[Mm]ine|[Cc]olliery|OCP|MOIL|WCL"]']


def query(aoi: str, date: str) -> dict:
    w, s, e, n = bbox(aoi)
    box = f"({s},{w},{n},{e})"
    body = "".join(f"wr{sel}{box};" for sel in SELECTORS)
    q = f'[out:json][timeout:180][date:"{date}T00:00:00Z"];({body});out tags geom;'
    data = urllib.parse.urlencode({"data": q}).encode()
    last = None
    for url in ENDPOINTS:
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=data, headers={"User-Agent": "khanij-drishti-demo/1.0"})
                with urllib.request.urlopen(req, timeout=240) as r:
                    return json.loads(r.read())
            except Exception as exc:  # busy server (429/504) or network: wait and retry, then try the mirror
                last = exc
                time.sleep(10 * (attempt + 1))
    raise SystemExit(f"Overpass failed for {aoi} {date}: {last}")


def ring(geom: list[dict]) -> list[list[float]]:
    pts = [[round(p["lon"], 7), round(p["lat"], 7)] for p in geom if p]
    if pts and pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts


def to_features(osm: dict, date: str) -> list[dict]:
    feats = []
    for el in osm.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "way" and el.get("geometry"):
            r = ring(el["geometry"])
            if len(r) < 4:
                continue
            geom = {"type": "Polygon", "coordinates": [r]}
        elif el["type"] == "relation":
            outers = [ring(m["geometry"]) for m in el.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
            outers = [r for r in outers if len(r) >= 4]
            if not outers:
                continue
            geom = {"type": "MultiPolygon", "coordinates": [[r] for r in outers]}
        else:
            continue
        kind = tags.get("landuse") or tags.get("industrial") or tags.get("man_made") or "mine"
        feats.append({"type": "Feature", "geometry": geom, "properties": {
            "osm_id": f"{el['type'][0]}{el['id']}", "kind": kind, "name": tags.get("name"),
            "operator": tags.get("operator"), "resource": tags.get("resource"), "as_of": date,
            "source": "OpenStreetMap (Overpass attic)", "licence": "ODbL 1.0, (c) OpenStreetMap contributors",
            "simulated": False}})
    return feats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aoi", nargs="*", default=DEMO_AOIS)
    ap.add_argument("--dates", nargs="*", default=["2024-01-01", "2025-12-31"])
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "14_app_data" / "osm_mines")
    a = ap.parse_args()
    for aoi in a.aoi:
        d = a.out / aoi
        d.mkdir(parents=True, exist_ok=True)
        snaps = {}
        for date in a.dates:
            feats = to_features(query(aoi, date), date)
            snaps[date] = {f["properties"]["osm_id"]: f for f in feats}
            (d / f"osm_mines_{date}.geojson").write_text(
                json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
            print(f"{aoi} {date}: {len(feats)} outline(s)")
        dates = sorted(snaps)
        for d0, d1 in zip(dates, dates[1:]):
            a0, a1 = snaps[d0], snaps[d1]
            added = sorted(set(a1) - set(a0))
            removed = sorted(set(a0) - set(a1))
            changed = sorted(k for k in set(a0) & set(a1) if a0[k]["geometry"] != a1[k]["geometry"])
            print(f"  {d0} -> {d1}: {len(added)} added, {len(removed)} removed, {len(changed)} reshaped")
            for k in added + changed:
                p = a1[k]["properties"]
                print(f"    {'new' if k in added else 'reshaped'} {k} {p['kind']} {p['name'] or ''}")


if __name__ == "__main__":
    main()
