import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from api.app import main


def _fc(coords):
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [c]},
         "properties": {"osm_id": f"w{i}", "kind": "quarry", "name": f"Mine {i}"}} for i, c in enumerate(coords)]}


class OsmMinesTests(unittest.TestCase):
    def test_latest_snapshot_and_reshaped_flag(self):
        sq = [[79.25, 19.95], [79.26, 19.95], [79.26, 19.96], [79.25, 19.95]]
        big = [[79.25, 19.95], [79.27, 19.95], [79.27, 19.97], [79.25, 19.95]]
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "14_app_data" / "osm_mines" / "MH_Chandrapur_coal"
            d.mkdir(parents=True)
            (d / "osm_mines_2024-01-01.geojson").write_text(json.dumps(_fc([sq, sq])))
            (d / "osm_mines_2025-12-31.geojson").write_text(json.dumps(_fc([big, sq])))
            with mock.patch.object(main, "DATA_DIR", Path(tmp)):
                r = main.osm_mines(district="Chandrapur", aoi=None, date=None)
                self.assertEqual(r["dates"], ["2024-01-01", "2025-12-31"])
                flags = {f["properties"]["osm_id"]: f["properties"]["reshaped_since"] for f in r["features"]}
                self.assertEqual(flags, {"w0": "2024-01-01", "w1": None})
                old = main.osm_mines(district="Chandrapur", aoi=None, date="2024-01-01")
                self.assertTrue(all(f["properties"]["reshaped_since"] is None for f in old["features"]))
                self.assertEqual(main.osm_mines(district="Nagpur", aoi=None, date=None)["features"], [])


if __name__ == "__main__":
    unittest.main()
