-- REAL leases join the audit (Lease audit, Change review, Measure volume) next to the SIMULATED ones.
-- Public documents often give no lease validity, so the dates become optional; reconciliation, risk and the
-- halt queue still run on SIMULATED leases only, because real leases have no connected dispatch records.
ALTER TABLE leases ALTER COLUMN valid_from DROP NOT NULL;
ALTER TABLE leases ALTER COLUMN valid_to DROP NOT NULL;
ALTER TABLE leases ADD COLUMN IF NOT EXISTS boundary_quality text;
ALTER TABLE leases ADD COLUMN IF NOT EXISTS area_ha_stated numeric;
ALTER TABLE leases ADD COLUMN IF NOT EXISTS source text;
ALTER TABLE leases ADD COLUMN IF NOT EXISTS source_url text;
