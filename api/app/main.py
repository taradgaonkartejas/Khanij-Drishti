"""KhanijDrishti API (Jensen-vdia Energies hackathon POC). No login for the POC.

Interactive docs: http://localhost:8000/docs
"""
import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import date
from io import BytesIO
from typing import Optional
from urllib.parse import quote
from uuid import UUID

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import assets as asset_store
from .aois import AOIS
from .audit import lease_audit
from .reconcile import LeaseNotFound, RecordsUnavailable, verify_lease
from . import cases as case_flow
from . import before_after, land_ai, lease_alerts, lease_volume
from .terrain import TerrainInputError
from fastapi.responses import PlainTextResponse
from .change import DEFAULT_PARAMETERS as CHANGE_DEFAULTS
from .config import ASSET_MAX_BYTES, DATA_DIR, SYNTH_DIR, MINIO_BUCKET
from .db import feature_collection, one, pool, rows
from .migrations import apply_migrations
from .storage import AssetTooLarge, ObjectStoreError, ensure_bucket, get_object, safe_filename
from .queueing import JobEnvelope, publish_envelope


@asynccontextmanager
async def lifespan(_app):
    pool.open(wait=True, timeout=30)
    apply_migrations()
    _sync_reference_leases()
    last_error = None
    for attempt in range(30):
        try:
            ensure_bucket()
            break
        except Exception as exc:
            last_error = exc
            if attempt == 29:
                pool.close()
                raise RuntimeError("Private MinIO bucket initialization failed.") from last_error
            time.sleep(1)
    yield
    pool.close()


logger = logging.getLogger("khanijdrishti.api")


def _sync_reference_leases() -> None:
    """Refill reference_leases from app/reference_leases/ and 14_app_data/leases/. A bad file must not stop the API."""
    from .db import cursor
    from .lease_import import sync_real_leases, sync_reference_leases
    try:
        with cursor() as cur:
            n = sync_reference_leases(cur)
            m = sync_real_leases(cur)
        logger.info("reference leases loaded: %s (%s auditable as real leases)", n, m)
    except Exception:
        logger.exception("Could not load reference leases")

app = FastAPI(title="KhanijDrishti API", version="0.1.0", lifespan=lifespan,
              description="Mining and sand enforcement POC by Jensen-vdia Energies. "
                          "Records flagged simulated=true are SYNTHETIC.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class DemoJobRequest(BaseModel):
    simulate_retry: bool = False
    simulate_permanent_failure: bool = False
    simulate_slow: bool = False


# Images (quicklooks, figures, AI rasters) are served straight from the data folder.
if DATA_DIR.is_dir():
    app.mount("/files", StaticFiles(directory=DATA_DIR), name="files")


def _require_tiff(upload: UploadFile) -> str:
    filename = safe_filename(upload.filename)
    if not filename.lower().endswith((".tif", ".tiff")):
        raise HTTPException(415, "Upload a GeoTIFF (.tif or .tiff). LAS/LAZ point clouds are not supported.")
    return filename


async def _persist_job_sources(job_id: UUID, sources: list[tuple[str, UploadFile, bytes, dict]], asset_type: str):
    stored = []
    try:
        for ordinal, (role, upload, payload, metadata) in enumerate(sources):
            item = await run_in_threadpool(
                asset_store.store_asset_for_job, job_id, role, ordinal, BytesIO(payload),
                upload.filename, asset_type, metadata)
            stored.append(item)
    except AssetTooLarge as exc:
        await _purge_partial_sources(job_id, stored)
        await run_in_threadpool(asset_store.finish_job, job_id, "rejected", 100, {}, "asset_too_large", str(exc))
        raise HTTPException(413, str(exc)) from exc
    except ValueError as exc:
        await _purge_partial_sources(job_id, stored)
        await run_in_threadpool(asset_store.finish_job, job_id, "rejected", 100, {}, "invalid_asset", str(exc))
        raise HTTPException(422, str(exc)) from exc
    except ObjectStoreError as exc:
        await _purge_partial_sources(job_id, stored)
        await run_in_threadpool(asset_store.finish_job, job_id, "failed", 100, {}, "object_store_unavailable", str(exc))
        raise HTTPException(503, str(exc)) from exc
    except Exception:
        await _purge_partial_sources(job_id, stored)
        await run_in_threadpool(asset_store.finish_job, job_id, "failed", 100, {}, "asset_persistence_failed",
                                "Could not persist the uploaded source asset.")
        raise
    await run_in_threadpool(asset_store.finish_job, job_id, "processing", 45)
    return stored


async def _purge_partial_sources(job_id: UUID, stored: list[dict]):
    if stored:
        try:
            await run_in_threadpool(asset_store.purge_job_assets, job_id)
        except Exception:
            # Keep records for manual recovery rather than masking the primary ingest error.
            pass


def _where(filters: dict):
    """Turn {column: value} into an SQL WHERE with params; None values are skipped."""
    parts, params = [], []
    for col, val in filters.items():
        if val is None:
            continue
        if col.endswith("__ilike"):
            parts.append(f"{col[:-7]} ILIKE %s")
            params.append(f"%{val}%")
        elif col.endswith("__gt0"):
            parts.append(f"({col[:-5]} > 0) = %s")
            params.append(val)
        else:
            parts.append(f"{col} = %s")
            params.append(val)
    return (" AND ".join(parts) or "TRUE"), params


@app.post("/assets", summary="Store a private GeoTIFF source asset and create an ingest record")
async def upload_asset(
    file: UploadFile = File(..., description="GeoTIFF source asset"),
    asset_type: str = Form("dem", description="Asset classification: dem, dsm, imagery, or other"),
    metadata_json: str = Form("{}", description="Optional JSON metadata: AOI, acquisition date, CRS and vertical reference"),
):
    filename = _require_tiff(file)
    if asset_type not in {"dem", "dsm", "imagery", "other"}:
        raise HTTPException(422, "asset_type must be dem, dsm, imagery, or other.")
    try:
        metadata = json.loads(metadata_json)
        if not isinstance(metadata, dict) or len(metadata_json) > 16_384:
            raise ValueError
        if metadata.get("acquisition_date"):
            metadata["acquisition_date"] = date.fromisoformat(metadata["acquisition_date"]).isoformat()
        for key in ("aoi_id", "crs", "vertical_units", "vertical_datum"):
            if metadata.get(key) is not None and (not isinstance(metadata[key], str) or len(metadata[key]) > 200):
                raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(422, "metadata_json must be a small JSON object with a valid ISO acquisition_date.")

    job_id, job_token = await run_in_threadpool(asset_store.create_job, "asset.ingest", metadata)
    try:
        asset = await run_in_threadpool(
            asset_store.store_asset_for_job, job_id, "source", 0, file.file, filename, asset_type, metadata)
        await run_in_threadpool(asset_store.finish_job, job_id, "complete", 100,
                                {"asset_id": asset["asset_id"], "sha256": asset["sha256"]})
    except AssetTooLarge as exc:
        await run_in_threadpool(asset_store.finish_job, job_id, "rejected", 100, {}, "asset_too_large", str(exc))
        raise HTTPException(413, str(exc)) from exc
    except ValueError as exc:
        await run_in_threadpool(asset_store.finish_job, job_id, "rejected", 100, {}, "invalid_asset", str(exc))
        raise HTTPException(422, str(exc)) from exc
    except ObjectStoreError as exc:
        await run_in_threadpool(asset_store.finish_job, job_id, "failed", 100, {}, "object_store_unavailable", str(exc))
        raise HTTPException(503, str(exc)) from exc
    except Exception:
        await run_in_threadpool(asset_store.finish_job, job_id, "failed", 100, {}, "asset_persistence_failed",
                                "Could not persist the uploaded source asset.")
        raise
    return {
        "job_id": str(job_id), "job_access_token": job_token, "status": "complete",
        "asset": {key: value for key, value in asset.items() if key != "access_token"},
        "asset_access_token": asset["access_token"],
        "message": "Original GeoTIFF stored in private object storage; supplied metadata is unverified.",
    }


@app.get("/assets/{asset_id}", summary="Read private asset metadata using its bearer capability")
def asset_metadata(asset_id: UUID, asset_token: str | None = Header(None, alias="X-Asset-Token")):
    try:
        record = asset_store.get_asset(asset_id, asset_token)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    if not record:
        raise HTTPException(404, "Asset not found.")
    if record["deleted_at"] is not None:
        raise HTTPException(410, "Asset has been deleted.")
    return asset_store.public_asset(record)


@app.get("/assets/{asset_id}/content", summary="Download a private source object through the API")
def asset_content(asset_id: UUID, asset_token: str | None = Header(None, alias="X-Asset-Token")):
    try:
        record = asset_store.get_asset(asset_id, asset_token)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    if not record:
        raise HTTPException(404, "Asset not found.")
    if record["deleted_at"] is not None:
        raise HTTPException(410, "Asset has been deleted.")
    try:
        body = get_object(record["object_key"])
    except Exception as exc:
        raise HTTPException(503, "Private asset storage is temporarily unavailable.") from exc

    def chunks():
        try:
            while True:
                block = body.read(1024 * 1024)
                if not block:
                    break
                yield block
        finally:
            body.close()
            body.release_conn()

    name = safe_filename(record["original_filename"])
    disposition = f"attachment; filename=\"elevation.tif\"; filename*=UTF-8''{quote(name)}"
    return StreamingResponse(chunks(), media_type=record["media_type"], headers={
        "Content-Disposition": disposition,
        "Content-Length": str(record["size_bytes"]),
        "X-Content-SHA256": record["sha256"].strip(),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    })


@app.delete("/assets/{asset_id}", status_code=204, summary="Delete a private source object with its access capability")
def delete_asset(asset_id: UUID, asset_token: str | None = Header(None, alias="X-Asset-Token")):
    try:
        record = asset_store.get_asset(asset_id, asset_token)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    if not record:
        raise HTTPException(404, "Asset not found.")
    if record["deleted_at"] is None:
        try:
            asset_store.soft_delete_asset(record)
        except Exception as exc:
            raise HTTPException(503, "Could not delete the stored asset; retry later.") from exc
    return None


@app.post("/jobs/demo", status_code=202, summary="Queue a no-op worker job to verify async processing")
def queue_demo_job(request: DemoJobRequest | None = None):
    """Queue a harmless test job; it only updates its own job status and result summary."""
    simulate_retry = request.simulate_retry if request else False
    simulate_permanent_failure = request.simulate_permanent_failure if request else False
    simulate_slow = request.simulate_slow if request else False
    job_id, job_token = asset_store.create_job("demo.noop", {
        "simulate_retry": simulate_retry, "simulate_permanent_failure": simulate_permanent_failure,
        "simulate_slow": simulate_slow,
    })
    asset_store.finish_job(job_id, "queued", 0, {"message": "Waiting for a worker."})
    envelope = JobEnvelope.create(job_id, "demo.noop")
    try:
        publish_envelope(envelope)
    except Exception as exc:
        asset_store.finish_job(job_id, "failed", 100, {}, "queue_unavailable",
                               "RabbitMQ is unavailable; the demo job was not queued.")
        logger.exception("Could not publish demo job", extra={"job_id": str(job_id)})
        raise HTTPException(503, "Background worker queue is unavailable. Check RabbitMQ and retry.") from exc
    return {"job_id": str(job_id), "job_access_token": job_token, "status": "queued",
            "message": "Job queued. Poll its status using the returned capability token."}


@app.get("/jobs/{job_id}", summary="Read persisted ingest/processing status using its bearer capability")
def job_status(job_id: UUID, job_token: str | None = Header(None, alias="X-Job-Token")):
    try:
        job = asset_store.get_job(job_id, job_token)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    if not job:
        raise HTTPException(404, "Job not found.")
    return job


@app.post("/jobs/{job_id}/retry", status_code=202, summary="Retry a failed job using its bearer capability")
def retry_failed_job(job_id: UUID, job_token: str | None = Header(None, alias="X-Job-Token")):
    try:
        job_type = asset_store.reset_failed_job_for_retry(job_id, job_token)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not job_type:
        raise HTTPException(404, "Job not found.")
    try:
        publish_envelope(JobEnvelope.create(job_id, job_type))
    except Exception as exc:
        asset_store.finish_job(job_id, "failed", 100, {}, "queue_unavailable",
                               "The retry could not be published. Retry again when the worker queue is available.")
        logger.exception("Could not publish manual job retry", extra={"job_id": str(job_id)})
        raise HTTPException(503, "Background worker queue is unavailable; retry the request later.") from exc
    return {"job_id": str(job_id), "status": "queued", "message": "Job retry queued."}


@app.post("/jobs/{job_id}/cancel", summary="Cancel queued or active work using its bearer capability")
def cancel_job(job_id: UUID, job_token: str | None = Header(None, alias="X-Job-Token")):
    try:
        status = asset_store.request_job_cancellation(job_id, job_token)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not status:
        raise HTTPException(404, "Job not found.")
    return {"job_id": str(job_id), "status": status,
            "message": "Job cancelled." if status == "cancelled" else "Cancellation requested; worker will stop at a safe processing boundary."}


@app.post("/terrain/mesh", status_code=202, summary="Queue one DEM GeoTIFF for terrain mesh generation")
async def terrain_mesh(dem: UploadFile = File(..., description="Single elevation GeoTIFF")):
    """Persist one original DEM and queue a mesh preview without inferring change."""
    _require_tiff(dem)
    dem_bytes = await dem.read(ASSET_MAX_BYTES + 1)
    if len(dem_bytes) > ASSET_MAX_BYTES:
        raise HTTPException(413, f"DEM upload must be {ASSET_MAX_BYTES // (1024 * 1024)} MB or smaller.")
    job_id, job_token = await run_in_threadpool(asset_store.create_job, "terrain.mesh", {})
    sources = await _persist_job_sources(job_id, [("dem", dem, dem_bytes, {})], "dem")
    await run_in_threadpool(asset_store.finish_job, job_id, "queued", 5,
                            {"message": "Source raster stored; waiting for terrain worker."})
    try:
        await run_in_threadpool(publish_envelope, JobEnvelope.create(job_id, "terrain.mesh"))
    except Exception as exc:
        await run_in_threadpool(asset_store.finish_job, job_id, "failed", 100, {}, "queue_unavailable",
                                "Terrain mesh generation could not be queued. The source upload is retained.")
        logger.exception("Could not queue terrain mesh", extra={"job_id": str(job_id)})
        raise HTTPException(503, "Terrain worker queue is unavailable. The source upload was stored; retry the task.") from exc
    return {"job_id": str(job_id), "job_access_token": job_token, "status": "queued",
            "message": "Source raster stored privately. Terrain mesh generation is queued.",
            "source_assets": [{"role": "dem", **sources[0]}]}


@app.post("/terrain/analyze", status_code=202, summary="Queue two DEM GeoTIFFs for asynchronous terrain comparison")
async def terrain_analyze(
    before: UploadFile = File(..., description="Before-survey elevation GeoTIFF"),
    after: UploadFile = File(..., description="After-survey elevation GeoTIFF"),
    min_change_m: float = Form(0.1, ge=0, le=10),
):
    """Persist original GeoTIFFs, then queue a preliminary aligned cut/fill analysis."""
    _require_tiff(before)
    _require_tiff(after)
    before_bytes = await before.read(ASSET_MAX_BYTES + 1)
    after_bytes = await after.read(ASSET_MAX_BYTES + 1)
    if len(before_bytes) > ASSET_MAX_BYTES or len(after_bytes) > ASSET_MAX_BYTES:
        raise HTTPException(413, f"Each DEM upload must be {ASSET_MAX_BYTES // (1024 * 1024)} MB or smaller.")
    job_id, job_token = await run_in_threadpool(
        asset_store.create_job, "terrain.compare", {"min_change_m": min_change_m})
    sources = await _persist_job_sources(job_id, [
        ("before", before, before_bytes, {}), ("after", after, after_bytes, {})], "dem")
    await run_in_threadpool(asset_store.finish_job, job_id, "queued", 5,
                            {"message": "Source rasters stored; waiting for terrain worker."})
    try:
        await run_in_threadpool(publish_envelope, JobEnvelope.create(job_id, "terrain.compare"))
    except Exception as exc:
        await run_in_threadpool(asset_store.finish_job, job_id, "failed", 100, {}, "queue_unavailable",
                                "Terrain processing could not be queued. Source uploads are retained.")
        logger.exception("Could not queue terrain comparison", extra={"job_id": str(job_id)})
        raise HTTPException(503, "Terrain worker queue is unavailable. The source uploads were stored; retry the task.") from exc
    return {"job_id": str(job_id), "job_access_token": job_token, "status": "queued",
            "message": "Source rasters stored privately. Terrain comparison is queued.",
            "source_assets": [{"role": role, **source} for role, source in zip(("before", "after"), sources)]}


@app.post("/change/detect", status_code=202,
          summary="Queue a before/after Sentinel-2 scene pair for change detection (change.detect/1)")
async def change_detect(
    before: UploadFile = File(..., description="Earlier Sentinel-2 L2A GeoTIFF (B02,B03,B04,B08,B8A,B11,B12,SCL)"),
    after: UploadFile = File(..., description="Later Sentinel-2 L2A GeoTIFF of the same AOI"),
    aoi_id: str = Form(..., description="AOI id, e.g. CG_Korba_Gevra_coal"),
    before_date: Optional[date] = Form(None, description="Acquisition date of the before scene"),
    after_date: Optional[date] = Form(None, description="Acquisition date of the after scene"),
    dbsi_min: float = Form(CHANGE_DEFAULTS["dbsi_min"], ge=0, le=1),
    dndvi_max: float = Form(CHANGE_DEFAULTS["dndvi_max"], ge=-1, le=0),
    min_valid_fraction: float = Form(CHANGE_DEFAULTS["min_valid_fraction"], gt=0, le=1),
    min_area_m2: float = Form(CHANGE_DEFAULTS["min_area_m2"], ge=0, le=1_000_000),
    reflectance_offset: float = Form(CHANGE_DEFAULTS["reflectance_offset"], ge=-2000, le=0),
    method: str = Form("baseline", pattern="^(baseline|ai)$",
                       description="baseline = dBSI/dNDVI rule; ai = trained land model (new mine footprint)"),
):
    """Store both scenes privately (SHA-256), then queue the change worker. Poll /jobs/{id} and read
    /jobs/{id}/result for candidate polygons. Candidates are for officer review, not findings."""
    if aoi_id not in AOIS:
        raise HTTPException(422, f"Unknown AOI {aoi_id!r}.")
    if before_date and after_date and after_date <= before_date:
        raise HTTPException(422, "after_date must be later than before_date.")
    if method == "ai" and not land_ai.available():
        raise HTTPException(503, "The AI model file is not installed on this server. Use method=baseline.")
    _require_tiff(before)
    _require_tiff(after)
    before_bytes = await before.read(ASSET_MAX_BYTES + 1)
    after_bytes = await after.read(ASSET_MAX_BYTES + 1)
    if len(before_bytes) > ASSET_MAX_BYTES or len(after_bytes) > ASSET_MAX_BYTES:
        raise HTTPException(413, f"Each scene must be {ASSET_MAX_BYTES // (1024 * 1024)} MB or smaller.")
    detector = {"dbsi_min": dbsi_min, "dndvi_max": dndvi_max, "min_valid_fraction": min_valid_fraction,
                "min_area_m2": min_area_m2, "reflectance_offset": reflectance_offset, "method": method}
    job_id, job_token = await run_in_threadpool(
        asset_store.create_job, "change.detect", {"aoi_id": aoi_id, "detector": detector})
    sources = await _persist_job_sources(job_id, [
        ("before", before, before_bytes, {"aoi_id": aoi_id, "acquisition_date": before_date and before_date.isoformat()}),
        ("after", after, after_bytes, {"aoi_id": aoi_id, "acquisition_date": after_date and after_date.isoformat()}),
    ], "imagery")
    await run_in_threadpool(asset_store.finish_job, job_id, "queued", 5,
                            {"message": "Scenes stored; waiting for the change-detection worker."})
    try:
        await run_in_threadpool(publish_envelope, JobEnvelope.create(job_id, "change.detect"))
    except Exception as exc:
        await run_in_threadpool(asset_store.finish_job, job_id, "failed", 100, {}, "queue_unavailable",
                                "Change detection could not be queued. Source scenes are retained.")
        logger.exception("Could not queue change detection", extra={"job_id": str(job_id)})
        raise HTTPException(503, "Change worker queue is unavailable. The scenes were stored; retry the task.") from exc
    return {"job_id": str(job_id), "job_access_token": job_token, "status": "queued",
            "contract_version": "change.detect/1",
            "message": "Scenes stored privately. Change detection is queued.",
            "source_assets": [{"role": role, **source} for role, source in zip(("before", "after"), sources)]}


@app.get("/jobs/{job_id}/result", summary="Fetch a completed job result (terrain or change.detect) using its bearer capability")
def job_result(job_id: UUID, job_token: str | None = Header(None, alias="X-Job-Token")):
    try:
        result = asset_store.get_job_result(job_id, job_token)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Private derived-result storage is temporarily unavailable.") from exc
    if result is None:
        job = asset_store.get_job(job_id, job_token)
        if not job:
            raise HTTPException(404, "Job not found.")
        if job["status"] != "complete":
            raise HTTPException(409, "Job result is not ready yet.")
        raise HTTPException(404, "This job has no downloadable result.")
    return JSONResponse(result)


@app.get("/worker/status", summary="Report recent background-worker heartbeats")
def worker_status():
    state = one(
        """SELECT count(*) FILTER (WHERE status='online'
                      AND broker_connected AND last_seen_at >= now() - interval '30 seconds')::int
                     AS online_workers,
                  count(*) FILTER (WHERE status='online' AND last_seen_at >= now() - interval '30 seconds')::int
                     AS live_processes,
                  count(*) FILTER (WHERE status='online' AND broker_connected AND current_job_id IS NOT NULL
                                   AND last_seen_at >= now() - interval '30 seconds')::int AS active_jobs,
                  max(last_seen_at) AS last_seen_at
           FROM worker_heartbeats""")
    online = int(state["online_workers"] or 0)
    return {"status": "online" if online else "offline", "online_workers": online,
            "live_processes": int(state["live_processes"] or 0),
            "active_jobs": int(state["active_jobs"] or 0), "last_seen_at": state["last_seen_at"]}


@app.get("/health")
def health():
    r = one("SELECT (SELECT count(*) FROM alerts) AS alerts, (SELECT count(*) FROM permits) AS permits, "
            "(SELECT count(*) FROM leases) AS leases, "
            "(SELECT count(*) FROM layers) AS layers, postgis_version() AS postgis")
    try:
        ensure_bucket()
    except Exception as exc:
        raise HTTPException(503, "Private object storage is unavailable.") from exc
    return {"status": "ok", "object_storage": "ok", "asset_bucket": MINIO_BUCKET, **r}


@app.get("/aois", summary="The AOIs as polygons, with alert counts")
def aois():
    return feature_collection("""
        SELECT a.*, count(al.alert_id)::int AS alert_count,
               coalesce(sum(al.penalty_estimate_inr),0) AS penalty_inr
        FROM aois a LEFT JOIN alerts al ON al.aoi_id = a.aoi_id
        GROUP BY a.aoi_id""", order="ORDER BY aoi_id")


@app.get("/alerts", summary="Alert queue as GeoJSON points, highest penalty first")
def alerts(aoi: Optional[str] = None, district: Optional[str] = None, state: Optional[str] = None,
           status: Optional[str] = Query(None, description="substring, e.g. 'notice issued'"),
           mineral: Optional[str] = None,
           outside_permit: Optional[bool] = Query(None, description="true = at least one detection outside the permit"),
           limit: int = Query(500, le=5000)):
    where, params = _where({"aoi_id": aoi, "district": district, "state": state, "status__ilike": status,
                            "mineral": mineral, "outside_permit_detections__gt0": outside_permit})
    return feature_collection("SELECT * FROM alerts", where, params,
                              "ORDER BY penalty_estimate_inr DESC NULLS LAST", limit)


@app.get("/alerts/{alert_id}", summary="One alert with its permit, e-TP totals, monthly trips, evidence and notices")
def alert_detail(alert_id: str):
    fc = feature_collection("SELECT * FROM alerts", "alert_id = %s", [alert_id])
    if not fc["features"]:
        raise HTTPException(404, f"alert {alert_id} not found")
    feat = fc["features"][0]
    permit_id = feat["properties"]["permit_id"]
    permit = feature_collection("SELECT * FROM permits", "permit_id = %s", [permit_id])["features"]
    evidence_path = SYNTH_DIR / f"evidence_pack_{alert_id}.json"
    notices = sorted(p.name for p in (SYNTH_DIR / "notices").glob(f"{alert_id}_notice_*")) \
        if (SYNTH_DIR / "notices").is_dir() else []
    return {
        "alert": feat,
        "permit": permit[0] if permit else None,
        "etp_summary": _etp_summary(permit_id),
        "monthly": rows("SELECT month, trips, brass, night_trips, rapid_repeats FROM block_monthly "
                        "WHERE permit_id = %s ORDER BY month", (permit_id,)),
        "detections": feature_collection("SELECT * FROM detections", "permit_id = %s", [permit_id],
                                         "ORDER BY acq_time"),
        "evidence_pack": json.loads(evidence_path.read_text(encoding="utf-8")) if evidence_path.exists() else None,
        "notices": [{"file": n, "url": f"/files/11_synthetic_records/notices/{n}"} for n in notices],
    }


def _etp_summary(permit_id):
    return one("""
        SELECT count(*)::int AS passes, coalesce(sum(qty_brass),0) AS total_brass,
               count(*) FILTER (WHERE flag_night)::int AS night_passes,
               count(*) FILTER (WHERE flag_over_permit)::int AS over_permit_passes,
               count(*) FILTER (WHERE flag_rapid_repeat)::int AS rapid_repeat_passes,
               min(issue_ts) AS first_pass, max(issue_ts) AS last_pass
        FROM etp WHERE permit_id = %s""", (permit_id,))


@app.get("/permits", summary="Permit / lease polygons (SIMULATED)")
def permits(aoi: Optional[str] = None, district: Optional[str] = None, mineral: Optional[str] = None):
    where, params = _where({"aoi_id": aoi, "district": district, "mineral": mineral})
    return feature_collection("SELECT * FROM permits", where, params, "ORDER BY permit_id")


@app.get("/permits/{permit_id:path}", summary="One permit with e-TP summary and monthly trips")
def permit_detail(permit_id: str):
    fc = feature_collection("SELECT * FROM permits", "permit_id = %s", [permit_id])
    if not fc["features"]:
        raise HTTPException(404, f"permit {permit_id} not found")
    return {
        "permit": fc["features"][0],
        "etp_summary": _etp_summary(permit_id),
        "monthly": rows("SELECT month, trips, brass, night_trips, rapid_repeats FROM block_monthly "
                        "WHERE permit_id = %s ORDER BY month", (permit_id,)),
        "alerts": [r["alert_id"] for r in rows("SELECT alert_id FROM alerts WHERE permit_id=%s", (permit_id,))],
    }


@app.get("/reference-leases", summary="REAL lease outlines from published documents or a DGM export")
def reference_leases(aoi: Optional[str] = None, district: Optional[str] = None):
    """Outlines with their `boundary_quality`: surveyed, digitised, or published_extent (only the bounding
    latitude/longitude range is published, so the rectangle is larger than the lease). Reference only: the
    reconciliation and halt workflow runs on the SIMULATED leases."""
    where, params = _where({"aoi_id": aoi, "district": district})
    return feature_collection("SELECT * FROM reference_leases", where, params, "ORDER BY lease_id")


@app.get("/before-after", summary="Before/after evidence sites (photo, infrared, ground type, dug outlines)")
def before_after_sites():
    """From 14_app_data/before_after/index.json. Each image says whether it is SIMULATED; showcase sites carry a
    demo lease (district 'Showcase'), the others belong to a real lease."""
    return {"sites": before_after.sites(), "showcase_district": before_after.SHOWCASE}


@app.get("/before-after/files/{site}/{name}", summary="One before/after image")
def before_after_file(site: str, name: str):
    p = before_after.file_path(f"{site}/{name}")
    if p is None:
        raise HTTPException(404, "file not found")
    media = "image/png" if p.suffix == ".png" else "image/jpeg"
    return Response(content=p.read_bytes(), media_type=media, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/leases/{lease_id}/before-after", summary="The before/after evidence site for one lease, if any")
def lease_before_after(lease_id: str):
    site = before_after.site_for_lease(lease_id)
    if site is None:
        raise HTTPException(404, "no before/after site for this lease")
    return site


@app.get("/osm-mines", summary="REAL mine footprints from OpenStreetMap on a past date (not lease boundaries)")
def osm_mines(aoi: Optional[str] = None, district: Optional[str] = None,
              date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    """Reads 14_app_data/osm_mines/<aoi>/osm_mines_<date>.geojson (from ai/fetch_osm_mines.py). Without `date`, the
    latest snapshot. `reshaped_since` names the earliest snapshot in which the outline differed or was missing,
    so volunteers' edits between dates show where mapped digging grew. (c) OpenStreetMap contributors, ODbL."""
    feats, dates = [], set()
    for aoi_id, meta in AOIS.items():
        if (aoi and aoi_id != aoi) or (district and meta["district"].lower() != district.lower()):
            continue
        snaps = sorted((DATA_DIR / "14_app_data" / "osm_mines" / aoi_id).glob("osm_mines_*.geojson"))
        if not snaps:
            continue
        dates.update(p.stem[-10:] for p in snaps)
        pick = next((p for p in snaps if p.stem.endswith(date)), None) if date else snaps[-1]
        if pick is None:
            continue
        first = {f["properties"]["osm_id"]: f["geometry"]
                 for f in json.loads(snaps[0].read_text(encoding="utf-8"))["features"]}
        for f in json.loads(pick.read_text(encoding="utf-8"))["features"]:
            p = f["properties"]
            changed = pick != snaps[0] and first.get(p["osm_id"]) != f["geometry"]
            f["properties"] = {**p, "aoi_id": aoi_id, "reshaped_since": snaps[0].stem[-10:] if changed else None}
            feats.append(f)
    return {"type": "FeatureCollection", "features": feats, "dates": sorted(dates),
            "licence": "(c) OpenStreetMap contributors, ODbL 1.0",
            "caveat": "Volunteer-mapped mine footprints, not legal lease boundaries."}


@app.get("/leases", summary="Major-mineral mining lease polygons (SIMULATED)")
def leases(aoi: Optional[str] = None, district: Optional[str] = None, mineral: Optional[str] = None,
           scenario: Optional[str] = Query(None, description="planted scenario, e.g. outside_boundary"),
           active_on: Optional[date] = Query(None, description="only leases valid on this date")):
    where, params = _where({"aoi_id": aoi, "district": district, "mineral": mineral, "planted_scenario": scenario})
    if active_on:
        where += " AND %s BETWEEN valid_from AND valid_to"
        params = [*params, active_on]
    return feature_collection("SELECT * FROM leases", where, params, "ORDER BY lease_id")


@app.get("/lease-audit", summary="Lease boundary audit: change inside vs outside each lease, ranked (flow F2)")
def lease_audit_route(aoi: Optional[str] = None, district: Optional[str] = None,
                      job_id: Optional[UUID] = Query(None, description="one change.detect run; default latest per AOI"),
                      buffer_m: Optional[int] = Query(None, ge=10, le=5000,
                                                      description="outside ring width; default each lease's audit_buffer_m"),
                      min_outside_m2: float = Query(10000, ge=0, description="outside area that raises a flag"),
                      min_candidate_m2: float = Query(5000, ge=0, description="ignore smaller candidates")):
    return lease_audit(aoi, district, job_id, buffer_m, min_outside_m2, min_candidate_m2)


MONTH = r"^20\d\d-(0[1-9]|1[0-2])$"


class MeasuredVolume(BaseModel):
    volume_m3: float
    uncertainty_m3_1sigma: float = 0
    source: str = "caller-supplied volume"


class PermitVerifyRequest(BaseModel):
    lease_id: str
    start: str = "2024-01"
    end: str = "2025-12"
    measured: Optional[MeasuredVolume] = None


def _check_months(start: str, end: str) -> None:
    import re
    if not (re.match(MONTH, start) and re.match(MONTH, end)) or start > end:
        raise HTTPException(422, "start and end must be YYYY-MM months with start <= end.")


@app.get("/leases/{lease_id}/reconciliation",
         summary="Reconcile a lease: measured vs e-TP vs weighbridge vs MCDR vs quota, royalty at risk (SIMULATED)")
def lease_reconciliation(lease_id: str, start: str = "2024-01", end: str = "2025-12"):
    """Synchronous permits.verify/1 for screens; POST /permits/verify runs the same check as a job."""
    _check_months(start, end)
    try:
        return verify_lease(lease_id, start, end)
    except LeaseNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except RecordsUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/permits/verify", status_code=202, summary="Queue a permits.verify reconciliation job for one lease")
def queue_permits_verify(request: PermitVerifyRequest):
    _check_months(request.start, request.end)
    if not one("SELECT 1 AS ok FROM leases WHERE lease_id=%s", (request.lease_id,)):
        raise HTTPException(404, f"lease {request.lease_id} not found")
    params = request.model_dump()
    job_id, job_token = asset_store.create_job("permits.verify", params)
    asset_store.finish_job(job_id, "queued", 5, {"message": "Waiting for the reconciliation worker."})
    try:
        publish_envelope(JobEnvelope.create(job_id, "permits.verify"))
    except Exception as exc:
        asset_store.finish_job(job_id, "failed", 100, {}, "queue_unavailable", "Reconciliation could not be queued.")
        raise HTTPException(503, "Worker queue is unavailable. Check RabbitMQ and retry.") from exc
    return {"job_id": str(job_id), "job_access_token": job_token, "status": "queued",
            "contract_version": "permits.verify/1"}


# ---------------------------------------------------------------- Phase 7 (L6): risk, halts, cases, notices
class HaltDecision(BaseModel):
    decision: str
    officer: str
    reason: str


class CaseCreate(BaseModel):
    lease_id: str
    officer: str
    start: str = "2024-01"
    end: str = "2025-12"
    note: Optional[str] = None


class FactReview(BaseModel):
    officer: str
    approve: list[str] = []
    reject: list[str] = []
    note: Optional[str] = None


class DraftRequest(BaseModel):
    officer: str
    kind: str = "show_cause_notice"


class OfficerAction(BaseModel):
    officer: str


def _flow(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (case_flow.NotFound, LeaseNotFound) as exc:
        raise HTTPException(404, str(exc)) from exc
    except (case_flow.WorkflowError, RecordsUnavailable) as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/risk", summary="Explainable risk score for every lease, ranked (SIMULATED records)")
def risk_ranking(district: Optional[str] = None, aoi: Optional[str] = None,
                 start: str = "2024-01", end: str = "2025-12"):
    _check_months(start, end)
    ranked = case_flow.risk_ranking(district, aoi, start, end)
    return {"risk_version": "risk/1", "period": {"start": start, "end": end}, "count": len(ranked),
            "leases": ranked, "simulated": True}


@app.get("/leases/{lease_id}/risk", summary="Explainable risk score and quota state for one lease")
def lease_risk(lease_id: str, start: str = "2024-01", end: str = "2025-12"):
    _check_months(start, end)
    return _flow(case_flow.lease_risk, lease_id, start, end)


@app.post("/halt-recommendations/scan", summary="Raise halt recommendations for leases that meet the halt rule")
def halt_scan(district: Optional[str] = None, start: str = "2024-01", end: str = "2025-12"):
    _check_months(start, end)
    return case_flow.scan_halts(district, start, end)


@app.get("/halt-recommendations", summary="Halt recommendation queue (officer review)")
def halt_list(status: Optional[str] = Query(None, pattern="^(pending|approved|rejected)$")):
    return case_flow.list_halts(status)


@app.post("/halt-recommendations/{rec_id}/decision",
          summary="Officer approves or rejects a halt recommendation, with a reason")
def halt_decide(rec_id: UUID, body: HaltDecision):
    return _flow(case_flow.decide_halt, rec_id, body.decision, body.officer, body.reason)


class AlertAction(BaseModel):
    action: str
    actor: Optional[str] = None
    note: Optional[str] = None
    data: dict = Field(default_factory=dict)


@app.post("/lease-alerts/scan", summary="Raise a lease alert for each lease with change or a met halt rule")
def lease_alerts_scan(district: Optional[str] = None):
    return lease_alerts.scan(district)


@app.get("/lease-alerts", summary="Lease alerts by stage (each role's inbox is one stage; no role check)")
def lease_alerts_list(stage: Optional[str] = None, district: Optional[str] = None,
                      outcome: Optional[str] = Query(None, pattern="^(no_issue|order_issued)$")):
    return _flow(lease_alerts.list_alerts, stage, district, outcome)


@app.get("/lease-alerts/summary", summary="Collector's district summary: open alerts, royalty at risk, halts this month")
def lease_alerts_summary(district: Optional[str] = None):
    return _flow(lease_alerts.summary, district)


@app.get("/lease-alerts/{alert_id}", summary="One lease alert with its saved steps, field report and history")
def lease_alert_get(alert_id: str):
    return _flow(lease_alerts.get_alert, alert_id)


@app.post("/lease-alerts/{alert_id}/actions",
          summary="Start (opens the case), save a step or move the alert on (close, send_to_squad, submit_field, recommend_halt, "
                  "approve, return, confirm_closed, reopen)")
def lease_alert_act(alert_id: str, body: AlertAction):
    return _flow(lease_alerts.act, alert_id, body.action, body.actor, body.note, body.data)


@app.post("/lease-alerts/{alert_id}/photos", status_code=201,
          summary="Flying squad: add a field photo (JPEG/PNG, kept privately with its SHA-256 and GPS position)")
async def lease_alert_photo(alert_id: str, photo: UploadFile = File(...), taken_by: Optional[str] = Form(None),
                            lat: Optional[float] = Form(None), lon: Optional[float] = Form(None)):
    data = await photo.read(lease_alerts.PHOTO_MAX_BYTES + 1)
    try:
        return await run_in_threadpool(lease_alerts.add_photo, alert_id, data, photo.filename, taken_by, lat, lon)
    except case_flow.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except case_flow.WorkflowError as exc:
        raise HTTPException(409 if "only while" in str(exc) else 422, str(exc)) from exc
    except ObjectStoreError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/lease-alerts/{alert_id}/photos/{photo_id}", summary="One field photo")
def lease_alert_photo_get(alert_id: str, photo_id: str):
    data, media = _flow(lease_alerts.photo_bytes, alert_id, photo_id)
    return Response(content=data, media_type=media, headers={"Cache-Control": "private, max-age=3600"})


@app.post("/cases", status_code=201, summary="Open an enforcement case with a hashed evidence manifest")
def case_create(body: CaseCreate):
    _check_months(body.start, body.end)
    origin = {"type": "manual", "note": body.note} if body.note else {"type": "manual"}
    return _flow(case_flow.create_case, body.lease_id, body.officer, body.start, body.end, origin)


@app.get("/cases", summary="Enforcement cases")
def case_list(status: Optional[str] = None, lease_id: Optional[str] = None):
    return case_flow.list_cases(status, lease_id)


@app.get("/cases/{case_id}", summary="Case with facts, documents and audit trail")
def case_detail(case_id: str):
    return _flow(case_flow.get_case, case_id)


@app.get("/cases/{case_id}/manifest", summary="The frozen evidence manifest (its SHA-256 is on the case)")
def case_manifest(case_id: str):
    return _flow(case_flow.get_manifest, case_id)


@app.post("/cases/{case_id}/facts/review", summary="Officer approves or rejects proposed facts")
def case_facts_review(case_id: str, body: FactReview):
    return _flow(case_flow.review_facts, case_id, body.officer, body.approve, body.reject, body.note)


@app.post("/cases/{case_id}/documents", status_code=201,
          summary="Draft an English + Marathi show-cause notice or halt order from approved facts only")
def case_draft(case_id: str, body: DraftRequest):
    return _flow(case_flow.draft_documents, case_id, body.officer, body.kind)


@app.get("/cases/{case_id}/documents/{doc_id}", response_class=PlainTextResponse,
         summary="Document text (Markdown)")
def case_document(case_id: str, doc_id: UUID):
    text, doc = _flow(case_flow.document_text, case_id, doc_id)
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8",
                             headers={"X-Document-SHA256": doc["sha256"].strip(),
                                      "X-Document-Status": doc["status"]})


@app.post("/cases/{case_id}/documents/{doc_id}/approve",
          summary="Officer approves a draft for issue (the system never sends it)")
def case_document_approve(case_id: str, doc_id: UUID, body: OfficerAction):
    return _flow(case_flow.approve_document, case_id, doc_id, body.officer)


class DocumentEdit(BaseModel):
    officer: str
    text: str = Field(..., max_length=50_000)


@app.post("/cases/{case_id}/documents/{doc_id}/edit",
          summary="Save edited wording of a draft as a new draft (the old one is kept as superseded)")
def case_document_edit(case_id: str, doc_id: UUID, body: DocumentEdit):
    return _flow(case_flow.edit_document, case_id, doc_id, body.officer, body.text)


# ---------------------------------------------------------------- change review screens (Developer Block A)
class CandidateReview(BaseModel):
    officer: str
    decision: str
    note: Optional[str] = None


@app.get("/change-runs/latest", summary="Latest change run for an AOI, with overlay bounds and review counts")
def change_run_latest(aoi: str):
    from .audit import latest_run
    run = latest_run(aoi)
    if not run:
        raise HTTPException(404, f"no change run for {aoi} yet")
    return run


@app.get("/change-runs/{job_id}/overlay.png", summary="Change overlay (red = changed) for the review screen")
def change_run_overlay(job_id: UUID):
    """The overlay is derived from public Sentinel-2 imagery, so the dashboard may show it without the job token."""
    from .audit import overlay_object
    key = overlay_object(job_id)
    if not key:
        raise HTTPException(404, "this run has no overlay (it predates artifact storage; re-run change detection)")
    try:
        body = get_object(key)
    except Exception as exc:
        raise HTTPException(503, "Object storage is unavailable.") from exc
    try:
        data = body.read()
    finally:
        body.close()
        body.release_conn()
    return StreamingResponse(BytesIO(data), media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@app.get("/lease-audit/{lease_id}/candidates", summary="Change candidates touching a lease or its audit ring (GeoJSON)")
def lease_audit_candidates(lease_id: str, buffer_m: Optional[int] = Query(None, ge=50, le=5000)):
    from .audit import lease_candidates
    if not one("SELECT 1 AS ok FROM leases WHERE lease_id=%s", (lease_id,)):
        raise HTTPException(404, f"lease {lease_id} not found")
    return lease_candidates(lease_id, buffer_m)


@app.post("/change-runs/{job_id}/candidates/{candidate_id}/review",
          summary="Officer accepts or rejects a change candidate (a reason is required to reject)")
def change_candidate_review(job_id: UUID, candidate_id: str, body: CandidateReview):
    from .audit import review_candidate
    try:
        return review_candidate(job_id, candidate_id, body.officer, body.decision, body.note)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


# ---------------------------------------------------------------- Phase 8 (L5) environment, Phase 9 SAR layers
class ChecklistUpdate(BaseModel):
    officer: str
    status: str
    note: Optional[str] = None


@app.get("/leases/{lease_id}/environment",
         summary="L5 screening: change around the lease, EC/CTO records, EC-condition checklist (SIMULATED)")
def lease_environment(lease_id: str, start: str = "2024-01", end: str = "2025-12"):
    _check_months(start, end)
    try:
        return verify_lease(lease_id, start, end)["environment"]
    except LeaseNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except RecordsUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc


@app.put("/leases/{lease_id}/ec-checklist/{condition_id}", summary="Officer records the status of one EC condition")
def ec_checklist_update(lease_id: str, condition_id: str, body: ChecklistUpdate):
    from .environment import CONDITIONS
    if condition_id not in {c[0] for c in CONDITIONS}:
        raise HTTPException(404, f"unknown condition {condition_id}")
    if body.status not in ("complied", "not_complied", "partly_complied", "not_verified"):
        raise HTTPException(422, "status must be complied, not_complied, partly_complied or not_verified.")
    if not body.officer.strip():
        raise HTTPException(409, "An officer name is required.")
    if not one("SELECT 1 AS ok FROM leases WHERE lease_id=%s", (lease_id,)):
        raise HTTPException(404, f"lease {lease_id} not found")
    from psycopg.types.json import Jsonb
    from .db import cursor
    with cursor() as cur:
        cur.execute("""INSERT INTO ec_checklist (lease_id, condition_id, status, note, officer)
                       VALUES (%s,%s,%s,%s,%s) ON CONFLICT (lease_id, condition_id) DO UPDATE
                       SET status=EXCLUDED.status, note=EXCLUDED.note, officer=EXCLUDED.officer, updated_at=now()""",
                    (lease_id, condition_id, body.status, body.note, body.officer.strip()))
        cur.execute("""INSERT INTO audit_log (actor, entity, entity_id, action, detail)
                       VALUES (%s,'ec_checklist',%s,'updated',%s)""",
                    (body.officer.strip(), lease_id, Jsonb({"condition_id": condition_id, "status": body.status,
                                                            "note": body.note})))
    return next(c for c in lease_environment(lease_id)["checklist"] if c["condition_id"] == condition_id)


SAR_PRODUCTS = {
    "activity_heatmap": "Share of Sentinel-1 dates with a strong backscatter change per pixel: where something keeps "
                        "changing (machinery, stockpiles, pit faces, river bars).",
    "max_change_heatmap": "Largest backscatter change between any two dates (dB): one-off events stand out.",
    "monsoon_minus_dry_dB": "Mean monsoon minus mean dry-season backscatter (dB): water and wet sand darken, "
                            "so seasonal river change dominates.",
    "s1_VV_dB": "One Sentinel-1 date, VV backscatter in dB: bright = rough or metal surfaces (machinery, rubble), "
                "dark = smooth or wet (water, wet sand).",
    "s1_RGB_VV-VH-ratio": "One Sentinel-1 date as a VV / VH / ratio colour composite: helps tell vegetation from "
                          "bare ground and water.",
}
SAR_CAVEAT = ("PRELIMINARY. Precomputed Sentinel-1 GRD figures, not yet from the Phase 9 calibrated, terrain-corrected "
              "pipeline. Backscatter change shows that the surface or its moisture changed; it does not show what "
              "changed, who changed it, or whether it was illegal. Water and radar layover/shadow can mimic activity.")


@app.get("/sar/layers", summary="Precomputed Sentinel-1 activity and log-ratio layers (preliminary)")
def sar_layers(aoi: Optional[str] = None):
    where, params = _where({"aoi_id": aoi})
    out = []
    for r in rows(f"""SELECT * FROM layers WHERE {where} AND (kind LIKE 's1\\_%%' OR kind = 'figure_s1'
                       OR kind LIKE 'sar%%') ORDER BY aoi_id, kind, acq_date NULLS LAST""", params):
        product = next((k for k in SAR_PRODUCTS if r["layer_id"].endswith(k) or r["kind"] == k), None)
        out.append({**r, "url": "/files/" + r["path"], "product": product or r["kind"],
                    "explanation": SAR_PRODUCTS.get(product) if product else None,
                    "georeferenced": bool(r["overlay"]), "preliminary": True})
    return {"layers": out, "count": len(out), "preliminary": True, "caveat": SAR_CAVEAT}


@app.get("/reports/executive", summary="Executive report PDF for a district and period (flow F7, SIMULATED data)")
def executive_report(district: Optional[str] = None, start: str = "2024-01", end: str = "2025-12",
                     format: str = Query("pdf", pattern="^(pdf|json)$")):
    from . import report
    _check_months(start, end)
    if format == "json":
        return report.build_report_data(district, start, end)
    try:
        pdf, sha, _key = report.generate(district, start, end)
    except ObjectStoreError as exc:
        raise HTTPException(503, "Report could not be stored. Check MinIO and retry.") from exc
    name = f"khanij-drishti-{(district or 'all').lower()}-{start}-{end}.pdf"
    return StreamingResponse(BytesIO(pdf), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{name}"',
                                      "X-Report-SHA256": sha})


@app.get("/audit/{entity_id}", summary="Audit trail for a case or halt recommendation")
def audit_log(entity_id: str):
    return case_flow.audit_trail(entity_id)


@app.get("/leases/{lease_id}", summary="One major-mineral lease with its audit buffer ring (SIMULATED)")
def lease_detail(lease_id: str):
    fc = feature_collection("SELECT * FROM leases", "lease_id = %s", [lease_id])
    if not fc["features"]:
        raise HTTPException(404, f"lease {lease_id} not found")
    ring = one("""SELECT ST_AsGeoJSON(ST_Difference(
                      ST_Buffer(geom::geography, audit_buffer_m)::geometry,
                          (SELECT ST_Union(o.geom) FROM leases o WHERE o.aoi_id = l.aoi_id AND o.simulated = l.simulated)), 6)::json AS geometry
                  FROM leases l WHERE lease_id = %s""", (lease_id,))
    return {"lease": fc["features"][0], "audit_buffer": {"type": "Feature", "geometry": ring["geometry"],
                                                       "properties": {"lease_id": lease_id, "simulated": True}}}


def _lease_and_ring(lease_id: str) -> tuple[dict, dict]:
    try:
        return lease_volume.lease_with_ring(lease_id)
    except LeaseNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except RecordsUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/leases/{lease_id}/dems", summary="Elevation models for a lease: stored global DEMs and uploaded surveys, oldest first")
def lease_dems(lease_id: str):
    lease, _ = _lease_and_ring(lease_id)
    return {"lease_id": lease_id, "aoi_id": lease["properties"].get("aoi_id"),
            "dems": lease_volume.available_dems(lease), "vintage_note": lease_volume.VINTAGE_NOTE}


@app.post("/leases/{lease_id}/survey-dems", status_code=201, summary="Upload a survey DEM for one lease (kept privately in MinIO)")
async def upload_survey_dem(lease_id: str, dem: UploadFile = File(..., description="Survey elevation GeoTIFF"),
                            survey_date: date = Form(..., description="Date the survey was flown or measured"),
                            officer: str = Form(...), vertical_datum: Optional[str] = Form(None)):
    if not officer.strip():
        raise HTTPException(422, "Officer name is required.")
    if survey_date > date.today():
        raise HTTPException(422, "Survey date cannot be in the future.")
    lease, _ = _lease_and_ring(lease_id)
    _require_tiff(dem)
    data = await dem.read(ASSET_MAX_BYTES + 1)
    if len(data) > ASSET_MAX_BYTES:
        raise HTTPException(413, f"DEM upload must be {ASSET_MAX_BYTES // (1024 * 1024)} MB or smaller.")
    try:
        raster = await run_in_threadpool(lease_volume.check_survey_dem, lease, data)
        stored = await run_in_threadpool(asset_store.store_lease_dem, BytesIO(data), dem.filename, lease_id,
                                         lease["properties"].get("aoi_id"), survey_date.isoformat(),
                                         officer.strip(), raster, vertical_datum)
    except (lease_volume.VolumeError, TerrainInputError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except ObjectStoreError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {**stored, "name": f"{lease_volume.SURVEY_PREFIX}{stored['asset_id']}", "survey_date": survey_date.isoformat()}


@app.delete("/leases/{lease_id}/survey-dems/{asset_id}", summary="Delete an uploaded survey DEM that no case fact uses")
def delete_survey_dem(lease_id: str, asset_id: UUID):
    name = f"{lease_volume.SURVEY_PREFIX}{asset_id}"
    used = one("""SELECT case_id, fact_id FROM case_facts WHERE kind='terrain_volume'
                  AND (data->>'before' = %s OR data->>'after' = %s) LIMIT 1""", (name, name))
    if used:
        raise HTTPException(409, f"{used['case_id']} fact {used['fact_id']} uses this DEM as evidence; it cannot be deleted.")
    if not asset_store.delete_lease_dem(lease_id, asset_id):
        raise HTTPException(404, "Survey DEM not found for this lease.")
    forgotten = lease_volume.forget_runs_using(lease_id, name)
    return {"deleted": str(asset_id), "saved_results_removed": forgotten}


class LeaseVolumeBody(BaseModel):
    before: str
    after: str
    min_change_m: Optional[float] = None
    force: bool = False          # measure again even if a saved result exists
    officer: Optional[str] = None


@app.get("/leases/{lease_id}/volume-runs", summary="Saved volume results for a lease, newest first")
def lease_volume_runs(lease_id: str):
    _lease_and_ring(lease_id)
    return {"lease_id": lease_id, "runs": lease_volume.list_runs(lease_id)}


@app.get("/leases/{lease_id}/volume-runs/{run_id}", summary="One saved volume result (full payload)")
def lease_volume_saved(lease_id: str, run_id: UUID):
    result = lease_volume.get_run(lease_id, str(run_id))
    if not result:
        raise HTTPException(404, "Saved volume result not found.")
    return result


@app.post("/leases/{lease_id}/volume", summary="Cut/fill inside a lease and its audit ring (synchronous; reuses a saved result)")
def lease_volume_run(lease_id: str, body: LeaseVolumeBody):
    if not body.force:
        saved = lease_volume.find_run(lease_id, body.before, body.after, body.min_change_m)
        if saved:
            return saved
    lease, ring = _lease_and_ring(lease_id)
    try:
        result = lease_volume.lease_volume(lease, ring, body.before, body.after, body.min_change_m)
    except (lease_volume.VolumeError, TerrainInputError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return lease_volume.save_run(result, body.min_change_m, body.officer)


@app.post("/leases/{lease_id}/volume-jobs", status_code=202, summary="Queue lease.volume on the worker; poll /jobs/{id}")
def lease_volume_job(lease_id: str, body: LeaseVolumeBody):
    if not body.force:
        saved = lease_volume.find_run(lease_id, body.before, body.after, body.min_change_m)
        if saved:  # already measured: no job, return the saved result
            return JSONResponse({"cached": True, "result": saved}, status_code=200)
    lease, _ = _lease_and_ring(lease_id)
    names = {d["name"] for d in lease_volume.available_dems(lease)}
    missing = [n for n in (body.before, body.after) if n not in names]
    if missing:
        raise HTTPException(422, f"Unknown elevation model for this lease: {missing[0]}")
    params = {"lease_id": lease_id, **body.model_dump(exclude={"force"})}
    job_id, job_token = asset_store.create_job("lease.volume", params)
    asset_store.finish_job(job_id, "queued", 5, {"message": "Waiting for the terrain worker."})
    try:
        publish_envelope(JobEnvelope.create(job_id, "lease.volume"))
    except Exception as exc:
        asset_store.finish_job(job_id, "failed", 100, {}, "queue_unavailable", "Volume job could not be queued.")
        raise HTTPException(503, "Worker queue is unavailable.") from exc
    return {"job_id": str(job_id), "job_access_token": job_token, "status": "queued", "volume_version": lease_volume.VOLUME_VERSION}


class TerrainFactBody(LeaseVolumeBody):
    officer: str


@app.post("/cases/{case_id}/facts/terrain", summary="Recompute a lease volume and add it to a case as a proposed fact")
def case_terrain_fact(case_id: str, body: TerrainFactBody):
    case = _flow(case_flow.get_case, case_id)
    volume = lease_volume.find_run(case["lease_id"], body.before, body.after, body.min_change_m)
    if not volume:  # never trust client numbers: use the server's saved result or measure now
        lease, ring = _lease_and_ring(case["lease_id"])
        try:
            volume = lease_volume.lease_volume(lease, ring, body.before, body.after, body.min_change_m)
        except (lease_volume.VolumeError, TerrainInputError) as exc:
            raise HTTPException(422, str(exc)) from exc
        volume = lease_volume.save_run(volume, body.min_change_m, body.officer)
    volume = {k: v for k, v in volume.items() if k != "saved"}
    return _flow(case_flow.add_terrain_fact, case_id, body.officer, volume)


@app.get("/cases/{case_id}/facts/{fact_id}/evidence", summary="Download the evidence file behind a case fact")
def case_fact_evidence(case_id: str, fact_id: str):
    payload, sha = _flow(case_flow.fact_evidence, case_id, fact_id)
    return Response(payload, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="{case_id}_{fact_id}_evidence.json"', "X-Evidence-SHA256": sha})


@app.get("/detections", summary="Machine / boat detections as GeoJSON points")
def detections(aoi: Optional[str] = None, permit_id: Optional[str] = None, cls: Optional[str] = None,
               night: Optional[bool] = None, inside_permit: Optional[bool] = None,
               limit: int = Query(2000, le=10000)):
    where, params = _where({"aoi_id": aoi, "permit_id": permit_id, "cls": cls, "night": night,
                            "inside_permit": inside_permit})
    return feature_collection("SELECT * FROM detections", where, params, "ORDER BY acq_time", limit)


@app.get("/etp", summary="e-Transit Passes (SIMULATED)")
def etp(permit_id: Optional[str] = None, district: Optional[str] = None,
        flag: Optional[str] = Query(None, pattern="^(night|over_permit|rapid_repeat)$"),
        limit: int = Query(500, le=5000), offset: int = 0):
    where, params = _where({"permit_id": permit_id, "district": district})
    if flag:
        where += f" AND flag_{flag}"
    return rows(f"SELECT * FROM etp WHERE {where} ORDER BY issue_ts LIMIT %s OFFSET %s", (*params, limit, offset))


@app.get("/layers", summary="Images for the map (overlay=true) and side panels (overlay=false)")
def layers(aoi: Optional[str] = None, kind: Optional[str] = None, overlay: Optional[bool] = None):
    where, params = _where({"aoi_id": aoi, "kind": kind, "overlay": overlay})
    out = rows(f"SELECT * FROM layers WHERE {where} ORDER BY aoi_id, kind, acq_date NULLS LAST", params)
    for r in out:
        r["url"] = "/files/" + r["path"]
    return out


@app.get("/kpis", summary="Dashboard KPI tiles, computed live from the database")
def kpis(district: Optional[str] = None):
    where, params = _where({"district": district})
    k = one(f"""
        SELECT count(*)::int AS alerts_total,
               count(*) FILTER (WHERE status ILIKE 'verified%%')::int AS alerts_verified,
               count(*) FILTER (WHERE status ILIKE '%%notice issued%%')::int AS notices_issued,
               coalesce(sum(penalty_estimate_inr),0) AS penalty_inr,
               coalesce(sum(excess_volume_m3),0) AS excess_volume_m3,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY notice_issued - activity_detected)
                   AS median_days_activity_to_notice
        FROM alerts WHERE {where}""", params)
    t = one("SELECT count(*)::int AS mss_triggers, avg(inspected::int) AS mss_inspected_share FROM mss_triggers")
    k["verified_share"] = round(k["alerts_verified"] / k["alerts_total"], 3) if k["alerts_total"] else None
    return {**k, **t, "simulated": True}


@app.get("/triggers/summary", summary="National MSS triggers by state (SIMULATED)")
def triggers_summary():
    return rows("""SELECT state, count(*)::int AS triggers, count(*) FILTER (WHERE inspected)::int AS inspected,
                          round(avg(inspected::int)::numeric, 3) AS inspected_share
                   FROM mss_triggers GROUP BY state ORDER BY triggers DESC""")
