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
    real = real_lease_audit(district)
    caveats = ["Satellite change is a candidate for review, not a finding of illegal mining."]
    if leases:
        caveats = ["All lease, permit, transit, weighbridge and MCDR records are SIMULATED for this demonstration.",
                   "Bulk densities and royalty rates are placeholders; replace with current DGM / GR values.",
                   *caveats,
                   "Risk scores rank leases for review. Halts are recommendations until an officer approves them."]
    if real:
        caveats.append("Real leases use the mapped mine outline (OpenStreetMap), not the legal lease boundary; no "
                       "dispatch or production records are connected for them, so they are audited from satellite "
                       "data only and never reconciled or recommended for a halt.")
    return {"report_version": REPORT_VERSION, "district": district or "All districts",
            "period": {"start": start, "end": end},
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "kpis": kpis, "leases": leases, "halts": halts, "cases": cases, "real_leases": real,
            "simulated": bool(leases), "caveats": caveats}


DEPTH_RANGE_M = (5.0, 15.0)   # assumed working depth for the area-based estimate (no recent DEM)


def _density(mineral: str | None) -> tuple[str, float] | None:
    """Placeholder bulk density for a free-text mineral ('coal (opencast + fires)' -> coal)."""
    from .minerals import MINERALS
    m = (mineral or "").lower()
    for key, cfg in MINERALS.items():
        if key.split()[0] in m:
            return key, cfg["bulk_density_t_m3"]
    return None


def removal_estimate(area_ha: float | None, mineral: str | None) -> dict[str, Any] | None:
    """Material moved over the dug area: area x assumed depth range x placeholder density. An ESTIMATE for
    ranking and field planning only; a survey or drone DEM replaces it (lease.volume/1)."""
    if not area_ha:
        return None
    lo, hi = (area_ha * 1e4 * d for d in DEPTH_RANGE_M)
    dens = _density(mineral)
    return {"area_ha": area_ha, "depth_m": list(DEPTH_RANGE_M), "volume_m3": [round(lo), round(hi)],
            "density_t_m3": dens[1] if dens else None, "density_of": dens[0] if dens else None,
            "tonnes": [round(lo * dens[1]), round(hi * dens[1])] if dens else None, "basis": "area_x_depth_range"}


def clearances(lease_id: str) -> list[dict[str, Any]]:
    """Public clearance / capacity records for a real lease (app/reference_leases/clearances.csv): environmental
    clearance (PARIVESH / MoEF&CC), consent to operate (state PCB), stated capacity or reported production."""
    import csv
    from pathlib import Path
    path = Path(__file__).parent / "reference_leases" / "clearances.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [{**r, "capacity_mtpa": float(r["capacity_mtpa"]) if r["capacity_mtpa"] else None}
                for r in csv.DictReader(f) if r["lease_id"] == lease_id]


def _years(period: str | None) -> float | None:
    """'2024-01-10 to 2025-12-30' -> 1.97 years."""
    try:
        a, b = (datetime.fromisoformat(x.strip()) for x in (period or "").split(" to "))
        return max((b - a).days / 365.25, 0.25)
    except ValueError:
        return None


def measured_volume(lease_id: str, mineral: str | None) -> dict[str, Any] | None:
    """The latest saved volume run whose after-DEM is a survey DEM uploaded for the lease (lease.volume/1)."""
    from .lease_volume import SURVEY_PREFIX
    r = rows("""SELECT before_dem, after_dem, summary, measured_at FROM lease_volume_runs
                WHERE lease_id=%s AND after_dem LIKE %s ORDER BY measured_at DESC LIMIT 1""",
             (lease_id, SURVEY_PREFIX + "%"))
    if not r:
        return None
    sm, dens = r[0]["summary"] or {}, _density(mineral)
    cut = [float(sm.get("lease_cut_m3") or 0), float(sm.get("ring_cut_m3") or 0)]
    return {"basis": "survey_dem", "inside_m3": round(cut[0]), "outside_m3": round(cut[1]),
            "density_t_m3": dens[1] if dens else None,
            "outside_t": round(cut[1] * dens[1]) if dens else None, "inside_t": round(cut[0] * dens[1]) if dens else None,
            "dems": f"{r[0]['before_dem']} -> {r[0]['after_dem']}", "measured_at": str(r[0]["measured_at"])[:10]}


def _thumb(site: dict[str, Any]) -> bytes | None:
    """Before | after image of a before/after site (LISS-IV if present, else the photo pair) with the mine outline
    (teal) and dug patches (red) drawn on. PNG bytes, or None."""
    from PIL import Image, ImageDraw
    from . import before_after as ba
    pair = site.get("liss") or site
    paths = [ba.file_path(pair[side].get("photo") or "") for side in ("before", "after")]
    if not all(paths):
        return None
    w, so, e, n = site["bounds"]
    tiles = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        im.thumbnail((420, 420))
        d = ImageDraw.Draw(im)
        W, H = im.size

        def xy(ring):
            return [((x - w) / (e - w) * W, (n - y) / (n - so) * H) for x, y in ring]

        def rings(g):
            polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
            return [r for poly in polys for r in poly[:1]]
        for g in [x["geometry"] for x in site.get("digging") or []]:
            for r in rings(g):
                d.line(xy(r), fill=(220, 38, 38), width=2)
        if (site.get("lease") or {}).get("geometry"):
            for r in rings(site["lease"]["geometry"]):
                d.line(xy(r), fill=(13, 148, 136), width=3)
        tiles.append(im)
    out = Image.new("RGB", (tiles[0].width + tiles[1].width + 8, max(t.height for t in tiles)), "white")
    out.paste(tiles[0], (0, 0))
    out.paste(tiles[1], (tiles[0].width + 8, 0))
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


STEP_LABEL = {"ground": "Hyperspectral check", "alert": "Alert", "boundary": "Boundary", "volume": "Volume",
              "decide": "Decide"}


def real_lease_audit(district: str | None) -> list[dict[str, Any]]:
    """Real leases (mapped outlines, no records) with their latest alert: satellite change outside the outline,
    the hyperspectral before/after figures where a site exists, and the officer's answers so far."""
    from . import before_after as ba
    out = []
    for r in rows("""SELECT l.lease_id, l.district, l.mineral, l.lessee, l.boundary_quality,
                            a.alert_id, a.stage, a.reason, a.steps, a.outcome, a.closed_note, a.field_report,
                            jsonb_array_length(coalesce(a.field_photos, '[]'::jsonb)) AS photos
                     FROM leases l LEFT JOIN LATERAL (
                       SELECT * FROM lease_alerts x WHERE x.lease_id = l.lease_id ORDER BY x.created_at DESC LIMIT 1) a ON true
                     WHERE NOT l.simulated AND coalesce(l.boundary_quality, '') <> 'showcase'
                       AND (%(d)s::text IS NULL OR l.district=%(d)s::text)
                     ORDER BY a.alert_id IS NULL, l.district, l.lease_id""", {"d": district}):
        reason = r["reason"] or {}
        site = ba.site_for_lease(r["lease_id"])
        dug = ba.dug(site) if site else None
        emit = (site or {}).get("emit")
        steps = r["steps"] or {}
        fr = r["field_report"] or {}
        pair = (site or {}).get("liss") or site
        out.append({
            "lease_id": r["lease_id"], "district": r["district"], "mineral": r["mineral"], "lessee": r["lessee"],
            "alert_id": r["alert_id"], "stage": r["stage"], "outcome": r["outcome"],
            "outside_change_ha": round(float(reason.get("outside_change_m2") or 0) / 1e4, 2) if r["alert_id"] else None,
            "dug_total_ha": dug[0] if dug else None, "dug_outside_ha": dug[1] if dug else None,
            "dug_period": f"{site['before'].get('date') or '?'} to {site['after'].get('date') or '?'}" if site else None,
            "emit_newly_exposed_ha": emit.get("newly_exposed_ha") if emit else None,
            "emit_period": f"{emit['before']['date']} to {emit['after']['date']}" if emit else None,
            "emit_classes": [{"label": c["label"], "before": emit["area_ha"]["before"].get(c["key"], 0),
                              "after": emit["area_ha"]["after"].get(c["key"], 0)} for c in emit["classes"]]
            if emit else [],
            "estimate": removal_estimate(dug[1] if dug else (float(reason.get("outside_change_m2") or 0) / 1e4
                                                              if r["alert_id"] else None), r["mineral"]),
            "measured": measured_volume(r["lease_id"], r["mineral"]),
            "clearances": clearances(r["lease_id"]),
            "estimate_of": "dug outside the outline" if dug else "Sentinel-2 change outside the outline",
            "sources": ([f"Dug: {site.get('source') or ''}"] if site else [])
                       + ([f"EMIT {emit['before']['date']} / {emit['after']['date']}"] if emit else [])
                       + ([f"LISS-IV {pair['before'].get('date')} / {pair['after'].get('date')}"]
                          if site and site.get("liss") else []),
            "field": ({"seen": fr.get("illegal_activity_seen"), "note": fr.get("note"), "by": fr.get("by"),
                       "photos": r["photos"]} if fr else ({"seen": None, "photos": r["photos"]} if r["photos"] else None)),
            "site_id": site["id"] if site else None,
            "answers": [f"{STEP_LABEL.get(k, k)}: {str(v.get('answer') or '').replace('_', ' ')}"
                        + (f" ({v['note']})" if v.get("note") else "")
                        for k, v in steps.items() if isinstance(v, dict) and (v.get("answer") or v.get("note"))],
        })
    return out


def render_pdf(data: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=17, spaceAfter=2, alignment=0)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=4)
    h3 = ParagraphStyle("h3", parent=ss["Heading3"], fontSize=10, spaceBefore=6, spaceAfter=3)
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
                  "Not for enforcement without verification by the competent authority.", small)
        if data["simulated"] else
        Paragraph("<b>Real leases, satellite audit only.</b> Mapped mine outlines, no dispatch or production "
                  "records. Not for enforcement without verification by the competent authority.", small),
    ]
    if data["leases"]:
        story.append(Paragraph("Summary", h2))
    tiles = [("Leases monitored", k["leases_monitored"]),
             ("High / medium risk", f"{k['high_risk']} / {k['medium_risk']}"),
             ("Over quota", f"{k['leases_over_quota']} ({k['tonnes_over_quota']:,.0f} t)"),
             ("Royalty at risk*", _inr_cr(k["royalty_at_risk_inr"])),
             ("Halt recs (pending / approved / rejected)",
              f"{k['halts_pending']} / {k['halts_approved']} / {k['halts_rejected']}"),
             ("Cases open / documents approved", f"{k['cases_open']} / {k['documents_approved']}")]
    grid = [[Paragraph(f"<font size=7.5 color='#555555'>{esc(a)}</font><br/><font size=13><b>{esc(b)}</b></font>",
                       body) for a, b in tiles[i:i + 3]] for i in (0, 3)]
    g = Table(grid, colWidths=[60 * mm] * 3) if data["leases"] else None
    if g is not None:
        g.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, line), ("INNERGRID", (0, 0), (-1, -1), 0.4, line),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story += [g, Paragraph("* At placeholder royalty rates; sum of unaccounted, overweight and undeclared "
                               "tonnes.", small)]

    def f2(v: Any) -> str:
        return "-" if v is None else f"{v:,.1f}"

    if data["real_leases"]:
        story.append(Paragraph("Real leases: satellite audit", h2))
        rr = [["Lease", "Operator", "Alert / stage", "Allowed / yr", "S2 outside", "Dug total / outside",
               "EMIT exposed"]]
        for r in data["real_leases"]:
            stage = (f"{r['alert_id']}<br/>{esc((r['outcome'] or r['stage'] or '').replace('_', ' '))}"
                     if r["alert_id"] else "no alert")
            rr.append([Paragraph(f"<b>{esc(r['lease_id'])}</b><br/>{esc(r['district'])}, {esc(r['mineral'])}", small),
                       Paragraph(esc(r["lessee"]), small), Paragraph(stage, small),
                       Paragraph("<br/>".join(f"{c['capacity_mtpa']:g} Mt ({esc(c['kind'])})" for c in r["clearances"]
                                              if c["capacity_mtpa"] and c["kind"] != "production") or "-", small),
                       f"{f2(r['outside_change_ha'])} ha" if r["outside_change_ha"] is not None else "-",
                       Paragraph(f"{f2(r['dug_total_ha'])} / {f2(r['dug_outside_ha'])} ha<br/>"
                                 f"<font size=6.5>{esc(r['dug_period'])}</font>", small)
                       if r["dug_total_ha"] is not None else "-",
                       Paragraph(f"{f2(r['emit_newly_exposed_ha'])} ha<br/><font size=6.5>{esc(r['emit_period'])}"
                                 f"</font>", small) if r["emit_newly_exposed_ha"] is not None else "-"])
        story.append(table(rr, [38 * mm, 23 * mm, 22 * mm, 20 * mm, 17 * mm, 32 * mm, 28 * mm]))
        from reportlab.platypus import Image as RLImage, KeepTogether
        from . import before_after as ba

        def fnum(v: float) -> str:
            return f"{v / 1e6:,.1f} million" if v >= 1e6 else f"{v:,.0f}"

        for r in [x for x in data["real_leases"] if x["alert_id"]]:
            block = [Paragraph(f"{esc(r['lease_id'])} - {esc(r['lessee'])}", h3)]
            site = ba.site_for_lease(r["lease_id"]) if r["site_id"] else None
            if site:
                png = _thumb(site)
                if png:
                    img = RLImage(io.BytesIO(png))
                    scale = 120 * mm / img.imageWidth
                    img.drawWidth, img.drawHeight = img.imageWidth * scale, img.imageHeight * scale
                    img.hAlign = "LEFT"
                    block += [img, Paragraph("Before (left) and after (right). Teal: mapped mine outline. "
                                             "Red: dug patches.", small)]
            m, est = r["measured"], r["estimate"]
            if m:
                t = f", about {fnum(m['outside_t'])} t outside at {m['density_t_m3']} t/m3" if m["outside_t"] else ""
                block.append(Paragraph(f"<b>Material moved (measured, survey DEM {esc(m['dems'])}, "
                                       f"{m['measured_at']}):</b> {fnum(m['outside_m3'])} m3 outside the outline, "
                                       f"{fnum(m['inside_m3'])} m3 inside{t}.", body))
            elif est:
                t = (f" x {est['density_t_m3']} t/m3 ({esc(est['density_of'])}, placeholder) = "
                     f"<b>{fnum(est['tonnes'][0])} to {fnum(est['tonnes'][1])} t</b>") if est["tonnes"] else ""
                block.append(Paragraph(
                    f"<b>Material moved (ESTIMATE):</b> {est['area_ha']:,.1f} ha {esc(r['estimate_of'])} x "
                    f"{est['depth_m'][0]:.0f} to {est['depth_m'][1]:.0f} m assumed depth = "
                    f"{fnum(est['volume_m3'][0])} to {fnum(est['volume_m3'][1])} m3{t}. No recent DEM: this is a "
                    "range for planning the field check, mostly overburden, not mineral extracted. Upload a survey "
                    "or drone DEM to replace it with a measured volume.", body))
            for c in r["clearances"]:
                what = {"EC": "Environmental clearance", "CTO": "Consent to operate", "capacity": "Stated capacity",
                        "production": "Reported production"}.get(c["kind"], c["kind"])
                cap = f"{c['capacity_mtpa']:g} Mt" + ("" if c["kind"] == "production" else " a year") \
                    if c["capacity_mtpa"] else ""
                block.append(Paragraph(
                    f"<b>{what}:</b> {cap}{', ' + c['area_ha'] + ' ha' if c['area_ha'] else ''}"
                    f"{', ' + c['date'] if c['date'] else ''} - {esc(c['scope'])}. {esc(c['status_note'])} "
                    f"<font size=7>Source: <link href='{esc(c['source_url'])}' color='#1d4ed8'>{esc(c['source'])}</link>"
                    f"</font>", body))
            cap = next((c["capacity_mtpa"] for c in r["clearances"] if c["kind"] in ("EC", "CTO") and c["capacity_mtpa"]),
                       None) or next((c["capacity_mtpa"] for c in r["clearances"]
                                      if c["kind"] == "capacity" and c["capacity_mtpa"]), None)
            yrs = _years(r["dug_period"])
            if cap and est and est["tonnes"] and yrs and not m:
                lo, hi = (t / yrs / 1e6 for t in est["tonnes"])
                block.append(Paragraph(
                    f"<b>Compared with the allowed capacity:</b> about {lo:,.1f} to {hi:,.1f} Mt a year of material "
                    f"moved outside the outline over {yrs:.1f} years, against {cap:g} Mt a year of mineral allowed. "
                    "Material moved includes overburden, so it is not directly the mineral tonnage: the mining plan's "
                    "stripping ratio and the monthly MCDR returns are needed for a like-for-like check. Treat a large "
                    "gap as a reason for a field check, not as a finding.", body))
            if r["emit_classes"]:
                er = [["EMIT ground class (ha)", "Before", "After", "Change"]]
                for c in r["emit_classes"]:
                    if c["before"] or c["after"]:
                        er.append([c["label"], f"{c['before']:,.1f}", f"{c['after']:,.1f}",
                                   f"{c['after'] - c['before']:+,.1f}"])
                block += [Spacer(1, 2), table(er, [60 * mm, 22 * mm, 22 * mm, 22 * mm])]
            if r["field"]:
                f = r["field"]
                seen = {True: "illegal activity seen", False: "no illegal activity seen", None: "report pending"}[f["seen"]]
                block.append(Paragraph(f"<b>Field visit:</b> {seen}; {f['photos']} GPS-tagged photo(s)"
                                       + (f"; note: {esc(f['note'])}" if f.get("note") else ""), body))
            if r["answers"]:
                block.append(Paragraph(f"<b>Officer review:</b> {esc('; '.join(r['answers']))}", body))
            if r["sources"]:
                block.append(Paragraph("Sources: " + esc(" | ".join(r["sources"])), small))
            block.append(Spacer(1, 6))
            story.append(KeepTogether(block))
        story.append(Paragraph(
            "S2 outside: Sentinel-2 change patches outside the mapped outline. Dug: ground green before "
            "and bare after (hyperspectral before vs Sentinel-2 after). EMIT exposed: plants, water or soil "
            "that became coal or mineral ground (NASA EMIT, 60 m). All are leads for a field check.", small))

    if not data["leases"]:
        story.append(Paragraph("Method and caveats", h2))
        for c in data["caveats"]:
            story.append(Paragraph(f"- {esc(c)}", small))
        return _build(story, data, p, colors, A4, mm, SimpleDocTemplate)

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
    return _build(story, data, p, colors, A4, mm, SimpleDocTemplate)


def _build(story, data, p, colors, A4, mm, SimpleDocTemplate) -> bytes:
    tag = "SIMULATED DATA" if data["simulated"] else "REAL LEASES, SATELLITE AUDIT"

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(15 * mm, 10 * mm, f"Khanij Drishti {data['report_version']} | {tag} | "
                                            f"{data['district']} {p['start']} to {p['end']}")
        canvas.drawRightString(195 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=f"Khanij Drishti executive report - {data['district']}",
                            author="CS Tech AI - Khanij Drishti", subject=tag)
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
