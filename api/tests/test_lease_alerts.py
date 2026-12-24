import os
import unittest
from unittest.mock import patch

from api.app import lease_alerts
from api.app.cases import WorkflowError

RISK = {"score": 71.0, "level": "high", "halt_recommended": True, "halt_basis": ["over_quota"],
        "period": {"start": "2024-01", "end": "2025-12"}}


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "needs TEST_DATABASE_URL (PostGIS)")
class LeaseAlertFlowTests(unittest.TestCase):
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
        from api.app.db import rows
        cls.leases = rows("SELECT lease_id, district, simulated FROM leases WHERE simulated ORDER BY lease_id LIMIT 2")

    def setUp(self):
        from api.app.db import cursor
        with cursor() as cur:
            cur.execute("TRUNCATE lease_alerts")
            cur.execute("DELETE FROM halt_recommendations")
        # Cases need records and object storage; those are tested in test_cases. Here only the hand-offs matter.
        stub = patch.object(lease_alerts, "create_case", return_value={"case_id": "CASE-TEST-0001"})
        stub.start()
        self.addCleanup(stub.stop)

    def _audit(self, flagged):
        return {"leases": [{"lease_id": l["lease_id"], "district": l["district"], "simulated": True,
                            "flags": ["outside_boundary_candidate"] if l["lease_id"] in flagged else ["no_change"],
                            "outside_change_m2": 16000.0 if l["lease_id"] in flagged else 0.0,
                            "inside_change_m2": 0.0, "job_id": None} for l in self.leases]}

    def _scan(self, flagged, risk=None):
        quiet = dict(RISK, halt_recommended=False, halt_basis=[])
        with patch.object(lease_alerts, "lease_audit", return_value=self._audit(flagged)), \
             patch.object(lease_alerts, "lease_risk", return_value=risk or quiet):
            return lease_alerts.scan()

    def test_scan_raises_one_open_alert_per_flagged_lease(self):
        a, b = (l["lease_id"] for l in self.leases)
        self.assertEqual([c["lease_id"] for c in self._scan({a})["created"]], [a])
        again = self._scan({a})
        self.assertEqual(again["created"], [])
        self.assertEqual(again["already_open"], [a])
        self.assertEqual([i["lease_id"] for i in lease_alerts.list_alerts("officer_review")], [a])
        self.assertEqual(lease_alerts.list_alerts("field_check"), [])

    def test_full_path_officer_squad_collector(self):
        a = self.leases[0]["lease_id"]
        alert_id = self._scan({a})["created"][0]["alert_id"]
        with patch.object(lease_alerts, "create_case", return_value={"case_id": "CASE-2026-0099"}) as cc:
            lease_alerts.act(alert_id, "save_step", "Officer", "pit edge visible",
                             {"step": "alert", "answer": "real_change"})
            lease_alerts.act(alert_id, "save_step", "Officer", None, {"step": "boundary", "answer": "outline_ok"})
        self.assertEqual(cc.call_count, 1)              # the case opens once, at the first step
        self.assertEqual(lease_alerts.get_alert(alert_id)["case_id"], "CASE-2026-0099")
        with self.assertRaises(WorkflowError):
            lease_alerts.act(alert_id, "submit_field", "Squad", None, {"illegal_activity_seen": True})
        with self.assertRaises(WorkflowError):
            lease_alerts.act(alert_id, "send_to_squad", "Officer", None)
        lease_alerts.act(alert_id, "send_to_squad", "Officer", "Check the north-east pit edge")
        self.assertEqual(lease_alerts.list_alerts("field_check")[0]["alert_id"], alert_id)
        lease_alerts.act(alert_id, "submit_field", "Squad", "Two excavators working",
                         {"digging_seen": True, "machines_present": True, "illegal_activity_seen": True})
        with patch.object(lease_alerts, "lease_risk", return_value=RISK):
            got = lease_alerts.act(alert_id, "recommend_halt", "Officer", "Outside boundary, confirmed")
        self.assertEqual(got["stage"], "awaiting_collector")
        with patch.object(lease_alerts, "decide_halt", return_value={"case_id": "CASE-2026-0099"}) as dh:
            got = lease_alerts.act(alert_id, "approve", "Collector", None)
        self.assertEqual(dh.call_args.args[1], "approve")
        self.assertEqual(dh.call_args.kwargs["case_id"], "CASE-2026-0099")   # order goes on the alert's case
        self.assertEqual((got["stage"], got["case_id"], got["outcome"]), ("order_issued", "CASE-2026-0099", "order_issued"))
        self.assertTrue(got["field_report"]["illegal_activity_seen"])
        self.assertEqual(got["steps"]["alert"]["answer"], "real_change")
        actions = [h["action"] for h in got["history"]]
        self.assertEqual(actions, ["raised", "case_opened", "step_saved", "step_saved", "sent_to_squad",
                                   "field_report_submitted", "halt_recommended", "order_approved"])

    def test_collector_sees_and_can_reopen_closed_alerts(self):
        a = self.leases[0]["lease_id"]
        alert_id = self._scan({a})["created"][0]["alert_id"]
        lease_alerts.act(alert_id, "close", "Officer", "Seasonal crop change only")
        self.assertEqual(lease_alerts.list_alerts("awaiting_collector"), [])
        self.assertEqual(lease_alerts.list_alerts("closed", outcome="no_issue")[0]["alert_id"], alert_id)
        got = lease_alerts.act(alert_id, "reopen", "Collector", "Look again at the east edge")
        self.assertEqual(got["stage"], "officer_review")
        self.assertEqual(got["returned_note"]["note"], "Look again at the east edge")
        self.assertEqual(lease_alerts.list_alerts("officer_review")[0]["returned_note"]["from"], "collector_reopen")

    def test_collector_return_rejects_the_recommendation(self):
        a = self.leases[0]["lease_id"]
        alert_id = self._scan({a})["created"][0]["alert_id"]
        with patch.object(lease_alerts, "lease_risk", return_value=RISK):
            lease_alerts.act(alert_id, "recommend_halt", "Officer", "Over quota")
        with self.assertRaises(WorkflowError):
            lease_alerts.act(alert_id, "return", "Collector", None)
        got = lease_alerts.act(alert_id, "return", "Collector", "Attach the field report first")
        self.assertEqual(got["stage"], "officer_review")
        self.assertEqual(got["returned_note"], {"note": "Attach the field report first", "by": "Collector",
                                                "from": "collector_return"})
        with patch.object(lease_alerts, "lease_risk", return_value=RISK):   # sending it on clears the note
            got = lease_alerts.act(alert_id, "recommend_halt", "Officer", "Field report attached")
        self.assertIsNone(got["returned_note"])
        from api.app.db import one
        self.assertEqual(one("SELECT status FROM halt_recommendations WHERE lease_id=%s", (a,))["status"], "rejected")

    def test_start_opens_the_case_once(self):
        a = self.leases[0]["lease_id"]
        alert_id = self._scan({a})["created"][0]["alert_id"]
        with patch.object(lease_alerts, "create_case", return_value={"case_id": "CASE-2026-0042"}) as cc:
            lease_alerts.act(alert_id, "start", "Officer")
            got = lease_alerts.act(alert_id, "start", "Officer")
        self.assertEqual((cc.call_count, got["case_id"], got["stage"]), (1, "CASE-2026-0042", "officer_review"))

    def test_step_saves_even_when_the_case_cannot_open(self):
        a = self.leases[0]["lease_id"]
        alert_id = self._scan({a})["created"][0]["alert_id"]
        with patch.object(lease_alerts, "create_case", side_effect=ValueError("no records")):
            got = lease_alerts.act(alert_id, "save_step", "Officer", None, {"step": "alert", "answer": "seasonal"})
        self.assertIsNone(got["case_id"])
        self.assertEqual(got["steps"]["alert"]["answer"], "seasonal")

    def test_summary_counts_open_alerts(self):
        a = self.leases[0]["lease_id"]
        self._scan({a})
        with patch.object(lease_alerts, "verify_lease", return_value={
                "royalty": {"royalty_at_risk_inr": 1000.0, "royalty_at_risk_unc_inr_1sigma": 30.0}}):
            s = lease_alerts.summary()
        self.assertEqual(s["open_alerts"], 1)
        self.assertEqual(s["by_stage"], {"officer_review": 1})
        self.assertGreaterEqual(s["royalty_at_risk_inr"], 1000)
        self.assertEqual(s["halts_approved_this_month"], 0)

    def test_field_photos_are_hashed_and_listed_on_the_report(self):
        a = self.leases[0]["lease_id"]
        alert_id = self._scan({a})["created"][0]["alert_id"]
        jpeg = b"\xff\xd8\xff\xe0" + b"x" * 100
        with self.assertRaises(WorkflowError):          # not with the squad yet
            lease_alerts.add_photo(alert_id, jpeg, "pit.jpg", "Squad", 19.9, 79.3)
        lease_alerts.act(alert_id, "send_to_squad", "Officer", "Photograph the east pit edge")
        with self.assertRaises(WorkflowError):
            lease_alerts.add_photo(alert_id, b"GIF89a....", "x.gif", "Squad", None, None)
        stored = {}
        with patch.object(lease_alerts, "put_derived_object",
                          side_effect=lambda k, data, t: stored.setdefault(k, data) and __import__("hashlib").sha256(data).hexdigest()):
            photo = lease_alerts.add_photo(alert_id, jpeg, "pit.jpg", "Squad", 19.9, 79.3)
        self.assertEqual(photo["media_type"], "image/jpeg")
        self.assertNotIn("object_key", photo)
        self.assertEqual(len(photo["sha256"]), 64)
        got = lease_alerts.act(alert_id, "submit_field", "Squad", "Fresh cut seen",
                               {"digging_seen": True, "illegal_activity_seen": True})
        self.assertEqual(got["field_report"]["photos"], [photo["photo_id"]])
        self.assertEqual(got["field_photos"][0]["lat"], 19.9)
        self.assertNotIn("object_key", got["field_photos"][0])


if __name__ == "__main__":
    unittest.main()
