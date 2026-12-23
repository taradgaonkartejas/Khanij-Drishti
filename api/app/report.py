"""Executive report (flow F7): one PDF per district and period for DGM / Collector review.

English only for now: ReportLab cannot shape Devanagari conjuncts correctly, so Marathi stays in the
notice drafts (Markdown) until a shaping-capable renderer is added. Every figure comes from the same
risk/1 and permits.verify/1 results the screens use; the PDF is stored privately with its SHA-256.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any

from .db import cursor, rows
from .reconcile import verify_lease
from .risk import score

REPORT_VERSION = "exec-report/1"


def _inr_cr(v: float) -> str:
    return f"Rs {v / 1e7:,.2f} cr"


def build_report_data(district: str | None, start: str, end: str) -> dict[str, Any]:
    ids = [r["lease_id"] for r in rows(
        "SELECT lease_id FROM leases WHERE simulated AND coalesce(boundary_quality, '') <> 'showcase' AND (%(d)s::text IS NULL OR district=%(d)s::text) ORDER BY lease_id",
        {"d": district})]
    leases = []
    for lid in ids:
        recon = verify_lease(lid, start, end)
        risk = score(recon)
        q = recon["quantities"]
        leases.append({
            "lease_id": lid, "district": recon["lease"]["district"], "mineral": recon["lease"]["mineral"],
            "lessee": recon["lease"]["lessee"], "score": risk["score"], "level": risk["level"],
            "quota_state": recon["quota_state"], "flags": recon["flags"],
            "halt_recommended": risk["halt_recommended"], "halt_basis": risk["halt_basis"],
            "royalty_at_risk_inr": recon["royalty"]["royalty_at_risk_inr"],
            "used_t": max(q["measured_t"]["value"], q["dispatched_t"]["value"]),
            "allowed_t": q["allowed_t"]["value"],
            "top_factors": [f for f in risk["factors"] if f["points"] >= 1][:2],
        })
    leases.sort(key=lambda r: (-r["score"], -r["royalty_at_risk_inr"]))
    for n, r in enumerate(leases, start=1):
        r["rank"] = n

    halts = rows("""SELECT h.lease_id, h.status, h.basis, h.decided_by, h.decided_at, h.reason, h.case_id
                    FROM halt_recommendations h JOIN leases l USING (lease_id)
                    WHERE (%(d)s::text IS NULL OR l.district=%(d)s::text) ORDER BY h.created_at""", {"d": district})
    cases = rows("""SELECT c.case_id, c.lease_id, c.status, c.created_by, c.created_at,
                           (SELECT count(*) FROM case_documents d WHERE d.case_id=c.case_id
                              AND d.status='approved')::int AS approved_documents
                    FROM enforcement_cases c WHERE (%(d)s::text IS NULL OR c.lease->>'district'=%(d)s::text)
                    ORDER BY c.created_at""", {"d": district})
    over = [r for r in leases if r["quota_state"] == "over"]
    kpis = {
        "leases_monitored": len(leases),
        "high_risk": sum(r["level"] == "high" for r in leases),
        "medium_risk": sum(r["level"] == "medium" for r in leases),
        "leases_over_quota": len(over),
        "tonnes_over_quota": round(sum(r["used_t"] - r["allowed_t"] for r in over), 1),
        "royalty_at_risk_inr": round(sum(r["royalty_at_risk_inr"] for r in leases)),
        "halts_pending": sum(h["status"] == "pending" for h in halts),
        "halts_approved": sum(h["status"] == "approved" for h in halts),
        "halts_rejected": sum(h["status"] == "rejected" for h in halts),
        "cases_open": sum(c["status"] != "closed" for c in cases),
        "documents_approved": sum(c["approved_documents"] for c in cases),
    }
    return {"report_version": REPORT_VERSION, "district": district or "All districts",
            "period": {"start": start, "end": end},
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "kpis": kpis, "leases": leases, "halts": halts, "cases": cases, "simulated": True,
            "caveats": [
                "All lease, permit, transit, weighbridge and MCDR records are SIMULATED for this demonstration.",
                "Bulk densities and royalty rates are placeholders; replace with current DGM / GR values.",
                "Satellite change is a candidate for review, not a finding of illegal mining.",
                "Risk scores rank leases for review. Halts are recommendations until an officer approves them.",
            ]}


def render_pdf(data: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=17, spaceAfter=2, alignment=0)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#444444"))
    ink, line, band = colors.HexColor("#1f2a37"), colors.HexColor("#c9ced6"), colors.HexColor("#eef1f5")
    level_colour = {"high": colors.HexColor("#b42318"), "medium": colors.HexColor("#b54708"),
                    "low": colors.HexColor("#3b6e3b")}

    def esc(s: Any) -> str:
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def table(rows_, widths, header=True):
        t = Table(rows_, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
        style = [("FONT", (0, 0), (-1, -1), "Helvetica", 8), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("LINEBELOW", (0, 0), (-1, -1), 0.3, line), ("TOPPADDING", (0, 0), (-1, -1), 3),
                 ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        if header:
            style += [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8), ("BACKGROUND", (0, 0), (-1, 0), band),
                      ("TEXTCOLOR", (0, 0), (-1, 0), ink)]
        t.setStyle(TableStyle(style))
        return t

    k, p = data["kpis"], data["period"]
    story = [
        Paragraph("Khanij Drishti | Executive report", h1),
        Paragraph(f"<b>{esc(data['district'])}</b> &nbsp;|&nbsp; {p['start']} to {p['end']} &nbsp;|&nbsp; "
                  f"generated {esc(data['generated_at'])} &nbsp;|&nbsp; CS Tech AI", body),
        Spacer(1, 3),
        Paragraph("<font color='#b42318'><b>SIMULATED DATA FOR DEMONSTRATION.</b></font> "
                  "Not for enforcement without verification by the competent authority.", small),
        Paragraph("Summary", h2),
    ]
    tiles = [("Leases monitored", k["leases_monitored"]),
             ("High / medium risk", f"{k['high_risk']} / {k['medium_risk']}"),
             ("Over quota", f"{k['leases_over_quota']} ({k['tonnes_over_quota']:,.0f} t)"),
             ("Royalty at risk*", _inr_cr(k["royalty_at_risk_inr"])),
             ("Halt recs (pending / approved / rejected)",
              f"{k['halts_pending']} / {k['halts_approved']} / {k['halts_rejected']}"),
             ("Cases open / documents approved", f"{k['cases_open']} / {k['documents_approved']}")]
    grid = [[Paragraph(f"<font size=7.5 color='#555555'>{esc(a)}</font><br/><font size=13><b>{esc(b)}</b></font>",
                       body) for a, b in tiles[i:i + 3]] for i in (0, 3)]
    g = Table(grid, colWidths=[60 * mm] * 3)
    g.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, line), ("INNERGRID", (0, 0), (-1, -1), 0.4, line),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [g, Paragraph("* At placeholder royalty rates; sum of unaccounted, overweight and undeclared tonnes.",
                           small)]

    story.append(Paragraph("Leases ranked by risk", h2))
    rows_ = [["#", "Lease", "Mineral", "Score", "Quota", "Flags", "Royalty at risk", "Halt rec."]]
    for r in data["leases"]:
        rows_.append([r["rank"], r["lease_id"], r["mineral"],
                      Paragraph(f"<font color='{level_colour[r['level']].hexval().replace('0x', '#')}'><b>"
                                f"{r['score']:.0f}</b> {r['level']}</font>", body),
                      f"{r['used_t'] / r['allowed_t'] * 100:.0f}%" if r["allowed_t"] else "-",
                      Paragraph(esc(", ".join(f.replace("_", " ") for f in r["flags"]) or "none"), small),
                      _inr_cr(r["royalty_at_risk_inr"]) if r["royalty_at_risk_inr"] else "-",
                      Paragraph(esc(", ".join(b.replace("_", " ") for b in r["halt_basis"]) or "-"), small)])
    story.append(table(rows_, [7 * mm, 28 * mm, 23 * mm, 21 * mm, 13 * mm, 40 * mm, 22 * mm, 26 * mm]))

    story.append(Paragraph("Why these leases rank high", h2))
    for r in [x for x in data["leases"] if x["level"] != "low"][:6]:
        why = "; ".join(f"{f['factor'].replace('_', ' ')} ({f['points']:.0f} pts): {f['detail'].rstrip('.')}"
                        for f in r["top_factors"])
        story.append(Paragraph(f"<b>{esc(r['lease_id'])}</b> ({esc(r['lessee'])}) - {esc(why)}", body))
        story.append(Spacer(1, 2))

    story.append(Paragraph("Actions taken", h2))
    if data["halts"]:
        hr = [["Lease", "Halt rec. status", "Basis", "Decided by", "Reason", "Case"]]
        for h in data["halts"]:
            hr.append([h["lease_id"], h["status"],
                       Paragraph(esc(", ".join(b.replace("_", " ") for b in h["basis"])), small),
                       Paragraph(esc(h["decided_by"] or "-"), small), Paragraph(esc(h["reason"] or "-"), small),
                       h["case_id"] or "-"])
        story.append(table(hr, [28 * mm, 25 * mm, 32 * mm, 27 * mm, 41 * mm, 27 * mm]))
    else:
        story.append(Paragraph("No halt recommendations raised in this scope yet.", body))
    if data["cases"]:
        story.append(Spacer(1, 4))
        cr = [["Case", "Lease", "Status", "Opened by", "Opened", "Docs approved"]]
        for c in data["cases"]:
            cr.append([c["case_id"], c["lease_id"], c["status"].replace("_", " "),
                       Paragraph(esc(c["created_by"]), small), str(c["created_at"])[:10], c["approved_documents"]])
        story.append(table(cr, [28 * mm, 28 * mm, 32 * mm, 37 * mm, 25 * mm, 30 * mm]))

    story.append(Paragraph("Method and caveats", h2))
    story.append(Paragraph(
        "Risk score (risk/1) = sum of weight x value over cited factors, capped at 100; high >= 50. "
        "Reconciliation (permits.verify/1) compares survey-measured removal, e-TP dispatch, weighbridge and MCDR "
        "returns against the approved quota. Satellite change (change.detect/1, Sentinel-2 dBSI/dNDVI) is "
        "intersected with lease boundaries and a 500 m audit ring. Each case freezes its evidence in a "
        "SHA-256-hashed manifest.", body))
    for c in data["caveats"]:
        story.append(Paragraph(f"- {esc(c)}", small))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(15 * mm, 10 * mm, f"Khanij Drishti {data['report_version']} | SIMULATED DATA | "
                                            f"{data['district']} {p['start']} to {p['end']}")
        canvas.drawRightString(195 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=f"Khanij Drishti executive report - {data['district']}",
                            author="CS Tech AI - Khanij Drishti", subject="SIMULATED DATA")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def generate(district: str | None, start: str, end: str, actor: str = "system") -> tuple[bytes, str, str]:
    """Build, store privately and audit one report. Returns (pdf, sha256, object_key)."""
    from psycopg.types.json import Jsonb
    from .storage import put_derived_object
    data = build_report_data(district, start, end)
    pdf = render_pdf(data)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    key = f"reports/{(district or 'all').lower()}_{start}_{end}_{stamp}.pdf"
    sha = put_derived_object(key, pdf, "application/pdf")
    with cursor() as cur:
        cur.execute("""INSERT INTO audit_log (actor, entity, entity_id, action, detail)
                       VALUES (%s, 'report', %s, 'generated', %s)""",
                    (actor, key, Jsonb({"sha256": sha, "district": district, "start": start, "end": end,
                                        "kpis": data["kpis"]})))
    return pdf, sha, key
