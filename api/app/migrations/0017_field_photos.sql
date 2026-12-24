-- Flying squad photos for a lease alert: kept privately in MinIO, listed here with their SHA-256 and GPS position.
ALTER TABLE lease_alerts ADD COLUMN IF NOT EXISTS field_photos jsonb NOT NULL DEFAULT '[]'::jsonb;
