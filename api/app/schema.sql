-- Seeded operations schema (Jensen-vdia Energies); recreated by `python -m app.load`.
-- Persistent asset/job tables are managed by additive SQL migrations under app/migrations/.
CREATE EXTENSION IF NOT EXISTS postgis;

DROP TABLE IF EXISTS cases, layers, block_monthly, mss_triggers, etp, detections, alerts, leases, permits, aois CASCADE;

CREATE TABLE aois (
  aoi_id     text PRIMARY KEY,
  state      text,
  district   text,
  commodity  text,
  geom       geometry(Polygon, 4326) NOT NULL
);

CREATE TABLE permits (
  permit_id              text PRIMARY KEY,
  aoi_id                 text REFERENCES aois,
  state                  text,
  district               text,
  mineral                text,
  permit_type            text,
  lessee                 text,
  permitted_qty_brass    numeric,
  permitted_annual_mt    numeric,
  valid_from             date,
  valid_to               date,
  drone_survey_baseline  date,
  simulated              boolean NOT NULL DEFAULT true,
  geom                   geometry(MultiPolygon, 4326) NOT NULL
);

-- SIMULATED major-mineral mining leases for the DGM Nagpur demo (app/leases.py). Kept apart from
-- `permits` (the original sand ghats and mining-lease sample) so the planted audit cases stay known.
-- Bulk density and royalty rate come from app/minerals.py (placeholders) by mineral.
CREATE TABLE leases (
  lease_id          text PRIMARY KEY,
  aoi_id            text NOT NULL REFERENCES aois,
  state             text,
  district          text,
  mineral           text NOT NULL,
  mineral_class     text NOT NULL DEFAULT 'major',
  lease_type        text NOT NULL DEFAULT 'mining lease',
  lessee            text,
  valid_from        date,              -- NULL only for real leases whose documents give no validity
  valid_to          date,
  area_ha           numeric NOT NULL,
  audit_buffer_m    integer NOT NULL DEFAULT 500,
  approved_annual_quota_t   numeric,   -- approved mining-plan quota (SIMULATED)
  approved_monthly_quota_t  numeric,
  planted_scenario  text,
  simulated         boolean NOT NULL DEFAULT true,
  boundary_quality  text,              -- real leases only: surveyed / digitised / published_extent
  area_ha_stated    numeric,           -- real leases only: area in the source document
  source            text,
  source_url        text,
  geom              geometry(MultiPolygon, 4326) NOT NULL,
  CHECK (valid_to >= valid_from),
  CHECK (ST_IsValid(geom))
);

CREATE TABLE alerts (
  alert_id                   text PRIMARY KEY,
  permit_id                  text,
  aoi_id                     text REFERENCES aois,
  district                   text,
  state                      text,
  mineral                    text,
  measured_volume_m3         numeric,
  measured_unc_m3_1sigma     numeric,
  declared_etp_volume_m3     numeric,
  excess_volume_m3           numeric,
  excess_brass               numeric,
  penalty_estimate_inr       numeric,
  night_detections           integer,
  monsoon_detections         integer,
  outside_permit_detections  integer,
  activity_detected          date,
  notice_issued              date,
  status                     text,
  source                     text NOT NULL DEFAULT 'synthetic',
  simulated                  boolean NOT NULL DEFAULT true,
  geom                       geometry(Point, 4326) NOT NULL
);

CREATE TABLE detections (
  detection_id   serial PRIMARY KEY,
  permit_id      text,
  aoi_id         text,
  cls            text,
  confidence     real,
  sensor         text,
  acq_time       timestamp,
  night          boolean,
  monsoon        boolean,
  inside_permit  boolean,
  source         text NOT NULL DEFAULT 'synthetic',
  simulated      boolean NOT NULL DEFAULT true,
  geom           geometry(Point, 4326) NOT NULL
);

CREATE TABLE etp (
  etp_no               text PRIMARY KEY,
  permit_id            text,
  district             text,
  vehicle_reg          text,
  vehicle_type         text,
  qty_brass            numeric,
  issue_ts             timestamp,
  destination          text,
  gps_trace_available  boolean,
  cumulative_brass     numeric,
  flag_night           boolean,
  flag_over_permit     boolean,
  flag_rapid_repeat    boolean
);

CREATE TABLE mss_triggers (
  trigger_id          text PRIMARY KEY,
  state               text,
  generated           date,
  volume_estimate_m3  numeric,
  inspected           boolean,
  outcome             text,
  days_to_inspection  numeric,
  geom                geometry(Point, 4326) NOT NULL
);

CREATE TABLE block_monthly (
  district       text,
  permit_id      text,
  month          text,
  trips          integer,
  brass          numeric,
  night_trips    integer,
  rapid_repeats  integer,
  PRIMARY KEY (permit_id, month)
);

-- Every image the app can show. overlay=true means the PNG is a bare raster that can be
-- draped on the map at `bounds`; overlay=false means a chart/figure for side panels only.
CREATE TABLE layers (
  layer_id       text PRIMARY KEY,
  aoi_id         text,
  kind           text,
  acq_date       date,
  cloud_pct      real,
  title          text,
  path           text NOT NULL,
  overlay        boolean NOT NULL,
  bounds         double precision[],
  bounds_approx  boolean NOT NULL DEFAULT false,
  simulated      boolean NOT NULL DEFAULT false
);

-- Filled from Day 2 by the rules engine / case-file endpoint.
CREATE TABLE cases (
  case_id     text PRIMARY KEY,
  alert_id    text REFERENCES alerts,
  status      text NOT NULL DEFAULT 'open',
  created_at  timestamptz NOT NULL DEFAULT now(),
  data        jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX ON permits USING gist (geom);
CREATE INDEX ON leases USING gist (geom);
CREATE INDEX ON leases (aoi_id);
CREATE INDEX ON alerts USING gist (geom);
CREATE INDEX ON detections USING gist (geom);
CREATE INDEX ON detections (permit_id);
CREATE INDEX ON etp (permit_id);
CREATE INDEX ON layers (aoi_id);
