import json
import os
import unittest
from datetime import date
from unittest.mock import patch
from uuid import uuid4

from api.app import audit, main
from api.app.leases import lease_features


def row(**kw):
    base = {"job_id": uuid4(), "outside_change_m2": 0, "inside_change_m2": 0,
            "after_date": date(2025, 12, 20), "valid_to": date(2040, 1, 1)}
    return {**base, **kw}


class ClassifyTests(unittest.TestCase):
    def test_no_run_for_aoi(self):
        self.assertEqual(audit.classify(row(job_id=None), 1000), ["no_satellite_pass"])

    def test_outside_and_inside(self):
        self.assertEqual(audit.classify(row(outside_change_m2=5000, inside_change_m2=10), 1000),
                         ["outside_boundary_candidate", "inside_lease_activity"])

    def test_small_outside_is_not_flagged(self):
        self.assertEqual(audit.classify(row(outside_change_m2=500), 1000), ["no_change"])

    def test_activity_after_expiry(self):
        flags = audit.classify(row(inside_change_m2=3000, valid_to=date(2024, 6, 30)), 1000)
        self.assertIn("activity_after_lease_expiry", flags)

    def test_route_passes_filters(self):
        with patch.object(main, "lease_audit", return_value={}) as run:
            main.lease_audit_route(aoi=None, district="Chandrapur", job_id=None, buffer_m=250, min_outside_m2=0,
                                   min_candidate_m2=100)
        run.assert_called_once_with(None, "Chandrapur", None, 250, 0, 100)


def _square(lon, lat, half_deg):
    ring = [[lon - half_deg, lat - half_deg], [lon + half_deg, lat - half_deg], [lon + half_deg, lat + half_deg],
            [lon - half_deg, lat + half_deg], [lon - half_deg, lat - half_deg]]
    return {"type": "Polygon", "coordinates": [ring]}


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL")
                     and os.environ.get("TEST_DATABASE_URL") == os.environ.get("DATABASE_URL"),
                     "set TEST_DATABASE_URL and DATABASE_URL to the same scratch PostGIS database")
class LeaseAuditPostgisTests(unittest.TestCase):
    """Runs against a real, disposable PostGIS database: it recreates the seeded tables there."""

    @classmethod
    def setUpClass(cls):
        import psycopg
        from pathlib import Path
        from api.app import load
        from api.app.db import pool
        from api.app.migrations import apply_migrations
        app_dir = Path(load.__file__).parent
        with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as conn, conn.cursor() as cur:
            cur.execute((app_dir / "schema.sql").read_text(encoding="utf-8"))
            load.load_aois(cur)
            load.load_leases(cur)
            conn.commit()
        pool.open()
        apply_migrations()

    def _run(self, aoi_id, features, after="2025-12-20"):
        job_id = uuid4()
        from api.app.db import cursor
        with cursor() as cur:
            cur.execute("""INSERT INTO processing_jobs (job_id, job_type, status, progress, parameters, access_token_hash)
                           VALUES (%s,'change.detect','complete',100,'{}', %s)""", (job_id, "0" * 64))
        result = {"contract_version": "change.detect/1", "aoi_id": aoi_id,
                  "method": {"name": "s2_dbsi_dndvi", "version": 1},
                  "sources": [{"role": "before", "acquired": "2024-01-05"}, {"role": "after", "acquired": after}],
                  "summary": {"candidate_count": len(features)},
                  "candidates": {"type": "FeatureCollection", "features": [
                      {"type": "Feature", "geometry": g,
                       "properties": {"candidate_id": f"C{i:04d}", "area_m2": 50000, "review_status": "needs_review"}}
                      for i, g in enumerate(features, start=1)]}}
        audit.store_change_run(job_id, result)
        audit.store_change_run(job_id, result)  # idempotent
        return job_id

    def test_outside_candidate_ranks_first_and_inside_is_not_a_violation(self):
        leases = {f["properties"]["lease_id"]: f for f in lease_features()}
        ring = leases["MH-CHD-ML-101"]["geometry"]["coordinates"][0][0]
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        east_edge_outside = _square(max(xs) + 0.0015, sum(ys) / len(ys), 0.001)   # ~200 m box just outside
        inside_102 = leases["MH-CHD-ML-102"]["geometry"]["coordinates"][0][0]
        cx = sum(p[0] for p in inside_102[:4]) / 4
        cy = sum(p[1] for p in inside_102[:4]) / 4
        job_id = self._run("MH_Chandrapur_coal", [east_edge_outside, _square(cx, cy, 0.001)])

        out = audit.lease_audit(aoi="MH_Chandrapur_coal", job_id=job_id)
        first = out["leases"][0]
        self.assertEqual(first["lease_id"], "MH-CHD-ML-101")
        self.assertIn("outside_boundary_candidate", first["flags"])
        self.assertGreater(float(first["outside_change_m2"]), 20000)
        by_id = {r["lease_id"]: r for r in out["leases"]}
        self.assertEqual(by_id["MH-CHD-ML-102"]["flags"], ["inside_lease_activity"])
        self.assertAlmostEqual(float(by_id["MH-CHD-ML-102"]["inside_change_m2"]), 45000, delta=5000)
        self.assertEqual(out["flagged_count"], 1)
        json.dumps(out, default=str)

    def test_change_inside_a_neighbouring_lease_is_not_outside_this_one(self):
        leases = {f["properties"]["lease_id"]: f for f in lease_features()}
        ring = leases["MH-CHD-ML-103"]["geometry"]["coordinates"][0][0]
        x, top = min(p[0] for p in ring) + 0.002, max(p[1] for p in ring)
        job_id = self._run("MH_Chandrapur_coal", [_square(x, top - 0.0015, 0.001)])   # in 103, within 500 m of 101
        by_id = {r["lease_id"]: r for r in audit.lease_audit(aoi="MH_Chandrapur_coal", job_id=job_id)["leases"]}
        self.assertEqual(float(by_id["MH-CHD-ML-101"]["outside_change_m2"]), 0)
        self.assertGreater(float(by_id["MH-CHD-ML-103"]["inside_change_m2"]), 20000)

    def test_derived_asset_is_linked_with_job_token_and_replaced_on_rerun(self):
        from api.app import assets
        from api.app.db import one
        job_id, token = assets.create_job("change.detect", {})
        with patch.object(assets, "put_derived_object", return_value="d" * 64):
            first = assets.store_derived_asset(job_id, "output:change_mask", "change_mask.tif", b"x" * 10,
                                               "image/tiff", {"crs": "EPSG:32644"})
            second = assets.store_derived_asset(job_id, "output:change_mask", "change_mask.tif", b"y" * 12,
                                                "image/tiff", {"crs": "EPSG:32644"})
        self.assertNotEqual(first["asset_id"], second["asset_id"])
        self.assertEqual(one("SELECT count(*) AS n FROM job_assets WHERE job_id=%s", (job_id,))["n"], 1)
        record = assets.get_asset(second["asset_id"], token)  # the job token opens its outputs
        self.assertEqual(record["size_bytes"], 12)
        self.assertEqual(record["object_key"], f"derived/{job_id}/change_mask.tif")
        self.assertEqual(assets.get_job_source_objects(job_id), {})

    def test_aoi_without_run_reports_no_pass(self):
        out = audit.lease_audit(aoi="MH_Nagpur_manganese")
        self.assertEqual({tuple(r["flags"]) for r in out["leases"]}, {("no_satellite_pass",)})


    def test_real_leases_are_audited_but_never_reconciled(self):
        from api.app import cases
        from api.app.reconcile import RecordsUnavailable, verify_lease
        out = audit.lease_audit(aoi="MH_Chandrapur_coal")
        real = [r for r in out["leases"] if not r["simulated"]]
        self.assertEqual([r["lease_id"] for r in real], ["MH-CHD-BHATADI-WCL"])
        self.assertEqual(real[0]["boundary_quality"], "published_extent")
        self.assertIsNone(real[0]["valid_to"])
        self.assertEqual(out["real_leases"], 1)
        with self.assertRaises(RecordsUnavailable):
            verify_lease("MH-CHD-BHATADI-WCL", "2024-01", "2025-12")
        ranked = cases.risk_ranking(aoi="MH_Chandrapur_coal")
        self.assertNotIn("MH-CHD-BHATADI-WCL", [r["lease_id"] for r in ranked])
        self.assertEqual(len(ranked), 3)


if __name__ == "__main__":
    unittest.main()
