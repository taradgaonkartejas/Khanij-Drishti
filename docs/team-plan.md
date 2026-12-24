# KhanijDrishti: per-person team plan (Phases 5–10)

**Brand:** CS Tech AI · **Status:** Phases 0–4 complete; Block A (Phase 5) is next · **Last updated:** 21 December 2026

This document breaks the phases in [`plan.md`](../plan.md) down by person. `plan.md` stays the single source of truth for scope, architecture, data workflows and acceptance tests; this file says **who does what, in which order**. If the two disagree, `plan.md` wins and this file is updated.

Dates are set once the DGM Nagpur demo date is agreed. Each block ends at a 19:00 checkpoint review.

## How the work flows between people

- The AI Engineer produces data and model outputs (change polygons, synthetic weighbridge/MCDR, environmental flags).
- The Senior Developer turns them into workers, APIs and stored evidence.
- The Developer turns the APIs into screens using the UI standard in [`docs/ui-reference.html`](ui-reference.html) (plan section 5.3).
- Until a real output lands, everyone builds against the synthetic fixture in `DATA_CONTRACT.md`, so nobody waits on another person.

| Block | Phase(s) | Theme | Checkpoint |
|---|---|---|---|
| A | 5 | New UI shell + L1 lease boundary audit | CP2 (part) |
| B | 6 | L2 dispatch reconciliation and royalty at risk | CP2 |
| C | 7 | L6 ICCC, lease twin, quota engine, case and notice (demo core, never cut) | CP3 |
| D | 8 + 9 minimum | L5 environment; Sentinel-1 layers | CP3 |
| E | 10 (demo subset) | Rehearsals, backup video, submission and DGM pack | CP4–CP5 |

---

## Senior Developer (tech lead)

**Owns:** FastAPI, PostGIS, MinIO, RabbitMQ workers, schemas, reconciliation, quota engine, risk score, mock connectors, case/evidence, notice service, merges, checkpoint sign-off, demo lead.

### Block A — Phase 5
- [x] Extend `leases` for major minerals: mineral, lessee, validity, AOI; load synthetic Chandrapur, Gadchiroli and Nagpur leases (tagged Simulated). *Done: `leases` table, 9 simulated leases with planted scenarios, `GET /leases` and `GET /leases/{id}` (DATA_CONTRACT section 8).*
- [x] `change.detect` worker contract and job status in RabbitMQ. *Done: `POST /change/detect`, contract `change.detect/1` (DATA_CONTRACT section 9) with the dBSI/dNDVI baseline as the reference detector.*
- [x] `lease.audit` endpoint: inside vs outside-buffer change per lease, ranked. *Done: `GET /lease-audit` (DATA_CONTRACT section 10); change runs and candidates now persist in PostGIS.*
- [x] Store change masks and polygons in MinIO with SHA-256 lineage. *Done: mask, index raster and map overlay per change job (DATA_CONTRACT section 9 "Artifacts"); polygons in the job result and PostGIS.*
- [ ] Review and merge Block A branches; sign off the checkpoint.

### Block B — Phase 6
- [x] Lease schema: annual/monthly quota, bulk density, royalty rate (placeholder configuration, labelled). *Done: quota columns on `leases`; density and royalty in `api/app/minerals.py`.*
- [x] Read-only mock connectors for CSM I3MS/I4MS (permits, e-TP, royalty) and ILMS behind a documented interface. *Done: `api/app/connectors.py`; AI Engineer CSVs in `14_app_data/l2/` replace the mock (DATA_CONTRACT section 11).*
- [x] `permits.verify` worker: spatial overlap, validity dates, volume → tonnes, reconciliation gaps, royalty at risk; every output cites its source records. *Done: `POST /permits/verify` and `GET /leases/{id}/reconciliation`.*

### Block C — Phase 7
- [x] Quota engine and explainable risk score (weighted, cited factors).
- [x] Halt-recommendation queue: officer approve/reject with audit trail. The system never halts on its own.
- [x] Case record, evidence manifest (hashes, calculations, model/tool versions).
- [x] Marathi/English notice or draft order generated only from approved facts.
- [x] Executive report PDF per district/month (flow F7).

### Block D — Phases 8–9
- [x] Feed the environmental factor into the risk score.
- [x] Mock PARIVESH/SPCB connector (read-only, simulated).
- [x] API for the precomputed Sentinel-1 activity and log-ratio layers.

### Block E — Phase 10 demo subset
- [x] One-command start, seed data, backup/restore of the demo database.
- [ ] Lead two clean rehearsals of the hackathon and DGM scripts (plan 15.6).
- [ ] Assemble the submission pack and DGM demo package.

---

## Developer

**Owns:** React UI, Cesium viewers, ICCC dashboard, review/reconciliation/approval screens, report layout, English/Marathi, responsive layout.

### Block A — Phase 5
- [ ] Build the UI shell from `docs/ui-reference.html` **first**: light/dark tokens, labelled sidebar, top bar (search, district, मराठी, theme), right details panel.
- [ ] Restyle the existing operations dashboard and Cesium terrain step into the shell.
- [ ] Before/after swipe with change-mask overlay; candidate accept/reject/edit; "Open case" from a candidate.
- [x] Lease audit ranked list screen (flow F2).

### Block B — Phase 6
- [x] Lease reconciliation table and chart: measured vs e-TP vs weighbridge vs MCDR vs quota (flow F4).
- [x] Royalty-at-risk card with uncertainty and a Simulated tag.
- [x] Drill-down from a gap to its underlying source records.

### Block C — Phase 7
- [x] ICCC dashboard (F1): district KPIs, risk-coloured lease map, top-risk list, leases over quota.
- [x] Per-lease 3D twin (F5): lease boundary, pit/stockpile meshes over time, quota gauge, timeline.
- [x] Halt approval queue and case screens; notice preview in Marathi and English.
- [x] Executive report layout.

### Block D — Phases 8–9
- [ ] Environmental ring layer and per-lease hectares card (F6); EC-condition checklist UI.
- [ ] Sentinel-1 layers shown as a distinct layer, labelled preliminary.

### Block E — Phase 10 demo subset
- [ ] Browser end-to-end run of the demo path; responsive check; WebGL context-loss recovery.
- [ ] Record the backup demo video; screenshots for the pack.

**UI rules to check on every screen:** amber/yellow means selected, not illegal; status never by colour alone; *needs review* looks different from *field verified*; every value shows its uncertainty; simulated records are tagged.

---

## AI Engineer

**Owns:** change detection, lease-boundary audit logic, environmental change, models M1–M6, synthetic weighbridge/MCDR with planted cases, metrics sheet. Train on Colab/Kaggle only (no GPU on the team PC).

### Block A — Phase 5
- [x] Download/prepare Gadchiroli (Surjagarh) and Nagpur Sentinel-2 AOIs with the existing scripts. *Done: `ai/fetch_sites.py`. The Gadchiroli centre was moved 7.8 km south; the first box missed the mine.*
- [x] Cloud/shadow mask from SCL (valid classes 2, 4, 5, 6, 7, 11), common grid, baseline dBSI/dNDVI change mask (M2).
- [x] Positive fixture: Korba January 2024 vs December 2025. *Run, but Korba shows almost no new ground between these dates. Use Surjagarh (61 ha new) as the positive case and lease MH-GAD-ML-203 as the no-change case.*
- [x] Lease-boundary audit logic: change × lease polygon × buffer; publish polygons in the data-contract format. *All 9 leases now have a run.*
- [x] Small labelled test set; report precision, recall and false positives only on it. *216 points, `ai/change_test.py`, [`metrics-sheet.md`](metrics-sheet.md). Labelled by the AI assistant; a person should re-label a sample.*

### Block B — Phase 6
- [x] Generate synthetic weighbridge tickets and MCDR monthly returns consistent with the existing e-TP records. *`ai/make_dispatch.py`, 1.2 million trips.*
- [x] Plant labelled under-declaration, transit-fraud and over-quota cases.
- [x] M6 e-TP anomaly flags: night trips, rapid repeats, over-permit.
- [x] Confirm the planted cases are caught; update the metrics sheet.

### Block C — Phase 7
- [x] Risk-score factor weights, with a short note on how each factor is computed. *[`risk-score-note.md`](risk-score-note.md).*
- [x] Pit/stockpile volume time series per demo lease (Phase 4 tools). *`ai/make_surveys.py`: 101, 202 and 303, from SIMULATED surveys. Pits only, no stockpiles.*
- [x] Prepare 2–3 demo leases end to end (Chandrapur, Gadchiroli, Nagpur); sanity-check every number in the demo story. *Done. The Chandrapur outlines were moved onto the real coal pits; before, they lay on a new road, the city and farmland.*

### Block D — Phases 8–9
- [x] Lease buffer rings; NDVI/NDWI/BSI change and new-bare-ground flags from clear scenes.
- [x] ESA WorldCover and JRC surface-water context; hectares of vegetation/forest loss and water change per lease. *`ai/env_change.py`; water change uses the images (NDWI), not JRC.*
- [ ] Only if time allows: Sentinel-1 GRD preprocessing profile and SAR change baseline. Otherwise keep the precomputed layers.

### Block E — Phase 10 demo subset
- [x] Final metrics sheet and model cards with honest limits. *[`metrics-sheet.md`](metrics-sheet.md), [`../ai/MODEL_CARDS.md`](../ai/MODEL_CARDS.md).*
- [ ] Present the satellite-change step in both demos.
- [x] Data source and licence notes for the pack. *[`data-and-licences.md`](data-and-licences.md); some terms still need checking.*

---

## If time runs short

Cut in this order (plan 15.5): M4 YOLO → trained segmentation models (keep baselines) → full SAR pipeline (show precomputed layers) → executive report PDF (show the dashboard) → EC-condition checklist (keep the L5 flag).

Never cut the core: change → volume → reconciliation → case and halt recommendation → officer approval.

## Daily rhythm

- 09:00 stand-up: each person picks the next unchecked items in their block.
- 19:00 checkpoint review: tick items here, the Senior Developer merges, and blockers go to the next morning.
- One feature branch per task; `main` always runs.
