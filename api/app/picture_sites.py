"""Alerts from the before/after pictures (14_app_data/before_after): mines seen by the hyperspectral AI, and river sand.

Two kinds of places. Demo places have a DEMO lease line and a demo "after" picture. Real places (LISS-IV, two real dates)
have a real mine outline from OpenStreetMap, which is not the legal lease line; like every real mine in the app they can be
closed or sent to the flying squad, but no halt order can be drafted. Neither kind is a row in `leases`, so nothing here can
mix with reconciliation or royalty. The alert keeps what it needs in `reason` (key `site`) and then moves through
the same inboxes as every other alert (lease_alerts.py).
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Any

from psycopg.types.json import Jsonb

from . import cases
from .config import APP_DATA_DIR
from .db import cursor, one
from .storage import put_derived_object

FOLDER = APP_DATA_DIR / "before_after"
HOLDER = "Demo lease holder"
MIN_OUTSIDE_HA = 0.01


def sites() -> list[dict[str, Any]]:
    """Places with pictures, a lease line and at least one AI mark. Empty when the files are not on this computer."""
    try:
        found = json.loads((FOLDER / "index.json").read_text(encoding="utf-8"))["sites"]
    except (OSError, ValueError, KeyError):
        return []
    return [s for s in found if s.get("lease") and (s["digging"] or s["vehicles"])]


def _reason(s: dict) -> dict[str, Any]:
    outside = sum(d["outside_ha"] for d in s["digging"])
    inside = sum(d["area_ha"] for d in s["digging"]) - outside
    flags = (["outside_boundary_candidate"] if outside >= MIN_OUTSIDE_HA else []) \
        + (["inside_lease_activity"] if inside >= MIN_OUTSIDE_HA else []) + (["vehicles_seen"] if s["vehicles"] else [])
    return {"site": s["id"], "kind": s["kind"], "place": s["name"], "mineral": s["mineral"],
            "lessee": HOLDER if s["lease"].get("demo", True) else s["lease"].get("operator") or "Lessee not published",
            "flags": flags, "outside_change_m2": round(outside * 1e4), "inside_change_m2": round(max(inside, 0) * 1e4),
            "vehicles": len(s["vehicles"]), "change_job_id": None,
            "simulated": s["lease"].get("demo", True), "boundary_quality": s["lease"].get("quality"),
            "halt_basis": ["outside_boundary_change"] if outside >= MIN_OUTSIDE_HA and s["lease"].get("demo", True) else []}


def raise_alerts(district: str | None = None) -> dict[str, Any]:
    """One alert per place, once: an alert an officer has closed does not come back by itself."""
    created, known = [], []
    for s in sites():
        if district and s["district"] != district:
            continue
        lease_id = s["lease"]["id"]
        with cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (lease_id,))   # two browsers scanning at once
            cur.execute("SELECT 1 FROM lease_alerts WHERE lease_id=%s", (lease_id,))
            if cur.fetchone():
                known.append(lease_id)
                continue
            cur.execute("SELECT 'LA-' || lpad(nextval('lease_alert_seq')::text, 4, '0') AS id")
            alert_id = cur.fetchone()["id"]
            cur.execute("INSERT INTO lease_alerts (alert_id, lease_id, district, reason) VALUES (%s,%s,%s,%s)",
                        (alert_id, lease_id, s["district"], Jsonb(_reason(s))))
            cases._audit(cur, "system", "lease_alert", alert_id, "raised", {"lease_id": lease_id, "to": "officer_review"})
        created.append({"alert_id": alert_id, "lease_id": lease_id})
    return {"created": created, "already_open": known}


def _facts(s: dict, r: dict, lease: dict) -> list[dict[str, Any]]:
    ha = r["outside_change_m2"] / 1e4
    size = f"{ha:,.1f}" if ha >= 1 else f"{ha:,.2f}"
    seen = f" The AI also marked {r['vehicles']} vehicles or boats." if r["vehicles"] else ""
    seen_mr = f" AI ने {r['vehicles']} वाहने किंवा नौकाही दाखवल्या." if r["vehicles"] else ""
    how, how_mr = (("hyperspectral pictures", "हायपरस्पेक्ट्रल चित्रांमध्ये") if s["kind"] == "mine"
                   else ("close-up pictures", "जवळून घेतलेल्या चित्रांमध्ये"))
    return [
        {"fact_id": "F01", "kind": "lease_identity",
         "statement_en": f"Demo lease {lease['lease_id']} for {s['mineral']} at {s['name']}.",
         "statement_mr": f"{s['name']} येथील डेमो पट्टा क्र. {lease['lease_id']}.", "sources": [f"lease:{lease['lease_id']}"]},
        {"fact_id": "F02", "kind": "outside_boundary_change",
         "statement_en": f"The AI suspects about {size} ha of new digging outside the lease line, from {how}.{seen}",
         "statement_mr": f"{how_mr} पट्टा हद्दीबाहेर सुमारे {size} हेक्टर नवीन खोदकामाचा AI ला संशय आहे.{seen_mr}",
         "sources": [f"before_after:{s['id']}"]},
    ]


def open_case(alert: dict, officer: str) -> str:
    """Case with a hashed evidence file (the picture record and the SHA-256 of both pictures)."""
    r = alert["reason"]
    s = next((x for x in sites() if x["id"] == r["site"]), None)
    if not s:
        raise cases.WorkflowError("The pictures for this alert are not on this computer.")
    lease = {"lease_id": alert["lease_id"], "lessee": HOLDER, "mineral": s["mineral"], "district": s["district"],
             "valid_from": None, "valid_to": None, "simulated": True}
    now = datetime.now(timezone.utc)
    start, end = (s["before"]["date"] or date.today().isoformat())[:7], f"{now:%Y-%m}"
    with cursor() as cur:
        cur.execute("SELECT nextval('enforcement_case_seq') AS n")
        case_id = f"CASE-{now:%Y}-{cur.fetchone()['n']:04d}"
    origin = {"type": "lease_alert", "alert_id": alert["alert_id"], "reason": r["flags"], "site": s["id"]}
    pictures = {k: {**s[k], "sha256": hashlib.sha256((FOLDER / s[k]["photo"]).read_bytes()).hexdigest()} for k in ("before", "after")}
    manifest = {"manifest_version": "case-manifest/1", "case_id": case_id, "created_at": now.isoformat(), "created_by": officer,
                "origin": origin, "lease": lease, "period": {"start": start, "end": end},
                "inputs": {"site": s, "pictures": pictures}, "tool_versions": {"app": cases.APP_VERSION}, "simulated": True}
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    key = f"cases/{case_id}/manifest.json"
    sha = put_derived_object(key, payload, "application/json")
    facts = _facts(s, r, lease)
    with cursor() as cur:
        cur.execute("""INSERT INTO enforcement_cases (case_id, lease_id, period_start, period_end, origin, lease,
                         created_by, manifest_key, manifest_sha256) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (case_id, alert["lease_id"], start, end, Jsonb(origin), Jsonb(lease), officer, key, sha))
        for f in facts:
            cur.execute("""INSERT INTO case_facts (case_id, fact_id, kind, statement_en, statement_mr, data, sources)
                           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                        (case_id, f["fact_id"], f["kind"], f["statement_en"], f["statement_mr"], Jsonb({}), f["sources"]))
        cases._audit(cur, officer, "case", case_id, "opened",
                     {"lease_id": alert["lease_id"], "origin": origin, "manifest_sha256": sha, "facts_proposed": len(facts)})
    return case_id


def draft_order(case_id: str, officer: str, note: str) -> None:
    """The Collector approved: use the AI finding as an approved fact and draft the order for signing."""
    ids = [f["fact_id"] for f in cases.get_case(case_id)["facts"]]
    cases.review_facts(case_id, officer, approve=ids, reject=[], note=note)
    cases.draft_documents(case_id, officer, "halt_order")


def orders_this_month(district: str | None) -> int:
    return one("""SELECT count(*)::int AS n FROM lease_alerts WHERE stage='order_issued' AND jsonb_exists(reason, 'site')
                  AND date_trunc('month', updated_at) = date_trunc('month', now())
                  AND (%(d)s::text IS NULL OR district=%(d)s::text)""", {"d": district})["n"]
