"""Comprehensive 60-check enterprise regression suite (Section 28) covering:
- Reference formulas & coefficients (TEST 01-02, 50-51)
- EffectiveProjectConfig & unified task selection/validation (TEST 03-04)
- Specific task rules T008, T020, T032, T034, T053, T054 (TEST 05-10)
- Requirement ownership & split idempotency (TEST 11-17, 46)
- Traceability, coverage & duplicate prevention (TEST 18-20)
- Deliverable-based shared-effort deduplication & partial reuse (TEST 21-30, 59-60)
- Consolidation isolation, validation propagation, schedule, capacity, sizing, Eneco & exports (TEST 31-58)
"""
from __future__ import annotations

import importlib
import io
from openpyxl import load_workbook

from estimator import domain_model, effective_config, engine, exports, model_store, sizing

PVR = dict(
    tier="PoC", duration_weeks=6, start_date="2026-12-07", geography="India", domain="AI / GenAI",
    complexity="Low", compliance="Internal policy only", security="Standard", usecases=1, personas=4,
    integrations=0, datasources=2, channels=1, languages=1, envs=3, components=6, docs=50000,
)

QIAGEN_REQS = [
    {"id": "r1", "ref": "REQ-001", "kind": "functional", "category": "AI / Model", "priority": "Must", "status": "open", "confidence": 0.7, "rubric": {}, "source_verified": 1,
     "title": "UC-001 Always-On Driver-Based Forecasting",
     "description": "Driver-based forecasting logic, version bridge comparison, exception thresholds, Corporate Controlling approval, and forecast traceability."},
    {"id": "r2", "ref": "REQ-002", "kind": "functional", "category": "Data", "priority": "Must", "status": "open", "confidence": 0.7, "rubric": {}, "source_verified": 1,
     "title": "UC-002 Audit Evidence Intelligence",
     "description": "Multi-format audit evidence ingestion from screenshots and ZIP files, document parsing, metadata taxonomy, control-rule validation, workpaper linking, and two-step sign-off."},
    {"id": "r3", "ref": "REQ-003", "kind": "functional", "category": "Functional", "priority": "Must", "status": "open", "confidence": 0.7, "rubric": {}, "source_verified": 1,
     "title": "UC-003 Intercompany Liquidity and Netting",
     "description": "Entity balance ingestion, currency-specific netting, intercompany matching, funding proposals, tax clearance, and no-payment-initiation controls."},
    {"id": "r4", "ref": "REQ-004", "kind": "functional", "category": "Security & Compliance", "priority": "Must", "status": "open", "confidence": 0.7, "rubric": {}, "source_verified": 1,
     "title": "Shared Security & QSIRT Approval",
     "description": "Managed identity, RBAC, audit logging, HLD approval, and QSIRT security approval (typically 4 weeks)."},
]


def test_01_02_50_51_reference_formulas_and_pvr_parity():
    m = model_store.get_model()
    assert len(m["tasks"]) == 98
    assert len(m["phases"]) == 18
    assert len(m["roles"]) == 12
    assert m["config"]["hours_per_day"] == 9
    assert m["config"]["pm_overhead"] == 0.12
    assert m["config"]["contingency"] == 0.10
    r = engine.run_estimate(m, PVR)
    assert r["summary"] == {"delivery": 97.5, "pm_tasks": 6.3, "pm_overhead": 11.7, "contingency": 11.6, "total": 127.1}


def test_03_04_effective_config_and_unified_evaluator():
    m = model_store.get_model()
    cfg = effective_config.build_effective_config(
        project_id="p1", profile=PVR,
        scope={"capabilities": {"llm": {"state": "CONFIRMED", "needed": True}, "fine_tuning": {"state": "PROPOSED", "needed": True, "user_approved": False}}},
        requirements=QIAGEN_REQS,
        mode=effective_config.MODE_PROJECT_ESTIMATION,
    )
    assert cfg["capabilities"]["fine_tuning"]["needed"] is False
    r = engine.run_estimate(m, PVR, tailoring={"effective_config": cfg, "requirements": QIAGEN_REQS})
    assert r["effective_config"]["config_hash"] == cfg["config_hash"]
    # Task selection and validation use identical evaluator: zero VAL-TASK-001 mismatches
    assert not any(i["issue_id"] == "VAL-TASK-001" for i in r["validation"]["issues"])


def test_05_06_07_08_integration_and_ui_rules():
    m = model_store.get_model()
    # Enterprise integration without LLM must still allow T020 and T054
    cfg_int = effective_config.build_effective_config(
        profile=dict(PVR, integrations=3, channels=0),
        scope={"capabilities": {"integration": {"state": "CONFIRMED", "needed": True}, "llm": {"state": "EXCLUDED", "needed": False}}},
        mode=effective_config.MODE_PROJECT_ESTIMATION,
    )
    r_int = engine.run_estimate(m, dict(PVR, integrations=3, channels=0), tailoring={"effective_config": cfg_int})
    by_id = {t["task_id"]: t for t in r_int["tasks"]}
    assert by_id["T020"]["excluded"] is False
    assert by_id["T054"]["excluded"] is False
    # Backend-only (channels=0, no UI capability/req) excludes T053
    assert by_id["T053"]["excluded"] is True

    # UI enabled includes T053
    cfg_ui = effective_config.build_effective_config(
        profile=dict(PVR, channels=2),
        scope={"capabilities": {"user_interface": {"state": "CONFIRMED", "needed": True}}},
        mode=effective_config.MODE_PROJECT_ESTIMATION,
    )
    r_ui = engine.run_estimate(m, dict(PVR, channels=2), tailoring={"effective_config": cfg_ui})
    assert {t["task_id"]: t for t in r_ui["tasks"]}["T053"]["excluded"] is False


def test_09_10_uc002_document_parsing_vs_text_only():
    m = model_store.get_model()
    cfg_doc = effective_config.build_effective_config(
        profile=PVR,
        scope={"capabilities": {"documents": {"state": "CONFIRMED", "needed": True}, "retrieval": {"state": "EXCLUDED", "needed": False}}},
        requirements=[QIAGEN_REQS[1]],
        mode=effective_config.MODE_PROJECT_ESTIMATION,
    )
    r_doc = engine.run_estimate(m, PVR, tailoring={"effective_config": cfg_doc, "requirements": [QIAGEN_REQS[1]]})
    by_id = {t["task_id"]: t for t in r_doc["tasks"]}
    assert by_id["T032"]["excluded"] is False
    assert by_id["T034"]["excluded"] is False

    # Text-only / CSV-only skips OCR/layout parsing T032
    txt_req = [{"id": "t1", "ref": "REQ-T1", "kind": "functional", "title": "CSV ingestion", "description": "Ingest text-only CSV only structured SQL data"}]
    r_txt = engine.run_estimate(m, PVR, tailoring={"effective_config": cfg_doc, "requirements": txt_req})
    assert {t["task_id"]: t for t in r_txt["tasks"]}["T032"]["excluded"] is True


def test_11_12_13_14_17_requirement_ownership_no_leakage():
    reqs = QIAGEN_REQS + [
        {"id": "r35", "ref": "REQ-035", "kind": "functional", "title": "Intercompany settlement", "description": "Treasury netting and intercompany matching"},
        {"id": "r39", "ref": "REQ-039", "kind": "functional", "title": "Tax clearance", "description": "Tax clearance and treasury approval"},
        {"id": "rm", "ref": "REQ-MAN", "kind": "functional", "title": "Manual item", "description": "Custom item",
         "rubric": {"_ownership": {"scope": "USE_CASE_SPECIFIC", "primary_use_case_id": "UC-001", "applicable_use_case_ids": ["UC-001"]}}},
    ]
    own = {x["requirement_id"]: x for x in domain_model.classify_requirement_ownership(reqs, ["UC-001", "UC-002", "UC-003"])}
    assert own["REQ-035"]["primary_use_case_id"] == "UC-003"
    assert own["REQ-039"]["primary_use_case_id"] == "UC-003"
    assert own["REQ-MAN"]["primary_use_case_id"] == "UC-001"
    assert own["REQ-004"]["scope"] == "PROJECT_SHARED"


def test_15_16_46_split_idempotency_and_no_resplit(tmp_path, monkeypatch):
    from estimator import api, store
    monkeypatch.setenv("ESTIMATOR_DATA_DIR", str(tmp_path))
    importlib.reload(store)
    store.init()
    user = store.register("admin_split", "12345678", "Admin", role="ADMIN")["user"]
    c = store.create_client(user, "QIAGEN Split Idem")["id"]
    p = store.create_project(user, c, "Corporate Finance")
    store.update_project(p, intake_text="QIAGEN PoC with UC-001, UC-002, UC-003 and QSIRT approval.",
                         profile_json={**{k: {"value": v, "source": "architect"} for k, v in PVR.items()},
                                       "_scope": {"enabled": True, "capabilities": {"llm": {"state": "CONFIRMED", "needed": True}},
                                                  "lists": {"use_cases": ["UC-001", "UC-002", "UC-003"]}}})
    for r in QIAGEN_REQS:
        rid = store.add_requirement(p, r)
        store.update_requirement(p, rid, status="open", confidence=0.8, source_verified=1)
    api.create_estimate(quick=1, s=p)

    first = api.split_use_cases(s=p, user=user)
    second = api.split_use_cases(s=p, user=user)
    assert len(first["created"]) == 3
    assert second.get("reused") is True
    assert [x["project_id"] for x in first["created"]] == [x["project_id"] for x in second["created"]]
    # Already-split child must NOT show multi-use-case breakdown
    cs = store.scope_for(user, c, first["created"][0]["project_id"])
    cest = store.get_estimate(cs, store.list_estimates(cs)[0]["id"])["result"]
    assert cest["use_case_breakdown"] == []


def test_18_19_20_traceability_coverage_and_duplicates():
    m = model_store.get_model()
    adds = domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="forecasting")
    r = engine.run_estimate(m, PVR, tailoring={"add": adds, "requirements": QIAGEN_REQS, "owner_capability": "forecasting"})
    active = [t for t in r["tasks"] if not t["excluded"] and t["effort_days"] > 0]
    for t in active:
        if str(t["task_id"]).startswith("CF-") or t["phase"] == "P18":
            assert t["requirement_refs"]
    # Duplicate task detection
    r_dup = engine.run_estimate(m, PVR, tailoring={"add": adds + adds, "requirements": QIAGEN_REQS})
    assert any(i["issue_id"] == "VAL-DUPLICATE-001" for i in r_dup["validation"]["issues"])


def test_21_to_30_59_60_deliverable_dedup_partial_reuse_and_recalc(tmp_path, monkeypatch):
    from estimator import api, store
    monkeypatch.setenv("ESTIMATOR_DATA_DIR", str(tmp_path))
    importlib.reload(store)
    store.init()
    user = store.register("admin_deliv", "12345678", "Admin", role="ADMIN")["user"]
    c = store.create_client(user, "QIAGEN Deliv Test")["id"]
    gid = "grp-1"
    for uname, cap in [("UC-001", "forecasting"), ("UC-002", "evidence_processing"), ("UC-003", "treasury")]:
        cp = store.create_project(user, c, uname)
        prof = {k: {"value": v, "source": "architect"} for k, v in PVR.items()}
        prof["_consolidation_group_id"] = {"value": gid, "source": "system"}
        prof["_parent_project_id"] = {"value": gid, "source": "system"}
        prof["_owner_capability"] = {"value": cap, "source": "system"}
        store.update_project(cp, profile_json=prof)
        api.create_estimate(quick=1, s=cp)

    cons1 = api._build_consolidated(user, c)
    audit1 = {x["task_id"]: x for x in cons1["deduplication_audit"]}
    # T001 fully shared -> counted once; T002/T003 unresolved -> removed_effort == 0.0 (gross retained!)
    assert audit1["T001"]["reuse_classification"] == "FULLY_SHARED"
    assert audit1["T001"]["removed_effort"] > 0
    assert audit1["T002"]["reuse_classification"] == "UNRESOLVED"
    assert audit1["T002"]["removed_effort"] == 0.0
    assert audit1["T013"]["reuse_classification"] == "NOT_SHARED"
    assert audit1["T013"]["removed_effort"] == 0.0

    # Approve partial reuse for T002 and verify persistence & invariant Gross == Retained + Removed
    store.set_client_meta(c, {"reuse_overrides": {
        "T002": {"reuse_status": "PARTIALLY_SHARED", "shared_effort": 4.0, "use_case_specific_effort": 3.0, "approved": True}
    }})
    cons2 = api._build_consolidated(user, c)
    audit2 = {x["task_id"]: x for x in cons2["deduplication_audit"]}
    assert audit2["T002"]["reuse_classification"] == "PARTIALLY_SHARED"
    assert audit2["T002"]["retained_effort"] == 7.0
    assert audit2["T002"]["removed_effort"] > 0
    for da in cons2["deduplication_audit"]:
        assert da["removed_effort"] >= 0
        assert abs(da["gross_effort"] - (da["retained_effort"] + da["removed_effort"])) < 0.05
    # Recalculated PM overhead & contingency & 9h/PD hours
    sm = cons2["summary"]
    assert sm["pm_overhead"] == engine.xround(sm["delivery"] * 0.12, 1)
    assert sm["contingency"] == engine.xround((sm["delivery"] + sm["pm_tasks"] + sm["pm_overhead"]) * 0.10, 1)
    assert cons2["effort_hours"] == engine.xround(sm["total"] * 9, 0)


def test_31_to_47_55_58_consolidation_validation_schedule_and_exports(tmp_path, monkeypatch):
    from estimator import api, store
    monkeypatch.setenv("ESTIMATOR_DATA_DIR", str(tmp_path))
    importlib.reload(store)
    store.init()
    user = store.register("admin_full", "12345678", "Admin", role="ADMIN")["user"]
    c = store.create_client(user, "QIAGEN Full Cons")["id"]
    use_p = store.create_project(user, c, "use")
    store.update_project(use_p, profile_json={k: {"value": v, "source": "architect"} for k, v in PVR.items()})
    api.create_estimate(quick=1, s=use_p)

    gid = "grp-main"
    for uname, cap in [("UC-001", "forecasting"), ("UC-002", "evidence_processing"), ("UC-003", "treasury")]:
        cp = store.create_project(user, c, uname)
        prof = {k: {"value": v, "source": "architect"} for k, v in PVR.items()}
        prof["_consolidation_group_id"] = {"value": gid, "source": "system"}
        prof["_parent_project_id"] = {"value": gid, "source": "system"}
        prof["_owner_capability"] = {"value": cap, "source": "system"}
        store.update_project(cp, intake_text="Requires QSIRT security approval (typically 4 weeks).", profile_json=prof)
        api.create_estimate(quick=1, s=cp)

    cons = api._build_consolidated(user, c)
    assert "use" in [e["name"] for e in cons["excluded_projects"]]
    assert len(cons["validation_issues"]) > 0
    assert cons["validation_status"] in ("BLOCKED", "PROVISIONAL")
    assert all(rl["status"] == "UNVERIFIED" for rl in cons["resource_loading"])

    # Phase dates vary across phases (not identical start/end for all phases)
    spans = {(p["start_date"], p["end_date"]) for p in cons["phases"]}
    assert len(spans) >= 2

    # 15-sheet consolidated workbook opens cleanly
    resp = api.client_consolidated_xlsx(c, user=user)
    wb = load_workbook(io.BytesIO(resp.body))
    assert len(wb.sheetnames) == 15
    assert "Validation" in wb.sheetnames and wb["Validation"].max_row > 1
    assert "Deduplication Audit" in wb.sheetnames and "Reconciliation" in wb.sheetnames


def test_48_49_eneco_integration_no_genai_or_vector_sizing():
    text = "Modernize BizTalk Server integrations to Azure Logic Apps Standard, Service Bus, API Management. Representative pilot."
    cls = domain_model.classify_solution(text)
    assert cls["primary_domain"] == "Enterprise Integration"
    caps = {"integration": {"state": "CONFIRMED", "needed": True}, "middleware_migration": {"state": "CONFIRMED", "needed": True},
            "workflow_orchestration": {"state": "DERIVED", "needed": True}, "llm": {"state": "EXCLUDED", "needed": False}, "retrieval": {"state": "EXCLUDED", "needed": False}}
    m = model_store.get_model()
    r = engine.run_estimate(m, dict(PVR, tier="Pilot", duration_weeks=8, domain="Hybrid (AI + Generic)"),
                            tailoring={"add": domain_model.select_domain_tasks(cls["primary_domain"], caps),
                                       "capabilities": caps, "classification": cls, "mode": effective_config.MODE_PROJECT_ESTIMATION})
    active_ids = {t["task_id"] for t in r["tasks"] if not t["excluded"]}
    assert not (active_ids & {"T033", "T035", "T038", "T043", "T049", "T050", "T051"})
    sz = sizing.compute_for_domain({"messages_per_day": 5000}, cls["primary_domain"], caps)
    assert sz["genai_enabled"] is False and sz["rag_enabled"] is False and sz["integration_enabled"] is True


def test_52_req036_req044_req023_ownership_and_uc003_req042_ai_resolution():
    reqs = QIAGEN_REQS + [
        {"id": "r36", "ref": "REQ-036", "kind": "functional", "title": "Calculate Positions per Entity and Currency", "description": "Calculate cash positions per entity and currency."},
        {"id": "r44", "ref": "REQ-044", "kind": "functional", "title": "Handle Personal Data in Audit Evidence", "description": "Protect personal data in audit evidence uploads."},
        {"id": "r23", "ref": "REQ-023", "kind": "functional", "title": "Forecasting controls", "description": "Driver-based forecasting control thresholds."},
        {"id": "r42", "ref": "REQ-042", "kind": "functional", "title": "AI Support for Liquidity Forecasting and Explanations", "description": "Provide AI support for liquidity forecasting, plain-language explanations, and unusual-submission detection."},
    ]
    own = {x["requirement_id"]: x for x in domain_model.classify_requirement_ownership(reqs, ["UC-001", "UC-002", "UC-003"])}
    assert own["REQ-036"]["primary_use_case_id"] == "UC-003"
    assert own["REQ-044"]["primary_use_case_id"] == "UC-002"
    assert own["REQ-023"]["primary_use_case_id"] == "UC-001"
    # UC-003 REQ-042 must derive LLM/Predictive ML rather than silently dropping AI
    cfg_uc3 = effective_config.build_effective_config(
        profile=PVR, requirements=[QIAGEN_REQS[2], reqs[-1]], mode=effective_config.MODE_PROJECT_ESTIMATION,
    )
    assert cfg_uc3["capabilities"]["llm"]["needed"] is True
    assert cfg_uc3["capabilities"]["predictive_ml"]["needed"] is True


def test_53_no_final_week_fte_compression_and_zero_blank_refs():
    m = model_store.get_model()
    gates = domain_model.detect_approval_gates("Requires HLD approval and QSIRT security approval (typically 4 weeks).", 6)
    cfg = effective_config.build_effective_config(
        profile=dict(PVR, channels=1, integrations=2),
        scope={"capabilities": {"llm": {"state": "CONFIRMED", "needed": True}, "user_interface": {"state": "CONFIRMED", "needed": True}, "integration": {"state": "CONFIRMED", "needed": True}}},
        requirements=QIAGEN_REQS,
        mode=effective_config.MODE_PROJECT_ESTIMATION,
    )
    r = engine.run_estimate(m, dict(PVR, channels=1, integrations=2), tailoring={"effective_config": cfg, "requirements": QIAGEN_REQS, "approval_gates": gates})
    # No final-week 17.5/32.5/48 FTE compression spike!
    max_fte = max((max(rl["weekly_fte"]) for rl in r["schedule"]["role_loading"] if rl["weekly_fte"]), default=0.0)
    assert max_fte <= 3.0, f"Unexpected final-week FTE spike: {max_fte}"
    # Zero blank requirement_refs on active tasks (including T010, T042, T045, T047, T048, T074, T080, T092)
    active = [t for t in r["tasks"] if not t["excluded"] and t["effort_days"] > 0]
    blanks = [t["task_id"] for t in active if not t["requirement_refs"]]
    assert not blanks, f"Blank requirement_refs on active tasks: {blanks}"


def test_54_excluded_use_project_absent_from_all_consolidated_sheets_and_pm_reconciles(tmp_path, monkeypatch):
    from estimator import api, store
    monkeypatch.setenv("ESTIMATOR_DATA_DIR", str(tmp_path))
    importlib.reload(store)
    store.init()
    user = store.register("admin_iso2", "12345678", "Admin", role="ADMIN")["user"]
    c = store.create_client(user, "QIAGEN Isolation2")["id"]
    use_p = store.create_project(user, c, "use")
    store.update_project(use_p, profile_json={k: {"value": v, "source": "architect"} for k, v in PVR.items()})
    rid_u = store.add_requirement(use_p, {"ref": "REQ-USE-ONLY", "title": "Unrelated use req", "description": "Unrelated", "category": "Functional", "priority": "Must"})
    store.update_requirement(use_p, rid_u, status="open", confidence=0.5, source_verified=0)
    api.create_estimate(quick=1, s=use_p)

    gid = "grp-iso2"
    for uname, cap in [("UC-001", "forecasting"), ("UC-002", "evidence_processing"), ("UC-003", "treasury")]:
        cp = store.create_project(user, c, uname)
        prof = {k: {"value": v, "source": "architect"} for k, v in PVR.items()}
        prof["_consolidation_group_id"] = {"value": gid, "source": "system"}
        prof["_parent_project_id"] = {"value": gid, "source": "system"}
        prof["_owner_capability"] = {"value": cap, "source": "system"}
        store.update_project(cp, profile_json=prof)
        api.create_estimate(quick=1, s=cp)

    cons = api._build_consolidated(user, c)
    assert all(x["use_case_id"] != "use" for x in cons["validation_issues"])
    assert all(x["use_case"] != "use" for x in cons["requirement_ownership"])
    assert all(x["use_case"] != "use" for x in cons["excluded_tasks"])
    assert all(x["use_case"] != "use" for x in cons["sizing_assumptions"])
    pmr = cons["pm_reconciliation"]
    assert pmr["pm_total_effort"] == engine.xround(pmr["pm_task_effort"] + pmr["pm_overhead_effort"], 1)
    assert abs(pmr["pre_contingency_base"] + pmr["contingency"] - pmr["consolidated_total"]) <= 0.1
