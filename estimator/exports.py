"""Excel estimate workbook and Word client-question list."""
from __future__ import annotations

import io
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="1F3A5F")
HFONT = Font(color="FFFFFF", bold=True)


def _sheet(wb, title, header: List[str], rows: List[List[Any]], widths=None):
    ws = wb.create_sheet(title[:31])
    ws.append(header)
    for c in ws[1]:
        c.fill, c.font = HEAD, HFONT
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "A2"
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    return ws


def _qty(v) -> Any:
    """A sizing figure as a number a reader can take in: whole when large, a few decimals when small."""
    if v in (None, ""):
        return ""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return v
    return int(round(v)) if abs(v) >= 1000 or v == int(v) else round(v, 2)


def _qtys(v) -> str:
    q = _qty(v)
    return f"{q:,}" if isinstance(q, (int, float)) else str(q)


def _extra_sheets(wb, extra: Dict[str, Any]) -> None:
    """Solution, technical design, sizing, bill of materials, the day-by-day plan, and what an uploaded workbook carried."""
    sol, sz, wbk = extra.get("solution"), extra.get("sizing") or {}, extra.get("workbook") or {}
    if sol:
        origin = "From the uploaded workbook" if sol.get("source") == "workbook" else "Written by the AI from the requirements; review before sending"
        ws = _sheet(wb, "Solution", ["ID", "Section", "Content", "References", "Confidence"],
                    [[x.get("id", ""), x.get("section", ""), x.get("content", ""), x.get("references", ""), x.get("confidence", "")] for x in sol["sections"]]
                    + [["", "Origin", origin, "", ""]], [8, 38, 130, 24, 12])
        _wrap(ws)
        ws = _sheet(wb, "Tech design", ["ID", "Component", "Purpose in this solution", "Technology / service choice", "Key design decisions",
                                        "Interfaces in / out", "Data handled and classification", "Scalability and performance approach",
                                        "Security and Responsible AI controls", "Failure modes and mitigation", "Dependencies", "Open items"],
                    [[c.get(k, "") for k in ("id", "component", "purpose", "technology", "decisions", "interfaces", "data", "scalability", "security",
                                             "failure_modes", "dependencies", "open_items")] for c in sol["components"]], [8, 30] + [44] * 10)
        _wrap(ws)
    if sz.get("metrics"):
        src = {"architect": "Set by the architect", "workbook": "From the workbook", "parameters": "From the delivery parameters", "typical": "Typical value, not confirmed"}
        _sheet(wb, "Sizing", ["Category", "Metric", "Year 1", "Unit"],
               [[m["category"], m["metric"], _qty(m["value"]), m["unit"]] for m in sz["metrics"]]
               + [[], ["Sizing inputs", "", "", ""]] + [["Input", i["label"], _qty(i["value"]), src.get(i["source"], i["source"])] for i in sz.get("inputs", [])],
               [16, 46, 18, 30])
    if extra.get("bom"):
        ws = _sheet(wb, "Bill of materials", ["ID", "Category", "Component", "Purpose", "Platform", "Offering (to be verified)", "Quantity", "Unit",
                                              "Sized by", "Environment", "Commercial model", "Procurement note"],
                    [[b.get("id", ""), b.get("category", ""), b.get("component", ""), b.get("purpose", ""), b.get("platform", ""), b.get("sku", ""),
                      _qty(b.get("quantity")), b.get("unit", ""), b.get("sizing_metric", ""), b.get("environment", ""), b.get("licence", ""), b.get("note", "")]
                     for b in extra["bom"]], [8, 28, 40, 50, 18, 50, 14, 14, 30, 16, 16, 50])
        _wrap(ws)
        ws.append([])
        ws.append(["", "No prices are included. Check every offering and its availability with the provider before quoting."])
    if extra.get("day_tasks"):
        _sheet(wb, "Day-wise tasks", ["Date", "Day #", "Week #", "Role code", "Role", "Task ID", "Task", "Phase", "Effort that day (PD)",
                                      "Cumulative role days", "Note"],
               [[r["date"], r["day"], r["week"], r["role"], r["role_title"], r["task_id"], r["task"], r["phase"], r["effort"], r["cumulative"], r["note"]]
                for r in extra["day_tasks"]], [12, 7, 8, 10, 30, 9, 70, 7, 12, 12, 12])
    if wbk.get("questions"):
        ws = _sheet(wb, "Workbook questions", ["ID", "Category", "Question", "Why it matters", "Who should answer", "Priority",
                                               "Default if unanswered", "Answer", "Answered by", "Date"],
                    [[q.get(k, "") for k in ("id", "category", "question", "why", "who", "priority", "default", "answer", "answered_by", "date")]
                     for q in wbk["questions"]], [8, 16, 60, 50, 30, 10, 50, 60, 16, 12])
        _wrap(ws)
    if wbk.get("assumptions"):
        ws = _sheet(wb, "Workbook assumptions", ["ID", "Type", "Category", "Statement", "Impact if wrong", "Owner to confirm", "Confidence", "Status",
                                                 "Correction / reason", "Affects tasks", "Affects components"],
                    [[a.get(k, "") for k in ("id", "type", "category", "statement", "impact", "owner", "confidence", "status", "correction",
                                             "affects_tasks", "affects_components")] for a in wbk["assumptions"]], [8, 14, 16, 70, 60, 28, 12, 10, 40, 16, 18])
        _wrap(ws)


def _wrap(ws) -> None:
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")


def estimate_workbook(client: str, project: str, est: Dict[str, Any], reqs, assumptions, questions, detail: bool = False,
                      assumed_parameters=None, extra: Dict[str, Any] = None, effort_only: bool = False) -> bytes:
    """The estimate as a workbook. `detail` adds the calculation columns (factors per task, range basis) for internal checking.
    `effort_only` leaves out cost and the low-to-high range, as the reference workbook does."""
    r = est["result"]
    s, sch, cost, rng = r["summary"], r["schedule"], r["cost"], r["range"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    rows = [
        ("Client", client), ("Project", project), ("Estimate version", est["version"]), ("Status", est["status"]),
        ("Generated", r["generated_at"]), ("Engine / model version", f"{r['engine_version']} / {r['model_version']}"),
        ("", ""),
        ("Delivery effort (P01-P17), person-days", s["delivery"]), ("PM & governance tasks (P18)", s["pm_tasks"]),
        ("PM overhead", s["pm_overhead"]), ("Contingency", s["contingency"]), ("TOTAL person-days", s["total"]),
        ("Total hours", f"{r['effort_hours']:,.0f} (at {r['hours_per_day']:g} hours per day)") if r.get("effort_hours") else ("", ""),
        *([] if effort_only else [("Range low / likely / high", f"{rng['low']} / {rng['likely']} / {rng['high']}")]),
        *([("Range basis", rng["basis"])] if detail and not effort_only else []),
        ("", ""),
        ("Reference duration (weeks)", sch["reference_weeks"]), ("Resolved duration (weeks)", sch["resolved_weeks"]),
        ("Start date", sch["start_date"]), ("End date", sch["end_date"]), ("Average FTE", sch["average_fte"]),
        ("Schedule stretched", "Yes: " + "; ".join(sch["binding_constraints"]) if sch["stretched"] else "No"),
        *([] if effort_only else [
            ("", ""),
            (f"Total cost ({cost['currency']})", cost["total_cost"]),
            ("Rate card", ("Default" if cost.get("rate_card_region", "Default") == "Default" else cost["rate_card_region"])
             + (" (no card for this location: default used)" if cost.get("rate_card_fallback") else "")
             + (" - PLACEHOLDER, not for quoting" if cost["is_placeholder"] else ""))]),
    ]
    for k, v in rows:
        ws.append([k, v])
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 90
    for row in ws.iter_rows():
        row[0].font = Font(bold=True)
    for w in (x for x in r["warnings"] if not (effort_only and "rate card" in x)):   # versions made while cost was shown keep that note
        ws.append(["Warning", w])
    ws.append([])
    ws.append(["Delivery parameters"])
    for k, v in r["profile"].items():
        if not k.startswith("_"):
            ws.append([k, v])

    if detail:
        _sheet(wb, "Tasks", ["Task ID", "Phase", "Phase name", "Task", "Primary role", "Support roles", "Scale driver", "Driver qty",
                             "Uplift", "Base days", "Phase factor", "Scale factor", "Uplift mult", "Complexity", "Effort (PD)",
                             "Source", "Excluded", "Reason / rationale", "Requirement refs"],
               [[t["task_id"], t["phase"], t["phase_name"], t["task"], t["primary_role"], ", ".join(t["support_roles"]),
                 t["scale_driver"], t["driver_qty"], t["uplift"], t["base_days"], t["phase_factor"], t["scale_factor"],
                 t["uplift_mult"], t["complexity_mult"], t["effort_days"], t["source"], "Yes" if t["excluded"] else "",
                 t["exclusion_reason"] or t["rationale"], ", ".join(t["requirement_refs"] or [])] for t in r["tasks"]],
               [8, 6, 28, 60, 8, 14, 13, 10, 8, 9, 9, 9, 9, 9, 10, 18, 8, 50, 16])
    else:
        _sheet(wb, "Tasks", ["Task ID", "Phase", "Phase name", "Task", "Primary role", "Support roles", "Effort (PD)", "Source", "Note", "Requirement refs"],
               [[t["task_id"], t["phase"], t["phase_name"], t["task"], t["primary_role"], ", ".join(t["support_roles"]), t["effort_days"], t["source"],
                 t["rationale"], ", ".join(t["requirement_refs"] or [])] for t in r["tasks"] if not t["excluded"]],
               [8, 6, 28, 60, 8, 14, 10, 18, 50, 16])
    if effort_only:
        _sheet(wb, "Roles", ["Role", "Title", "Days", "Responsibilities"],
               [[x["role"], x["title"], x["days"], x["responsibilities"]] for x in r["roles"]], [8, 32, 10, 90])
    else:
        _sheet(wb, "Roles", ["Role", "Title", "Days", "Day rate", "Cost", "Responsibilities"],
               [[x["role"], x["title"], x["days"], next((c["day_rate"] for c in cost["roles"] if c["role"] == x["role"]), 0),
                 next((c["cost"] for c in cost["roles"] if c["role"] == x["role"]), 0), x["responsibilities"]] for x in r["roles"]],
               [8, 32, 10, 10, 12, 90])
    _sheet(wb, "Resource loading", ["Role", "Title", "Peak FTE", "Flag"] + [f"W/c {w}" for w in sch["weeks"]],
           [[x["role"], x["title"], x["peak_fte"], x["flag"]] + x["weekly_fte"] for x in sch["role_loading"]]
           + [["TEAM", "Headcount (rounded)", "", ""] + sch["team_headcount_by_week"]], [8, 32, 10, 10])
    _sheet(wb, "Phase plan", ["Phase", "Name", "Start", "End", "Effort (PD)"],
           [[p["phase"], p["name"], p["start_date"], p["end_date"], p["effort_days"]] for p in sch["phases"]], [8, 42, 12, 12, 12])
    ai = r.get("ai_workstream")
    if ai and ai["domains"]:
        rows = [["AI WORKSTREAM", "", f"{ai['task_count']} tasks", "", "", ai["start_date"], ai["end_date"], ai["effort_days"],
                 round(ai["effort_days"] * r.get("hours_per_day", 8)), ai["loaded_days"], ai["average_people"],
                 f"{ai['share_of_delivery']:.0%} of delivery effort." + (" " + ai["basis"] if detail else ""), ""]]
        for d in ai["domains"]:
            rows.append([d["name"].upper(), "", "", ", ".join(f"{x['role']} {x['days']}" for x in d["roles"]), "", d["start_date"], d["end_date"],
                         d["effort_days"], round(d["effort_days"] * r.get("hours_per_day", 8)), d["loaded_days"], d["average_people"], d["outcome"], ""])
            rows += [[d["name"], t["task_id"], t["task"], t["primary_role"], ", ".join(t["support_roles"]), t["start_date"], t["end_date"],
                      t["effort_days"], t["effort_hours"], "", "", t["how"] if detail else "", ", ".join(t["requirement_refs"] or [])] for t in d["tasks"]]
        ws_ai = _sheet(wb, "AI workstream", ["AI domain", "Task ID", "Task", "Lead role", "Support roles", "Start", "End", "Effort (PD)", "Hours",
                                             "With PM and contingency (PD)", "Avg people", "Outcome", "Requirement refs"],
                       rows, [30, 8, 62, 9, 14, 11, 11, 10, 8, 10, 9, 70, 16])
    _sheet(wb, "Requirements", ["Ref", "Title", "Category", "Priority", "Status", "Confidence", "Description", "Understanding"],
           [[q["ref"], q["title"], q["category"], q["priority"], q["status"], round(q["confidence"] * 100, 1), q["description"],
             ((q["rubric"] or {}).get("_understanding") or {}).get("text", "")] for q in reqs], [9, 40, 16, 9, 22, 11, 80, 80])
    _sheet(wb, "Assumptions", ["Assumption", "Where it comes from", "Status"],
           [[a["text"], ASSUMPTION_ORIGIN.get(a["origin"], a["origin"]), a["status"]] for a in assumptions if a["status"] != "rejected"]
           + [[f"{p['label']}: {p['value']}", ASSUMPTION_ORIGIN["parameter"], "assumed"] for p in (assumed_parameters or [])], [110, 34, 12])
    ref_of = {q["id"]: q["ref"] for q in reqs}
    order = {"Blocker": 0, "High": 1, "Medium": 2, "Low": 3}
    _sheet(wb, "Open questions", ["Ref", "Category", "Question", "Why it matters", "Who should answer", "Priority", "Default if unanswered",
                                  "Status", "Answer"],
           [[ref_of.get(q.get("requirement_id"), ""), q.get("category", ""), q["question"], q.get("why", ""), q.get("owner", ""), q.get("priority", ""),
             q.get("assumption_if_unknown", ""), q["status"], q["answer"]]
            for q in sorted(questions, key=lambda q: (q["status"] != "open", order.get(q.get("priority"), 9)))], [9, 16, 80, 50, 18, 10, 50, 10, 60])
    if extra:
        _extra_sheets(wb, extra)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _open_by_owner(questions, owners, owner: str = ""):
    groups = {}
    for q in questions:
        if q["status"] == "open" and (not owner or q.get("owner") == owner):
            groups.setdefault(q.get("owner") or "client_business", []).append(q)
    return [(o, owners[o], groups[o]) for o in owners if o in groups]


def client_questions_docx(client: str, project: str, questions, reqs, owners: Dict[str, str], owner: str = "") -> bytes:
    import docx
    by_id = {r["id"]: r for r in reqs}
    d = docx.Document()
    who = owners.get(owner, "").split(" (")[0] if owner else ""
    d.add_heading(f"{project}: open questions" + (f" for {who}" if who else f" ({client})"), level=1)
    d.add_paragraph("To complete the effort estimate we need the following clarifications. Where an answer is not "
                    "available, we will proceed with the stated assumption and flag it in the estimate.")
    groups = _open_by_owner(questions, owners, owner)
    if not groups:
        d.add_paragraph("There are no open questions.")
    n = 0
    for _, label, qs in groups:
        if not owner:
            d.add_heading(label, level=2)
        for q in qs:
            n += 1
            r = by_id.get(q["requirement_id"], {})
            p = d.add_paragraph()
            p.add_run(f"{n}. {r.get('ref', '')} {r.get('title', '')}").bold = True
            d.add_paragraph(q["question"])
            if q.get("priority"):
                d.add_paragraph(f"Priority: {q['priority']}")
            if q.get("why"):
                d.add_paragraph(f"Why we ask: {q['why']}").runs[0].italic = True
            if q.get("options"):
                d.add_paragraph("Typical answers: " + "; ".join(q["options"]))
            if q.get("assumption_if_unknown"):
                d.add_paragraph(f"If we do not hear back we will assume: {q['assumption_if_unknown']}")
            d.add_paragraph("Answer: ____________________________________________")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def open_questions_xlsx(client: str, project: str, questions, reqs, owners: Dict[str, str], owner: str = "") -> bytes:
    """One sheet per owner. Fill in the Answer column and upload the file back; rows are matched by ID."""
    by_id = {r["id"]: r for r in reqs}
    wb = Workbook()
    wb.remove(wb.active)
    groups = _open_by_owner(questions, owners, owner)
    if not groups:
        _sheet(wb, "Open questions", ["ID", "Question", "Answer"], [], [34, 80, 60])
    for key, label, qs in groups:
        ws = _sheet(wb, label.split(" (")[0].replace(",", ""),
                    ["ID", "Ref", "Requirement", "Question", "Why we ask", "Typical answers", "Assumption if no answer", "Answer", "Priority"],
                    [[q["id"], by_id.get(q["requirement_id"], {}).get("ref", ""), by_id.get(q["requirement_id"], {}).get("title", ""),
                      q["question"], q.get("why", ""), "; ".join(q.get("options") or []), q.get("assumption_if_unknown", ""), "", q.get("priority", "")]
                     for q in qs], [10, 9, 30, 60, 40, 36, 40, 60, 10])
        ws.column_dimensions["A"].hidden = False
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
            row[7].fill = PatternFill("solid", fgColor="FFF8DC")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- PDF report
ASSUMPTION_ORIGIN = {"document": "Stated in the client's material", "clarification": "Unanswered question", "closure": "Gap not covered by the material",
                     "manual": "Added by the architect", "parameter": "Typical value"}


def estimate_pdf(client: str, project: str, est: Dict[str, Any], reqs, assumptions, questions, owners: Dict[str, str],
                 assumed_parameters=None, extra: Dict[str, Any] = None, effort_only: bool = False) -> bytes:
    """The estimate as a report to read or send: results only, no calculation detail. `effort_only` leaves out cost and
    the low-to-high range, as the reference workbook does."""
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    r = est["result"]
    s, sch, cost, rng = r["summary"], r["schedule"], r["cost"], r["range"]
    navy, grey = colors.HexColor("#1F3A5F"), colors.HexColor("#64748b")
    ss = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=ss["BodyText"], fontSize=8.5, leading=11)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5, textColor=grey)
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=20, textColor=navy, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12.5, textColor=navy, spaceBefore=12, spaceAfter=5)
    cellh = ParagraphStyle("cellh", parent=body, textColor=colors.white, fontName="Helvetica-Bold")

    def para(v, style=body):
        return Paragraph(escape("" if v is None else str(v)), style)

    def num(v, d=1):
        try:
            return f"{float(v):,.{d}f}"
        except (TypeError, ValueError):
            return "-"

    def table(header, rows, widths, right=()):
        data = [[para(h, cellh) for h in header]] + [[c if hasattr(c, "wrap") else para(c) for c in row] for row in rows]
        t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                 ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                 ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        t.setStyle(TableStyle(style))
        return t

    W = 267  # usable width of landscape A4 in mm
    final = est["status"] == "final"
    open_q = [q for q in questions if q["status"] == "open"]
    live_asm = [a for a in assumptions if a["status"] != "rejected"]
    assumed_parameters = assumed_parameters or []
    ref_of = {q["id"]: q["ref"] for q in reqs}
    story = [para(f"{project}", h1), para(f"{client}  ·  Effort estimate, version {est['version']}  ·  {'FINAL' if final else 'DRAFT'}  ·  "
                                         f"generated {str(r['generated_at'])[:16].replace('T', ' ')}", small), Spacer(1, 8)]

    kp = ParagraphStyle("kp", parent=body, fontSize=15, leading=18, textColor=navy, fontName="Helvetica-Bold")
    kpis = [("Total effort", f"{num(s['total'])} person-days", f"{num(r.get('effort_hours'), 0)} hours" if effort_only else f"Range {num(rng['low'])} to {num(rng['high'])}"),
            ("Duration", f"{num(sch['resolved_weeks'])} weeks", f"{sch['start_date']} to {sch['end_date']}"),
            ("Team", f"{num(sch['average_fte'])} people on average", f"peak {num(max(sch['team_headcount_by_week'] or [0]), 2)}"),
            ("Tasks", f"{r['task_count']}", f"in {len(sch['phases'])} phases") if effort_only else
            (f"Labour cost ({cost['currency']})", num(cost["total_cost"], 0), "placeholder rate card" if cost["is_placeholder"] else "rate card applied")]
    kt = Table([[para(k[0], small) for k in kpis], [para(k[1], kp) for k in kpis], [para(k[2], small) for k in kpis]], colWidths=[W / 4 * mm] * 4)
    kt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")), ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")), ("LEFTPADDING", (0, 0), (-1, -1), 8)]))
    story += [kt, Spacer(1, 6)]
    story.append(para(f"This estimate rests on {len(reqs) - sum(1 for q in reqs if q.get('kind') == 'profile')} requirement(s), "
                      f"{len(live_asm) + len(assumed_parameters)} assumption(s) and {len(open_q)} open question(s). "
                      + ("Every question is resolved." if not open_q else "It will change when the open questions are answered."), body))
    sc = r.get("scope")
    if sc:
        story.append(para(f"Kind of solution: {sc['solution_type']}. " + (f"The task list is fitted to it: {sc['left_out']} standard task(s) left out as "
                          f"not needed, {sc['added']} added for this kind of solution." if sc.get("fitted") else "The full standard task list is used."), body))
    for w in (x for x in r["warnings"] if not (effort_only and "rate card" in x)):   # versions made while cost was shown keep that note
        story.append(para("Note: " + w, small))

    story.append(para("Effort", h2))
    story.append(table(["Item", "Person-days"], [["Delivery work", num(s["delivery"])], ["Project management and governance tasks", num(s["pm_tasks"])],
                                                 ["Project management overhead", num(s["pm_overhead"])], ["Contingency", num(s["contingency"])],
                                                 ["Total", num(s["total"])]], [120, 40]))

    story.append(para("Delivery parameters used", h2))
    typical = {p["field"] for p in assumed_parameters}
    basis = {p["field"]: p.get("basis") for p in assumed_parameters}
    labels = est.get("_labels") or {}
    story.append(table(["Parameter", "Value", "Basis"],
                       [[labels.get(k, k), (f"{v:g}" if isinstance(v, float) else v),
                         (basis.get(k) or "Typical value (assumed)") if k in typical else "From the requirements or the architect"]
                        for k, v in r["profile"].items() if not k.startswith("_") and v not in (None, "")], [80, 110, 77]))

    story.append(PageBreak())
    story.append(para("Requirements", h2))
    story.append(table(["Ref", "Requirement", "Priority", "Our understanding"],
                       [[q["ref"], f"{q['title']}. {q['description']}", q["priority"], ((q["rubric"] or {}).get("_understanding") or {}).get("text", "")]
                        for q in reqs if q.get("kind") != "profile"], [18, 112, 17, 120]))

    story.append(para(f"Assumptions ({len(live_asm) + len(assumed_parameters)})", h2))
    rows = [[ref_of.get(a.get("requirement_id"), ""), a["text"], ASSUMPTION_ORIGIN.get(a["origin"], a["origin"])] for a in live_asm]
    rows += [["", f"{p['label']}: " + (f"{p['value']:g}" if isinstance(p["value"], float) else str(p["value"])), ASSUMPTION_ORIGIN["parameter"]]
             for p in assumed_parameters]
    story.append(table(["Ref", "Assumption", "Where it comes from"], rows or [["", "None.", ""]], [18, 189, 60]))

    story.append(para(f"Open questions ({len(open_q)})", h2))
    prio = {"Blocker": 0, "High": 1, "Medium": 2, "Low": 3}
    story.append(table(["Ref", "Priority", "Question", "Who can answer", "Assumed until answered"],
                       [[ref_of.get(q.get("requirement_id"), ""), q.get("priority", ""), q["question"], owners.get(q.get("owner"), q.get("owner", "")).split(" (")[0],
                         q.get("assumption_if_unknown", "")] for q in sorted(open_q, key=lambda q: prio.get(q.get("priority"), 9))]
                       or [["", "", "None.", "", ""]], [18, 20, 104, 40, 85]))

    story.append(PageBreak())
    story.append(para("Phase plan", h2))
    story.append(table(["Phase", "Name", "Start", "End", "Person-days"],
                       [[p["phase"], p["name"], p["start_date"], p["end_date"], num(p["effort_days"])] for p in sch["phases"]], [18, 139, 35, 35, 40]))
    story.append(para("Team" if effort_only else "Team and cost", h2))
    rate = {c["role"]: c for c in cost["roles"]}
    peak = {x["role"]: x["peak_fte"] for x in sch["role_loading"]}
    if effort_only:
        story.append(table(["Role", "Days", "Peak people"], [[x["title"], num(x["days"]), num(peak.get(x["role"]), 2)] for x in r["roles"]]
                           + [["Project management overhead", num(s["pm_overhead"]), ""], ["Contingency", num(s["contingency"]), ""],
                              ["Total", num(s["total"]), ""]], [167, 50, 50]))
    else:
      story.append(table(["Role", "Days", "Peak people", "Day rate", f"Cost ({cost['currency']})"],
                       [[x["title"], num(x["days"]), num(peak.get(x["role"]), 2), num(rate.get(x["role"], {}).get("day_rate"), 0),
                         num(rate.get(x["role"], {}).get("cost"), 0)] for x in r["roles"]]
                       + [["Project management overhead", "", "", "", num(cost.get("pm_overhead_cost"), 0)],
                          ["Contingency", "", "", "", num(cost.get("contingency_cost"), 0)], ["Total", num(s["total"]), "", "", num(cost["total_cost"], 0)]],
                       [117, 30, 35, 35, 50]))
    ai = r.get("ai_workstream")
    if ai and ai.get("domains"):
        story.append(para("AI workstream", h2))
        story.append(para(f"{num(ai['effort_days'])} person-days of AI work ({ai['share_of_delivery']:.0%} of delivery effort), {ai['start_date']} to {ai['end_date']}. "
                          "It is part of the total above, not an addition.", body))
        story.append(Spacer(1, 4))
        story.append(table(["AI domain", "Start", "End", "Person-days", "Outcome"],
                           [[d["name"], d["start_date"], d["end_date"], num(d["effort_days"]), d["outcome"]] for d in ai["domains"]], [60, 25, 25, 27, 130]))

    extra = extra or {}
    sol, sz = extra.get("solution"), extra.get("sizing") or {}
    if sol:
        story.append(PageBreak())
        story.append(para("Solution outline", h2))
        story.append(para("Taken from the uploaded workbook." if sol.get("source") == "workbook"
                          else "Written by the AI from the clarified requirements. Review it before sending.", small))
        story.append(Spacer(1, 4))
        story.append(table(["Section", "Content", "Refs"], [[x.get("section", ""), x.get("content", ""), x.get("references", "")] for x in sol["sections"]],
                           [52, 185, 30]))
        story.append(para(f"Technical design ({len(sol['components'])} components)", h2))
        story.append(table(["Component", "Purpose", "Technology", "Key design decisions", "Open items"],
                           [[c.get("component", ""), c.get("purpose", ""), c.get("technology", ""), c.get("decisions", ""), c.get("open_items", "")]
                            for c in sol["components"]], [40, 58, 55, 62, 52]))
    if sz.get("metrics") and (sol or extra.get("bom")):
        story.append(PageBreak())
        story.append(para("Sizing", h2))
        typical = sum(1 for i in sz.get("inputs", []) if i["source"] == "typical")
        story.append(para("Infrastructure sizing for the first year, from the sizing inputs."
                          + (f" {typical} of the {len(sz['inputs'])} inputs are typical values that nobody has confirmed." if typical else ""), small))
        story.append(Spacer(1, 4))
        story.append(table(["Category", "Metric", "Year 1", "Unit"],
                           [[m["category"], m["metric"], _qtys(m["value"]), m["unit"]] for m in sz["metrics"]],
                           [45, 122, 60, 40]))
    if extra.get("bom"):
        story.append(para(f"Bill of materials ({len(extra['bom'])} items)", h2))
        story.append(para("No prices are included. Check every offering and its availability with the provider before quoting.", small))
        story.append(Spacer(1, 4))
        story.append(table(["Category", "Component", "Offering (to be verified)", "Quantity", "Unit", "Environment"],
                           [[b.get("category", ""), b.get("component", ""), b.get("sku", ""),
                             _qtys(b.get("quantity")), b.get("unit", ""), b.get("environment", "")]
                            for b in extra["bom"]], [45, 70, 80, 27, 20, 25]))

    story.append(PageBreak())
    story.append(para(f"Tasks ({r['task_count']})", h2))
    story.append(table(["ID", "Phase", "Task", "Lead role", "Person-days"],
                       [[t["task_id"], t["phase"], t["task"], t["primary_role"], num(t["effort_days"], 2)] for t in r["tasks"] if not t["excluded"]],
                       [18, 16, 173, 30, 30]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(grey)
        canvas.drawString(15 * mm, 8 * mm, f"{client} · {project} · estimate v{est['version']} ({'final' if final else 'draft'})")
        canvas.drawRightString(282 * mm, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                      title=f"{project} estimate v{est['version']}", author="AI Delivery Estimator").build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
