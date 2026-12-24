"""Before/after evidence sites: showcase leases stay apart from real leases, and file paths stay in the folder."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from api.app import before_after, config


def _sq(x, y, d):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]}


class BeforeAfterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        d = root / "before_after"
        (d / "JH_Jharia_coal").mkdir(parents=True)
        (d / "JH_Jharia_coal" / "before.jpg").write_bytes(b"\xff\xd8\xff")
        (root / "secret.jpg").write_bytes(b"\xff\xd8\xff")
        sites = [
            {"id": "MH_Durgapur_coal_real", "kind": "mine", "bounds": [79.3, 20.0, 79.33, 20.04],
             "before": {"photo": "MH_Durgapur_coal_real/before.jpg", "date": "2024-01-10", "simulated": False},
             "after": {"photo": "MH_Durgapur_coal_real/after.jpg", "date": "2025-12-30", "simulated": False},
             "lease": {"id": "MH-CHD-DURGAPUR", "demo": False, "geometry": _sq(79.3, 20.0, 0.02)},
             "digging": [{"geometry": _sq(79.32, 20.02, 0.002), "area_ha": 8.8, "outside_ha": 8.8}]},
            {"id": "JH_Jharia_coal", "kind": "mine", "district": "Dhanbad", "bounds": [86.35, 23.79, 86.45, 23.86],
             "before": {"photo": "JH_Jharia_coal/before.jpg", "date": "2018-04-15", "simulated": False},
             "after": {"photo": "JH_Jharia_coal/after.jpg", "date": None, "simulated": True},
             "lease": {"id": "JH-DHN-D01", "demo": True, "geometry": _sq(86.4, 23.8, 0.01)},
             "digging": [{"geometry": _sq(86.41, 23.81, 0.001), "area_ha": 1.8, "outside_ha": 1.8},
                         {"geometry": _sq(86.40, 23.80, 0.001), "area_ha": 1.6, "outside_ha": 0.1}],
             "hyper": {"kinds": ["water"], "colours": ["#2e6eaa"],
                       "infrared": {"before": "JH_Jharia_coal/infrared_before.jpg", "after": "../x.jpg"},
                       "ground": {"before": "JH_Jharia_coal/ground_before.png", "after": None}}},
        ]
        (d / "index.json").write_text(json.dumps({"version": 2, "sites": sites}))
        self.patch = mock.patch.object(config, "APP_DATA_DIR", root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_real_and_showcase_leases(self):
        real = before_after.site_for_lease("MH-CHD-DURGAPUR-OSM")
        self.assertEqual(real["id"], "MH_Durgapur_coal_real")
        self.assertFalse(real["showcase"])
        sc = before_after.site_for_lease("JH-DHN-D01-SC")
        self.assertTrue(sc["showcase"])
        self.assertEqual(sc["lease_id"], "JH-DHN-D01-SC")    # never the bare demo id
        self.assertIsNone(before_after.site_for_lease("MH-NGP-OSM-W1"))

    def test_urls_and_paths_stay_inside(self):
        sc = before_after.site_for_lease("JH-DHN-D01-SC")
        self.assertEqual(sc["before"]["url"], "/before-after/files/JH_Jharia_coal/before.jpg")
        self.assertIsNone(sc["hyper"]["infrared"]["after"])  # "../x.jpg" is refused
        self.assertIsNotNone(before_after.file_path("JH_Jharia_coal/before.jpg"))
        self.assertIsNone(before_after.file_path("../secret.jpg"))
        idx = before_after.index()
        idx["sites"][1]["liss"] = {"before": {"photo": "JH_Jharia_coal/liss_before.jpg", "date": "2024-03-05"},
                                   "after": {"photo": "../liss_after.jpg", "date": "2025-12-12"}}
        p = config.APP_DATA_DIR / "before_after" / "index.json"
        p.write_text(json.dumps(idx))
        import os
        os.utime(p, (1e9, 3e9))
        sc = before_after.site_for_lease("JH-DHN-D01-SC")
        self.assertEqual(sc["liss"]["before"]["url"], "/before-after/files/JH_Jharia_coal/liss_before.jpg")
        self.assertIsNone(sc["liss"]["after"]["url"])
        self.assertIsNone(before_after.file_path("JH_Jharia_coal/../../secret.jpg"))

    def test_showcase_reason(self):
        r = before_after.site_reason(before_after.site_for_lease("JH-DHN-D01-SC"))
        self.assertEqual(r["outside_change_m2"], 19000.0)
        self.assertEqual(r["inside_change_m2"], 15000.0)
        self.assertEqual(r["flags"], ["outside_boundary_candidate", "inside_lease_activity"])
        self.assertTrue(r["simulated"])
        self.assertFalse(before_after.site_for_lease("MH-CHD-DURGAPUR-OSM")["simulated"])

    def test_exact_lease_beats_prefix(self):
        idx = before_after.index()
        idx["sites"].append({"id": "MH_Chandrapur_coal", "kind": "mine", "real": True, "bounds": [79.3, 20.0, 79.33, 20.04],
                             "before": {"photo": "MH_Chandrapur_coal/before.jpg", "date": "2018-04-04", "simulated": False},
                             "after": {"photo": "MH_Chandrapur_coal/after.jpg", "date": "2025-05-02", "simulated": False},
                             "lease": {"id": "MH-CHD-DURGAPUR-OSM", "demo": False, "geometry": _sq(79.3, 20.0, 0.02)},
                             "digging": []})
        p = config.APP_DATA_DIR / "before_after" / "index.json"
        p.write_text(json.dumps(idx))
        import os
        os.utime(p, (1e9, 2e9))
        self.assertEqual(before_after.site_for_lease("MH-CHD-DURGAPUR-OSM")["id"], "MH_Chandrapur_coal")
        self.assertEqual(before_after.site_for_lease("MH-CHD-DURGAPUR-X")["id"], "MH_Durgapur_coal_real")


if __name__ == "__main__":
    unittest.main()
