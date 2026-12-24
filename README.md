# KhanijDrishti — hackathon POC

Mining and sand enforcement from satellite data · **Jensen-vdia Energies**

KhanijDrishti is a mining-surveillance investigation POC. It combines a CesiumJS operations globe with a georeferenced 3D terrain workspace. Uploaded DEM/DSM elevation data is rendered as the analysis mesh; satellite and street imagery provide map context only. DEM comparison metrics are preliminary. Permits, e-TPs, alerts and the built-in terrain preview may be **simulated**; the app does not independently determine illegality.

The terrain workflow accepts single-band GeoTIFF DEM/DSM data only. LAS/LAZ point-cloud upload, processing and visualization are intentionally out of scope. The browser renders a compact georeferenced elevation grid in CesiumJS and can export the displayed surface as GLB.

## Run it (Docker, Windows + WSL2)

You need Docker Desktop (WSL2 backend) and the data share mapped as **Z:**. Copy `.env.example` to `.env` and replace its development placeholders with private secrets before starting Compose.

```powershell
cd C:\Users\12411\Desktop\Khanij-Drishti
powershell -ExecutionPolicy Bypass -File scripts\sync_data.ps1   # copies ~1 GB of records + PNGs to .\data
docker compose up --build
```

| What | Where |
|---|---|
| Landing page | http://localhost:8080 |
| Officer app | http://localhost:8080/app/ |
| API docs | http://localhost:8000/docs |
| PostGIS | `localhost:5432`, database/user `khanij`; set `POSTGRES_PASSWORD` in `.env` |
| MinIO Console | http://localhost:9001 (local-only; credentials are in `.env`) |

Keep `.env` private. The MinIO S3 endpoint is not published to the host; only the API container can reach it. The API loads sample data and applies additive PostGIS migrations on first start. To reload seeded sample tables, use `scripts\reset_demo.ps1`; asset/job tables are preserved.

**Demo in one command (WSL):** `./scripts/demo_up.sh` builds and starts the stack, seeds the Chandrapur change run and halt queue, smoke-checks every demo endpoint and saves executive reports to `data/demo/`. Use `--fresh` before a rehearsal to clear halts, cases and notices. `./scripts/backup_demo.sh` snapshots the database and object storage to `backups/`; `./scripts/restore_demo.sh backups/<stamp>` puts one back. The rehearsal checklist is `docs/rehearsal.md`.

## Phase 2: private source assets and persisted jobs

Compose now includes a private S3-compatible MinIO service with a persistent `miniodata` volume and a development console bound to `127.0.0.1`. It uses Chainguard's publicly pullable MinIO image because the upstream Docker Hub and Quay images are no longer anonymously available; the volume initializer sets the non-root image's data-directory ownership. The API `/health` endpoint checks database and object storage readiness, and Compose waits for the API before starting the web container. The API creates the configured bucket on startup. S3 credentials stay server-side; browser uploads go through FastAPI.

- `POST /assets` streams a GeoTIFF into private storage, computes SHA-256, records optional supplied metadata, and creates an ingest job.
- `POST /terrain/mesh` and `POST /terrain/analyze` retain original GeoTIFFs when processing succeeds and create PostGIS asset/job records. Processing is still synchronous; RabbitMQ is Phase 3.
- Upload responses reveal `asset_access_token` and `job_access_token` once; these are reusable bearer capabilities, so keep them private. Pass `X-Asset-Token` to `GET /assets/{asset_id}`, `GET /assets/{asset_id}/content`, or `DELETE /assets/{asset_id}`; pass `X-Job-Token` to `GET /jobs/{job_id}`. Only token hashes are stored. Direct bucket access is private.
- `ASSET_MAX_BYTES` defaults to 100 MiB per asset. `ASSET_RETENTION_DAYS` defaults to 365 days and is recorded as an expiry on each asset. Run `docker compose exec api python -m app.cleanup_assets` to manually delete expired source objects; schedule this command at the deployment layer. The named volume persists across container recreation but is not a backup, and backup/restore automation is still pending.

This POC has no user login or role-based authorization. Per-object capabilities restrict access in this prototype but are not a substitute for identity, audit policy, TLS, retention automation, or deployment security review. Replace all example secrets and configure backups before storing operational data.

From a WSL shell instead: mount the share once (`sudo mkdir -p /mnt/z && sudo mount -t drvfs Z: /mnt/z`), then `scripts/sync_data.sh` and `docker compose up --build`.

**Why copy the data?** Docker Desktop cannot see mapped network drives, so the app reads a local copy in `.\data`. Only the records and PNG images are copied, not the 26 GB of GeoTIFFs.

## Folder layout

```
api/            FastAPI + loader (Python 3.12)
  app/main.py     endpoints
  app/load.py     loads data into PostGIS
  app/schema.sql  tables
frontend/       React + TypeScript + CesiumJS web app (see frontend/README.md)
landing/        React + Three.js landing page, served at / by the web container
web/            old single-page placeholder, no longer used (safe to delete)
scripts/        sync_data, reset_demo
data/           local copy of the data pack (not in git)
DATA_CONTRACT.md  formats agreed between AI, backend and frontend
```

## Team

| Role | Owns |
|---|---|
| Senior Developer | database, API, rules engine, case files, notices, merges |
| Developer | React + CesiumJS app, dashboard, 3D twin, mobile view |
| AI Engineer | models M1–M6, writes outputs to `14_app_data/` per the data contract |

`main` always runs. One feature branch per task; the Senior Developer merges. Anything simulated carries a **Simulated** tag in the UI.

## DEM terrain workspace

The default **Operations** view shows AOIs, permits, alerts and satellite context. **Terrain studio** starts with a clearly labelled synthetic example; upload compatible before/after GeoTIFF DEMs in the survey panel to run preliminary change analysis. The API automatically reprojects inputs to a local metre-based UTM CRS and aligns pairs to their shared horizontal grid. This does not guarantee true feature co-registration or resolve unknown vertical units/datum. The app reports preliminary cut/fill estimates, changed area and threshold; it does not determine legality.

CesiumJS renders both the operations globe and terrain mesh. Terrain studio keeps the imagery globe visible when no DEM is loaded; the uploaded elevation grid—not basemap elevation—is the analysis surface. The default theme basemap uses Esri World Street Map in light mode and Esri World Dark Gray in dark mode, following the app theme toggle; Esri World Imagery remains available as a satellite option. Verify provider availability, terms and attribution before operational deployment. Set `VITE_TERRAIN_DEMO_ENABLED=false` in `frontend/.env.local` for Vite development, or in the Compose `.env` before building the web image, to hide the synthetic terrain fixture.

For offline conversion, install `api/requirements.txt` and run:

```bash
# Convert one GeoTIFF to a compact height grid for CesiumJS mesh rendering
python tools/dem_to_mesh.py --dem terrain.tif --out terrain.json

# Compare aligned before/after DEMs and write a mesh-ready change grid + metrics
python tools/dem_to_mesh.py --before before.tif --after after.tif --out change.json --min-change 0.10
```

The FastAPI endpoints are `POST /terrain/mesh` (one DEM) and `POST /terrain/analyze` (before/after pair). The frontend uses `/api/terrain/analyze`. The output GLB from the workspace is a visualization derivative; the source GeoTIFF remains the analytical input. No LAS/LAZ tools are included.

## AI models

Training, model files (`.pt`, `.onnx`), scores and limits: [`ai/README.md`](ai/README.md). The conda environment is
`conda env create -f ai/environment.yml`. If the data pack sits one level down (`data/Data`), set `DATA_DIR=./data/Data` in
`.env`. Host ports can be changed there too (`DB_PORT`, `API_PORT`, `WEB_PORT`, `RABBITMQ_MANAGEMENT_PORT`).
