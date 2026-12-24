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


def _fte_half(v) -> float:
    """Round a positive FTE up to the next 0.5 increment (0.5, 1, 1.5, 2, ...)."""
    import math
    if not v or float(v) <= 0:
        return 0.0
    return math.ceil(float(v) * 2 - 1e-9) / 2.0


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
        ws = _sheet(wb, "Day-wise tasks", ["Week", "Day #", "Role code", "Role", "Task ID", "Task", "Phase", "Effort that day (PD)",
                                           "Cumulative role days", "Note", "Planned with reserve (PD)", "People needed"],
                    [[f"Week {r['week']}", r["day"], r["role"], r["role_title"], r["task_id"], r["task"], r["phase"], r["effort"],
                      r["cumulative"], r["note"], r.get("planned", r["effort"]), r.get("people", r["effort"])]
                     for r in extra["day_tasks"]], [10, 7, 10, 30, 9, 70, 7, 12, 12, 12, 14, 12])
        cal = extra.get("day_calendar")
        if cal:
            ws.append([])
            ws.append(["", "", "", "", "", f"Calendar: {cal['region']}. No work is planned on {', '.join(cal['weekend']) or 'no weekly rest day'} or on the "
                                           f"region's public holidays ({len(cal['holidays'])} in this plan)."])
            for h in cal["holidays"]:
                ws.append(["", "", "", "", "", f"Holiday skipped: {h['name']}"])
            ws.append(["", "", "", "", "", f"Leave and buffer: {cal['leave_and_buffer_percent']:g}% of working time "
                                           f"({'set for this project' if cal['leave_and_buffer_from'] == 'project' else 'the default'}). "
                                           "'People needed' allows for it; 'Planned with reserve' includes contingency and management overhead."])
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
    rl_rounded_heads = [sum(_fte_half(x["weekly_fte"][wi]) for x in sch.get("role_loading") or [])
                        for wi in range(len(sch.get("weeks") or []))]
    avg_fte_rounded = _fte_half(sum(rl_rounded_heads) / len(rl_rounded_heads)) if rl_rounded_heads else _fte_half(sch["average_fte"])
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
        ("Start date", sch["start_date"]), ("End date", sch["end_date"]), ("Average FTE", avg_fte_rounded),
        *([("Leave and buffer", f"{sch['leave_and_buffer'] * 100:g}% of working time"),
           ("Days off each week", ", ".join(sch.get("weekend") or []) or "none"),
           ("Public holidays skipped", "; ".join(f"{h['date']} {h['name']}" for h in sch["holidays_in_window"]) or "none in the plan's dates")]
          if "leave_and_buffer" in sch else []),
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
    ag = r.get("approval_gates") or {}
    if ag.get("gates"):
        ws.append(["Approval gates", ", ".join(g.get("gate", "") for g in ag["gates"])])
        if ag.get("dependency_chain"):
            ws.append(["Approval dependency chain", " -> ".join(ag["dependency_chain"])])
        if ag.get("schedule_conflict"):
            ws.append(["Approval gate conflict", ag.get("conflict_note", "")])
            ws.append(["Feasible alternative duration (weeks)", ag.get("alternative_duration_weeks", "")])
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
    rl_rounded_heads = [sum(_fte_half(x["weekly_fte"][wi]) for x in sch["role_loading"]) for wi in range(len(sch["weeks"]))]
    _sheet(wb, "Resource loading", ["Role", "Title", "Peak FTE", "Flag"] + [f"Week {i}" for i in range(1, len(sch["weeks"]) + 1)],
           [[x["role"], x["title"], _fte_half(x["peak_fte"]), x["flag"]] + [_fte_half(v) or "" for v in x["weekly_fte"]] for x in sch["role_loading"]]
           + [["TEAM", "Headcount (rounded)", "", ""] + rl_rounded_heads], [8, 32, 10, 10])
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
    excl_tasks = [t for t in (r.get("tasks") or []) if t.get("excluded")]
    if excl_tasks:
        _sheet(wb, "Excluded tasks", ["Task ID", "Phase", "Task", "Role", "Capability", "Exclusion reason", "Excluded by"],
               [[t.get("task_id", ""), t.get("phase", ""), t.get("task", ""), t.get("primary_role", ""),
                 t.get("capability", ""), t.get("exclusion_reason", ""), t.get("excluded_by", "")] for t in excl_tasks],
               [10, 8, 52, 10, 20, 56, 12])
    uc_bd = r.get("use_case_breakdown") or []
    if uc_bd:
        _sheet(wb, "Use-case breakdown", ["Use case", "Requirements", "Task count", "Task IDs", "Direct Effort (PD)"],
               [[u.get("use_case", ""), ", ".join(u.get("requirements") or []), len(u.get("task_ids") or []),
                 ", ".join(str(x) for x in (u.get("task_ids") or [])), u.get("effort_days", 0.0)] for u in uc_bd],
               [36, 32, 12, 50, 18])
    val = r.get("validation")
    if isinstance(val, dict):
        v_rows = [[
            "SUMMARY", val.get("validation_status", ""), val.get("estimate_status", ""),
            f"Critical: {val.get('critical_issues', 0)} | High: {val.get('high_issues', 0)} | Total: {val.get('total_issues', 0)}",
            "Can approve" if val.get("can_approve") else "Approval blocked",
            "Resolve critical issues before marking Approved." if not val.get("can_approve") else "Ready for review.",
        ]]
        for iss in val.get("issues") or []:
            v_rows.append([iss.get("issue_id", ""), iss.get("severity", ""), iss.get("category", ""),
                           iss.get("description", ""), iss.get("affected", ""), iss.get("recommendation", "")])
        _sheet(wb, "Validation", ["Issue ID", "Severity", "Category", "Description", "Affected", "Recommendation"],
               v_rows, [12, 12, 22, 62, 24, 52])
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
                 assumed_parameters=None, extra: Dict[str, Any] = None, effort_only: bool = False,
                 include_day_tasks: bool = False) -> bytes:
    """The estimate as a report to read or send: includes all dashboards of the estimate (Summary, Plan & team,
    AI workstream, Solution & design, Sizing & materials, Tasks, and Day-by-day tasks when requested)."""
    import math
    from xml.sax.saxutils import escape
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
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
    body_r = ParagraphStyle("body_r", parent=body, alignment=2)
    body_b = ParagraphStyle("body_b", parent=body, fontName="Helvetica-Bold")
    body_rb = ParagraphStyle("body_rb", parent=body_b, alignment=2)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5, textColor=grey)
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=20, textColor=navy, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12.5, textColor=navy, spaceBefore=12, spaceAfter=5)
    cellh = ParagraphStyle("cellh", parent=body, textColor=colors.white, fontName="Helvetica-Bold")
    cellh_r = ParagraphStyle("cellh_r", parent=cellh, alignment=2)

    def para(v, style=body):
        return Paragraph(escape("" if v is None else str(v)), style)

    def num(v, d=1):
        try:
            return f"{float(v):,.{d}f}"
        except (TypeError, ValueError):
            return "-"

    def table(header, rows, widths, right=(), bold_last=False, extra_styles=()):
        rset = set(right)
        data = [[para(h, cellh_r if ci in rset else cellh) for ci, h in enumerate(header)]]
        for ri, row in enumerate(rows):
            is_last = bold_last and ri == len(rows) - 1
            out_row = []
            for ci, c in enumerate(row):
                if hasattr(c, "wrap"):
                    out_row.append(c)
                else:
                    st = (body_rb if ci in rset else body_b) if is_last else (body_r if ci in rset else body)
                    out_row.append(para(c, st))
            data.append(out_row)
        t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                 ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                 ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        if bold_last and rows:
            style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#eef2f6")))
        style.extend(extra_styles)
        t.setStyle(TableStyle(style))
        return t

    W = 267  # usable width of landscape A4 in mm
    per_week = max(1, int(sch.get("working_days_per_week") or 5))
    n_weeks = max(1, len(sch.get("weeks") or []))
    total_wd = max(1, int(sch.get("resolved_working_days") or 1))

    def week_range(start_day: float, end_day: float) -> str:
        w1 = min(n_weeks, max(1, int(float(start_day) // per_week) + 1))
        w2 = min(n_weeks, max(w1, math.ceil(max(float(end_day), float(start_day) + 0.01) / per_week)))
        return f"Week {w1}" if w1 == w2 else f"Week {w1}–{w2}"

    def end_week(start_day: float, end_day: float) -> str:
        w1 = min(n_weeks, max(1, int(float(start_day) // per_week) + 1))
        w2 = min(n_weeks, max(w1, math.ceil(max(float(end_day), float(start_day) + 0.01) / per_week)))
        return f"Week {w2}"

    def gantt_drawing(items, label_fn, color_fn=None) -> Drawing:
        """Horizontal week-scaled Gantt bar chart for phases or AI domains."""
        row_h = 15
        head_h = 16
        label_w = 210
        width = W * mm
        track_w = width - label_w - 8
        height = head_h + len(items) * row_h + 6
        d = Drawing(width, height)
        step_w = max(1, math.ceil(n_weeks / 12))
        for wi in range(n_weeks):
            x = label_w + (wi * per_week / total_wd) * track_w
            if x <= width:
                d.add(Line(x, 4, x, height - head_h + 2, strokeColor=colors.HexColor("#e2e8f0"), strokeWidth=0.5))
                if wi % step_w == 0:
                    d.add(String(min(x + 2, width - 32), height - 11, f"Week {wi + 1}", fontName="Helvetica-Bold", fontSize=7, fillColor=grey))
        for idx, item in enumerate(items):
            y = height - head_h - (idx + 1) * row_h
            d.add(Line(0, y, width, y, strokeColor=colors.HexColor("#eef2f6"), strokeWidth=0.4))
            lbl = label_fn(item)
            if len(lbl) > 46:
                lbl = lbl[:43] + "..."
            d.add(String(2, y + 4, lbl, fontName="Helvetica", fontSize=7.5, fillColor=colors.HexColor("#0f172a")))
            sd, ed = float(item.get("start_day") or 0), float(item.get("end_day") or 0)
            bx = label_w + (sd / total_wd) * track_w
            bw = max(3.0, ((ed - sd) / total_wd) * track_w)
            if bx + bw > label_w + track_w:
                bw = max(3.0, label_w + track_w - bx)
            fill = color_fn(item) if color_fn else colors.HexColor("#2563eb")
            d.add(Rect(bx, y + 3, bw, row_h - 6, fillColor=fill, strokeColor=None, rx=2, ry=2))
        return d

    final = est["status"] == "final"
    open_q = [q for q in questions if q["status"] == "open"]
    live_asm = [a for a in assumptions if a["status"] != "rejected"]
    assumed_parameters = assumed_parameters or []
    ref_of = {q["id"]: q["ref"] for q in reqs}
    story = [para(f"{project}", h1), para(f"{client}  ·  Effort estimate, version {est['version']}  ·  {'FINAL' if final else 'DRAFT'}  ·  "
                                         f"generated {str(r['generated_at'])[:16].replace('T', ' ')}", small), Spacer(1, 8)]

    rl_rounded_heads = [sum(_fte_half(x["weekly_fte"][wi]) for x in sch.get("role_loading") or [])
                        for wi in range(len(sch.get("weeks") or []))]
    peak_head = max(rl_rounded_heads or [0])
    avg_head = _fte_half(sum(rl_rounded_heads) / len(rl_rounded_heads)) if rl_rounded_heads else _fte_half(sch["average_fte"])
    kp = ParagraphStyle("kp", parent=body, fontSize=15, leading=18, textColor=navy, fontName="Helvetica-Bold")
    kpis = [("Total effort", f"{num(s['total'])} person-days", f"{num(r.get('effort_hours'), 0)} hours" if effort_only else f"Range {num(rng['low'])} to {num(rng['high'])}"),
            ("Duration", f"{num(sch['resolved_weeks'])} weeks", f"{total_wd} working days (Week 1 to Week {n_weeks})"),
            ("Team", f"{avg_head:g} FTE", f"average · peak headcount {peak_head:g}"),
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
        if sc.get("needs"):
            story.append(para("Capabilities in scope: " + "; ".join(sc["needs"]) + ".", small))
    for w in (x for x in r["warnings"] if not (effort_only and "rate card" in x)):   # versions made while cost was shown keep that note
        story.append(para("Note: " + w, small))

    prev = r.get("previous")
    if prev:
        story.append(para(f"What changed since version {prev['version']}", h2))
        diff_rows = [
            ["Total effort (person-days)", num(prev.get("total")), num(s["total"]), num(float(s["total"]) - float(prev.get("total") or 0))],
            *([] if effort_only else [
                ["Range, low (person-days)", num(prev.get("low")), num(rng["low"]), num(float(rng["low"]) - float(prev.get("low") or 0))],
                ["Range, high (person-days)", num(prev.get("high")), num(rng["high"]), num(float(rng["high"]) - float(prev.get("high") or 0))],
            ]),
            ["Duration (weeks)", num(prev.get("weeks")), num(sch["resolved_weeks"]), num(float(sch["resolved_weeks"]) - float(prev.get("weeks") or 0))],
            *([] if effort_only else [[f"Labour cost ({cost['currency']})", num(prev.get("cost"), 0), num(cost["total_cost"], 0),
                                       num(float(cost["total_cost"]) - float(prev.get("cost") or 0), 0)]]),
        ]
        story.append(table(["Metric", f"Version {prev['version']}", f"Version {est['version']}", "Change"],
                           diff_rows, [95, 55, 55, 62], right=(1, 2, 3)))

    story.append(para("Effort", h2))
    story.append(table(["Item", "Person-days"], [["Delivery work", num(s["delivery"])], ["Project management and governance tasks", num(s["pm_tasks"])],
                                                 ["Project management overhead", num(s["pm_overhead"])], ["Contingency", num(s["contingency"])],
                                                 ["Total", num(s["total"])]], [120, 40], right=(1,), bold_last=True))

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

    # ------------------------------------------------------------------ Plan & team
    story.append(PageBreak())
    story.append(para("Plan and team", h2))
    story.append(para(f"{n_weeks} weeks · {total_wd} working days · {r['profile'].get('geography', '')} calendar · "
                      f"no work on {', '.join(sch.get('weekend') or []) or 'no weekly rest day'} · "
                      f"leave and buffer {num(float(sch.get('leave_and_buffer') or 0) * 100, 1)}% of working time"
                      + (f" ({sch['cover_days']} person-days of cover in the team size)" if sch.get("cover_days") else ""), small))
    if sch.get("holidays_in_window"):
        story.append(para("Holidays skipped: " + " · ".join(h["name"] for h in sch["holidays_in_window"]), small))
    story.append(Spacer(1, 4))

    story.append(para("Phase plan", h2))
    if sch.get("phases"):
        story.append(gantt_drawing(sch["phases"],
                                   lambda p: f"{p['phase']} {p['name']} ({num(p['effort_days'])} PD)",
                                   lambda p: colors.HexColor("#94a3b8") if p["phase"] == "P18" else colors.HexColor("#2563eb")))
        story.append(Spacer(1, 4))
    story.append(table(["Phase", "Name", "Weeks", "Working days", "Person-days"],
                       [[p["phase"], p["name"], week_range(p["start_day"], p["end_day"]),
                         num(max(0.0, float(p["end_day"]) - float(p["start_day"])), 1), num(p["effort_days"])]
                        for p in sch["phases"]], [18, 134, 45, 35, 35], right=(3, 4)))

    story.append(para("Resource loading (FTE per week)", h2))
    story.append(para("Stretched: " + "; ".join(sch.get("binding_constraints") or [])
                      if sch.get("stretched") else "Feasible within role capacity and weekly ramp caps.", small))
    rl_weeks = list(range(1, n_weeks + 1))
    top_fte = max([_fte_half(r_load["peak_fte"]) for r_load in sch.get("role_loading") or []] + [1.0])
    w_chunk = 12
    for start_idx in range(0, len(rl_weeks), w_chunk):
        part = rl_weeks[start_idx:start_idx + w_chunk]
        cw = round(195.0 / len(part), 2)
        rl_rows, extra_st = [], []
        for ri, x in enumerate(sch.get("role_loading") or []):
            vals = [_fte_half(v) for v in x["weekly_fte"][start_idx:start_idx + w_chunk]]
            pk = _fte_half(x["peak_fte"])
            rl_rows.append([x["title"], f"{pk:g}" if pk else ""] + [f"{v:g}" if v else "" for v in vals])
            for ci, v in enumerate(vals):
                if v and top_fte > 0:
                    ratio = min(1.0, v / top_fte)
                    bg = "#DCE7F5" if ratio < 0.34 else "#B5CDEB" if ratio < 0.67 else "#8DB3E2"
                    extra_st.append(("BACKGROUND", (ci + 2, ri + 1), (ci + 2, ri + 1), colors.HexColor(bg)))
        hc_vals = [sum(_fte_half(x["weekly_fte"][wi]) for x in sch.get("role_loading") or [])
                   for wi in range(start_idx, min(len(rl_weeks), start_idx + w_chunk))]
        rl_rows.append(["Team headcount (rounded)", ""] + [f"{v:g}" for v in hc_vals])
        story.append(table(["Role", "Peak"] + [f"Week {w}" for w in part], rl_rows,
                           [52, 20] + [cw] * len(part), right=tuple(range(1, len(part) + 2)), bold_last=True, extra_styles=extra_st))
        if start_idx + w_chunk < len(rl_weeks):
            story.append(Spacer(1, 4))

    story.append(para("Team and responsibilities" if effort_only else "Team, cost and responsibilities", h2))
    rate = {c["role"]: c for c in cost["roles"]}
    peak = {x["role"]: x["peak_fte"] for x in sch["role_loading"]}
    resp = {x["role"]: x.get("responsibilities", "") for x in r["roles"]}
    if effort_only:
        story.append(table(["Role", "Days", "Peak people", "Responsibilities"],
                           [[x["title"], num(x["days"]), num(peak.get(x["role"]), 2), resp.get(x["role"], "")] for x in r["roles"]]
                           + [["Project management overhead", num(s["pm_overhead"]), "", ""], ["Contingency", num(s["contingency"]), "", ""],
                              ["Total", num(s["total"]), "", ""]], [55, 22, 25, 165], right=(1, 2), bold_last=True))
    else:
        story.append(table(["Role", "Days", "Peak people", "Day rate", f"Cost ({cost['currency']})", "Responsibilities"],
                           [[x["title"], num(x["days"]), num(peak.get(x["role"]), 2), num(rate.get(x["role"], {}).get("day_rate"), 0),
                             num(rate.get(x["role"], {}).get("cost"), 0), resp.get(x["role"], "")] for x in r["roles"]]
                           + [["Project management overhead", "", "", "", num(cost.get("pm_overhead_cost"), 0), ""],
                              ["Contingency", "", "", "", num(cost.get("contingency_cost"), 0), ""],
                              ["Total", num(s["total"]), "", "", num(cost["total_cost"], 0), ""]],
                           [48, 20, 22, 24, 30, 123], right=(1, 2, 3, 4), bold_last=True))

    ai = r.get("ai_workstream")
    if ai and ai.get("domains"):
        story.append(PageBreak())
        story.append(para("AI workstream", h2))
        story.append(para(f"{num(ai['effort_days'])} person-days of AI task effort ({num(ai.get('loaded_days'))} PD with PM and contingency, "
                          f"{ai['share_of_delivery']:.0%} of delivery effort), {week_range(ai['domains'][0]['start_day'], max(d['end_day'] for d in ai['domains']))}, "
                          f"average {num(ai.get('average_people'), 2)} people. It is part of the total above, not an addition.", body))
        story.append(Spacer(1, 4))
        story.append(gantt_drawing(ai["domains"], lambda d: f"{d['name']} ({num(d['effort_days'])} PD)"))
        story.append(Spacer(1, 4))
        story.append(table(["AI domain", "Weeks", "Person-days", "With PM & cont.", "Share", "Avg people", "Outcome"],
                           [[d["name"], week_range(d["start_day"], d["end_day"]), num(d["effort_days"]), num(d.get("loaded_days")),
                             f"{float(d.get('share_of_ai') or 0):.0%}", num(d.get("average_people"), 2), d["outcome"]]
                            for d in ai["domains"]], [50, 26, 22, 25, 16, 20, 108], right=(2, 3, 4, 5)))
        if ai.get("roles"):
            story.append(para("AI team", h2))
            story.append(table(["Role", "Task days", "With PM & contingency", "Focus"],
                               [[x["title"], num(x["days"]), num(x["loaded_days"]),
                                 "Core AI role" if x.get("lead") else "Supports AI tasks"] for x in ai["roles"]],
                               [90, 45, 55, 77], right=(1, 2)))
        if ai.get("milestones"):
            story.append(para("AI milestones", h2))
            story.append(table(["Target", "Milestone", "What is in place"],
                               [[end_week(d["start_day"], d["end_day"]), d["name"] + " complete", d["outcome"]]
                                for d in sorted(ai["domains"], key=lambda d: d["end_day"])], [28, 74, 165]))

    extra = extra or {}
    sol, sz = extra.get("solution"), extra.get("sizing") or {}
    if sol:
        story.append(PageBreak())
        story.append(para("Solution outline", h2))
        story.append(para("Taken from the uploaded workbook." if sol.get("source") == "workbook"
                          else "Written by the AI from the clarified requirements. Review it before sending.", small))
        story.append(Spacer(1, 4))
        story.append(table(["Section", "Content", "Refs", "Confidence"],
                           [[x.get("section", ""), x.get("content", ""), x.get("references", ""), x.get("confidence", "")]
                            for x in sol["sections"]], [48, 168, 27, 24]))
        story.append(para(f"Technical design ({len(sol['components'])} components)", h2))
        story.append(table(["Component", "Purpose", "Technology", "Key design decisions", "Interfaces, security & data", "Open items"],
                           [[c.get("component", ""), c.get("purpose", ""), c.get("technology", ""), c.get("decisions", ""),
                             " | ".join(v for v in (c.get("interfaces"), c.get("data"), c.get("security")) if v), c.get("open_items", "")]
                            for c in sol["components"]], [34, 48, 44, 52, 48, 41]))
    if sz.get("metrics"):
        story.append(PageBreak())
        story.append(para("Sizing", h2))
        typical = sum(1 for i in sz.get("inputs", []) if i["source"] == "typical")
        story.append(para("Infrastructure sizing for the first year, from the sizing inputs."
                          + (f" {typical} of the {len(sz['inputs'])} inputs are typical values that nobody has confirmed." if typical else ""), small))
        story.append(Spacer(1, 4))
        if sz.get("inputs"):
            src_lbl = {"architect": "Set by architect", "workbook": "From workbook", "parameters": "From delivery parameters", "typical": "Typical value"}
            story.append(table(["Sizing input", "Value", "Basis"],
                               [[i["label"], _qtys(i["value"]), src_lbl.get(i["source"], i["source"])] for i in sz["inputs"]]
                               + ([["HA / DR tier", sz["ha_dr"], "From delivery parameters"]] if sz.get("ha_dr") else []),
                               [95, 65, 107], right=(1,)))
            story.append(Spacer(1, 6))
        story.append(table(["Category", "Metric", "Year 1", "Unit"],
                           [[m["category"], m["metric"], _qtys(m["value"]), m["unit"]] for m in sz["metrics"]],
                           [45, 122, 60, 40], right=(2,)))
    if extra.get("bom"):
        story.append(para(f"Bill of materials ({len(extra['bom'])} items)", h2))
        story.append(para("No prices are included. Check every offering and its availability with the provider before quoting.", small))
        story.append(Spacer(1, 4))
        story.append(table(["ID", "Category", "Component & purpose", "Offering (to be verified)", "Quantity", "Unit", "Env.", "Model"],
                           [[b.get("id", ""), b.get("category", ""),
                             f"{b.get('component', '')}" + (f" — {b['purpose']}" if b.get("purpose") else ""),
                             b.get("sku", ""), _qtys(b.get("quantity")), b.get("unit", ""), b.get("environment", ""), b.get("licence", "")]
                            for b in extra["bom"]], [14, 34, 68, 66, 22, 18, 20, 25], right=(4,)))

    story.append(PageBreak())
    story.append(para(f"Tasks ({r['task_count']})", h2))
    story.append(table(["ID", "Phase", "Task", "Lead", "Support", "Person-days", "Source", "Refs"],
                       [[t["task_id"], t["phase"], t["task"], t["primary_role"], ", ".join(t.get("support_roles") or []),
                         num(t["effort_days"], 2), t.get("source", ""), ", ".join(t.get("requirement_refs") or [])]
                        for t in r["tasks"] if not t["excluded"]], [16, 14, 124, 20, 22, 22, 29, 20], right=(5,)))

    if include_day_tasks and extra.get("day_tasks"):
        dt_rows = extra["day_tasks"]
        story.append(PageBreak())
        story.append(para(f"Day-by-day tasks ({len(dt_rows)} rows)", h2))
        cal = extra.get("day_calendar")
        if cal:
            story.append(para(f"{cal['region']} calendar · {n_weeks} weeks · no work on {', '.join(cal['weekend']) or 'no weekly rest day'} "
                              f"or public holidays ({len(cal['holidays'])} skipped). Leave and buffer: {cal['leave_and_buffer_percent']:g}% of working time. "
                              "\"Planned\" includes contingency and PM overhead; \"People\" allows for leave and buffer.", small))
            story.append(Spacer(1, 4))
        story.append(table(["Week", "Day", "Role", "Task", "Phase", "Effort", "Planned", "People", "Role total", "Note"],
                           [[f"Week {row['week']}", row["day"], row["role_title"], f"{row['task_id']} {row['task']}", row["phase"],
                             num(row["effort"], 3), num(row.get("planned", row["effort"]), 3), num(row.get("people", row["effort"]), 3),
                             num(row["cumulative"], 2), row.get("note", "")]
                            for row in dt_rows], [18, 13, 36, 84, 14, 20, 20, 18, 20, 24], right=(1, 5, 6, 7, 8)))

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
