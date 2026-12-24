import os
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from api.app import notice
from api.app.connectors import MockStateSystems
from api.app.leases import lease_features
from api.app.reconcile import reconcile
from api.app.risk import HALT_OUTSIDE_M2, score

LEASES = {f["properties"]["lease_id"]: f["properties"] for f in lease_features()}
SYSTEMS = MockStateSystems(override_dir=Path("/nonexistent"))


def recon(lease_id, outside_m2=None):
    row = None
    if outside_m2 is not None:
        row = {"job_id": uuid4(), "before_date": "2024-01-08", "after_date": "2025-12-28",
               "inside_change_m2": 5000.0, "outside_change_m2": outside_m2, "buffer_m": 500,
               "flags": ["outside_boundary_candidate"] if outside_m2 >= 10000 else []}
    return reconcile(LEASES[lease_id], "2024-01", "2025-12", SYSTEMS, row)


class RiskTests(unittest.TestCase):
    def test_points_add_up_and_every_factor_explains_itself(self):
        r = score(recon("MH-GAD-ML-201"))
        self.assertEqual(r["score"], round(min(100, sum(f["points"] for f in r["factors"])), 1))
        for f in r["factors"]:
            self.assertTrue(f["detail"])
            self.assertLessEqual(f["points"], f["weight"])
        self.assertEqual(r["factors"][0]["factor"], "under_declaration")

    def test_compliant_lease_is_low_and_no_halt(self):
        for lid in ("MH-GAD-ML-203", "MH-NGP-ML-302"):
            r = score(recon(lid))
            self.assertEqual(r["level"], "low", lid)
            self.assertFalse(r["halt_recommended"])

    def test_over_quota_recommends_halt(self):
        r = score(recon("MH-CHD-ML-102"))
        self.assertEqual(r["quota_state"], "over")
        self.assertEqual(r["halt_basis"], ["over_quota"])

    def test_outside_change_recommends_halt_only_above_threshold(self):
        self.assertEqual(score(recon("MH-CHD-ML-101", HALT_OUTSIDE_M2 + 1))["halt_basis"],
                         ["outside_boundary_change"])
        self.assertFalse(score(recon("MH-CHD-ML-101", HALT_OUTSIDE_M2 - 1))["halt_recommended"])

    def test_expired_lease_with_removal_recommends_halt(self):
        self.assertIn("activity_after_expiry", score(recon("MH-CHD-ML-103"))["halt_basis"])

    def test_one_full_serious_violation_is_high(self):
        for lid in ("MH-CHD-ML-102", "MH-GAD-ML-201", "MH-GAD-ML-202", "MH-CHD-ML-103"):
            self.assertEqual(score(recon(lid))["level"], "high", lid)

    def test_ranking_puts_planted_cases_above_compliant(self):
        scores = {lid: score(recon(lid))["score"] for lid in LEASES}
        for lid in ("MH-CHD-ML-102", "MH-GAD-ML-201", "MH-NGP-ML-303"):
            self.assertGreater(scores[lid], scores["MH-GAD-ML-203"], lid)


class NoticeTests(unittest.TestCase):
    def setUp(self):
        r = recon("MH-CHD-ML-101", 160000)
        self.facts = notice.propose_facts(r, score(r))
        for i, f in enumerate(self.facts, start=1):
            f["fact_id"] = f.get("fact_id") or f"F{i:02d}"
        self.case = {"case_id": "CASE-2026-0001", "manifest_sha256": "a" * 64, "lease": r["lease"]}

    def test_facts_cite_sources_in_both_languages(self):
        kinds = {f["kind"] for f in self.facts}
        self.assertIn("outside_boundary_change", kinds)
        for f in self.facts:
            self.assertTrue(f["statement_en"] and f["statement_mr"], f["kind"])
            self.assertTrue(f["sources"], f["kind"])

    def test_draft_uses_only_given_facts(self):
        chosen = [f for f in self.facts if f["kind"] in ("lease_identity", "outside_boundary_change")]
        left_out = [f for f in self.facts if f not in chosen]
        for lang, key in (("en", "statement_en"), ("mr", "statement_mr")):
            text = notice.render("show_cause_notice", lang, self.case, chosen, "Officer A", "2026-12-21")
            self.assertIn("a" * 64, text)
            for f in chosen:
                self.assertIn(f[key], text)
            for f in left_out:
                self.assertNotIn(f[key], text)
        self.assertIn("खाणपट्टा", notice.render("halt_order", "mr", self.case, chosen, "Officer A", "2026-12-21"))

    def test_identity_alone_cannot_be_drafted(self):
        ident = [f for f in self.facts if f["kind"] == "lease_identity"]
        with self.assertRaises(ValueError):
            notice.render("show_cause_notice", "en", self.case, ident, "Officer A", "2026-12-21")


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL")
                     and os.environ.get("TEST_DATABASE_URL") == os.environ.get("DATABASE_URL"),
                     "set TEST_DATABASE_URL and DATABASE_URL to the same scratch PostGIS database")
class CaseFlowPostgisTests(unittest.TestCase):
    """Halt queue -> officer decision -> case + manifest -> facts -> EN/MR drafts -> approval, on real PostGIS."""

    @classmethod
    def setUpClass(cls):
        import psycopg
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
        from api.app.db import cursor
        with cursor() as cur:
            cur.execute("TRUNCATE audit_log, halt_recommendations, case_facts, case_documents, enforcement_cases")

    def setUp(self):
        import hashlib
        self.store = {}

        def put(key, payload, content_type):
            self.store[key] = payload
            return hashlib.sha256(payload).hexdigest()

        class Body:
            def __init__(self, data): self.data = data
            def read(self): return self.data
            def close(self): pass
            def release_conn(self): pass

        from api.app import cases
        self.cases = cases
        p1 = patch.object(cases, "put_derived_object", side_effect=put)
        p2 = patch.object(cases, "get_object", side_effect=lambda key: Body(self.store[key]))
        p1.start(); p2.start()
        self.addCleanup(p1.stop); self.addCleanup(p2.stop)

    def test_terrain_volume_fact_is_proposed_with_hashed_evidence(self):
        import hashlib
        cases = self.cases
        case = cases.create_case("MH-CHD-ML-101", "DMO Chandrapur")
        zone = {"cells": 10, "cut_m3": 204050.0, "cut_unc_m3": 12184.0, "fill_m3": 0.0, "fill_unc_m3": 0.0,
                "cut_area_m2": 35815.0, "fill_area_m2": 0.0, "max_cut_m": 9.0}
        volume = {"volume_version": "lease.volume/1", "lease_id": "MH-CHD-ML-101", "aoi_id": "MH_Chandrapur_coal",
                  "ring_m": 500, "min_change_m": 4.3, "bias_m": -0.3, "sigma_m": 2.1,
                  "before": {"name": "a.tif", "label": "NASADEM (SRTM)", "period": "2000"},
                  "after": {"name": "b.tif", "label": "Copernicus DEM GLO-30", "period": "2011-2015"},
                  "zones": {"lease": zone, "ring": dict(zone, cut_m3=509488.0)}, "vintage_note": "old",
                  "sources": ["dem:x/a.tif", "dem:x/b.tif"], "terrain": {"grid": "large, not stored"}}
        with self.assertRaises(cases.WorkflowError):
            cases.add_terrain_fact(case["case_id"], "DMO Chandrapur", dict(volume, lease_id="MH-CHD-ML-102"))
        out = cases.add_terrain_fact(case["case_id"], "DMO Chandrapur", volume)
        fact = next(f for f in out["facts"] if f["kind"] == "terrain_volume")
        self.assertEqual(fact["status"], "proposed")
        self.assertEqual(fact["fact_id"], f"F{len(case['facts']) + 1:02d}")
        self.assertIn("204 thousand m³ ± 12 thousand m³", fact["statement_en"])
        self.assertIn("हजार घनमीटर", fact["statement_mr"])
        raw = self.store[fact["data"]["evidence_key"]]
        self.assertEqual(hashlib.sha256(raw).hexdigest(), fact["data"]["evidence_sha256"])
        self.assertNotIn(b"large, not stored", raw)
        actions = [e["action"] for e in cases.audit_trail(case["case_id"])]
        self.assertIn("fact_added", actions)

    def test_survey_dems_volume_fact_and_delete_guard(self):
        import io
        import numpy as np
        from fastapi import HTTPException
        from rasterio.io import MemoryFile
        from rasterio.transform import from_bounds
        from api.app import assets, lease_volume, main, storage
        lease, ring = lease_volume.lease_with_ring("MH-CHD-ML-101")
        xs = [c[0] for r in ring["coordinates"] for c in r] if ring["type"] == "Polygon" else \
             [c[0] for p in ring["coordinates"] for r in p for c in r]
        ys = [c[1] for r in ring["coordinates"] for c in r] if ring["type"] == "Polygon" else \
             [c[1] for p in ring["coordinates"] for r in p for c in r]
        w, e, s_, n = min(xs) - 0.01, max(xs) + 0.01, min(ys) - 0.01, max(ys) + 0.01
        lc = lease_volume._rings(lease["geometry"])[0]
        cx, cy = sum(c[0] for c in lc) / len(lc), sum(c[1] for c in lc) / len(lc)
        size = 200

        def tif(pit: float) -> bytes:
            arr = np.full((size, size), 200.0, dtype="float32")
            col = int((cx - w) / (e - w) * size); row = int((n - cy) / (n - s_) * size)
            arr[row - 5:row + 5, col - 5:col + 5] -= pit
            with MemoryFile() as mf:
                with mf.open(driver="GTiff", width=size, height=size, count=1, dtype="float32", crs="EPSG:4326",
                             transform=from_bounds(w, s_, e, n, size, size), nodata=-9999) as ds:
                    ds.write(arr, 1)
                return mf.read()

        objects = {}

        def put_asset(stream, filename, content_type, max_bytes):
            from uuid import uuid4
            aid = uuid4(); key = f"raw/{aid}/{filename}"; data = stream.read(); objects[key] = data
            return {"asset_id": aid, "object_key": key, "filename": filename, "media_type": "image/tiff",
                    "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

        class Body:
            def __init__(self, d): self.d = d
            def read(self): return self.d
            def close(self): pass
            def release_conn(self): pass

        import hashlib
        with patch.object(assets, "put_asset", side_effect=put_asset), \
             patch.object(assets, "remove_object", side_effect=lambda k: objects.pop(k, None)), \
             patch.object(storage, "get_object", side_effect=lambda k: Body(objects[k])), \
             patch.object(storage, "put_private_json", side_effect=lambda k, p: objects.__setitem__(k, p)), \
             patch.object(storage, "remove_object", side_effect=lambda k: objects.pop(k, None)), \
             patch.object(lease_volume, "DEM_DIR", Path("/nonexistent")):
            names = []
            for d, pit in (("2024-03-01", 0.0), ("2025-03-01", 8.0)):
                data = tif(pit)
                raster = lease_volume.check_survey_dem(lease, data)
                out = assets.store_lease_dem(io.BytesIO(data), f"survey_{d}.tif", "MH-CHD-ML-101", "MH_Chandrapur_coal",
                                             d, "Surveyor", raster)
                names.append(f"survey:{out['asset_id']}")
            dems = lease_volume.available_dems(lease)
            self.assertEqual([x["name"] for x in dems], names)
            self.assertEqual(dems[0]["source"], "survey")
            vol = lease_volume.lease_volume(lease, ring, names[0], names[1])
            self.assertGreater(vol["zones"]["lease"]["cut_m3"], 0)
            self.assertTrue(vol["sources"][0].startswith("survey-dem:"))
            case = self.cases.create_case("MH-CHD-ML-101", "DMO Chandrapur")
            self.cases.add_terrain_fact(case["case_id"], "DMO Chandrapur", vol)
            payload, sha = self.cases.fact_evidence(case["case_id"], self.cases.get_case(case["case_id"])["facts"][-1]["fact_id"])
            self.assertEqual(hashlib.sha256(payload).hexdigest(), sha)
            with self.assertRaises(HTTPException) as ctx:
                main.delete_survey_dem("MH-CHD-ML-101", names[1].split(":", 1)[1])
            self.assertEqual(ctx.exception.status_code, 409)
            spare = assets.store_lease_dem(io.BytesIO(tif(0)), "spare.tif", "MH-CHD-ML-101", "MH_Chandrapur_coal",
                                           "2025-06-01", "Surveyor", {"crs": "EPSG:4326"})
            self.assertEqual(main.delete_survey_dem("MH-CHD-ML-101", spare["asset_id"])["deleted"], spare["asset_id"])
            self.assertNotIn(f"survey:{spare['asset_id']}", [x["name"] for x in lease_volume.available_dems(lease)])

            # Saved results: measured once, reused, replaced by a forced re-measure, dropped with the DEM.
            body = main.LeaseVolumeBody(before=names[0], after=names[1], officer="DMO Chandrapur")
            with patch.object(lease_volume, "lease_volume", wraps=lease_volume.lease_volume) as calc:
                first = main.lease_volume_run("MH-CHD-ML-101", body)
                again = main.lease_volume_run("MH-CHD-ML-101", body)
                self.assertEqual(calc.call_count, 1)
                self.assertEqual(again["saved"]["run_id"], first["saved"]["run_id"])
                self.assertEqual(again["zones"], first["zones"])
                self.assertEqual(again["saved"]["measured_by"], "DMO Chandrapur")
                cached = main.lease_volume_job("MH-CHD-ML-101", body)
                self.assertEqual(cached.status_code, 200)
                forced = main.lease_volume_run("MH-CHD-ML-101", body.model_copy(update={"force": True}))
                self.assertEqual(calc.call_count, 2)
            runs = main.lease_volume_runs("MH-CHD-ML-101")["runs"]
            self.assertEqual([r["run_id"] for r in runs], [forced["saved"]["run_id"]])
            self.assertEqual(main.lease_volume_saved("MH-CHD-ML-101", runs[0]["run_id"])["zones"], first["zones"])
            self.assertEqual(lease_volume.forget_runs_using("MH-CHD-ML-101", names[0]), 1)
            self.assertEqual(main.lease_volume_runs("MH-CHD-ML-101")["runs"], [])

    def test_full_flow(self):
        import hashlib
        import json
        cases = self.cases
        scan = cases.scan_halts()
        raised = {c["lease_id"] for c in scan["created"]}
        self.assertIn("MH-CHD-ML-102", raised)
        self.assertNotIn("MH-GAD-ML-203", raised)
        self.assertEqual(set(cases.scan_halts()["already_pending"]), raised)   # no duplicates

        rec = next(r for r in cases.list_halts("pending") if r["lease_id"] == "MH-CHD-ML-102")
        with self.assertRaises(cases.WorkflowError):
            cases.decide_halt(rec["rec_id"], "approve", "DMO Chandrapur", "  ")          # reason required
        out = cases.decide_halt(rec["rec_id"], "approve", "DMO Chandrapur", "Quota exceeded per I3MS")
        with self.assertRaises(cases.WorkflowError):
            cases.decide_halt(rec["rec_id"], "reject", "Someone", "late")                 # already decided

        case = cases.get_case(out["case_id"])
        self.assertEqual(case["status"], "notice_drafted")
        manifest = cases.get_manifest(case["case_id"])
        raw = self.store[f"cases/{case['case_id']}/manifest.json"]
        self.assertEqual(hashlib.sha256(raw).hexdigest(), case["manifest_sha256"])
        self.assertEqual(manifest["origin"]["rec_id"], str(rec["rec_id"]))
        self.assertIn("risk", manifest["tool_versions"])
        approved = {f["kind"] for f in case["facts"] if f["status"] == "approved"}
        self.assertEqual(approved, {"lease_identity", "over_quota"})
        order = [d for d in case["documents"] if d["kind"] == "halt_order"]
        self.assertEqual({d["lang"] for d in order}, {"en", "mr"})

        # The Collector may reword a draft: the new wording is a new hashed draft, the old one is kept superseded.
        en_order = next(d for d in order if d["lang"] == "en")
        edited = cases.edit_document(case["case_id"], en_order["doc_id"], "Collector", "Reworded order text.")
        docs = {d["doc_id"]: d for d in edited["documents"]}
        self.assertEqual(docs[en_order["doc_id"]]["status"], "superseded")
        new = next(d for d in edited["documents"] if d["kind"] == "halt_order" and d["lang"] == "en"
                   and d["status"] == "draft")
        self.assertEqual(cases.document_text(case["case_id"], new["doc_id"])[0], "Reworded order text.\n")
        with self.assertRaises(cases.WorkflowError):
            cases.edit_document(case["case_id"], en_order["doc_id"], "Collector", "again")   # superseded
        with self.assertRaises(cases.WorkflowError):
            cases.edit_document(case["case_id"], new["doc_id"], "Collector", "   ")

        # Show-cause notice: only approved facts appear; a fact the officer rejects never does.
        royalty = next((f for f in case["facts"] if f["kind"] == "royalty_at_risk"), None)
        other = [f["fact_id"] for f in case["facts"] if f["status"] == "proposed" and f is not royalty]
        cases.review_facts(case["case_id"], "DMO Chandrapur", approve=other,
                           reject=[royalty["fact_id"]] if royalty else [])
        docs = cases.draft_documents(case["case_id"], "DMO Chandrapur", "show_cause_notice")
        en = next(d for d in docs if d["lang"] == "en")
        text, _ = cases.document_text(case["case_id"], en["doc_id"])
        if royalty:
            self.assertNotIn(royalty["statement_en"], text)
        redraft = cases.draft_documents(case["case_id"], "DMO Chandrapur", "show_cause_notice")
        with self.assertRaises(cases.WorkflowError):
            cases.approve_document(case["case_id"], en["doc_id"], "DMO Chandrapur")   # superseded
        final = cases.approve_document(case["case_id"], redraft[0]["doc_id"], "DMO Chandrapur")
        self.assertEqual(final["status"], "notice_approved")

        actions = [a["action"] for a in cases.audit_trail(case["case_id"])]
        self.assertEqual(actions[0], "opened")
        self.assertIn("facts_reviewed", actions)
        self.assertIn("show_cause_notice_approved", actions)
        self.assertEqual([a["action"] for a in cases.audit_trail(rec["rec_id"])], ["raised", "approved"])
        json.dumps(final, default=str)

    def test_reject_needs_no_case(self):
        cases = self.cases
        cases.scan_halts()
        rec = cases.list_halts("pending")[0]
        out = cases.decide_halt(rec["rec_id"], "reject", "DMO", "Pit expansion is inside an approved extension")
        self.assertEqual(out["status"], "rejected")
        self.assertNotIn("case_id", out)

    def test_routes_map_errors(self):
        from fastapi import HTTPException
        from api.app import main

        def status(fn, *a):
            try:
                fn(*a)
            except HTTPException as exc:
                return exc.status_code
            return 200

        self.assertEqual(status(main.case_detail, "CASE-0000-9999"), 404)
        self.assertEqual(status(main.case_create, main.CaseCreate(lease_id="NOPE", officer="x")), 404)
        self.assertEqual(status(main.case_create, main.CaseCreate(lease_id="MH-GAD-ML-201", officer=" ")), 409)
        case = main.case_create(main.CaseCreate(lease_id="MH-GAD-ML-201", officer="DMO Gadchiroli"))
        self.assertEqual(status(main.case_draft, case["case_id"], main.DraftRequest(officer="x")), 409)
        risk = main.risk_ranking(district="Gadchiroli")
        self.assertEqual(risk["leases"][-1]["lease_id"], "MH-GAD-ML-203")   # the compliant lease ranks last

if __name__ == "__main__":
    unittest.main()
