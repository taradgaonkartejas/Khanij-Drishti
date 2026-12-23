"""Before/after evidence sites from the AI engineer's pack (data/14_app_data/before_after/index.json).

Each site has a before and an after photo, dug-area outlines with hectares outside the lease, and for the
hyperspectral sites (AVIRIS-NG, 425 bands) an infrared view and a five-class ground-type map. Most "after"
images are SIMULATED (the index says so per image); Durgapur's LISS-IV pair is real.

Two kinds of site:
  - a site whose lease is real (lease.demo false): a mapped mine outline (OpenStreetMap). Real sites built by
    ai/real_before_after.py have a real AVIRIS-NG before and a real Sentinel-2 after. If the lease is already
    loaded (Chandrapur's OSM leases) the site attaches to it; otherwise it is loaded as a REAL lease (no records,
    so no halt) in the pseudo-district "Showcase", which also holds the out-of-district sites;
  - a showcase site (lease.demo true): its demo lease is loaded as a SIMULATED lease in the pseudo-district
    "Showcase", kept apart from the real Chandrapur/Nagpur/Gadchiroli leases, and an alert is raised from its
    dug outlines. Showcase leases have no dispatch records, so no halt can be recommended for them.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from .aois import AOIS
from . import config

SHOWCASE = "Showcase"
FILE_RE = re.compile(r"^[A-Za-z0-9_]+/[A-Za-z0-9_.-]+\.(jpg|jpeg|png)$")
SHOWCASE_VALID = ("2023-01-01", "2033-12-31")


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _root() -> Path:
    return config.APP_DATA_DIR / "before_after"


def index() -> dict[str, Any]:
    p = _root() / "index.json"
    if not p.exists():
        return {"version": 0, "sites": []}
    return _load(str(p), p.stat().st_mtime)


def _url(rel: str | None) -> str | None:
    return f"/before-after/files/{rel}" if rel and FILE_RE.match(rel) else None


def _public(site: dict[str, Any]) -> dict[str, Any]:
    """The site as the frontend needs it: file paths turned into URLs, everything else as in the index."""
    s = json.loads(json.dumps(site))
    for side in ("before", "after"):
        if s.get(side):
            s[side]["url"] = _url(s[side].get("photo"))
    h = s.get("hyper")
    if h:
        for k in ("infrared", "ground"):
            if h.get(k):
                h[k] = {side: _url(v) for side, v in h[k].items()}
    s["showcase"] = bool((s.get("lease") or {}).get("demo"))
    s["lease_id"] = showcase_lease_id(s) if s["showcase"] else (s.get("lease") or {}).get("id")
    s["simulated"] = s["showcase"] or any((s.get(k) or {}).get("simulated") for k in ("before", "after"))
    return s


def showcase_lease_id(site: dict[str, Any]) -> str:
    return f"{site['lease']['id']}-SC"


def sites() -> list[dict[str, Any]]:
    return [_public(s) for s in index().get("sites", [])]


def site_for_lease(lease_id: str) -> dict[str, Any] | None:
    """The site whose lease is this one. A real lease matches on its id or its id with an -OSM/-WCL suffix."""
    all_sites = sites()
    exact = [s for s in all_sites if s.get("lease_id") == lease_id]
    if exact:
        return exact[0]
    for s in all_sites:
        lid = s.get("lease_id")
        if lid and lease_id.startswith(f"{lid}-"):
            return s
    return None


def file_path(rel: str) -> Path | None:
    if not FILE_RE.match(rel):
        return None
    root = _root().resolve()
    p = (root / rel).resolve()
    return p if p.is_file() and root in p.parents else None


def _aoi_for(site: dict[str, Any]) -> str | None:
    if site["id"] in AOIS:
        return site["id"]
    district = (site.get("district") or "").lower()
    return next((a for a, m in AOIS.items() if m["district"].lower() == district), None)


def sync_showcase_leases(cur) -> int:
    """Load each showcase site's demo lease as a SIMULATED lease, and each real site's mine outline as a REAL
    lease, in the pseudo-district 'Showcase'. A real lease that is already loaded is left as it is. Idempotent."""
    n = 0
    for s in sites():
        if not (s.get("lease") or {}).get("geometry"):
            continue
        if not s["showcase"]:
            n += _sync_real(cur, s)
            continue
        aoi = _aoi_for(s)
        cur.execute("SELECT 1 FROM aois WHERE aoi_id=%s", (aoi,))
        if aoi is None or cur.fetchone() is None:
            continue
        where = f"{s.get('name') or s['id']}"
        cur.execute(
            """INSERT INTO leases (lease_id, aoi_id, state, district, mineral, mineral_class, lease_type, lessee,
                 valid_from, valid_to, area_ha, audit_buffer_m, planted_scenario, simulated, boundary_quality,
                 source, geom)
               SELECT %s,%s,%s,%s,%s,%s,%s,%s,%s,%s, round((ST_Area(g::geography) / 10000)::numeric, 2),
                      500, 'showcase', true, 'showcase', %s, g
               FROM (SELECT ST_Multi(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))) AS g) s
               ON CONFLICT (lease_id) DO UPDATE SET aoi_id=EXCLUDED.aoi_id, state=EXCLUDED.state,
                 district=EXCLUDED.district, mineral=EXCLUDED.mineral, lessee=EXCLUDED.lessee,
                 area_ha=EXCLUDED.area_ha, source=EXCLUDED.source, geom=EXCLUDED.geom""",
            (s["lease_id"], aoi, s.get("state"), SHOWCASE, s.get("mineral") or "unknown",
             "minor" if s.get("kind") == "sand" else "major",
             "river sand block" if s.get("kind") == "sand" else "mining lease",
             f"Demo lease, {where} (SIMULATED)", *SHOWCASE_VALID,
             f"Before/after showcase pack: {s.get('source') or ''}", json.dumps(s["lease"]["geometry"])))
        n += 1
    return n


def loaded_lease(cur, lease_id: str) -> dict[str, Any] | None:
    """The loaded lease for a site's lease id: the same id, else a real lease with a suffix (MH-CHD-DURGAPUR-OSM)."""
    cur.execute("""SELECT lease_id, district FROM leases WHERE lease_id=%s OR lease_id LIKE %s
                   ORDER BY (lease_id=%s) DESC, lease_id LIMIT 1""", (lease_id, f"{lease_id}-%", lease_id))
    return cur.fetchone()


def _sync_real(cur, s: dict[str, Any]) -> int:
    if not s.get("real"):
        return 0                                       # only sites built from real images carry a lease to load
    row = loaded_lease(cur, s["lease_id"])
    if row and row["district"] != SHOWCASE:
        return 0                                       # e.g. a Chandrapur OSM lease loaded from osm_mines
    aoi = _aoi_for(s)
    cur.execute("SELECT 1 FROM aois WHERE aoi_id=%s", (aoi,))
    if aoi is None or cur.fetchone() is None:
        return 0
    lease = s["lease"]
    cur.execute(
        """INSERT INTO leases (lease_id, aoi_id, state, district, mineral, mineral_class, lease_type, lessee,
             valid_from, valid_to, area_ha, audit_buffer_m, planted_scenario, simulated, boundary_quality,
             source, geom)
           SELECT %s,%s,%s,%s,%s,'major','mining lease',%s,NULL,NULL,
                  round((ST_Area(g::geography) / 10000)::numeric, 2), 500, 'before_after', false, 'mine_footprint',
                  %s, g
           FROM (SELECT ST_Multi(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))) AS g) s
           ON CONFLICT (lease_id) DO UPDATE SET aoi_id=EXCLUDED.aoi_id, state=EXCLUDED.state, mineral=EXCLUDED.mineral,
             lessee=EXCLUDED.lessee, area_ha=EXCLUDED.area_ha, source=EXCLUDED.source, geom=EXCLUDED.geom""",
        (s["lease_id"], aoi, s.get("state"), SHOWCASE, s.get("mineral") or "unknown",
         lease.get("operator") or "Lessee not published",
         f"OpenStreetMap mine outline, way {lease.get('osm_id')} (mapped extent, not the legal boundary). "
         f"{s.get('source') or ''}", json.dumps(lease["geometry"])))
    return 1


def dug(site: dict[str, Any]) -> tuple[float, float]:
    """Hectares dug in total and outside the lease, from the site's outlines."""
    d = site.get("digging") or []
    return (round(sum(float(x.get("area_ha") or 0) for x in d), 2),
            round(sum(float(x.get("outside_ha") or 0) for x in d), 2))


def site_reason(site: dict[str, Any]) -> dict[str, Any]:
    total, outside = dug(site)
    flags = (["outside_boundary_candidate"] if outside > 0 else []) + (["inside_lease_activity"] if total - outside > 0 else [])
    return {"flags": flags, "outside_change_m2": round(outside * 1e4, 1), "inside_change_m2": round((total - outside) * 1e4, 1),
            "change_job_id": None, "simulated": site["simulated"], "source": "before_after", "site_id": site["id"],
            "vehicles": len(site.get("vehicles") or [])}
