-- REAL lease outlines from published documents or a DGM export (app/lease_import.py). Kept apart from the
-- SIMULATED `leases` table, which drives reconciliation and the halt queue; refilled at every API start.
CREATE TABLE IF NOT EXISTS reference_leases (
  lease_id          text PRIMARY KEY,
  aoi_id            text,
  state             text,
  district          text,
  mineral           text NOT NULL,
  lessee            text,
  valid_from        date,
  valid_to          date,
  area_ha_stated    numeric,
  area_ha_drawn     numeric,
  boundary_quality  text NOT NULL CHECK (boundary_quality IN ('surveyed', 'digitised', 'published_extent')),
  source            text NOT NULL,
  source_url        text,
  note              text,
  geom              geometry(MultiPolygon, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS reference_leases_geom_idx ON reference_leases USING gist (geom);
