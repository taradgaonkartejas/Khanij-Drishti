"""Picture alerts (mines and river sand) through all three inboxes."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from api.app import cases, lease_alerts, picture_sites
from api.app.cases import WorkflowError

SQUARE = {"type": "Polygon", "coordinates": [[[79, 20], [79.01, 20], [79.01, 20.01], [79, 20]]]}


def place(pid, kind="mine", outside=2.0, vehicles=()):
    return {"id": pid, "kind": kind, "name": pid.title(), "mineral": "coal", "district": "Dhanbad", "state": "Jharkhand",
            "bounds": [79, 20, 79.01, 20.01], "lease": {"id": f"{pid}-D01", "demo": True, "geometry": SQUARE},
            "before": {"photo": "b.jpg", "date": "2018-04-15", "simulated": False},
            "after": {"photo": "a.jpg", "date": None, "simulated": True},
            "digging": [{"geometry": SQUARE, "area_ha": 3.0, "outside_ha": outside}], "vehicles": list(vehicles)}


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "a.jpg").write_bytes(b"after"); (self.folder / "b.jpg").write_bytes(b"before")
        p = patch.object(picture_sites, "FOLDER", self.folder)
        p.start(); self.addCleanup(p.stop)

    def write(self, *found):
        (self.folder / "index.json").write_text(json.dumps({"sites": list(found)}), encoding="utf-8")


class ReasonTests(Folder):
    def test_no_files_means_no_places(self):
        self.assertEqual(picture_sites.sites(), [])

    def test_flags_follow_the_lease_line_and_vehicles(self):
        r = picture_sites._reason(place("x", outside=2.0, vehicles=[{"type": "truck"}]))
        self.assertEqual(r["flags"], ["outside_boundary_candidate", "inside_lease_activity", "vehicles_seen"])
        self.assertEqual((r["outside_change_m2"], r["inside_change_m2"]), (20000, 10000))
        inside = picture_sites._reason(place("x", outside=0.0))
        self.assertEqual((inside["flags"], inside["halt_basis"]), (["inside_lease_activity"], []))


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "needs TEST_DATABASE_URL (PostGIS)")
class FlowTests(Folder):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from api.app import load
        from api.app.db import pool
        from api.app.migrations import apply_migrations
        with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as conn, conn.cursor() as cur:
            cur.execute((Path(load.__file__).parent / "schema.sql").read_text(encoding="utf-8"))
            load.load_aois(cur)
            conn.commit()
        pool.open()
        apply_migrations()

    def setUp(self):
        super().setUp()
        from api.app.db import cursor
        with cursor() as cur:
            cur.execute("TRUNCATE lease_alerts")
        self.stored = {}

        def put(key, data, media):
            import hashlib
            self.stored[key] = data
            return hashlib.sha256(data).hexdigest()
        for mod in (picture_sites, cases):
            p = patch.object(mod, "put_derived_object", side_effect=put)
            p.start(); self.addCleanup(p.stop)

    def raised(self, *found):
        self.write(*found)
        return [c["alert_id"] for c in picture_sites.raise_alerts()["created"]]

    def test_officer_to_squad_to_collector_to_order(self):
        a, = self.raised(place("mine"))
        first = lease_alerts.act(a, "start", "Officer")
        self.assertTrue(first["case_id"])
        lease_alerts.act(a, "save_step", "Officer", data={"step": "spectral", "answer": "looks_dug"})
        lease_alerts.act(a, "send_to_squad", "Officer", "Check the north side")
        lease_alerts.act(a, "submit_field", "Squad", data={"illegal_activity_seen": True})
        self.assertEqual(lease_alerts.act(a, "recommend_halt", "Officer", "Outside")["stage"], "awaiting_collector")
        self.assertEqual(lease_alerts.act(a, "return", "Collector", "Look again")["stage"], "officer_review")
        lease_alerts.act(a, "recommend_halt", "Officer", "Checked again")
        done = lease_alerts.act(a, "approve", "Collector")
        self.assertEqual((done["stage"], done["case_id"]), ("order_issued", first["case_id"]))
        docs = cases.get_case(done["case_id"])["documents"]
        self.assertEqual(sorted(d["lang"] for d in docs), ["en", "mr"])
        order = next(v.decode() for k, v in self.stored.items() if k.endswith("_en.md"))
        self.assertIn("suspects about 2.0 ha", order)
        self.assertIn("DEMO DATA", order)
        self.assertEqual(lease_alerts.summary("Dhanbad")["halts_approved_this_month"], 1)

    def test_a_closed_place_does_not_come_back(self):
        a, = self.raised(place("mine"))
        lease_alerts.act(a, "close", "Officer", "Seasonal")
        self.assertEqual(picture_sites.raise_alerts()["created"], [])
        self.assertEqual(lease_alerts.list_alerts("officer_review"), [])

    def test_inside_only_cannot_be_recommended_for_a_halt(self):
        a, = self.raised(place("mine", outside=0.0))
        with self.assertRaises(WorkflowError):
            lease_alerts.act(a, "recommend_halt", "Officer", "note")

    def test_real_mine_goes_to_the_squad_but_gets_no_order(self):
        s = place("mine")
        s["lease"].update(demo=False, quality="mine_footprint", operator="Some Company")
        a, = self.raised(s)
        row = lease_alerts.act(a, "start", "Officer")
        self.assertEqual((row["simulated"], row["boundary_quality"], row["lessee"], row["case_id"]),
                         (False, "mine_footprint", "Some Company", None))
        with self.assertRaises(WorkflowError):
            lease_alerts.act(a, "recommend_halt", "Officer", "note")
        self.assertEqual(lease_alerts.act(a, "send_to_squad", "Officer", "Check")["stage"], "field_check")
        self.assertFalse(lease_alerts.list_alerts("field_check")[0]["simulated"])

    def test_district_filter_and_listing(self):
        self.write(place("mine"))
        self.assertEqual(picture_sites.raise_alerts("Nagpur")["created"], [])
        picture_sites.raise_alerts("Dhanbad")
        row, = lease_alerts.list_alerts("officer_review", "Dhanbad")
        self.assertEqual((row["lease_id"], row["simulated"], row["lessee"]), ("mine-D01", True, "Demo lease holder"))
