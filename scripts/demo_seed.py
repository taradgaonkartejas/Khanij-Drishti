#!/usr/bin/env python3
"""Seed and smoke-check the demo through the public API (stdlib only, runs in WSL or Windows).

1. Make sure the seed tables are loaded.
2. Run change detection for each demo district (same-season Sentinel-2 pairs in PAIRS) unless a run exists.
3. Raise lease alerts and spread them over the guided flow so every role's inbox has one to open:
   GAD-202 stays with the mining officer, a real Chandrapur mine waits for the flying squad, GAD-201 waits
   for the Collector, and the quietest remaining alert is closed as no issue (Collector oversight tab).
   Chandrapur and Nagpur use real mine outlines (REAL_LEASE_DISTRICTS) with no records, so halts run on Gadchiroli.
   Halt recommendations stay pending: the Collector approves one live in the demo.
4. Call every endpoint the demo uses and save the executive report PDFs under data/demo/.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = os.environ.get("KD_API", "http://localhost:8000")
ROOT = Path(__file__).resolve().parent.parent
# The data pack may sit in data/ or one level down in data/Data.
DATA = next((p for p in (ROOT / "data", ROOT / "data" / "Data") if (p / "05_sentinel2").is_dir()), ROOT / "data")
S2 = DATA / "05_sentinel2"
DISTRICTS = ("Chandrapur", "Gadchiroli", "Nagpur")
# site -> scene pair and detector. Chandrapur keeps the rule its simulated leases were drawn around; elsewhere the
# AI method is used, because the rule mistakes fallow fields for digging (1,200 ha of them at Nagpur).
PAIRS = {
    "MH_Chandrapur_coal": ("S2_2024-01-08_cc0.tif", "S2_2025-12-28_cc0.tif", "baseline"),
    "MH_Surjagarh_Gadchiroli_iron": ("S2_2024-01-08_cc0.tif", "S2_2025-12-28_cc0.tif", "baseline"),
    "MH_Nagpur_manganese": ("S2_2024-01-13_cc0.tif", "S2_2025-12-13_cc0.tif", "baseline"),
    # Hyperspectral-check sites (real leases from OSM outlines): same-season Sentinel-2 pairs, two years apart.
    "JH_Jharia_coal": ("S2_2023-12-13_cc0.tif", "S2_2025-12-12_cc0.tif", "baseline"),
    "RJ_Zawar_zinc": ("S2_2024-01-07_cc0.tif", "S2_2025-12-12_cc0.tif", "baseline"),
}
OUT = ROOT / "data" / "demo"
failures: list[str] = []


def call(method: str, path: str, body: bytes | None = None, headers: dict | None = None, raw=False):
    req = urllib.request.Request(API + path, data=body, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = r.read()
    return data if raw else json.loads(data)


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'ok' if ok else 'FAIL'}] {name}{(': ' + detail) if detail else ''}")
    if not ok:
        failures.append(name)


def multipart(fields: dict[str, str], files: dict[str, Path]) -> tuple[bytes, str]:
    b = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, p in files.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{p.name}"\r\n'
                     f'Content-Type: image/tiff\r\n\r\n'.encode() + p.read_bytes() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def ensure_change_run(aoi: str) -> None:
    before, after, method = PAIRS[aoi]
    audit = call("GET", f"/lease-audit?aoi={aoi}")
    if audit["runs"]:
        print(f"  change run already present ({audit['runs'][0]['job_id']})")
        return
    files = {"before": S2 / aoi / before, "after": S2 / aoi / after}
    missing = [str(p) for p in files.values() if not p.is_file()]
    if missing:
        check(f"Sentinel-2 scenes present for {aoi} (python ai/fetch_sites.py s2)", False, ", ".join(missing))
        return
    body, ctype = multipart({"aoi_id": aoi, "before_date": before[3:13], "after_date": after[3:13], "method": method}, files)
    try:
        job = call("POST", "/change/detect", body, {"Content-Type": ctype})
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        if method != "ai" or exc.code != 503 or "model" not in detail.lower():
            raise
        # models/khanij_land.onnx is not installed: run the rule instead, and say so (it over-flags fallow fields).
        print("  AI model not installed (models/khanij_land.onnx); using the baseline rule. "
              "Expect extra crop-field candidates. Copy the model from the AI engineer and rerun with --fresh.")
        method = "baseline"
        body, ctype = multipart({"aoi_id": aoi, "before_date": before[3:13], "after_date": after[3:13],
                                 "method": method}, files)
        job = call("POST", "/change/detect", body, {"Content-Type": ctype})
    token = {"X-Job-Token": job["job_access_token"]}
    print(f"  change.detect queued ({job['job_id']}); waiting for the worker...")
    for _ in range(120):
        st = call("GET", f"/jobs/{job['job_id']}", headers=token)
        if st["status"] in ("complete", "failed", "rejected", "cancelled"):
            break
        time.sleep(3)
    check(f"change.detect completed ({method})", st["status"] == "complete", st.get("error_message") or st["status"])


def act(alert_id: str, action: str, actor: str, note: str) -> dict:
    body = json.dumps({"action": action, "actor": actor, "note": note}).encode()
    return call("POST", f"/lease-alerts/{alert_id}/actions", body, {"Content-Type": "application/json"})


def stage_demo_alerts() -> None:
    """Move fresh alerts (still with the officer, no answers yet) to one stage each. Re-runs leave them alone.
    Chandrapur and Nagpur use REAL mine outlines with no records, so the halt walkthrough runs on Gadchiroli
    (simulated records): GAD-202 stays with the officer, a real Nagpur mine with change outside its outline
    goes to the flying squad, GAD-201 (under-declared) waits for the Collector. Chandrapur, Jharia and Zawar alerts
    (LISS-IV and hyperspectral evidence) always stay with the officer, so the main walkthrough starts there."""
    alerts = call("GET", "/lease-alerts")
    fresh = {a["lease_id"]: a for a in alerts if a["stage"] == "officer_review" and not a.get("has_field_report")}
    staged = {a["stage"] for a in alerts}
    keep = "MH-GAD-ML-202"
    showcase = ("-CHD-", "-DHN-", "-UDR-")  # officer walkthrough sites: never handed off or closed by the seed
    if "field_check" not in staged:
        real = sorted((a for a in fresh.values() if not a["reason"].get("simulated", True)
                       and "-NGP-" in a["lease_id"]),
                      key=lambda a: -(a["reason"].get("outside_change_m2") or 0))
        if real:
            act(fresh.pop(real[0]["lease_id"])["alert_id"], "send_to_squad", "Mining Officer",
                "Satellite shows fresh digging beyond the mapped mine outline. Check on the ground who is working it.")
    if "awaiting_collector" not in staged:
        halt = [k for k in ("MH-GAD-ML-201", "MH-GAD-ML-202") if k in fresh]
        if halt:
            act(fresh.pop(halt[0])["alert_id"], "recommend_halt", "Mining Officer",
                "Production measured from the terrain is well above what was declared. Recommend a halt pending inquiry.")
    closed = [a for a in alerts if a["stage"] == "closed" and a.get("outcome") == "no_issue"]
    rest = sorted((a for k, a in fresh.items() if k != keep and not any(x in k for x in showcase)),
                  key=lambda a: (a["reason"].get("risk_score") or 0, a["reason"].get("outside_change_m2") or 0))
    if not closed and rest:
        act(rest[0]["alert_id"], "close", "Mining Officer",
            "Checked the imagery: no digging outside the lease. Nothing to act on.")
    alerts = call("GET", "/lease-alerts")
    by_stage = {}
    for a in alerts:
        by_stage.setdefault(a["stage"], []).append(a["lease_id"])
    for stage, who in (("officer_review", "mining officer"), ("field_check", "flying squad"),
                       ("awaiting_collector", "Collector")):
        check(f"{who} inbox", bool(by_stage.get(stage)), ", ".join(by_stage.get(stage, [])) or "empty")
    print(f"  [info] closed as no issue: {', '.join(by_stage.get('closed', [])) or 'none'}")


def main() -> int:
    try:
        health = call("GET", "/health")
    except (urllib.error.URLError, ConnectionError) as exc:
        print(f"API not reachable at {API}: {exc}")
        return 1
    print("==> Seed data")
    check("leases loaded", health["leases"] >= 6, f"{health['leases']} leases, {health['alerts']} alerts")

    for aoi in PAIRS:
        print(f"==> Satellite change ({aoi})")
        ensure_change_run(aoi)

    print("==> Halt recommendations")
    for district in DISTRICTS:
        raised = call("POST", f"/lease-alerts/scan?district={district}")
        check(f"lease alerts raised ({district})", bool(raised["created"] or raised["already_open"]),
              f"{len(raised['created'])} new, {len(raised['already_open'])} already open")
    for district in ("Dhanbad", "Udaipur"):  # hyperspectral-check sites: an alert only where change was found
        raised = call("POST", f"/lease-alerts/scan?district={district}")
        print(f"  [info] lease alerts ({district}): {len(raised['created'])} new, {len(raised['already_open'])} already open")
    stage_demo_alerts()
    scan = call("POST", "/halt-recommendations/scan")
    pending = call("GET", "/halt-recommendations?status=pending")
    check("halt queue", bool(pending), f"{len(scan['created'])} new, {len(pending)} pending")

    print("==> Smoke checks")
    audit = call("GET", "/lease-audit?district=Chandrapur")
    top = audit["leases"][0] if audit["leases"] else {}
    real = [r["lease_id"] for r in audit["leases"] if not r.get("simulated", True)]
    check("Chandrapur: real mine outlines audited", len(real) >= 2 and len(real) == len(audit["leases"]),
          f"{', '.join(real) or 'none'} (top: {top.get('lease_id')})")
    ngp = call("GET", "/lease-audit?district=Nagpur")["leases"]
    real_n = [r["lease_id"] for r in ngp if not r.get("simulated", True)]
    check("Nagpur: real mine outlines audited", bool(real_n) and len(real_n) == len(ngp), ", ".join(real_n) or "none")
    gad = {r["lease_id"]: r["flags"] for r in call("GET", "/lease-audit?district=Gadchiroli")["leases"]}
    check("Gadchiroli: GAD-202 digging outside its lease", "outside_boundary_candidate" in gad.get("MH-GAD-ML-202", []),
          ", ".join(f"{k[-3:] if 'ML' in k else k}={','.join(v)}" for k, v in gad.items()))
    risk = call("GET", "/risk")
    check("risk ranking (simulated leases, Gadchiroli)", risk["count"] >= 3, ", ".join(f"{r['lease_id'][-3:]}={r['score']:.0f}"
                                                      for r in risk["leases"]))
    rec = call("GET", "/leases/MH-GAD-ML-201/reconciliation")
    check("reconciliation GAD-201", bool(rec["flags"]),
          f"royalty at risk Rs {rec['royalty']['royalty_at_risk_inr'] / 1e7:.1f} cr (placeholder rate)")
    env_id = "MH-GAD-ML-202"   # /environment needs records; real leases answer 409
    env = call("GET", f"/leases/{env_id}/environment")
    check(f"environment {env_id}", "flags" in env, env.get("detail", "")[:70])
    sar = call("GET", "/sar/layers?aoi=MH_Chandrapur_coal")
    check("SAR layers", sar["count"] > 0, f"{sar['count']} layers")
    OUT.mkdir(parents=True, exist_ok=True)
    for district in DISTRICTS:
        pdf = call("GET", f"/reports/executive?district={district}", raw=True)
        (OUT / f"report_{district.lower()}.pdf").write_bytes(pdf)
        check(f"executive report {district}", pdf.startswith(b"%PDF-"), f"data/demo/report_{district.lower()}.pdf")

    print("\nGuided flow: open http://localhost:8080/app/ and switch Preview role to walk each inbox.")
    print("\nPending halt recommendations:")
    for r in pending:
        print(f"  {r['lease_id']:15} {','.join(r['basis']):28} {r['rec_id']}")
    print("\nWeb app http://localhost:8080/app/   API docs http://localhost:8000/docs")
    if failures:
        print(f"\n{len(failures)} check(s) failed: {', '.join(failures)}")
        return 1
    print("\nDemo ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
