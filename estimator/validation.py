"""Automated pre-export estimation validation engine and maturity classification (Sections 23-24).

Produces structured issues with severity (CRITICAL, HIGH, MEDIUM, LOW) and blocks
APPROVED status whenever any CRITICAL issue remains unresolved. Draft and Provisional
exports remain allowed with clear warnings.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import domain_model


def validate_estimate(
    result: Dict[str, Any],
    *,
    classification: Optional[Dict[str, Any]] = None,
    capabilities: Optional[Dict[str, Any]] = None,
    security_audit: Optional[Dict[str, Any]] = None,
    unresolved_critical_questions: int = 0,
    parameter_conflicts: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run deterministic validation checks against a calculated estimate."""
    issues: List[Dict[str, Any]] = []
    idx = 0

    def add(severity: str, category: str, desc: str, target: str, fix: str) -> None:
        nonlocal idx
        idx += 1
        issues.append({
            "issue_id": f"VAL-{idx:03d}",
            "severity": severity,
            "category": category,
            "description": desc,
            "affected": target,
            "recommendation": fix,
        })

    tasks = result.get("tasks") or []
    active_tasks = [t for t in tasks if not t.get("excluded") and float(t.get("effort_days") or 0) > 0]
    excluded_roles = set(result.get("excluded_roles") or [])
    excluded_phases = set(result.get("excluded_phases") or [])
    sch = result.get("schedule") or {}
    prof = result.get("profile") or {}

    # 1. Unsupported AI tasks when capabilities indicate non-AI
    if capabilities is not None:
        for t in active_tasks:
            allowed, reason, cap = domain_model.gate_ai_task(t.get("task_id") or "", capabilities)
            if not allowed:
                add("CRITICAL", "Unsupported AI Task",
                    f"{t.get('task_id')} ({t.get('task')}) is active without supporting AI/ML capability ({cap}).",
                    t.get("task_id") or "",
                    "Disable AI capability or exclude this task.")

    # 2. Requirement-to-task traceability
    untraced = [t["task_id"] for t in active_tasks
                if not t.get("requirement_refs") and not t.get("inclusion_reason") and t.get("source") != "Library"]
    if untraced:
        add("MEDIUM", "Traceability",
            f"{len(untraced)} added/tailored task(s) have no requirement reference or documented mandatory reason.",
            ", ".join(str(x) for x in untraced[:8]),
            "Attach requirement refs (REQ-xxx) or document a mandatory dependency rationale.")

    # 3. Contradictory active parameter/assumption conflicts
    for msg in (parameter_conflicts or []):
        add("HIGH", "Assumption Conflict", msg, "Parameters / Assumptions",
            "Resolve conflicting values in the authoritative parameter store and recalculate.")

    # 4. Excluded roles check
    leaked_roles = [t["task_id"] for t in active_tasks if t.get("primary_role") in excluded_roles]
    if leaked_roles:
        add("CRITICAL", "Role Conflict",
            f"{len(leaked_roles)} active task(s) are still assigned to excluded role(s).",
            ", ".join(str(x) for x in leaked_roles[:8]),
            "Reassign these tasks to an active role or re-enable the excluded role.")

    # 5. Excluded phases check
    leaked_phases = [t["task_id"] for t in active_tasks if t.get("phase") in excluded_phases]
    if leaked_phases:
        add("CRITICAL", "Phase Conflict",
            f"{len(leaked_phases)} active task(s) belong to excluded phase(s).",
            ", ".join(str(x) for x in leaked_phases[:8]),
            "Exclude these tasks or re-enable their phase.")

    # 6. Security posture vs extracted security controls
    if security_audit:
        rec = security_audit.get("recommended_security_posture")
        cur = prof.get("security")
        if rec in ("Enhanced", "Restricted / Air-gapped") and cur == "Standard":
            ctrls = ", ".join(security_audit.get("security_controls") or [])
            add("HIGH", "Security Posture",
                f"Security is set to 'Standard' but requirements mention security controls ({ctrls}).",
                "profile.security",
                f"Review and consider setting security posture to '{rec}'.")

    # 7. Unresolved critical clarification questions
    if unresolved_critical_questions > 0:
        add("CRITICAL", "Critical Questions",
            f"{unresolved_critical_questions} critical sizing/scope question(s) remain unanswered.",
            "Open Questions",
            "Answer critical questions or document explicit provisional assumptions before approval.")

    # 8. Schedule feasibility & partial weeks
    if sch.get("stretched"):
        add("HIGH", "Schedule Feasibility",
            "Schedule was stretched beyond the requested duration: " + "; ".join(sch.get("binding_constraints") or []),
            "Schedule",
            "Extend timeline, increase role capacity, or reduce scope.")
    if sch.get("partial_calendar_week_note"):
        add("LOW", "Calendar Reconciliation",
            sch["partial_calendar_week_note"],
            "Schedule",
            "Informational: working days match requested duration; final bucket is a partial calendar week.")

    # 9. Domain classification vs AI tasks
    if classification and classification.get("primary_domain") == "Enterprise Integration" and not classification.get("ai_application_required"):
        ai_ws = result.get("ai_workstream") or {}
        if float(ai_ws.get("effort_days") or 0) > 0:
            add("HIGH", "Domain Mismatch",
                f"Project is classified as Enterprise Integration (no AI app required), yet AI workstream contains {ai_ws['effort_days']} PD.",
                "AI Workstream",
                "Verify AI task applicability gates and active capabilities.")

    # 10. Maturity classification (Section 23)
    critical_n = sum(1 for i in issues if i["severity"] == "CRITICAL")
    high_n = sum(1 for i in issues if i["severity"] == "HIGH")
    if critical_n > 0:
        status = "Provisional"
        val_status = "Blocked"
    elif high_n > 0:
        status = "Provisional"
        val_status = "Needs Review"
    else:
        status = "Reviewed"
        val_status = "Pass"

    return {
        "estimate_status": status,
        "validation_status": val_status,
        "can_approve": critical_n == 0,
        "critical_issues": critical_n,
        "high_issues": high_n,
        "total_issues": len(issues),
        "issues": issues,
    }
