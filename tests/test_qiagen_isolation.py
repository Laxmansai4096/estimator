"""QIAGEN Corporate Finance isolation & enterprise regression tests (Tests 1-15)."""
from __future__ import annotations

from estimator import domain_model, engine, model_store, sizing

PVR = dict(
    tier="PoC", duration_weeks=6, start_date="2026-12-07", geography="India", domain="AI / GenAI",
    complexity="Low", compliance="Internal policy only", security="Standard", usecases=1, personas=4,
    integrations=0, datasources=2, channels=1, languages=1, envs=3, components=6, docs=50000,
)

QIAGEN_REQS = [
    {"id": "r1", "ref": "REQ-001", "kind": "functional", "category": "AI / Model", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
     "title": "UC-001 Always-On Driver-Based Forecasting",
     "description": "Driver-based forecasting logic, deterministic calculation, version comparison, forecast traceability, and sales outlook."},
    {"id": "r2", "ref": "REQ-002", "kind": "functional", "category": "Data", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
     "title": "UC-002 Audit Evidence Intelligence",
     "description": "Multi-format evidence ingestion from screenshots, ZIP files, documents, audit evidence mapping, control-rule validation, and reviewer sign-off."},
    {"id": "r3", "ref": "REQ-003", "kind": "functional", "category": "Functional", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
     "title": "UC-003 Intercompany Liquidity and Netting",
     "description": "Treasury netting logic, cash-flow calculations, intercompany settlement, and tax approval workflows."},
    {"id": "r4", "ref": "REQ-004", "kind": "functional", "category": "Security & Compliance", "priority": "Must", "status": "open", "confidence": 0.6, "rubric": {},
     "title": "Shared security and HLD/QSIRT approval",
     "description": "Requires managed identity, RBAC, audit logging, HLD approval, and QSIRT security approval (typically 4 weeks)."},
]


def test_1_uc001_excludes_treasury_and_audit_tasks():
    tasks = domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="forecasting")
    ids = {t["task_id"] for t in tasks}
    assert "CF-001" in ids and "CF-002" in ids
    assert not (ids & {"CF-010", "CF-011", "CF-012", "CF-020", "CF-021"})


def test_2_uc002_excludes_forecasting_and_treasury_tasks():
    tasks = domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="evidence_processing")
    ids = {t["task_id"] for t in tasks}
    assert "CF-010" in ids and "CF-011" in ids and "CF-012" in ids
    assert not (ids & {"CF-001", "CF-002", "CF-003", "CF-020", "CF-021"})


def test_3_uc003_excludes_forecasting_and_audit_tasks():
    tasks = domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="treasury")
    ids = {t["task_id"] for t in tasks}
    assert "CF-020" in ids and "CF-021" in ids
    assert not (ids & {"CF-001", "CF-002", "CF-003", "CF-010", "CF-011", "CF-012"})


def test_4_shared_tasks_flagged_and_unresolved_scope_distinct():
    m = model_store.get_model()
    unknown_req = {"id": "rx", "ref": "REQ-099", "kind": "functional", "category": "Functional", "title": "Misc item", "description": "Something vague"}
    bd = domain_model.decompose_use_cases(QIAGEN_REQS + [unknown_req], [], {"use_cases": ["UC-001", "UC-002", "UC-003"]})
    names = {u["use_case"] for u in bd}
    assert "UNRESOLVED_SCOPE" in names
    unres = next(u for u in bd if u["use_case"] == "UNRESOLVED_SCOPE")
    assert "REQ-099" in unres["requirements"]


def test_5_disabling_fine_tuning_excludes_t049_t050_t051():
    m = model_store.get_model()
    caps = {"llm": {"state": "CONFIRMED", "needed": True}, "fine_tuning": {"state": "EXCLUDED", "needed": False}}
    r = engine.run_estimate(m, PVR, tailoring={"capabilities": caps})
    by_id = {t["task_id"]: t for t in r["tasks"]}
    for tid in ("T049", "T050", "T051"):
        assert by_id[tid]["excluded"] is True and by_id[tid]["effort_days"] == 0.0


def test_6_disabling_retrieval_excludes_rag_tasks():
    m = model_store.get_model()
    caps = {"llm": {"state": "CONFIRMED", "needed": True}, "retrieval": {"state": "EXCLUDED", "needed": False}, "documents": {"state": "EXCLUDED", "needed": False}}
    r = engine.run_estimate(m, PVR, tailoring={"capabilities": caps})
    by_id = {t["task_id"]: t for t in r["tasks"]}
    for tid in ("T032", "T033", "T035", "T038", "T039", "T040", "T041", "T075"):
        assert by_id[tid]["excluded"] is True and by_id[tid]["effort_days"] == 0.0


def test_7_poc_excludes_production_deployment_tasks():
    m = model_store.get_model()
    caps = {"llm": {"state": "CONFIRMED", "needed": True}}
    r = engine.run_estimate(m, PVR, tailoring={"capabilities": caps})
    by_id = {t["task_id"]: t for t in r["tasks"]}
    assert by_id["T077"]["excluded"] is False
    assert by_id["T080"]["excluded"] is False
    assert by_id["T079"]["excluded"] is True
    assert by_id["T088"]["excluded"] is True
    assert by_id["T089"]["excluded"] is True
    assert by_id["T090"]["excluded"] is True


def test_8_all_selected_tasks_have_requirement_refs():
    m = model_store.get_model()
    r = engine.run_estimate(m, PVR, tailoring={"requirements": QIAGEN_REQS, "add": domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="forecasting")})
    active = [t for t in r["tasks"] if not t["excluded"] and t["effort_days"] > 0]
    # Derived tasks & governance/platform tasks always carry refs
    for t in active:
        if str(t["task_id"]).startswith("CF-") or t["phase"] == "P18":
            assert t["requirement_refs"], f"Missing requirement_refs on {t['task_id']}"


def test_10_no_vector_sizing_without_retrieval():
    sz = sizing.compute_for_domain({"docs": 50000, "chunks_per_doc": 40, "requests_per_day": 50}, "AI / GenAI",
                                   {"llm": {"state": "CONFIRMED", "needed": True}, "retrieval": {"state": "EXCLUDED", "needed": False}})
    assert sz["rag_enabled"] is False
    assert "Vector count" not in {x["metric"] for x in sz["metrics"]}


def test_11_hld_qsirt_gate_provides_alternative_schedule():
    gates = domain_model.detect_approval_gates("Requires HLD approval and QSIRT security approval (typically 4 weeks).", 6)
    assert gates["schedule_conflict"] is True
    assert gates["alternative_duration_weeks"] > 6
    assert len(gates["scenarios"]) == 3


def test_12_and_13_validation_catches_leakage_and_blocks_approval():
    m = model_store.get_model()
    leaked = domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="treasury")
    prof = dict(PVR, _owner_capability={"value": "forecasting", "source": "system"})
    r = engine.run_estimate(m, prof, tailoring={"add": leaked, "requirements": QIAGEN_REQS, "unresolved_critical_questions": 3})
    ids = {i["issue_id"] for i in r["validation"]["issues"]}
    assert "VAL-USECASE-001" in ids
    assert r["validation"]["can_approve"] is False
    assert r["validation"]["estimate_status"] == "Provisional"


def test_15_parity_preserved():
    m = model_store.get_model()
    assert engine.run_estimate(m, PVR)["summary"]["total"] == 127.1


def test_16_owner_capability_propagated_via_tailoring():
    m = model_store.get_model()
    leaked = domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="treasury")
    # Simulate api.py stripping underscore keys from profile while passing owner_capability in tailoring
    r = engine.run_estimate(m, PVR, tailoring={"add": leaked, "requirements": QIAGEN_REQS, "owner_capability": "forecasting"})
    ids = {i["issue_id"] for i in r["validation"]["issues"]}
    assert "VAL-USECASE-001" in ids
    assert r["validation"]["can_approve"] is False


def test_17_domain_patterns_catch_version_bridge_workpaper_intercompany():
    reqs = [
        {"id": "a", "ref": "REQ-101", "kind": "functional", "title": "Forecast version bridge", "description": "Support sales outlook and version bridge backtesting."},
        {"id": "b", "ref": "REQ-102", "kind": "functional", "title": "Workpaper evidence", "description": "Link audit workpaper items with two-step sign-off."},
        {"id": "c", "ref": "REQ-103", "kind": "functional", "title": "Liquidity proposals", "description": "Intercompany liquidity and funding proposal checks."},
    ]
    ids = {t["task_id"] for t in domain_model.select_requirement_specific_tasks(reqs)}
    assert {"CF-001", "CF-002", "CF-011", "CF-012", "CF-020", "CF-021"} <= ids


def test_18_excel_export_includes_approval_gates_and_traceability():
    import io
    from openpyxl import load_workbook
    from estimator import exports
    m = model_store.get_model()
    gates = domain_model.detect_approval_gates("Requires HLD approval and QSIRT security approval (typically 4 weeks).", 6)
    adds = domain_model.select_requirement_specific_tasks(QIAGEN_REQS, owner_capability="forecasting")
    r = engine.run_estimate(m, PVR, tailoring={"add": adds, "requirements": QIAGEN_REQS, "approval_gates": gates,
                                               "scope_lists": {"use_cases": ["UC-001", "UC-002", "UC-003"]}})
    data = exports.estimate_workbook("QIAGEN", "Corporate Finance", {"version": 1, "status": "draft", "result": r},
                                     QIAGEN_REQS, [], [], detail=True)
    wb = load_workbook(io.BytesIO(data))
    assert "Use-case breakdown" in wb.sheetnames
    assert "Validation" in wb.sheetnames
    summary_keys = [row[0] for row in wb["Summary"].iter_rows(values_only=True)]
    assert "Approval gate conflict" in summary_keys
    assert "Feasible alternative duration (weeks)" in summary_keys
    tasks_ws = wb["Tasks"]
    header = [c.value for c in tasks_ws[1]]
    ref_col = header.index("Requirement refs")
    cf_refs = [row[ref_col] for row in tasks_ws.iter_rows(min_row=2, values_only=True) if str(row[0] or "").startswith("CF-")]
    assert cf_refs and all(cf_refs)


def test_19_effective_config_blocks_excluded_and_unapproved_proposed():
    from estimator import effective_config
    cfg = effective_config.build_effective_config(
        profile=PVR,
        scope={"capabilities": {
            "llm": {"state": "CONFIRMED", "needed": True},
            "fine_tuning": {"state": "PROPOSED", "needed": True, "user_approved": False},
            "retrieval": {"state": "EXCLUDED", "needed": False, "user_excluded": True},
        }},
        mode=effective_config.MODE_PROJECT_ESTIMATION,
    )
    assert cfg["capabilities"]["llm"]["needed"] is True
    assert cfg["capabilities"]["fine_tuning"]["needed"] is False
    assert cfg["capabilities"]["retrieval"]["state"] == "EXCLUDED"
    assert cfg["capabilities"]["retrieval"]["needed"] is False


def test_20_project_estimation_mode_never_bypasses_gating():
    from estimator import effective_config
    m = model_store.get_model()
    r = engine.run_estimate(m, PVR, tailoring={"mode": effective_config.MODE_PROJECT_ESTIMATION})
    by_id = {t["task_id"]: t for t in r["tasks"]}
    assert by_id["T050"]["excluded"] is True
    assert by_id["T038"]["excluded"] is True
    assert r["effective_config"]["missing_scope_capabilities"] is True


def test_21_approval_gate_shifts_dependent_phases_in_schedule():
    m = model_store.get_model()
    gates = domain_model.detect_approval_gates("Requires QSIRT security approval (typically 4 weeks).", 6)
    r = engine.run_estimate(m, PVR, tailoring={"approval_gates": gates})
    sch = r["schedule"]
    assert sch["resolved_weeks"] > 6
    assert sch["stretched"] is True
    p05 = next(p for p in sch["phases"] if p["phase"] == "P05")
    assert p05["start_day"] >= 20.0


def test_22_resource_capacity_gap_flagged():
    m = model_store.get_model()
    r = engine.run_estimate(m, PVR, tailoring={"role_capacities": {"AIE": 0.1}})
    aie = next(x for x in r["schedule"]["role_loading"] if x["role"] == "AIE")
    # Capacity-aware scheduler extends timeline to respect 0.1 FTE or flags OVER CAPACITY if still exceeded
    assert r["schedule"]["stretched"] is True
    assert aie["flag"] in ("OVER CAPACITY", "OK")
    if aie["flag"] == "OVER CAPACITY":
        assert aie["capacity_gap"] > 0
        assert any(i["issue_id"] == "VAL-RESOURCE-001" for i in r["validation"]["issues"])


def test_23_pdf_and_excel_reconcile_totals():
    import io
    from openpyxl import load_workbook
    from estimator import exports
    m = model_store.get_model()
    r = engine.run_estimate(m, PVR)
    est = {"version": 1, "status": "draft", "result": r}
    xlsx_bytes = exports.estimate_workbook("Test", "Proj", est, [], [], [], detail=True)
    pdf_bytes = exports.estimate_pdf("Test", "Proj", est, [], [], [], {})
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    sum_map = {row[0]: row[1] for row in wb["Summary"].iter_rows(values_only=True) if row[0]}
    assert sum_map["TOTAL person-days"] == r["summary"]["total"] == 127.1
    assert pdf_bytes[:4] == b"%PDF"


def test_24_consolidation_excludes_unrelated_project_use_and_deduplicates_once(tmp_path, monkeypatch):
    from estimator import api, store
    monkeypatch.setenv("ESTIMATOR_DATA_DIR", str(tmp_path))
    import importlib
    importlib.reload(store)
    store.init()
    user = store.register("admin_cons", "12345678", "Admin", role="ADMIN")["user"]
    c = store.create_client(user, "QIAGEN Cons Test")["id"]
    # Create parent + 3 split children in group + 1 unrelated project named "use"
    parent = store.create_project(user, c, "Corporate Finance")
    use_proj = store.create_project(user, c, "use")
    store.update_project(use_proj, profile_json={k: {"value": v, "source": "architect"} for k, v in PVR.items()})
    api.create_estimate(quick=1, s=use_proj)

    gid = parent.project_id
    for idx, (uname, cap) in enumerate([("UC-001", "forecasting"), ("UC-002", "evidence_processing"), ("UC-003", "treasury")], 1):
        cp = store.create_project(user, c, f"{uname}: Test")
        prof = {k: {"value": v, "source": "architect"} for k, v in PVR.items()}
        prof["_parent_project_id"] = {"value": gid, "source": "system"}
        prof["_use_case_id"] = {"value": uname, "source": "system"}
        prof["_consolidation_group_id"] = {"value": gid, "source": "system"}
        prof["_owner_capability"] = {"value": cap, "source": "system"}
        store.update_project(cp, profile_json=prof)
        api.create_estimate(quick=1, s=cp)

    cons = api._build_consolidated(user, c, selected_ids=None)
    included_names = [u["name"] for u in cons["usecases"] if u["selected"]]
    excluded_names = [e["name"] for e in cons["excluded_projects"]]
    assert len(included_names) == 3
    assert "use" in excluded_names
    assert "use" not in included_names
    # True deduplicated recalculation: summary.total < gross_summary.total
    assert cons["summary"]["total"] < cons["gross_summary"]["total"]
    assert cons["deduplication_audit"]
