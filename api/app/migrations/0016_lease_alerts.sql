-- Step-by-step flow per lease alert: one alert per lease with something to look at, and whose inbox it is in.
-- Moves between inboxes are logged in audit_log (entity 'lease_alert').
CREATE SEQUENCE IF NOT EXISTS lease_alert_seq;
CREATE TABLE IF NOT EXISTS lease_alerts (
  alert_id      text PRIMARY KEY,
  lease_id      text NOT NULL,
  district      text,
  stage         text NOT NULL DEFAULT 'officer_review'
    CHECK (stage IN ('officer_review', 'field_check', 'awaiting_collector', 'order_issued', 'closed')),
  reason        jsonb NOT NULL DEFAULT '{}'::jsonb,
  steps         jsonb NOT NULL DEFAULT '{}'::jsonb,
  field_request text,
  field_report  jsonb,
  rec_id        uuid,
  case_id       text,
  outcome       text CHECK (outcome IN ('no_issue', 'order_issued')),
  closed_note   text,
  collector_reviewed boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS lease_alerts_one_open ON lease_alerts (lease_id)
  WHERE stage IN ('officer_review', 'field_check', 'awaiting_collector');
CREATE INDEX IF NOT EXISTS lease_alerts_stage_idx ON lease_alerts (stage, district);
