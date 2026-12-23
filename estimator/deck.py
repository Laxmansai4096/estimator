"""The estimate as PowerPoint slides, laid out for the solution pack.

A view of an estimate already made: nothing here changes a number. It covers the estimate parts of the pack: phase-wise
estimates, role against week loading, the task breakdown with the reason for each task, what each role does day by day,
the bill of materials, and the dependencies and assumptions the estimate rests on. Every slide has presenter notes.

House rules of the pack that are applied here: the footer line, the slide number at the top right, logos in the footer
when the logo files exist in the branding folder, the pack's role names, and labour cost at one blended hourly rate.
"""
from __future__ import annotations

import datetime as dt
import io
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from . import store

BLENDED_HOURLY_RATE = 30.0          # USD, the pack's rule for every labour cost
W, H = 20.0, 11.25                  # inches: a large 16:9 canvas, so tables fit without clipping
MARGIN = 0.5
TOP, BOTTOM = 1.45, 10.35           # the band a slide's content may use
NAVY, INK, GREY, ZEBRA, LINE, WHITE = "1F3A5F", "1A1A1A", "5F6B7A", "F3F6FA", "D5DCE6", "FFFFFF"
BRANDING_DIR = store.DATA_DIR / "branding"
LOGOS = {("tcs", False): "tcs_black", ("tcs", True): "tcs_white", ("tata", False): "tata_black", ("tata", True): "tata_white"}

# The pack's role names. Roles it does not name keep their own title.
PACK_ROLES = {"AIE": "AI Engineer", "SWE": "Fullstack Developer", "UX": "UI Developer", "DE": "Data Engineer",
              "MLO": "Cloud Engineer", "SEC": "Cloud Engineer", "SRE": "Cloud Engineer", "RAI": "Responsible AI Specialist"}
ML_PHASE = "P09"                    # fine-tuning and model adaptation: the AI/ML engineer's work here is the ML Engineer's
PACK_ROLE_WORK = {
    "ML Engineer": "Model training, fine-tuning and adaptation",
    "AI Engineer": "Generative and agentic AI: prompts, retrieval, orchestration, agents, evaluation",
    "Fullstack Developer": "Python and API services, integration layer, back end of the user interface",
    "UI Developer": "User interface: journeys, screens and front end",
    "Data Engineer": "Data analysis, preparation, pipelines and data quality",
    "Cloud Engineer": "Cloud set-up, CI/CD, security, access control and observability",
    "Responsible AI Specialist": "Responsible AI and governance",
}


def pack_role(role: str, phase: str, titles: Dict[str, str]) -> str:
    if role == "AIE" and phase == ML_PHASE:
        return "ML Engineer"
    return PACK_ROLES.get(role) or titles.get(role, role)


def _rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h)


def _num(v, d: int = 1) -> str:
    try:
        return f"{float(v):,.{d}f}"
    except (TypeError, ValueError):
        return str(v or "")


def _money(v) -> str:
    return f"USD {float(v):,.0f}"


def _cut(text: Any, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: max(1, n - 1)].rstrip() + "…"


def _notes(logic: str, design: str, highlights: Sequence[str], details: str) -> str:
    return ("LOGIC (why)\n" + logic + "\n\nDESIGN (what)\n" + design + "\n\nHIGHLIGHTS\n"
            + "\n".join("- " + h for h in highlights if h) + "\n\nDETAILS\n" + details)


class _Deck:
    def __init__(self, client: str, project: str):
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self.footer = f"{client} × TCS  |  {project}  |  TCS Confidential"
        self.n = 0
        self.logos_missing = set()

    # ------------------------------------------------------------------ building blocks
    def text(self, slide, x, y, w, h, text, size=14, bold=False, color=INK, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = box.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = anchor
        for i, line in enumerate(str(text).split("\n")):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.alignment = align
            run = para.add_run()
            run.text = line
            run.font.size, run.font.bold, run.font.color.rgb = Pt(size), bold, _rgb(color)
        return box

    def _logo(self, slide, which: str, dark: bool, left: bool) -> None:
        name = LOGOS[(which, dark)]
        path = next((p for ext in ("png", "jpg", "jpeg") if (p := BRANDING_DIR / f"{name}.{ext}").exists()), None)
        if not path:
            self.logos_missing.add(name)
            return
        pic = slide.shapes.add_picture(str(path), Inches(MARGIN), Inches(H - 0.72), height=Inches(0.48))
        if not left:
            pic.left = Inches(W - MARGIN) - pic.width

    def slide(self, title: str, notes: str, dark: bool = False, subtitle: str = ""):
        s = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.n += 1
        fg = WHITE if dark else INK
        if dark:
            s.background.fill.solid()
            s.background.fill.fore_color.rgb = _rgb(NAVY)
        else:
            bar = s.shapes.add_shape(1, 0, 0, Inches(W), Inches(0.12))
            bar.fill.solid()
            bar.fill.fore_color.rgb = _rgb(NAVY)
            bar.line.fill.background()
        if title:
            self.text(s, MARGIN, 0.3, W - 2.6, 0.75, title, size=28, bold=True, color=WHITE if dark else NAVY)
        if subtitle:
            self.text(s, MARGIN, 0.98, W - 2.6, 0.4, subtitle, size=13, color=WHITE if dark else GREY)
        self.text(s, W - 1.9, 0.32, 1.4, 0.5, str(self.n), size=16, bold=True, color=WHITE if dark else NAVY, align=PP_ALIGN.RIGHT)
        self.text(s, 3.0, H - 0.66, W - 6.0, 0.4, self.footer, size=11, color=fg if dark else GREY, align=PP_ALIGN.CENTER)
        self._logo(s, "tcs", dark, True)
        self._logo(s, "tata", dark, False)
        s.notes_slide.notes_text_frame.text = notes
        return s

    def table(self, slide, x, y, widths: Sequence[float], header: Sequence[str], rows: Sequence[Sequence[Any]], size=11,
              right: Sequence[int] = (), bold_rows: Sequence[int] = (), fills: Optional[Dict] = None, heights: Sequence[float] = ()):
        shape = slide.shapes.add_table(len(rows) + 1, len(header), Inches(x), Inches(y), Inches(sum(widths)), Inches(0.4))
        tb = shape.table
        tb.first_row = True
        tb.horz_banding = False
        for i, w in enumerate(widths):
            tb.columns[i].width = Inches(w)
        tb.rows[0].height = Inches(0.42)
        for ri, h in enumerate(heights, 1):
            tb.rows[ri].height = Inches(h)
        for r, cells in enumerate([list(header)] + [list(x) for x in rows]):
            for c, value in enumerate(cells):
                cell = tb.cell(r, c)
                cell.margin_left = cell.margin_right = Inches(0.07)
                cell.margin_top = cell.margin_bottom = Inches(0.035)
                cell.vertical_anchor = MSO_ANCHOR.TOP
                cell.fill.solid()
                cell.fill.fore_color.rgb = _rgb((fills or {}).get((r - 1, c)) or (NAVY if r == 0 else ZEBRA if r % 2 == 0 else WHITE))
                tf = cell.text_frame
                tf.word_wrap = True
                for i, line in enumerate(str("" if value is None else value).split("\n")):
                    para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    para.alignment = PP_ALIGN.RIGHT if (c in right and r > 0) else PP_ALIGN.LEFT
                    run = para.add_run()
                    run.text = line
                    run.font.size = Pt(size)
                    run.font.bold = r == 0 or (r - 1) in bold_rows
                    run.font.color.rgb = _rgb(WHITE if r == 0 else INK)
        return shape

    def paged_table(self, title: str, notes: str, widths: Sequence[float], header: Sequence[str], rows: List[List[Any]], size=11,
                    right: Sequence[int] = (), subtitle: str = "", bold_last: bool = False) -> int:
        """A table over as many slides as it needs. Row heights are worked out from the text, so nothing runs off a slide."""
        line_h = size * 1.22 / 72
        per_inch = 150.0 / size                                    # characters of this size that fit in an inch, on the safe side

        def height(cells) -> float:
            lines = 1
            for c, v in enumerate(cells):
                room = max(4, int((widths[c] - 0.14) * per_inch))
                lines = max(lines, sum(max(1, math.ceil(len(part) / room)) for part in str("" if v is None else v).split("\n")))
            return lines * line_h + 0.09

        pages, page, used, room = [], [], 0.0, BOTTOM - TOP - 0.45
        for row in rows:
            h = height(row)
            if page and used + h > room:
                pages.append(page)
                page, used = [], 0.0
            page.append((row, h))
            used += h
        pages.append(page)
        for i, page in enumerate(pages):
            more = f" ({i + 1} of {len(pages)})" if len(pages) > 1 else ""
            s = self.slide(title + more, notes, subtitle=subtitle)
            last = bold_last and i == len(pages) - 1
            self.table(s, MARGIN, TOP, widths, header, [r for r, _ in page], size=size, right=right,
                       bold_rows=[len(page) - 1] if last else (), heights=[h for _, h in page])
        return len(pages)

    def tiles(self, slide, y, items: Sequence[Sequence[str]]) -> None:
        gap = 0.25
        w = (W - 2 * MARGIN - gap * (len(items) - 1)) / len(items)
        for i, (label, value, sub) in enumerate(items):
            x = MARGIN + i * (w + gap)
            box = slide.shapes.add_shape(1, Inches(x), Inches(y), Inches(w), Inches(1.75))
            box.fill.solid()
            box.fill.fore_color.rgb = _rgb(ZEBRA)
            box.line.color.rgb = _rgb(LINE)
            self.text(slide, x + 0.15, y + 0.12, w - 0.3, 0.35, label, size=12, color=GREY)
            self.text(slide, x + 0.15, y + 0.48, w - 0.3, 0.7, value, size=26, bold=True, color=NAVY)
            self.text(slide, x + 0.15, y + 1.2, w - 0.3, 0.45, sub, size=11, color=GREY)


def _why(t: Dict[str, Any], tier: str, labels: Dict[str, str], complexity: str) -> str:
    """Why a task is in the estimate and what set its size, in words."""
    parts = []
    if t.get("rationale"):
        parts.append(str(t["rationale"]).rstrip(". ") + ".")
    elif t.get("source") in (None, "", "Library"):
        parts.append(f"Standard task of the {t['phase_name']} phase.")
    else:
        parts.append(f"Added for this project ({t['source']}).")
    driver = str(t.get("scale_driver") or "NONE")
    if driver != "NONE" and t.get("driver_qty") not in (None, ""):
        parts.append(f"Sized by {labels.get(driver.lower(), driver.lower())}: {_num(t['driver_qty'], 0)}.")
    if float(t.get("phase_factor") or 1) < 1:
        parts.append(f"Reduced to what the {tier} tier needs.")
    if float(t.get("uplift_mult") or 1) > 1:
        parts.append(f"Heavier because of the project's {str(t.get('uplift', '')).lower().replace('_', ' ')} level.")
    cm = float(t.get("complexity_mult") or 1)
    if cm != 1:
        parts.append(f"{'Raised' if cm > 1 else 'Lowered'} for {complexity} complexity.")
    if t.get("requirement_refs"):
        parts.append("Serves " + ", ".join(t["requirement_refs"]) + ".")
    return " ".join(parts)


def estimate_deck(client: str, project: str, est: Dict[str, Any], assumptions, questions, assumed_parameters=None,
                  extra: Dict[str, Any] = None, titles: Dict[str, str] = None, labels: Dict[str, str] = None) -> bytes:
    """The estimate of one version as a .pptx file."""
    extra, titles, labels = extra or {}, titles or {}, labels or {}
    r = est["result"]
    s, sch, prof = r["summary"], r["schedule"], r["profile"]
    hpd = float(r.get("hours_per_day") or 8)
    rate = BLENDED_HOURLY_RATE
    tasks = [t for t in r["tasks"] if not t["excluded"] and t["effort_days"] > 0]
    left_out = [t for t in r["tasks"] if t["excluded"]]
    days = extra.get("day_tasks") or []
    cal = extra.get("day_calendar") or {}
    tier, complexity = str(prof.get("tier", "")), str(prof.get("complexity", ""))
    total = float(s["total"])
    hours = total * hpd
    for d in days:
        d["_role"] = pack_role(d["role"], d["phase"], titles)
    D = _Deck(client, project)
    version = f"Estimate version {est['version']} ({est['status']}), calculated {str(r['generated_at'])[:10]}"
    cost_note = f"Labour cost uses one blended rate of USD {rate:g} per hour and {hpd:g} working hours a day."

    # ------------------------------------------------------------------ title
    sl = D.slide("", _notes(
        "This section of the pack carries the estimate. It is produced by the estimator from the confirmed delivery parameters and the "
        "task list, so the same inputs always give the same figures.",
        "A title slide naming the client, the use case and the estimate version the following slides come from.",
        [f"Total effort {_num(total)} person-days over {_num(sch['resolved_weeks'])} weeks.", version],
        "The slides that follow cover: the estimate at a glance, phase-wise estimates, effort by role, role against week loading, why the "
        "estimate is the size it is, the task breakdown with the reason for each task, what each role does day by day, the bill of "
        "materials where one exists, and the dependencies, prerequisites and assumptions behind the estimate."), dark=True)
    D.text(sl, 1.2, 3.3, W - 2.4, 1.2, project, size=46, bold=True, color=WHITE)
    D.text(sl, 1.2, 4.7, W - 2.4, 0.7, "Estimate, resource loading and day-wise plan", size=26, color=WHITE)
    D.text(sl, 1.2, 5.7, W - 2.4, 0.9, f"{client} × TCS\n{version}", size=16, color=WHITE)

    # ------------------------------------------------------------------ at a glance
    def _fte_half(v: float) -> float:
        return math.ceil(float(v) * 2 - 1e-9) / 2.0 if v and float(v) > 0 else 0.0

    rl_heads = [sum(_fte_half(x["weekly_fte"][wi]) for x in sch.get("role_loading") or [])
                for wi in range(len(sch.get("weeks") or []))]
    avg_people = _fte_half(sum(rl_heads) / len(rl_heads)) if rl_heads else _fte_half(sch.get("average_fte") or 0)
    peak = max(rl_heads) if rl_heads else max(sch.get("team_headcount_by_week") or [0])
    sl = D.slide("Estimate at a glance", _notes(
        "A reader needs the size, the time and the cost of the work before the detail. These are the figures every later slide adds up to.",
        "Six headline figures, the build-up of the total on the left and the delivery parameters that set it on the right.",
        [f"{_num(total)} person-days, {_num(hours, 0)} hours, {_money(hours * rate)} of labour.",
         f"{_num(sch['resolved_weeks'])} weeks, {sch['start_date']} to {sch['end_date']}.",
         f"Delivery tier {tier}; complexity {complexity}."],
        "The total is the delivery tasks, the project management and governance tasks, a management overhead on the delivery work and a "
        f"contingency reserve. {cost_note} The parameters on the right are the confirmed or assumed values the estimate was calculated from; "
        "changing one of them changes the estimate."), subtitle=version)
    D.tiles(sl, TOP, [("Total effort", f"{_num(total)} PD", f"{_num(hours, 0)} hours"),
                      ("Labour cost", _money(hours * rate), f"blended USD {rate:g} per hour"),
                      ("Duration", f"{_num(sch['resolved_weeks'])} weeks", f"{sch['start_date']} to {sch['end_date']}"),
                      ("Average team", f"{_num(avg_people, 1)} people", "after leave and buffer"),
                      ("Peak team", f"{_num(peak, 1)} people", "busiest week"),
                      ("Delivery tier", tier, f"{complexity} complexity")])
    build = [["Delivery tasks", _num(s["delivery"]), _num(s["delivery"] * hpd, 0), _money(s["delivery"] * hpd * rate)],
             ["Project management and governance tasks", _num(s["pm_tasks"]), _num(s["pm_tasks"] * hpd, 0), _money(s["pm_tasks"] * hpd * rate)],
             ["Project management overhead", _num(s["pm_overhead"]), _num(s["pm_overhead"] * hpd, 0), _money(s["pm_overhead"] * hpd * rate)],
             ["Contingency reserve", _num(s["contingency"]), _num(s["contingency"] * hpd, 0), _money(s["contingency"] * hpd * rate)],
             ["TOTAL", _num(total), _num(hours, 0), _money(hours * rate)]]
    D.table(sl, MARGIN, 3.6, [4.6, 1.5, 1.4, 1.9], ["Build-up of the total", "Person-days", "Hours", "Labour cost"], build, size=13,
            right=(1, 2, 3), bold_rows=[4])
    params = [[labels.get(k, k), _num(v, 0) if isinstance(v, (int, float)) else str(v)] for k, v in prof.items() if not k.startswith("_")]
    half = math.ceil(len(params) / 2)
    D.table(sl, 10.4, 3.6, [3.0, 1.5], ["Delivery parameter", "Value"], params[:half], size=11)
    if params[half:]:
        D.table(sl, 15.0, 3.6, [3.0, 1.5], ["Delivery parameter", "Value"], params[half:], size=11)

    # ------------------------------------------------------------------ phase-wise
    by_phase = defaultdict(list)
    for t in tasks:
        by_phase[t["phase"]].append(t)
    task_total = sum(t["effort_days"] for t in tasks) or 1.0
    rows = []
    for ph in sch["phases"]:
        ts = by_phase.get(ph["phase"], [])
        e = sum(t["effort_days"] for t in ts)
        if not ts:
            continue
        rows.append([ph["phase"], ph["name"], ph["start_date"], ph["end_date"], len(ts), _num(e), _num(e * hpd, 0), _money(e * hpd * rate),
                     f"{e / task_total:.0%}"])
    for label, v in (("Project management overhead", s["pm_overhead"]), ("Contingency reserve", s["contingency"])):
        rows.append(["", label, "", "", "", _num(v), _num(v * hpd, 0), _money(v * hpd * rate), ""])
    rows.append(["", "TOTAL", sch["start_date"], sch["end_date"], len(tasks), _num(total), _num(hours, 0), _money(hours * rate), ""])
    big = sorted(((sum(t["effort_days"] for t in ts), p) for p, ts in by_phase.items()), reverse=True)[:3]
    names = {p["phase"]: p["name"] for p in sch["phases"]}
    D.paged_table("Phase-wise estimates", _notes(
        "The phases show where the effort goes and when, so the reader can judge whether the weight sits in the right places.",
        "One row per delivery phase with its dates, number of tasks, effort, hours, labour cost and share of the task effort; then the "
        "management overhead and the contingency reserve, and the total.",
        [f"Largest phases: " + "; ".join(f"{names.get(p, p)} {_num(e)} PD" for e, p in big) + ".",
         f"{len(tasks)} tasks in the estimate, {len(left_out)} standard tasks left out as not needed for this solution."],
        "Phases run in sequence with an overlap, so the dates of neighbouring phases overlap. A phase with no tasks for this solution is not "
        f"shown. The share column is of the task effort, before overhead and reserve. {cost_note}"),
        [0.9, 6.0, 1.6, 1.6, 1.0, 1.7, 1.5, 2.2, 1.5], ["Phase", "Name", "Start", "End", "Tasks", "Effort (PD)", "Hours", "Labour cost", "Share"],
        rows, size=12, right=(4, 5, 6, 7, 8), bold_last=True, subtitle=version)

    # ------------------------------------------------------------------ roles
    role_effort, role_planned, role_people = defaultdict(float), defaultdict(float), defaultdict(float)
    for t in tasks:
        role_effort[pack_role(t["primary_role"], t["phase"], titles)] += t["effort_days"]
    week_days: Dict[int, set] = defaultdict(set)
    week_role: Dict[int, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for d in days:
        role_planned[d["_role"]] += d["planned"]
        role_people[d["_role"]] += d["people"]
        week_days[d["week"]].add(d["date"])
        week_role[d["week"]][d["_role"]] += d["people"]
    if not days:
        factor = total / task_total
        role_planned = defaultdict(float, {k: v * factor for k, v in role_effort.items()})
    order, seen = [], set()
    for code in list(titles) or [t["primary_role"] for t in tasks]:
        for name in ([pack_role(code, ML_PHASE, titles)] if code == "AIE" else []) + [pack_role(code, "", titles)]:
            if name not in seen and (role_planned.get(name) or role_effort.get(name)):
                seen.add(name)
                order.append(name)
    order += [n for n in role_planned if n not in seen]
    own = {titles.get(c, c): next((x["responsibilities"] for x in r["roles"] if x["role"] == c), "") for c in titles}
    weeks = sorted(week_days)
    fte = {w: {n: week_role[w][n] / max(1, len(week_days[w])) for n in order} for w in weeks}
    rows = []
    for n in order:
        pd = role_planned.get(n, 0.0)
        rows.append([n, PACK_ROLE_WORK.get(n) or own.get(n, ""), _num(role_effort.get(n, 0)), _num(pd), _num(pd * hpd, 0), _money(pd * hpd * rate),
                     _num(max((fte[w][n] for w in weeks), default=0), 2) if weeks else ""])
    rows.append(["TOTAL", "", _num(sum(role_effort.values())), _num(total), _num(hours, 0), _money(hours * rate), ""])
    D.paged_table("Effort and labour cost by role", _notes(
        "The pack names who does which kind of work. This slide books the estimate to those roles so staffing and cost can be read by role.",
        "One row per role: the work it covers, its task effort, the effort planned for it once management overhead and the contingency "
        "reserve are spread in, the hours and labour cost of that planned effort, and its busiest week in people.",
        ["Model training and fine-tuning is booked to the ML Engineer; generative and agentic AI work to the AI Engineer.",
         "Cloud set-up, CI/CD, security and observability are booked to the Cloud Engineer.",
         f"Planned effort adds up to the whole estimate: {_num(total)} person-days."],
        "Each task is booked to its lead role. The estimator's roles are shown under the pack's names: its AI/ML engineer becomes the ML "
        "Engineer for the fine-tuning and model adaptation phase and the AI Engineer elsewhere; its full-stack software engineer becomes the "
        "Fullstack Developer; its UX/UI designer the UI Developer; its MLOps, security and platform engineers the Cloud Engineer. Roles the "
        f"pack does not name keep their own title. The whole management overhead is booked to the project manager. {cost_note}"),
        [3.2, 6.6, 1.6, 2.2, 1.3, 2.0, 1.6], ["Role", "Work covered", "Task effort (PD)", "Planned with overhead and reserve (PD)", "Hours",
                                               "Labour cost", "Peak people"], rows, size=12, right=(2, 3, 4, 5, 6), bold_last=True, subtitle=version)

    # ------------------------------------------------------------------ role against week
    if weeks:
        def _fte_half(v: float) -> float:
            return math.ceil(v * 2 - 1e-9) / 2.0 if v >= 0.005 else 0.0

        rfte = {w: {n: _fte_half(fte[w][n]) for n in order} for w in weeks}
        top = max((rfte[w][n] for w in weeks for n in order), default=0) or 1.0
        chunk = 14
        parts = [weeks[i:i + chunk] for i in range(0, len(weeks), chunk)]
        for pi, part in enumerate(parts):
            more = f" ({pi + 1} of {len(parts)})" if len(parts) > 1 else ""
            sl = D.slide("Role against week resource loading" + more, _notes(
                "Staffing is decided week by week. This table shows how many people of each role the plan needs in each week.",
                "Roles down the side, weeks across the top (Week 1, Week 2, ...). A cell is the average number of people of "
                "that role needed across the working days of that week. Darker cells are heavier weeks. The last row is the whole team.",
                [f"Leave and buffer of {_num(cal.get('leave_and_buffer_percent', 0), 0)}% of working time is already allowed for.",
                 f"Busiest week needs {max(sum(rfte[w].values()) for w in weeks):g} people in total.",
                 "A week with a public holiday has fewer working days, not fewer people."],
                "The plan spreads each task evenly over the working days of its phase. People needed is the planned effort of the day, with "
                "overhead and reserve, divided by the share of a working day a person is really available after leave and buffer. Weeks follow "
                f"the calendar of {cal.get('region', prof.get('geography', ''))}: no work on {', '.join(cal.get('weekend') or []) or 'weekly rest days'} "
                "or on its public holidays."), subtitle="People needed each week, after leave and buffer")
            cw = min(1.05, (W - 2 * MARGIN - 3.4) / len(part))
            fills, rows = {}, []
            for ri, n in enumerate(order):
                rows.append([n] + [(f"{rfte[w][n]:g}" if rfte[w][n] else "") for w in part])
                for ci, w in enumerate(part):
                    v = rfte[w][n] / top
                    if v > 0.02:
                        fills[(ri, ci + 1)] = "DCE7F5" if v < 0.34 else "B5CDEB" if v < 0.67 else "8DB3E2"
            rows.append(["WHOLE TEAM"] + [f"{sum(rfte[w].values()):g}" for w in part])
            D.table(sl, MARGIN, TOP, [3.4] + [cw] * len(part), ["Role"] + [f"Week {w}" for w in part], rows, size=11,
                    right=range(1, len(part) + 1), bold_rows=[len(rows) - 1], fills=fills)

    # ------------------------------------------------------------------ justification
    scope = r.get("scope") or {}
    ai = r.get("ai_workstream") or {}
    top_tasks = sorted(tasks, key=lambda t: -t["effort_days"])[:10]
    sl = D.slide("Why the estimate is this size", _notes(
        "An estimate is only useful if a reviewer can see what drives it and challenge it. This slide names the drivers.",
        "On the left, the things that set the size of this estimate. On the right, the ten largest tasks, which carry the most weight.",
        [f"Delivery tier {tier} and {complexity} complexity set the depth of every phase.",
         f"The ten largest tasks are {sum(t['effort_days'] for t in top_tasks) / task_total:.0%} of the task effort."],
        "Every task starts from a standard effort in the estimation library. That effort is then set to the depth the delivery tier needs "
        "for its phase, sized by the quantity that drives it (for example the number of integrations or data sources), made heavier where "
        "compliance or security demand it, and adjusted for technical complexity. Management overhead and a contingency reserve are added on "
        "top. Tasks the solution does not need are left out. Review the delivery tier, the complexity and the quantities first: they move "
        "the total the most."), subtitle=version)
    cfg = est.get("model", {}).get("config", {}) if isinstance(est.get("model"), dict) else {}
    drivers = [["Delivery tier", f"{tier}: sets how much of each phase is needed."],
               ["Technical complexity", f"{complexity}: applied to every task."],
               ["Compliance and security", f"{prof.get('compliance', '')}; {prof.get('security', '')}: heavier compliance and security tasks where they apply."],
               ["Quantities", "; ".join(f"{labels.get(k, k)} {_num(prof[k], 0)}" for k in ("usecases", "integrations", "datasources", "personas",
                                                                                         "channels", "envs", "languages", "components", "docs")
                                        if isinstance(prof.get(k), (int, float))) or "none set"],
               ["Scope fitted to the solution", (f"{scope.get('solution_type')}: " if scope.get("solution_type") else "")
                + f"{len(tasks)} tasks kept, {len(left_out)} standard tasks left out."],
               ["AI workstream", f"{ai.get('task_count', 0)} tasks, {_num(ai.get('effort_days', 0))} PD, {float(ai.get('share_of_delivery') or 0):.0%} of delivery effort."
                if ai else "Not separated for this estimate."],
               ["Management overhead", f"{_num(s['pm_overhead'])} PD" + (f" ({float(cfg['pm_overhead']):.0%} of delivery effort)." if cfg.get("pm_overhead") else ".")],
               ["Contingency reserve", f"{_num(s['contingency'])} PD" + (f" ({float(cfg['contingency']):.0%})." if cfg.get("contingency") else ".")],
               ["Leave and buffer", f"{_num(cal.get('leave_and_buffer_percent', 0), 0)}% of working time: adds people, not effort."]]
    D.table(sl, MARGIN, TOP, [2.8, 6.4], ["What sets the size", "In this estimate"], drivers, size=12)
    D.table(sl, 10.1, TOP, [0.9, 5.6, 1.9, 1.0], ["Task", "Ten largest tasks", "Role", "PD"],
            [[t["task_id"], _cut(t["task"], 95), pack_role(t["primary_role"], t["phase"], titles), _num(t["effort_days"])] for t in top_tasks],
            size=11, right=(3,))

    # ------------------------------------------------------------------ task breakdown
    for ph in sch["phases"]:
        ts = by_phase.get(ph["phase"])
        if not ts:
            continue
        e = sum(t["effort_days"] for t in ts)
        rows = [[t["task_id"], t["task"], pack_role(t["primary_role"], t["phase"], titles), _num(t["effort_days"]), _num(t["effort_days"] * hpd, 0),
                 _why(t, tier, labels, complexity)] for t in ts]
        rows.append(["", f"Phase total: {len(ts)} tasks", "", _num(e), _num(e * hpd, 0), f"Labour cost {_money(e * hpd * rate)}."])
        biggest = max(ts, key=lambda t: t["effort_days"])
        D.paged_table(f"Task breakdown: {ph['phase']} {ph['name']}", _notes(
            "The total is only as credible as the tasks under it. Each task is listed with the reason it is needed and what set its size.",
            "One row per task of this phase: who leads it, its effort in person-days and hours, and why it is in the estimate.",
            [f"{len(ts)} tasks, {_num(e)} person-days, {ph['start_date']} to {ph['end_date']}.",
             f"Largest task: {biggest['task_id']} {_cut(biggest['task'], 80)} ({_num(biggest['effort_days'])} PD)."],
            "Effort is the task's own effort, before management overhead and the contingency reserve. 'Sized by' names the quantity that "
            "scales the task. 'Reduced to what the tier needs' means the delivery tier calls for less than the full production depth of "
            f"this phase. Requirement references point to the requirements the task serves. {cost_note}"),
            [0.9, 6.6, 2.5, 1.1, 1.0, 6.9], ["Task", "What is done", "Lead role", "Effort (PD)", "Hours", "Why it is needed and what set its size"],
            rows, size=11, right=(3, 4), bold_last=True, subtitle=f"{ph['start_date']} to {ph['end_date']}")

    # ------------------------------------------------------------------ day by day
    by_week = defaultdict(list)
    for d in days:
        by_week[d["week"]].append(d)
    holidays = {h["date"]: h["name"] for h in cal.get("holidays") or []}
    holiday_week = {}                       # a holiday belongs to the week it falls inside, else to the nearest week
    for h in holidays:
        inside = [w for w in weeks if min(week_days[w]) <= h <= max(week_days[w])]
        near = min(weeks, key=lambda w: min(abs((dt.date.fromisoformat(h) - dt.date.fromisoformat(x)).days) for x in week_days[w]), default=None)
        holiday_week[h] = inside[0] if inside else near
    for w in weeks:
        dates = sorted(week_days[w])
        cw = (W - 2 * MARGIN - 2.6) / len(dates)
        room = int((cw - 0.14) * 150 / 9) - 1
        cell: Dict[tuple, list] = defaultdict(list)
        for d in by_week[w]:
            cell[(d["_role"], d["date"])].append(d)
        active = [n for n in order if any((n, x) in cell for x in dates)]
        rows = []
        for n in active:
            row = [n]
            for x in dates:
                items = sorted(cell.get((n, x), []), key=lambda d: -d["planned"])
                if not items:
                    row.append("")
                    continue
                lines = [f"{_num(sum(i['planned'] for i in items), 2)} PD, {len(items)} task{'s' if len(items) != 1 else ''}"]
                lines += [_cut(f"{i['task_id']} {i['task']}", room) for i in items[:2]]
                if len(items) > 2:
                    lines.append(f"+ {len(items) - 2} more: " + _cut(", ".join(str(i["task_id"]) for i in items[2:]), max(8, room - 10)))
                row.append("\n".join(lines))
            rows.append(row)
        rows.append(["People needed"] + [_num(sum(d["people"] for d in by_week[w] if d["date"] == x), 1) for x in dates])
        head = ["Role"] + [f"Week {w} · Day {i}" for i, _ in enumerate(dates, 1)]
        phases_now = sorted({d["phase"] for d in by_week[w] if d["task_id"] != "PM-OH"})
        skipped = [v for k, v in holidays.items() if holiday_week.get(k) == w]
        D.paged_table(f"Day by day: week {w}", _notes(
            "The team needs to know what each role works on each day, and a reviewer needs to see the plan is on real working days.",
            "Roles down the side, the working days of this week across the top. A cell gives the planned effort of that role that day, its "
            "two largest tasks and the identifiers of the rest. The last row is the people needed that day.",
            [f"Phases active this week: {', '.join(f'{p} {names.get(p, p)}' for p in phases_now) or 'none'}.",
             ("Public holiday this week, no work planned: " + "; ".join(skipped) + ".") if skipped else "No public holiday in this week.",
             f"{len(dates)} working days this week."],
            "Each task's effort is spread evenly over the working days of its phase, so a role may show several tasks in one day with a part "
            "of a day on each. Planned effort includes the task's share of the contingency reserve; the management overhead is the project "
            "manager's daily line (PM-OH). People needed allows for leave and buffer. The full list of every task on every day is in the "
            "'Day-wise tasks' sheet of the Excel file of this version."),
            [2.6] + [cw] * len(dates), head, rows, size=9, bold_last=True,
            subtitle=f"Week {w} ({len(dates)} working days)" + (f"  |  holiday skipped: {'; '.join(skipped)}" if skipped else ""))

    # ------------------------------------------------------------------ bill of materials
    bom = extra.get("bom") or []
    if bom:
        D.paged_table("Bill of materials", _notes(
            "Effort is one part of the cost of the solution. The bill of materials lists what has to be bought or provisioned to run it.",
            "One row per component: its category, purpose, platform, the offering proposed, the quantity and unit, the environment and the "
            "commercial model.",
            [f"{len(bom)} components.", "No prices are included: every offering and its availability must be checked with the provider.",
             f"Labour for the whole estimate: {_num(total)} person-days, {_money(hours * rate)}."],
            "The components come from the solution design of this project. Quantities come from the sizing of the solution. Offerings are "
            "proposals to verify, not confirmed stock-keeping units."),
            [0.8, 2.2, 3.4, 4.3, 1.8, 3.2, 1.2, 1.3, 0.8], ["ID", "Category", "Component", "Purpose", "Platform", "Offering (to be verified)",
                                                             "Quantity", "Unit", "Env."],
            [[b.get("id", ""), b.get("category", ""), b.get("component", ""), b.get("purpose", ""), b.get("platform", ""), b.get("sku", ""),
              _num(b.get("quantity"), 0) if isinstance(b.get("quantity"), (int, float)) else b.get("quantity", ""), b.get("unit", ""),
              b.get("environment", "")] for b in bom], size=10, right=(6,))

    # ------------------------------------------------------------------ dependencies and assumptions
    basis = [["Calendar", f"{cal.get('region', prof.get('geography', ''))}: no work on {', '.join(cal.get('weekend') or sch.get('weekend') or []) or 'weekly rest days'}."],
             ["Public holidays skipped", "; ".join(f"{h['date']} {h['name']}" for h in cal.get("holidays") or sch.get("holidays_in_window") or [])
              or "None fall in the plan's dates."],
             ["Leave and buffer", f"{_num(cal.get('leave_and_buffer_percent', 0), 0)}% of working time "
                                  f"({'set for this project' if cal.get('leave_and_buffer_from') == 'project' else 'the default'})."],
             ["Working day", f"{hpd:g} hours."],
             ["Labour cost", f"One blended rate of USD {rate:g} per hour for every role."],
             ["Start date", f"{sch['start_date']}; the plan assumes the team and its access are ready on that day."]]
    basis += [["Parameter assumed, not confirmed", f"{p['label']}: {p['value']}"] for p in (assumed_parameters or [])]
    basis += [["Note from the estimator", w] for w in r.get("warnings") or [] if "rate card" not in w]
    note = _notes(
        "An estimate holds only while the things it rests on hold. These slides list them so each can be confirmed or challenged.",
        "First the basis of the plan (calendar, buffer, working day, cost rate, parameters still assumed). Then the assumptions made where "
        "the material was silent, and the questions still open, each with the value the estimate used.",
        [f"{len([a for a in assumptions if a['status'] != 'rejected'])} assumptions and "
         f"{len([q for q in questions if q['status'] == 'open'])} open questions sit under this estimate.",
         "If an assumption turns out wrong, change the parameter or the answer in the estimator and calculate again."],
        "Assumptions come from three places: statements in the client's material, questions left unanswered, and gaps the material did not "
        "cover. An open question shows the value used while it stays unanswered. Dependencies on the client (access, data, environments, "
        "decision makers) are those named in these assumptions and questions; none is added here.")
    D.paged_table("Dependencies, prerequisites and assumptions: basis of the plan", note, [4.2, 14.8], ["Item", "What the estimate uses"],
                  basis, size=12)
    origin = {"document": "Stated in the client's material", "clarification": "Unanswered question", "closure": "Gap not covered by the material",
              "parameter": "Delivery parameter"}
    arows = [[a["text"], origin.get(a["origin"], a["origin"]), a["status"]] for a in assumptions if a["status"] != "rejected"]
    if arows:
        D.paged_table("Dependencies, prerequisites and assumptions: assumptions", note, [13.4, 3.8, 1.8],
                      ["Assumption", "Where it comes from", "Status"], arows, size=11)
    qrows = [[q.get("priority", ""), q["question"], q.get("owner", ""), q.get("assumption_if_unknown", "")] for q in questions if q["status"] == "open"]
    if qrows:
        D.paged_table("Dependencies, prerequisites and assumptions: open questions", note, [1.3, 9.0, 2.2, 6.5],
                      ["Priority", "Question still open", "Who should answer", "Used until answered"], qrows, size=11)

    buf = io.BytesIO()
    D.prs.save(buf)
    return buf.getvalue()

