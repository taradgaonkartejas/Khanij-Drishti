"""Lease boundary audit (plan section 6.5, flow F2).

For every lease, change candidates from the latest completed `change.detect` run of its AOI (or one
named run) are split into change **inside** the lease and change in the **outside ring** (the band
`buffer_m` wide around the boundary). Inside change is expected mining activity and feeds L2;
outside change (ground inside another lease is left out) is a boundary-violation *candidate* for officer review. Leases are ranked by outside
area, then inside area.
"""
from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from .db import cursor, one, rows

DISCLAIMER = ("Boundary audit from satellite change candidates against SIMULATED lease boundaries. "
              "Outside-boundary change is a candidate for review, not a finding of illegal mining.")


def store_change_run(job_id: UUID, result: dict[str, Any]) -> None:
    """Persist a validated change.detect/1 result so the audit can query it. Idempotent per job."""
    dates = {s["role"]: s.get("acquired") for s in result["sources"]}
    with cursor() as cur:
        cur.execute("DELETE FROM change_runs WHERE job_id=%s", (job_id,))
        cur.execute(
            """INSERT INTO change_runs (job_id, aoi_id, before_date, after_date, method, method_version,
                 contract_version, candidate_count) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (job_id, result["aoi_id"], dates.get("before"), dates.get("after"), result["method"]["name"],
             result["method"]["version"], result["contract_version"], result["summary"]["candidate_count"]))
        for f in result["candidates"]["features"]:
            p = f["properties"]
            cur.execute(
                """INSERT INTO change_candidates (job_id, candidate_id, aoi_id, area_m2, mean_dbsi, mean_dndvi,
                     change_score, confidence, review_status, simulated, geom)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s),4326)))""",
                (job_id, p["candidate_id"], result["aoi_id"], p["area_m2"], p.get("mean_dbsi"),
                 p.get("mean_dndvi"), p.get("change_score"), p.get("confidence"), p["review_status"],
                 bool(p.get("simulated")), json.dumps(f["geometry"])))


AUDIT_SQL = """
WITH runs AS (
  SELECT DISTINCT ON (aoi_id) * FROM change_runs
  WHERE (%(job_id)s::uuid IS NULL OR job_id = %(job_id)s::uuid)
  ORDER BY aoi_id, completed_at DESC
),
zones AS (
  SELECT l.*, r.job_id, r.before_date, r.after_date, r.method, r.method_version,
         coalesce(%(buffer_m)s::integer, l.audit_buffer_m) AS buffer_m,
         ST_Difference(ST_Buffer(l.geom::geography, coalesce(%(buffer_m)s::integer, l.audit_buffer_m))::geometry,
                       (SELECT ST_Union(o.geom) FROM leases o WHERE o.aoi_id = l.aoi_id AND o.simulated = l.simulated)) AS ring
  FROM leases l LEFT JOIN runs r ON r.aoi_id = l.aoi_id
  WHERE (%(aoi)s::text IS NULL OR l.aoi_id = %(aoi)s::text)
    AND (%(district)s::text IS NULL OR l.district = %(district)s::text)
    AND (%(job_id)s::uuid IS NULL OR r.job_id IS NOT NULL)
),
hits AS (
  SELECT z.lease_id, c.candidate_id, c.change_score, c.review_status,
         ST_Area(ST_Intersection(c.geom, z.geom)::geography) AS inside_m2,
         ST_Area(ST_Intersection(c.geom, z.ring)::geography) AS outside_m2,
         ST_AsGeoJSON(ST_Centroid(c.geom), 6)::json AS centroid
  FROM zones z JOIN change_candidates c
    ON c.job_id = z.job_id AND ST_Intersects(c.geom, ST_Union(z.geom, z.ring))
  WHERE c.review_status <> 'rejected' AND c.area_m2 >= %(min_candidate_m2)s
)
SELECT z.lease_id, z.aoi_id, z.district, z.mineral, z.lessee, z.valid_from, z.valid_to,
       z.planted_scenario, z.simulated, z.boundary_quality, z.buffer_m, round((z.area_ha)::numeric, 2) AS lease_area_ha,
       z.job_id, z.before_date, z.after_date, z.method, z.method_version,
       round(coalesce(sum(h.inside_m2), 0)::numeric, 1) AS inside_change_m2,
       round(coalesce(sum(h.outside_m2), 0)::numeric, 1) AS outside_change_m2,
       coalesce(json_agg(json_build_object(
           'candidate_id', h.candidate_id, 'inside_m2', round(h.inside_m2::numeric, 1),
           'outside_m2', round(h.outside_m2::numeric, 1), 'change_score', h.change_score,
           'review_status', h.review_status, 'centroid', h.centroid)
         ORDER BY h.outside_m2 DESC) FILTER (WHERE h.candidate_id IS NOT NULL), '[]'::json) AS candidates
FROM zones z LEFT JOIN hits h ON h.lease_id = z.lease_id
GROUP BY z.lease_id, z.aoi_id, z.district, z.mineral, z.lessee, z.valid_from, z.valid_to, z.planted_scenario,
         z.simulated, z.boundary_quality, z.buffer_m, z.area_ha, z.job_id, z.before_date, z.after_date, z.method, z.method_version
ORDER BY outside_change_m2 DESC, inside_change_m2 DESC, z.lease_id
"""


def classify(row: dict[str, Any], min_outside_m2: float) -> list[str]:
    """Plain flags for the UI; none of them is a legal finding."""
    if row["job_id"] is None:
        return ["no_satellite_pass"]
    flags = []
    if float(row["outside_change_m2"]) >= min_outside_m2:
        flags.append("outside_boundary_candidate")
    if float(row["inside_change_m2"]) > 0:
        flags.append("inside_lease_activity")
        if row["after_date"] and row["valid_to"] and row["after_date"] > row["valid_to"]:
            flags.append("activity_after_lease_expiry")
    return flags or ["no_change"]


DEFAULT_MIN_CANDIDATE_M2 = 5000.0   # ignore small patches (field and crop noise in the baseline)
DEFAULT_MIN_OUTSIDE_M2 = 10000.0    # 1 ha of outside change raises the flag


def lease_audit(aoi: str | None = None, district: str | None = None, job_id: UUID | None = None,
                buffer_m: int | None = None, min_outside_m2: float = DEFAULT_MIN_OUTSIDE_M2,
                min_candidate_m2: float = DEFAULT_MIN_CANDIDATE_M2) -> dict[str, Any]:
    params = {"aoi": aoi, "district": district, "job_id": job_id, "buffer_m": buffer_m,
              "min_candidate_m2": min_candidate_m2}
    leases = rows(AUDIT_SQL, params)
    for rank, row in enumerate(leases, start=1):
        row["rank"] = rank
        row["flags"] = classify(row, min_outside_m2)
    runs = {r["job_id"]: {k: r[k] for k in ("job_id", "aoi_id", "before_date", "after_date", "method",
                                              "method_version")} for r in leases if r["job_id"]}
    return {
        "filters": {"aoi": aoi, "district": district, "job_id": job_id, "buffer_m": buffer_m,
                    "min_outside_m2": min_outside_m2, "min_candidate_m2": min_candidate_m2},
        "runs": list(runs.values()),
        "lease_count": len(leases),
        "flagged_count": sum("outside_boundary_candidate" in r["flags"] for r in leases),
        "leases": leases,
        "simulated_leases": any(r["simulated"] for r in leases),
        "real_leases": sum(not r["simulated"] for r in leases),
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------- review screens (Developer Block A)
def latest_run(aoi_id: str) -> dict | None:
    """Latest change run for an AOI with its overlay bounds, for the before/after review screen."""
    run = one("""SELECT job_id, aoi_id, before_date, after_date, method, method_version, candidate_count, completed_at
                 FROM change_runs WHERE aoi_id=%s ORDER BY completed_at DESC LIMIT 1""", (aoi_id,))
    if not run:
        return None
    ov = one("""SELECT a.metadata FROM job_assets ja JOIN assets a USING (asset_id)
                WHERE ja.job_id=%s AND ja.role='output:change_overlay' AND a.deleted_at IS NULL""", (run["job_id"],))
    meta = (ov or {}).get("metadata") or {}
    run["job_id"] = str(run["job_id"])
    run["overlay"] = ({"url": f"/change-runs/{run['job_id']}/overlay.png", "bounds_wgs84": meta.get("bounds_wgs84")}
                      if ov else None)
    run["review_counts"] = {r["review_status"]: r["n"] for r in rows(
        "SELECT review_status, count(*)::int AS n FROM change_candidates WHERE job_id=%s GROUP BY 1", (run["job_id"],))}
    return run


def overlay_object(job_id: UUID) -> str | None:
    r = one("""SELECT a.object_key FROM job_assets ja JOIN assets a USING (asset_id)
               WHERE ja.job_id=%s AND ja.role='output:change_overlay' AND a.deleted_at IS NULL""", (job_id,))
    return r["object_key"] if r else None


def lease_candidates(lease_id: str, buffer_m: int | None = None,
                     min_candidate_m2: float = DEFAULT_MIN_CANDIDATE_M2) -> dict[str, Any]:
    """Candidates of the latest run that touch the lease or its audit ring, as GeoJSON for the map."""
    sql = """
    WITH z AS (
      SELECT l.lease_id, l.aoi_id, l.geom,
             ST_Difference(ST_Buffer(l.geom::geography, coalesce(%(b)s::integer, l.audit_buffer_m))::geometry,
                       (SELECT ST_Union(o.geom) FROM leases o WHERE o.aoi_id = l.aoi_id AND o.simulated = l.simulated)) AS ring
      FROM leases l WHERE l.lease_id = %(l)s),
    r AS (SELECT job_id FROM change_runs c JOIN z USING (aoi_id) ORDER BY completed_at DESC LIMIT 1)
    SELECT c.job_id, c.candidate_id, c.area_m2, c.change_score, c.mean_dbsi, c.mean_dndvi, c.review_status,
           c.reviewed_by, c.reviewed_at, c.review_note,
           ST_Area(ST_Intersection(c.geom, z.geom)::geography) AS inside_m2,
           ST_Area(ST_Intersection(c.geom, z.ring)::geography) AS outside_m2,
           ST_AsGeoJSON(c.geom, 6)::json AS geometry
    FROM change_candidates c JOIN r USING (job_id) CROSS JOIN z
    WHERE c.area_m2 >= %(min)s AND ST_Intersects(c.geom, ST_Union(z.geom, z.ring))
    ORDER BY ST_Area(ST_Intersection(c.geom, z.ring)::geography) DESC, c.area_m2 DESC"""
    found = rows(sql, {"l": lease_id, "b": buffer_m, "min": min_candidate_m2})
    feats = []
    for r in found:
        geom = r.pop("geometry")
        r["job_id"] = str(r["job_id"])
        for k in ("area_m2", "change_score", "mean_dbsi", "mean_dndvi", "inside_m2", "outside_m2"):
            r[k] = None if r[k] is None else round(float(r[k]), 4 if k.startswith(("mean", "change")) else 1)
        r["location"] = "outside" if r["outside_m2"] > r["inside_m2"] else "inside"
        feats.append({"type": "Feature", "geometry": geom, "properties": r})
    return {"type": "FeatureCollection", "features": feats, "lease_id": lease_id,
            "job_id": feats[0]["properties"]["job_id"] if feats else None}


REVIEW_DECISIONS = {"accept": "accepted", "reject": "rejected", "reset": "needs_review"}


def review_candidate(job_id: UUID, candidate_id: str, officer: str, decision: str, note: str | None) -> dict:
    from psycopg.types.json import Jsonb
    officer = (officer or "").strip()
    if not officer:
        raise ValueError("An officer name is required.")
    if decision not in REVIEW_DECISIONS:
        raise ValueError("decision must be accept, reject or reset.")
    if decision == "reject" and not (note or "").strip():
        raise ValueError("A reason is required to reject a candidate.")
    status = REVIEW_DECISIONS[decision]
    with cursor() as cur:
        cur.execute("""UPDATE change_candidates SET review_status=%s, reviewed_by=%s, reviewed_at=now(), review_note=%s
                       WHERE job_id=%s AND candidate_id=%s RETURNING candidate_id""",
                    (status, officer, note, job_id, candidate_id))
        if not cur.fetchone():
            raise LookupError("candidate not found")
        cur.execute("""INSERT INTO audit_log (actor, entity, entity_id, action, detail)
                       VALUES (%s,'change_candidate',%s,%s,%s)""",
                    (officer, f"{job_id}:{candidate_id}", status, Jsonb({"note": note})))
    return one("""SELECT candidate_id, review_status, reviewed_by, reviewed_at, review_note FROM change_candidates
                  WHERE job_id=%s AND candidate_id=%s""", (job_id, candidate_id))
