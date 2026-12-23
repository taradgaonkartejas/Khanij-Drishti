"""Step-by-step flow per lease alert: inboxes per role and the hand-offs between them.

A lease alert is one lease with something to look at (change near or inside it, or a halt rule met).
It sits in exactly one inbox at a time:

  officer_review  -> mining officer   (6 guided steps, then close / send to squad / recommend halt)
  field_check     -> flying squad     (field verification team; reports back to the officer)
  awaiting_collector -> Collector     (approve the halt order, or return to the officer)
  closed / order_issued               (Collector can still see closed alerts and send one back)

There is no sign-in and no role check here: the server only keeps each alert's stage and refuses an
action that does not fit that stage. The frontend's role dropdown decides which inbox to show. Every
move writes an audit_log row. Nothing here acts on a lease; a halt order exists only after the Collector approves it.
"""
from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from . import before_after
from .audit import lease_audit
from .cases import NotFound, WorkflowError, _audit, create_case, decide_halt, lease_risk
from .reconcile import verify_lease
from .db import cursor, one, rows
from .storage import get_object, put_derived_object

OPEN = ("officer_review", "field_check", "awaiting_collector")
OWNER = {"officer_review": "officer", "field_check": "squad", "awaiting_collector": "collector"}
OFFICER_STEPS = ("alert", "boundary", "ground", "volume", "records", "environment", "decide")
SQUAD_CHECKS = ("digging_seen", "machines_present", "vehicles_loading", "pillars_found")
PHOTO_MAX_BYTES = 15 * 1024 * 1024
PHOTO_TYPES = {b"\xff\xd8\xff": ("image/jpeg", "jpg"), b"\x89PNG": ("image/png", "png")}


def _reason(lease: dict, risk: dict | None) -> dict[str, Any]:
    r = {"flags": [f for f in lease["flags"] if f != "no_change"],
         "outside_change_m2": float(lease["outside_change_m2"]),
         "inside_change_m2": float(lease["inside_change_m2"]),
         "change_job_id": str(lease["job_id"]) if lease.get("job_id") else None,
         "simulated": bool(lease["simulated"])}
    if risk:
        r.update({"risk_score": risk["score"], "risk_level": risk["level"],
                  "halt_basis": risk["halt_basis"]})
    return r


def scan(district: str | None = None) -> dict[str, Any]:
    """Raise an alert for each lease with change or a met halt rule and no open alert. Idempotent."""
    created, skipped = [], []
    _scan_showcase(created, skipped, district)
    if district == before_after.SHOWCASE:
        return {"created": created, "already_open": skipped}
    for lease in lease_audit(district=district)["leases"]:
        if lease["district"] == before_after.SHOWCASE:
            continue                              # raised from the before/after pack, below
        risk = None
        if lease["simulated"]:
            try:
                risk = lease_risk(lease["lease_id"])
            except Exception:  # records missing for this lease: judge on change alone
                risk = None
        has_change = any(f != "no_change" for f in lease["flags"])
        if not has_change and not (risk and risk["halt_recommended"]):
            continue
        with cursor() as cur:
            cur.execute("SELECT alert_id FROM lease_alerts WHERE lease_id=%s AND stage = ANY(%s)",
                        (lease["lease_id"], list(OPEN)))
            if cur.fetchone():
                skipped.append(lease["lease_id"])
                continue
            cur.execute("SELECT 'LA-' || lpad(nextval('lease_alert_seq')::text, 4, '0') AS id")
            alert_id = cur.fetchone()["id"]
            cur.execute("""INSERT INTO lease_alerts (alert_id, lease_id, district, reason)
                           VALUES (%s,%s,%s,%s)""",
                        (alert_id, lease["lease_id"], lease["district"], Jsonb(_reason(lease, risk))))
            _audit(cur, "system", "lease_alert", alert_id, "raised",
                   {"lease_id": lease["lease_id"], "to": "officer_review"})
        created.append({"alert_id": alert_id, "lease_id": lease["lease_id"]})
    return {"created": created, "already_open": skipped}


def _raise(cur, lease_id: str, district: str, reason: dict) -> str:
    cur.execute("SELECT 'LA-' || lpad(nextval('lease_alert_seq')::text, 4, '0') AS id")
    alert_id = cur.fetchone()["id"]
    cur.execute("INSERT INTO lease_alerts (alert_id, lease_id, district, reason) VALUES (%s,%s,%s,%s)",
                (alert_id, lease_id, district, Jsonb(reason)))
    _audit(cur, "system", "lease_alert", alert_id, "raised", {"lease_id": lease_id, "to": "officer_review"})
    return alert_id


def _scan_showcase(created: list, skipped: list, district: str | None = None) -> None:
    """Before/after sites (showcase and real): one alert per loaded lease with dug outlines in the pack. A real
    lease in a demo district (e.g. Durgapur) gets the alert in its own district."""
    for site in before_after.sites():
        if not site.get("digging") or not site.get("lease_id"):
            continue
        with cursor() as cur:
            row = before_after.loaded_lease(cur, site["lease_id"])
            if not row or (district and row["district"] != district):
                continue
            lid = row["lease_id"]
            cur.execute("SELECT alert_id FROM lease_alerts WHERE lease_id=%s AND stage = ANY(%s)", (lid, list(OPEN)))
            if cur.fetchone():
                skipped.append(lid)
                continue
            alert_id = _raise(cur, lid, row["district"], before_after.site_reason(site))
        created.append({"alert_id": alert_id, "lease_id": lid})


SUMMARY_SQL = """
SELECT a.alert_id, a.lease_id, a.district, a.stage, a.reason, a.field_request, a.outcome, a.closed_note,
       a.collector_reviewed, a.case_id, a.returned_note, a.created_at, a.updated_at,
       (a.field_report IS NOT NULL) AS has_field_report,
       l.lessee, l.mineral, l.simulated, l.boundary_quality
FROM lease_alerts a JOIN leases l USING (lease_id)
WHERE ((%(d)s::text IS NULL AND a.district <> 'Showcase') OR a.district = %(d)s::text) AND {where}
ORDER BY coalesce((a.reason->>'risk_score')::float, 0) DESC, (a.reason->>'outside_change_m2')::float DESC NULLS LAST,
         a.updated_at DESC
"""


STAGES = (*OPEN, "order_issued", "closed")


def list_alerts(stage: str | None = None, district: str | None = None, outcome: str | None = None) -> list[dict]:
    """Alerts at one stage (or all). Closed alerts the Collector has not looked at come first."""
    if stage and stage not in STAGES:
        raise WorkflowError(f"stage must be one of {', '.join(STAGES)}.")
    where = "(%(s)s::text IS NULL OR a.stage = %(s)s::text) AND (%(o)s::text IS NULL OR a.outcome = %(o)s::text)"
    out = rows(SUMMARY_SQL.format(where=where), {"d": district, "s": stage, "o": outcome})
    if stage == "closed":
        out.sort(key=lambda r: (r["collector_reviewed"], -r["updated_at"].timestamp()))
    return out


def get_alert(alert_id: str) -> dict[str, Any]:
    a = one("""SELECT a.*, l.lessee, l.mineral, l.simulated, l.boundary_quality, l.valid_from, l.valid_to
               FROM lease_alerts a JOIN leases l USING (lease_id) WHERE a.alert_id=%s""", (alert_id,))
    if not a:
        raise NotFound("lease alert not found")
    a["owner_role"] = OWNER.get(a["stage"])
    a["has_before_after"] = before_after.site_for_lease(a["lease_id"]) is not None
    a["field_photos"] = [{k: v for k, v in p.items() if k != "object_key"} for p in a.get("field_photos") or []]
    a["history"] = rows("""SELECT at, actor, action, detail FROM audit_log
                           WHERE entity='lease_alert' AND entity_id=%s ORDER BY at, event_id""", (alert_id,))
    return a


def _ensure_case(a: dict, actor: str) -> str | None:
    """Open the case and its hashed evidence file when the officer starts on an alert, so nothing is lost if they
    stop halfway. Real leases have no records connected, so they get no case (the alert history still logs all)."""
    if a.get("case_id") or not a["simulated"] or a.get("boundary_quality") == "showcase":
        return a.get("case_id")
    try:
        case = create_case(a["lease_id"], actor,
                           origin={"type": "lease_alert", "alert_id": a["alert_id"],
                                   "reason": a["reason"].get("flags")})
    except (WorkflowError, NotFound, ValueError, LookupError):  # records missing: the step still saves; approval opens a case
        return None
    a["case_id"] = case["case_id"]
    with cursor() as cur:
        _move(cur, a["alert_id"], actor, "case_opened", None, {"case_id": case["case_id"]}, case_id=case["case_id"])
    return case["case_id"]


def _case_status(case_id: str | None, status: str, actor: str, action: str, note: str | None) -> None:
    if not case_id:
        return
    with cursor() as cur:
        cur.execute("UPDATE enforcement_cases SET status=%s WHERE case_id=%s AND status <> %s",
                    (status, case_id, status))
        if cur.rowcount:
            _audit(cur, actor, "case", case_id, action, {"note": note})


def _move(cur, alert_id: str, actor: str, action: str, to: str | None, detail: dict, **cols) -> None:
    sets = ["updated_at=now()"] + ([("stage=%(to)s")] if to else []) + [f"{k}=%({k})s" for k in cols]
    params = {"id": alert_id, "to": to, **{k: (Jsonb(v) if isinstance(v, (dict, list)) else v) for k, v in cols.items()}}
    cur.execute(f"UPDATE lease_alerts SET {', '.join(sets)} WHERE alert_id=%(id)s", params)
    _audit(cur, actor, "lease_alert", alert_id, action, {**detail, **({"to": to} if to else {})})


ACTOR = {"officer_review": "Mining officer", "field_check": "Flying squad", "awaiting_collector": "District Collector",
         "closed": "District Collector"}


def act(alert_id: str, action: str, actor: str | None = None, note: str | None = None,
        data: dict | None = None) -> dict[str, Any]:
    """Apply one action. It must fit the alert's current stage; who sends it is not checked."""
    note = (note or "").strip() or None
    data = data or {}
    a = get_alert(alert_id)
    stage = a["stage"]
    actor = (actor or "").strip() or ACTOR.get(stage, "Officer")

    def need(at: str) -> None:
        if stage != at:
            raise WorkflowError(f"This alert is at '{stage}', so it cannot be '{action}' now.")

    def need_note(what: str) -> str:
        if not note:
            raise WorkflowError(f"A note is required to {what}.")
        return note

    if action == "start":                          # officer opens the alert: open its case and evidence file
        need("officer_review")
        _ensure_case(a, actor)
    elif action == "save_step":                    # officer records a step's answer; no hand-off
        need("officer_review")
        step = data.get("step")
        if step not in OFFICER_STEPS:
            raise WorkflowError(f"step must be one of {', '.join(OFFICER_STEPS)}.")
        _ensure_case(a, actor)
        steps = dict(a["steps"] or {})
        steps[step] = {"answer": data.get("answer"), "note": note, "by": actor}
        with cursor() as cur:
            _move(cur, alert_id, actor, "step_saved", None, {"step": step, "answer": data.get("answer")}, steps=steps)
    elif action == "close":                        # officer: no issue
        need("officer_review")
        n = need_note("close an alert as no issue")
        with cursor() as cur:
            _move(cur, alert_id, actor, "closed_no_issue", "closed", {"note": n},
                  outcome="no_issue", closed_note=n, collector_reviewed=False, returned_note=None)
        _case_status(a.get("case_id"), "closed", actor, "closed_no_issue", n)
    elif action == "send_to_squad":                # officer: ask the field team to check
        need("officer_review")
        n = need_note("tell the flying squad what to check")
        with cursor() as cur:
            _move(cur, alert_id, actor, "sent_to_squad", "field_check", {"note": n}, field_request=n,
                  returned_note=None)
    elif action == "submit_field":                 # squad: report back to the officer
        need("field_check")
        report = {k: bool(data.get(k)) for k in SQUAD_CHECKS}
        if data.get("illegal_activity_seen") not in (True, False):
            raise WorkflowError("Say whether illegal activity was seen (yes or no).")
        report.update({"illegal_activity_seen": data["illegal_activity_seen"], "note": note, "by": actor,
                       "photos": [p["photo_id"] for p in (a.get("field_photos") or [])]})
        with cursor() as cur:
            _move(cur, alert_id, actor, "field_report_submitted", "officer_review",
                  {"illegal_activity_seen": report["illegal_activity_seen"]}, field_report=report)
    elif action == "recommend_halt":               # officer: send to the Collector
        need("officer_review")
        n = need_note("recommend a halt")
        if a.get("boundary_quality") == "showcase":
            raise WorkflowError("This is a showcase site: its after image and lease are SIMULATED and no dispatch "
                                "records exist, so a halt cannot be recommended. Close it or send it to the flying squad.")
        if not a["simulated"]:
            raise WorkflowError("Dispatch and production records are not connected for real leases, so a halt "
                                "cannot be recommended here. Close the alert or send it to the flying squad.")
        risk = lease_risk(a["lease_id"])
        _ensure_case(a, actor)
        with cursor() as cur:
            cur.execute("SELECT rec_id FROM halt_recommendations WHERE lease_id=%s AND status='pending'",
                        (a["lease_id"],))
            row = cur.fetchone()
            if row:
                rec_id = row["rec_id"]
            else:
                from uuid import uuid4
                rec_id = uuid4()
                cur.execute("INSERT INTO halt_recommendations (rec_id, lease_id, basis, risk) VALUES (%s,%s,%s,%s)",
                            (rec_id, a["lease_id"], risk["halt_basis"], Jsonb(risk)))
                _audit(cur, actor, "halt_recommendation", rec_id, "raised",
                       {"lease_id": a["lease_id"], "basis": risk["halt_basis"], "alert_id": alert_id})
            _move(cur, alert_id, actor, "halt_recommended", "awaiting_collector",
                  {"note": n, "rec_id": str(rec_id)}, rec_id=str(rec_id), returned_note=None)
    elif action == "approve":                      # Collector: issue the order
        need("awaiting_collector")
        res = decide_halt(a["rec_id"], "approve", actor, note or "Approved by the District Collector",
                          case_id=a.get("case_id"))
        with cursor() as cur:
            _move(cur, alert_id, actor, "order_approved", "order_issued", {"case_id": res.get("case_id")},
                  case_id=res.get("case_id"), outcome="order_issued")
    elif action == "return":                       # Collector: back to the officer
        need("awaiting_collector")
        n = need_note("return a case to the officer")
        decide_halt(a["rec_id"], "reject", actor, f"Returned to the mining officer: {n}")
        with cursor() as cur:
            _move(cur, alert_id, actor, "returned_to_officer", "officer_review", {"note": n}, rec_id=None,
                  returned_note={"note": n, "by": actor, "from": "collector_return"})
    elif action in ("confirm_closed", "reopen"):   # Collector oversight of closed alerts
        if stage != "closed":
            raise WorkflowError("Only closed alerts can be confirmed or sent back.")
        with cursor() as cur:
            if action == "confirm_closed":
                _move(cur, alert_id, actor, "closure_confirmed", None, {"note": note}, collector_reviewed=True)
            else:
                n = need_note("send a closed alert back to the officer")
                cur.execute("SELECT 1 FROM lease_alerts WHERE lease_id=%s AND stage = ANY(%s)",
                            (a["lease_id"], list(OPEN)))
                if cur.fetchone():
                    raise WorkflowError("This lease already has an open alert.")
                _move(cur, alert_id, actor, "reopened_by_collector", "officer_review", {"note": n},
                      outcome=None, collector_reviewed=True,
                      returned_note={"note": n, "by": actor, "from": "collector_reopen"})
            _case_status(a.get("case_id"), "open", actor, "reopened_by_collector", n)
    else:
        raise WorkflowError(f"Unknown action '{action}'.")
    return get_alert(alert_id)


def summary(district: str | None = None, start: str = "2024-01", end: str = "2025-12") -> dict[str, Any]:
    """The Collector's one-line district summary: open alerts, royalty at risk, halts approved this month."""
    by_stage = {r["stage"]: r["n"] for r in rows(
        """SELECT a.stage, count(*)::int AS n FROM lease_alerts a JOIN leases l USING (lease_id)
           WHERE (%(d)s::text IS NULL OR l.district=%(d)s::text) GROUP BY a.stage""", {"d": district})}
    royalty, unc = 0.0, 0.0
    for r in rows("""SELECT lease_id FROM leases WHERE simulated AND (%(d)s::text IS NULL OR district=%(d)s::text)""",
                  {"d": district}):
        try:
            rec = verify_lease(r["lease_id"], start, end)["royalty"]
        except Exception:  # a lease without records adds nothing
            continue
        royalty += rec["royalty_at_risk_inr"]
        unc += rec["royalty_at_risk_unc_inr_1sigma"] ** 2
    halts = one("""SELECT count(*)::int AS n FROM halt_recommendations h JOIN leases l USING (lease_id)
                   WHERE h.status='approved' AND date_trunc('month', h.decided_at) = date_trunc('month', now())
                     AND (%(d)s::text IS NULL OR l.district=%(d)s::text)""", {"d": district})
    return {"district": district, "open_alerts": sum(by_stage.get(s, 0) for s in OPEN), "by_stage": by_stage,
            "royalty_at_risk_inr": round(royalty), "royalty_at_risk_unc_inr_1sigma": round(unc ** 0.5),
            "placeholder_rate": True, "halts_approved_this_month": halts["n"] if halts else 0,
            "period": {"start": start, "end": end}, "simulated": True}


# ---------------------------------------------------------------- flying squad photos
def add_photo(alert_id: str, payload: bytes, filename: str | None, taken_by: str | None,
              lat: float | None, lon: float | None) -> dict[str, Any]:
    """Keep one field photo privately (MinIO, SHA-256). Only while the alert is with the flying squad."""
    import hashlib
    from datetime import datetime, timezone
    from uuid import uuid4
    a = get_alert(alert_id)
    if a["stage"] != "field_check":
        raise WorkflowError("Photos can be added only while the flying squad has the alert.")
    if not payload:
        raise WorkflowError("The photo is empty.")
    if len(payload) > PHOTO_MAX_BYTES:
        raise WorkflowError("A photo must be 15 MB or smaller.")
    kind = next((v for k, v in PHOTO_TYPES.items() if payload.startswith(k)), None)
    if not kind:
        raise WorkflowError("Only JPEG or PNG photos are accepted.")
    if (lat is None) != (lon is None) or (lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180)):
        raise WorkflowError("Give both latitude and longitude, or neither.")
    photo_id = uuid4().hex[:12]
    key = f"field/{alert_id}/{photo_id}.{kind[1]}"
    sha = put_derived_object(key, payload, kind[0])
    if sha != hashlib.sha256(payload).hexdigest():
        raise WorkflowError("Photo hash mismatch after upload.")
    photo = {"photo_id": photo_id, "object_key": key, "media_type": kind[0], "sha256": sha, "size_bytes": len(payload),
             "filename": (filename or "")[:120], "lat": lat, "lon": lon,
             "taken_by": (taken_by or "").strip() or "Flying squad",
             "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with cursor() as cur:
        cur.execute("UPDATE lease_alerts SET field_photos = field_photos || %s::jsonb, updated_at=now() WHERE alert_id=%s",
                    (Jsonb([photo]), alert_id))
        _audit(cur, photo["taken_by"], "lease_alert", alert_id, "photo_added",
               {"photo_id": photo_id, "sha256": sha, "lat": lat, "lon": lon})
    return {k: v for k, v in photo.items() if k != "object_key"}


def photo_bytes(alert_id: str, photo_id: str) -> tuple[bytes, str]:
    row = one("SELECT field_photos FROM lease_alerts WHERE alert_id=%s", (alert_id,))
    if not row:
        raise NotFound("lease alert not found")
    p = next((p for p in row["field_photos"] or [] if p["photo_id"] == photo_id), None)
    if not p:
        raise NotFound("photo not found")
    obj = get_object(p["object_key"])
    try:
        return obj.read(), p["media_type"]
    finally:
        obj.close()
        obj.release_conn()
