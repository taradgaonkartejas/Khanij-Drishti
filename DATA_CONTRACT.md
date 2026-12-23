# KhanijDrishti data contract (v1.0, CP0)

**Author:** Jensen-vdia Energies · **Owner:** Senior Developer · **Agreed:** Day 1, 11:00

This is the one agreement that lets the three of us work in parallel. The AI Engineer writes files, the backend loads them, and the web app reads only the API. If you need to change a field, tell the Senior Developer first.

## 1. Where files go

The AI Engineer writes every output into `14_app_data/` on the share (`Z:\Data for hackathon\14_app_data`):

```
14_app_data/
  alerts/       <anything>.geojson     alert points (section 2)
  detections/   <anything>.geojson     machine / boat points (section 3)
  rasters/<aoi_id>/<name>.png          map overlay image (section 4)
  rasters/<aoi_id>/<name>.bounds.json  where that PNG sits on the map
  rasters/<aoi_id>/<name>.tif          optional COG source (not served)
  metrics/      <model>.csv            accuracy figures (section 5)
```

Then run `scripts/sync_data` and `scripts/reset_demo`. AI files **override** the synthetic ones:
- an AI alert with the same `alert_id` replaces the synthetic alert; new ids are added;
- AI detections for an AOI replace the synthetic detections for that AOI.

All coordinates are **EPSG:4326** (lon, lat). Dates are `YYYY-MM-DD`, times `YYYY-MM-DDTHH:MM` in IST.

## 2. Alerts (GeoJSON, Point)

Same fields as `11_synthetic_records/alerts_verified.geojson`.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `alert_id` | text | yes | `ALRT-0001` style, unique |
| `permit_id` | text | yes* | nearest / overlapping permit (`null` if none) |
| `aoi` | text | yes | one of the 11 AOI ids |
| `district`, `state` | text | yes | |
| `mineral` | text | yes | `sand`, `coal`, `iron ore` … |
| `measured_volume_m3` | number | yes | volume removed (M5) |
| `measured_unc_m3_1sigma` | number | yes | 1-sigma uncertainty |
| `declared_etp_volume_m3` | number | yes | sum of e-TP volume for the permit and period |
| `excess_volume_m3` | number | yes | measured minus declared (never negative) |
| `excess_brass` | number | no | excess in brass (1 brass = 2.83 m³) |
| `penalty_estimate_inr` | number | no | filled by the rules engine if missing |
| `night_detections` | int | yes | detections 18:00–06:00 |
| `monsoon_detections` | int | yes | detections 10 Jun–30 Sep |
| `outside_permit_detections` | int | yes | detections outside the permit polygon |
| `activity_detected` | date | yes | first date activity seen |
| `notice_issued` | date | no | set by the app |
| `status` | text | yes | `under review` · `verified - field inspection pending` · `verified - notice issued` |

## 3. Detections (GeoJSON, Point)

Same fields as `11_synthetic_records/object_detections_sar_pan.geojson`.

| Field | Type | Meaning |
|---|---|---|
| `permit_id` | text / null | permit the point falls in or near |
| `aoi` | text | AOI id |
| `cls` | text | `jcb_backhoe`, `excavator`, `dump_truck`, `tipper`, `suction_dredger`, `boat` … |
| `confidence` | 0–1 | model score |
| `sensor` | text | e.g. `Sentinel-1 IW`, `PAN 0.5 m (simulated)` |
| `acq_time` | datetime | acquisition time |
| `night`, `monsoon`, `inside_permit` | bool | flags as in section 2 |

## 4. Raster overlays (PNG + bounds.json)

A PNG must be the **bare image** (no title, axes or colour bar), north-up, so it can be draped on the map. Transparent pixels for "no data". Charts and figures for side panels go in `metrics/` or stay in `09_derived_products/`.

`<name>.bounds.json`:
```json
{
  "aoi": "MH_Wainganga_Bhandara_sand",
  "kind": "m3_riverbed_score",
  "title": "Riverbed sand disturbance (M3)",
  "date": "2025-12-13",
  "bounds": [79.59, 21.11, 79.71, 21.23],
  "crs": "EPSG:4326",
  "simulated": false,
  "legend": {"min": 0, "max": 1, "unit": "score", "colormap": "inferno"}
}
```
`bounds` = `[min_lon, min_lat, max_lon, max_lat]`. Reproject to EPSG:4326 before writing the PNG (`rasterio.warp`), or the overlay will be shifted.

Kinds to use: `m1_mine_probability`, `m2_change`, `m3_riverbed_score`, `m5_ddsm`.

`liss4_falsecolor`: a LISS-IV 5 m false-colour scene (NIR, red, green) written by `ai/liss4_overlays.py` from the scenes `ai/prepare_liss4.py` prepared. Change review shows the earliest and latest of them as a "LISS-IV 5 m" before/after option next to Sentinel-2, with the credit "LISS-IV 5 m © NRSC/ISRO (Bhoonidhi)". The change mask and candidates still come from the Sentinel-2 run.

`liss4_natural`: the same LISS-IV scene in natural colour, written next to it as `liss4nat_<date>.png`. LISS-IV has no blue band, so blue is simulated: R = red, G = (3 x green + NIR) / 4, B = green. Change review shows it by default and switches to `liss4_falsecolor` (and Sentinel-2 `s2_truecolor` to `s2_swir_falsecolor`) with its "Natural colour (RGB) / False colour" control.

> Note: the existing figures in `09_derived_products/*.png` have titles and colour bars, so the API lists them as `overlay: false` (side-panel only). The Sentinel quicklooks are bare images and are used as map overlays with the AOI box as approximate bounds.

## 5. Metrics (CSV)

One file per model, `metrics/<model>.csv`, columns: `model, aoi, metric, value, n, notes`. Example row: `M1, MH_Tapi_Jalgaon_sand, F1, 0.81, 1240, leave-one-AOI-out`.

## 6. What the API serves (for the Developer)

Base URL `http://localhost:8000` (or `/api` through the web container). Full docs at `/docs`.

| Endpoint | Returns |
|---|---|
| `GET /health` | counts and PostGIS version |
| `GET /aois` | AOI polygons (11 data-pack AOIs + Gadchiroli and Nagpur demo AOIs) with `alert_count`, `penalty_inr` |
| `GET /alerts?aoi=&district=&state=&status=&mineral=&outside_permit=true` | alert points, highest penalty first |
| `GET /alerts/{alert_id}` | alert + permit polygon + e-TP summary + monthly trips + detections + evidence pack + notice files |
| `GET /permits?aoi=&district=&mineral=` | permit polygons |
| `GET /permits/{permit_id}` | permit + e-TP summary + monthly trips + alert ids |
| `GET /leases?aoi=&district=&mineral=&scenario=&active_on=YYYY-MM-DD` | SIMULATED major-mineral lease polygons (section 8) |
| `GET /leases/{lease_id}` | one lease + its audit buffer ring (`audit_buffer_m` outside the boundary) |
| `POST /change/detect` (multipart: `before`, `after` GeoTIFF, `aoi_id`, optional dates and thresholds) | 202 + `job_id`, `job_access_token`; result via `GET /jobs/{id}/result` (section 9) |
| `GET /lease-audit?aoi=&district=&job_id=&buffer_m=&min_outside_m2=10000&min_candidate_m2=5000` | leases ranked by change outside their boundary (section 10) |
| `GET /leases/{lease_id}/reconciliation?start=YYYY-MM&end=YYYY-MM` | `permits.verify/1` result for one lease, synchronous (section 11) |
| `POST /permits/verify` (JSON `lease_id`, `start`, `end`, optional `measured`) | same check as a queued job; result via `GET /jobs/{id}/result` |
| `GET /detections?aoi=&permit_id=&cls=&night=&inside_permit=` | detection points |
| `GET /etp?permit_id=&district=&flag=night\|over_permit\|rapid_repeat` | e-TP rows |
| `GET /layers?aoi=&kind=&overlay=true` | image list with `url`, `bounds`, `acq_date` |
| `GET /kpis?district=` | dashboard tiles |
| `GET /triggers/summary` | MSS triggers by state |
| `GET /files/<path>` | the image files themselves |
| `POST /terrain/mesh` | one projected GeoTIFF DEM → compact height grid for Three.js mesh rendering |
| `POST /terrain/analyze` | aligned before/after GeoTIFF DEMs → change grid, potential cut/fill, area and threshold metadata |

Every record carries `simulated: true/false`. The UI must show a **Simulated** tag wherever it is true.

Terrain endpoints accept single-band GeoTIFF elevation rasters only (100 MB maximum per upload, 4 million cells maximum). Before/after rasters must use the same projected metre CRS, dimensions and aligned grid. They return at most a 160 × 160 averaged preview grid, including `grid.coordinates` as WGS84 `[longitude, latitude]` sample positions for the MapLibre/Three.js surface; full-resolution rasters are used for the preliminary cut/fill and changed-area calculations. No LAS/LAZ upload, conversion or visualization is supported. These calculations do not estimate survey uncertainty and are not legal findings.

## 7. Coming on Day 2 (Senior Developer)

`POST /cases` (case file with SHA-256 evidence chain), rules results, penalty from `penalty_assumptions.json`; Day 3 `POST /cases/{id}/notice` and approve. Field lists will be added here before they are built.

## 8. Major-mineral leases (SIMULATED, Phase 5)

Generated in code by `api/app/leases.py` and loaded with the rest of the seed data (`python -m app.load`). Export them for QGIS or the AI Engineer with `python -m app.leases leases.geojson`. They are kept apart from `permits` so the planted cases stay known.

| Field | Meaning |
|---|---|
| `lease_id` | e.g. `MH-CHD-ML-101` (CHD Chandrapur, GAD Gadchiroli, NGP Nagpur) |
| `aoi_id`, `state`, `district` | owning AOI |
| `mineral`, `mineral_class` | `coal`, `limestone`, `iron ore`, `manganese ore`; class `major` |
| `lease_type`, `lessee` | `mining lease`; lessee names start with "Simulated" |
| `valid_from`, `valid_to` | lease validity (dates) |
| `area_ha` | computed in PostGIS from the geometry |
| `audit_buffer_m` | width of the outside-boundary ring used by the lease audit (default 500 m) |
| `planted_scenario` | expected outcome: `compliant`, `outside_boundary`, `expired`, `under_declared`, `transit_fraud`, `over_quota` |
| `approved_annual_quota_t`, `approved_monthly_quota_t` | approved mining-plan quota (SIMULATED); monthly = annual / 12 |
| `simulated` | always `true` |
| geometry | MultiPolygon, EPSG:4326 |

Chandrapur boundaries sit on the real coal pits in the north-east of the site (moved on 22 December 2026): 101 is the working central pit with 3.9 ha of new clearing outside it, 102 the working north-west pit (cut off by the scene edge, no flagged change), 103 the old workings to the south with 4.3 ha of clearing inside, mostly after its June 2024 expiry; Gadchiroli leases 201 and 202 are drawn on the real Surjagarh mine area (202 has a real pit extension outside its line); 203 and the Nagpur leases sit on ground with no new mining. None is a real lease boundary. The Gadchiroli AOI centre was moved 7.8 km south on 22 December 2026, because the first box missed the mine.

## 9. Change detection job (`change.detect/1`, Phase 5)

The contract between whatever detects change (today the dBSI/dNDVI baseline in `api/app/change.py`, later a trained M1/M2 model) and the API, lease audit and UI. A new detector must return this shape; the worker checks it with `validate_change_result` before storing it.

**Request.** `POST /change/detect`, multipart form:

| Field | Required | Default | Meaning |
|---|---|---|---|
| `before`, `after` | yes | | Sentinel-2 L2A GeoTIFFs of the same AOI, projected metre CRS (UTM). Bands named `B02,B04,B08,B11,SCL` in the band descriptions, or the data-pack order `B02,B03,B04,B08,B8A,B11,B12,SCL`. Max 100 MB, 25 M pixels each. |
| `aoi_id` | yes | | One of `GET /aois` |
| `before_date`, `after_date` | no | | `YYYY-MM-DD`; after must be later |
| `dbsi_min` | no | 0.1 | changed if dBSI is above this |
| `dndvi_max` | no | -0.15 | and dNDVI is below this |
| `min_valid_fraction` | no | 0.6 | reject a scene with fewer clear SCL pixels (classes 2, 4, 5, 6, 7, 11) |
| `min_area_m2` | no | 2000 | drop smaller polygons |
| `reflectance_offset` | no | 0 | use -1000 for L2A processing baseline 04.00+ scenes (`method=ai` uses -1000 when left at 0) |
| `method` | no | `baseline` | `baseline` = dBSI/dNDVI rule. `ai` = the baseline rule and the trained land model must both agree (`models/khanij_land.onnx`, see `ai/README.md`); needs all seven reflectance bands. Far fewer false alarms, but it misses small pits and mining that starts on bare ground. 503 if the model file is not installed. |

Both scenes are stored in MinIO with SHA-256 before the job is queued. The RabbitMQ envelope carries only `job_id` and `job_type = change.detect`. Job status follows the usual flow: `queued → validating → processing → complete`, or `rejected` with `error_code = invalid_scene_pair` (for example too cloudy or wrong bands), or `failed` after retries.

**Result** (`GET /jobs/{id}/result` with `X-Job-Token`):

| Key | Content |
|---|---|
| `contract_version` | `change.detect/1` |
| `job_type`, `aoi_id` | `change.detect`, the AOI |
| `method` | `name` (`s2_dbsi_dndvi`, or `khanij_land_unet` with `model_sha256`), `version`, `parameters` actually used, `valid_scl_classes` |
| `sources` | `[before, after]`: `role`, `filename`, `acquired`, `sha256`, `asset_id`, `crs`, size, `resolution_m`, `valid_fraction` |
| `grid` | analysis grid (the before scene): `crs`, `resolution_m`, `width`, `height`, `bounds_wgs84` |
| `summary` | `valid_overlap_fraction`, `changed_pixels`, `changed_area_m2`, `candidate_count`, `candidate_area_m2` |
| `candidates` | GeoJSON FeatureCollection of Polygons (EPSG:4326), largest first |
| `artifacts` | stored output files, see below |
| `warnings`, `disclaimer` | resampling, truncation, reflectance-offset notes; "not a finding" text for the UI |

**Artifacts.** The worker stores three files per job privately in MinIO (`derived/<job_id>/…`), each as an asset with SHA-256, linked to the job as role `output:<name>`:

| Name | File | Content |
|---|---|---|
| `change_mask` | `change_mask.tif` | uint8 on the analysis grid: 1 changed, 0 unchanged, 255 masked (cloud, shadow, no data) |
| `change_indices` | `change_indices.tif` | float32 bands `dBSI`, `dNDVI` (NaN where masked) |
| `change_overlay` | `change_overlay.png` | RGBA in EPSG:4326, changed pixels red; drape on the map at `bounds_wgs84` |

Each entry has `asset_id`, `filename`, `media_type`, `size_bytes`, `sha256`, `url` (`/assets/{asset_id}/content`) and its metadata (`crs`, and `bounds_wgs84` for the overlay). Download with the **job token** as `X-Asset-Token`. The asset metadata also records lineage: job id, AOI, method and version, contract version and the SHA-256 of both source scenes. Re-running a job replaces its outputs.

Candidate properties: `candidate_id` (`C0001`…), `area_m2`, `pixel_count`, `mean_dbsi`, `mean_dndvi`, `change_score` (0 to 1, ranks candidates within one job only), `confidence` (null for the baseline, 0 to 1 only from a calibrated model), `lease_id` and `inside_lease` (filled by the lease audit, null here), `review_status` (`needs_review`, `accepted`, `rejected`, `edited`), `simulated`.

## 10. Lease boundary audit (`GET /lease-audit`, Phase 5, flow F2)

When a `change.detect` job completes, the worker also saves the run (`change_runs`) and its candidates (`change_candidates`) in PostGIS. The audit then takes, for each lease, the **latest** completed run of its AOI (or the run named by `job_id`) and measures candidate area:

- **inside** the lease polygon: expected mining activity, feeds L2 reconciliation;
- in the **outside ring**, `buffer_m` wide around the boundary (default: the lease's `audit_buffer_m`, 500 m), leaving out ground inside any other lease: a boundary-violation candidate.

Candidates an officer has marked `rejected`, and candidates smaller than `min_candidate_m2` (default 5,000 m², which drops field and crop noise from the baseline), are left out. Leases are ranked by outside area, then inside area.

Each lease row has: `rank`, lease fields (`lease_id`, `aoi_id`, `district`, `mineral`, `lessee`, `valid_from`, `valid_to`, `planted_scenario`, `simulated`, `lease_area_ha`), `buffer_m`, the run used (`job_id`, `before_date`, `after_date`, `method`, `method_version`), `inside_change_m2`, `outside_change_m2`, `candidates` (each with `candidate_id`, `inside_m2`, `outside_m2`, `change_score`, `review_status`, `centroid`) and `flags`:

| Flag | Meaning |
|---|---|
| `outside_boundary_candidate` | outside-ring change ≥ `min_outside_m2` (default 10,000 m² = 1 ha) |
| `inside_lease_activity` | some change inside the lease |
| `activity_after_lease_expiry` | inside change and the after scene is later than `valid_to` |
| `no_change` | a run exists but nothing above the thresholds |
| `no_satellite_pass` | no completed change run for this lease's AOI yet |

The response also lists the `runs` used, `lease_count`, `flagged_count` and a `disclaimer`. Flags are review prompts, not findings.

## 11. Dispatch reconciliation (`permits.verify/1`, Phase 6, flow F4)

**Sources.** Read-only connectors in `api/app/connectors.py` (interface `StateSystems`): I3MS/I4MS e-TP and royalty, weighbridge, IBM MCDR returns, ILMS lease register and quarterly surveys. Today only `MockStateSystems` exists: deterministic SIMULATED monthly records for the 9 demo leases (Jan 2024 to Dec 2025) with the planted scenarios built in. Every record has `record_id`, `source`, `lease_id`, `month`, `simulated`.

**AI Engineer files (replace the mock per lease).** Put CSVs in `14_app_data/l2/`:

| File | Columns |
|---|---|
| `etp_monthly.csv` | `record_id, lease_id, month, source, passes, dispatched_t, night_passes, rapid_repeat_passes, simulated` |
| `weighbridge_monthly.csv` | `record_id, lease_id, month, source, tickets, weighed_t, simulated` |
| `mcdr_monthly.csv` | `record_id, lease_id, month, source, production_t, despatch_t, simulated` |
| `royalty_monthly.csv` | `record_id, lease_id, month, source, royalty_paid_inr, simulated` |
| `survey_volumes.csv` | `record_id, lease_id, month, source, period_start, volume_m3, uncertainty_m3_1sigma, simulated` (month = period end) |

**Conversion.** `api/app/minerals.py`: bulk density (t/m³) and royalty (₹/t) per mineral. **Placeholders**, flagged `placeholder: true` in every result.

**Result.**

| Key | Content |
|---|---|
| `lease`, `ilms`, `period` | the lease, its ILMS record, start/end and month count |
| `quantities` | `measured_t` (survey m³ × density, with 1σ), `dispatched_t` (e-TP), `weighed_t`, `declared_t` (MCDR), `allowed_t` (monthly quota × months); each with `sources` |
| `gaps` | `unaccounted_removal` (measured − dispatched), `transit_mismatch` (weighed − dispatched), `under_declaration` (dispatched − declared), `over_quota` (max(measured, dispatched) − allowed); each with `value_t`, `pct_of_reference`, `threshold_t` (5 %, and 2σ for measured), `flagged`, `sources` |
| `quota_state` | `within`, `approaching` (> 90 %), `over` |
| `checks` | `lease_validity`, `activity_after_expiry`, `spatial_boundary` (from the latest lease audit), `quota`, `etp_night_passes` (> 5 % at night); each `pass` / `fail` / `warn` / `no_data` with `detail` and `sources` |
| `royalty` | `royalty_at_risk_inr` = (unaccounted + overweight + undeclared tonnes, each only when flagged) × rate, with the terms, 1σ, royalty due and paid, `placeholder_rate: true`, `sources` |
| `flags` | flagged gaps and failed checks |
| `thresholds`, `simulated`, `disclaimer` | |

These files now exist for all 9 leases (`ai/make_dispatch.py`), still SIMULATED. `l2/tickets/<lease_id>.parquet` holds one row per truck
trip, `l2/planted_cases.csv` the planted answers, and `l2/volume_series.csv` the volumes measured from the simulated surveys.

Pass `measured: {volume_m3, uncertainty_m3_1sigma, source}` to use a terrain or survey volume instead of the mock surveys.

## 12. Risk, halt approval, cases and notices (Phase 7, L6, flows F1/F3)

Everything here is a recommendation for an officer. The system never halts a lease or sends a notice.
Officer names are free text until Phase 10 sign-in. Every state change writes an `audit_log` row.

**Risk score (`risk/1`).** `GET /risk?district=&aoi=&start=&end=` ranks every lease;
`GET /leases/{id}/risk` scores one. Score = sum of `weight x value` (value 0..1), capped at 100.
Levels: high >= 50, medium >= 25. One fully developed serious violation alone is "high".

| Factor | Weight | Value reaches 1.0 at |
|---|---|---|
| outside_boundary_change | 60 | 5 ha of change outside the lease (latest change.detect run) |
| activity_after_expiry | 60 | any removal after the lease expired |
| over_quota | 50 | 10% above the approved quota |
| unaccounted_removal | 50 | 10% measured but not dispatched (once flagged, >5%) |
| under_declaration | 50 | 15% dispatched but not in MCDR (once flagged) |
| transit_mismatch | 30 | 10% weighed above e-TP (once flagged) |
| environmental_flag | 20 | 5 ha of vegetation loss outside, or no valid clearance (section 13) |
| etp_night_passes | 10 | 20% of passes issued at night |

Each factor returns `value`, `weight`, `points`, `detail` and `sources` (record ids). `rules` repeats the
weights and thresholds so the screen can show "how this was computed".

**Halt rule.** `halt_recommended` is true, with `halt_basis`, when quota is over, outside-boundary change
is >= 2 ha, or removal continued after expiry.

**Halt queue.**
- `POST /halt-recommendations/scan?district=` raises one *pending* recommendation per lease that meets
  the rule (never a duplicate).
- `GET /halt-recommendations?status=pending|approved|rejected`.
- `POST /halt-recommendations/{rec_id}/decision` with `{"decision": "approve"|"reject", "officer": "...",
  "reason": "..."}`. A reason is required either way. Approval opens a case, approves the lease-identity
  and basis facts, and drafts a halt order in English and Marathi. Rejection closes the recommendation.
  Deciding twice returns 409.

**Cases.**
- `POST /cases` `{"lease_id", "officer", "start", "end", "note"}` opens a case by hand (201).
- `GET /cases?status=&lease_id=`, `GET /cases/{case_id}` (facts, documents, audit trail).
- `GET /cases/{case_id}/manifest`: the frozen evidence manifest (`case-manifest/1`). It holds the
  full reconciliation, the risk score, the change-run lineage (source scene hashes, method), tool
  versions and the formulas used. Its SHA-256 is `manifest_sha256` on the case and is printed on
  every notice.
- Case status: `open` -> `notice_drafted` -> `notice_approved` (-> `closed`).

**Facts.** Each case proposes facts from its evidence (`lease_identity`, `outside_boundary_change`,
`over_quota`, `unaccounted_removal`, `under_declaration`, `transit_mismatch`, `activity_after_expiry`,
`etp_night_passes`, `royalty_at_risk`), each with an English and a Marathi statement, data and sources.
`POST /cases/{id}/facts/review` `{"officer", "approve": ["F02"], "reject": ["F05"], "note"}`.

**Documents.** `POST /cases/{id}/documents` `{"officer", "kind": "show_cause_notice"|"halt_order"}` drafts
both languages from **approved facts only** (409 if only the lease identity is approved). A new draft
supersedes the earlier draft of the same kind. `GET /cases/{id}/documents/{doc_id}` returns Markdown
with `X-Document-SHA256` and `X-Document-Status` headers. `POST /cases/{id}/documents/{doc_id}/approve`
`{"officer"}` approves a draft for issue; only drafts can be approved.

`GET /audit/{case_id or rec_id}` returns the audit trail. Errors: 404 unknown lease/case/document,
409 workflow rule broken (missing officer or reason, already decided, nothing approved).

**Executive report (flow F7, `exec-report/1`).** `GET /reports/executive?district=Chandrapur&start=2024-01&end=2025-12`
returns an A4 PDF (omit `district` for all districts). It holds KPI tiles (leases, risk levels, over-quota
tonnes, royalty at risk at placeholder rates, halt and case counts), leases ranked by risk with flags,
the top two cited factors for each medium/high lease, the halt decisions and cases taken, and method
notes and caveats. Each PDF is stored privately in MinIO under `reports/`, its SHA-256 is returned in
`X-Report-SHA256` and written to `audit_log` (entity `report`). `&format=json` returns the same figures
for the screen. English only for now: Marathi stays in the notice drafts.

## 13. Environmental screening (`env/1`, Phase 8, flow F6) and SAR layers (Phase 9 step 0)

Screening only: not a compliance determination, and it never raises a halt by itself.

**`GET /leases/{id}/environment`** returns `flags`, `value` (0..1, feeds the `environmental_flag` risk
factor, weight 20), `detail`, `sources`, `change`, `ec` (PARIVESH mock), `cto` (SPCB/MPCB mock), the
EC-condition `checklist` and `thresholds`. The same object is in every reconciliation as `environment`.

Flags: `vegetation_loss_outside` (>= 1 ha in the 500 m ring), `forest_loss_outside`, `water_body_change`
(>= 1 ha), `ec_production_cap_exceeded`, `operating_without_valid_ec` (EC lapsed and removal continued),
`cto_lapsed`. The risk value is the strongest single signal, not a sum (they overlap): vegetation loss
scales to 1.0 at 5 ha; no valid EC = 1.0; water change 0.6; EC cap and CTO lapse 0.5.

**For the AI Engineer: `14_app_data/l5/env_change.csv`** replaces the SIMULATED mock lease by lease:

| Column | Meaning |
|---|---|
| lease_id | e.g. MH-GAD-ML-202 |
| veg_loss_outside_ha, forest_loss_outside_ha | loss in the 500 m outside ring (ESA WorldCover tree class for forest) |
| new_bare_outside_ha | new bare ground (dBSI) in the ring |
| water_change_ha | JRC/NDWI surface-water change in the ring |
| before_date, after_date | the Sentinel-2 pair (YYYY-MM-DD) |
| scenes | source scene ids separated by `;` (cited as sources) |
| simulated | `true` or `false` |
| record_id | optional id to cite; default `L5-<lease_id>` |
| farmland_change_ha | optional, not read by the app: farmland that turned bare, left out of the figures above |

The file now exists for all 9 simulated leases and the real leases with a published outline (Bhatadi, Surjagarh),
measured by `ai/env_change.py` from real Sentinel-2 pairs. It needs `07_landcover_water/<aoi>_ESA_WorldCover_2021.tif`
for each site (an AOI clip of the ESA WorldCover 2021 tile from the open bucket
`https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/`); sites without one are skipped.

**EC-condition checklist.** Six conditions (EC-01..EC-06); four have automatic checks (production cap,
vegetation outside, water body, CTO), two are officer-only (green belt, compliance report).
`PUT /leases/{id}/ec-checklist/{condition_id}` with `{"officer", "status": "complied"|"not_complied"|
"partly_complied"|"not_verified", "note"}` stores the officer's status (audited) and returns the row.

**`GET /sar/layers?aoi=`** lists the precomputed Sentinel-1 figures and quicklooks with `product`
(`activity_heatmap`, `max_change_heatmap`, `monsoon_minus_dry_dB`), a plain-language `explanation`,
`georeferenced` (false for the figures: show them in a side panel, not on the map), `preliminary: true`
and a `caveat` the screen must show.

## 14. Lease volume from stored DEMs (`lease.volume/1`, flows F2/F3 step "Measure volume")

**`GET /leases/{id}/dems`** lists the elevation models in `data/04_dem/<aoi_id>/` for the lease's AOI,
oldest first: `name`, `product` (`NASADEM_SRTM`, `ALOS_AW3D30`, `COPDEM30`), `label`, `period`, `end_year`,
`sigma_m` (approximate published 1σ vertical accuracy, used only as a fallback). File names must follow
`<aoi_id>_<PRODUCT>_<DSM|DEM|DTM>_<period>.tif`; other files are ignored.

**`POST /leases/{id}/volume`** `{before, after, min_change_m?}` compares two of those files (before must be
older) on a shared UTM grid and returns:

- `bias_m`: median `before - after` over stable ground (valid cells outside lease and ring), removed from
  every cell because products from different sensors disagree by metres where nothing changed.
- `sigma_m`: robust spread (1.4826 × MAD) of the corrected difference over the same stable ground.
- `min_change_m`: cells must change by more than this to count; defaults to 2σ.
- `zones.lease` and `zones.ring` (the `ring_m` audit ring outside the lease): `cut_m3`, `fill_m3`, each with
  `_unc_m3` = σ × pixel area × √(changed cells) (1σ, random error only; correlated DEM error is not
  included), `cut_area_m2`, `fill_area_m2`, `max_cut_m`. Only changed cells with at least two changed
  neighbours count, so isolated noise pixels do not add volume.
- `terrain`: the same grid payload as `terrain.compare` results, for the 3D view.
- `vintage_note`: the stored DEMs date from 2000 to 2015 and are surface models, so they show long-term
  relief and pit depth, not recent change. The screen must show this.

**`POST /cases/{case_id}/facts/terrain`** `{officer, before, after, min_change_m?}` recomputes the volume on
the server (client numbers are never trusted), stores the summary as `cases/<case_id>/terrain_<fact_id>.json`
with its SHA-256, and adds a `terrain_volume` fact with status `proposed` in English and Marathi. A notice
uses it only after an officer approves it. Fails with 409 if the case is closed or for another lease.

**Survey DEMs (officer uploads).** `POST /leases/{id}/survey-dems` (multipart: `dem` GeoTIFF, `survey_date`
YYYY-MM-DD not in the future, `officer`, optional `vertical_datum`) stores the file privately in MinIO with
its SHA-256, tagged with the lease (`assets.metadata.source = "survey"`, no retention expiry). It must be a
valid single-band raster that overlaps the lease (422 otherwise). It is then listed by
`GET /leases/{id}/dems` with `source: "survey"`, `name: "survey:<asset_id>"`, `period` = survey date,
`sha256`, `uploaded_by`, and `sigma_m` 0.3 as the fallback. Every entry carries `source` (`stored`|`survey`)
and `sort_key`; the list is ordered by `sort_key`. `DELETE /leases/{id}/survey-dems/{asset_id}` soft-deletes
one, and fails with 409 if any case fact uses it. Source ids in results are
`survey-dem:<asset_id>:sha256:<sha>` for surveys and `dem:<aoi_id>/<file>` for stored models.

**Volume as a worker job.** `POST /leases/{id}/volume-jobs` (same body as `/volume`) queues `lease.volume`
and returns 202 `{job_id, job_access_token, status, volume_version}`; poll `GET /jobs/{id}` and read
`GET /jobs/{id}/result` with the `X-Job-Token` header. It returns 503 if the queue is down; the screen then
falls back to the synchronous `/volume`. Results also include `days_between` and `patches`: the largest cut
patches inside the lease or ring (`id`, `zone`, `volume_m3` at full depth, `area_m2`, `max_depth_m`, `center`).

**Evidence download.** `GET /cases/{case_id}/facts/{fact_id}/evidence` returns the stored evidence JSON of a
fact (for example a terrain volume) with `Content-Disposition` and `X-Evidence-SHA256`; 404 if the fact has
no evidence file.

**Saved results (measure once).** Every successful measurement (sync, worker job, or attach-to-case) is
saved as `derived/lease-volume/<lease_id>/<run_id>.json` in MinIO with its SHA-256 and indexed in
`lease_volume_runs` (migration 0013), keyed by lease, before DEM, after DEM, threshold and `volume_version`.
`/volume` and `/volume-jobs` return the saved result instead of measuring again (`/volume-jobs` answers 200
`{cached: true, result}`); send `force: true` to measure again, which replaces the saved run. Bodies may carry
`officer`, stored as `measured_by`. Results carry `saved: {run_id, measured_at, measured_by, sha256, summary}`.
`GET /leases/{id}/volume-runs` lists a lease's saved runs (newest first, summaries only) and
`GET /leases/{id}/volume-runs/{run_id}` returns one in full. Deleting a survey DEM also deletes the runs that
used it. The screen opens on the lease's latest saved run and never measures on its own.

## 15. Real lease outlines (`reference_leases`, reference only)

Real boundaries are kept apart from the SIMULATED `leases` table. Reconciliation, quota and the halt queue still
run on the simulated leases, because only they have e-TP / MCDR / survey records.

Since migration 0015, every real lease that has an outline is also upserted into `leases` with `simulated=false`,
`boundary_quality`, `area_ha_stated`, `source`, `source_url` (at load and at every API start). It then appears in
Lease audit, Change review and Measure volume, labelled "Real lease · <quality>". Its audit ring only subtracts other
real leases, so the planted simulated scenarios are unchanged. `valid_from`/`valid_to` may be NULL (not published).
Reconciliation, `/risk`, the halt scan and the executive report skip real leases; `GET /leases/{id}/reconciliation`
answers 409 for them, because no dispatch, weighbridge or MCDR records are connected.

OSM mine footprints: `ai/fetch_osm_mines.py` writes `14_app_data/osm_mines/<aoi>/osm_mines_<YYYY-MM-DD>.geojson` (Overpass
attic snapshot). `GET /osm-mines?district=&aoi=&date=` serves the latest (or named) snapshot; `reshaped_since` marks
outlines that differ from the earliest snapshot. Drawn on Alerts & map as dotted slate lines. Volunteer-mapped mine
extent, ODbL; never a lease boundary.

Real mine outlines as leases (`REAL_LEASE_DISTRICTS`, compose default `Chandrapur,Nagpur`): in those districts the
SIMULATED leases are not loaded. Instead every OSM `quarry` of at least 2 ha in the latest snapshot becomes a real
lease (`simulated=false`, `boundary_quality=mine_footprint`, `source_url` = the OSM way). Ids: a named mine that
matches a published record keeps that id, lessee and stated area (Bhatadi: `MH-CHD-BHATADI-WCL`, now drawn from the
mapped outline instead of the published box); other named mines `MH-<DIS>-<NAME>-OSM`; unnamed ones
`MH-<DIS>-OSM-W<way>` with lessee "Lessee not published". `mine_footprint` is the mapped extent of digging, not the
legal lease: change "outside" it means outside the mapped pit, which the flying squad checks on the ground. These
leases get change, boundary, volume and environment (`ai/env_change.py` measures them too), never reconciliation,
risk or a halt; the halt walkthrough runs on Gadchiroli, which keeps its simulated leases and records.
Unset `REAL_LEASE_DISTRICTS` (tests do) to bring the simulated leases back everywhere.

| Source | Where | Notes |
|---|---|---|
| Curated published records | `api/app/reference_leases/meta.csv` (+ `corners.csv`) | shipped in the image |
| DGM / IBM export | `data/14_app_data/leases/reference_leases.geojson` | output of `python -m app.lease_import`; wins on the same `lease_id` |

`meta.csv`: `lease_id, aoi_id, district, mineral, lessee, valid_from, valid_to, area_ha_stated, boundary_quality,
lat_min, lat_max, lon_min, lon_max, source, source_url, note`. `corners.csv`: `lease_id, part, seq, lat, lon`
(decimal or DMS such as `19°36'58.96"N`). KML (Placemark name = lease_id) and GeoJSON (`lease_id` property) are
also accepted. Shapefiles: convert with `ogr2ogr -f GeoJSON -t_srs EPSG:4326`.

`boundary_quality`:
- `surveyed`: DGPS / pillar corners from the lease deed, mining plan or DGM register.
- `digitised`: corners read off a published map (approximate).
- `published_extent`: only the bounding lat/long range is published. The rectangle is larger than the lease,
  so it can rule activity out of a lease, never in.
- `mine_footprint` (leases table only): the OpenStreetMap outline of the pit, see above.

The importer warns when the drawn area differs from the stated area by more than 10% (corner order or a missing
part). The table is refilled at every API start. `GET /reference-leases?aoi=&district=` returns a GeoJSON
FeatureCollection with `area_ha_stated`, `area_ha_drawn`, `boundary_quality`, `source`, `source_url` and `note`.
Alerts & map draws these as dotted outlines labelled with the lessee and quality.

    cd api && python -m app.lease_import --meta meta.csv --corners corners.csv --out ../data/14_app_data/leases/reference_leases.geojson

## 16. Lease alerts and the step-by-step flow (`lease_alerts`)

One lease alert per lease with change near or inside it, or a met halt rule. It moves between stages:

| Stage | Inbox (frontend role) | Actions that fit |
|---|---|---|
| `officer_review` | Mining officer | `start` (opens the case), `save_step` (`data.step` one of alert, boundary, volume, records, environment, decide), `close` (note), `send_to_squad` (note = what to check), `recommend_halt` (note; simulated leases only) |
| `field_check` | Flying squad | `submit_field` (`data`: digging_seen, machines_present, vehicles_loading, pillars_found, illegal_activity_seen yes/no, photos; note) |
| `awaiting_collector` | District Collector | `approve` (runs the halt approval, opens the case and drafts the EN/MR order), `return` (note; rejects the pending recommendation) |
| `closed` (`outcome` no_issue) | Collector, "Closed by officer" | `confirm_closed`, `reopen` (note) |
| `order_issued` | none | none |

There is no sign-in and no role check on the server: any caller may send any action that fits the stage
(409 otherwise). The role dropdown in the top bar picks the inbox.

The case and its hashed evidence manifest open when the officer starts an alert (`start`, or the first
`save_step`/`recommend_halt`) on a simulated lease; `case_id` is set then and the halt order later goes on that
same case. Real leases have no records connected, so they get no case. Closing an alert closes its case;
`reopen` opens it again. When the Collector returns or reopens an alert, `returned_note` holds
`{"note", "by", "from": "collector_return" | "collector_reopen"}` until the officer moves it on.

- `POST /lease-alerts/scan?district=` raises alerts; idempotent (one open alert per lease).
- `GET /lease-alerts?stage=&district=&outcome=` lists alerts, highest risk and largest outside change first.
- `GET /lease-alerts/summary?district=` returns the Collector's summary line: `open_alerts`, `by_stage`,
  `royalty_at_risk_inr` ± `royalty_at_risk_unc_inr_1sigma` (placeholder rates), `halts_approved_this_month`.
- `GET /lease-alerts/{id}` returns the alert with `steps`, `field_report`, `case_id` and `history` (from `audit_log`).
- `POST /lease-alerts/{id}/actions` with `{"action", "actor"?, "note"?, "data"?}`.
- `POST /lease-alerts/{id}/photos` (multipart `photo` JPEG/PNG up to 15 MB, `taken_by`, `lat`, `lon`): only at
  `field_check`. Kept privately in MinIO at `field/<alert_id>/<photo_id>.<ext>` with its SHA-256; listed in
  `field_photos` and by id in `field_report.photos`. `GET /lease-alerts/{id}/photos/{photo_id}` returns it.
- `POST /cases/{id}/documents/{doc_id}/edit` with `{"officer", "text"}` saves edited wording of a draft as a new
  hashed draft; the old draft is kept as `superseded`. Only drafts can be edited.

## 17. Before and after (`14_app_data/before_after/`)

`index.json`: `{version, simulated: true, sites[]}`. Each site: `id`, `kind` (`mine` or `sand`), `name`, `mineral`, `bounds`
(west, south, east, north), `before` and `after` (`photo`, `date`, `simulated`), `digging[]` (`geometry` in EPSG:4326,
`area_ha`), `vehicles[]` (`type` digger, loader, truck or boat; `score`; `geometry`), `source` and `check` (AI marks against
what was painted). Photos are north-up JPGs that fill `bounds`. For mines "before" is real; every "after" is SIMULATED.
Written by `ai/make_before_after.py`; the web app reads the files through `/files`.
Also: `district`, `state`, `lease` (`id`, `demo: true`, `geometry`: a line drawn for the demo, not a real lease),
`digging[].outside_ha` (part outside that line). Mines also have `hyper` for the 2D hyperspectral panel: `infrared` and
`ground` (`before` and `after` pictures), `kinds` and `colours` (ground types from plain rules, not an AI).

Real places (`ai/real_places.py`, LISS-IV 5 m) have `lease.demo: false`, `lease.quality: "mine_footprint"`, `lease.operator`
and real dates on both pictures. Their line is an OpenStreetMap mine outline, not the legal lease line, so the officer can
close them or send the flying squad, but no halt order can be drafted.

The API raises one lease alert per place at startup (`api/app/picture_sites.py`). `lease_alerts.reason` then has `site`,
`kind`, `place`, `mineral`, `lessee` and `vehicles`. These demo leases are not in `leases`. A closed place is not raised again.
The screens say "Demo", not "simulated"; the data fields keep the name `simulated`.
