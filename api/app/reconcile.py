"""`permits.verify`: L2 dispatch reconciliation and royalty at risk for one lease (plan section 6.6).

For a lease and a month range it compares five quantities, each traced to source records:

  measured    survey volume x bulk density            (or a measured volume passed by the caller)
  dispatched  e-TP tonnes                             (I3MS/I4MS)
  weighed     weighbridge tonnes
  declared    MCDR monthly returns
  allowed     approved monthly quota x months

and reports the gaps, quota state, validity, spatial audit result and royalty at risk. Thresholds are
deliberately simple and listed in the output. Results are review prompts for an officer, not findings.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from .connectors import StateSystems
from .minerals import mineral_config

CONTRACT_VERSION = "permits.verify/1"
GAP_TOLERANCE = 0.05          # a gap counts when it is over 5 % of the reference quantity
NIGHT_PASS_SHARE = 0.05       # flag when over 5 % of e-TPs are issued at night
QUOTA_APPROACHING = 0.90
DISCLAIMER = ("Reconciliation of SIMULATED records with placeholder densities and royalty rates. "
              "Gaps and royalty at risk are prompts for officer review, not findings or demands.")


def _months(start: str, end: str) -> list[str]:
    y, m = map(int, start.split("-"))
    out = []
    while f"{y}-{m:02d}" <= end:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _sum(records, key):
    return round(sum(float(r.get(key) or 0) for r in records), 1)


def _ids(records):
    return [r["record_id"] for r in records]


def _gap(name, formula, a, b, reference, sources, extra_tolerance=0.0):
    value = round(a - b, 1)
    threshold = max(GAP_TOLERANCE * reference, extra_tolerance)
    return {"gap": name, "formula": formula, "value_t": value,
            "pct_of_reference": round(100 * value / reference, 1) if reference else None,
            "threshold_t": round(threshold, 1), "flagged": value > threshold, "sources": sources}


def reconcile(lease: dict, start: str, end: str, systems: StateSystems, audit_row: dict | None = None,
              measured: dict | None = None) -> dict[str, Any]:
    """`lease` needs lease_id, mineral, valid_from, valid_to, approved_monthly_quota_t."""
    if start > end:
        raise ValueError("start month must not be after end month.")
    months = _months(start, end)
    lid = lease["lease_id"]
    cfg = mineral_config(lease["mineral"])
    ilms = systems.lease_record(lid)
    etp = systems.etp_monthly(lid, start, end)
    wb = systems.weighbridge_monthly(lid, start, end)
    mcdr = systems.mcdr_monthly(lid, start, end)
    royalty = systems.royalty_monthly(lid, start, end)

    if measured and measured.get("volume_m3") is not None:
        volume = float(measured["volume_m3"])
        sigma = float(measured.get("uncertainty_m3_1sigma") or 0)
        measured_sources = [measured.get("source") or "caller-supplied volume"]
        survey_note = "Measured volume supplied with the request."
    else:
        surveys = systems.survey_volumes(lid, start, end)
        volume = _sum(surveys, "volume_m3")
        sigma = sum(float(s.get("uncertainty_m3_1sigma") or 0) ** 2 for s in surveys) ** 0.5
        measured_sources = _ids(surveys)
        survey_note = "Sum of surveys whose period ends inside the range; partial quarters are not prorated."
    density = cfg["bulk_density_t_m3"]
    measured_t = round(volume * density, 1)
    measured_sigma_t = round(sigma * density, 1)
    dispatched_t, weighed_t, declared_t = _sum(etp, "dispatched_t"), _sum(wb, "weighed_t"), _sum(mcdr, "production_t")
    annual = lease.get("approved_annual_quota_t")
    allowed_t = round(float(annual) * len(months) / 12 if annual is not None
                      else float(lease["approved_monthly_quota_t"]) * len(months), 1)

    gaps = [
        _gap("unaccounted_removal", "measured - dispatched", measured_t, dispatched_t, max(dispatched_t, 1.0),
             measured_sources + _ids(etp), extra_tolerance=2 * measured_sigma_t),
        _gap("transit_mismatch", "weighed - dispatched", weighed_t, dispatched_t, max(dispatched_t, 1.0),
             _ids(wb) + _ids(etp)),
        _gap("under_declaration", "dispatched - declared", dispatched_t, declared_t, max(dispatched_t, 1.0),
             _ids(etp) + _ids(mcdr)),
        _gap("over_quota", "max(measured, dispatched) - allowed", max(measured_t, dispatched_t), allowed_t,
             max(allowed_t, 1.0), measured_sources + _ids(etp) + [f"ILMS-{lid}"]),
    ]

    used = max(measured_t, dispatched_t)
    quota_state = "over" if used > allowed_t else "approaching" if used > QUOTA_APPROACHING * allowed_t else "within"

    valid_to = date.fromisoformat(str(lease["valid_to"]))
    after_expiry = [m for m in months if m > valid_to.strftime("%Y-%m")]
    late_etp = [r for r in etp if r["month"] in after_expiry and float(r.get("dispatched_t") or 0) > 0]
    late_surveys = [r for r in (systems.survey_volumes(lid, start, end) if not measured else [])
                    if r["month"] in after_expiry and float(r.get("volume_m3") or 0) > 0]
    passes = sum(int(r.get("passes") or 0) for r in etp)
    night = sum(int(r.get("night_passes") or 0) for r in etp)

    checks = [
        {"check": "lease_validity",
         "status": "fail" if after_expiry else "pass",
         "detail": (f"Lease expired {valid_to.isoformat()}; {len(after_expiry)} month(s) of the range are after expiry."
                    if after_expiry else "Lease valid for the whole range."),
         "sources": [ilms["record_id"]] if ilms else []},
        {"check": "activity_after_expiry",
         "status": "fail" if (late_etp or late_surveys) else "pass",
         "detail": f"{len(late_etp)} e-TP month(s) and {len(late_surveys)} survey(s) show removal after expiry.",
         "sources": _ids(late_etp) + _ids(late_surveys)},
        {"check": "spatial_boundary",
         "status": ("no_data" if not audit_row or audit_row.get("job_id") is None
                    else "fail" if "outside_boundary_candidate" in audit_row.get("flags", []) else "pass"),
         "detail": (f"{audit_row['outside_change_m2']} m2 outside / {audit_row['inside_change_m2']} m2 inside "
                    f"({audit_row['before_date']} to {audit_row['after_date']})"
                    if audit_row and audit_row.get("job_id") else "No change.detect run for this AOI yet."),
         "sources": [f"change.detect:{audit_row['job_id']}"] if audit_row and audit_row.get("job_id") else []},
        {"check": "quota", "status": "fail" if quota_state == "over" else "warn" if quota_state == "approaching" else "pass",
         "detail": f"{used:,.0f} t of {allowed_t:,.0f} t allowed ({quota_state}).",
         "sources": measured_sources + _ids(etp) + [f"ILMS-{lid}"]},
        {"check": "etp_night_passes",
         "status": "fail" if passes and night / passes > NIGHT_PASS_SHARE else "pass",
         "detail": f"{night} of {passes} passes issued at night.", "sources": _ids(etp)},
    ]

    rate = cfg["royalty_inr_per_t"]
    unaccounted_t = max(0.0, measured_t - dispatched_t) if gaps[0]["flagged"] else 0.0
    overweight_t = max(0.0, weighed_t - dispatched_t) if gaps[1]["flagged"] else 0.0
    undeclared_t = max(0.0, dispatched_t - declared_t) if gaps[2]["flagged"] else 0.0
    paid = _sum(royalty, "royalty_paid_inr")
    royalty_out = {
        "rate_inr_per_t": rate, "placeholder_rate": True,
        "unaccounted_t": round(unaccounted_t, 1), "overweight_t": round(overweight_t, 1),
        "undeclared_t": round(undeclared_t, 1),
        "royalty_at_risk_inr": round((unaccounted_t + overweight_t + undeclared_t) * rate),
        "royalty_at_risk_unc_inr_1sigma": round(measured_sigma_t * rate) if unaccounted_t else 0,
        "royalty_due_on_dispatched_inr": round(dispatched_t * rate), "royalty_paid_inr": round(paid),
        "formula": "(unaccounted_t + overweight_t + undeclared_t) x rate; each term only when its gap is flagged",
        "sources": _ids(royalty) + measured_sources + _ids(etp) + _ids(wb) + _ids(mcdr),
    }

    # Month-by-month series for the reconciliation table and chart (flow F4). Surveys are quarterly,
    # so measured tonnes sit in the month the survey period ends. Each cell names its source record.
    surveys_in = [] if measured and measured.get("volume_m3") is not None else systems.survey_volumes(lid, start, end)
    by = lambda rows: {r["month"]: r for r in rows}
    e_m, w_m, d_m, s_m = by(etp), by(wb), by(mcdr), by(surveys_in)
    per_month_allowed = round(float(annual) / 12 if annual is not None else float(lease["approved_monthly_quota_t"]), 1)
    monthly = []
    for m in months:
        sv = s_m.get(m)
        monthly.append({
            "month": m,
            "measured_t": round(float(sv["volume_m3"]) * density, 1) if sv else None,
            "measured_unc_t_1sigma": round(float(sv.get("uncertainty_m3_1sigma") or 0) * density, 1) if sv else None,
            "dispatched_t": float(e_m[m]["dispatched_t"]) if m in e_m else None,
            "weighed_t": float(w_m[m]["weighed_t"]) if m in w_m else None,
            "declared_t": float(d_m[m]["production_t"]) if m in d_m else None,
            "allowed_t": per_month_allowed,
            "after_expiry": m in after_expiry,
            "sources": {k: v[m].get("record_id") for k, v in
                        (("measured", s_m), ("dispatched", e_m), ("weighed", w_m), ("declared", d_m)) if m in v},
        })
    records = {r["record_id"]: r for r in [*etp, *wb, *mcdr, *royalty, *surveys_in, *([ilms] if ilms else [])]
               if r.get("record_id")}

    flags = [g["gap"] for g in gaps if g["flagged"]] + \
            [c["check"] for c in checks if c["status"] == "fail" and c["check"] != "quota"]
    if quota_state == "over" and "over_quota" not in flags:
        flags.append("over_quota")
    return {
        "contract_version": CONTRACT_VERSION,
        "lease": {k: (str(lease[k]) if k in ("valid_from", "valid_to") else lease.get(k))
                  for k in ("lease_id", "aoi_id", "district", "mineral", "lessee", "valid_from", "valid_to",
                            "approved_monthly_quota_t", "planted_scenario", "simulated")},
        "ilms": ilms,
        "period": {"start": start, "end": end, "months": len(months)},
        "conversion": cfg,
        "quantities": {
            "measured_t": {"value": measured_t, "uncertainty_t_1sigma": measured_sigma_t, "volume_m3": round(volume),
                           "bulk_density_t_m3": density, "note": survey_note, "sources": measured_sources},
            "dispatched_t": {"value": dispatched_t, "passes": passes, "night_passes": night, "sources": _ids(etp)},
            "weighed_t": {"value": weighed_t, "sources": _ids(wb)},
            "declared_t": {"value": declared_t, "sources": _ids(mcdr)},
            "allowed_t": {"value": allowed_t, "sources": [f"ILMS-{lid}"]},
        },
        "monthly": monthly,
        "records": records,
        "gaps": gaps,
        "quota_state": quota_state,
        "checks": checks,
        "royalty": royalty_out,
        "boundary_audit": ({k: (str(audit_row[k]) if k == "job_id" else audit_row.get(k))
                            for k in ("job_id", "before_date", "after_date", "inside_change_m2", "outside_change_m2",
                                      "flags", "buffer_m")}
                           if audit_row and audit_row.get("job_id") else None),
        "flags": flags,
        "thresholds": {"gap_tolerance": GAP_TOLERANCE, "night_pass_share": NIGHT_PASS_SHARE,
                       "quota_approaching": QUOTA_APPROACHING},
        "simulated": True,
        "disclaimer": DISCLAIMER,
    }


class RecordsUnavailable(ValueError):
    """A real lease: no state-system records are connected, so reconciliation would only show invented numbers."""


class LeaseNotFound(LookupError):
    pass


def verify_lease(lease_id: str, start: str, end: str, measured: dict | None = None) -> dict[str, Any]:
    """Load the lease and its latest boundary-audit row from PostGIS, then reconcile against the
    configured state systems (the mock connectors today)."""
    from .audit import lease_audit
    from .connectors import state_systems
    from .db import one
    lease = one("SELECT * FROM leases WHERE lease_id=%s", (lease_id,))
    if not lease:
        raise LeaseNotFound(f"lease {lease_id} not found")
    if not lease["simulated"]:
        raise RecordsUnavailable(f"lease {lease_id} is a real lease: dispatch, weighbridge and MCDR records are not "
                                 "connected, so it can be audited for boundary change but not reconciled")
    from .environment import assess, environment_systems
    from .db import rows
    audit_row = next((r for r in lease_audit(aoi=lease["aoi_id"])["leases"] if r["lease_id"] == lease_id), None)
    recon = reconcile(lease, start, end, state_systems(), audit_row, measured)
    officer = {r["condition_id"]: r for r in rows(
        "SELECT condition_id, status, note, officer, updated_at FROM ec_checklist WHERE lease_id=%s", (lease_id,))}
    recon["environment"] = assess(lease, recon, environment_systems(), officer_status=officer)
    return recon
