"""L6 enforcement workflow: halt recommendations, cases, evidence manifests, facts and drafts.

Nothing here acts on a lease. The system only *recommends* a halt; an officer approves or rejects it
with a reason. Cases freeze their evidence in a hashed manifest. Facts are proposed from that
evidence and reviewed one by one; notices and draft orders use approved facts only. Every state
change writes an audit_log row. Officer names are free text until Phase 10 adds sign-in.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from . import notice
from .db import cursor, one, rows
from .reconcile import verify_lease
from .risk import score
from .storage import get_object, put_derived_object

APP_VERSION = os.environ.get("APP_VERSION", "dev")
HALT_FACT_KINDS = {"over_quota": "over_quota", "outside_boundary_change": "outside_boundary_change",
                   "activity_after_expiry": "activity_after_expiry"}


class WorkflowError(ValueError):
    """A request that conflicts with the current state (maps to HTTP 409)."""


class NotFound(LookupError):
    pass


def _audit(cur, actor: str, entity: str, entity_id: str, action: str, detail: dict | None = None) -> None:
    cur.execute("INSERT INTO audit_log (actor, entity, entity_id, action, detail) VALUES (%s,%s,%s,%s,%s)",
                (actor, entity, str(entity_id), action, Jsonb(detail or {})))


def _need_officer(officer: str | None) -> str:
    if not officer or not officer.strip():
        raise WorkflowError("An officer name is required for this action.")
    return officer.strip()


# ---------------------------------------------------------------- risk and halt recommendations
def lease_risk(lease_id: str, start: str = "2024-01", end: str = "2025-12") -> dict[str, Any]:
    return score(verify_lease(lease_id, start, end))


def risk_ranking(district: str | None = None, aoi: str | None = None,
                 start: str = "2024-01", end: str = "2025-12") -> list[dict[str, Any]]:
    ids = [r["lease_id"] for r in rows(
        """SELECT lease_id FROM leases WHERE simulated AND coalesce(boundary_quality, '') <> 'showcase' AND (%(d)s::text IS NULL OR district=%(d)s::text)
             AND (%(a)s::text IS NULL OR aoi_id=%(a)s::text) ORDER BY lease_id""", {"d": district, "a": aoi})]
    ranked = sorted((lease_risk(i, start, end) for i in ids), key=lambda r: -r["score"])
    for n, r in enumerate(ranked, start=1):
        r["rank"] = n
    return ranked


def scan_halts(district: str | None = None, start: str = "2024-01", end: str = "2025-12") -> dict[str, Any]:
    """Raise a pending halt recommendation for each lease that meets the halt rule and has none pending."""
    created, skipped = [], []
    for r in risk_ranking(district, None, start, end):
        if not r["halt_recommended"]:
            continue
        with cursor() as cur:
            cur.execute("SELECT rec_id FROM halt_recommendations WHERE lease_id=%s AND status='pending'",
                        (r["lease_id"],))
            if cur.fetchone():
                skipped.append(r["lease_id"])
                continue
            rec_id = uuid4()
            cur.execute("""INSERT INTO halt_recommendations (rec_id, lease_id, basis, risk)
                           VALUES (%s,%s,%s,%s)""", (rec_id, r["lease_id"], r["halt_basis"], Jsonb(r)))
            _audit(cur, "system", "halt_recommendation", rec_id, "raised",
                   {"lease_id": r["lease_id"], "basis": r["halt_basis"], "score": r["score"]})
        created.append({"rec_id": str(rec_id), "lease_id": r["lease_id"], "basis": r["halt_basis"],
                        "score": r["score"]})
    return {"created": created, "already_pending": skipped}


def list_halts(status: str | None = None) -> list[dict]:
    return rows("""SELECT rec_id, lease_id, status, basis, risk->'score' AS score, risk->'level' AS level,
                          risk->'period' AS period, created_at, decided_at, decided_by, reason, case_id
                   FROM halt_recommendations WHERE (%(s)s::text IS NULL OR status=%(s)s::text)
                   ORDER BY created_at DESC""", {"s": status})


def decide_halt(rec_id: UUID, decision: str, officer: str, reason: str | None,
                case_id: str | None = None) -> dict[str, Any]:
    """Approve or reject a pending halt. On approval the order goes on `case_id` when given (the case the
    lease alert opened at step 1), otherwise on a new case."""
    officer = _need_officer(officer)
    if decision not in ("approve", "reject"):
        raise WorkflowError("decision must be approve or reject.")
    if not reason or not reason.strip():
        raise WorkflowError("A reason is required for both approval and rejection.")
    rec = one("SELECT * FROM halt_recommendations WHERE rec_id=%s", (rec_id,))
    if not rec:
        raise NotFound("halt recommendation not found")
    if rec["status"] != "pending":
        raise WorkflowError(f"Recommendation is already {rec['status']}.")
    status = "approved" if decision == "approve" else "rejected"
    case = None
    if status == "approved":
        # Open the case first: if evidence capture fails, the recommendation stays pending.
        period = rec["risk"]["period"]
        if case_id:
            case = get_case(case_id)
            if case["status"] == "closed":
                with cursor() as cur:
                    cur.execute("UPDATE enforcement_cases SET status='open' WHERE case_id=%s", (case_id,))
                case = get_case(case_id)
        else:
            case = create_case(rec["lease_id"], officer, period["start"], period["end"],
                               {"type": "halt_recommendation", "rec_id": str(rec_id), "basis": rec["basis"]})
    with cursor() as cur:
        cur.execute("""UPDATE halt_recommendations SET status=%s, decided_at=now(), decided_by=%s, reason=%s,
                       case_id=%s WHERE rec_id=%s AND status='pending'""",
                    (status, officer, reason.strip(), case["case_id"] if case else None, rec_id))
        if cur.rowcount != 1:
            raise WorkflowError("Recommendation was decided by someone else just now.")
        _audit(cur, officer, "halt_recommendation", rec_id, status,
               {"reason": reason.strip(), "case_id": case["case_id"] if case else None})
    out = {"rec_id": str(rec_id), "status": status, "decided_by": officer}
    if case:
        kinds = {"lease_identity", *(HALT_FACT_KINDS[b] for b in rec["basis"])}
        ids = [f["fact_id"] for f in case["facts"] if f["kind"] in kinds]
        review_facts(case["case_id"], officer, approve=ids, reject=[],
                     note=f"Approved with halt recommendation {rec_id}")
        docs = draft_documents(case["case_id"], officer, "halt_order")
        out.update({"case_id": case["case_id"], "draft_order": docs})
    return out


# ---------------------------------------------------------------- cases and evidence
def _change_lineage(job_id: str | None) -> dict | None:
    if not job_id:
        return None
    files = rows("""SELECT ja.role, a.original_filename, a.sha256, a.media_type FROM job_assets ja
                    JOIN assets a USING (asset_id) WHERE ja.job_id=%s ORDER BY ja.ordinal""", (job_id,))
    run = one("SELECT method, method_version, contract_version, before_date, after_date FROM change_runs "
              "WHERE job_id=%s", (job_id,))
    return {"job_id": job_id, **(run or {}),
            "files": [{**f, "sha256": f["sha256"].strip()} for f in files]}


def _json_default(v):
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


def create_case(lease_id: str, officer: str, start: str = "2024-01", end: str = "2025-12",
                origin: dict | None = None) -> dict[str, Any]:
    officer = _need_officer(officer)
    recon = verify_lease(lease_id, start, end)
    risk = score(recon)
    audit = recon.get("boundary_audit")
    with cursor() as cur:
        cur.execute("SELECT nextval('enforcement_case_seq') AS n")
        case_id = f"CASE-{datetime.now(timezone.utc):%Y}-{cur.fetchone()['n']:04d}"
    created_at = datetime.now(timezone.utc).isoformat()
    manifest = {
        "manifest_version": "case-manifest/1",
        "case_id": case_id, "created_at": created_at, "created_by": officer, "origin": origin or {"type": "manual"},
        "lease": recon["lease"], "period": recon["period"],
        "inputs": {"reconciliation": recon, "risk": risk,
                   "change_run": _change_lineage(audit["job_id"] if audit else None)},
        "tool_versions": {"permits.verify": recon["contract_version"], "risk": risk["risk_version"],
                          "change.detect": "change.detect/1", "app": APP_VERSION},
        "calculations": {"gaps": [{g["gap"]: g["formula"]} for g in recon["gaps"]],
                         "royalty": recon["royalty"]["formula"], "risk": risk["rules"],
                         "conversion": recon["conversion"]},
        "simulated": True,
    }
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"), default=_json_default).encode("utf-8")
    key = f"cases/{case_id}/manifest.json"
    sha = put_derived_object(key, payload, "application/json")
    facts = notice.propose_facts(recon, risk)
    with cursor() as cur:
        cur.execute("""INSERT INTO enforcement_cases (case_id, lease_id, period_start, period_end, origin, lease,
                         created_by, manifest_key, manifest_sha256) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (case_id, lease_id, start, end, Jsonb(origin or {"type": "manual"}),
                     Jsonb(json.loads(json.dumps(recon["lease"], default=_json_default))), officer, key, sha))
        for f in facts:
            cur.execute("""INSERT INTO case_facts (case_id, fact_id, kind, statement_en, statement_mr, data, sources)
                           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                        (case_id, f["fact_id"], f["kind"], f["statement_en"], f["statement_mr"],
                         Jsonb(json.loads(json.dumps(f["data"], default=_json_default))), f["sources"]))
        _audit(cur, officer, "case", case_id, "opened",
               {"lease_id": lease_id, "origin": origin or {"type": "manual"}, "manifest_sha256": sha,
                "facts_proposed": len(facts)})
    return get_case(case_id)


def get_case(case_id: str) -> dict[str, Any]:
    case = one("SELECT * FROM enforcement_cases WHERE case_id=%s", (case_id,))
    if not case:
        raise NotFound(f"case {case_id} not found")
    case["manifest_sha256"] = case["manifest_sha256"].strip()
    case["facts"] = rows("SELECT fact_id, kind, statement_en, statement_mr, data, sources, status, reviewed_by, "
                         "reviewed_at FROM case_facts WHERE case_id=%s ORDER BY fact_id", (case_id,))
    case["documents"] = [{**d, "sha256": d["sha256"].strip(), "url": f"/cases/{case_id}/documents/{d['doc_id']}"}
                         for d in rows("SELECT doc_id, kind, lang, status, sha256, fact_ids, created_at, created_by, "
                                       "approved_at, approved_by FROM case_documents WHERE case_id=%s "
                                       "ORDER BY created_at", (case_id,))]
    case["audit_trail"] = audit_trail(case_id)
    case["simulated"] = True
    return case


def list_cases(status: str | None = None, lease_id: str | None = None) -> list[dict]:
    return rows("""SELECT case_id, lease_id, status, period_start, period_end, origin, created_at, created_by,
                          lease->>'district' AS district
                   FROM enforcement_cases WHERE (%(s)s::text IS NULL OR status=%(s)s::text)
                     AND (%(l)s::text IS NULL OR lease_id=%(l)s::text) ORDER BY created_at DESC""",
                {"s": status, "l": lease_id})


def get_manifest(case_id: str) -> dict:
    case = one("SELECT manifest_key FROM enforcement_cases WHERE case_id=%s", (case_id,))
    if not case:
        raise NotFound(f"case {case_id} not found")
    body = get_object(case["manifest_key"])
    try:
        return json.loads(body.read())
    finally:
        body.close()
        body.release_conn()


def review_facts(case_id: str, officer: str, approve: list[str], reject: list[str], note: str | None = None) -> dict:
    officer = _need_officer(officer)
    if set(approve) & set(reject):
        raise WorkflowError("A fact cannot be both approved and rejected.")
    get_case(case_id)
    known = {r["fact_id"] for r in rows("SELECT fact_id FROM case_facts WHERE case_id=%s", (case_id,))}
    unknown = (set(approve) | set(reject)) - known
    if unknown:
        raise WorkflowError(f"Unknown fact ids: {sorted(unknown)}")
    with cursor() as cur:
        for status, ids in (("approved", approve), ("rejected", reject)):
            if ids:
                cur.execute("""UPDATE case_facts SET status=%s, reviewed_by=%s, reviewed_at=now()
                               WHERE case_id=%s AND fact_id = ANY(%s)""", (status, officer, case_id, list(ids)))
        _audit(cur, officer, "case", case_id, "facts_reviewed",
               {"approved": sorted(approve), "rejected": sorted(reject), "note": note})
    return get_case(case_id)


def add_terrain_fact(case_id: str, officer: str, volume: dict[str, Any]) -> dict:
    """Add a proposed terrain-volume fact. The officer still has to approve it before a notice uses it."""
    officer = _need_officer(officer)
    case = get_case(case_id)
    if case["status"] == "closed":
        raise WorkflowError("Case is closed.")
    if case["lease_id"] != volume["lease_id"]:
        raise WorkflowError("This volume is for a different lease than the case.")
    summary = {k: v for k, v in volume.items() if k != "terrain"}
    payload = json.dumps(summary, sort_keys=True, separators=(",", ":"), default=_json_default).encode("utf-8")
    numbers = [int(f["fact_id"][1:]) for f in case["facts"] if f["fact_id"][1:].isdigit()]
    fact_id = f"F{max(numbers, default=0) + 1:02d}"
    key = f"cases/{case_id}/terrain_{fact_id}.json"
    sha = put_derived_object(key, payload, "application/json")
    z = volume["zones"]
    b, a = volume["before"], volume["after"]

    def tm3(v: float) -> str:
        return f"{v / 1000:,.0f} thousand m³"

    en = (f"Comparing the {b['label']} ({b['period']}) and {a['label']} ({a['period']}) elevation models shows "
          f"{tm3(z['lease']['cut_m3'])} ± {tm3(z['lease']['cut_unc_m3'])} of material removed inside the lease and "
          f"{tm3(z['ring']['cut_m3'])} ± {tm3(z['ring']['cut_unc_m3'])} in the {volume['ring_m']} m "
          f"ring outside it (changes above {volume['min_change_m']} m).")
    mr = (f"{b['label']} ({b['period']}) व {a['label']} ({a['period']}) उंची नमुन्यांच्या तुलनेत पट्ट्याच्या आत "
          f"{z['lease']['cut_m3'] / 1000:,.0f} ± {z['lease']['cut_unc_m3'] / 1000:,.0f} हजार घनमीटर आणि हद्दीबाहेरील "
          f"{volume['ring_m']} मीटर पट्ट्यात {z['ring']['cut_m3'] / 1000:,.0f} ± "
          f"{z['ring']['cut_unc_m3'] / 1000:,.0f} हजार घनमीटर माल काढल्याचे दिसते ({volume['min_change_m']} मीटरपेक्षा अधिक बदल).")
    data = {"lease_id": volume["lease_id"], "before": b["name"], "after": a["name"], "zones": z,
            "bias_m": volume["bias_m"], "sigma_m": volume["sigma_m"], "min_change_m": volume["min_change_m"],
            "evidence_key": key, "evidence_sha256": sha, "volume_version": volume["volume_version"],
            "vintage_note": volume["vintage_note"]}
    with cursor() as cur:
        cur.execute("""INSERT INTO case_facts (case_id, fact_id, kind, statement_en, statement_mr, data, sources)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    (case_id, fact_id, "terrain_volume", en, mr, Jsonb(json.loads(json.dumps(data, default=_json_default))),
                     volume["sources"]))
        _audit(cur, officer, "case", case_id, "fact_added",
               {"fact_id": fact_id, "kind": "terrain_volume", "evidence_sha256": sha})
    return get_case(case_id)


def fact_evidence(case_id: str, fact_id: str) -> tuple[bytes, str]:
    """The stored evidence file behind a fact (e.g. a terrain volume summary) and its recorded SHA-256."""
    f = one("SELECT data FROM case_facts WHERE case_id=%s AND fact_id=%s", (case_id, fact_id))
    if not f or not (f["data"] or {}).get("evidence_key"):
        raise NotFound(f"no evidence file for {case_id} {fact_id}")
    body = get_object(f["data"]["evidence_key"])
    try:
        return body.read(), f["data"]["evidence_sha256"]
    finally:
        body.close()
        body.release_conn()


def draft_documents(case_id: str, officer: str, kind: str = "show_cause_notice") -> list[dict]:
    """English and Marathi drafts from approved facts only; earlier drafts of the same kind are superseded."""
    officer = _need_officer(officer)
    if kind not in notice.HEAD:
        raise WorkflowError(f"Unknown document kind {kind!r}.")
    case = get_case(case_id)
    if case["status"] == "closed":
        raise WorkflowError("Case is closed.")
    approved = [f for f in case["facts"] if f["status"] == "approved"]
    today = date.today().isoformat()
    try:
        texts = {lang: notice.render(kind, lang, case, approved, officer, today) for lang in ("en", "mr")}
    except ValueError as exc:
        raise WorkflowError(str(exc)) from exc
    fact_ids = [f["fact_id"] for f in approved]
    out = []
    with cursor() as cur:
        cur.execute("""UPDATE case_documents SET status='superseded' WHERE case_id=%s AND kind=%s
                       AND status='draft'""", (case_id, kind))
        for lang, text in texts.items():
            doc_id = uuid4()
            key = f"cases/{case_id}/{kind}_{doc_id}_{lang}.md"
            sha = put_derived_object(key, text.encode("utf-8"), "text/markdown; charset=utf-8")
            cur.execute("""INSERT INTO case_documents (doc_id, case_id, kind, lang, object_key, sha256, fact_ids,
                             created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (doc_id, case_id, kind, lang, key, sha, fact_ids, officer))
            out.append({"doc_id": str(doc_id), "kind": kind, "lang": lang, "sha256": sha, "fact_ids": fact_ids,
                        "url": f"/cases/{case_id}/documents/{doc_id}"})
        if case["status"] == "open":
            cur.execute("UPDATE enforcement_cases SET status='notice_drafted' WHERE case_id=%s", (case_id,))
        _audit(cur, officer, "case", case_id, f"{kind}_drafted",
               {"fact_ids": fact_ids, "documents": [d["doc_id"] for d in out]})
    return out


def approve_document(case_id: str, doc_id: UUID, officer: str) -> dict:
    officer = _need_officer(officer)
    doc = one("SELECT * FROM case_documents WHERE case_id=%s AND doc_id=%s", (case_id, doc_id))
    if not doc:
        raise NotFound("document not found")
    if doc["status"] != "draft":
        raise WorkflowError(f"Only drafts can be approved (this one is {doc['status']}).")
    with cursor() as cur:
        cur.execute("""UPDATE case_documents SET status='approved', approved_at=now(), approved_by=%s
                       WHERE doc_id=%s""", (officer, doc_id))
        # Either document (show-cause notice or halt order) approved for issue moves the case on.
        cur.execute("UPDATE enforcement_cases SET status='notice_approved' WHERE case_id=%s AND status <> 'closed'",
                    (case_id,))
        _audit(cur, officer, "case", case_id, f"{doc['kind']}_approved",
               {"doc_id": str(doc_id), "lang": doc["lang"], "sha256": doc["sha256"].strip(),
                "note": "Approved for issue by a person; the system does not send it."})
    return get_case(case_id)


def edit_document(case_id: str, doc_id: UUID, officer: str, text: str) -> dict:
    """Save a person's wording for a draft as a new draft; the old draft is kept, marked superseded."""
    officer = _need_officer(officer)
    text = (text or "").strip()
    if not text:
        raise WorkflowError("The order text cannot be empty.")
    doc = one("SELECT * FROM case_documents WHERE case_id=%s AND doc_id=%s", (case_id, doc_id))
    if not doc:
        raise NotFound("document not found")
    if doc["status"] != "draft":
        raise WorkflowError(f"Only drafts can be edited (this one is {doc['status']}).")
    new_id = uuid4()
    key = f"cases/{case_id}/{doc['kind']}_{new_id}_{doc['lang']}.md"
    sha = put_derived_object(key, (text + "\n").encode("utf-8"), "text/markdown; charset=utf-8")
    with cursor() as cur:
        cur.execute("UPDATE case_documents SET status='superseded' WHERE doc_id=%s AND status='draft'", (doc_id,))
        if cur.rowcount != 1:
            raise WorkflowError("This draft was changed by someone else just now.")
        cur.execute("""INSERT INTO case_documents (doc_id, case_id, kind, lang, object_key, sha256, fact_ids,
                         created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (new_id, case_id, doc["kind"], doc["lang"], key, sha, doc["fact_ids"], officer))
        _audit(cur, officer, "case", case_id, f"{doc['kind']}_edited",
               {"from_doc_id": str(doc_id), "doc_id": str(new_id), "lang": doc["lang"], "sha256": sha})
    return get_case(case_id)


def document_text(case_id: str, doc_id: UUID) -> tuple[str, dict]:
    doc = one("SELECT * FROM case_documents WHERE case_id=%s AND doc_id=%s", (case_id, doc_id))
    if not doc:
        raise NotFound("document not found")
    body = get_object(doc["object_key"])
    try:
        return body.read().decode("utf-8"), doc
    finally:
        body.close()
        body.release_conn()


def audit_trail(entity_id: str) -> list[dict]:
    return rows("SELECT at, actor, entity, action, detail FROM audit_log WHERE entity_id=%s ORDER BY event_id",
                (str(entity_id),))
