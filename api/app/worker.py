"""RabbitMQ worker: demo, terrain mesh/compare, change.detect, permits.verify and lease.volume jobs."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from dataclasses import replace
from uuid import UUID

import pika

from . import assets
from .audit import store_change_run
from .change import ChangeInputError, detect_change_with_rasters, validate_change_result
from .config import RABBITMQ_URL
from .reconcile import LeaseNotFound, RecordsUnavailable, verify_lease
from .db import pool
from .queueing import DEAD_EXCHANGE, JobEnvelope, MAIN_QUEUE, declare_topology, publish_envelope
from .storage import get_object
from .terrain import TerrainInputError, analyze_dem_pair, build_dem_surface

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("khanijdrishti.worker")
WORKER_NAME = os.environ.get("WORKER_NAME", socket.gethostname())
JOB_TIMEOUT_SECONDS = max(60, int(os.environ.get("JOB_TIMEOUT_SECONDS", "900")))
DEMO_TIMEOUT_SECONDS = max(10, int(os.environ.get("DEMO_TIMEOUT_SECONDS", "90")))


class JobTimedOut(Exception):
    """Raised when a job exceeds its configured cooperative execution deadline."""


class JobCancelled(Exception):
    """Raised when an active job has received a cooperative cancellation request."""


_worker_state_lock = threading.Lock()
_current_job_id: str | None = None
_broker_connected = False


def _set_broker_connected(connected: bool) -> None:
    global _broker_connected
    with _worker_state_lock:
        _broker_connected = connected


def _set_current_job(job_id: str | None) -> None:
    global _current_job_id
    with _worker_state_lock:
        _current_job_id = job_id


def record_worker_heartbeat(status: str = "online") -> None:
    with _worker_state_lock:
        current_job = _current_job_id
        broker_connected = _broker_connected
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO worker_heartbeats
                 (worker_name, status, current_job_id, broker_connected, started_at, last_seen_at)
               VALUES (%s,%s,%s,%s,now(),now())
               ON CONFLICT (worker_name) DO UPDATE SET status=EXCLUDED.status,
                 current_job_id=EXCLUDED.current_job_id, broker_connected=EXCLUDED.broker_connected,
                 last_seen_at=now()""",
            (WORKER_NAME, status, uuid.UUID(current_job) if current_job else None, broker_connected),
        )


def _worker_heartbeat_loop(stop: threading.Event) -> None:
    while not stop.wait(10):
        try:
            record_worker_heartbeat()
        except Exception:
            logger.exception("Worker heartbeat update failed")


def claim_job(job_id: str, job_type: str) -> dict | None:
    """Atomically claim only queued work; duplicate deliveries become harmless no-ops."""
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE processing_jobs SET status='validating', progress=10,
                   attempt_count=attempt_count+1, worker_name=%s,
                   last_heartbeat_at=now(), execution_deadline_at=now() + (%s * interval '1 second'),
                   updated_at=now()
               WHERE job_id=%s AND job_type=%s
                 AND (status='queued' OR (status IN ('validating','processing')
                      AND COALESCE(last_heartbeat_at, updated_at) < now() - interval '60 seconds'))
               RETURNING attempt_count, max_attempts, parameters""",
            (WORKER_NAME, DEMO_TIMEOUT_SECONDS if job_type == "demo.noop" else JOB_TIMEOUT_SECONDS,
             uuid.UUID(job_id), job_type),
        )
        return cur.fetchone()


def get_job_state(job_id: str) -> str | None:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT status FROM processing_jobs WHERE job_id=%s", (uuid.UUID(job_id),))
        row = cur.fetchone()
        return row["status"] if row else None


def get_job_control_state(job_id: str) -> dict | None:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT cancel_requested_at IS NOT NULL AS requested,
                      execution_deadline_at <= now() AS timed_out
               FROM processing_jobs WHERE job_id=%s""", (uuid.UUID(job_id),))
        return cur.fetchone()


def check_cancelled(job_id: str) -> None:
    state = get_job_control_state(job_id)
    if not state:
        raise RuntimeError("The job record disappeared during processing.")
    if state["requested"]:
        raise JobCancelled("Job cancelled by requester.")
    if state["timed_out"]:
        raise JobTimedOut("The job exceeded its configured execution time limit.")


def touch_heartbeat(job_id: str) -> None:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE processing_jobs SET last_heartbeat_at=now()
               WHERE job_id=%s AND status IN ('validating','processing')""",
            (uuid.UUID(job_id),),
        )


def _heartbeat_loop(job_id: str, stop: threading.Event) -> None:
    while not stop.wait(10):
        try:
            touch_heartbeat(job_id)
        except Exception:
            logger.exception("Could not update worker heartbeat", extra={"job_id": job_id})


def update_progress(job_id: str, progress: int, status: str = "processing") -> None:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE processing_jobs SET status=%s, progress=%s,
                   last_heartbeat_at=now(), updated_at=now()
               WHERE job_id=%s AND status IN ('validating','processing')""",
            (status, progress, uuid.UUID(job_id)),
        )


def retry_job(job_id: str, error: str) -> None:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE processing_jobs SET status='queued', progress=5,
                   error_code='worker_retry', error_message=%s, cancel_requested_at=NULL,
                   execution_deadline_at=NULL, last_heartbeat_at=now(), updated_at=now()
               WHERE job_id=%s AND status IN ('validating','processing')""",
            (error[:1000], uuid.UUID(job_id)),
        )


def _read_private_object(object_key: str) -> bytes:
    body = get_object(object_key)
    try:
        return body.read()
    finally:
        body.close()
        body.release_conn()


def run_terrain_mesh(envelope: JobEnvelope) -> None:
    job_id = UUID(envelope.job_id)
    sources = assets.get_job_source_objects(job_id)
    if "dem" not in sources:
        raise TerrainInputError("The job is missing its persisted source raster.")
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 25, "validating")
    dem = _read_private_object(sources["dem"])
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 55)
    result = build_dem_surface(dem)
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 85)
    assets.store_job_result(job_id, result)
    check_cancelled(envelope.job_id)
    assets.update_job_asset_status(job_id, "validated")
    metrics = result.get("metrics", {})
    assets.finish_job(job_id, "complete", 100, {
        "crs": result.get("crs"), "valid_cells": metrics.get("valid_cells"),
        "quality": result.get("quality"), "provenance": result.get("provenance"),
        "result_available": True,
    })
    logger.info("Terrain mesh completed", extra={"job_id": envelope.job_id,
                "message_id": envelope.message_id})


def run_terrain_compare(envelope: JobEnvelope, parameters: dict) -> None:
    job_id = UUID(envelope.job_id)
    sources = assets.get_job_source_objects(job_id)
    if not {"before", "after"}.issubset(sources):
        raise TerrainInputError("The job is missing one or both persisted source rasters.")
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 25, "validating")
    before = _read_private_object(sources["before"])
    after = _read_private_object(sources["after"])
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 45)
    result = analyze_dem_pair(before, after, float(parameters.get("min_change_m", 0.1)))
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 85)
    assets.store_job_result(job_id, result)
    check_cancelled(envelope.job_id)
    assets.update_job_asset_status(job_id, "validated")
    metrics = result.get("metrics", {})
    assets.finish_job(job_id, "complete", 100, {
        "crs": result.get("crs"), "valid_cells": metrics.get("valid_cells"),
        "potential_removed_m3": metrics.get("potential_removed_m3"),
        "potential_fill_m3": metrics.get("potential_fill_m3"),
        "quality": result.get("quality"), "provenance": result.get("provenance"),
        "result_available": True,
    })
    logger.info("Terrain comparison completed", extra={"job_id": envelope.job_id,
                "message_id": envelope.message_id})


def run_change_detect(envelope: JobEnvelope, parameters: dict) -> None:
    """change.detect/1: before/after Sentinel-2 scenes from MinIO -> candidate change polygons."""
    job_id = UUID(envelope.job_id)
    sources = assets.get_job_source_objects(job_id)
    if not {"before", "after"}.issubset(sources):
        raise ChangeInputError("The job is missing one or both persisted source scenes.")
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 20, "validating")
    before = _read_private_object(sources["before"])
    after = _read_private_object(sources["after"])
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 40)
    sources_meta = assets.get_job_source_metadata(job_id)
    result, rasters = detect_change_with_rasters(before, after, parameters.get("detector"),
                                                 parameters.get("aoi_id"), sources_meta)
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 70)
    # Lineage: every derived file names the source scene hashes and the method that produced it.
    lineage = {"job_id": envelope.job_id, "aoi_id": result["aoi_id"], "method": result["method"]["name"],
               "method_version": result["method"]["version"], "contract_version": result["contract_version"],
               "sources": {role: meta.get("sha256") for role, meta in sources_meta.items()}}
    extensions = {"image/tiff": "tif", "image/png": "png"}
    for name, (payload, media_type, meta) in rasters.items():
        result["artifacts"][name] = {
            **assets.store_derived_asset(job_id, f"output:{name}", f"{name}.{extensions[media_type]}", payload,
                                         media_type, {**meta, **lineage, "aoi_id": result["aoi_id"]}),
            **meta}
    validate_change_result(result)
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 85)
    assets.store_job_result(job_id, result)
    store_change_run(job_id, result)
    check_cancelled(envelope.job_id)
    assets.update_job_asset_status(job_id, "validated")
    assets.finish_job(job_id, "complete", 100, {
        "contract_version": result["contract_version"], "aoi_id": result["aoi_id"],
        "method": {k: result["method"][k] for k in ("name", "version")},
        **result["summary"], "warnings": result["warnings"], "result_available": True,
    })
    logger.info("Change detection completed", extra={"job_id": envelope.job_id,
                "message_id": envelope.message_id})


def run_permits_verify(envelope: JobEnvelope, parameters: dict) -> None:
    """permits.verify/1: reconcile one lease against e-TP, weighbridge, MCDR, quota and surveys."""
    job_id = UUID(envelope.job_id)
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 30, "processing")
    result = verify_lease(parameters["lease_id"], parameters["start"], parameters["end"], parameters.get("measured"))
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 85)
    assets.store_job_result(job_id, result)
    assets.finish_job(job_id, "complete", 100, {
        "contract_version": result["contract_version"], "lease_id": result["lease"]["lease_id"],
        "period": result["period"], "flags": result["flags"], "quota_state": result["quota_state"],
        "royalty_at_risk_inr": result["royalty"]["royalty_at_risk_inr"], "result_available": True,
    })
    logger.info("Permit verification completed", extra={"job_id": envelope.job_id})


def run_lease_volume(envelope: JobEnvelope, parameters: dict) -> None:
    """lease.volume/1: cut and fill inside a lease and its audit ring from two DEMs (stored or survey)."""
    from . import lease_volume
    job_id = UUID(envelope.job_id)
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 20, "processing")
    lease, ring = lease_volume.lease_with_ring(parameters["lease_id"])
    try:
        result = lease_volume.lease_volume(lease, ring, parameters["before"], parameters["after"],
                                           parameters.get("min_change_m"))
    except lease_volume.VolumeError as exc:
        raise TerrainInputError(str(exc)) from exc
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 85)
    result = lease_volume.save_run(result, parameters.get("min_change_m"), parameters.get("officer"))
    assets.store_job_result(job_id, result)
    assets.finish_job(job_id, "complete", 100, {
        "volume_version": result["volume_version"], "lease_id": result["lease_id"],
        "lease_cut_m3": result["zones"]["lease"]["cut_m3"], "ring_cut_m3": result["zones"]["ring"]["cut_m3"],
        "result_available": True,
    })
    logger.info("Lease volume completed", extra={"job_id": envelope.job_id})


def run_demo_job(envelope: JobEnvelope, attempt: int, parameters: dict) -> None:
    if envelope.job_type != "demo.noop":
        raise ValueError(f"Unsupported worker job type: {envelope.job_type}")
    check_cancelled(envelope.job_id)
    update_progress(envelope.job_id, 25, "validating")
    time.sleep(0.35)
    check_cancelled(envelope.job_id)
    if parameters.get("simulate_permanent_failure"):
        raise RuntimeError("Simulated permanent failure; all configured attempts will fail and the job will be dead-lettered.")
    if parameters.get("simulate_retry") and attempt == 1:
        raise RuntimeError("Simulated transient failure; the durable retry path will run this job again.")
    if parameters.get("simulate_slow"):
        for step in range(1, 13):
            time.sleep(1)
            check_cancelled(envelope.job_id)
            update_progress(envelope.job_id, 30 + step * 4)
    else:
        update_progress(envelope.job_id, 55)
        time.sleep(0.35)
        check_cancelled(envelope.job_id)
        update_progress(envelope.job_id, 85)
        time.sleep(0.35)
        check_cancelled(envelope.job_id)
    assets.finish_job(UUID(envelope.job_id), "complete", 100, {
        "worker": WORKER_NAME,
        "message": "Demo job completed. No source assets or operational records were changed.",
        "attempt_count": attempt,
        "envelope_schema_version": envelope.schema_version,
    })
    logger.info("Job completed", extra={"job_id": envelope.job_id, "message_id": envelope.message_id,
                "attempt_count": attempt})


def _dead_letter(channel, body: bytes, message: pika.BasicProperties) -> None:
    channel.basic_publish(exchange=DEAD_EXCHANGE, routing_key="dead", body=body,
                          properties=pika.BasicProperties(content_type="application/json", delivery_mode=2,
                              message_id=message.message_id, correlation_id=message.correlation_id))


def on_message(channel, method, properties, body: bytes) -> None:
    try:
        envelope = JobEnvelope.decode(body)
    except ValueError:
        logger.exception("Rejecting malformed job envelope")
        _dead_letter(channel, body, properties)
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return

    claimed = claim_job(envelope.job_id, envelope.job_type)
    if not claimed:
        state = get_job_state(envelope.job_id)
        if state in {"validating", "processing"}:
            # A worker may have restarted while its job lease is still fresh. Defer
            # this delivery rather than ACKing the only copy and stranding the job.
            logger.info("Deferring redelivery while prior worker lease is active",
                        extra={"job_id": envelope.job_id, "status": state})
            try:
                publish_envelope(replace(envelope, retry_count=envelope.retry_count + 1), destination="retry")
                channel.basic_ack(delivery_tag=method.delivery_tag)
            except Exception:
                logger.exception("Could not defer active job delivery", extra={"job_id": envelope.job_id})
                time.sleep(2)
                channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
            return
        # Completed, rejected, failed, or missing jobs are harmless duplicate deliveries.
        logger.info("Ignoring duplicate or non-queued delivery", extra={"job_id": envelope.job_id,
                    "message_id": envelope.message_id, "status": state})
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return

    attempt = int(claimed["attempt_count"])
    max_attempts = int(claimed["max_attempts"])
    _set_current_job(envelope.job_id)
    heartbeat_stop = threading.Event()
    heartbeat = threading.Thread(target=_heartbeat_loop, args=(envelope.job_id, heartbeat_stop), daemon=True)
    heartbeat.start()
    try:
        record_worker_heartbeat()
        parameters = claimed["parameters"] or {}
        if envelope.job_type == "demo.noop":
            run_demo_job(envelope, attempt, parameters)
        elif envelope.job_type == "terrain.compare":
            run_terrain_compare(envelope, parameters)
        elif envelope.job_type == "terrain.mesh":
            run_terrain_mesh(envelope)
        elif envelope.job_type == "change.detect":
            run_change_detect(envelope, parameters)
        elif envelope.job_type == "permits.verify":
            run_permits_verify(envelope, parameters)
        elif envelope.job_type == "lease.volume":
            run_lease_volume(envelope, parameters)
        else:
            raise ValueError(f"Unsupported worker job type: {envelope.job_type}")
        channel.basic_ack(delivery_tag=method.delivery_tag)
    except JobCancelled as exc:
        assets.finish_job(UUID(envelope.job_id), "cancelled", 100, {"message": "Cancelled by requester."},
                          "job_cancelled", str(exc))
        channel.basic_ack(delivery_tag=method.delivery_tag)
    except (TerrainInputError, ChangeInputError, LeaseNotFound, RecordsUnavailable) as exc:
        logger.info("Job input rejected", extra={"job_id": envelope.job_id, "reason": str(exc)})
        assets.update_job_asset_status(UUID(envelope.job_id), "rejected")
        error_code = {"terrain.compare": "invalid_geotiff_pair", "change.detect": "invalid_scene_pair",
                      "permits.verify": "lease_not_found", "lease.volume": "invalid_dem_pair"}.get(
            envelope.job_type, "invalid_geotiff")
        assets.finish_job(UUID(envelope.job_id), "rejected", 100, {}, error_code, str(exc))
        channel.basic_ack(delivery_tag=method.delivery_tag)
    except Exception as exc:
        logger.exception("Job attempt failed", extra={"job_id": envelope.job_id,
                       "message_id": envelope.message_id, "attempt_count": attempt})
        if attempt < max_attempts:
            retry_job(envelope.job_id, str(exc))
            retry_envelope = replace(envelope, retry_count=envelope.retry_count + 1)
            try:
                publish_envelope(retry_envelope, destination="retry")
                channel.basic_ack(delivery_tag=method.delivery_tag)
            except Exception:
                logger.exception("Could not publish retry; returning original delivery for recovery",
                                 extra={"job_id": envelope.job_id})
                time.sleep(2)
                channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
        else:
            try:
                _dead_letter(channel, body, properties)
            except Exception:
                logger.exception("Could not move failed job to dead-letter queue", extra={"job_id": envelope.job_id})
                retry_job(envelope.job_id, "Could not publish the exhausted job to the dead-letter queue.")
                time.sleep(2)
                channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
                return
            if isinstance(exc, JobTimedOut):
                assets.finish_job(UUID(envelope.job_id), "failed", 100, {}, "job_timeout", str(exc))
            else:
                assets.finish_job(UUID(envelope.job_id), "failed", 100, {}, "max_attempts_exceeded",
                                  "The job failed after all retry attempts.")
            channel.basic_ack(delivery_tag=method.delivery_tag)
    finally:
        heartbeat_stop.set()
        heartbeat.join(timeout=2)
        _set_current_job(None)
        try:
            record_worker_heartbeat()
        except Exception:
            logger.exception("Could not clear worker's active-job heartbeat")


def consume_forever() -> None:
    while True:
        connection = None
        try:
            parameters = pika.URLParameters(RABBITMQ_URL)
            parameters.heartbeat = 30
            parameters.blocked_connection_timeout = 10
            connection = pika.BlockingConnection(parameters)
            channel = connection.channel()
            declare_topology(channel)
            channel.confirm_delivery()
            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(queue=MAIN_QUEUE, on_message_callback=on_message, auto_ack=False)
            _set_broker_connected(True)
            record_worker_heartbeat()
            logger.info("Worker consuming", extra={"queue": MAIN_QUEUE, "worker": WORKER_NAME})
            channel.start_consuming()
        except KeyboardInterrupt:
            logger.info("Worker shutdown requested")
            return
        except Exception:
            _set_broker_connected(False)
            try:
                record_worker_heartbeat()
            except Exception:
                logger.exception("Could not persist broker disconnect state")
            logger.exception("Worker connection or consumer failed; reconnecting in 3 seconds")
            time.sleep(3)
        finally:
            _set_broker_connected(False)
            if connection and connection.is_open:
                connection.close()


def main() -> None:
    pool.open(wait=True, timeout=30)
    heartbeat_stop = threading.Event()
    record_worker_heartbeat()
    heartbeat = threading.Thread(target=_worker_heartbeat_loop, args=(heartbeat_stop,), daemon=True)
    heartbeat.start()
    try:
        consume_forever()
    finally:
        heartbeat_stop.set()
        heartbeat.join(timeout=2)
        _set_current_job(None)
        try:
            record_worker_heartbeat("stopped")
        except Exception:
            logger.exception("Could not record worker shutdown")
        pool.close()


if __name__ == "__main__":
    main()
