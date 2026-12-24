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
    approval_gates: Optional[Dict[str, Any]] = None,
    unverified_requirements: Optional[List[str]] = None,
    use_case_breakdown: Optional[List[Dict[str, Any]]] = None,
    assumed_parameters: Optional[List[Dict[str, Any]]] = None,
    owner_capability: Optional[str] = None,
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
    tier = prof.get("tier") or ""

    # 1. Unsupported AI tasks when capabilities indicate non-AI
    if capabilities is not None:
        for t in active_tasks:
            allowed, reason, cap = domain_model.gate_ai_task(t.get("task_id") or "", capabilities)
            if not allowed:
                add("CRITICAL", "Unsupported AI Task",
                    f"{t.get('task_id')} ({t.get('task')}) is active without supporting AI/ML capability ({cap}).",
                    t.get("task_id") or "",
                    "Disable AI capability or exclude this task.")

    # 2. Requirement-to-task traceability across ALL active tasks (Problem 2)
    untraced = [t["task_id"] for t in active_tasks if not t.get("requirement_refs")]
    if untraced:
        add("HIGH", "Traceability",
            f"{len(untraced)} active task(s) have empty Requirement refs.",
            ", ".join(str(x) for x in untraced[:10]),
            "Map each active task to a requirement ref (REQ-xxx) or mandatory governance/delivery justification.")

    # 3. Multi-use-case estimate still bundled together (Problem 1)
    uc_count = sum(1 for u in (use_case_breakdown or []) if u.get("use_case") != "Shared Infrastructure & Governance")
    if uc_count >= 2:
        add("CRITICAL", "Use-Case Separation",
            f"{uc_count} independent use cases were detected inside one estimate. Review the 'Use-case breakdown' sheet or split into separate projects for independent estimation.",
            ", ".join(u["use_case"] for u in use_case_breakdown if u.get("use_case") != "Shared Infrastructure & Governance"),
            "Estimate each independent use case separately and consolidate with shared-effort deduplication.")

    # 4. Production-oriented tasks included in a PoC (Problem 7)
    if tier == "PoC":
        prod_in_poc = [t["task_id"] for t in active_tasks if t.get("task_id") in domain_model.PRODUCTION_ONLY_TASKS]
        if prod_in_poc:
            add("HIGH", "Tier Scope Mismatch",
                f"PoC estimate includes {len(prod_in_poc)} production-only task(s): {', '.join(prod_in_poc)}.",
                ", ".join(prod_in_poc),
                "Exclude production rollout / drift-monitoring tasks for non-production PoC scope.")

    # 5. Mandatory approval-gate schedule conflict (Problem 6)
    if approval_gates and approval_gates.get("schedule_conflict"):
        add("CRITICAL", "Approval Gate Schedule",
            approval_gates["conflict_note"],
            "Schedule",
            "Account for approval lead time before dependent implementation tasks or extend duration.")

    # 6. Unsupported default document / vector sizing (Problem 5)
    assumed_fields = {p.get("field") for p in (assumed_parameters or [])}
    if "docs" in assumed_fields and float(prof.get("docs") or 0) >= 50000:
        add("HIGH", "Unsupported Sizing",
            "50,000 documents appears to be an unconfirmed default value, not client-evidenced corpus volume.",
            "profile.docs",
            "Confirm actual document count or mark Not Applicable if RAG/document processing is out of scope.")
    if tier == "PoC" and float(prof.get("named_users") or 0) > 500:
        add("MEDIUM", "PoC User Sizing",
            f"{int(float(prof['named_users']))} named users looks like enterprise population rather than actual PoC users.",
            "profile.named_users",
            "Distinguish enterprise population from the smaller PoC pilot user group.")

    # 7. Unverified requirements (Additional issue)
    if unverified_requirements:
        add("HIGH", "Unverified Requirements",
            f"{len(unverified_requirements)} requirement(s) were not verified in the source material: {', '.join(unverified_requirements[:6])}.",
            ", ".join(unverified_requirements[:6]),
            "Verify quote traceability or remove unsupported requirements.")

    # 8. 0% leave buffer check (Additional issue)
    if float(sch.get("leave_and_buffer") or 0) <= 0:
        add("MEDIUM", "Leave Buffer",
            "Leave and buffer is 0%: everyone is planned at 100% availability on every working day.",
            "profile.leave_buffer",
            "Confirm whether 0% buffer is intentional or set a realistic buffer (e.g. 10%).")

    # 9. Contradictory active parameter/assumption conflicts
    for msg in (parameter_conflicts or []):
        add("HIGH", "Assumption Conflict", msg, "Parameters / Assumptions",
            "Resolve conflicting values in the authoritative parameter store and recalculate.")

    # 10. Excluded roles check
    leaked_roles = [t["task_id"] for t in active_tasks if t.get("primary_role") in excluded_roles]
    if leaked_roles:
        add("CRITICAL", "Role Conflict",
            f"{len(leaked_roles)} active task(s) are still assigned to excluded role(s).",
            ", ".join(str(x) for x in leaked_roles[:8]),
            "Reassign these tasks to an active role or re-enable the excluded role.")

    # 11. Excluded phases check
    leaked_phases = [t["task_id"] for t in active_tasks if t.get("phase") in excluded_phases]
    if leaked_phases:
        add("CRITICAL", "Phase Conflict",
            f"{len(leaked_phases)} active task(s) belong to excluded phase(s).",
            ", ".join(str(x) for x in leaked_phases[:8]),
            "Exclude these tasks or re-enable their phase.")

    # 12. Security posture vs extracted security controls
    if security_audit:
        rec = security_audit.get("recommended_security_posture")
        cur = prof.get("security")
        if rec in ("Enhanced", "Restricted / Air-gapped") and cur == "Standard":
            ctrls = ", ".join(security_audit.get("security_controls") or [])
            add("HIGH", "Security Posture",
                f"Security is set to 'Standard' but requirements mention security controls ({ctrls}).",
                "profile.security",
                f"Review and consider setting security posture to '{rec}'.")

    # 13. Unresolved critical clarification questions
    if unresolved_critical_questions > 0:
        add("CRITICAL", "Critical Questions",
            f"{unresolved_critical_questions} critical sizing/scope question(s) remain unanswered.",
            "Open Questions",
            "Answer critical questions or document explicit provisional assumptions before approval.")

    # 14. Schedule feasibility & partial weeks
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

    # 15. Domain classification vs AI tasks
    if classification and classification.get("primary_domain") == "Enterprise Integration" and not classification.get("ai_application_required"):
        ai_ws = result.get("ai_workstream") or {}
        if float(ai_ws.get("effort_days") or 0) > 0:
            add("HIGH", "Domain Mismatch",
                f"Project is classified as Enterprise Integration (no AI app required), yet AI workstream contains {ai_ws['effort_days']} PD.",
                "AI Workstream",
                "Verify AI task applicability gates and active capabilities.")

    # 16. Named enterprise validation rules (Section 10)
    def add_id(issue_id: str, severity: str, category: str, desc: str, target: str, fix: str) -> None:
        issues.append({
            "issue_id": issue_id, "severity": severity, "category": category,
            "description": desc, "affected": target, "recommendation": fix,
        })

    # VAL-DUPLICATE-001: duplicate active task IDs
    seen_ids, dup_ids = set(), []
    for t in active_tasks:
        tid = t.get("task_id")
        if tid in seen_ids:
            dup_ids.append(tid)
        seen_ids.add(tid)
    if dup_ids:
        add_id("VAL-DUPLICATE-001", "CRITICAL", "Duplicate Tasks",
               f"Duplicate active task ID(s) detected: {', '.join(sorted(set(str(x) for x in dup_ids)))}.",
               ", ".join(sorted(set(str(x) for x in dup_ids))),
               "Remove duplicate task entries so effort is not double-counted.")

    # VAL-REPORT-001: summary delivery vs sum of active non-P18 tasks
    non_pm_sum = round(sum(float(t.get("effort_days") or 0) for t in active_tasks if t.get("phase") != "P18"), 1)
    rep_del = round(float((result.get("summary") or {}).get("delivery") or 0), 1)
    if abs(non_pm_sum - rep_del) > 0.3:
        add_id("VAL-REPORT-001", "CRITICAL", "Report Reconciliation",
               f"Delivery summary ({rep_del} PD) disagrees with sum of active non-P18 tasks ({non_pm_sum} PD).",
               "Summary / Tasks", "Recalculate estimate to reconcile worksheet totals.")

    # VAL-SHARED-001: use-case-specific task mistakenly marked PROJECT_SHARED
    bad_shared = [t["task_id"] for t in active_tasks
                  if t.get("task_scope") == "PROJECT_SHARED" and str(t.get("task_id") or "").startswith("CF-")]
    if bad_shared:
        add_id("VAL-SHARED-001", "HIGH", "Shared Task Misclassification",
               f"Use-case-specific task(s) marked PROJECT_SHARED: {', '.join(bad_shared)}.",
               ", ".join(bad_shared), "Reclassify these tasks as USE_CASE_SPECIFIC.")

    # VAL-USECASE-001: cross-use-case task leakage check inside a split project
    owner_cap = owner_capability or ((prof.get("_owner_capability") or {}).get("value") if isinstance(prof.get("_owner_capability"), dict) else prof.get("_owner_capability"))
    if owner_cap:
        leaked_cf = [t["task_id"] for t in active_tasks
                     if str(t.get("task_id") or "").startswith("CF-") and t.get("capability") and t.get("capability") != owner_cap]
        if leaked_cf:
            add_id("VAL-USECASE-001", "CRITICAL", "Cross-Use-Case Task Leakage",
                   f"Task(s) belonging to another capability/use case are active inside '{owner_cap}': {', '.join(leaked_cf)}.",
                   ", ".join(leaked_cf), "Remove tasks that belong to other independent use cases.")

    # 17. Maturity classification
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
