-- Guided flow: the Collector's comment when an alert comes back to the officer (returned or reopened).
-- The alert's case is now opened at the officer's first step (case_id column already exists).
ALTER TABLE lease_alerts ADD COLUMN IF NOT EXISTS returned_note jsonb;
