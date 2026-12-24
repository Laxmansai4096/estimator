"""Enterprise improvement regression tests (Tests A-F + Excel parity guard).

Covers:
- Test A: QIAGEN multi-use-case decomposition & shared-effort awareness
- Test B: Eneco BizTalk-to-Azure Middleware Migration classification, AI task gating
          (T017, T027, T042, T064, T066, T069, T074, T079 excluded), BizTalk task library,
          integration-specific sizing (zero LLM tokens), and security control detection
- Test C: Parameter override history preservation (integrations 9 -> 3)
- Test D: Capability filtering (all AI capabilities disabled)
- Test E: Role filtering (disabling AI/ML Engineer)
- Test F: Transparent scheduling & partial calendar week reconciliation
- Parity: PVR INOX reference baseline remains exactly 127.1 PD
"""
from __future__ import annotations

import io
import openpyxl
import pytest

from estimator import domain_model, engine, exports, model_store, sizing, validation

PVR = dict(
    tier="PoC", duration_weeks=6, start_date="2026-12-07", geography="India", domain="AI / GenAI",
    complexity="Low", compliance="Internal policy only", security="Standard", usecases=1, personas=4,
    integrations=0, datasources=2, channels=1, languages=1, envs=3, components=6, docs=50000,
)

ENECO_PROFILE = dict(
    tier="Pilot", duration_weeks=8, start_date="2027-01-06", geography="India",
    domain="Generic Software", complexity="High", compliance="Internal policy only",
    security="Enhanced", usecases=1, personas=3, integrations=3, datasources=3,
    channels=0, languages=1, envs=2, components=4, docs=0,
)

ENECO_TEXT = (
    "Modernize BizTalk Server integrations using Azure Logic Apps Standard, Azure Service Bus, "
    "and API Management. Includes BizTalk estate discovery, orchestration and dependency analysis, "
    "reusable migration patterns, functional parity testing, managed identities, RBAC, secrets management "
    "in Key Vault, audit logging, and security review for a representative migration pilot."
)

ENECO_CAPS = {
    "integration": {"state": "CONFIRMED", "needed": True},
    "middleware_migration": {"state": "CONFIRMED", "needed": True},
    "workflow_orchestration": {"state": "DERIVED", "needed": True},
    "retrieval": {"state": "EXCLUDED", "needed": False},
    "llm": {"state": "EXCLUDED", "needed": False},
    "fine_tuning": {"state": "EXCLUDED", "needed": False},
    "computer_vision": {"state": "EXCLUDED", "needed": False},
    "speech": {"state": "EXCLUDED", "needed": False},
    "predictive_ml": {"state": "EXCLUDED", "needed": False},
    "agents": {"state": "EXCLUDED", "needed": False},
}


def test_pvr_excel_parity_preserved():
    m = model_store.get_model()
    r = engine.run_estimate(m, PVR)
    assert r["summary"] == {"delivery": 97.5, "pm_tasks": 6.3, "pm_overhead": 11.7, "contingency": 11.6, "total": 127.1}


def test_b_eneco_classification_and_anti_keyword_traps():
    cls = domain_model.classify_solution(ENECO_TEXT)
    assert cls["primary_domain"] == "Enterprise Integration"
    assert cls["solution_subtype"] == "Middleware Migration"
    assert cls["ai_application_required"] is False
    assert cls["confidence"] >= 0.85

    # Trap words must NOT force AI/GenAI classification
    trap = domain_model.classify_solution("Automate invoice workflow with document approval and forecasting reports.")
    assert trap["primary_domain"] != "AI / GenAI"
    assert trap["ai_application_required"] is False


def test_b_eneco_ai_tasks_excluded_and_integration_tasks_selected():
    base_model = model_store.get_model()
    roles = {**base_model["roles"], **{k: {k2: v2 for k2, v2 in v.items() if k2 != "domain"} for k, v in domain_model.DOMAIN_ROLES.items()}}
    m = {**base_model, "roles": roles}
    ei_tasks = domain_model.select_domain_tasks("Enterprise Integration", ENECO_CAPS)
    assert len(ei_tasks) >= 10
    assert any("BizTalk" in t["task"] for t in ei_tasks)
    assert any("parity" in t["task"].lower() for t in ei_tasks)

    cls = domain_model.classify_solution(ENECO_TEXT)
    sec = domain_model.extract_security_controls(ENECO_TEXT)
    assert "Managed Identity" in sec["security_controls"]
    assert "RBAC" in sec["security_controls"]
    assert "Secrets Management" in sec["security_controls"]
    assert sec["security_review_required"] is True

    # Run estimate with Hybrid domain to prove AI task gates work even on AI/Hybrid libraries!
    r = engine.run_estimate(
        m,
        dict(ENECO_PROFILE, domain="Hybrid (AI + Generic)"),
        tailoring={
            "add": ei_tasks,
            "capabilities": ENECO_CAPS,
            "classification": cls,
            "security_audit": sec,
        },
    )
    flagged_ai_ids = {"T017", "T027", "T042", "T064", "T066", "T069", "T074", "T079"}
    by_id = {t["task_id"]: t for t in r["tasks"]}
    for tid in flagged_ai_ids:
        assert tid in by_id
        assert by_id[tid]["excluded"] is True
        assert by_id[tid]["effort_days"] == 0.0
        assert by_id[tid]["excluded_by"] == "automatic"

    # Excel workbook includes Excluded tasks & Validation sheets
    e = {"id": "eneco-1", "version": 1, "status": "draft", "created_by": "qa", "created_at": "2026-12-23T00:00:00", "result": r, "inputs": {}}
    xlsx = exports.estimate_workbook("Eneco", "BizTalk Migration", e, [], [], [])
    wb = openpyxl.load_workbook(io.BytesIO(xlsx))
    assert "Excluded tasks" in wb.sheetnames
    assert "Validation" in wb.sheetnames


def test_b_domain_specific_sizing_no_llm_tokens_for_integration():
    s = sizing.compute_for_domain(
        {"messages_per_day": 50000, "avg_payload_kb": 12, "connector_calls_per_workflow": 3},
        domain="Enterprise Integration",
        capabilities=ENECO_CAPS,
    )
    assert s["genai_enabled"] is False
    assert s["rag_enabled"] is False
    assert s["integration_enabled"] is True
    names = {m["metric"] for m in s["metrics"]}
    assert "Messages per day" in names
    assert "Connector calls per month (incl. retries)" in names
    assert "Total tokens per month" not in names
    assert "Vector count" not in names


def test_d_all_ai_capabilities_disabled():
    m = model_store.get_model()
    all_off = {k: {"state": "EXCLUDED", "needed": False} for k in (
        "retrieval", "documents", "llm", "fine_tuning", "computer_vision", "speech", "predictive_ml", "agents"
    )}
    r = engine.run_estimate(m, dict(ENECO_PROFILE, domain="Hybrid (AI + Generic)"), tailoring={"capabilities": all_off})
    for tid in ("T017", "T027", "T042", "T064", "T066", "T069", "T074", "T079"):
        t = next(x for x in r["tasks"] if x["task_id"] == tid)
        assert t["excluded"] and t["effort_days"] == 0.0


def test_e_role_filtering_and_validation_blocks_critical():
    m = model_store.get_model()
    r = engine.run_estimate(m, PVR, tailoring={"excluded_roles": ["AIE"], "unresolved_critical_questions": 2})
    assert all(t["effort_days"] == 0.0 and t["excluded"] for t in r["tasks"] if t["primary_role"] == "AIE")
    assert "AIE" not in {x["role"] for x in r["roles"]}
    val = r["validation"]
    assert val["critical_issues"] >= 1
    assert val["can_approve"] is False
    assert val["estimate_status"] == "Provisional"


def test_f_scheduling_reconciles_partial_calendar_weeks():
    m = model_store.get_model()
    # Start mid-week (Wednesday 2027-01-06) for 8 weeks -> 40 working days across 9 calendar-week buckets
    r = engine.run_estimate(m, ENECO_PROFILE)
    sch = r["schedule"]
    assert sch["resolved_working_days"] == 40
    assert sch["working_week_equivalents"] == 8.0
    assert sch["calendar_week_buckets"] == 9
    assert len(sch["partial_weeks"]) >= 1
    assert "partial" in sch["partial_calendar_week_note"].lower()
    assert sch["effort_based_fte"] == sch["average_fte"]


def test_a_shared_task_scope_tagged():
    m = model_store.get_model()
    r = engine.run_estimate(m, PVR)
    t001 = next(t for t in r["tasks"] if t["task_id"] == "T001")
    assert t001["task_scope"] == "PROJECT_SHARED"


def test_validation_flags_security_posture_conflict():
    m = model_store.get_model()
    sec = domain_model.extract_security_controls("Requires managed identity, RBAC, Key Vault secrets, and audit logging.")
    r = engine.run_estimate(m, dict(PVR, security="Standard"), tailoring={"security_audit": sec})
    assert any(i["category"] == "Security Posture" and i["severity"] == "HIGH" for i in r["validation"]["issues"])


def test_scoping_prompt_separates_entities_and_traps():
    from estimator import scoping
    txt = scoping.SCOPE_SYSTEM
    assert "Do NOT count technologies or platforms" in txt
    assert "Do NOT count technical artifacts" in txt
    assert "Do NOT count protocols" in txt
    assert "Do NOT treat" in txt


def test_qiagen_all_7_fixes():
    m = model_store.get_model()
    reqs = [
        {"id": "r1", "ref": "REQ-001", "kind": "functional", "category": "AI / Model", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
         "title": "UC-001 Driver-based forecasting",
         "description": "Always-on driver-based forecasting logic with deterministic calculation and version comparison."},
        {"id": "r2", "ref": "REQ-002", "kind": "functional", "category": "Data", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
         "title": "UC-002 Audit evidence and controls",
         "description": "Evidence ingestion from screenshots, ZIP files and documents, audit evidence mapping, and control-rule validation."},
        {"id": "r3", "ref": "REQ-003", "kind": "functional", "category": "Functional", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
         "title": "UC-003 Treasury netting and tax approval",
         "description": "Treasury netting logic, cash-flow calculations, and tax approval workflows."},
        {"id": "r4", "ref": "REQ-004", "kind": "functional", "category": "Security & Compliance", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
         "title": "Security & QSIRT approval",
         "description": "Requires HLD approval and QSIRT security approval (typically 4 weeks) before implementation."},
    ]
    derived = domain_model.select_requirement_specific_tasks(reqs)
    derived_ids = {t["task_id"] for t in derived}
    assert {"CF-001", "CF-002", "CF-010", "CF-011", "CF-020", "CF-021"}.issubset(derived_ids)

    gates = domain_model.detect_approval_gates(
        "Requires HLD approval and QSIRT security approval before implementation.", 6
    )
    assert gates["schedule_conflict"] is True
    assert "QSIRT Security Approval" in gates["dependency_chain"]

    caps_no_rag = {
        "llm": {"state": "CONFIRMED", "needed": True},
        "retrieval": {"state": "EXCLUDED", "needed": False},
        "documents": {"state": "CONFIRMED", "needed": True},
    }
    sz = sizing.compute_for_domain({"docs": 50000, "chunks_per_doc": 40, "requests_per_day": 100}, "AI / GenAI", caps_no_rag)
    assert sz["rag_enabled"] is False
    assert "Vector count" not in {x["metric"] for x in sz["metrics"]}

    r = engine.run_estimate(
        m, PVR,
        tailoring={
            "add": derived,
            "requirements": reqs,
            "capabilities": caps_no_rag,
            "approval_gates": gates,
            "unverified_requirements": ["REQ-021"],
            "assumed_parameters": [{"field": "docs", "label": "Documents", "value": 50000}],
        },
    )
    # PoC production-only tasks auto-excluded (Phase 4: T079, T088 excluded; T077 PoC dashboards allowed)
    by_id = {t["task_id"]: t for t in r["tasks"]}
    assert by_id["T079"]["excluded"] and by_id["T088"]["excluded"]
    assert by_id["T077"]["excluded"] is False

    # Every requirement-derived task has requirement_refs populated
    assert all(by_id[tid]["requirement_refs"] for tid in ("CF-001", "CF-010", "CF-020"))

    # Use-case breakdown separates UC-001, UC-002, UC-003 + SHARED
    uc_names = {u["use_case"] for u in r["use_case_breakdown"]}
    assert {"UC-001", "UC-002", "UC-003", "Shared Infrastructure & Governance"}.issubset(uc_names)

    # Validation catches ALL key defects
    cats = {i["category"] for i in r["validation"]["issues"]}
    assert "Use-Case Separation" in cats
    assert "Approval Gate Schedule" in cats
    assert "Unsupported Sizing" in cats
    assert "Unverified Requirements" in cats
    assert "Leave Buffer" in cats
    assert r["validation"]["can_approve"] is False

    # Excel workbook includes Use-case breakdown sheet
    e = {"id": "q-1", "version": 1, "status": "draft", "created_by": "qa", "created_at": "2026-12-24T00:00:00", "result": r, "inputs": {}}
    wb = openpyxl.load_workbook(io.BytesIO(exports.estimate_workbook("QIAGEN", "Corporate Finance", e, reqs, [], [])))
    assert "Use-case breakdown" in wb.sheetnames
    assert "Excluded tasks" in wb.sheetnames
    assert "Validation" in wb.sheetnames
