"""Import REAL mining-lease boundaries (corner tables, KML, GeoJSON) into the `reference_leases` table.

The demo workflow (reconciliation, quota, halt queue) runs on the SIMULATED leases in app/leases.py, because only
they have state-system records. Real boundaries are kept apart, as reference outlines on the map and in the
boundary audit, until DGM supplies the lease register and the matching e-TP / MCDR records.

Inputs (any mix):

  metadata CSV   one row per lease: lease_id, aoi_id, district, mineral, lessee, valid_from, valid_to,
                 area_ha_stated, boundary_quality, source, source_url, note
                 optional extent columns lat_min, lat_max, lon_min, lon_max: a published bounding range,
                 used when no corners are known (boundary_quality must then be "published_extent")
  corners CSV    lease_id, part (optional, default 1), seq (optional, default file order), lat, lon
                 lat/lon in decimal degrees or DMS: 19°36'58.96"N, 19 36 58.96 N, 79º16'45''E
  KML            Placemark name = lease_id; Polygon / MultiGeometry outer rings
  GeoJSON        Feature property lease_id; Polygon or MultiPolygon in EPSG:4326

A shapefile: convert it first, e.g. `ogr2ogr -f GeoJSON -t_srs EPSG:4326 leases.geojson leases.shp`.

Quality levels, shown with every outline:

  surveyed          DGPS / total-station corner pillars from the lease deed, mining plan or DGM register
  digitised         corners read off a published map or document (approximate)
  published_extent  only the bounding latitude/longitude range is published: a rectangle around the lease,
                    larger than it, so it can only rule activity OUT of the lease, never in

    python -m app.lease_import --meta meta.csv [--corners corners.csv] [--kml a.kml] [--geojson b.geojson]
                               [--out reference_leases.geojson]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any, Iterable

QUALITIES = ("surveyed", "digitised", "published_extent")
REQUIRED_META = ("lease_id", "mineral", "boundary_quality", "source")
AREA_WARN_PCT = 10.0     # drawn area vs stated area: warn above this difference (surveyed / digitised)
EARTH_R = 6_371_008.8

_DMS = re.compile(
    r"""^\s*(?P<h1>[NSEW])?\s*(?P<d>\d+(?:\.\d+)?)\s*(?:°|º|⁰|\s|d|:)?\s*
        (?:(?P<m>\d+(?:\.\d+)?)\s*(?:'|’|′|m|\s|:)?\s*)?
        (?:(?P<s>\d+(?:\.\d+)?)\s*(?:"|”|″|''|’’|s)?\s*)?(?P<h2>[NSEW])?\s*$""", re.X | re.I)


class ImportError_(ValueError):
    """A lease file could not be read or failed a check."""


def parse_coord(text: str | float, axis: str) -> float:
    """Decimal degrees or degrees-minutes-seconds -> signed decimal degrees. axis is 'lat' or 'lon'."""
    if isinstance(text, (int, float)):
        value = float(text)
    else:
        s = str(text).strip().replace("''", '"').replace("’’", '"')
        try:
            value = float(s)
        except ValueError:
            m = _DMS.match(s)
            if not m or (m["h1"] and m["h2"]):
                raise ImportError_(f"cannot read coordinate {text!r}")
            deg, mins, secs = float(m["d"]), float(m["m"] or 0), float(m["s"] or 0)
            if mins >= 60 or secs >= 60:
                raise ImportError_(f"minutes/seconds out of range in {text!r}")
            value = deg + mins / 60 + secs / 3600
            hemi = (m["h1"] or m["h2"] or "").upper()
            if hemi and hemi not in ("NS" if axis == "lat" else "EW"):
                raise ImportError_(f"{text!r} is not a {'latitude' if axis == 'lat' else 'longitude'}")
            if hemi in ("S", "W"):
                value = -value
    limit = 90 if axis == "lat" else 180
    if not -limit <= value <= limit:
        raise ImportError_(f"{axis} {value} out of range")
    return value


def ring_area_m2(ring: list[list[float]]) -> float:
    """Area of a lon/lat ring on the sphere (m², always positive). Good to well under 1% at lease scale."""
    if len(ring) < 4:
        return 0.0
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(ring, ring[1:]):
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total * EARTH_R ** 2 / 2)


def polygon_area_ha(polys: list[list[list[list[float]]]]) -> float:
    """MultiPolygon coordinates -> hectares (outer rings minus holes)."""
    return sum(ring_area_m2(p[0]) - sum(ring_area_m2(h) for h in p[1:]) for p in polys) / 10_000


def _close(ring: list[list[float]]) -> list[list[float]]:
    ring = [[round(x, 7), round(y, 7)] for x, y in ring]
    if ring[0] != ring[-1]:
        ring.append(list(ring[0]))
    if len(ring) < 4:
        raise ImportError_("a boundary needs at least 3 distinct corners")
    return ring


def extent_box(lat_min: float, lat_max: float, lon_min: float, lon_max: float) -> list[list[list[float]]]:
    if lat_min >= lat_max or lon_min >= lon_max:
        raise ImportError_("extent minimum must be below its maximum")
    return [_close([[lon_min, lat_min], [lon_max, lat_min], [lon_max, lat_max], [lon_min, lat_max]])]


# ------------------------------------------------------------------------------------------------ readers
def read_meta(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("lease_id") or row["lease_id"].startswith("#"):
                continue
            missing = [k for k in REQUIRED_META if not row.get(k)]
            if missing:
                raise ImportError_(f"{path.name} line {n}: missing {', '.join(missing)}")
            if row["boundary_quality"] not in QUALITIES:
                raise ImportError_(f"{path.name} line {n}: boundary_quality must be one of {', '.join(QUALITIES)}")
            if row["lease_id"] in out:
                raise ImportError_(f"{path.name} line {n}: lease {row['lease_id']} listed twice")
            out[row["lease_id"]] = row
    return out


def read_corners(path: Path) -> dict[str, list[list[list[list[float]]]]]:
    parts: dict[str, dict[str, list[tuple[float, int, list[float]]]]] = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("lease_id") or row["lease_id"].startswith("#"):
                continue
            try:
                lat, lon = parse_coord(row["lat"], "lat"), parse_coord(row["lon"], "lon")
            except (KeyError, ImportError_) as e:
                raise ImportError_(f"{path.name} line {n}: {e}") from None
            seq = float(row["seq"]) if row.get("seq") else n
            parts.setdefault(row["lease_id"], {}).setdefault(row.get("part") or "1", []).append((seq, n, [lon, lat]))
    return {lid: [[_close([pt for _, _, pt in sorted(pts)])] for _, pts in sorted(by_part.items())]
            for lid, by_part in parts.items()}


def _kml_rings(el) -> Iterable[list[list[float]]]:
    for coords in el.iter():
        if coords.tag.endswith("outerBoundaryIs"):
            text = next((c.text for c in coords.iter() if c.tag.endswith("coordinates")), "") or ""
            pts = [[float(v) for v in t.split(",")[:2]] for t in text.split()]
            yield _close(pts)


def read_kml(path: Path) -> dict[str, list[list[list[list[float]]]]]:
    root = ET.parse(path).getroot()
    out = {}
    for pm in root.iter():
        if not pm.tag.endswith("Placemark"):
            continue
        name = next((c.text for c in pm if c.tag.endswith("name")), None)
        rings = list(_kml_rings(pm))
        if name and rings:
            out[name.strip()] = [[r] for r in rings]
    return out


def read_geojson(path: Path) -> dict[str, list[list[list[list[float]]]]]:
    fc = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for f in fc.get("features", []):
        lid = (f.get("properties") or {}).get("lease_id")
        g = f.get("geometry") or {}
        if not lid:
            continue
        polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates") if g.get("type") == "MultiPolygon" else None
        if not polys:
            raise ImportError_(f"{path.name}: lease {lid} is not a Polygon/MultiPolygon")
        out[lid] = [[_close(r) for r in p] for p in polys]
    return out


# ------------------------------------------------------------------------------------------------ build
def _date(v: str | None) -> str | None:
    if not v:
        return None
    return date.fromisoformat(v).isoformat()


def build_features(meta: dict[str, dict], geoms: dict[str, list]) -> tuple[list[dict], list[str]]:
    """Join metadata and geometry; return GeoJSON features and human-readable warnings."""
    feats, warnings = [], []
    for lid in sorted(set(geoms) - set(meta)):
        warnings.append(f"{lid}: boundary has no metadata row, skipped")
    for lid, m in meta.items():
        polys = geoms.get(lid)
        quality = m["boundary_quality"]
        if polys is None and all(m.get(k) for k in ("lat_min", "lat_max", "lon_min", "lon_max")):
            if quality != "published_extent":
                raise ImportError_(f"{lid}: only an extent is given, so boundary_quality must be published_extent")
            polys = [extent_box(parse_coord(m["lat_min"], "lat"), parse_coord(m["lat_max"], "lat"),
                                parse_coord(m["lon_min"], "lon"), parse_coord(m["lon_max"], "lon"))]
        if polys is None:
            warnings.append(f"{lid}: no corners, outline or extent yet, skipped")
            continue
        if quality == "published_extent" and lid in geoms:
            warnings.append(f"{lid}: corners given, consider boundary_quality digitised or surveyed")
        drawn = round(polygon_area_ha(polys), 2)
        stated = float(m["area_ha_stated"]) if m.get("area_ha_stated") else None
        diff = round(100 * (drawn - stated) / stated, 1) if stated else None
        if diff is not None and quality != "published_extent" and abs(diff) > AREA_WARN_PCT:
            warnings.append(f"{lid}: drawn area {drawn} ha differs from stated {stated} ha by {diff}%: check corner order")
        valid_from, valid_to = _date(m.get("valid_from")), _date(m.get("valid_to"))
        if valid_from and valid_to and valid_to < valid_from:
            raise ImportError_(f"{lid}: valid_to before valid_from")
        feats.append({"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": polys},
                      "properties": {
                          "lease_id": lid, "aoi_id": m.get("aoi_id") or None, "district": m.get("district") or None,
                          "state": m.get("state") or "Maharashtra", "mineral": m["mineral"],
                          "lessee": m.get("lessee") or None, "valid_from": valid_from, "valid_to": valid_to,
                          "area_ha_stated": stated, "area_ha_drawn": drawn, "area_diff_pct": diff,
                          "boundary_quality": quality, "source": m["source"],
                          "source_url": m.get("source_url") or None, "note": m.get("note") or None,
                          "simulated": False}})
    return feats, warnings


def import_files(meta: Path, corners: Path | None = None, kml: Iterable[Path] = (),
                 geojson: Iterable[Path] = ()) -> tuple[list[dict], list[str]]:
    geoms: dict[str, list] = {}
    sources = ([read_corners(corners)] if corners else []) + [read_kml(p) for p in kml] + [read_geojson(p) for p in geojson]
    for g in sources:
        for lid, polys in g.items():
            if lid in geoms:
                raise ImportError_(f"{lid}: boundary given in more than one file")
            geoms[lid] = polys
    return build_features(read_meta(meta), geoms)


# ------------------------------------------------------------------------------------------------ database
BUNDLED_DIR = Path(__file__).parent / "reference_leases"


def bundled_features() -> tuple[list[dict], list[str]]:
    """The curated, published lease records shipped with the app, plus an optional DGM export dropped in
    14_app_data/leases/reference_leases.geojson (already in the output format; it wins on the same lease_id)."""
    from .config import APP_DATA_DIR
    feats, warnings = [], []
    meta = BUNDLED_DIR / "meta.csv"
    if meta.is_file():
        corners = BUNDLED_DIR / "corners.csv"
        feats, warnings = import_files(meta, corners if corners.is_file() else None)
    extra = APP_DATA_DIR / "leases" / "reference_leases.geojson"
    if extra.is_file():
        override = json.loads(extra.read_text(encoding="utf-8")).get("features", [])
        ids = {f["properties"]["lease_id"] for f in override}
        feats = [f for f in feats if f["properties"]["lease_id"] not in ids] + override
    return feats, warnings


REAL_AUDIT_BUFFER_M = 500


def demo_districts() -> set[str] | None:
    """DEMO_DISTRICTS (comma-separated, e.g. "Chandrapur,Nagpur") limits which districts' leases are loaded.
    Unset or "all" loads every district (the tests rely on that)."""
    raw = os.environ.get("DEMO_DISTRICTS", "").strip()
    if not raw or raw.lower() == "all":
        return None
    return {d.strip().lower() for d in raw.split(",") if d.strip()}


def in_demo(district: str | None) -> bool:
    keep = demo_districts()
    return keep is None or (district or "").lower() in keep


def real_lease_districts() -> set[str]:
    """REAL_LEASE_DISTRICTS (comma-separated) lists districts where real mine outlines replace the SIMULATED
    leases. Unset means none (the tests rely on that): every district keeps its simulated leases."""
    raw = os.environ.get("REAL_LEASE_DISTRICTS", "").strip()
    return {d.strip().lower() for d in raw.split(",") if d.strip()}


def simulated_allowed(district: str | None) -> bool:
    return (district or "").lower() not in real_lease_districts()


FOOTPRINT_MIN_HA = 2.0
_MINERAL = {"MH_Chandrapur_coal": "coal", "MH_Nagpur_manganese": "manganese ore",
            "MH_Surjagarh_Gadchiroli_iron": "iron ore"}
_SHORT = {"Chandrapur": "CHD", "Nagpur": "NGP", "Gadchiroli": "GAD"}


def footprint_features(published: list[dict] | None = None) -> list[dict]:
    """Mapped mine outlines (OpenStreetMap, ai/fetch_osm_mines.py) used as REAL leases in REAL_LEASE_DISTRICTS.
    Only open pits (kind quarry) of at least FOOTPRINT_MIN_HA. They show where digging is mapped, not the legal
    lease boundary, so boundary_quality is "mine_footprint". A named mine that matches a published lease record
    (e.g. Bhatadi) keeps that record's id, lessee and stated area and takes the mapped outline instead of the box."""
    from .aois import AOIS
    from .config import APP_DATA_DIR
    wanted = real_lease_districts()
    if not wanted:
        return []
    by_name = {}
    for f in published or []:
        p = f["properties"]
        key = p["lease_id"].split("-")[2].lower() if p["lease_id"].count("-") >= 3 else ""
        if key:
            by_name[key] = p
    out = []
    for aoi, meta in AOIS.items():
        if meta["district"].lower() not in wanted:
            continue
        files = sorted((APP_DATA_DIR / "osm_mines" / aoi).glob("osm_mines_*.geojson"))
        if not files:
            continue
        for f in json.loads(files[-1].read_text(encoding="utf-8")).get("features", []):
            p, g = f["properties"], f.get("geometry")
            if p.get("kind") != "quarry" or not g or g["type"] not in ("Polygon", "MultiPolygon"):
                continue
            polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
            drawn = round(polygon_area_ha(polys), 2)
            if drawn < FOOTPRINT_MIN_HA:
                continue
            way = p["osm_id"]
            name = (p.get("name") or "").strip()
            word = name.split()[0].lower() if name else ""
            pub = by_name.get(word)
            short = _SHORT.get(meta["district"], meta["district"][:3].upper())
            if pub:
                lid = pub["lease_id"]
            elif name:
                lid = f"MH-{short}-{re.sub(r'[^A-Z0-9]+', '', word.upper())}-OSM"
            else:
                lid = f"MH-{short}-OSM-{way.upper()}"
            src = (f"OpenStreetMap mine outline, way {way}, as of {p.get('as_of')} "
                   f"(ODbL, (c) OpenStreetMap contributors)")
            note = ("Mapped extent of the mine, not the legal lease boundary. "
                    + (f"Published record: {pub.get('source')}. " if pub else "")
                    + ("" if name else "Unnamed quarry in OpenStreetMap; lessee not published. "))
            out.append({"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": polys},
                        "properties": {
                            "lease_id": lid, "aoi_id": aoi, "district": meta["district"], "state": meta["state"],
                            "mineral": (pub or {}).get("mineral") or _MINERAL.get(aoi, p.get("resource") or "unknown"),
                            "lessee": (pub or {}).get("lessee") or p.get("operator") or "Lessee not published",
                            "name": name or None,
                            "valid_from": (pub or {}).get("valid_from"), "valid_to": (pub or {}).get("valid_to"),
                            "area_ha_stated": (pub or {}).get("area_ha_stated"), "area_ha_drawn": drawn,
                            "area_diff_pct": None, "boundary_quality": "mine_footprint", "source": src,
                            "source_url": f"https://www.openstreetmap.org/way/{way[1:]}",
                            "note": note.strip(), "simulated": False}})
    return out


def sync_real_leases(cur) -> int:
    """Upsert the real leases that have an outline into the `leases` table, so Lease audit, Change review and
    Measure volume can check them like the simulated ones (simulated=false). Real leases have no connected
    dispatch records, so reconciliation, risk and the halt queue skip them. Needs migration 0015. Idempotent."""
    feats, _ = bundled_features()
    prints = footprint_features(feats)
    ids = {f["properties"]["lease_id"] for f in prints}
    feats = [f for f in feats if f["properties"]["lease_id"] not in ids] + prints
    n = 0
    for f in feats:
        p = f["properties"]
        if not p.get("aoi_id") or f.get("geometry") is None or not in_demo(p.get("district")):
            continue
        cur.execute(
            """INSERT INTO leases (lease_id, aoi_id, state, district, mineral, mineral_class, lease_type, lessee,
                 valid_from, valid_to, area_ha, audit_buffer_m, planted_scenario, simulated, boundary_quality,
                 area_ha_stated, source, source_url, geom)
               SELECT %s,%s,%s,%s,%s,'major','mining lease',%s,%s,%s, round((ST_Area(g::geography) / 10000)::numeric, 2),
                      %s, NULL, false, %s,%s,%s,%s, g
               FROM (SELECT ST_Multi(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))) AS g) s
               ON CONFLICT (lease_id) DO UPDATE SET aoi_id=EXCLUDED.aoi_id, state=EXCLUDED.state,
                 district=EXCLUDED.district, mineral=EXCLUDED.mineral, lessee=EXCLUDED.lessee,
                 valid_from=EXCLUDED.valid_from, valid_to=EXCLUDED.valid_to, area_ha=EXCLUDED.area_ha,
                 boundary_quality=EXCLUDED.boundary_quality, area_ha_stated=EXCLUDED.area_ha_stated,
                 source=EXCLUDED.source, source_url=EXCLUDED.source_url, geom=EXCLUDED.geom
               WHERE NOT leases.simulated""",
            (p["lease_id"], p["aoi_id"], p.get("state"), p.get("district"), p["mineral"], p.get("lessee"),
             p.get("valid_from") or None, p.get("valid_to") or None, REAL_AUDIT_BUFFER_M, p["boundary_quality"],
             p.get("area_ha_stated"), p["source"], p.get("source_url"), json.dumps(f["geometry"])))
        n += 1
    return n


def sync_reference_leases(cur) -> int:
    """Replace the reference_leases table with the bundled + dropped-in records. Idempotent."""
    feats, _ = bundled_features()
    cur.execute("DELETE FROM reference_leases")
    for f in feats:
        p = f["properties"]
        cur.execute(
            """INSERT INTO reference_leases (lease_id, aoi_id, state, district, mineral, lessee, valid_from, valid_to,
                 area_ha_stated, area_ha_drawn, boundary_quality, source, source_url, note, geom)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                       ST_Multi(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))))""",
            (p["lease_id"], p.get("aoi_id"), p.get("state"), p.get("district"), p["mineral"], p.get("lessee"),
             p.get("valid_from"), p.get("valid_to"), p.get("area_ha_stated"), p.get("area_ha_drawn"),
             p["boundary_quality"], p["source"], p.get("source_url"), p.get("note"), json.dumps(f["geometry"])))
    return len(feats)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--meta", type=Path, required=True)
    ap.add_argument("--corners", type=Path)
    ap.add_argument("--kml", type=Path, action="append", default=[])
    ap.add_argument("--geojson", type=Path, action="append", default=[])
    ap.add_argument("--out", type=Path, help="write a FeatureCollection (default: print to stdout)")
    a = ap.parse_args(argv)
    try:
        feats, warnings = import_files(a.meta, a.corners, a.kml, a.geojson)
    except (ImportError_, OSError, ET.ParseError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    for f in feats:
        p = f["properties"]
        print(f"  {p['lease_id']:<28} {p['boundary_quality']:<17} drawn {p['area_ha_drawn']:>9} ha"
              f"  stated {p['area_ha_stated'] or '-':>9}", file=sys.stderr)
    text = json.dumps({"type": "FeatureCollection", "name": "reference_leases", "features": feats}, indent=1)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
