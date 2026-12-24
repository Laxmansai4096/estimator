"""Estimator API. Run with:  python run_estimator.py   (http://127.0.0.1:8100)

Every project route resolves a store.Scope through `project_scope`, which checks the bearer token and that the
project belongs to the client and the user may access it. Handlers that call the LLM are plain `def`, so
FastAPI runs them in a worker thread and the event loop never blocks.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import deck, documents, engine, exports, llm, model_store, scoping, solution, store
from . import requirements_engine as rq

log = logging.getLogger("estimator")
STATIC = Path(__file__).resolve().parent / "static"
ROLES = ("ARCHITECT", "ADMIN")

app = FastAPI(title="AI Delivery Estimator", version=engine.ENGINE_VERSION)
store.init()
llm.load_settings()


class _UserAISettings:
    """Each architect chooses their own AI provider. This puts the signed-in user's choice in force for the request;
    a user who has not chosen one uses the shared settings."""

    def __init__(self, app):
        self.inner = app

    async def __call__(self, scope, receive, send):
        token = None
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/"):
            auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
            user = store.user_for_token(auth.removeprefix("Bearer ").strip())
            if user:
                token = llm.use_settings(llm.settings_for(user["id"]))
        try:
            await self.inner(scope, receive, send)
        finally:
            if token is not None:
                llm.reset_settings(token)


app.add_middleware(_UserAISettings)


# --------------------------------------------------------------------------- errors
@app.exception_handler(store.AccessDenied)
def _denied(_, exc):
    return JSONResponse({"detail": str(exc)}, status_code=403)


@app.exception_handler(store.NotFound)
def _nf(_, exc):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(llm.LLMUnavailable)
def _llm(_, exc):
    return JSONResponse({"detail": str(exc), "llm_error": True}, status_code=503)


@app.exception_handler(ValueError)
def _bad(_, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# --------------------------------------------------------------------------- auth
def current_user(authorization: str = Header(default="")) -> Dict[str, Any]:
    token = authorization.removeprefix("Bearer ").strip()
    user = store.user_for_token(token)
    if not user:
        raise HTTPException(401, "Sign in required")
    user["token"] = token
    return user


def require(*roles):
    def dep(user=Depends(current_user)):
        if user["role"] not in roles:
            raise HTTPException(403, f"Requires role: {', '.join(roles)}")
        return user
    return dep


def project_scope(client_id: str, project_id: str, user=Depends(current_user)) -> store.Scope:
    return store.scope_for(user, client_id, project_id)


def editable_scope(s: store.Scope = Depends(project_scope), user=Depends(current_user)) -> store.Scope:
    return s


class LoginIn(BaseModel):
    username: str = Field(min_length=2, max_length=60)
    password: str = Field(default="", max_length=200)
    role: str = "ARCHITECT"
    display_name: str = Field(default="", max_length=80)


def _open_signin() -> bool:
    """Automated runs (tests, evaluation, sample builder) sign in by name and role. Never set this on a shared server."""
    return os.getenv("ESTIMATOR_OPEN_SIGNIN") == "1"


_failed: Dict[str, List[float]] = {}


def _throttle(name: str) -> None:
    recent = [t for t in _failed.get(name, []) if time.time() - t < 300]
    _failed[name] = recent
    if len(recent) >= 8:
        raise HTTPException(429, "Too many failed sign-in attempts. Wait five minutes and try again.")


def _user_out(u):
    return {k: u.get(k) for k in ("id", "username", "display_name", "role", "created_at", "has_password")}


@app.get("/api/auth/info")
def auth_info():
    return {"first_account": store.user_count() == 0}


@app.post("/api/login")
def login(body: LoginIn):
    if _open_signin():
        role = body.role.upper()
        if role not in ROLES:
            raise HTTPException(400, f"role must be one of {ROLES}")
        return store.login(body.username, role, body.display_name)
    name = body.username.strip().lower()
    _throttle(name)
    try:
        out = store.authenticate(name, body.password)
    except store.AuthError as e:
        _failed.setdefault(name, []).append(time.time())
        raise HTTPException(401, str(e))
    _failed.pop(name, None)
    return out


@app.post("/api/register")
def register(body: LoginIn):
    if len(body.password) < 8:
        raise HTTPException(400, "Choose a password of at least 8 characters.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._@-]{1,59}", body.username.strip()):
        raise HTTPException(400, "User name: 2 to 60 letters, digits, dot, dash, underscore or @, with no spaces.")
    try:
        return store.register(body.username, body.password, body.display_name)   # the first account becomes the administrator
    except store.AuthError as e:
        raise HTTPException(409, str(e))


class PasswordIn(BaseModel):
    current: str = Field(default="", max_length=200)
    new: str = Field(min_length=8, max_length=200)


@app.put("/api/me/password")
def change_password(body: PasswordIn, user=Depends(current_user)):
    if not store.check_password(user["id"], body.current):
        raise HTTPException(400, "Current password is not correct.")
    store.update_user(user["id"], password=body.new)
    return store.authenticate(user["username"], body.new)   # other sessions are signed out; this one gets a new token


class UserPatch(BaseModel):
    role: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=200)


@app.get("/api/admin/users")
def admin_users(user=Depends(require("ADMIN"))):
    return [_user_out(u) for u in store.list_users()]


@app.patch("/api/admin/users/{uid}")
def admin_user_update(uid: str, body: UserPatch, user=Depends(require("ADMIN"))):
    role = body.role.upper() if body.role else None
    if role and role not in ROLES:
        raise HTTPException(400, f"role must be one of {ROLES}")
    try:
        return _user_out(store.update_user(uid, role=role, password=body.password))
    except store.AuthError as e:
        raise HTTPException(409, str(e))


@app.post("/api/logout")
def logout(user=Depends(current_user)):
    store.logout(user["token"])
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return {"user": {k: user[k] for k in ("id", "username", "display_name", "role")}, "llm": llm.status(),
            "open_signin": _open_signin()}


# --------------------------------------------------------------------------- clients and projects
class ClientIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    industry: str = ""


class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)


@app.get("/api/clients")
def clients(user=Depends(current_user)):
    return store.list_clients(user)


@app.post("/api/clients")
def create_client(body: ClientIn, user=Depends(require("ARCHITECT", "ADMIN"))):
    return store.create_client(user, body.name, body.industry)


@app.delete("/api/clients/{client_id}")
def delete_client(client_id: str, user=Depends(require("ARCHITECT", "ADMIN"))):
    store.delete_client(user, client_id)
    return {"ok": True}


class MemberIn(BaseModel):
    username: str


@app.post("/api/clients/{client_id}/members")
def add_member(client_id: str, body: MemberIn, user=Depends(require("ARCHITECT", "ADMIN"))):
    store.add_member(user, client_id, body.username)
    return {"ok": True}


@app.get("/api/clients/{client_id}/members")
def members(client_id: str, user=Depends(current_user)):
    return store.list_members(user, client_id)


@app.get("/api/clients/{client_id}/projects")
def projects(client_id: str, user=Depends(current_user)):
    return store.list_projects(user, client_id)


@app.post("/api/clients/{client_id}/projects")
def create_project(client_id: str, body: ProjectIn, user=Depends(require("ARCHITECT", "ADMIN"))):
    s = store.create_project(user, client_id, body.name)
    return {"id": s.project_id, "client_id": s.client_id}


def _build_consolidated(user: Dict[str, Any], client_id: str, selected_ids: Optional[set] = None) -> Dict[str, Any]:
    """Consolidate estimates across a confirmed consolidation group with true task-level
    shared-effort deduplication (Phases 10 & 11)."""
    projects_list = store.list_projects(user, client_id)
    if not projects_list:
        cname = next((c["name"] for c in store.list_clients(user) if c["id"] == client_id), client_id)
        return {
            "client_id": client_id, "client_name": cname, "effort_only": _effort_only(),
            "total_usecases": 0, "selected_usecases": 0, "estimated_usecases": 0, "pending_usecases": 0, "total_tasks": 0,
            "summary": {"delivery": 0.0, "pm_tasks": 0.0, "pm_overhead": 0.0, "contingency": 0.0, "total": 0.0},
            "gross_summary": {"delivery": 0.0, "pm_tasks": 0.0, "pm_overhead": 0.0, "contingency": 0.0, "total": 0.0},
            "effort_hours": 0.0, "range": {"low": 0.0, "likely": 0.0, "high": 0.0},
            "cost": {"currency": "USD", "mixed_currencies": False, "delivery_cost": 0.0,
                     "pm_overhead_cost": 0.0, "contingency_cost": 0.0, "total_cost": 0.0},
            "schedule": {"start_date": None, "end_date": None, "average_fte": 0.0},
            "usecases": [], "roles": [], "phases": [], "shared_tasks": [], "deduplication_audit": [],
            "excluded_projects": [], "validation_issues": [],
        }

    # Determine dominant consolidation_group_id if split child projects exist (Phase 10)
    def _prof_val(prof_dict, key):
        v = (prof_dict or {}).get(key)
        return v.get("value") if isinstance(v, dict) else v

    full_projects = []
    group_counts: Dict[str, int] = {}
    for pinfo in projects_list:
        s = store.scope_for(user, client_id, pinfo["id"])
        pobj = store.get_project(s)
        gid = _prof_val(pobj.get("profile"), "_consolidation_group_id") or ""
        if gid:
            group_counts[gid] = group_counts.get(gid, 0) + 1
        full_projects.append((pinfo, s, pobj, gid))
    active_group_id = max(group_counts.items(), key=lambda x: x[1])[0] if group_counts else ""

    model = model_store.get_model()
    cfg = model["config"]
    cname = ""
    usecases = []
    excluded_projects = []
    validation_issues = []
    sum_del = sum_pm = sum_pmo = sum_cont = sum_tot = sum_hrs = 0.0
    sum_low = sum_likely = sum_high = 0.0
    sum_dcost = sum_pcost = sum_ccost = sum_tcost = 0.0
    currencies = set()
    total_tasks = 0
    starts, ends = [], []
    sum_avg_fte = 0.0
    est_count = 0
    sel_count = 0

    # Task-level deduplication state (Phase 11)
    uc_specific_tasks: List[Dict[str, Any]] = []
    shared_occurrences: Dict[str, List[Dict[str, Any]]] = {}
    shared_first: Dict[str, float] = {}
    shared_gross = 0.0
    selected_project_ids: set = set()
    selected_estimate_ids: Dict[str, str] = {}

    for pinfo, s, pobj, pgid in full_projects:
        if not cname:
            cname = store.client_name(s)
        if selected_ids is None:
            if active_group_id:
                is_selected = (pgid == active_group_id)
                if not is_selected:
                    excluded_projects.append({"project_id": pinfo["id"], "name": pinfo["name"],
                                              "reason": "Outside active consolidation_group_id"})
            else:
                is_selected = True
        else:
            is_selected = (pinfo["id"] in selected_ids)
            if not is_selected:
                excluded_projects.append({"project_id": pinfo["id"], "name": pinfo["name"],
                                          "reason": "Not in selected_ids"})
            elif active_group_id and pgid != active_group_id:
                validation_issues.append({
                    "source_estimate_id": "CONSOLIDATED", "use_case_id": pinfo["name"],
                    "issue_id": "VAL-CONSOLIDATION-001", "severity": "HIGH", "category": "Consolidation Isolation",
                    "description": f"Project '{pinfo['name']}' does not belong to consolidation group '{active_group_id}'.",
                    "affected": pinfo["name"],
                    "recommendation": "Exclude unrelated projects from the consolidated group.",
                    "resolution_status": "Open",
                })
        if is_selected:
            sel_count += 1
            selected_project_ids.add(pinfo["id"])
        ests = store.list_estimates(s)
        if not ests:
            usecases.append({
                "project_id": pinfo["id"], "name": pinfo["name"], "status": "not_estimated",
                "selected": is_selected, "estimated": False, "version": None, "tier": None, "domain": None,
                "consolidation_group_id": pgid,
                "task_count": 0, "summary": None, "effort_hours": 0.0,
                "start_date": None, "end_date": None, "resolved_weeks": 0.0, "average_fte": 0.0,
                "cost": None, "excluded_roles": _excluded_roles(s), "excluded_phases": _excluded_phases(s),
                "custom_roles": [r["code"] for r in _custom_roles(s)],
            })
            continue
        est = store.get_estimate(s, ests[0]["id"])
        r = est["result"]
        sm = r["summary"]
        sch = r["schedule"]
        co = r["cost"]
        rg = r["range"]
        if is_selected:
            est_count += 1
            sum_del += sm["delivery"]
            sum_pm += sm["pm_tasks"]
            sum_pmo += sm["pm_overhead"]
            sum_cont += sm["contingency"]
            sum_tot += sm["total"]
            sum_hrs += float(r.get("effort_hours") or 0)
            sum_low += rg["low"]
            sum_likely += rg["likely"]
            sum_high += rg["high"]
            sum_dcost += co["delivery_cost"]
            sum_pcost += co["pm_overhead_cost"]
            sum_ccost += co["contingency_cost"]
            sum_tcost += co["total_cost"]
            currencies.add(co["currency"])
            total_tasks += int(r.get("task_count") or 0)
            if sch.get("start_date"):
                starts.append(sch["start_date"])
            if sch.get("end_date"):
                ends.append(sch["end_date"])
            sum_avg_fte += float(sch.get("average_fte") or 0)

            for t in r.get("tasks", []):
                if t.get("excluded") or float(t.get("effort_days") or 0) <= 0:
                    continue
                tid = str(t.get("task_id") or "")
                eff = float(t["effort_days"])
                item = dict(t, _project_name=pinfo["name"])
                if t.get("task_scope") == "PROJECT_SHARED":
                    skey = t.get("shared_task_key") or f"SHARED:{tid}"
                    shared_occurrences.setdefault(skey, []).append(item)
                    shared_gross += eff
                    if tid not in shared_first or eff > shared_first[tid]:
                        shared_first[tid] = eff
                else:
                    uc_specific_tasks.append(item)

        usecases.append({
            "project_id": pinfo["id"], "name": pinfo["name"], "status": est["status"],
            "selected": is_selected, "estimated": True, "version": est["version"], "estimate_id": est["id"],
            "tier": r["profile"].get("tier"), "domain": r["profile"].get("domain"),
            "consolidation_group_id": pgid,
            "task_count": int(r.get("task_count") or 0), "summary": sm,
            "effort_hours": float(r.get("effort_hours") or 0),
            "start_date": sch.get("start_date"), "end_date": sch.get("end_date"),
            "resolved_weeks": sch.get("resolved_weeks"), "average_fte": sch.get("average_fte"),
            "cost": {"currency": co["currency"], "total_cost": co["total_cost"]},
            "excluded_roles": r.get("excluded_roles") or [],
            "excluded_phases": r.get("excluded_phases") or [],
            "custom_roles": [x["code"] for x in _custom_roles(s)],
        })

    from . import domain_model
    client_meta = store.get_client_meta(client_id)
    reuse_overrides = client_meta.get("reuse_overrides") or {}
    role_capacities = client_meta.get("role_capacities") or {}

    # Deliverable-based shared-effort deduplication (Phases 13-17)
    retained_shared_tasks: List[Dict[str, Any]] = []
    deduplication_audit: List[Dict[str, Any]] = []
    shared_deliverables_out: List[Dict[str, Any]] = []
    retained_uc_tasks_from_shared: List[Dict[str, Any]] = []
    uc_names_sel = [u["name"] for u in usecases if u.get("selected") and u.get("estimated")]

    # Group candidate shared tasks by (task_id, implementation_context) so different contexts are never conflated
    for skey, occs in sorted(shared_occurrences.items()):
        rep = max(occs, key=lambda x: float(x.get("effort_days") or 0))
        tid = str(rep.get("task_id") or "")
        gross_eff = round(sum(float(x.get("effort_days") or 0) for x in occs), 2)
        d_info = domain_model.classify_shared_deliverable(tid, rep.get("task") or "", occs, manual_reuse=reuse_overrides)
        ret_eff = d_info["retained_effort"]
        rem_eff = d_info["removed_effort"]
        # Per-use-case retained effort breakdown
        per_uc = {uname: 0.0 for uname in uc_names_sel[:3]}
        if d_info["reuse_status"] in ("NOT_SHARED", "UNRESOLVED"):
            for x in occs:
                pn = x.get("_project_name") or ""
                if pn in per_uc:
                    per_uc[pn] = round(per_uc[pn] + float(x.get("effort_days") or 0), 2)
            for x in occs:
                retained_uc_tasks_from_shared.append(dict(x))
        elif d_info["reuse_status"] == "PARTIALLY_SHARED":
            # Retain shared foundation once + proportional UC-specific portion
            retained_shared_tasks.append(dict(rep, effort_days=d_info["shared_foundation_effort"],
                                              deliverable_id=d_info["deliverable_id"], reuse_status="PARTIALLY_SHARED"))
            if d_info["use_case_specific_effort"] > 0 and occs:
                each_uc = round(d_info["use_case_specific_effort"] / len(occs), 2)
                for x in occs:
                    retained_uc_tasks_from_shared.append(dict(x, effort_days=each_uc, task_scope="USE_CASE_SPECIFIC"))
                    pn = x.get("_project_name") or ""
                    if pn in per_uc:
                        per_uc[pn] = round(per_uc[pn] + each_uc, 2)
        else:  # FULLY_SHARED
            retained_shared_tasks.append(dict(rep, effort_days=d_info["shared_foundation_effort"],
                                              deliverable_id=d_info["deliverable_id"], reuse_status="FULLY_SHARED"))
        uc_vals = list(per_uc.values())
        shared_deliverables_out.append(d_info)
        deduplication_audit.append({
            "task_id": tid,
            "task": rep.get("task"),
            "deliverable_id": d_info["deliverable_id"],
            "shared_task_key": skey,
            "reuse_classification": d_info["reuse_status"],
            "applicable_use_cases": ", ".join(d_info["applicable_use_case_ids"]),
            "standalone_occurrences": len(occs),
            "gross_effort": gross_eff,
            "shared_foundation_effort": d_info["shared_foundation_effort"],
            "uc1_retained": uc_vals[0] if len(uc_vals) > 0 else 0.0,
            "uc2_retained": uc_vals[1] if len(uc_vals) > 1 else 0.0,
            "uc3_retained": uc_vals[2] if len(uc_vals) > 2 else 0.0,
            "cross_use_case_effort": 0.0,
            "retained_effort": ret_eff,
            "removed_effort": rem_eff,
            "evidence": d_info["reuse_evidence"],
            "reason": f"{d_info['reuse_status']}: {d_info['reuse_evidence']}",
            "approval_status": d_info["approval_status"],
        })

    retained_all = uc_specific_tasks + retained_shared_tasks + retained_uc_tasks_from_shared
    if retained_all:
        dedup_del = engine.xround(sum(float(t["effort_days"]) for t in retained_all if t.get("phase") != "P18"), 1)
        dedup_pm = engine.xround(sum(float(t["effort_days"]) for t in retained_all if t.get("phase") == "P18"), 1)
        dedup_pmo = engine.xround(dedup_del * cfg["pm_overhead"], 1)
        dedup_cont = engine.xround((dedup_del + dedup_pm + dedup_pmo) * cfg["contingency"], 1)
        dedup_tot = engine.xround(dedup_del + dedup_pm + dedup_pmo + dedup_cont, 1)
        hpd = float(cfg.get("hours_per_day", 9))
        dedup_hrs = engine.xround(dedup_tot * hpd, 0)
    else:
        dedup_del = engine.xround(sum_del, 1)
        dedup_pm = engine.xround(sum_pm, 1)
        dedup_pmo = engine.xround(sum_pmo, 1)
        dedup_cont = engine.xround(sum_cont, 1)
        dedup_tot = engine.xround(sum_tot, 1)
        dedup_hrs = engine.xround(sum_hrs, 0)

    # Collect standalone phase windows, validation findings, requirements, excluded tasks & sizing
    phase_dates: Dict[str, Dict[str, Optional[str]]] = {}
    all_req_ownership: List[Dict[str, Any]] = []
    all_excluded_tasks: List[Dict[str, Any]] = []
    all_sizing_assumptions: List[Dict[str, Any]] = []
    standalone_critical_count = 0
    seen_val_keys = set()
    for pinfo, s, pobj, pgid in full_projects:
        if pinfo["id"] not in selected_project_ids:
            continue
        ests = store.list_estimates(s)
        if not ests:
            continue
        est = store.get_estimate(s, ests[0]["id"])
        r = est["result"]
        for ph in (r.get("schedule") or {}).get("phases") or []:
            pc = ph["phase"]
            pd_entry = phase_dates.setdefault(pc, {"start": ph.get("start_date"), "end": ph.get("end_date")})
            if ph.get("start_date") and (not pd_entry["start"] or ph["start_date"] < pd_entry["start"]):
                pd_entry["start"] = ph["start_date"]
            if ph.get("end_date") and (not pd_entry["end"] or ph["end_date"] > pd_entry["end"]):
                pd_entry["end"] = ph["end_date"]
        # Propagate standalone validation findings (Defect M / Phase 19)
        sval = r.get("validation") or {}
        for iss in sval.get("issues") or []:
            if iss.get("severity") == "CRITICAL":
                standalone_critical_count += 1
            vkey = (pinfo["id"], iss.get("issue_id"), iss.get("affected"))
            if vkey not in seen_val_keys:
                seen_val_keys.add(vkey)
                validation_issues.append({
                    "source_estimate_id": est["id"],
                    "use_case_id": pinfo["name"],
                    "issue_id": iss.get("issue_id"),
                    "severity": iss.get("severity"),
                    "category": iss.get("category"),
                    "description": iss.get("description"),
                    "affected": iss.get("affected"),
                    "recommendation": iss.get("recommendation"),
                    "resolution_status": "Open",
                })
        for t in r.get("tasks") or []:
            if t.get("excluded"):
                all_excluded_tasks.append({
                    "use_case": pinfo["name"], "task_id": t.get("task_id"), "task": t.get("task"),
                    "phase": t.get("phase"), "reason": t.get("exclusion_reason"), "excluded_by": t.get("excluded_by"),
                })
        for req_item in store.list_requirements(s):
            if req_item.get("kind") != "profile":
                all_req_ownership.append({
                    "use_case": pinfo["name"], "requirement_id": req_item.get("ref"),
                    "title": req_item.get("title"), "category": req_item.get("category"),
                    "priority": req_item.get("priority"), "source_verified": bool(req_item.get("source_verified", 1)),
                })
        for ap in r.get("assumed_parameters") or []:
            all_sizing_assumptions.append({
                "use_case": pinfo["name"], "parameter": ap.get("label") or ap.get("field"),
                "value": ap.get("value"), "status": "ASSUMED",
            })

    # Additional consolidated validation rules (VAL-CONSOLIDATION-005..013)
    unresolved_reuse_n = sum(1 for d in shared_deliverables_out if d["reuse_status"] == "UNRESOLVED")
    if unresolved_reuse_n > 0:
        validation_issues.append({
            "source_estimate_id": "CONSOLIDATED", "use_case_id": "ALL",
            "issue_id": "VAL-CONSOLIDATION-013", "severity": "HIGH",
            "category": "Shared Effort Allocation",
            "description": f"{unresolved_reuse_n} candidate shared deliverable(s) have UNRESOLVED reuse status; conservative gross effort retained.",
            "affected": ", ".join(d["deliverable_id"] for d in shared_deliverables_out if d["reuse_status"] == "UNRESOLVED"),
            "recommendation": "Review Shared Tasks and confirm Fully Shared / Partially Shared / Not Shared.",
            "resolution_status": "Open",
        })
    if any(da["removed_effort"] < 0 or abs(da["gross_effort"] - (da["retained_effort"] + da["removed_effort"])) > 0.05 for da in deduplication_audit):
        validation_issues.append({
            "source_estimate_id": "CONSOLIDATED", "use_case_id": "ALL",
            "issue_id": "VAL-CONSOLIDATION-005", "severity": "CRITICAL",
            "category": "Reconciliation",
            "description": "Deduplication audit gross != retained + removed.",
            "affected": "Deduplication Audit",
            "recommendation": "Recalculate consolidated estimate.",
            "resolution_status": "Open",
        })

    # Consolidated role & phase loading from deduplicated tasks
    role_map: Dict[str, Dict[str, Any]] = {}
    phase_map: Dict[str, Dict[str, Any]] = {}
    rates = model["rate_card"]["day_rates"]
    for t in retained_all:
        rc_code = t.get("primary_role") or "SWE"
        eff = float(t.get("effort_days") or 0)
        re_entry = role_map.setdefault(rc_code, {
            "role": rc_code, "title": model["roles"].get(rc_code, {}).get("title", rc_code),
            "days": 0.0, "shared_days": 0.0, "uc_days": 0.0, "cost": 0.0, "usecases": [],
        })
        re_entry["days"] += eff
        if t.get("task_scope") == "PROJECT_SHARED":
            re_entry["shared_days"] += eff
        else:
            re_entry["uc_days"] += eff
        re_entry["cost"] += eff * float(rates.get(rc_code, 0.0))
        pname = t.get("_project_name")
        if pname and pname not in re_entry["usecases"]:
            re_entry["usecases"].append(pname)
        pc = t.get("phase") or "P01"
        p_win = phase_dates.get(pc) or {}
        pe = phase_map.setdefault(pc, {
            "phase": pc, "name": t.get("phase_name") or model["phases"].get(pc, {}).get("name", pc),
            "effort_days": 0.0,
            "start_date": p_win.get("start") or (min(starts) if starts else None),
            "end_date": p_win.get("end") or (max(ends) if ends else None),
        })
        pe["effort_days"] += eff

    # Consolidated role capacity & FTE feasibility (Phase 22)
    import datetime as dt
    span_weeks = 6.0
    if starts and ends:
        try:
            d0 = dt.date.fromisoformat(min(starts)[:10])
            d1 = dt.date.fromisoformat(max(ends)[:10])
            span_weeks = max(1.0, round(((d1 - d0).days + 1) / 7.0, 1))
        except ValueError:
            span_weeks = 6.0
    working_days_span = max(5.0, span_weeks * 5.0)
    cons_resource_loading = []
    for code, rv in sorted(role_map.items(), key=lambda x: -x[1]["days"]):
        req_fte = round(rv["days"] / working_days_span, 2)
        avail_fte = float(role_capacities[code]) if code in role_capacities and role_capacities[code] not in (None, "") else None
        gap = round(max(0.0, req_fte - avail_fte), 2) if avail_fte is not None else None
        r_stat = "UNVERIFIED" if avail_fte is None else ("CAPACITY_GAP" if gap > 1e-9 else "FEASIBLE")
        cons_resource_loading.append({
            "role": code, "title": rv["title"],
            "retained_days": engine.xround(rv["days"], 1),
            "shared_days": engine.xround(rv["shared_days"], 1),
            "uc_specific_days": engine.xround(rv["uc_days"], 1),
            "required_fte": req_fte, "available_fte": avail_fte,
            "allocated_fte": round(min(req_fte, avail_fte), 2) if avail_fte is not None else req_fte,
            "capacity_gap": gap, "status": r_stat,
        })

    # Recalculated consolidated cost from deduplicated roles + PM overhead + contingency
    cons_del_cost = engine.xround(sum(v["cost"] for v in role_map.values()), 2)
    cons_pmo_cost = engine.xround(dedup_pmo * float(rates.get("PM", 0.0)), 2)
    cons_cont_cost = engine.xround((cons_del_cost + cons_pmo_cost) * cfg["contingency"], 2)
    cons_tot_cost = engine.xround(cons_del_cost + cons_pmo_cost + cons_cont_cost, 2)
    pm_task_days = engine.xround((role_map.get("PM") or {}).get("days", 0.0), 1)
    pm_reconciliation = {
        "pm_task_effort": dedup_pm,
        "pm_role_direct_days": pm_task_days,
        "pm_overhead_effort": dedup_pmo,
        "pm_total_effort": engine.xround(dedup_pm + dedup_pmo, 1),
        "delivery_roles_total": engine.xround(sum(v["days"] for v in role_map.values()), 1),
        "pre_contingency_base": engine.xround(dedup_del + dedup_pm + dedup_pmo, 1),
        "contingency": dedup_cont,
        "consolidated_total": dedup_tot,
    }

    crit_n = sum(1 for i in validation_issues if i.get("severity") == "CRITICAL")
    high_n = sum(1 for i in validation_issues if i.get("severity") == "HIGH")
    cons_val_status = "BLOCKED" if crit_n > 0 else ("PROVISIONAL" if high_n > 0 else "VALIDATED")
    cons_can_approve = (crit_n == 0 and standalone_critical_count == 0)

    roles_out = sorted(
        [{"role": v["role"], "title": v["title"], "days": engine.xround(v["days"], 1),
          "shared_days": engine.xround(v["shared_days"], 1), "uc_days": engine.xround(v["uc_days"], 1),
          "cost": engine.xround(v["cost"], 2), "usecases": v["usecases"]}
         for v in role_map.values()],
        key=lambda x: (-x["days"], x["role"]),
    )
    phases_out = sorted(
        [{"phase": v["phase"], "name": v["name"], "effort_days": engine.xround(v["effort_days"], 1),
          "start_date": v["start_date"], "end_date": v["end_date"]}
         for v in phase_map.values()],
        key=lambda x: x["phase"],
    )
    primary_currency = sorted(currencies)[0] if currencies else "USD"
    retained_shared_sum = engine.xround(sum(d["retained_effort"] for d in shared_deliverables_out), 1)
    gross_shared_sum = engine.xround(sum(da["gross_effort"] for da in deduplication_audit), 1)
    removed_sum = engine.xround(sum(da["removed_effort"] for da in deduplication_audit), 1)

    return {
        "client_id": client_id, "client_name": cname, "effort_only": _effort_only(),
        "model_version": model.get("model_version"), "engine_version": engine.ENGINE_VERSION,
        "consolidation_group_id": active_group_id,
        "total_usecases": len(projects_list), "selected_usecases": sel_count,
        "estimated_usecases": est_count, "pending_usecases": sel_count - est_count,
        "total_tasks": len(retained_all),
        "summary": {
            "delivery": dedup_del, "pm_tasks": dedup_pm,
            "pm_overhead": dedup_pmo, "contingency": dedup_cont,
            "total": dedup_tot,
        },
        "gross_summary": {
            "delivery": engine.xround(sum_del, 1), "pm_tasks": engine.xround(sum_pm, 1),
            "pm_overhead": engine.xround(sum_pmo, 1), "contingency": engine.xround(sum_cont, 1),
            "total": engine.xround(sum_tot, 1),
        },
        "effort_hours": dedup_hrs,
        "range": {"low": engine.xround(sum_low, 1), "likely": dedup_tot, "high": engine.xround(sum_high, 1)},
        "cost": {
            "currency": primary_currency, "mixed_currencies": len(currencies) > 1,
            "delivery_cost": cons_del_cost, "pm_overhead_cost": cons_pmo_cost,
            "contingency_cost": cons_cont_cost, "total_cost": cons_tot_cost,
        },
        "schedule": {
            "start_date": min(starts) if starts else None,
            "end_date": max(ends) if ends else None,
            "average_fte": round(sum(x["required_fte"] for x in cons_resource_loading), 2) if cons_resource_loading else 0.0,
        },
        "validation_status": cons_val_status,
        "can_approve": cons_can_approve,
        "pm_reconciliation": pm_reconciliation,
        "selected_project_ids": sorted(selected_project_ids),
        "usecases": usecases, "roles": roles_out, "phases": phases_out,
        "resource_loading": cons_resource_loading,
        "shared_tasks": [
            {"task_id": t.get("task_id"), "task": t.get("task"), "phase": t.get("phase"),
             "primary_role": t.get("primary_role"), "effort_days": t.get("effort_days"),
             "deliverable_id": t.get("deliverable_id") or "", "reuse_status": t.get("reuse_status") or "",
             "shared_task_key": t.get("shared_task_key")}
            for t in retained_shared_tasks
        ],
        "shared_deliverables": shared_deliverables_out,
        "deduplication_audit": deduplication_audit,
        "excluded_projects": excluded_projects,
        "validation_issues": validation_issues,
        "requirement_ownership": all_req_ownership,
        "excluded_tasks": all_excluded_tasks,
        "sizing_assumptions": all_sizing_assumptions,
        "retained_tasks": [
            {"task_id": t.get("task_id"), "task": t.get("task"), "phase": t.get("phase"),
             "use_case": t.get("_project_name"), "primary_role": t.get("primary_role"),
             "effort_days": t.get("effort_days"), "task_scope": t.get("task_scope"),
             "requirement_refs": t.get("requirement_refs") or []}
            for t in retained_all
        ],
        "shared_dedup": {
            "shared_task_count": len(shared_deliverables_out),
            "shared_effort_once": retained_shared_sum,
            "shared_effort_gross": gross_shared_sum,
            "duplicated_shared_removed": removed_sum,
            "deduplicated_total": dedup_tot,
        },
    }


class ReuseOverridesIn(BaseModel):
    reuse_overrides: Optional[Dict[str, Any]] = None
    role_capacities: Optional[Dict[str, float]] = None


@app.put("/api/clients/{client_id}/reuse-overrides")
def set_client_reuse_overrides(client_id: str, body: ReuseOverridesIn, user=Depends(current_user)):
    store.get_client(user, client_id)
    cur = store.get_client_meta(client_id)
    if body.reuse_overrides is not None:
        cur["reuse_overrides"] = body.reuse_overrides
    if body.role_capacities is not None:
        cur["role_capacities"] = body.role_capacities
    store.set_client_meta(client_id, cur)
    return cur


def _parse_selected_ids(projects: Optional[str]) -> Optional[set]:
    if projects is None:
        return None
    parts = {x.strip() for x in projects.split(",") if x.strip()}
    return parts


@app.get("/api/clients/{client_id}/consolidated")
def client_consolidated(client_id: str, projects: Optional[str] = None, user=Depends(current_user)):
    return _build_consolidated(user, client_id, _parse_selected_ids(projects))


@app.get("/api/clients/{client_id}/consolidated.xlsx")
def client_consolidated_xlsx(client_id: str, projects: Optional[str] = None, user=Depends(current_user)):
    import io
    import openpyxl
    data = _build_consolidated(user, client_id, _parse_selected_ids(projects))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Client", data["client_name"]])
    ws.append(["Model / Engine version", f"{data.get('model_version')} / {data.get('engine_version')}"])
    ws.append(["Consolidation group", data.get("consolidation_group_id") or "-"])
    ws.append(["Validation status", data.get("validation_status")])
    ws.append(["Use cases selected", f"{data['selected_usecases']} of {data['total_usecases']}"])
    ws.append(["Use cases estimated", f"{data['estimated_usecases']} of {data['selected_usecases']}"])
    ws.append(["Combined span", f"{data['schedule']['start_date'] or '-'} to {data['schedule']['end_date'] or '-'}"])
    ws.append(["Total retained tasks", data["total_tasks"]])
    ws.append([])
    ws.append(["Line", "Consolidated PD", "Gross Standalone PD"])
    for k, lbl in (("delivery", "Delivery tasks"), ("pm_tasks", "PM tasks"), ("pm_overhead", "PM overhead"), ("contingency", "Contingency"), ("total", "Total")):
        ws.append([lbl, data["summary"][k], data["gross_summary"][k]])
    ws.append(["Removed shared effort (PD)", data["shared_dedup"]["duplicated_shared_removed"], ""])
    ws.append(["Total hours (at 9h/PD)", data["effort_hours"], ""])
    if not data["effort_only"]:
        ws.append([])
        ws.append(["Total cost", data["cost"]["total_cost"], data["cost"]["currency"]])

    w2 = wb.create_sheet("By Use Case")
    w2.append(["Selected", "Use case", "Status", "Version", "Tier", "Domain", "Tasks", "Delivery PD", "PM OH PD", "Contingency PD", "Total PD", "Hours", "Start", "End", "Avg FTE", "Cost", "Currency"])
    for u in data["usecases"]:
        sm = u["summary"] or {}
        co = u["cost"] or {}
        w2.append(["Yes" if u.get("selected", True) else "No", u["name"], u["status"], u["version"] or "", u["tier"] or "", u["domain"] or "", u["task_count"],
                   sm.get("delivery", 0), sm.get("pm_overhead", 0), sm.get("contingency", 0), sm.get("total", 0),
                   u["effort_hours"], u["start_date"] or "", u["end_date"] or "", u["average_fte"] or 0,
                   co.get("total_cost", 0), co.get("currency", "")])

    w3 = wb.create_sheet("By Role")
    w3.append(["Role Code", "Role Title", "Total Person-days", "Shared Days", "UC-Specific Days", "Cost", "Use cases"])
    for r in data["roles"]:
        w3.append([r["role"], r["title"], r["days"], r.get("shared_days", 0), r.get("uc_days", 0), r["cost"], ", ".join(r["usecases"])])
    pm_rec = data.get("pm_reconciliation") or {}
    w3.append(["PM-OH", "PM Overhead (12% of Delivery, not double-counted in tasks)", pm_rec.get("pm_overhead_effort", data["summary"]["pm_overhead"]), "", "", data["cost"]["pm_overhead_cost"], "Program-wide"])

    w4 = wb.create_sheet("By Phase")
    w4.append(["Phase", "Name", "Effort (PD)", "Earliest Start", "Latest End"])
    for ph in data["phases"]:
        w4.append([ph["phase"], ph["name"], ph["effort_days"], ph["start_date"] or "", ph["end_date"] or ""])

    w5 = wb.create_sheet("Shared Tasks")
    w5.append(["Deliverable ID", "Deliverable", "Reuse status", "Shared foundation (PD)", "UC-specific (PD)", "Retained (PD)", "Removed (PD)", "Approval status", "Evidence"])
    for sd in data.get("shared_deliverables") or []:
        w5.append([sd.get("deliverable_id"), sd.get("deliverable_name"), sd.get("reuse_status"),
                   sd.get("shared_foundation_effort"), sd.get("use_case_specific_effort"),
                   sd.get("retained_effort"), sd.get("removed_effort"), sd.get("approval_status"), sd.get("reuse_evidence")])

    w6 = wb.create_sheet("Deduplication Audit")
    w6.append(["Task ID", "Task name", "Deliverable ID", "Reuse classification", "Applicable use cases",
               "Standalone occurrences", "Gross effort", "Shared foundation effort",
               "UC-001 retained effort", "UC-002 retained effort", "UC-003 retained effort",
               "Cross-use-case effort", "Total retained effort", "Removed effort",
               "Evidence", "Decision reason", "Approval status"])
    for da in data.get("deduplication_audit") or []:
        w6.append([da.get("task_id"), da.get("task"), da.get("deliverable_id"), da.get("reuse_classification"),
                   da.get("applicable_use_cases"), da.get("standalone_occurrences"), da.get("gross_effort"),
                   da.get("shared_foundation_effort"), da.get("uc1_retained"), da.get("uc2_retained"),
                   da.get("uc3_retained"), da.get("cross_use_case_effort"), da.get("retained_effort"),
                   da.get("removed_effort"), da.get("evidence"), da.get("reason"), da.get("approval_status")])

    w7 = wb.create_sheet("Validation")
    w7.append(["Source estimate ID", "Use-case ID", "Issue ID", "Severity", "Category", "Description", "Affected entity", "Recommendation", "Resolution status"])
    for iss in data.get("validation_issues") or []:
        w7.append([iss.get("source_estimate_id"), iss.get("use_case_id"), iss.get("issue_id"), iss.get("severity"),
                   iss.get("category"), iss.get("description"), iss.get("affected"), iss.get("recommendation"), iss.get("resolution_status", "Open")])
    for ex in data.get("excluded_projects") or []:
        w7.append(["CONSOLIDATED", ex.get("name"), "EXCLUDED-PROJ", "INFO", "Consolidation Isolation", ex.get("reason"), ex.get("name"), "Excluded by consolidation_group_id", "Resolved"])

    w8 = wb.create_sheet("Requirement Ownership")
    w8.append(["Use case", "Requirement ID", "Title", "Category", "Priority", "Source verified"])
    for ro in data.get("requirement_ownership") or []:
        w8.append([ro.get("use_case"), ro.get("requirement_id"), ro.get("title"), ro.get("category"), ro.get("priority"), "Yes" if ro.get("source_verified") else "No"])

    w9 = wb.create_sheet("Task Traceability")
    w9.append(["Task ID", "Task", "Phase", "Use case", "Role", "Effort (PD)", "Scope", "Requirement refs"])
    for rt in data.get("retained_tasks") or []:
        w9.append([rt.get("task_id"), rt.get("task"), rt.get("phase"), rt.get("use_case"), rt.get("primary_role"),
                   rt.get("effort_days"), rt.get("task_scope"), ", ".join(rt.get("requirement_refs") or [])])

    w10 = wb.create_sheet("Resource Loading")
    w10.append(["Role", "Title", "Retained days", "Shared days", "UC-specific days", "Required FTE", "Available FTE", "Allocated FTE", "Capacity gap", "Status"])
    for rl in data.get("resource_loading") or []:
        w10.append([rl.get("role"), rl.get("title"), rl.get("retained_days"), rl.get("shared_days"), rl.get("uc_specific_days"),
                    rl.get("required_fte"), rl.get("available_fte") if rl.get("available_fte") is not None else "Unknown",
                    rl.get("allocated_fte"), rl.get("capacity_gap") if rl.get("capacity_gap") is not None else "Unknown", rl.get("status")])

    w11 = wb.create_sheet("Schedule")
    w11.append(["Phase", "Name", "Start", "End", "Effort (PD)"])
    for ph in data["phases"]:
        w11.append([ph["phase"], ph["name"], ph["start_date"] or "", ph["end_date"] or "", ph["effort_days"]])

    w12 = wb.create_sheet("Sizing Assumptions")
    w12.append(["Use case", "Parameter", "Value", "Status"])
    for sa in data.get("sizing_assumptions") or []:
        w12.append([sa.get("use_case"), sa.get("parameter"), sa.get("value"), sa.get("status")])

    w13 = wb.create_sheet("Excluded Tasks")
    w13.append(["Use case", "Task ID", "Phase", "Task", "Reason", "Excluded by"])
    for et in data.get("excluded_tasks") or []:
        w13.append([et.get("use_case"), et.get("task_id"), et.get("phase"), et.get("task"), et.get("reason"), et.get("excluded_by")])

    w14 = wb.create_sheet("Unresolved Decisions")
    w14.append(["Type", "ID", "Description", "Status"])
    for sd in data.get("shared_deliverables") or []:
        if sd.get("reuse_status") == "UNRESOLVED":
            w14.append(["Shared Deliverable", sd.get("deliverable_id"), sd.get("deliverable_name"), "Unresolved"])

    w15 = wb.create_sheet("Reconciliation")
    w15.append(["Metric", "Value"])
    w15.append(["Retained Delivery (PD)", data["summary"]["delivery"]])
    w15.append(["Retained PM Tasks (PD)", data["summary"]["pm_tasks"]])
    w15.append(["Recalculated PM Overhead 12% (PD)", data["summary"]["pm_overhead"]])
    w15.append(["Recalculated Contingency 10% (PD)", data["summary"]["contingency"]])
    w15.append(["Consolidated Total (PD)", data["summary"]["total"]])
    w15.append(["Consolidated Hours (9h/PD)", data["effort_hours"]])
    w15.append(["Gross Standalone Total (PD)", data["gross_summary"]["total"]])
    w15.append(["Removed Shared Effort (PD)", data["shared_dedup"]["duplicated_shared_removed"]])

    buf = io.BytesIO()
    wb.save(buf)
    safe = "".join(ch for ch in data["client_name"] if ch.isalnum() or ch in " -_")[:60].strip() or "client"
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe} consolidated estimate.xlsx"'})


P = "/api/clients/{client_id}/projects/{project_id}"


@app.get(P)
def project_state(s: store.Scope = Depends(project_scope)):
    p = store.get_project(s)
    model = model_store.get_model()
    reqs = store.list_requirements(s)
    return {
        "project": {k: p[k] for k in ("id", "client_id", "name", "status", "intake_text", "created_at", "updated_at")},
        "client_name": store.client_name(s),
        "profile": p["profile"], "profile_fields": rq.PROFILE_FIELDS, "profile_options": rq.profile_options(model),
        "rubric": {k: {"label": v["label"], "weight": v["weight"]} for k, v in rq.RUBRIC.items()},
        "question_owners": store.QUESTION_OWNERS,
        "documents": [{"id": d["id"], "filename": d["filename"], "created_at": d["created_at"],
                       "chars": (d["meta"] or {}).get("chars"), "workbook_fields": len((d["meta"] or {}).get("profile", {}))}
                      for d in store.list_documents(s)],
        "requirements": reqs,
        "assumptions": store.list_assumptions(s),
        "client_questions": rq.ensure_question_priorities(s),
        "effort_only": _effort_only(model),
        "estimates": store.list_estimates(s),
        "tailoring": p["tailoring"] or {},
        "readiness": rq.readiness(s) if reqs else None,
        "suggested_drivers": rq.suggested_drivers(s) if reqs else None,
        "llm": llm.status(),
        "assumed_parameters": _assumed_parameters(s),
        "scope": scoping.public(_scope(s)),
        "roles": _roles_out(s, model),
        "excluded_roles": _excluded_roles(s, model),
        "phases": [{"code": k, "name": v["name"]} for k, v in model["phases"].items()],
        "excluded_phases": _excluded_phases(s, model),
        "scale_drivers": list(model["scale_drivers"].keys()),
        "extras": solution.extras(s),
        "output_folder": str(store.project_dir(s.client_id, s.project_id) / "output"),
    }


def _effort_only(model=None) -> bool:
    """Effort only, as in the reference workbook: no cost and no low-to-high range anywhere. An administrator can switch
    cost and range on under Default settings."""
    return not bool((model or model_store.get_model())["config"].get("show_cost_and_range", False))


def _assumed_parameters(s: store.Scope) -> List[Dict[str, Any]]:
    """Delivery parameters nobody has given yet, running on a typical value."""
    prof = store.get_project(s)["profile"] or {}
    return [{"field": f, "label": rq.PROFILE_FIELDS[f]["label"], "value": v.get("value"),
             "basis": v.get("evidence") if str(v.get("evidence") or "").startswith(("Counted", "From the kind")) else ""}
            for f, v in prof.items() if f in rq.PROFILE_FIELDS and (v or {}).get("source") == "derived"]


def _scope(s: store.Scope) -> Optional[Dict[str, Any]]:
    """The kind of solution worked out for this project, if any."""
    return ((store.get_project(s)["profile"] or {}).get("_scope") or {}).get("value")


def _custom_roles(s: store.Scope) -> List[Dict[str, Any]]:
    """Custom roles added for this project via the 'Other' option."""
    raw = ((store.get_project(s)["profile"] or {}).get("_custom_roles") or {}).get("value") or []
    return [r for r in raw if isinstance(r, dict) and r.get("code") and r.get("title")]


def _model_with_custom_roles(s: store.Scope, model=None) -> Dict[str, Any]:
    """Return a shallow copy of the model with this project's custom roles, their default tasks, and day rates merged in."""
    model = model or model_store.get_model()
    custom = _custom_roles(s)
    if not custom:
        return model
    roles = dict(model["roles"])
    tasks = list(model["tasks"])
    existing_tids = {t.get("task_id") for t in tasks}
    rc = dict(model["rate_card"])
    day_rates = dict(rc.get("day_rates") or {})
    nonzero_rates = [float(v) for v in day_rates.values() if v and float(v) > 0]
    fallback_rate = round(sum(nonzero_rates) / len(nonzero_rates), 2) if nonzero_rates else 0.0
    rate_cards = {k: {**v, "day_rates": dict(v.get("day_rates") or {})} for k, v in (model.get("rate_cards") or {}).items()}
    for r in custom:
        code = r["code"]
        if code not in roles:
            roles[code] = {"title": r["title"], "responsibilities": r.get("responsibilities", "")}
        # Inject a formula-driven task for this custom role so it gets real effort, FTE, schedule, and cost
        bd = float(r.get("base_days") or 0)
        phase = r.get("phase") if r.get("phase") in model["phases"] else "P10"
        tid = f"CR-{code}"
        if bd > 0 and tid not in existing_tids:
            sd = r.get("scale_driver") if r.get("scale_driver") in model["scale_drivers"] else "NONE"
            uplift = r.get("uplift") if r.get("uplift") in ("NONE", "SEC", "COMP") else "NONE"
            tasks.append({
                "task_id": tid,
                "phase": phase,
                "task": r.get("task") or f"{r['title']} delivery activities",
                "primary_role": code,
                "support_roles": [],
                "scale_driver": sd,
                "uplift": uplift,
                "applies_to": "BOTH",
                "base_days": bd,
                "rationale": f"Custom role baseline task for {r['title']}",
            })
            existing_tids.add(tid)
        # Apply custom day rate (or fallback to active card average)
        dr = r.get("day_rate")
        rate_val = float(dr) if dr not in (None, "") and float(dr) >= 0 else fallback_rate
        if code not in day_rates:
            day_rates[code] = rate_val
        for geo_card in rate_cards.values():
            if code not in geo_card["day_rates"]:
                geo_rates = [float(v) for v in geo_card["day_rates"].values() if v and float(v) > 0]
                geo_fallback = round(sum(geo_rates) / len(geo_rates), 2) if geo_rates else rate_val
                geo_card["day_rates"][code] = float(dr) if dr not in (None, "") and float(dr) >= 0 else geo_fallback
    rc["day_rates"] = day_rates
    return {**model, "roles": roles, "tasks": tasks, "rate_card": rc, "rate_cards": rate_cards}


def _roles_out(s: store.Scope, model=None) -> List[Dict[str, Any]]:
    model = model or model_store.get_model()
    out = [{"code": code, "title": info["title"], "responsibilities": info.get("responsibilities", ""), "custom": False}
           for code, info in model["roles"].items()]
    for r in _custom_roles(s):
        if r["code"] not in model["roles"]:
            out.append({
                "code": r["code"],
                "title": r["title"],
                "responsibilities": r.get("responsibilities", ""),
                "custom": True,
                "phase": r.get("phase") or "P10",
                "base_days": float(r.get("base_days") or 0),
                "scale_driver": r.get("scale_driver") or "NONE",
                "uplift": r.get("uplift") or "NONE",
                "day_rate": r.get("day_rate"),
            })
    return out


def _excluded_roles(s: store.Scope, model=None) -> List[str]:
    """Role codes explicitly excluded from this project's estimate."""
    eff = _model_with_custom_roles(s, model)
    raw = ((store.get_project(s)["profile"] or {}).get("_excluded_roles") or {}).get("value") or []
    return [r for r in raw if r in eff["roles"]]


class RolesIn(BaseModel):
    included: List[str]


class CustomRoleIn(BaseModel):
    title: str = Field(min_length=2, max_length=80)
    code: str = Field(default="", max_length=16)
    responsibilities: str = Field(default="", max_length=300)
    phase: str = Field(default="P10", max_length=10)
    base_days: float = Field(default=10.0, gt=0, le=200)
    scale_driver: str = Field(default="NONE", max_length=24)
    uplift: str = Field(default="NONE", max_length=10)
    day_rate: Optional[float] = Field(default=None, ge=0, le=100000)


def _make_role_code(title: str, preferred: str, existing: set) -> str:
    if preferred.strip():
        base = re.sub(r"[^A-Za-z0-9]", "", preferred).upper()[:12]
    else:
        words = [w for w in re.findall(r"[A-Za-z0-9]+", title) if w]
        base = ("".join(w[0] for w in words).upper() if len(words) >= 2 else (words[0][:4].upper() if words else "ROLE"))
    if not base:
        base = "ROLE"
    code, i = base, 2
    while code in existing:
        code = f"{base[:10]}{i}"
        i += 1
    return code


@app.post(P + "/roles/custom")
def add_custom_role(body: CustomRoleIn, s: store.Scope = Depends(editable_scope)):
    """Add a project-specific custom role (e.g. Salesforce Engineer, DevOps Engineer)."""
    model = model_store.get_model()
    custom = _custom_roles(s)
    title = body.title.strip()
    existing_titles = {v["title"].strip().lower() for v in model["roles"].values()} | {r["title"].strip().lower() for r in custom}
    if title.lower() in existing_titles:
        raise HTTPException(400, f"A role named '{title}' already exists.")
    existing_codes = set(model["roles"].keys()) | {r["code"] for r in custom}
    if body.code.strip():
        cand = re.sub(r"[^A-Za-z0-9]", "", body.code).upper()[:12]
        if cand in existing_codes:
            raise HTTPException(400, f"Role code '{cand}' is already in use.")
        code = cand
    else:
        code = _make_role_code(title, "", existing_codes)
    if body.phase not in model["phases"]:
        raise HTTPException(400, f"Unknown phase: {body.phase}")
    scale_driver = body.scale_driver if body.scale_driver in model["scale_drivers"] else "NONE"
    uplift = body.uplift if body.uplift in ("NONE", "SEC", "COMP") else "NONE"
    role = {
        "code": code,
        "title": title,
        "responsibilities": body.responsibilities.strip(),
        "phase": body.phase,
        "base_days": round(float(body.base_days), 2),
        "scale_driver": scale_driver,
        "uplift": uplift,
        "day_rate": round(float(body.day_rate), 2) if body.day_rate is not None else None,
    }
    custom.append(role)
    prof = store.get_project(s)["profile"] or {}
    prof["_custom_roles"] = {"value": custom, "source": "architect"}
    store.update_project(s, profile_json=prof)
    store.audit(s, "roles.custom_add", f"{code}: {title} ({role['phase']}, {role['base_days']}d, {scale_driver})")
    return {"role": {**role, "custom": True}, "roles": _roles_out(s, model), "excluded": _excluded_roles(s, model)}


@app.delete(P + "/roles/custom/{code}")
def delete_custom_role(code: str, s: store.Scope = Depends(editable_scope)):
    """Remove a project-specific custom role."""
    model = model_store.get_model()
    custom = _custom_roles(s)
    kept = [r for r in custom if r["code"] != code]
    if len(kept) == len(custom):
        raise HTTPException(404, f"Custom role '{code}' not found.")
    prof = store.get_project(s)["profile"] or {}
    prof["_custom_roles"] = {"value": kept, "source": "architect"}
    if "_excluded_roles" in prof:
        prof["_excluded_roles"] = {"value": [r for r in (prof["_excluded_roles"].get("value") or []) if r != code], "source": "architect"}
    store.update_project(s, profile_json=prof)
    store.audit(s, "roles.custom_remove", code)
    return {"roles": _roles_out(s, model), "excluded": _excluded_roles(s, model)}


def _excluded_phases(s: store.Scope, model=None) -> List[str]:
    """Phase codes explicitly excluded from this project's estimate."""
    model = model or model_store.get_model()
    raw = ((store.get_project(s)["profile"] or {}).get("_excluded_phases") or {}).get("value") or []
    return [ph for ph in raw if ph in model["phases"]]


class PhasesIn(BaseModel):
    included: List[str]


@app.put(P + "/phases")
def put_phases(body: PhasesIn, s: store.Scope = Depends(editable_scope)):
    """Choose which project phases are included in this project's estimate."""
    model = model_store.get_model()
    valid = set(model["phases"].keys())
    unknown = [ph for ph in body.included if ph not in valid]
    if unknown:
        raise HTTPException(400, f"Unknown phase(s): {', '.join(unknown)}")
    included_set = set(body.included)
    if not included_set:
        raise HTTPException(400, "Select at least one phase to include in the estimate.")
    excluded = [ph for ph in model["phases"] if ph not in included_set]
    prof = store.get_project(s)["profile"] or {}
    prof["_excluded_phases"] = {"value": excluded, "source": "architect"}
    store.update_project(s, profile_json=prof)
    store.audit(s, "phases.change", f"excluded: {', '.join(excluded) or 'none'}")
    return {"included": [ph for ph in model["phases"] if ph in included_set], "excluded": excluded}


@app.put(P + "/roles")
def put_roles(body: RolesIn, s: store.Scope = Depends(editable_scope)):
    """Choose which roles are included in this project's estimate."""
    model = _model_with_custom_roles(s)
    valid = set(model["roles"].keys())
    unknown = [r for r in body.included if r not in valid]
    if unknown:
        raise HTTPException(400, f"Unknown role(s): {', '.join(unknown)}")
    included_set = set(body.included)
    if not included_set:
        raise HTTPException(400, "Select at least one role to include in the estimate.")
    excluded = [r for r in model["roles"] if r not in included_set]
    prof = store.get_project(s)["profile"] or {}
    prof["_excluded_roles"] = {"value": excluded, "source": "architect"}
    store.update_project(s, profile_json=prof)
    store.audit(s, "roles.change", f"excluded: {', '.join(excluded) or 'none'}")
    return {"included": [r for r in model["roles"] if r in included_set], "excluded": excluded}


class ScopeIn(BaseModel):
    enabled: Optional[bool] = None
    capabilities: Optional[Dict[str, bool]] = None


@app.put(P + "/scope")
def put_scope(body: ScopeIn, s: store.Scope = Depends(editable_scope)):
    """The architect corrects what the solution needs, or switches the fitting of the task list on or off."""
    prof = store.get_project(s)["profile"] or {}
    scope = (prof.get("_scope") or {}).get("value") or rq.detect_scope(s)
    prof = store.get_project(s)["profile"] or {}
    if body.enabled is not None:
        scope["enabled"] = body.enabled
    for key, needed in (body.capabilities or {}).items():
        if key not in scoping.CAPABILITIES:
            raise HTTPException(400, f"Unknown capability {key}")
        cur = scope["capabilities"].get(key) or {}
        if bool(cur.get("needed")) != needed:
            scope["capabilities"][key] = {"needed": needed, "by": "architect", "quote": ""}
    prof["_scope"] = {"value": scope, "source": "architect"}
    store.update_project(s, profile_json=prof)
    store.audit(s, "scope.change", ", ".join(k for k, v in scope["capabilities"].items() if v.get("needed")))
    return scoping.public(scope)


@app.post(P + "/scope/detect")
def detect_scope(s: store.Scope = Depends(editable_scope)):
    """Work out the kind of solution again from the requirements."""
    return scoping.public(rq.detect_scope(s))


@app.delete(P)
def delete_project(s: store.Scope = Depends(editable_scope)):
    store.delete_project(s)
    return {"ok": True}


class IntakeIn(BaseModel):
    text: str = Field(max_length=400_000)


@app.put(P + "/intake")
def save_intake(body: IntakeIn, s: store.Scope = Depends(editable_scope)):
    store.update_project(s, intake_text=body.text)
    store.audit(s, "intake.save", f"{len(body.text)} chars")
    return {"ok": True}


@app.post(P + "/documents")
async def upload(file: UploadFile = File(...), s: store.Scope = Depends(editable_scope)):
    name = Path(file.filename or "upload").name
    ext = Path(name).suffix.lower()
    if ext not in documents.ALLOWED:
        raise HTTPException(400, f"Unsupported file type {ext}")
    doc_id = store.new_id()
    stem = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in Path(name).stem)[:80].strip() or "document"
    dest = s.folder("input") / f"{stem}_{doc_id[:6]}{ext}"
    size = 0
    with open(dest, "wb") as fh:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > documents.MAX_BYTES:
                fh.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, "File larger than 25 MB")
            fh.write(chunk)
    try:
        text, meta = documents.extract(dest, name)
    except documents.UnsupportedFile as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(exc))
    meta["bytes"] = size
    store._insert("documents", s, {"id": doc_id, "filename": name, "stored_path": str(dest), "text": text,
                                   "meta_json": meta, "created_at": store.now()})
    store.audit(s, "document.upload", name)
    return {"id": doc_id, "filename": name, "chars": meta["chars"], "workbook_fields": len(meta.get("profile", {}))}


@app.delete(P + "/documents/{doc_id}")
def delete_document(doc_id: str, s: store.Scope = Depends(editable_scope)):
    d = store._get("documents", s, doc_id)
    Path(d["stored_path"]).unlink(missing_ok=True)
    store._delete("documents", s, "id=?", (doc_id,))
    return {"ok": True}


# --------------------------------------------------------------------------- clarification
@app.post(P + "/analyze")
def analyze(s: store.Scope = Depends(editable_scope)):
    result = rq.analyze(s)
    return {"result": result, "next": rq.next_step(s)}


@app.post(P + "/clarify-auto")
def clarify_auto(s: store.Scope = Depends(editable_scope)):
    """One slice of the automatic pass: the AI checks requirements and files its questions as open questions.
    The browser calls this until `done` is true, then asks for the estimate."""
    return rq.auto_pass(s)


@app.post(P + "/next")
def next_step(s: store.Scope = Depends(editable_scope)):
    return rq.next_step(s)


class AnswerIn(BaseModel):
    mode: str = "answer"
    text: str = Field(default="", max_length=20_000)
    owner: str = ""


@app.post(P + "/requirements/{rid}/answer")
def answer(rid: str, body: AnswerIn, s: store.Scope = Depends(editable_scope)):
    return rq.answer(s, rid, body.mode, body.text, body.owner)


@app.post(P + "/requirements/{rid}/close")
def close(rid: str, s: store.Scope = Depends(editable_scope)):
    return rq.close_with_assumptions(s, rid)


@app.post(P + "/requirements/{rid}/reopen")
def reopen(rid: str, s: store.Scope = Depends(editable_scope)):
    rq.reopen(s, rid)
    return rq.next_step(s)


@app.get(P + "/requirements/{rid}/turns")
def turns(rid: str, s: store.Scope = Depends(project_scope)):
    return store.list_turns(s, rid)


class ReqIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=5000)
    category: str = "Functional"
    priority: str = "Must"


@app.post(P + "/requirements")
def add_req(body: ReqIn, s: store.Scope = Depends(editable_scope)):
    existing = store.list_requirements(s)
    n = max([int(r["ref"].split("-")[1]) for r in existing if r["ref"].startswith("REQ-")] + [0]) + 1
    rid = store.add_requirement(s, {"ref": f"REQ-{n:03d}", **body.model_dump()})
    store.audit(s, "requirement.add", body.title)
    return store.get_requirement(s, rid)


class ReqPatch(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    priority: Optional[str] = None
    keep: Optional[bool] = None  # the architect confirms a requirement the AI could not trace to the client material


@app.patch(P + "/requirements/{rid}")
def patch_req(rid: str, body: ReqPatch, s: store.Scope = Depends(editable_scope)):
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if fields.pop("keep", None):
        fields["source_verified"] = 1
        store.audit(s, "requirement.keep", store.get_requirement(s, rid)["ref"])
    if "priority" in fields and fields["priority"] not in ("Must", "Should", "Could", "Won't"):
        raise HTTPException(400, "priority must be Must, Should, Could or Won't")
    if "description" in fields or "title" in fields:
        fields.update(status="open", pending={})  # changed text must be re-assessed
    store.update_requirement(s, rid, **fields)
    return store.get_requirement(s, rid)


@app.delete(P + "/requirements/{rid}")
def delete_req(rid: str, s: store.Scope = Depends(editable_scope)):
    if store.get_requirement(s, rid)["kind"] == "profile":
        raise HTTPException(400, "The delivery-parameter item cannot be deleted")
    store.delete_requirement(s, rid)
    return {"ok": True}


# --------------------------------------------------------------------------- profile, assumptions, client questions
@app.patch(P + "/profile")
def patch_profile(body: Dict[str, Any], s: store.Scope = Depends(editable_scope)):
    for field, value in body.items():
        if field not in rq.PROFILE_FIELDS:
            raise HTTPException(400, f"Unknown field {field}")
        cur_entry = (store.get_project(s)["profile"] or {}).get(field) or {}
        prev_val = cur_entry.get("value") if isinstance(cur_entry, dict) else None
        hist = list(cur_entry.get("history") or []) if isinstance(cur_entry, dict) else []
        if value in (None, ""):
            prof = store.get_project(s)["profile"]
            prof.pop(field, None)
            store.update_project(s, profile_json=prof)
        elif not rq.set_profile_value(s, field, value, "architect", "Set by architect"):
            raise HTTPException(400, f"Invalid value for {rq.PROFILE_FIELDS[field]['label']}: {value}")
        else:
            prof = store.get_project(s)["profile"] or {}
            entry = prof.get(field)
            if isinstance(entry, dict):
                if prev_val not in (None, "") and str(prev_val) != str(entry.get("value")):
                    hist.append({"value": prev_val, "source": cur_entry.get("source", ""), "superseded_at": store.now()})
                    entry["previous_value"] = prev_val
                if hist:
                    entry["history"] = hist[-20:]
                entry["status"] = "Assumed"
                entry["source_label"] = "User Override"
                entry["confirmed"] = False
                store.update_project(s, profile_json=prof)
    reqs = [r for r in store.list_requirements(s) if r["kind"] == "profile"]
    if reqs:
        st = rq.profile_status(s)
        done = not st["missing"] and not st["unconfirmed"]
        store.update_requirement(s, reqs[0]["id"], confidence=st["confidence"], rubric={"_profile": st},
                                 **({"status": "clarified", "pending": {}} if done else {}))
    return {"profile": store.get_project(s)["profile"], "readiness": rq.readiness(s)}


class AssumptionIn(BaseModel):
    text: Optional[str] = None
    status: Optional[str] = None


@app.post(P + "/assumptions")
def add_assumption(body: AssumptionIn, s: store.Scope = Depends(editable_scope)):
    if not body.text:
        raise HTTPException(400, "text required")
    return {"id": store.add_assumption(s, body.text, "manual", status="accepted")}


@app.patch(P + "/assumptions/{aid}")
def patch_assumption(aid: str, body: AssumptionIn, s: store.Scope = Depends(editable_scope)):
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if fields.get("status") and fields["status"] not in ("proposed", "accepted", "rejected", "stated"):
        raise HTTPException(400, "bad status")
    store.update_assumption(s, aid, **fields)
    if fields.get("status") == "rejected":  # the gap it covered must be clarified again
        a = next(x for x in store.list_assumptions(s) if x["id"] == aid)
        if a["requirement_id"]:
            rq.reopen(s, a["requirement_id"])
    return {"ok": True}


class AssumptionChange(BaseModel):
    text: str = Field(min_length=2, max_length=4000)


@app.post(P + "/assumptions/{aid}/replace")
def replace_assumption(aid: str, body: AssumptionChange, s: store.Scope = Depends(editable_scope)):
    """The assumption is wrong and the architect says what is true. Treated as the answer to its question."""
    return rq.replace_assumption(s, aid, body.text)


@app.post(P + "/assumptions/{aid}/remove")
def remove_assumption(aid: str, s: store.Scope = Depends(editable_scope)):
    """The assumption is not valid: its question is open again."""
    return rq.remove_assumption(s, aid)


@app.post(P + "/assumptions/accept-all")
def accept_all(s: store.Scope = Depends(editable_scope)):
    """Go ahead on what is assumed: open questions take their stated assumption and typical parameter values are confirmed."""
    out = rq.assume_open_questions(s)
    prof = store.get_project(s)["profile"] or {}
    confirmed = 0
    for f, v in prof.items():
        if (v or {}).get("source") in ("derived", "ai") and rq.set_profile_value(s, f, v["value"], "architect", "Accepted by the architect"):
            confirmed += 1
    if confirmed:
        patch_profile({}, s)
    return {"assumed": out["assumed"], "confirmed_parameters": confirmed, "readiness": rq.readiness(s)}


@app.delete(P + "/assumptions/{aid}")
def delete_assumption(aid: str, s: store.Scope = Depends(editable_scope)):
    store.delete_assumption(s, aid)
    return {"ok": True}


class CQAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=20_000)


@app.post(P + "/client-questions/{qid}/answer")
def answer_cq(qid: str, body: CQAnswer, s: store.Scope = Depends(editable_scope)):
    with rq.project_lock(s):
        rq.answer_client_question(s, qid, body.answer, "typed")
    store.audit(s, "questions.answer", "1 answer typed")
    return {"ok": True, "readiness": rq.readiness(s)}


class CQPatch(BaseModel):
    owner: Optional[str] = None
    question: Optional[str] = Field(default=None, min_length=3, max_length=4000)


@app.patch(P + "/client-questions/{qid}")
def patch_cq(qid: str, body: CQPatch, s: store.Scope = Depends(editable_scope)):
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if "owner" in fields and fields["owner"] not in store.QUESTION_OWNERS:
        raise HTTPException(400, "Unknown owner")
    store.update_client_question(s, qid, **fields)
    return store.get_client_question(s, qid)


class MatchIn(BaseModel):
    text: str = Field(min_length=5, max_length=200_000)
    owner: str = ""


@app.post(P + "/open-questions/match")
def match_answers(body: MatchIn, s: store.Scope = Depends(editable_scope)):
    """Pasted reply -> proposed answers. Nothing is saved until /open-questions/answers is called."""
    return rq.match_answers(s, body.text, body.owner)


class AnswerItem(BaseModel):
    question_id: str
    answer: str = Field(min_length=1, max_length=20_000)


class AnswersIn(BaseModel):
    items: List[AnswerItem]
    source: str = "reply"


@app.post(P + "/open-questions/answers")
def apply_answers(body: AnswersIn, s: store.Scope = Depends(editable_scope)):
    src = body.source if body.source in ("reply", "sheet", "typed") else "reply"
    return rq.apply_answers(s, [i.model_dump() for i in body.items], src)


@app.post(P + "/open-questions/import")
async def import_sheet(file: UploadFile = File(...), s: store.Scope = Depends(editable_scope)):
    """Upload the exported open-questions workbook with the Answer column filled in."""
    if Path(file.filename or "").suffix.lower() not in (".xlsx", ".xlsm"):
        raise HTTPException(400, "Upload the exported .xlsx with the Answer column filled in, or paste the reply instead.")
    data = await file.read(documents.MAX_BYTES + 1)
    if len(data) > documents.MAX_BYTES:
        raise HTTPException(413, "File larger than 25 MB")
    tmp = s.folder("input") / f".answers_{store.new_id()}.xlsx"
    tmp.write_bytes(data)
    try:
        items = rq.parse_answer_sheet(tmp, s)
    except Exception as exc:  # noqa: BLE001 - a corrupt workbook is a user error
        raise HTTPException(400, f"Could not read the workbook: {exc}")
    finally:
        tmp.unlink(missing_ok=True)
    if not items:
        raise HTTPException(400, "No filled-in answers for open questions were found (the ID and Answer columns are needed).")
    return rq.apply_answers(s, items, "sheet")


class AssumeIn(BaseModel):
    question_ids: Optional[List[str]] = None
    owner: str = ""


@app.post(P + "/open-questions/assume")
def assume_questions(body: AssumeIn, s: store.Scope = Depends(editable_scope)):
    return rq.assume_open_questions(s, body.question_ids, body.owner)


def _owner_arg(owner: str) -> str:
    if owner and owner not in store.QUESTION_OWNERS:
        raise HTTPException(400, "Unknown owner")
    return owner


@app.get(P + "/client-questions.docx")
def cq_docx(owner: str = "", s: store.Scope = Depends(project_scope)):
    data = exports.client_questions_docx(store.client_name(s), store.get_project(s)["name"], rq.ensure_question_priorities(s),
                                         store.list_requirements(s), store.QUESTION_OWNERS, _owner_arg(owner))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": 'attachment; filename="open_questions.docx"'})


@app.get(P + "/open-questions.xlsx")
def cq_xlsx(owner: str = "", s: store.Scope = Depends(project_scope)):
    data = exports.open_questions_xlsx(store.client_name(s), store.get_project(s)["name"], rq.ensure_question_priorities(s),
                                       store.list_requirements(s), store.QUESTION_OWNERS, _owner_arg(owner))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="open_questions.xlsx"'})


# --------------------------------------------------------------------------- tailoring and estimates
@app.post(P + "/tailoring")
def tailoring(s: store.Scope = Depends(editable_scope)):
    return rq.propose_tailoring(s)


class TailorAccept(BaseModel):
    add: List[str] = []
    remove: List[str] = []


class ManualTaskIn(BaseModel):
    phase: str
    task: str = Field(min_length=2, max_length=200)
    primary_role: str
    base_days: float = Field(gt=0, le=200)
    rationale: str = Field(default="", max_length=400)


@app.post(P + "/tailoring/add")
def tailoring_add_manual(body: ManualTaskIn, s: store.Scope = Depends(editable_scope)):
    """Manually add a task assigned to any included role (including custom roles)."""
    model = _model_with_custom_roles(s)
    if body.phase not in model["phases"]:
        raise HTTPException(400, f"Unknown phase: {body.phase}")
    excluded = set(_excluded_roles(s, model))
    if body.primary_role not in model["roles"]:
        raise HTTPException(400, f"Unknown role: {body.primary_role}")
    if body.primary_role in excluded:
        raise HTTPException(400, f"Role '{body.primary_role}' is currently excluded. Check it first.")
    t = store.get_project(s)["tailoring"] or {}
    adds = list(t.get("add") or [])
    removes = list(t.get("remove") or [])
    existing_nums = [int(m.group(1)) for x in adds if (m := re.fullmatch(r"M(\d+)", str(x.get("task_id", ""))))]
    tid = f"M{(max(existing_nums) + 1 if existing_nums else 1):03d}"
    item = {"task_id": tid, "phase": body.phase, "task": body.task.strip(), "primary_role": body.primary_role,
            "support_roles": [], "base_days": round(float(body.base_days), 2), "scale_driver": "NONE",
            "uplift": "NONE", "rationale": body.rationale.strip() or "Added manually by architect",
            "requirement_refs": [], "source": "Manual (architect)", "accepted": True}
    adds.append(item)
    t = {"add": adds, "remove": removes, "generated_at": t.get("generated_at") or store.now()}
    store.update_project(s, tailoring_json=t)
    store.audit(s, "tailoring.manual_add", f"{tid} {body.primary_role} {body.base_days}d")
    return t


@app.put(P + "/tailoring/accept")
def tailoring_accept(body: TailorAccept, s: store.Scope = Depends(editable_scope)):
    t = store.get_project(s)["tailoring"] or {}
    for x in t.get("add", []):
        x["accepted"] = x["task_id"] in body.add
    for x in t.get("remove", []):
        x["accepted"] = x["task_id"] in body.remove
    store.update_project(s, tailoring_json=t)
    return t


@app.post(P + "/split-use-cases")
def split_use_cases(regenerate: int = 0, s: store.Scope = Depends(editable_scope), user=Depends(current_user)):
    """Create one independent project per detected use case, copy only its requirements
    (plus shared requirements), set usecases=1, and calculate each use case's own estimate.
    Idempotent on repeated calls unless regenerate=1."""
    from . import domain_model
    ests = store.list_estimates(s)
    if not ests:
        raise HTTPException(400, "Calculate an estimate first so use cases are detected.")
    latest = store.get_estimate(s, ests[0]["id"])["result"]
    uc_bd = [u for u in (latest.get("use_case_breakdown") or [])
             if u.get("use_case") and u.get("use_case") not in ("Shared Infrastructure & Governance", "UNRESOLVED_SCOPE")]
    if len(uc_bd) < 2:
        raise HTTPException(400, "At least two independent use cases must be detected to split.")

    # Idempotency check (Phase 9): return existing split child projects unless regenerate=1
    existing_projects = store.list_projects(user, s.client_id)
    def _pv(prof_dict, k):
        v = (prof_dict or {}).get(k)
        return v.get("value") if isinstance(v, dict) else v
    existing_children = []
    for p in existing_projects:
        cs_chk = store.scope_for(user, s.client_id, p["id"])
        pobj_chk = store.get_project(cs_chk)
        if _pv(pobj_chk.get("profile"), "_parent_project_id") == s.project_id:
            existing_children.append((p, cs_chk, pobj_chk))
    if existing_children and not regenerate:
        reused = []
        for cp, cs, pobj in existing_children:
            cests = store.list_estimates(cs)
            latest_c = store.get_estimate(cs, cests[0]["id"]) if cests else None
            reused.append({
                "project_id": cp["id"],
                "name": cp["name"],
                "use_case": _pv(pobj.get("profile"), "_use_case_id") or cp["name"],
                "requirements_count": len(store.list_requirements(cs)),
                "total": (latest_c["result"]["summary"]["total"] if latest_c else 0.0),
                "effort_hours": (latest_c["result"]["effort_hours"] if latest_c else 0.0),
                "version": (latest_c["version"] if latest_c else None),
                "estimate_id": (latest_c["id"] if latest_c else None),
                "reused": True,
            })
        reused.sort(key=lambda x: x["use_case"])
        return {"client_id": s.client_id, "created": reused, "reused": True}

    parent = store.get_project(s)
    parent_prof = dict(parent["profile"] or {})
    parent_scope = parent_prof.get("_scope") if isinstance(parent_prof.get("_scope"), dict) else None
    all_reqs = store.list_requirements(s)
    shared_bucket = next((u for u in (latest.get("use_case_breakdown") or [])
                          if u.get("use_case") == "Shared Infrastructure & Governance"), {})
    shared_refs = set(shared_bucket.get("requirements") or [])
    existing_names = {p["name"].strip().lower() for p in existing_projects}
    created = []
    for idx, uc in enumerate(uc_bd, 1):
        uc_name = str(uc["use_case"]).strip()[:120]
        uc_id = f"UC-{idx:03d}"
        proj_name = f"{uc_id}: {uc_name}"
        if proj_name.lower() in existing_names:
            n = 2
            while f"{proj_name} ({n})".lower() in existing_names:
                n += 1
            proj_name = f"{proj_name} ({n})"
        existing_names.add(proj_name.lower())
        cs = store.create_project(user, s.client_id, proj_name)
        new_prof = json.loads(json.dumps(parent_prof))
        new_prof["usecases"] = {"value": 1, "source": "architect", "evidence": f"Split from {parent['name']} ({uc_name})"}
        new_prof["_parent_project_id"] = {"value": s.project_id, "source": "system"}
        new_prof["_use_case_id"] = {"value": uc_id, "source": "system"}
        new_prof["_consolidation_group_id"] = {"value": s.project_id, "source": "system"}
        uc_refs = set(uc.get("requirements") or [])
        uc_text = uc_name + " " + " ".join(
            f"{r.get('title', '')} {r.get('description', '')}" for r in all_reqs if r.get("ref") in uc_refs
        )
        owner_cap = domain_model._infer_capability_owner(uc_text)
        if owner_cap:
            new_prof["_owner_capability"] = {"value": owner_cap, "source": "system"}
        # Derive independent child capabilities from this use case's own text & parent exclusions
        child_caps = {}
        if parent_scope and isinstance(parent_scope.get("capabilities"), dict):
            child_caps = json.loads(json.dumps(parent_scope["capabilities"]))
        if owner_cap == "evidence_processing":
            child_caps["documents"] = {"state": "CONFIRMED", "needed": True, "by": "split_scope"}
        elif owner_cap in ("forecasting", "treasury"):
            if "retrieval" not in child_caps or not re.search(r"\brag\b|vector|semantic search", uc_text.lower()):
                child_caps["retrieval"] = {"state": "EXCLUDED", "needed": False, "user_excluded": True, "by": "split_scope"}
        if child_caps:
            new_prof["_scope"] = {
                "enabled": True,
                "solution_type": (parent_scope or {}).get("solution_type") or "Mixed AI solution",
                "capabilities": child_caps,
                "lists": {"use_cases": [uc_name]},
            }
        else:
            new_prof.pop("_scope", None)
        # Strict requirement ownership: ONLY this use case's requirements + explicitly shared security/governance requirements
        keep_reqs = [r for r in all_reqs if r.get("kind") == "profile" or r.get("ref") in uc_refs or r.get("ref") in shared_refs]
        old_to_new_rid: Dict[str, str] = {}
        intake_lines = [f"Use Case: {uc_name}", f"Parent project: {parent['name']}"]
        for r in keep_reqs:
            if r.get("kind") != "profile":
                intake_lines.append(f"\n[{r.get('ref')}] {r.get('title')}: {r.get('description')}")
        store.update_project(cs, intake_text="\n".join(intake_lines), profile_json=new_prof)
        for r in keep_reqs:
            if r.get("kind") == "profile":
                continue
            rid = store.add_requirement(cs, {
                "ref": r["ref"], "title": r["title"], "description": r["description"],
                "category": r.get("category", "Functional"), "priority": r.get("priority", "Must"),
            })
            old_to_new_rid[r["id"]] = rid
            store.update_requirement(cs, rid, status=r.get("status", "open"), confidence=float(r.get("confidence") or 0.5),
                                     rubric=r.get("rubric") or {}, source_verified=int(r.get("source_verified", 1)))
        # Copy unresolved & answered clarification questions belonging to this use case's requirements (fixes empty Open questions sheet!)
        for q in store.list_client_questions(s):
            old_rid = q.get("requirement_id") or ""
            if old_rid in old_to_new_rid or not old_rid:
                new_qid = store.add_client_question(
                    cs,
                    old_to_new_rid.get(old_rid, ""),
                    q.get("dimension", ""),
                    q["question"],
                    owner=q.get("owner", "client_business"),
                    why=q.get("why", ""),
                    options=q.get("options") or [],
                    assumption_if_unknown=q.get("assumption_if_unknown", ""),
                )
                extra_q = {}
                for qk in ("category", "priority", "status", "answer"):
                    if q.get(qk) not in (None, ""):
                        extra_q[qk] = q[qk]
                if extra_q:
                    store.update_client_question(cs, new_qid, **extra_q)
        est_out = create_estimate(quick=1, s=cs)
        created.append({
            "project_id": cs.project_id,
            "name": proj_name,
            "use_case": uc_name,
            "requirements_count": len(uc_refs),
            "total": est_out["result"]["summary"]["total"],
            "effort_hours": est_out["result"]["effort_hours"],
            "version": est_out["version"],
            "estimate_id": est_out["id"],
        })
    store.audit(s, "project.split_use_cases", f"created {len(created)} independent use-case projects")
    return {"client_id": s.client_id, "created": created}


@app.post(P + "/estimates")
def create_estimate(quick: int = 0, s: store.Scope = Depends(editable_scope)):
    model = _model_with_custom_roles(s, model_store.get_model())
    if quick:   # a first estimate straight after analysis: empty parameters take typical values, marked for confirmation
        filled = rq.fill_typical_parameters(s)
        if filled:
            store.audit(s, "estimate.quick", "typical values for: " + ", ".join(filled))
    profile = {k: v for k, v in rq.profile_values(s).items() if not k.startswith("_")}
    if not profile.get("ha_dr"):
        profile["ha_dr"] = "None (single instance)"
    from . import domain_model, effective_config
    proj_obj = store.get_project(s)
    raw_prof = proj_obj.get("profile") or {}
    def _rv(k):
        v = raw_prof.get(k)
        return v.get("value") if isinstance(v, dict) else v
    corpus_text = (proj_obj.get("intake_text") or "") + "\n" + "\n".join(d["text"] for d in store.list_documents(s))
    all_reqs = store.list_requirements(s)
    classification = domain_model.classify_solution(corpus_text) if corpus_text.strip() else None
    sec_audit = domain_model.extract_security_controls(corpus_text) if corpus_text.strip() else None
    crit_q = sum(1 for q in rq.ensure_question_priorities(s) if q.get("status") == "open" and q.get("priority") == "Blocker")
    unverified_reqs = [r["ref"] for r in all_reqs if r.get("kind") != "profile" and not r.get("source_verified", 1)]
    approval_gates = domain_model.detect_approval_gates(corpus_text, float(profile.get("duration_weeks") or 0)) if corpus_text.strip() else None
    assumed_params = _assumed_parameters(s)
    t = proj_obj["tailoring"] or {}
    excluded_roles = _excluded_roles(s, model)
    excluded_phases = _excluded_phases(s, model)
    custom_role_codes = [r["code"] for r in _custom_roles(s)]
    base_adds = [x for x in t.get("add", []) if x.get("accepted")]
    existing_add_ids = {x.get("task_id") for x in base_adds}
    owner_cap = _rv("_owner_capability") or None
    derived_adds = [x for x in domain_model.select_requirement_specific_tasks(all_reqs, owner_capability=owner_cap) if x.get("task_id") not in existing_add_ids]
    scope = _scope(s)
    eff_cfg = effective_config.build_effective_config(
        project_id=s.project_id,
        parent_project_id=_rv("_parent_project_id") or "",
        use_case_id=_rv("_use_case_id") or "",
        consolidation_group_id=_rv("_consolidation_group_id") or "",
        owner_capability=owner_cap or "",
        profile=profile,
        raw_profile=raw_prof,
        scope=scope,
        classification=classification,
        excluded_roles=excluded_roles,
        excluded_phases=excluded_phases,
        mode=effective_config.MODE_PROJECT_ESTIMATION,
        corpus_text=corpus_text,
    )
    tailoring = {"add": base_adds + derived_adds,
                 "remove": [x for x in t.get("remove", []) if x.get("accepted")],
                 "excluded_roles": excluded_roles,
                 "excluded_phases": excluded_phases,
                 "custom_role_codes": custom_role_codes,
                 "capabilities": eff_cfg["capabilities"],
                 "effective_config": eff_cfg,
                 "mode": effective_config.MODE_PROJECT_ESTIMATION,
                 "owner_capability": owner_cap,
                 "classification": classification,
                 "security_audit": sec_audit,
                 "approval_gates": approval_gates,
                 "requirements": all_reqs,
                 "scope_lists": (scope or {}).get("lists") if scope else None,
                 "unverified_requirements": unverified_reqs,
                 "assumed_parameters": assumed_params,
                 "unresolved_critical_questions": crit_q}
    # fit the task list to the kind of solution: leave out library work it has no use for, add work the library lacks
    fit = scoping.plan(model, scope)
    already = {x["task_id"] for x in tailoring["remove"]}
    tailoring["remove"] += [x for x in fit["remove"] if x["task_id"] not in already]
    tailoring["add"] += fit["add"]
    ready = rq.readiness(s)
    missing = [f for f in engine.REQUIRED_PROFILE if profile.get(f) in (None, "")]
    if missing:
        raise HTTPException(400, "Cannot estimate yet. Missing delivery parameter(s): " + ", ".join(rq.PROFILE_FIELDS[f]["label"] for f in missing)
                            + ". Set them on the Estimate tab, answer their questions, or use Quick estimate to start from typical values.")
    n_assume = sum(1 for a in store.list_assumptions(s) if a["origin"] in ("clarification", "closure") and a["status"] != "rejected")
    stored = store.get_project(s)["profile"] or {}
    typical = [f for f in engine.REQUIRED_PROFILE if (stored.get(f) or {}).get("source") == "derived"]
    # unanswered questions and parameters still on typical values widen the range like assumptions do
    result = engine.run_estimate(model, profile, tailoring, {"assumptions": n_assume + ready["open_client_questions"] + len(typical),
                                                             "avg_confidence": ready["avg_confidence"]})
    result["readiness_at_estimate"] = {k: ready[k] for k in ("ready", "avg_confidence", "project_confidence", "total", "by_status",
                                                                     "open_client_questions", "open_questions_by_owner")}
    if not ready["ready"]:
        why = []
        if not ready["total"]:
            why.append("requirements have not been analysed")
        if ready["blocking"]:
            why.append(f"{len(ready['blocking'])} Must/Should requirement(s) not clarified")
        if ready["untraced_requirements"]:
            why.append(f"{len(ready['untraced_requirements'])} requirement(s) not found in the client material "
                       f"({', '.join(r['ref'] for r in ready['untraced_requirements'])}): keep or delete them")
        if ready["open_client_questions"]:
            why.append(f"{ready['open_client_questions']} open question(s) still unanswered")
        if ready["profile"]["missing"] or ready["profile"]["unconfirmed"]:
            why.append(f"{len(ready['profile']['missing']) + len(ready['profile']['unconfirmed'])} delivery parameter(s) missing or unconfirmed")
        result["warnings"].insert(0, "DRAFT: " + "; ".join(why or ["clarification incomplete"]) + ".")
    if typical:
        result["warnings"].insert(1 if not ready["ready"] else 0, f"{len(typical)} delivery parameter(s) use typical values, not this project's: "
                                  + ", ".join(rq.PROFILE_FIELDS[f]["label"] for f in typical) + ". Confirm or change them and generate again.")
    result["assumed_parameters"] = _assumed_parameters(s)
    if excluded_roles:
        titles = [model["roles"][rc]["title"] for rc in excluded_roles if rc in model["roles"]]
        result["warnings"].append(f"Excluded role(s): {', '.join(titles)}. Tasks led by these roles are left out of effort, schedule and cost.")
    if excluded_phases:
        names = [f"{ph} {model['phases'][ph]['name']}" for ph in excluded_phases if ph in model["phases"]]
        result["warnings"].append(f"Phase-focused estimate ({len(model['phases']) - len(excluded_phases)} of {len(model['phases'])} phases). Excluded: {', '.join(names)}.")
    if _effort_only(model):   # no cost is shown, so notes about rate cards would only confuse
        result["warnings"] = [w for w in result["warnings"] if "rate card" not in w]
    if scope:
        result["scope"] = {"solution_type": scope.get("solution_type"), "fitted": bool(scope.get("enabled", True)),
                           "left_out": fit["left_out"], "added": fit["added"],
                           "needs": [scoping.CAPABILITIES[k]["label"] for k, v in (scope.get("capabilities") or {}).items()
                                     if v.get("needed") and k in scoping.CAPABILITIES]}
    before = store.list_estimates(s)
    if before:
        pe = store.get_estimate(s, before[0]["id"])["result"]
        result["previous"] = {"version": before[0]["version"], "total": pe["summary"]["total"], "low": pe["range"]["low"],
                              "high": pe["range"]["high"], "weeks": pe["schedule"]["resolved_weeks"], "cost": pe["cost"]["total_cost"],
                              "end_date": pe["schedule"]["end_date"]}
    result["classification"] = classification
    result["security_audit"] = sec_audit
    est = store.add_estimate(s, {"profile": profile, "tailoring": tailoring}, model, result)
    store.update_project(s, status="estimated")
    store.audit(s, "estimate.create", f"v{est['version']} total {result['summary']['total']}")
    saved = _write_outputs(s, est)
    out = _est_out(est)
    out["files"] = saved
    return out


def _extras_for(s: store.Scope, e) -> Dict[str, Any]:
    """Solution, design, sizing, bill of materials and the day-by-day plan that go into the files of an estimate."""
    x = solution.extras(s)
    try:
        x["day_tasks"] = engine.day_tasks(e.get("model") or model_store.get_model(), e["result"])
        x["day_calendar"] = engine.day_calendar(e.get("model") or model_store.get_model(), e["result"])
    except Exception:  # noqa: BLE001 - an old estimate must still export
        log.exception("Could not build the day-by-day plan")
        x["day_tasks"] = []
    return x


def _documents(s: store.Scope, e, include_day_tasks: bool = False) -> Dict[str, bytes]:
    """The two files of one estimate version: the workbook and the report."""
    e = _with_ai(e)
    extra = _extras_for(s, e)
    p = store.get_project(s)
    client, reqs = store.client_name(s), store.list_requirements(s)
    asm, qs = store.list_assumptions(s), rq.ensure_question_priorities(s)
    eo = _effort_only()
    params = e["result"].get("assumed_parameters")
    if params is None:
        params = _assumed_parameters(s)
    e["_labels"] = {f: spec["label"] for f, spec in rq.PROFILE_FIELDS.items()}
    return {"xlsx": exports.estimate_workbook(client, p["name"], e, reqs, asm, qs, assumed_parameters=params, extra=extra, effort_only=eo),
            "pdf": exports.estimate_pdf(client, p["name"], e, reqs, asm, qs, store.QUESTION_OWNERS, params, extra=extra, effort_only=eo,
                                        include_day_tasks=include_day_tasks)}


def _deck(s: store.Scope, e) -> bytes:
    """The estimate slides of one version, for the solution pack."""
    e = _with_ai(e)
    model = e.get("model") or model_store.get_model()
    params = e["result"].get("assumed_parameters")
    return deck.estimate_deck(store.client_name(s), store.get_project(s)["name"], e, store.list_assumptions(s), rq.ensure_question_priorities(s),
                              assumed_parameters=_assumed_parameters(s) if params is None else params, extra=_extras_for(s, e),
                              titles={r: v["title"] for r, v in model["roles"].items()},
                              labels={f: spec["label"] for f, spec in rq.PROFILE_FIELDS.items()})


def _write_outputs(s: store.Scope, e) -> Dict[str, Any]:
    """Save the workbook, the report and the slides of this version in the project's output folder."""
    folder = s.folder("output")
    out = {"folder": str(folder), "saved": [], "problem": ""}
    try:
        for ext, data in {**_documents(s, e), "pptx": _deck(s, e)}.items():
            name = f"Estimate_v{e['version']}.{ext}"
            (folder / name).write_bytes(data)
            out["saved"].append(name)
    except PermissionError:
        out["problem"] = "A file of this version is open in another program, so it could not be replaced. Close it and recalculate."
    except Exception as exc:  # noqa: BLE001 - the estimate itself is saved; a report problem must not lose it
        log.exception("Could not write the output files")
        out["problem"] = f"The output files could not be written: {exc}"
    return out


def _with_ai(e):
    """Estimates made before the AI / Non-AI workstream existed get them on read, from the model they were made with."""
    model = e.get("model") or model_store.get_model()
    if "ai_workstream" not in e["result"]:
        try:
            e["result"]["ai_workstream"] = engine.ai_workstream(e["result"], model)
        except Exception:  # an old estimate must still open
            e["result"]["ai_workstream"] = None
    if "non_ai_workstream" not in e["result"]:
        try:
            e["result"]["non_ai_workstream"] = engine.non_ai_workstream(e["result"], model)
        except Exception:  # an old estimate must still open
            e["result"]["non_ai_workstream"] = None
    return e


def _est_out(e):
    e = _with_ai(e)
    return {k: e[k] for k in ("id", "version", "status", "created_by", "created_at", "result", "inputs")}


@app.get(P + "/estimates/{eid}")
def get_estimate(eid: str, s: store.Scope = Depends(project_scope)):
    return _est_out(store.get_estimate(s, eid))


@app.post(P + "/estimates/{eid}/final")
def mark_final(eid: str, s: store.Scope = Depends(editable_scope)):
    """The architect declares this version the final estimate. Needs every question and parameter resolved."""
    ready = rq.readiness(s)
    if not ready["ready"]:
        raise HTTPException(409, "This estimate still rests on open questions or unconfirmed values. Answer them, or accept the "
                                 "assumptions as they are, then recalculate and mark that version as final.")
    e = store.get_estimate(s, eid)
    if e["version"] != store.list_estimates(s)[0]["version"]:
        raise HTTPException(409, "Only the newest version can be marked as final.")
    if (e["result"].get("readiness_at_estimate") or {}).get("ready") is False:
        raise HTTPException(409, "This version was calculated before everything was resolved. Recalculate, then mark the new version as final.")
    for other in store.list_estimates(s):   # one final estimate at a time
        if other["status"] == "final" and other["id"] != eid:
            store.update_estimate(s, other["id"], status="superseded")
    store.update_estimate(s, eid, status="final", reviewed_at=store.now())
    store.audit(s, "estimate.final", f"v{e['version']}")
    return {"ok": True, "files": _write_outputs(s, store.get_estimate(s, eid))}


@app.get(P + "/estimates/{eid}/report.pdf")
def export_pdf(eid: str, day_tasks: int = 0, s: store.Scope = Depends(project_scope)):
    e = store.get_estimate(s, eid)
    return Response(_documents(s, e, include_day_tasks=bool(day_tasks))["pdf"], media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="Estimate_v{e["version"]}.pdf"'})


@app.get(P + "/estimates/{eid}/slides.pptx")
def export_pptx(eid: str, s: store.Scope = Depends(project_scope)):
    e = store.get_estimate(s, eid)
    return Response(_deck(s, e), media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                    headers={"Content-Disposition": f'attachment; filename="Estimate_v{e["version"]}.pptx"'})


@app.get(P + "/estimates/{eid}/export.xlsx")
def export_xlsx(eid: str, detail: int = 0, s: store.Scope = Depends(project_scope), user=Depends(current_user)):
    if detail and user["role"] != "ADMIN":
        raise HTTPException(403, "The calculation detail export is for administrators")
    e = _with_ai(store.get_estimate(s, eid))
    p = store.get_project(s)
    data = exports.estimate_workbook(store.client_name(s), p["name"], e, store.list_requirements(s),
                                     store.list_assumptions(s), rq.ensure_question_priorities(s), detail=bool(detail),
                                     effort_only=_effort_only(),
                                     assumed_parameters=e["result"].get("assumed_parameters") or _assumed_parameters(s),
                                     extra=_extras_for(s, e))
    safe = "".join(ch for ch in p["name"] if ch.isalnum() or ch in " -_")[:60].strip() or "estimate"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe} v{e["version"]}.xlsx"'})


@app.get(P + "/estimates/{eid}/day-tasks")
def day_tasks(eid: str, s: store.Scope = Depends(project_scope)):
    """The plan of one estimate day by day: who works on which task, and for how much of the day."""
    e = store.get_estimate(s, eid)
    model = e.get("model") or model_store.get_model()
    return {"rows": engine.day_tasks(model, e["result"]), "calendar": engine.day_calendar(model, e["result"])}


@app.post(P + "/solution/generate")
def generate_solution(s: store.Scope = Depends(editable_scope)):
    """Have the AI write the solution outline, the technical design and the bill of materials from the requirements.
    As in the workbook, every Blocker question needs an answer first (the suggested default counts, once accepted)."""
    blockers = rq.open_blockers(s)
    if blockers:
        ref = {r["id"]: r["ref"] for r in store.list_requirements(s)}
        raise HTTPException(409, f"{len(blockers)} Blocker question(s) are still open ("
                            + ", ".join(sorted({ref.get(q['requirement_id'], '') for q in blockers})[:8])
                            + "). Answer them, or accept their assumptions, in step 2 before the solution is written.")
    solution.generate(s)
    files = None
    newest = store.list_estimates(s)
    if newest:   # the files of the newest version carry the solution too
        files = _write_outputs(s, store.get_estimate(s, newest[0]["id"]))
    return {"extras": solution.extras(s), "files": files}


@app.put(P + "/sizing")
def put_sizing(body: Dict[str, Any], s: store.Scope = Depends(editable_scope)):
    """The architect sets sizing inputs. Sizing does not change effort, so the estimate is not recalculated."""
    solution.save_sizing_inputs(s, body)
    return {"extras": solution.extras(s)}


@app.get(P + "/audit")
def audit(s: store.Scope = Depends(project_scope)):
    return store.list_audit(s)


# --------------------------------------------------------------------------- admin
def _llm_out(user) -> Dict[str, Any]:
    return {"settings": llm.public_settings(), "status": llm.status(), "own": llm.has_own_settings(user["id"]),
            "simulated_enabled": llm.simulated_enabled(), "real_configured": llm.real_configured()}


@app.get("/api/llm")
def get_llm(user=Depends(current_user)):
    """The AI provider in force for the signed-in user: their own choice, or the shared default."""
    return _llm_out(user)


@app.put("/api/llm")
def put_llm(body: Dict[str, Any], user=Depends(current_user)):
    """Save the signed-in user's AI provider. An administrator can also save it as the shared default."""
    shared = bool(body.pop("shared_default", False))
    if shared and user["role"] != "ADMIN":
        raise HTTPException(403, "Only an administrator can change the shared default")
    llm.save_settings(body, user["id"])
    if shared:
        llm.save_settings(body)
    return _llm_out(user)


@app.delete("/api/llm")
def delete_llm(user=Depends(current_user)):
    """Forget the user's own provider and go back to the shared default."""
    llm.clear_user_settings(user["id"])
    llm.use_settings(None)
    return _llm_out(user)


@app.post("/api/llm/test")
def test_llm(user=Depends(current_user)):
    if not llm.real_configured() and llm.simulated_enabled():
        return {"success": True, "message": "Simulated AI is on (sample projects only). No provider is configured."}
    res = llm.test_connection()
    res["steps"] = [{"step": "Connection", "ok": bool(res.get("success")),
                     "detail": f"{res.get('model') or ''} answered in {res.get('latency_ms', 0)} ms" if res.get("success") else res.get("error") or res.get("message")}]
    if not res.get("success"):
        res["message"] = res["error"] = ("Not working: " + str(res.get("error") or res.get("message"))
                                         + " This provider is saved for your account, so analysis will fail until you correct it"
                                         + (" or go back to the shared default." if llm.has_own_settings(user["id"]) else "."))
        return res
    # Objective of this AI call: prove that the chosen model can return a correct structured (JSON) reply, which is what
    # every other call depends on. A model that connects but cannot do this would fail at the first analysis.
    t0 = time.time()
    try:
        out = llm.call_json("You are a connection check.", 'Return the JSON object {"ready": true, "sum": <the sum of 17 and 25>}.', 200, required=("ready", "sum"))
        ok = out.get("ready") is True and str(out.get("sum")).strip() in ("42", "42.0")
        detail = f"correct structured reply in {round((time.time() - t0) * 1000)} ms" if ok else f"unexpected reply: {json.dumps({k: v for k, v in out.items() if k != '_meta'})[:120]}"
    except llm.LLMUnavailable as exc:
        ok, detail = False, str(exc)
    res["steps"].append({"step": "Structured reply (what analysis needs)", "ok": ok, "detail": detail})
    if ok:
        res["message"] = f"Working. {res.get('provider')} · {res.get('model')} connected and returned a correct structured reply. Ready for analysis."
    else:
        res["success"] = False
        res["message"] = res["error"] = ("Connected, but the model did not return the structured reply the application needs: " + detail
                                         + " Choose a different model or deployment.")
    return res


class SimIn(BaseModel):
    enabled: bool


@app.put("/api/admin/simulated-ai")
def put_simulated(body: SimIn, user=Depends(require("ADMIN"))):
    """Simulated AI for the sample projects, so the application can be tried without a provider key."""
    llm.set_simulated(body.enabled)
    return {"status": llm.status(), "simulated_enabled": llm.simulated_enabled()}


@app.get("/api/admin/simulated-ai")
def get_simulated(user=Depends(require("ADMIN"))):
    return {"simulated_enabled": llm.simulated_enabled()}


@app.get("/api/admin/model")
def get_model(user=Depends(require("ADMIN"))):
    return model_store.get_model()


@app.put("/api/admin/model")
def put_model(body: Dict[str, Any], user=Depends(require("ADMIN"))):
    return model_store.save_model(body, user)


@app.post("/api/admin/model/reset")
def reset_model(user=Depends(require("ADMIN"))):
    model_store.reset_model()
    return model_store.get_model()


# --------------------------------------------------------------------------- evaluation harness
HARNESS_DIR = store.DATA_DIR / "harness"


def _latest_evaluation() -> Dict[str, Any]:
    import json
    f = HARNESS_DIR / "latest.json"
    if not f.exists():
        return {"report": None}
    report = json.loads(f.read_text(encoding="utf-8"))
    report.pop("checks", None)  # the failed ones are listed separately; the full list stays in the file
    return {"report": report}


def _evaluation_runs() -> List[Dict[str, Any]]:
    """Every stored evaluation run, newest first, without the per-check detail."""
    import json
    runs = []
    for f in sorted((HARNESS_DIR / "history").glob("*.json"), reverse=True):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        runs.append({"id": f.stem, "run_at": r.get("run_at"), "label": r.get("label") or "", "mode": r.get("mode"),
                     "ai_model": (r.get("ai") or {}).get("model") if r.get("mode") == "live AI" else "",
                     "overall": r.get("overall"), "checks_passed": r.get("checks_passed"), "checks_total": r.get("checks_total"),
                     "failed": len(r.get("failed") or []), "projects": [c.get("case") for c in r.get("cases") or []],
                     "categories": [{"name": c["name"], "score": c["score"]} for c in r.get("categories") or []]})
    return runs


@app.get("/api/admin/evaluation")
def get_evaluation(run: str = "", user=Depends(require("ADMIN"))):
    """The newest run, or the one named by `run` (an id from the run history)."""
    import json
    runs = _evaluation_runs()
    if run and not re.fullmatch(r"[0-9T-]{10,24}", run):
        raise HTTPException(400, "Unknown run")
    chosen = run or (runs[0]["id"] if runs else "")
    f = HARNESS_DIR / "history" / f"{chosen}.json"
    if not chosen or not f.exists():
        return dict(_latest_evaluation(), runs=runs, viewing="")
    report = json.loads(f.read_text(encoding="utf-8"))
    report.pop("checks", None)
    older = [r for r in runs if r["id"] < chosen and r["mode"] == report.get("mode")]
    if older:   # compare like with like: a live run against the live run before it
        report["previous"] = {k: older[0][k] for k in ("run_at", "label", "overall", "checks_passed", "checks_total", "mode")}
    return {"report": report, "runs": runs, "viewing": chosen, "is_newest": bool(runs) and chosen == runs[0]["id"]}


class EvalIn(BaseModel):
    live: bool = False


@app.post("/api/admin/evaluation/run")
def run_evaluation(body: EvalIn, user=Depends(require("ADMIN"))):
    """Runs the benchmark projects in a separate process and a throw-away data folder; real client data is not touched."""
    import subprocess
    import sys
    if body.live and not llm.is_configured():
        raise HTTPException(400, "Configure an AI provider first, or run with the simulated AI.")
    root = Path(__file__).resolve().parent.parent
    cmd = [sys.executable, str(root / "run_harness.py"), "--label", f"run from Admin by {user['username']}"] + (["--live"] if body.live else [])
    env = dict(os.environ, ESTIMATOR_DATA_DIR=str(store.DATA_DIR), PYTHONIOENCODING="utf-8")
    try:
        done = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True, text=True, timeout=1800, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "The evaluation did not finish within 30 minutes.")
    if done.returncode != 0:
        raise HTTPException(500, "Evaluation failed: " + (done.stderr or done.stdout or "")[-600:])
    return get_evaluation("", user)


@app.get("/api/model/public")
def model_public(user=Depends(current_user)):
    m = model_store.get_model()
    return {"tiers": m["tiers"], "model_version": m["model_version"], "threshold": m["config"]["confidence_threshold"]}


# --------------------------------------------------------------------------- static
@app.get("/health")
def health():
    return {"ok": True, "engine": engine.ENGINE_VERSION, "llm": llm.status()}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    # stamp the script and stylesheet with their modification time, so a browser never runs an old copy after an update
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for name in ("app.js", "styles.css"):
        html = html.replace(f"/static/{name}", f"/static/{name}?v={int((STATIC / name).stat().st_mtime)}")
    return Response(html, media_type="text/html", headers={"Cache-Control": "no-store"})
