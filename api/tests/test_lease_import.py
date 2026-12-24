import json
import os
import tempfile
import unittest
from pathlib import Path

from api.app import lease_import as li


def _write(folder: Path, name: str, text: str) -> Path:
    p = folder / name
    p.write_text(text, encoding="utf-8")
    return p


META = """lease_id,aoi_id,district,mineral,lessee,valid_from,valid_to,area_ha_stated,boundary_quality,lat_min,lat_max,lon_min,lon_max,source,source_url,note
L-SQ,MH_Nagpur_manganese,Nagpur,manganese ore,Test Ltd,2002-07-01,2022-06-30,{area},surveyed,,,,,test deed,,
L-EXT,MH_Chandrapur_coal,Chandrapur,coal,Test Coal,,,100,published_extent,"20°02'24""N","20°05'08""N","79°15'05""E","79°17'49""E",test summary,,
L-NONE,,,coal,,,,,digitised,,,,,test,,
"""
# ~1 km square near Ramtek, corners in mixed DMS / decimal, deliberately out of file order (seq decides)
CORNERS = """lease_id,part,seq,lat,lon
L-SQ,1,3,21.409,79.2796
L-SQ,1,1,"21°24'00""N","79°16'12""E"
L-SQ,1,2,21.4,79.2796
L-SQ,1,4,"21 24 32.4 N",79°16'12''E
"""


class CoordinateTests(unittest.TestCase):
    def test_decimal_and_dms_forms(self):
        self.assertAlmostEqual(li.parse_coord("19°36'58.96\"N", "lat"), 19.616378, places=6)
        self.assertAlmostEqual(li.parse_coord("80º20'57.12''E", "lon"), 80.349200, places=6)
        self.assertAlmostEqual(li.parse_coord("21 24 15 N", "lat"), 21.404167, places=6)
        self.assertAlmostEqual(li.parse_coord("21.5", "lat"), 21.5)
        self.assertAlmostEqual(li.parse_coord("12°30'S", "lat"), -12.5)

    def test_rejects_bad_values(self):
        for text, axis in (("91", "lat"), ("21°24'15\"E", "lat"), ("79°75'00\"E", "lon"), ("abc", "lon")):
            with self.assertRaises(li.ImportError_, msg=text):
                li.parse_coord(text, axis)

    def test_area_of_one_km_square_is_about_100_ha(self):
        # 0.009° lat ≈ 1000 m; 0.0096° lon at 21.4° ≈ 995 m
        ring = [[79.27, 21.4], [79.2796, 21.4], [79.2796, 21.409], [79.27, 21.409], [79.27, 21.4]]
        self.assertAlmostEqual(li.polygon_area_ha([[ring]]), 99.6, delta=1.0)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_corners_extent_and_missing(self):
        meta = _write(self.dir, "meta.csv", META.format(area="99.6"))
        corners = _write(self.dir, "corners.csv", CORNERS)
        feats, warnings = li.import_files(meta, corners)
        by_id = {f["properties"]["lease_id"]: f for f in feats}
        self.assertEqual(set(by_id), {"L-SQ", "L-EXT"})
        sq = by_id["L-SQ"]
        ring = sq["geometry"]["coordinates"][0][0]
        self.assertEqual(ring[0], ring[-1])
        self.assertEqual(ring[0], [79.27, 21.4])          # seq 1 first, not file order
        self.assertAlmostEqual(sq["properties"]["area_ha_drawn"], 99.6, delta=1.5)
        self.assertIs(sq["properties"]["simulated"], False)
        self.assertEqual(by_id["L-EXT"]["properties"]["boundary_quality"], "published_extent")
        self.assertTrue(any("L-NONE" in w for w in warnings))

    def test_area_mismatch_is_reported(self):
        meta = _write(self.dir, "meta.csv", META.format(area="300"))
        corners = _write(self.dir, "corners.csv", CORNERS)
        _, warnings = li.import_files(meta, corners)
        self.assertTrue(any("L-SQ" in w and "differs" in w for w in warnings))

    def test_extent_needs_published_extent_quality(self):
        meta = _write(self.dir, "meta.csv", META.format(area="99.6").replace(
            "100,published_extent", "100,surveyed"))
        with self.assertRaises(li.ImportError_):
            li.import_files(meta)

    def test_kml_and_geojson(self):
        meta = _write(self.dir, "meta.csv", META.format(area="99.6"))
        kml = _write(self.dir, "a.kml", """<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Placemark><name>L-SQ</name><Polygon><outerBoundaryIs><LinearRing><coordinates>
79.27,21.4,0 79.2796,21.4,0 79.2796,21.409,0 79.27,21.409,0 79.27,21.4,0
</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>""")
        feats, _ = li.import_files(meta, kml=[kml])
        self.assertIn("L-SQ", {f["properties"]["lease_id"] for f in feats})
        gj = _write(self.dir, "b.geojson", json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"lease_id": "L-SQ"}, "geometry": {"type": "Polygon", "coordinates": [
                [[79.27, 21.4], [79.2796, 21.4], [79.2796, 21.409], [79.27, 21.409]]]}}]}))
        feats, _ = li.import_files(meta, geojson=[gj])
        ring = next(f for f in feats if f["properties"]["lease_id"] == "L-SQ")["geometry"]["coordinates"][0][0]
        self.assertEqual(ring[0], ring[-1])
        with self.assertRaises(li.ImportError_):
            li.import_files(meta, kml=[kml], geojson=[gj])     # same lease in two files

    def test_bundled_records_load(self):
        feats, _ = li.bundled_features()
        ids = {f["properties"]["lease_id"] for f in feats}
        self.assertIn("MH-GAD-SURJAGARH-LMEL", ids)
        for f in feats:
            self.assertIn(f["properties"]["boundary_quality"], li.QUALITIES)
            self.assertTrue(f["properties"]["source"])


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL")
                     and os.environ.get("TEST_DATABASE_URL") == os.environ.get("DATABASE_URL"),
                     "set TEST_DATABASE_URL and DATABASE_URL to the same scratch PostGIS database")
class ReferenceLeaseDbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from api.app.db import pool
        from api.app.migrations import apply_migrations
        pool.open()
        apply_migrations()

    def test_sync_and_endpoint(self):
        from api.app import main
        from api.app.db import cursor
        with cursor() as cur:
            n = li.sync_reference_leases(cur)
            self.assertGreaterEqual(n, 2)
            self.assertEqual(li.sync_reference_leases(cur), n)     # idempotent
        fc = main.reference_leases(aoi="MH_Surjagarh_Gadchiroli_iron")
        self.assertEqual([f["properties"]["lease_id"] for f in fc["features"]], ["MH-GAD-SURJAGARH-LMEL"])
        self.assertEqual(fc["features"][0]["properties"]["boundary_quality"], "published_extent")


if __name__ == "__main__":
    unittest.main()
