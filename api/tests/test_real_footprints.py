"""Real mine outlines (OpenStreetMap) replace the simulated leases in REAL_LEASE_DISTRICTS."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from api.app import config
from api.app.lease_import import footprint_features, simulated_allowed


def _sq(x, y, d):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]}


class FootprintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        d = root / "osm_mines" / "MH_Chandrapur_coal"
        d.mkdir(parents=True)
        feats = [
            {"type": "Feature", "geometry": _sq(79.30, 20.00, 0.01),
             "properties": {"osm_id": "w1", "kind": "quarry", "name": "Durgapur Coal Mine", "operator": "WCL",
                            "as_of": "2025-12-31"}},
            {"type": "Feature", "geometry": _sq(79.27, 20.05, 0.01),
             "properties": {"osm_id": "w2", "kind": "quarry", "name": "Bhatadi Coal Mine", "operator": None,
                            "as_of": "2025-12-31"}},
            {"type": "Feature", "geometry": _sq(79.31, 20.03, 0.01),
             "properties": {"osm_id": "w3", "kind": "quarry", "name": None, "operator": None, "as_of": "2025-12-31"}},
            {"type": "Feature", "geometry": _sq(79.32, 19.95, 0.0005),        # too small
             "properties": {"osm_id": "w4", "kind": "quarry", "name": None, "operator": None, "as_of": "2025-12-31"}},
            {"type": "Feature", "geometry": _sq(79.31, 19.94, 0.01),          # buildings, not a pit
             "properties": {"osm_id": "w5", "kind": "industrial", "name": "Makhali", "operator": "WCL",
                            "as_of": "2025-12-31"}},
        ]
        (d / "osm_mines_2025-12-31.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
        self.patch = mock.patch.object(config, "APP_DATA_DIR", root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_off_by_default(self):
        with mock.patch.dict(os.environ, {"REAL_LEASE_DISTRICTS": ""}):
            self.assertEqual(footprint_features(), [])
            self.assertTrue(simulated_allowed("Chandrapur"))

    def test_quarries_become_real_leases(self):
        published = [{"properties": {"lease_id": "MH-CHD-BHATADI-WCL", "lessee": "Western Coalfields Limited",
                                     "mineral": "coal", "area_ha_stated": 1423.75, "source": "MPCB"}}]
        with mock.patch.dict(os.environ, {"REAL_LEASE_DISTRICTS": "Chandrapur,Nagpur"}):
            got = {f["properties"]["lease_id"]: f["properties"] for f in footprint_features(published)}
            self.assertFalse(simulated_allowed("chandrapur"))
            self.assertTrue(simulated_allowed("Gadchiroli"))
        self.assertEqual(set(got), {"MH-CHD-DURGAPUR-OSM", "MH-CHD-BHATADI-WCL", "MH-CHD-OSM-W3"})
        self.assertEqual(got["MH-CHD-BHATADI-WCL"]["lessee"], "Western Coalfields Limited")
        self.assertEqual(got["MH-CHD-BHATADI-WCL"]["area_ha_stated"], 1423.75)
        self.assertEqual(got["MH-CHD-OSM-W3"]["lessee"], "Lessee not published")
        for p in got.values():
            self.assertEqual(p["boundary_quality"], "mine_footprint")
            self.assertFalse(p["simulated"])
            self.assertIn("openstreetmap.org/way/", p["source_url"])


if __name__ == "__main__":
    unittest.main()
