"""Case facts and English/Marathi document drafts (plan section 6.8, flow F3).

Facts are proposed from the evidence (reconciliation, boundary audit, risk). An officer approves or
rejects each one. Notices and draft orders are built ONLY from approved facts; nothing else in the
evidence can reach the text. Drafts are never sent by the system.
"""
from __future__ import annotations

from typing import Any

DISTRICT_MR = {"Chandrapur": "चंद्रपूर", "Gadchiroli": "गडचिरोली", "Nagpur": "नागपूर", "Bhandara": "भंडारा",
               "Jalgaon": "जळगाव", "Dhanbad": "धनबाद", "Udaipur": "उदयपूर", "Yavatmal": "यवतमाळ", "Wardha": "वर्धा"}
# Dative ("for <mineral>") forms; Marathi joins the postposition to an oblique stem.
MINERAL_MR_FOR = {"coal": "कोळशासाठी", "limestone": "चुनखडीसाठी", "iron ore": "लोहखनिजासाठी",
                  "manganese ore": "मँगनीज खनिजासाठी", "sand": "वाळूसाठी"}
MINERAL_MR = {"coal": "कोळसा", "limestone": "चुनखडी", "iron ore": "लोह खनिज", "manganese ore": "मँगनीज खनिज",
              "sand": "वाळू"}


def _t(x: float) -> str:
    return f"{x:,.0f}"


def _cr(inr: float) -> str:
    return f"₹ {inr:,.0f} (₹ {inr / 1e7:,.2f} crore)"


def _cr_mr(inr: float) -> str:
    return f"₹ {inr:,.0f} (₹ {inr / 1e7:,.2f} कोटी)"


def propose_facts(recon: dict[str, Any], risk: dict[str, Any]) -> list[dict[str, Any]]:
    lease, q, period = recon["lease"], recon["quantities"], recon["period"]
    gaps = {g["gap"]: g for g in recon["gaps"]}
    checks = {c["check"]: c for c in recon["checks"]}
    mr_min = MINERAL_MR.get(lease["mineral"], lease["mineral"])
    span = f"{period['start']} to {period['end']}"
    span_mr = f"{period['start']} ते {period['end']}"
    facts = [{
        "kind": "lease_identity",
        "statement_en": (f"Mining lease {lease['lease_id']} for {lease['mineral']} is held by {lease['lessee']}, "
                         f"valid from {lease['valid_from']} to {lease['valid_to']}."),
        "statement_mr": (f"{lease['lessee']} यांच्याकडे {MINERAL_MR_FOR.get(lease['mineral'], mr_min + ' या खनिजासाठी')} खाणपट्टा क्र. {lease['lease_id']} असून तो "
                         f"{lease['valid_from']} ते {lease['valid_to']} पर्यंत वैध आहे."),
        "data": {k: lease[k] for k in ("lease_id", "lessee", "mineral", "valid_from", "valid_to")},
        "sources": [recon["ilms"]["record_id"]] if recon.get("ilms") else [],
    }]
    audit = recon.get("boundary_audit")
    if audit and "outside_boundary_candidate" in (audit.get("flags") or []):
        ha = float(audit["outside_change_m2"]) / 10000
        facts.append({
            "kind": "outside_boundary_change",
            "statement_en": (f"Sentinel-2 imagery of {audit['before_date']} and {audit['after_date']} shows "
                             f"{ha:,.1f} ha of new ground disturbance within {audit['buffer_m']} m outside the lease boundary."),
            "statement_mr": (f"{audit['before_date']} व {audit['after_date']} च्या Sentinel-2 उपग्रह प्रतिमांमध्ये "
                             f"पट्टा हद्दीबाहेर {audit['buffer_m']} मीटरच्या आत {ha:,.1f} हेक्टर नवीन भूपृष्ठ बदल आढळला."),
            "data": {"outside_change_m2": audit["outside_change_m2"], "job_id": audit["job_id"]},
            "sources": [f"change.detect:{audit['job_id']}"],
        })
    if recon["quota_state"] == "over":
        used = max(q["measured_t"]["value"], q["dispatched_t"]["value"])
        facts.append({
            "kind": "over_quota",
            "statement_en": (f"From {span}, {_t(used)} t was extracted against an approved quota of "
                             f"{_t(q['allowed_t']['value'])} t."),
            "statement_mr": (f"{span_mr} या कालावधीत मंजूर {_t(q['allowed_t']['value'])} टन मर्यादेच्या तुलनेत "
                             f"{_t(used)} टन उत्खनन झाले."),
            "data": {"used_t": used, "allowed_t": q["allowed_t"]["value"]},
            "sources": gaps["over_quota"]["sources"],
        })
    if gaps["unaccounted_removal"]["flagged"]:
        g = gaps["unaccounted_removal"]
        facts.append({
            "kind": "unaccounted_removal",
            "statement_en": (f"Surveys measure {_t(q['measured_t']['value'])} t (± {_t(q['measured_t']['uncertainty_t_1sigma'])} t) "
                             f"removed from {span}, but e-Transit Passes cover only {_t(q['dispatched_t']['value'])} t: "
                             f"{_t(g['value_t'])} t is unaccounted."),
            "statement_mr": (f"{span_mr} या कालावधीत सर्वेक्षणानुसार {_t(q['measured_t']['value'])} टन "
                             f"(± {_t(q['measured_t']['uncertainty_t_1sigma'])} टन) उत्खनन झाले, परंतु ई-वाहतूक पासद्वारे "
                             f"केवळ {_t(q['dispatched_t']['value'])} टन वाहतूक नोंदली; {_t(g['value_t'])} टनाचा हिशोब नाही."),
            "data": {"value_t": g["value_t"]}, "sources": g["sources"],
        })
    if gaps["under_declaration"]["flagged"]:
        g = gaps["under_declaration"]
        facts.append({
            "kind": "under_declaration",
            "statement_en": (f"e-Transit Passes record {_t(q['dispatched_t']['value'])} t dispatched from {span}, but MCDR "
                             f"returns declare {_t(q['declared_t']['value'])} t: {_t(g['value_t'])} t not declared."),
            "statement_mr": (f"{span_mr} या कालावधीत ई-वाहतूक पासनुसार {_t(q['dispatched_t']['value'])} टन रवाना झाले, "
                             f"परंतु MCDR विवरणपत्रात केवळ {_t(q['declared_t']['value'])} टन घोषित केले; {_t(g['value_t'])} टन अघोषित राहिले."),
            "data": {"value_t": g["value_t"]}, "sources": g["sources"],
        })
    if gaps["transit_mismatch"]["flagged"]:
        g = gaps["transit_mismatch"]
        facts.append({
            "kind": "transit_mismatch",
            "statement_en": (f"Weighbridge records show {_t(q['weighed_t']['value'])} t against "
                             f"{_t(q['dispatched_t']['value'])} t on e-Transit Passes ({_t(g['value_t'])} t more)."),
            "statement_mr": (f"वजनकाटा नोंदीनुसार {_t(q['weighed_t']['value'])} टन, तर ई-वाहतूक पासवर "
                             f"{_t(q['dispatched_t']['value'])} टन ({_t(g['value_t'])} टन जास्त)."),
            "data": {"value_t": g["value_t"]}, "sources": g["sources"],
        })
    if checks["activity_after_expiry"]["status"] == "fail":
        c = checks["activity_after_expiry"]
        facts.append({
            "kind": "activity_after_expiry",
            "statement_en": f"The lease expired on {lease['valid_to']}; extraction continued after that date.",
            "statement_mr": f"पट्टा {lease['valid_to']} रोजी संपला; त्यानंतरही उत्खनन सुरू राहिले.",
            "data": {"valid_to": lease["valid_to"]}, "sources": c["sources"],
        })
    if checks["etp_night_passes"]["status"] == "fail":
        c = checks["etp_night_passes"]
        facts.append({
            "kind": "etp_night_passes",
            "statement_en": f"{c['detail']} Night transport is not permitted.",
            "statement_mr": (f"{q['dispatched_t']['passes']} पैकी {q['dispatched_t'].get('night_passes', 0)} "
                             f"ई-वाहतूक पास रात्री जारी झाले. रात्री वाहतुकीस परवानगी नाही."),
            "data": {}, "sources": c["sources"],
        })
    r = recon["royalty"]
    if r["royalty_at_risk_inr"] > 0:
        facts.append({
            "kind": "royalty_at_risk",
            "statement_en": (f"Royalty at risk is estimated at {_cr(r['royalty_at_risk_inr'])} at "
                             f"₹ {r['rate_inr_per_t']:,.0f} per tonne (placeholder rate)."),
            "statement_mr": (f"₹ {r['rate_inr_per_t']:,.0f} प्रति टन (तात्पुरता दर) प्रमाणे अंदाजे "
                             f"{_cr_mr(r['royalty_at_risk_inr'])} स्वामित्वधन धोक्यात आहे."),
            "data": {"royalty_at_risk_inr": r["royalty_at_risk_inr"]}, "sources": r["sources"],
        })
    env = recon.get("environment")
    if env and "vegetation_loss_outside" in env["flags"]:
        c = env["change"]
        facts.append({
            "kind": "vegetation_loss_outside",
            "statement_en": (f"Satellite screening between {c['before_date']} and {c['after_date']} shows "
                             f"{c['veg_loss_outside_ha']:.1f} ha of vegetation ({c['forest_loss_outside_ha']:.1f} ha "
                             f"forest) lost within 500 m outside the lease boundary."),
            "statement_mr": (f"{c['before_date']} ते {c['after_date']} दरम्यान उपग्रह छाननीत पट्टा हद्दीबाहेर "
                             f"५०० मीटरच्या आत {c['veg_loss_outside_ha']:.1f} हेक्टर वनस्पती आच्छादन "
                             f"({c['forest_loss_outside_ha']:.1f} हेक्टर वन) नष्ट झाल्याचे दिसते."),
            "data": {k: c[k] for k in ("veg_loss_outside_ha", "forest_loss_outside_ha", "before_date", "after_date")},
            "sources": env["sources"],
        })
    for i, f in enumerate(facts, start=1):
        f["fact_id"] = f"F{i:02d}"
    return facts


HEAD = {
    "show_cause_notice": {
        "en": "# SHOW-CAUSE NOTICE (DRAFT, DEMO DATA)",
        "mr": "# कारणे दाखवा नोटीस (मसुदा, डेमो माहिती)",
    },
    "halt_order": {
        "en": "# DRAFT ORDER: SUSPENSION OF MINING OPERATIONS PENDING INQUIRY (DEMO DATA)",
        "mr": "# आदेशाचा मसुदा: चौकशी पूर्ण होईपर्यंत खाणकाम स्थगित (डेमो माहिती)",
    },
}


def render(kind: str, lang: str, case: dict, facts: list[dict], officer: str, today: str) -> str:
    """Markdown draft from approved facts only. `facts` must already be filtered to status=approved."""
    if not facts:
        raise ValueError("No approved facts: approve at least one fact before drafting.")
    ident = next((f for f in facts if f["kind"] == "lease_identity"), None)
    body = [f for f in facts if f["kind"] != "lease_identity"]
    if not body:
        raise ValueError("Approve at least one finding (not only the lease identity) before drafting.")
    d = case["lease"]
    key = "statement_mr" if lang == "mr" else "statement_en"
    lines = [HEAD[kind][lang], ""]
    royalty = next((f for f in body if f["kind"] == "royalty_at_risk"), None)
    if lang == "en":
        lines += [f"**Office of the District Mining Officer, {d['district']}** | Ref: {case['case_id']} | Date: {today}", "",
                  f"To: {d['lessee']} (Mining lease {d['lease_id']})", ""]
        if ident:
            lines += [ident[key], ""]
        lines += [f"The following facts were verified by {officer} from the case evidence:", ""]
        lines += [f"{i}. {f[key]} ({f['fact_id']})" for i, f in enumerate(body, start=1)]
        lines += ["", f"Evidence manifest SHA-256: `{case['manifest_sha256']}`.", ""]
        if kind == "show_cause_notice":
            tail = ("You are directed to show cause within **15 days** why action should not be taken under "
                    "Section 21 of the MMDR Act, 1957 and the applicable State rules")
            lines.append(tail + (", including recovery of the royalty stated above." if royalty else "."))
        else:
            lines.append("Pending inquiry, mining operations on this lease are directed to be suspended. "
                         "The lessee may make a representation within **7 days**.")
        lines += ["", "*Draft prepared only from officer-approved facts. To be reviewed, edited and signed by the "
                      "competent authority before issue. This system does not send notices or orders.*"]
    else:
        lines += [f"**जिल्हा खनिकर्म अधिकारी कार्यालय, {DISTRICT_MR.get(d['district'], d['district'])}** | संदर्भ: {case['case_id']} | दिनांक: {today}", "",
                  f"प्रति: {d['lessee']} (खाणपट्टा क्र. {d['lease_id']})", ""]
        if ident:
            lines += [ident[key], ""]
        lines += [f"प्रकरणातील पुराव्यांवरून {officer} यांनी खालील बाबी पडताळल्या आहेत:", ""]
        lines += [f"{i}. {f[key]} ({f['fact_id']})" for i, f in enumerate(body, start=1)]
        lines += ["", f"पुरावा सूची SHA-256: `{case['manifest_sha256']}`.", ""]
        if kind == "show_cause_notice":
            tail = ("खाण व खनिज (विकास व विनियमन) अधिनियम, १९५७ चे कलम २१ व लागू राज्य नियमांनुसार कारवाई का करू नये, "
                    "याचा खुलासा **१५ दिवसांत** सादर करावा")
            lines.append(tail + ("; वर नमूद स्वामित्वधन वसुलीसह." if royalty else "."))
        else:
            lines.append("चौकशी पूर्ण होईपर्यंत या पट्ट्यावरील खाणकाम स्थगित करण्याचे निर्देश देण्यात येत आहेत. "
                         "पट्टाधारकाने **७ दिवसांत** म्हणणे सादर करावे.")
        lines += ["", "*हा मसुदा केवळ अधिकाऱ्यांनी मंजूर केलेल्या बाबींवरून तयार केला आहे. जारी करण्यापूर्वी सक्षम "
                      "प्राधिकाऱ्यांनी तपासून, दुरुस्त करून स्वाक्षरी करावी. ही प्रणाली नोटीस किंवा आदेश पाठवत नाही.*"]
    return "\n".join(lines) + "\n"
