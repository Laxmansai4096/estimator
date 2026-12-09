"""Deterministic estimation and scheduling engine.

Effort follows the reference workbook ('04 Task Library' / '20 Estimates') exactly,
including Excel ROUND half-up semantics. The LLM never produces effort numbers here:
it can only supply driver values and (architect-accepted) tailored tasks.
"""
from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional

ENGINE_VERSION = "2.0.0"

DRIVER_FIELDS = {
    "USECASES": "usecases", "INTEGRATIONS": "integrations", "DATASOURCES": "datasources",
    "PERSONAS": "personas", "CHANNELS": "channels", "ENVS": "envs", "LANGUAGES": "languages",
    "COMPONENTS": "components", "DOCS": "docs",
}
DOMAINS = ["AI / GenAI", "Generic Software", "Hybrid (AI + Generic)"]
TIER_INDEX = {"PoC": 0, "Pilot": 1, "MVP": 2, "Production Grade": 3}


def xround(value: float, digits: int = 2) -> float:
    """Excel ROUND (half away from zero) on the 15-significant-digit value Excel stores."""
    d = Decimal(repr(round(float(value), 12)))
    return float(d.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


# --------------------------------------------------------------------------- factors
def phase_factor(model: Dict[str, Any], phase: str, tier: str) -> float:
    anchors = model["phases"][phase]
    info = model["tiers"].get(tier)
    if info is None:
        raise ValueError(f"Unknown delivery tier '{tier}'")
    prod = anchors["Production Grade"]
    if info["kind"] == "Delta on live":
        return prod * model["incremental_scope_share"]
    target = anchors[info["target"]]
    if info["kind"] == "Base":
        return target
    source = anchors[info["source"]]
    return max(0.0, (target - source) * model["transition_rework_uplift"]) + model["transition_mobilisation_floor"] * target


def scale_factor(model: Dict[str, Any], driver: str, quantity: Optional[float]) -> float:
    spec = model["scale_drivers"].get(driver)
    if not spec or driver == "NONE" or spec["elasticity"] == 0:
        return 1.0
    qty = spec["baseline"] if quantity is None else float(quantity)
    return max(model["scale_floor"], 1 + spec["elasticity"] * (qty / max(spec["baseline"], 1) - 1))


def task_applies(applies_to: str, domain: str) -> bool:
    if applies_to == "BOTH":
        return True
    if domain.startswith("Hybrid"):
        return applies_to in ("AI", "GEN")
    return (applies_to == "AI" and domain == "AI / GenAI") or (applies_to == "GEN" and domain == "Generic Software")


# --------------------------------------------------------------------------- validation
REQUIRED_PROFILE = ["tier", "duration_weeks", "start_date", "geography", "domain", "complexity",
                    "compliance", "security"] + list(DRIVER_FIELDS.values())


def validate_profile(model: Dict[str, Any], p: Dict[str, Any]) -> List[str]:
    errors = []
    for key in REQUIRED_PROFILE:
        if p.get(key) in (None, ""):
            errors.append(f"'{key}' is required")
    if errors:
        return errors
    if p["tier"] not in model["tiers"]:
        errors.append(f"tier must be one of {list(model['tiers'])}")
    if p["domain"] not in DOMAINS:
        errors.append(f"domain must be one of {DOMAINS}")
    for key, table in (("complexity", "complexity"), ("compliance", "compliance"), ("security", "security")):
        if p[key] not in model[table]:
            errors.append(f"{key} must be one of {list(model[table])}")
    if p.get("ha_dr") and p["ha_dr"] not in model["ha_dr"]:
        errors.append(f"ha_dr must be one of {list(model['ha_dr'])}")
    try:
        if float(p["duration_weeks"]) <= 0:
            errors.append("duration_weeks must be positive")
    except (TypeError, ValueError):
        errors.append("duration_weeks must be a number")
    for f in DRIVER_FIELDS.values():
        try:
            if float(p[f]) < 0:
                errors.append(f"{f} cannot be negative")
        except (TypeError, ValueError):
            errors.append(f"{f} must be a number")
    try:
        dt.date.fromisoformat(str(p["start_date"])[:10])
    except ValueError:
        errors.append("start_date must be YYYY-MM-DD")
    return errors


# --------------------------------------------------------------------------- effort
def build_tasks(model, p, tailoring=None) -> List[Dict[str, Any]]:
    tailoring = tailoring or {}
    removed = {r["task_id"]: r.get("reason", "") for r in tailoring.get("remove", [])}
    cplx = model["complexity"][p["complexity"]]
    comp = model["compliance"][p["compliance"]]
    sec = model["security"][p["security"]]
    rows = []
    library = [dict(t, source="Library") for t in model["tasks"]]
    added = [dict(t, applies_to="BOTH", source=t.get("source") or "AI-tailored (accepted)") for t in tailoring.get("add", [])]
    for t in library + added:
        if not task_applies(t.get("applies_to", "BOTH"), p["domain"]):
            continue
        if t["phase"] not in model["phases"]:
            raise ValueError(f"Task {t.get('task_id')} has unknown phase {t['phase']}")
        driver = t.get("scale_driver") or "NONE"
        qty = p.get(DRIVER_FIELDS.get(driver, ""), None)
        pf = phase_factor(model, t["phase"], p["tier"])
        sf = scale_factor(model, driver, qty)
        um = sec if t.get("uplift") == "SEC" else comp if t.get("uplift") == "COMP" else 1.0
        excluded = t.get("task_id") in removed
        effort = 0.0 if excluded else xround(float(t["base_days"]) * pf * sf * um * cplx, 2)
        rows.append({
            "task_id": t.get("task_id"), "phase": t["phase"], "phase_name": model["phases"][t["phase"]]["name"],
            "task": t["task"], "primary_role": t["primary_role"], "support_roles": t.get("support_roles", []),
            "scale_driver": driver, "driver_qty": qty, "uplift": t.get("uplift", "NONE"),
            "applies_to": "AI" if t["source"] != "Library" and _ai_shaped(t) else t.get("applies_to", "BOTH"),
            "base_days": float(t["base_days"]), "phase_factor": round(pf, 4), "scale_factor": round(sf, 4),
            "uplift_mult": um, "complexity_mult": cplx, "effort_days": effort, "source": t["source"],
            "excluded": excluded, "exclusion_reason": removed.get(t.get("task_id"), ""),
            "rationale": t.get("rationale", ""), "requirement_refs": t.get("requirement_refs", []),
        })
    return rows


def summarise_effort(model, tasks) -> Dict[str, float]:
    cfg = model["config"]
    delivery = xround(sum(t["effort_days"] for t in tasks if t["phase"] != "P18"), 1)
    pm_tasks = xround(sum(t["effort_days"] for t in tasks if t["phase"] == "P18"), 1)
    pm_overhead = xround(delivery * cfg["pm_overhead"], 1)
    contingency = xround((delivery + pm_tasks + pm_overhead) * cfg["contingency"], 1)
    total = xround(delivery + pm_tasks + pm_overhead + contingency, 1)
    return {"delivery": delivery, "pm_tasks": pm_tasks, "pm_overhead": pm_overhead,
            "contingency": contingency, "total": total}


# --------------------------------------------------------------------------- calendar
def working_days(model, geography: str, start: dt.date, count: int):
    cal = model.get("calendars", {}).get(geography, {})
    holidays = {h["date"]: h["name"] for h in cal.get("holidays", [])}
    recurring = {h["md"]: h["name"] for h in cal.get("recurring", [])}
    years_covered = {h[:4] for h in holidays}
    per_week = int(model["config"]["working_days_per_week"])
    days, skipped, d = [], [], start
    while len(days) < count:
        if d.weekday() < per_week:
            name = holidays.get(d.isoformat()) or recurring.get(d.isoformat()[5:])
            if name:
                skipped.append({"date": d.isoformat(), "name": name})
            else:
                days.append(d)
        d += dt.timedelta(days=1)
    missing = sorted({str(x.year) for x in days} - years_covered)
    return days, skipped, missing


# --------------------------------------------------------------------------- schedule
def _phase_windows(model, tasks, total_days: float):
    order = [c for c in model["phases"] if c != "P18"]
    effort = defaultdict(float)
    for t in tasks:
        effort[t["phase"]] += t["effort_days"]
    active = [c for c in order if effort[c] > 0]
    f = model["config"]["phase_overlap"]
    if not active:
        return {}
    # Scale so that the phase that finishes last ends on the final day. (Scaling to the last phase's end is wrong
    # when an earlier, longer phase outlasts it: that phase would run past the end date and lose effort.)
    cursor, latest = 0.0, 0.0
    for c in active:
        latest = max(latest, cursor + effort[c])
        cursor += effort[c] * (1 - f)
    k = total_days / latest if latest else 0
    windows, cursor = {}, 0.0
    for c in active:
        d = effort[c] * k
        windows[c] = (cursor, cursor + d)
        cursor += d * (1 - f)
    windows["P18"] = (0.0, float(total_days))
    return windows


def _daily_load(tasks, windows, n_days: int):
    load = defaultdict(lambda: [0.0] * n_days)
    for t in tasks:
        if t["effort_days"] <= 0 or t["phase"] not in windows:
            continue
        s, e = windows[t["phase"]]
        span = max(e - s, 1e-9)
        for day in range(int(math.floor(s)), min(n_days, int(math.ceil(e)))):
            overlap = max(0.0, min(day + 1, e) - max(day, s))
            load[t["primary_role"]][day] += t["effort_days"] * overlap / span
    return load


def build_schedule(model, p, tasks, summary) -> Dict[str, Any]:
    cfg = model["config"]
    avail = max(cfg["productive_utilisation"] * (1 - cfg["leave_and_buffer"]), 0.01)
    gran = cfg["min_fte_granularity"]
    ref_days = max(1, round(float(p["duration_weeks"]) * cfg["working_days_per_week"]))
    start = dt.date.fromisoformat(str(p["start_date"])[:10])
    # PM overhead and contingency are real effort: carry them on the PM role and pro rata.
    task_total = sum(t["effort_days"] for t in tasks) or 1.0
    uplift = (summary["total"] - summary["pm_overhead"]) / task_total
    sched_tasks = [dict(t, effort_days=t["effort_days"] * uplift) for t in tasks]
    sched_tasks.append({"phase": "P18", "primary_role": "PM", "effort_days": summary["pm_overhead"]})

    n_days, binding, iterations = ref_days, [], 0
    while True:
        iterations += 1
        windows = _phase_windows(model, sched_tasks, n_days)
        load = _daily_load(sched_tasks, windows, n_days)
        days, skipped, missing = working_days(model, p["geography"], start, n_days)
        weeks = []
        for i, d in enumerate(days):
            key = d.isocalendar()[:2]
            if not weeks or weeks[-1]["key"] != key:
                weeks.append({"key": key, "start": d, "idx": []})
            weeks[-1]["idx"].append(i)
        role_weeks = {}
        for role, arr in load.items():
            role_weeks[role] = [sum(arr[i] for i in w["idx"]) / len(w["idx"]) / avail for w in weeks]
        heads = [sum(math.ceil(rw[w] / gran - 1e-9) * gran for rw in role_weeks.values()) for w in range(len(weeks))]
        ramps = [heads[0]] + [heads[i] - heads[i - 1] for i in range(1, len(heads))]
        peak = {r: max(v) for r, v in role_weeks.items()}
        over_fte = {r: v for r, v in peak.items() if v > cfg["max_fte_per_role"] + 1e-9}
        max_ramp = max(ramps[1:], default=0)
        over_ramp = max_ramp > cfg["max_ramp_per_week"] + 1e-9
        if (not over_fte and not over_ramp) or iterations > 60:
            break
        if over_fte:
            worst = max(over_fte.values()) / cfg["max_fte_per_role"]
            binding = [f"{r}: peak {v:.2f} FTE > max {cfg['max_fte_per_role']}" for r, v in over_fte.items()]
            n_days = max(n_days + 1, math.ceil(n_days * min(worst, 1.5)))
        else:
            binding = [f"Team ramp +{max_ramp:.2f} people in one week > max {cfg['max_ramp_per_week']}"]
            n_days = max(n_days + 1, math.ceil(n_days * 1.05))

    def day_date(x: float) -> str:
        i = min(max(int(math.floor(x)), 0), len(days) - 1)
        return days[i].isoformat()

    phases = []
    for code, (s, e) in windows.items():
        eff = sum(t["effort_days"] for t in tasks if t["phase"] == code)
        phases.append({"phase": code, "name": model["phases"][code]["name"], "start_day": round(s, 2),
                       "end_day": round(e, 2), "start_date": day_date(s), "end_date": day_date(max(e - 1e-6, s)),
                       "effort_days": xround(eff, 2)})
    phases.sort(key=lambda x: (x["phase"] == "P18", x["start_day"]))
    loading = []
    for role in model["roles"]:
        if role not in role_weeks:
            continue
        loading.append({"role": role, "title": model["roles"][role]["title"],
                        "weekly_fte": [round(v, 2) for v in role_weeks[role]],
                        "peak_fte": round(peak[role], 2),
                        "flag": "OK" if peak[role] <= cfg["max_fte_per_role"] + 1e-9 else "OVER CAP"})
    return {
        "reference_working_days": ref_days, "resolved_working_days": n_days,
        "reference_weeks": float(p["duration_weeks"]),
        "resolved_weeks": round(n_days / cfg["working_days_per_week"], 1),
        "stretched": n_days > ref_days, "binding_constraints": binding,
        "start_date": days[0].isoformat(), "end_date": days[-1].isoformat(),
        "holidays_in_window": skipped, "calendar_years_missing_holidays": missing,
        "weeks": [w["start"].isoformat() for w in weeks],
        "team_headcount_by_week": [round(h, 2) for h in heads],
        "phases": phases, "role_loading": loading,
        "effective_availability": avail,
        "elapsed_days_at_1fte": xround(summary["total"] / avail, 0),
        "average_fte": round(summary["total"] / avail / n_days, 2),
    }


def day_tasks(model, result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The plan day by day: for every working day, which role works on which task and for how much of a day.

    A view of an estimate already made. Each task's own effort is spread evenly over the working days of its phase, so
    the rows of one task add up to that task's effort."""
    sch, p = result["schedule"], result["profile"]
    n = int(sch["resolved_working_days"])
    days, _, _ = working_days(model, p["geography"], dt.date.fromisoformat(str(sch["start_date"])[:10]), n)
    windows = {ph["phase"]: (float(ph["start_day"]), float(ph["end_day"])) for ph in sch["phases"]}
    week_of, last_key = [], None
    for d in days:
        key = d.isocalendar()[:2]
        week_of.append((week_of[-1] if week_of else 0) + (1 if key != last_key else 0))
        last_key = key
    titles = {r: v["title"] for r, v in model["roles"].items()}
    order = {r: i for i, r in enumerate(model["roles"])}
    rows = []
    for t in result["tasks"]:
        if t["excluded"] or t["effort_days"] <= 0 or t["phase"] not in windows:
            continue
        s, e = windows[t["phase"]]
        span = max(e - s, 1e-9)
        first, last = int(math.floor(s)), min(n, int(math.ceil(e))) - 1
        for day in range(first, last + 1):
            overlap = max(0.0, min(day + 1, e) - max(day, s))
            if overlap <= 0:
                continue
            rows.append({"date": days[day].isoformat(), "day": day + 1, "week": week_of[day], "role": t["primary_role"],
                         "role_title": titles.get(t["primary_role"], t["primary_role"]), "task_id": t["task_id"], "task": t["task"],
                         "phase": t["phase"], "effort": t["effort_days"] * overlap / span,
                         "note": "Task starts" if day == first else "Task ends" if day == last else ""})
    rows.sort(key=lambda r: (r["day"], order.get(r["role"], 99), str(r["task_id"])))
    running: Dict[str, float] = defaultdict(float)
    for r in rows:
        running[r["role"]] += r["effort"]
        r["effort"], r["cumulative"] = round(r["effort"], 3), round(running[r["role"]], 2)
    return rows


# --------------------------------------------------------------------------- AI workstream
AI_ROLES = ("AIE", "MLO", "RAI")
AI_CORE_PHASES = ("P06", "P07", "P08", "P09", "P11")
AI_DOMAINS = [
    {"key": "data", "name": "Data and knowledge preparation", "phases": ("P03", "P06"),
     "outcome": "Curated corpus, golden dataset, parsing, chunking and embedding pipelines that refresh on schedule."},
    {"key": "retrieval", "name": "Retrieval and knowledge base", "phases": ("P07",),
     "outcome": "Index and retrieval strategy tuned against the golden set, with measured recall and ranking quality."},
    {"key": "models", "name": "Models, prompts and orchestration", "phases": ("P08",),
     "outcome": "Chosen model(s), versioned prompts, agent or orchestration flows, structured outputs, grounding and cost controls."},
    {"key": "adaptation", "name": "Fine-tuning and model adaptation", "phases": ("P09",),
     "outcome": "Evidence on whether adaptation beats the baseline, and a promoted model if it does."},
    {"key": "evaluation", "name": "Evaluation and quality", "phases": ("P11",),
     "outcome": "Automated evaluation harness, quality thresholds, SME review rounds and a regression baseline."},
    {"key": "responsible", "name": "Responsible AI, safety and security", "phases": ("P12",),
     "outcome": "Impact assessment, guardrails, bias and threat testing, and the audit evidence pack."},
    {"key": "platform", "name": "AI platform and LLMOps", "phases": ("P05", "P13", "P14", "P16"),
     "outcome": "Model endpoints, vector store, registries, release pipeline, and cost, quality and drift monitoring."},
    {"key": "experience", "name": "AI experience and enablement", "phases": ("P01", "P02", "P04", "P10", "P15", "P17", "P18"),
     "outcome": "Conversation and interaction design, feedback loop, and guides for maintaining prompts and content."},
]


def _ai_shaped(t: Dict[str, Any]) -> bool:
    return t.get("primary_role") in AI_ROLES or t.get("phase") in AI_CORE_PHASES


def ai_workstream(result: Dict[str, Any], model: Dict[str, Any]) -> Dict[str, Any]:
    """The AI part of an estimate: which tasks, how much effort, who, and when.

    A task belongs here when the task library marks it as AI-only, or an AI role (AI engineer, MLOps, Responsible AI)
    leads it. Nothing is re-estimated: every figure is a view of the tasks, summary and schedule already in `result`.
    """
    library = {t["task_id"]: t.get("applies_to", "BOTH") for t in model.get("tasks", [])}
    s, sch = result["summary"], result["schedule"]
    hpd = float(result.get("hours_per_day") or model["config"].get("hours_per_day", 8))
    windows = {p["phase"]: p for p in sch["phases"]}
    domain_of = {ph: d for d in AI_DOMAINS for ph in d["phases"]}
    load = (s["total"] / s["delivery"]) if s["delivery"] else 1.0   # share of PM effort and contingency carried by each delivery day
    avail = sch.get("effective_availability") or 1.0

    has_ai = task_applies("AI", result["profile"]["domain"])   # a generic-software project has no AI workstream

    def is_ai(t):
        applies = t.get("applies_to") or (library.get(t.get("task_id")) if t.get("source") == "Library" else None)
        if applies == "AI":
            return True
        return has_ai and (t["primary_role"] in AI_ROLES or (applies is None and _ai_shaped(t)))

    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for t in result["tasks"]:
        if t["excluded"] or t["effort_days"] <= 0 or t["phase"] == "P18" or not is_ai(t):
            continue
        w = windows.get(t["phase"], {})
        parts = [f"{t['base_days']:g} base days", f"tier {t['phase_factor']:g}"]
        if t["scale_driver"] != "NONE":
            parts.append(f"{t['scale_driver'].lower()} ({t['driver_qty']:g}) {t['scale_factor']:g}" if isinstance(t["driver_qty"], (int, float))
                         else f"{t['scale_driver'].lower()} {t['scale_factor']:g}")
        if t["uplift"] != "NONE":
            parts.append(f"{'security' if t['uplift'] == 'SEC' else 'compliance'} {t['uplift_mult']:g}")
        parts.append(f"complexity {t['complexity_mult']:g}")
        groups[domain_of.get(t["phase"], AI_DOMAINS[-1])["key"]].append({
            "task_id": t["task_id"], "task": t["task"], "phase": t["phase"], "phase_name": t["phase_name"],
            "primary_role": t["primary_role"], "support_roles": t["support_roles"], "effort_days": t["effort_days"],
            "effort_hours": xround(t["effort_days"] * hpd, 0), "start_date": w.get("start_date"), "end_date": w.get("end_date"),
            "start_day": w.get("start_day", 0), "end_day": w.get("end_day", 0),
            "how": " x ".join(parts), "source": t["source"], "requirement_refs": t.get("requirement_refs", [])})
    direct = sum(t["effort_days"] for g in groups.values() for t in g)
    domains, role_days = [], defaultdict(float)
    for d in AI_DOMAINS:
        g = sorted(groups.get(d["key"], []), key=lambda t: (t["start_day"], t["task_id"] or ""))
        if not g:
            continue
        eff = sum(t["effort_days"] for t in g)
        start, end = min(t["start_day"] for t in g), max(t["end_day"] for t in g)
        by_role = defaultdict(float)
        for t in g:
            by_role[t["primary_role"]] += t["effort_days"]
            role_days[t["primary_role"]] += t["effort_days"]
        domains.append({
            "key": d["key"], "name": d["name"], "outcome": d["outcome"], "effort_days": xround(eff, 1),
            "loaded_days": xround(eff * load, 1), "share_of_ai": round(eff / direct, 4) if direct else 0,
            "start_date": min(t["start_date"] for t in g if t["start_date"]), "end_date": max(t["end_date"] for t in g if t["end_date"]),
            "start_day": start, "end_day": end,
            "average_people": round(eff * load / avail / max(end - start, 1), 2),
            "roles": [{"role": r, "title": model["roles"].get(r, {}).get("title", r), "days": xround(v, 1)} for r, v in sorted(by_role.items(), key=lambda x: -x[1])],
            "tasks": [{k: v for k, v in t.items() if k not in ("start_day", "end_day")} for t in g]})
    loaded = xround(direct * load, 1)
    first = min((d["start_day"] for d in domains), default=0)
    last = max((d["end_day"] for d in domains), default=0)
    return {
        "task_count": sum(len(d["tasks"]) for d in domains), "effort_days": xround(direct, 1), "loaded_days": loaded,
        "loaded_hours": xround(loaded * hpd, 0), "share_of_delivery": round(direct / s["delivery"], 4) if s["delivery"] else 0,
        "project_total": s["total"], "start_date": min((d["start_date"] for d in domains), default=None),
        "end_date": max((d["end_date"] for d in domains), default=None),
        "average_people": round(loaded / avail / max(last - first, 1), 2) if domains else 0,
        "working_days": sch["resolved_working_days"],
        "domains": domains,
        "roles": [{"role": r, "title": model["roles"].get(r, {}).get("title", r), "days": xround(v, 1), "loaded_days": xround(v * load, 1),
                   "lead": r in AI_ROLES} for r, v in sorted(role_days.items(), key=lambda x: -x[1])],
        "milestones": [{"date": d["end_date"], "name": d["name"] + " complete", "outcome": d["outcome"]}
                       for d in sorted(domains, key=lambda d: d["end_day"])],
        "basis": ("Tasks the task library marks as AI-only, plus tasks led by the AI engineer, MLOps or Responsible AI roles. "
                  "Effort is the same task effort as the full estimate. Loaded effort adds this workstream's proportional share of "
                  "project management and contingency. Dates come from the phase each task belongs to."),
    }


# --------------------------------------------------------------------------- cost and range
def rate_card_for(model, geography: Optional[str]) -> Dict[str, Any]:
    """The rate card of the delivery location, or the default one when that location has none of its own.
    A role the location's card leaves out is charged at the default card's rate."""
    default = model["rate_card"]
    regional = (model.get("rate_cards") or {}).get(geography or "")
    if not regional:
        return dict(default, region="Default", fallback=bool(geography), for_geography=geography or "")
    return {"currency": regional.get("currency") or default["currency"], "is_placeholder": bool(regional.get("is_placeholder")),
            "day_rates": {**default["day_rates"], **(regional.get("day_rates") or {})}, "region": geography, "fallback": False,
            "for_geography": geography}


def costing(model, tasks, summary, geography: Optional[str] = None) -> Dict[str, Any]:
    rc = rate_card_for(model, geography)
    rates = rc["day_rates"]
    by_role = defaultdict(float)
    for t in tasks:
        by_role[t["primary_role"]] += t["effort_days"]
    lines = [{"role": r, "title": model["roles"].get(r, {}).get("title", r), "days": xround(d, 2),
              "day_rate": rates.get(r, 0.0), "cost": xround(d * rates.get(r, 0.0), 2)}
             for r, d in by_role.items() if d > 0]
    lines.sort(key=lambda x: -x["days"])
    delivery_cost = sum(x["cost"] for x in lines)
    pmo_cost = xround(summary["pm_overhead"] * rates.get("PM", 0.0), 2)
    cont_cost = xround((delivery_cost + pmo_cost) * model["config"]["contingency"], 2)
    return {"currency": rc["currency"], "is_placeholder": rc.get("is_placeholder", False), "roles": lines,
            "rate_card_region": rc["region"], "rate_card_fallback": rc["fallback"],
            "delivery_cost": xround(delivery_cost, 2), "pm_overhead_cost": pmo_cost,
            "contingency_cost": cont_cost, "total_cost": xround(delivery_cost + pmo_cost + cont_cost, 2)}


def estimate_range(model, total: float, uncertainty: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cfg = model["config"]
    u = uncertainty or {}
    n_assume = int(u.get("assumptions", 0))
    avg_conf = float(u.get("avg_confidence", 1.0))
    high_pct = min(cfg["range_cap_pct"], cfg["range_base_pct"] + cfg["range_per_assumption_pct"] * n_assume
                   + max(0.0, 1.0 - avg_conf) * 0.5)
    low_pct = cfg["range_base_pct"] / 2
    return {"low": xround(total * (1 - low_pct), 1), "likely": total, "high": xround(total * (1 + high_pct), 1),
            "low_pct": low_pct, "high_pct": round(high_pct, 4),
            "basis": (f"High = likely x (1 + {cfg['range_base_pct']:.0%} base + {cfg['range_per_assumption_pct']:.1%}"
                      f" x {n_assume} assumptions or open questions + 50% x (1 - avg requirement confidence {avg_conf:.0%})),"
                      f" capped at {cfg['range_cap_pct']:.0%}. Low = likely x (1 - {low_pct:.0%}).")}


def run_estimate(model, profile, tailoring=None, uncertainty=None) -> Dict[str, Any]:
    errors = validate_profile(model, profile)
    if errors:
        raise ValueError("; ".join(errors))
    tasks = build_tasks(model, profile, tailoring)
    summary = summarise_effort(model, tasks)
    schedule = build_schedule(model, profile, tasks, summary)
    role_days = defaultdict(float)
    for t in tasks:
        role_days[t["primary_role"]] += t["effort_days"]
    roles = [{"role": r, "title": model["roles"][r]["title"], "responsibilities": model["roles"][r]["responsibilities"],
              "days": xround(role_days.get(r, 0.0), 1)} for r in model["roles"] if role_days.get(r, 0) > 0]
    warnings = []
    if schedule["calendar_years_missing_holidays"]:
        warnings.append(f"Only fixed-date statutory holidays are applied for {', '.join(schedule['calendar_years_missing_holidays'])} in "
                        f"{profile['geography']}. Add that year's floating holidays (e.g. festivals) under Default settings > Public holidays (administrator).")
    rc = rate_card_for(model, profile.get("geography"))
    if rc["fallback"] and model.get("rate_cards"):
        warnings.append(f"No rate card is set for {profile['geography']}, so the default rate card ({rc['currency']}) was used. "
                        "An administrator can add one under Settings > Rate cards.")
    if rc.get("is_placeholder"):
        warnings.append(f"The {'default' if rc['region'] == 'Default' else rc['region']} rate card is a placeholder. "
                        "Set real day rates under Default settings (administrator) before quoting cost.")
    if schedule["stretched"]:
        warnings.append("Schedule stretched beyond the reference duration: " + "; ".join(schedule["binding_constraints"]))
    result = {
        "engine_version": ENGINE_VERSION, "model_version": model.get("model_version"),
        "profile": profile, "summary": summary, "range": estimate_range(model, summary["total"], uncertainty),
        "tasks": tasks, "roles": roles, "schedule": schedule, "cost": costing(model, tasks, summary, profile.get("geography")),
        "effort_hours": xround(summary["total"] * float(model["config"].get("hours_per_day", 8)), 0),
        "hours_per_day": float(model["config"].get("hours_per_day", 8)),
        "warnings": warnings, "task_count": sum(1 for t in tasks if not t["excluded"]),
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    result["ai_workstream"] = ai_workstream(result, model)
    return result
