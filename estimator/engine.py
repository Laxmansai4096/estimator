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

ENGINE_VERSION = "2.1.0"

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
    if p.get("leave_buffer") not in (None, ""):
        try:
            if not 0 <= float(p["leave_buffer"]) <= 50:
                errors.append("leave_buffer must be between 0 and 50 (percent)")
        except (TypeError, ValueError):
            errors.append("leave_buffer must be a number")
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
    from . import domain_model, effective_config
    tailoring = tailoring or {}
    removed = {r["task_id"]: r.get("reason", "") for r in tailoring.get("remove", [])}
    excluded_roles = {r for r in (tailoring.get("excluded_roles") or []) if r in model["roles"]}
    excluded_phases = {ph for ph in (tailoring.get("excluded_phases") or []) if ph in model["phases"]}
    eff_cfg = tailoring.get("effective_config")
    capabilities = tailoring.get("capabilities")
    if eff_cfg is None and capabilities is not None:
        eff_cfg = effective_config.build_effective_config(
            profile=p,
            scope={"capabilities": capabilities},
            owner_capability=tailoring.get("owner_capability") or "",
            excluded_roles=list(excluded_roles),
            excluded_phases=list(excluded_phases),
            mode=effective_config.MODE_PROJECT_ESTIMATION,
        )
    elif eff_cfg is None and tailoring.get("mode") == effective_config.MODE_PROJECT_ESTIMATION:
        eff_cfg = effective_config.build_effective_config(
            profile=p,
            scope=None,
            owner_capability=tailoring.get("owner_capability") or "",
            excluded_roles=list(excluded_roles),
            excluded_phases=list(excluded_phases),
            mode=effective_config.MODE_PROJECT_ESTIMATION,
        )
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
        role = t["primary_role"]
        tid = t.get("task_id") or ""
        role_excluded = role in excluded_roles
        phase_excluded = t["phase"] in excluded_phases
        app_dec = domain_model.evaluate_task_applicability_decision(
            t, eff_cfg, tailoring.get("requirements") or [], tier=p["tier"], domain=p["domain"]
        )
        app_ok = app_dec["applicable"]
        app_reason = app_dec["reason"]
        app_cap = ", ".join(app_dec["capability_refs"])
        t_meta = app_dec["meta"]
        excluded = tid in removed or role_excluded or phase_excluded or not app_ok
        excluded_by = ""
        if tid in removed:
            excl_reason = removed.get(tid, "")
            excluded_by = "automatic" if excl_reason.startswith(("Not needed:", "Excluded automatically:")) else "user"
        elif not app_ok:
            excl_reason = app_reason
            excluded_by = "automatic"
        elif phase_excluded:
            ph_name = model["phases"].get(t["phase"], {}).get("name", t["phase"])
            excl_reason = f"Phase excluded: {t['phase']} {ph_name}"
            excluded_by = "user"
        elif role_excluded:
            role_title = model["roles"].get(role, {}).get("title", role)
            excl_reason = f"Role excluded: {role_title}"
            excluded_by = "user"
        else:
            excl_reason = ""
        is_shared = tid in domain_model.SHARED_TASK_IDS or t_meta.get("scope") == "PROJECT_SHARED" or t.get("phase") == "P18"
        task_scope = t.get("task_scope") or ("PROJECT_SHARED" if is_shared else (t_meta.get("scope") or "USE_CASE_SPECIFIC"))
        cap = t.get("capability") or app_cap
        shared_key = t.get("shared_task_key") or (f"SHARED:{tid}" if task_scope == "PROJECT_SHARED" else "")
        if excluded:
            req_refs, mapped_reason, map_type, map_conf = [], "", "UNRESOLVED", 0.0
        else:
            det = domain_model.map_task_requirements_detail(t, tailoring.get("requirements") or [])
            req_refs = det["requirement_refs"]
            mapped_reason = det["mapping_reason"]
            map_type = det["mapping_type"]
            map_conf = det["mapping_confidence"]
        incl_reason = "" if excluded else (t.get("inclusion_reason") or mapped_reason or app_reason or ("Standard library task" if t["source"] == "Library" else t.get("rationale", "")))
        effort = 0.0 if excluded else xround(float(t["base_days"]) * pf * sf * um * cplx, 2)
        rows.append({
            "task_id": t.get("task_id"), "phase": t["phase"], "phase_name": model["phases"][t["phase"]]["name"],
            "task": t["task"], "primary_role": role,
            "support_roles": [r for r in t.get("support_roles", []) if r not in excluded_roles],
            "scale_driver": driver, "driver_qty": qty, "uplift": t.get("uplift", "NONE"),
            "applies_to": "AI" if t["source"] != "Library" and _ai_shaped(t) else t.get("applies_to", "BOTH"),
            "base_days": float(t["base_days"]), "phase_factor": round(pf, 4), "scale_factor": round(sf, 4),
            "uplift_mult": um, "complexity_mult": cplx, "effort_days": effort, "source": t["source"],
            "excluded": excluded, "exclusion_reason": excl_reason, "excluded_by": excluded_by,
            "inclusion_reason": incl_reason, "capability": cap, "task_scope": task_scope,
            "shared_task_key": shared_key,
            "owner_use_case_id": t.get("owner_use_case_id") or ((eff_cfg or {}).get("use_case_id") or ""),
            "dependencies": t.get("dependencies") or t_meta.get("dependencies") or [],
            "mapping_type": map_type, "mapping_confidence": map_conf,
            "rationale": t.get("rationale", ""), "requirement_refs": req_refs,
        })
    return rows


def summarise_effort(model, tasks, excluded_roles=None, excluded_phases=None) -> Dict[str, float]:
    cfg = model["config"]
    excluded_roles = set(excluded_roles or ())
    excluded_phases = set(excluded_phases or ())
    delivery = xround(sum(t["effort_days"] for t in tasks if t["phase"] != "P18"), 1)
    pm_tasks = xround(sum(t["effort_days"] for t in tasks if t["phase"] == "P18"), 1)
    pm_overhead = 0.0 if ("PM" in excluded_roles or "P18" in excluded_phases) else xround(delivery * cfg["pm_overhead"], 1)
    contingency = xround((delivery + pm_tasks + pm_overhead) * cfg["contingency"], 1)
    total = xround(delivery + pm_tasks + pm_overhead + contingency, 1)
    return {"delivery": delivery, "pm_tasks": pm_tasks, "pm_overhead": pm_overhead,
            "contingency": contingency, "total": total}


# --------------------------------------------------------------------------- calendar
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def weekend_days(model, geography: str) -> List[int]:
    """The days of the week nobody works in this region (0 = Monday ... 6 = Sunday). A region keeps its own weekend in
    the administrator's calendar data; one that has none set uses the last days of the week, from 'working days per week'."""
    own = (model.get("calendars", {}).get(geography) or {}).get("weekend")
    if isinstance(own, list):
        days = sorted({int(x) for x in own if isinstance(x, (int, float)) and 0 <= int(x) <= 6})
        if len(days) < 7:
            return days
    return list(range(int(model["config"]["working_days_per_week"]), 7))


def week_key(model, geography: str):
    """Which week a date belongs to. A week starts on the region's first working day after its days off: Monday for a
    Saturday-Sunday weekend, Sunday for a Friday-Saturday one."""
    off = set(weekend_days(model, geography))
    first = next((d for d in range(7) if d not in off and (d - 1) % 7 in off), 0)
    return lambda date: date - dt.timedelta(days=(date.weekday() - first) % 7)


def week_length(model, geography: str) -> int:
    return 7 - len(weekend_days(model, geography))


def leave_buffer(model, p: Dict[str, Any]) -> float:
    """The share of working time held back for leave, sickness and the unforeseen: the project's own figure (a percentage
    among its delivery parameters) or, when it has none, the organisation's default."""
    own = p.get("leave_buffer")
    if own in (None, ""):
        return float(model["config"]["leave_and_buffer"])
    return min(max(float(own), 0.0), 50.0) / 100.0


def availability(model, p: Dict[str, Any]) -> float:
    return max(model["config"]["productive_utilisation"] * (1 - leave_buffer(model, p)), 0.01)


def working_days(model, geography: str, start: dt.date, count: int):
    cal = model.get("calendars", {}).get(geography, {})
    holidays = {h["date"]: h["name"] for h in cal.get("holidays", [])}
    recurring = {h["md"]: h["name"] for h in cal.get("recurring", [])}
    years_covered = {h[:4] for h in holidays}
    weekend = set(weekend_days(model, geography))
    days, skipped, d = [], [], start
    while len(days) < count:
        if d.weekday() not in weekend:
            name = holidays.get(d.isoformat()) or recurring.get(d.isoformat()[5:])
            if name:
                skipped.append({"date": d.isoformat(), "name": name})
            else:
                days.append(d)
        d += dt.timedelta(days=1)
    missing = sorted({str(x.year) for x in days} - years_covered)
    return days, skipped, missing


# --------------------------------------------------------------------------- schedule
def _phase_windows(model, tasks, total_days: float, gate_finish_day: float = 0.0):
    order = [c for c in model["phases"] if c != "P18"]
    effort = defaultdict(float)
    for t in tasks:
        effort[t["phase"]] += t["effort_days"]
    active = [c for c in order if effort[c] > 0]
    f = model["config"]["phase_overlap"]
    if not active:
        return {}
    # Scale so that the phase that finishes last ends on the final day.
    # If a mandatory approval gate (e.g. QSIRT/HLD) constrains P05+, enforce gate_finish_day.
    if gate_finish_day > 0:
        windows, cursor = {}, 0.0
        pre = [c for c in active if c in ("P01", "P02", "P03", "P04")]
        post = [c for c in active if c not in ("P01", "P02", "P03", "P04")]
        pre_latest = 0.0
        for c in pre:
            pre_latest = max(pre_latest, cursor + effort[c])
            cursor += effort[c] * (1 - f)
        post_start = max(cursor, min(gate_finish_day, total_days * 0.85))
        post_span_raw = 0.0
        pcur = 0.0
        for c in post:
            post_span_raw = max(post_span_raw, pcur + effort[c])
            pcur += effort[c] * (1 - f)
        avail_post = max(1.0, total_days - post_start)
        k_pre = min(1.0, post_start / pre_latest) if pre_latest > 0 else 1.0
        k_post = avail_post / post_span_raw if post_span_raw > 0 else 1.0
        cursor = 0.0
        for c in pre:
            d = effort[c] * k_pre
            windows[c] = (cursor, cursor + d)
            cursor += d * (1 - f)
        cursor = post_start
        for c in post:
            d = effort[c] * k_post
            windows[c] = (cursor, cursor + d)
            cursor += d * (1 - f)
        windows["P18"] = (0.0, float(total_days))
        return windows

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


def build_schedule(model, p, tasks, summary, extra_roles=None, approval_gates=None, role_capacities=None, enforce_role_cap: Optional[float] = None) -> Dict[str, Any]:
    cfg = model["config"]
    avail = availability(model, p)
    gran = cfg["min_fte_granularity"]
    per_week = week_length(model, p["geography"])
    ref_days = max(1, round(float(p["duration_weeks"]) * per_week))
    start = dt.date.fromisoformat(str(p["start_date"])[:10])
    # PM overhead and contingency are real effort: carry them on the PM role and pro rata.
    task_total = sum(t["effort_days"] for t in tasks) or 1.0
    uplift = (summary["total"] - summary["pm_overhead"]) / task_total
    sched_tasks = [dict(t, effort_days=t["effort_days"] * uplift) for t in tasks]
    sched_tasks.append({"phase": "P18", "primary_role": "PM", "effort_days": summary["pm_overhead"]})

    caps_map = {str(k): float(v) for k, v in (role_capacities or {}).items() if v not in (None, "")}
    default_cap = float(enforce_role_cap) if enforce_role_cap is not None else float(cfg["max_fte_per_role"])
    def _cap(role: str) -> float:
        return caps_map.get(role, default_cap)

    # Approval-gate dependency enforcement (Phase 7)
    ag = approval_gates if isinstance(approval_gates, dict) else {}
    gate_lead_weeks = float(ag.get("max_lead_weeks") or 0) if ag.get("gates") and ag.get("scenario") != "before_start" else 0.0
    gate_finish_day = gate_lead_weeks * per_week
    n_days, binding, iterations = ref_days, [], 0
    if gate_finish_day > 0 and gate_finish_day >= ref_days * 0.6:
        min_feasible = math.ceil(gate_finish_day + max(2.0 * per_week, ref_days * 0.5))
        if min_feasible > n_days:
            n_days = min_feasible
            binding.append(f"Mandatory approval gate(s) require {gate_lead_weeks:g} week(s) before dependent implementation (P05+)")

    key_of = week_key(model, p["geography"])
    while True:
        iterations += 1
        windows = _phase_windows(model, sched_tasks, n_days, gate_finish_day=gate_finish_day)
        load = _daily_load(sched_tasks, windows, n_days)
        days, skipped, missing = working_days(model, p["geography"], start, n_days)
        weeks = []
        for i, d in enumerate(days):
            key = key_of(d)
            if not weeks or weeks[-1]["key"] != key:
                weeks.append({"key": key, "start": d, "idx": []})
            weeks[-1]["idx"].append(i)
        role_weeks = {}
        for role, arr in load.items():
            role_weeks[role] = [sum(arr[i] for i in w["idx"]) / len(w["idx"]) / avail for w in weeks]
        heads = [sum(math.ceil(rw[w] / gran - 1e-9) * gran for rw in role_weeks.values()) for w in range(len(weeks))]
        ramps = [heads[0]] + [heads[i] - heads[i - 1] for i in range(1, len(heads))]
        peak = {r: max(v) for r, v in role_weeks.items()}
        over_fte = {r: v for r, v in peak.items() if v > _cap(r) + 1e-9}
        max_ramp = max(ramps[1:], default=0)
        over_ramp = max_ramp > cfg["max_ramp_per_week"] + 1e-9
        if (not over_fte and not over_ramp) or iterations > 60:
            break
        if over_fte:
            worst = max(v / max(_cap(r), 0.1) for r, v in over_fte.items())
            msg = "; ".join(f"{r}: peak {v:.2f} FTE > cap {_cap(r):g}" for r, v in over_fte.items())
            if msg not in binding:
                binding.append(msg)
            n_days = max(n_days + 1, math.ceil(n_days * min(worst, 1.5)))
        else:
            msg = f"Team ramp +{max_ramp:.2f} people in one week > max {cfg['max_ramp_per_week']}"
            if msg not in binding:
                binding.append(msg)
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
    extra_set = set(extra_roles or ())
    caps_map = {str(k): float(v) for k, v in (role_capacities or {}).items() if v not in (None, "")}
    for role in model["roles"]:
        if role not in role_weeks:
            if role in extra_set:
                avail_fte = caps_map.get(role)
                loading.append({"role": role, "title": model["roles"][role]["title"],
                                "weekly_fte": [0.0] * len(weeks), "peak_fte": 0.0,
                                "required_fte": 0.0, "available_fte": avail_fte,
                                "allocated_fte": 0.0, "capacity_gap": 0.0 if avail_fte is not None else None,
                                "flag": "NO TASKS"})
            continue
        req_fte = round(peak[role], 2)
        avail_fte = caps_map.get(role)
        gap = round(max(0.0, req_fte - avail_fte), 2) if avail_fte is not None else None
        alloc_fte = round(min(req_fte, avail_fte), 2) if avail_fte is not None else req_fte
        if peak[role] > cfg["max_fte_per_role"] + 1e-9:
            r_flag = "OVER CAP"
        elif avail_fte is not None and gap > 1e-9:
            r_flag = "OVER CAPACITY"
        elif avail_fte is not None:
            r_flag = "OK"
        else:
            r_flag = "UNVERIFIED"
        loading.append({"role": role, "title": model["roles"][role]["title"],
                        "weekly_fte": [round(v, 2) for v in role_weeks[role]],
                        "peak_fte": req_fte, "required_fte": req_fte,
                        "available_fte": avail_fte, "allocated_fte": alloc_fte,
                        "capacity_gap": gap, "flag": r_flag})
    elapsed_cal = (days[-1] - days[0]).days + 1 if days else 0
    partial_weeks = [i + 1 for i, w in enumerate(weeks) if len(w["idx"]) < per_week]
    partial_note = (
        f"Calendar shows {len(weeks)} week bucket(s) for {n_days} working days ({round(n_days / per_week, 1)} working-week equivalents) "
        f"because week(s) {', '.join(str(x) for x in partial_weeks)} are partial (start date or holiday offset)."
        if partial_weeks else ""
    )
    eff_based_fte = round(summary["total"] / avail / n_days, 2) if n_days else 0.0
    return {
        "reference_working_days": ref_days, "resolved_working_days": n_days,
        "reference_weeks": float(p["duration_weeks"]),
        "resolved_weeks": round(n_days / per_week, 1),
        "working_week_equivalents": round(n_days / per_week, 1),
        "elapsed_calendar_days": elapsed_cal,
        "calendar_week_buckets": len(weeks),
        "partial_weeks": partial_weeks,
        "partial_calendar_week_note": partial_note,
        "stretched": n_days > ref_days, "binding_constraints": binding,
        "start_date": days[0].isoformat(), "end_date": days[-1].isoformat(),
        "holidays_in_window": skipped, "calendar_years_missing_holidays": missing,
        "weeks": [w["start"].isoformat() for w in weeks],
        "team_headcount_by_week": [round(h, 2) for h in heads],
        "phases": phases, "role_loading": loading,
        "effective_availability": avail,
        "leave_and_buffer": round(leave_buffer(model, p), 4),
        "leave_and_buffer_from": "project" if p.get("leave_buffer") not in (None, "") else "default",
        "cover_days": xround(summary["total"] / avail - summary["total"], 1),
        "weekend": [WEEKDAYS[i] for i in weekend_days(model, p["geography"])],
        "working_days_per_week": per_week,
        "elapsed_days_at_1fte": xround(summary["total"] / avail, 0),
        "effort_based_fte": eff_based_fte,
        "average_fte": eff_based_fte,
    }


OVERHEAD_TASK_ID = "PM-OH"


def day_tasks(model, result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The plan day by day: for every working day of the delivery region (its weekends and public holidays left out),
    which role works on which task and for how much of a day.

    A view of an estimate already made. Each task's own effort is spread evenly over the working days of its phase, so
    the rows of one task add up to that task's effort. Beside it each row carries what the plan really books for it:
    'planned' adds the row's share of the contingency reserve, and 'people' is how many people that takes once leave and
    buffer are allowed for. Project management overhead has rows of its own, so 'planned' adds up to the whole estimate."""
    sch, p, summary = result["schedule"], result["profile"], result["summary"]
    n = int(sch["resolved_working_days"])
    days, _, _ = working_days(model, p["geography"], dt.date.fromisoformat(str(sch["start_date"])[:10]), n)
    windows = {ph["phase"]: (float(ph["start_day"]), float(ph["end_day"])) for ph in sch["phases"]}
    avail = float(sch.get("effective_availability") or availability(model, p))
    task_total = sum(t["effort_days"] for t in result["tasks"]) or 1.0
    reserve = (summary["total"] - summary["pm_overhead"]) / task_total     # the contingency, carried pro rata by every task
    week_of, last_key, key_of = [], None, week_key(model, p["geography"])
    for d in days:
        key = key_of(d)
        week_of.append((week_of[-1] if week_of else 0) + (1 if key != last_key else 0))
        last_key = key
    titles = {r: v["title"] for r, v in model["roles"].items()}
    order = {r: i for i, r in enumerate(model["roles"])}
    work = [(t["task_id"], t["task"], t["phase"], t["primary_role"], t["effort_days"], reserve) for t in result["tasks"]
            if not t["excluded"] and t["effort_days"] > 0 and t["phase"] in windows]
    if summary.get("pm_overhead", 0) > 0:
        work.append((OVERHEAD_TASK_ID, "Project management overhead across the whole plan", "P18", "PM", summary["pm_overhead"], 1.0))
    rows = []
    for task_id, name, phase, role, effort, factor in work:
        s, e = windows.get(phase, (0.0, float(n)))
        span = max(e - s, 1e-9)
        first, last = int(math.floor(s)), min(n, int(math.ceil(e))) - 1
        for day in range(first, last + 1):
            overlap = max(0.0, min(day + 1, e) - max(day, s))
            if overlap <= 0:
                continue
            share = effort * overlap / span
            rows.append({"date": days[day].isoformat(), "weekday": WEEKDAYS[days[day].weekday()], "day": day + 1, "week": week_of[day],
                         "role": role, "role_title": titles.get(role, role), "task_id": task_id, "task": name, "phase": phase,
                         "effort": share, "planned": share * factor, "people": share * factor / avail,
                         "note": "Task starts" if day == first else "Task ends" if day == last else ""})
    rows.sort(key=lambda r: (r["day"], order.get(r["role"], 99), str(r["task_id"])))
    running: Dict[str, float] = defaultdict(float)
    for r in rows:
        running[r["role"]] += r["effort"]
        r["effort"], r["cumulative"] = round(r["effort"], 3), round(running[r["role"]], 2)
        r["planned"], r["people"] = round(r["planned"], 3), round(r["people"], 3)
    return rows


def day_calendar(model, result: Dict[str, Any]) -> Dict[str, Any]:
    """What the day-by-day plan was laid on: the region, its weekend, the holidays it stepped over, and the leave and
    buffer it allows for."""
    sch, p = result["schedule"], result["profile"]
    share = float(sch["leave_and_buffer"]) if "leave_and_buffer" in sch else leave_buffer(model, p)
    return {"region": p["geography"], "weekend": sch.get("weekend") or [WEEKDAYS[i] for i in weekend_days(model, p["geography"])],
            "holidays": sch.get("holidays_in_window", []), "years_without_holidays": sch.get("calendar_years_missing_holidays", []),
            "leave_and_buffer_percent": round(share * 100, 1), "leave_and_buffer_from": sch.get("leave_and_buffer_from", "default"),
            "cover_days": sch.get("cover_days"), "working_days": sch["resolved_working_days"],
            "start_date": sch["start_date"], "end_date": sch["end_date"]}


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


def _is_ai_task(t: Dict[str, Any], library: Dict[str, str], has_ai: bool) -> bool:
    applies = t.get("applies_to") or (library.get(t.get("task_id")) if t.get("source") == "Library" else None)
    if applies == "AI":
        return True
    return has_ai and (t["primary_role"] in AI_ROLES or (applies is None and _ai_shaped(t)))


def _build_workstream(result: Dict[str, Any], model: Dict[str, Any], domains_spec: List[Dict[str, Any]],
                      include_ai: bool, basis: str, share_key: str) -> Dict[str, Any]:
    library = {t["task_id"]: t.get("applies_to", "BOTH") for t in model.get("tasks", [])}
    s, sch = result["summary"], result["schedule"]
    hpd = float(result.get("hours_per_day") or model["config"].get("hours_per_day", 8))
    windows = {p["phase"]: p for p in sch["phases"]}
    domain_of = {ph: d for d in domains_spec for ph in d["phases"]}
    load = (s["total"] / s["delivery"]) if s["delivery"] else 1.0
    avail = sch.get("effective_availability") or 1.0
    has_ai = task_applies("AI", result["profile"]["domain"])

    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for t in result["tasks"]:
        if t["excluded"] or t["effort_days"] <= 0 or t["phase"] == "P18":
            continue
        if _is_ai_task(t, library, has_ai) != include_ai:
            continue
        w = windows.get(t["phase"], {})
        parts = [f"{t['base_days']:g} base days", f"tier {t['phase_factor']:g}"]
        if t["scale_driver"] != "NONE":
            parts.append(f"{t['scale_driver'].lower()} ({t['driver_qty']:g}) {t['scale_factor']:g}" if isinstance(t["driver_qty"], (int, float))
                         else f"{t['scale_driver'].lower()} {t['scale_factor']:g}")
        if t["uplift"] != "NONE":
            parts.append(f"{'security' if t['uplift'] == 'SEC' else 'compliance'} {t['uplift_mult']:g}")
        parts.append(f"complexity {t['complexity_mult']:g}")
        groups[domain_of.get(t["phase"], domains_spec[-1])["key"]].append({
            "task_id": t["task_id"], "task": t["task"], "phase": t["phase"], "phase_name": t["phase_name"],
            "primary_role": t["primary_role"], "support_roles": t["support_roles"], "effort_days": t["effort_days"],
            "effort_hours": xround(t["effort_days"] * hpd, 0), "start_date": w.get("start_date"), "end_date": w.get("end_date"),
            "start_day": w.get("start_day", 0), "end_day": w.get("end_day", 0),
            "how": " x ".join(parts), "source": t["source"], "requirement_refs": t.get("requirement_refs", [])})
    direct = sum(t["effort_days"] for g in groups.values() for t in g)
    domains, role_days = [], defaultdict(float)
    for d in domains_spec:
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
            "loaded_days": xround(eff * load, 1), share_key: round(eff / direct, 4) if direct else 0,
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
                   "lead": (r in AI_ROLES) if include_ai else (r not in AI_ROLES)} for r, v in sorted(role_days.items(), key=lambda x: -x[1])],
        "milestones": [{"date": d["end_date"], "name": d["name"] + " complete", "outcome": d["outcome"]}
                       for d in sorted(domains, key=lambda d: d["end_day"])],
        "basis": basis,
    }


NON_AI_DOMAINS = [
    {"key": "discovery", "name": "Discovery, requirements and governance", "phases": ("P01", "P02"),
     "outcome": "Signed-off scope, business processes, acceptance criteria, and mobilisation baseline."},
    {"key": "architecture", "name": "Solution architecture and platform setup", "phases": ("P04", "P05"),
     "outcome": "Reference architecture, environments, networking, landing zone, and technical design decisions."},
    {"key": "data", "name": "Data engineering and integration pipelines", "phases": ("P03", "P06", "P07"),
     "outcome": "Source ingestion, data modelling, transformation pipelines, and quality checks."},
    {"key": "application", "name": "Application, API and integrations", "phases": ("P08", "P09", "P10"),
     "outcome": "Core services, APIs, UI/front-end, and integrations with enterprise systems."},
    {"key": "security", "name": "Security and compliance", "phases": ("P12",),
     "outcome": "Identity, access control, threat modelling, security testing, and compliance controls."},
    {"key": "quality", "name": "Testing, QA and observability", "phases": ("P11", "P14", "P15"),
     "outcome": "Functional, performance, and UAT sign-off plus logging, monitoring, and operational alerts."},
    {"key": "delivery", "name": "Deployment, documentation and enablement", "phases": ("P13", "P16", "P17"),
     "outcome": "Production release, CI/CD, runbooks, user guides, training, and handover."},
]


def ai_workstream(result: Dict[str, Any], model: Dict[str, Any]) -> Dict[str, Any]:
    """The AI part of an estimate: which tasks, how much effort, who, and when."""
    return _build_workstream(
        result, model, AI_DOMAINS, include_ai=True, share_key="share_of_ai",
        basis=("Tasks the task library marks as AI-only, plus tasks led by the AI engineer, MLOps or Responsible AI roles. "
               "Effort is the same task effort as the full estimate. Loaded effort adds this workstream's proportional share of "
               "project management and contingency. Dates come from the phase each task belongs to."),
    )


def non_ai_workstream(result: Dict[str, Any], model: Dict[str, Any]) -> Dict[str, Any]:
    """The Non-AI (software, data, integration, security, QA, platform) part of an estimate."""
    return _build_workstream(
        result, model, NON_AI_DOMAINS, include_ai=False, share_key="share_of_non_ai",
        basis=("All delivery tasks (P01–P17) outside the AI workstream: discovery, architecture, data pipelines, "
               "application/APIs/UI, integrations, security, QA, deployment, and documentation. "
               "AI workstream + Non-AI workstream = 100% of delivery effort."),
    )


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
    excluded_roles = [r for r in ((tailoring or {}).get("excluded_roles") or []) if r in model["roles"]]
    if len(excluded_roles) >= len(model["roles"]):
        raise ValueError("At least one role must remain included in the estimate")
    excluded_phases = [ph for ph in ((tailoring or {}).get("excluded_phases") or []) if ph in model["phases"]]
    if len(excluded_phases) >= len(model["phases"]):
        raise ValueError("At least one phase must remain included in the estimate")
    custom_role_codes = [r for r in ((tailoring or {}).get("custom_role_codes") or [])
                         if r in model["roles"] and r not in excluded_roles]
    tl = tailoring or {}
    from . import effective_config as _ec
    eff_cfg = tl.get("effective_config")
    if eff_cfg is None and (tl.get("capabilities") is not None or tl.get("mode") == _ec.MODE_PROJECT_ESTIMATION):
        eff_cfg = _ec.build_effective_config(
            profile=profile,
            scope={"capabilities": tl["capabilities"]} if tl.get("capabilities") is not None else None,
            owner_capability=tl.get("owner_capability") or "",
            excluded_roles=excluded_roles,
            excluded_phases=excluded_phases,
            role_capacities=tl.get("role_capacities"),
            mode=tl.get("mode") or _ec.MODE_PROJECT_ESTIMATION,
        )
        tailoring = dict(tl, effective_config=eff_cfg)
    approval_gates = tl.get("approval_gates")
    role_capacities = tl.get("role_capacities") or ((eff_cfg or {}).get("role_capacities") if isinstance(eff_cfg, dict) else None)
    tasks = build_tasks(model, profile, tailoring)
    summary = summarise_effort(model, tasks, excluded_roles=excluded_roles, excluded_phases=excluded_phases)
    cap_limit = 2.5 if (eff_cfg is not None and eff_cfg.get("mode") == _ec.MODE_PROJECT_ESTIMATION) else None
    schedule = build_schedule(
        model, profile, tasks, summary, extra_roles=custom_role_codes,
        approval_gates=approval_gates, role_capacities=role_capacities,
        enforce_role_cap=cap_limit,
    )
    role_days = defaultdict(float)
    for t in tasks:
        role_days[t["primary_role"]] += t["effort_days"]
    roles = [{"role": r, "title": model["roles"][r]["title"], "responsibilities": model["roles"][r]["responsibilities"],
              "days": xround(role_days.get(r, 0.0), 1)}
             for r in model["roles"] if role_days.get(r, 0) > 0 or r in custom_role_codes]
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
    if schedule["leave_and_buffer"] <= 0:
        warnings.append("The plan keeps no buffer for leave, sickness or delays: everyone is planned as available on every working day. "
                        "Set 'Leave and buffer (%)' in the delivery parameters.")
    if schedule["stretched"]:
        warnings.append("Schedule stretched beyond the reference duration: " + "; ".join(schedule["binding_constraints"]))
    result = {
        "engine_version": ENGINE_VERSION, "model_version": model.get("model_version"),
        "profile": profile, "summary": summary, "range": estimate_range(model, summary["total"], uncertainty),
        "tasks": tasks, "roles": roles,
        "included_roles": [r for r in model["roles"] if r not in excluded_roles],
        "excluded_roles": excluded_roles,
        "included_phases": [ph for ph in model["phases"] if ph not in excluded_phases],
        "excluded_phases": excluded_phases,
        "schedule": schedule, "cost": costing(model, tasks, summary, profile.get("geography")),
        "effort_hours": xround(summary["total"] * float(model["config"].get("hours_per_day", 8)), 0),
        "hours_per_day": float(model["config"].get("hours_per_day", 8)),
        "warnings": warnings, "task_count": sum(1 for t in tasks if not t["excluded"]),
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    result["ai_workstream"] = ai_workstream(result, model)
    result["non_ai_workstream"] = non_ai_workstream(result, model)
    from . import domain_model as _dm, validation as _val
    is_child = bool((eff_cfg or {}).get("parent_project_id")) or bool(tl.get("is_split_child"))
    uc_breakdown = _dm.decompose_use_cases(
        tl.get("requirements") or [], tasks, tl.get("scope_lists"), is_split_child=is_child
    )
    unres_bucket = next((b for b in uc_breakdown if b.get("use_case") == "UNRESOLVED_SCOPE"), None)
    unres_effort = round(float(unres_bucket.get("effort_days") or 0), 2) if unres_bucket else 0.0
    result["scope_summary"] = {
        "confirmed_effort": round(max(0.0, summary["delivery"] - unres_effort), 2),
        "unresolved_effort": unres_effort,
        "total_scenario_effort": summary["delivery"],
    }
    result["effective_config"] = eff_cfg
    result["use_case_breakdown"] = uc_breakdown
    result["approval_gates"] = approval_gates
    result["validation"] = _val.validate_estimate(
        result,
        classification=tl.get("classification"),
        capabilities=tl.get("capabilities"),
        effective_config=eff_cfg,
        security_audit=tl.get("security_audit"),
        unresolved_critical_questions=int(tl.get("unresolved_critical_questions") or 0),
        parameter_conflicts=tl.get("parameter_conflicts"),
        approval_gates=approval_gates,
        unverified_requirements=tl.get("unverified_requirements"),
        use_case_breakdown=uc_breakdown,
        assumed_parameters=tl.get("assumed_parameters"),
        owner_capability=tl.get("owner_capability"),
        requirements=tl.get("requirements"),
    )
    return result
