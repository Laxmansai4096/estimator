"""Hierarchical solution classification, capability registry, domain-specific roles/phases,
and task applicability rules for enterprise project estimation.

Design principles:
- Deterministic and evidence-based: keywords like "automation", "agent", "document",
  "forecasting", or "workflow" never blindly trigger AI / GenAI tasks.
- General AI tasks in the reference library (e.g. T017, T027, T042, T064, T066, T069,
  T074, T079) are explicitly gated by required capabilities so non-AI projects such as
  BizTalk-to-Azure middleware migrations never inherit inappropriate AI work.
- Backward-compatible: existing phase codes (P01-P18) and the 98-task reference library
  are preserved intact.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------- domains & subtypes
DOMAINS = [
    "AI / GenAI",
    "Predictive Machine Learning",
    "Enterprise Integration",
    "Application Modernization",
    "Cloud Migration",
    "Data Engineering",
    "Generic Software Development",
    "Hybrid Solutions",
]

SUBTYPES: Dict[str, List[str]] = {
    "AI / GenAI": [
        "RAG", "Conversational AI", "Agentic AI", "Document Intelligence",
        "LLM Application", "Fine-tuning", "Computer Vision", "Speech AI",
    ],
    "Enterprise Integration": [
        "Middleware Migration", "Legacy Integration Modernization", "API Integration",
        "Event-Driven Integration", "Workflow Automation", "Enterprise Application Integration",
    ],
    "Cloud Migration": [
        "Infrastructure Migration", "Application Migration", "Cloud-Native Modernization",
        "Platform Modernization",
    ],
    "Predictive Machine Learning": ["Forecasting", "Classification / Scoring", "Anomaly Detection", "Recommendation"],
    "Application Modernization": ["Re-platforming", "Re-architecting", "Portal Modernization"],
    "Data Engineering": ["Data Pipeline / ETL", "Lakehouse / Warehouse", "Master Data Management"],
    "Generic Software Development": ["Web / API Application", "Custom Enterprise Software"],
    "Hybrid Solutions": ["AI + Enterprise Integration", "AI + Custom Software"],
}

# Capability lifecycle states (Section 5)
CAPABILITY_STATES = ("CONFIRMED", "DERIVED", "PROPOSED", "EXCLUDED", "UNKNOWN")

# Strict entity categories to avoid counting technologies/artifacts/protocols as scale drivers (Section 9)
ENTITY_CATEGORIES = (
    "business_use_cases",
    "functional_capabilities",
    "technical_capabilities",
    "integration_interfaces",
    "source_systems",
    "target_systems",
    "technologies",
    "protocols",
    "technical_artifacts",
    "user_personas",
    "end_user_channels",
    "environments",
    "architecture_components",
)

# --------------------------------------------------------------------------- domain-specific roles (Section 14)
DOMAIN_ROLES: Dict[str, Dict[str, Any]] = {
    "AIA": {"title": "Azure Integration Architect", "domain": "Enterprise Integration",
            "responsibilities": "Integration target architecture, AIS component selection, pattern governance, NFRs"},
    "BMS": {"title": "BizTalk Migration Specialist", "domain": "Enterprise Integration",
            "responsibilities": "BizTalk estate inventory, orchestrations, maps/schemas, adapters, dependency analysis"},
    "LAE": {"title": "Logic Apps Engineer", "domain": "Enterprise Integration",
            "responsibilities": "Logic Apps Standard workflows, connectors, routing, error handling, idempotency"},
    "IND": {"title": "Integration Developer", "domain": "Enterprise Integration",
            "responsibilities": "APIs, Service Bus, APIM, Azure Functions, transformations, custom adapters"},
    "IQA": {"title": "Integration QA Engineer", "domain": "Enterprise Integration",
            "responsibilities": "Contract testing, transformation & business-rule parity, message reconciliation, resilience"},
    "APE": {"title": "Azure Platform Engineer", "domain": "Enterprise Integration",
            "responsibilities": "Landing zone, networking, managed identities, RBAC, monitoring, CI/CD, operational readiness"},
}

# Domain-specific phase display labels (keeps P01-P18 IDs intact for backward compatibility, Section 15)
INTEGRATION_PHASE_LABELS: Dict[str, str] = {
    "P01": "Discovery & Mobilisation",
    "P02": "Requirements & Pilot Scope",
    "P03": "BizTalk Estate Assessment",
    "P04": "Target Integration Architecture",
    "P05": "Azure Platform & Landing Zone Setup",
    "P06": "Schema, Map & Data Conversion",
    "P07": "Message Routing & Transformation",
    "P08": "Migration Pattern Design & Core Build",
    "P09": "Reusable Pattern Extensions",
    "P10": "Logic Apps, API & Integration Build",
    "P11": "Functional Parity & Contract Testing",
    "P12": "Security, Identity & NFR Validation",
    "P13": "CI/CD & Environment Automation",
    "P14": "Integration Health & Observability",
    "P15": "End-to-End, Performance & UAT Testing",
    "P16": "Pilot Deployment, Cutover & Rollback",
    "P17": "Operational Readiness & Handover",
    "P18": "Governance & Programme Management",
}


def phase_label_for_domain(phase_code: str, default_name: str, domain: str) -> str:
    if domain == "Enterprise Integration" and phase_code in INTEGRATION_PHASE_LABELS:
        return INTEGRATION_PHASE_LABELS[phase_code]
    return default_name


# --------------------------------------------------------------------------- AI task applicability gates (Section 6)
# Tasks in the 98-task reference library that require at least one active AI/ML/LLM capability.
# Explicitly includes the 8 tasks flagged in the Eneco V9 audit (T017, T027, T042, T064, T066, T069, T074, T079).
AI_TASK_GATES: Dict[str, Dict[str, Any]] = {
    "T017": {"name": "Ground-truth / golden dataset construction", "domain": "AI",
             "required_capabilities": ["llm", "retrieval", "predictive_ml", "computer_vision", "speech", "documents"]},
    "T027": {"name": "AI platform / model endpoint provisioning", "domain": "AI",
             "required_capabilities": ["llm", "retrieval", "predictive_ml", "computer_vision", "speech", "fine_tuning"]},
    "T032": {"name": "Document parsing and layout extraction", "domain": "AI",
             "required_capabilities": ["documents"]},
    "T033": {"name": "Document chunking pipeline", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T034": {"name": "Metadata taxonomy and enrichment", "domain": "AI",
             "required_capabilities": ["documents", "retrieval"]},
    "T035": {"name": "Embedding pipeline build", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T037": {"name": "Vector index configuration", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T038": {"name": "Hybrid / semantic retrieval build", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T039": {"name": "Reranking and query rewriting", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T040": {"name": "Retrieval access-control filtering", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T041": {"name": "Retrieval tuning against golden set", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T042": {"name": "AI model selection and benchmarking", "domain": "AI",
             "required_capabilities": ["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"]},
    "T046": {"name": "Grounding and source attribution", "domain": "AI",
             "required_capabilities": ["retrieval", "documents", "llm"]},
    "T049": {"name": "Fine-tuning feasibility assessment", "domain": "AI",
             "required_capabilities": ["fine_tuning"]},
    "T050": {"name": "Fine-tuning execution and training runs", "domain": "AI",
             "required_capabilities": ["fine_tuning"]},
    "T051": {"name": "Adapted model evaluation vs baseline", "domain": "AI",
             "required_capabilities": ["fine_tuning"]},
    "T064": {"name": "Responsible AI impact assessment", "domain": "AI",
             "required_capabilities": ["llm", "predictive_ml", "computer_vision", "speech", "agents", "fine_tuning"]},
    "T066": {"name": "Bias, fairness and representational-harm testing", "domain": "AI",
             "required_capabilities": ["llm", "predictive_ml", "computer_vision", "speech", "agents"]},
    "T069": {"name": "Model card and transparency note preparation", "domain": "AI",
             "required_capabilities": ["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"]},
    "T074": {"name": "Model / prompt registry and versioning", "domain": "AI",
             "required_capabilities": ["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"]},
    "T075": {"name": "Index refresh and incremental sync", "domain": "AI",
             "required_capabilities": ["retrieval"]},
    "T079": {"name": "Model quality and drift monitoring", "domain": "AI",
             "required_capabilities": ["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"]},
}

# Tasks that are clearly project-shared across multi-use-case programmes (Section 16)
SHARED_TASK_IDS = {
    "T001", "T002", "T003", "T023", "T024", "T025", "T026", "T027",
    "T070", "T071", "T072", "T073", "T074", "T077", "T078", "T079",
}

# --------------------------------------------------------------------------- Enterprise Integration task library (Section 7)
# Candidate tasks for Middleware Migration / Enterprise Integration projects.
# Selected based on confirmed capabilities & scope — NEVER dumped automatically.
ENTERPRISE_INTEGRATION_TASKS: List[Dict[str, Any]] = [
    # Discovery
    {"task_id": "EI-001", "phase": "P03", "task": "BizTalk application, orchestration, schema and map inventory",
     "domain": "Enterprise Integration", "primary_role": "BMS", "support_roles": ["AIA"],
     "base_days": 5.0, "scale_driver": "DATASOURCES", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["middleware_migration"],
     "dependencies": [], "deliverables": "Inventory workbook of applications, orchestrations, schemas, maps, adapters"},
    {"task_id": "EI-002", "phase": "P03", "task": "Dependency, endpoint, adapter and custom-code assessment",
     "domain": "Enterprise Integration", "primary_role": "BMS", "support_roles": ["AIA", "IND"],
     "base_days": 4.0, "scale_driver": "INTEGRATIONS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["middleware_migration"],
     "dependencies": ["EI-001"], "deliverables": "Dependency graph and custom-code complexity report"},
    {"task_id": "EI-003", "phase": "P03", "task": "Runtime configuration, message volume and business-rule extraction",
     "domain": "Enterprise Integration", "primary_role": "BMS", "support_roles": ["BA"],
     "base_days": 3.0, "scale_driver": "INTEGRATIONS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["middleware_migration"],
     "dependencies": ["EI-001"], "deliverables": "Volume profile and extracted business rules register"},
    # Architecture
    {"task_id": "EI-010", "phase": "P04", "task": "Source-to-target architecture mapping (Azure Integration Services)",
     "domain": "Enterprise Integration", "primary_role": "AIA", "support_roles": ["BMS", "APE"],
     "base_days": 4.0, "scale_driver": "COMPONENTS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["integration"],
     "dependencies": ["EI-002"], "deliverables": "Target AIS architecture decision record"},
    {"task_id": "EI-011", "phase": "P04", "task": "Logic Apps Standard, routing, error-handling, retry and idempotency design",
     "domain": "Enterprise Integration", "primary_role": "AIA", "support_roles": ["LAE"],
     "base_days": 4.0, "scale_driver": "INTEGRATIONS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["workflow_orchestration"],
     "dependencies": ["EI-010"], "deliverables": "Reusable routing, retry and dead-letter design spec"},
    {"task_id": "EI-012", "phase": "P04", "task": "Reusable migration-pattern taxonomy and design",
     "domain": "Enterprise Integration", "primary_role": "AIA", "support_roles": ["BMS", "LAE"],
     "base_days": 4.0, "scale_driver": "NONE", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["middleware_migration"],
     "dependencies": ["EI-010"], "deliverables": "Pattern catalogue and reference templates"},
    # Implementation
    {"task_id": "EI-020", "phase": "P06", "task": "Schema and map transformation conversion",
     "domain": "Enterprise Integration", "primary_role": "IND", "support_roles": ["BMS"],
     "base_days": 5.0, "scale_driver": "INTEGRATIONS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PER_INTEGRATION", "required_capabilities": ["middleware_migration"],
     "dependencies": ["EI-011"], "deliverables": "Converted XSD/JSON schemas and XSLT/Liquid maps"},
    {"task_id": "EI-021", "phase": "P10", "task": "Logic Apps Standard workflow and orchestration conversion",
     "domain": "Enterprise Integration", "primary_role": "LAE", "support_roles": ["IND"],
     "base_days": 6.0, "scale_driver": "INTEGRATIONS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PER_INTEGRATION", "required_capabilities": ["workflow_orchestration"],
     "dependencies": ["EI-012", "EI-020"], "deliverables": "Deployed Logic Apps Standard workflows"},
    {"task_id": "EI-022", "phase": "P10", "task": "Adapter replacement, exception handling and Service Bus / APIM wiring",
     "domain": "Enterprise Integration", "primary_role": "IND", "support_roles": ["LAE", "APE"],
     "base_days": 5.0, "scale_driver": "INTEGRATIONS", "uplift": "SEC", "applies_to": "BOTH",
     "task_scope": "PER_INTEGRATION", "required_capabilities": ["integration"],
     "dependencies": ["EI-011"], "deliverables": "Configured connectors, Service Bus topics/queues, APIM policies"},
    {"task_id": "EI-023", "phase": "P08", "task": "Reusable migration-pattern implementation (reference pilot)",
     "domain": "Enterprise Integration", "primary_role": "LAE", "support_roles": ["AIA"],
     "base_days": 5.0, "scale_driver": "NONE", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["middleware_migration"],
     "dependencies": ["EI-012"], "deliverables": "Reference pattern templates verified on pilot flow"},
    # Testing (replaces inappropriate AI evaluation / golden set tasks!)
    {"task_id": "EI-030", "phase": "P11", "task": "Source-to-target test fixtures and contract testing",
     "domain": "Enterprise Integration", "primary_role": "IQA", "support_roles": ["BMS"],
     "base_days": 3.0, "scale_driver": "INTEGRATIONS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PER_INTEGRATION", "required_capabilities": ["integration"],
     "dependencies": ["EI-020"], "deliverables": "Contract test suite and expected-output fixtures"},
    {"task_id": "EI-031", "phase": "P11", "task": "Transformation parity, business-rule parity and message reconciliation testing",
     "domain": "Enterprise Integration", "primary_role": "IQA", "support_roles": ["LAE", "BMS"],
     "base_days": 5.0, "scale_driver": "INTEGRATIONS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PER_INTEGRATION", "required_capabilities": ["middleware_migration"],
     "dependencies": ["EI-021", "EI-030"], "deliverables": "Parity comparison report and reconciliation sign-off"},
    {"task_id": "EI-032", "phase": "P15", "task": "End-to-end integration, resilience and pilot evidence-gate validation",
     "domain": "Enterprise Integration", "primary_role": "IQA", "support_roles": ["AIA", "APE"],
     "base_days": 4.0, "scale_driver": "INTEGRATIONS", "uplift": "SEC", "applies_to": "BOTH",
     "task_scope": "USE_CASE_SPECIFIC", "required_capabilities": ["integration"],
     "dependencies": ["EI-031"], "deliverables": "Pilot evidence-gate sign-off pack"},
    # Security, Monitoring & Deployment
    {"task_id": "EI-040", "phase": "P12", "task": "Managed identity, RBAC, secrets management and security validation",
     "domain": "Enterprise Integration", "primary_role": "SEC", "support_roles": ["APE"],
     "base_days": 3.0, "scale_driver": "ENVS", "uplift": "SEC", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["integration"],
     "dependencies": ["EI-010"], "deliverables": "Identity, RBAC and Key Vault security evidence"},
    {"task_id": "EI-041", "phase": "P14", "task": "Integration health, message-failure and throughput monitoring",
     "domain": "Enterprise Integration", "primary_role": "APE", "support_roles": ["IND"],
     "base_days": 3.0, "scale_driver": "ENVS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["integration"],
     "dependencies": ["EI-021"], "deliverables": "App Insights dashboards, alerts and dead-letter monitoring"},
    {"task_id": "EI-042", "phase": "P16", "task": "Pilot rollout, cutover/rollback plan, wave planning and operational readiness",
     "domain": "Enterprise Integration", "primary_role": "APE", "support_roles": ["AIA", "BMS", "PM"],
     "base_days": 4.0, "scale_driver": "ENVS", "uplift": "NONE", "applies_to": "BOTH",
     "task_scope": "PROJECT_SHARED", "required_capabilities": ["middleware_migration"],
     "dependencies": ["EI-032", "EI-040", "EI-041"], "deliverables": "Runbook, rollback plan and migration-wave roadmap"},
]

# --------------------------------------------------------------------------- Security control extraction (Section 21)
SECURITY_CONTROL_PATTERNS: Dict[str, str] = {
    "Managed Identity": r"managed identit",
    "RBAC": r"\brbac\b|role[- ]based access",
    "Secrets Management": r"key vault|secrets? management|secret rotation|vault",
    "Network Controls": r"vnet|private endpoint|firewall|network isolat|nsg|air[- ]gapped",
    "Encryption": r"encrypt|tls|cmk|byok|kms",
    "Audit Logging": r"audit log|siem|audit trail",
    "Data Residency": r"data residency|stay in|sovereign|region[- ]lock",
    "SSO / Federation": r"single sign[- ]on|\bsso\b|entra id|saml|oidc|oauth",
    "Security Review": r"security review|pen(?:etration)? test|vapt|security approval",
}


def extract_security_controls(text: str) -> Dict[str, Any]:
    low = (text or "").lower()
    controls = [name for name, pat in SECURITY_CONTROL_PATTERNS.items() if re.search(pat, low)]
    review_req = len(controls) >= 2 or bool(re.search(r"security review|approval|pen(?:etration)? test|audit", low))
    recommended_security = "Restricted / Air-gapped" if re.search(r"air[- ]gapped|restricted", low) else (
        "Enhanced" if controls else "Standard"
    )
    return {
        "security_controls": controls,
        "security_review_required": review_req,
        "recommended_security_posture": recommended_security,
        "compliance_status": "Requires Confirmation" if re.search(r"gdpr|hipaa|pci|sox|iso|regulat|privacy", low) else "Not Specified",
    }


# --------------------------------------------------------------------------- Evidence-based classification (Section 4)
def classify_solution(text: str, user_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Classify a project into a hierarchical solution domain and subtype WITHOUT falling for
    generic keyword traps ("automation", "agent", "document", "forecasting", "workflow")."""
    if user_override and user_override.get("primary_domain") in DOMAINS:
        return {
            "primary_domain": user_override["primary_domain"],
            "secondary_domains": user_override.get("secondary_domains") or [],
            "solution_subtype": user_override.get("solution_subtype") or "",
            "ai_application_required": user_override.get("ai_application_required", user_override["primary_domain"] in ("AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions")),
            "confidence": 1.0,
            "reasoning": "Explicitly overridden by architect.",
            "user_override": True,
            "evidence_signals": user_override.get("evidence_signals") or [],
        }

    low = (text or "").lower()
    signals: List[str] = []

    # Strong Enterprise Integration / Middleware Migration signals
    has_biztalk = bool(re.search(r"\bbiztalk\b|\bmulesoft\b|\btibco\b|\bwebmethods\b|\bmiddleware\b|\besb\b", low))
    has_ais = bool(re.search(r"logic apps?\b|azure integration services|\bservice bus\b|\bapi management\b|\bapim\b", low))
    has_migration = bool(re.search(r"\bmigrat(e|ion|ing)\b|\bmoderniz(e|ation)\b|\bparity test|\borchestration\b|\bxslt\b|\bschemas?\b|\badapters?\b", low))
    has_api_int = bool(re.search(r"\bapi integration\b|\benterprise integration\b|\bmessage routing\b|\bevent[- ]driven\b", low))

    # Explicit GenAI / AI signals (STRICT — excludes bare "automation", "workflow", "document", "forecasting")
    has_rag = bool(re.search(r"\brag\b|retrieval[- ]augmented|vector (db|store|database|search)|semantic search|embeddings?", low))
    has_llm_app = bool(re.search(r"\bllm\b|\bgpt[- ]?\d|\bgemini\b|\bclaude\b|\bgenai\b|\bgen ai\b|generative ai|\bchatbot\b|\bcopilot\b|prompt engineering|large language model", low))
    has_cv = bool(re.search(r"computer vision|object detection|image (classif|recogn|detect|segment)|visual inspection|defect detection", low))
    has_speech = bool(re.search(r"speech[- ]to[- ]text|text[- ]to[- ]speech|\basr\b|\btts\b|voice (bot|assistant)", low))
    has_finetune = bool(re.search(r"fine[- ]?tun|\blora\b|\bqlora\b", low))
    has_pred_ml = bool(re.search(r"machine learning model|\bml model|propensity|churn prediction|anomaly detection|fraud detection|time[- ]series model|classification model", low))

    has_cloud_mig = bool(re.search(r"lift[- ]and[- ]shift|infrastructure migration|vm migration|on[- ]prem.*to (azure|aws|gcp)", low))
    has_data_eng = bool(re.search(r"\blakehouse\b|\bdata warehouse\b|\betl\b|\bdatabricks\b|\bsnowflake\b|\bsynapse\b", low))

    if has_biztalk or (has_ais and has_migration):
        signals.append("BizTalk/middleware modernization to Azure Integration Services / Logic Apps")
        ai_req = bool(has_rag or has_llm_app or has_cv or has_speech or has_finetune)
        return {
            "primary_domain": "Hybrid Solutions" if ai_req else "Enterprise Integration",
            "secondary_domains": (["AI / GenAI"] if ai_req else []) + (["Cloud Migration"] if has_cloud_mig else []),
            "solution_subtype": "Middleware Migration",
            "ai_application_required": ai_req,
            "optional_ai_tooling": "Possible, subject to confirmation",
            "confidence": 0.92 if has_biztalk else 0.85,
            "reasoning": ("Detected explicit middleware/BizTalk migration signals with no confirmed custom AI application requirement."
                          if not ai_req else "Detected both middleware migration and explicit AI/GenAI application requirements."),
            "user_override": False,
            "evidence_signals": signals,
        }

    ai_core = any((has_rag, has_llm_app, has_cv, has_speech, has_finetune))
    if ai_core and (has_api_int or has_ais):
        sub = "RAG" if has_rag else "Computer Vision" if has_cv else "Speech AI" if has_speech else "LLM Application"
        return {
            "primary_domain": "Hybrid Solutions",
            "secondary_domains": ["AI / GenAI", "Enterprise Integration"],
            "solution_subtype": sub,
            "ai_application_required": True,
            "confidence": 0.82,
            "reasoning": f"Detected explicit AI signals ({sub}) alongside enterprise integration requirements.",
            "user_override": False,
            "evidence_signals": [sub, "Enterprise Integration"],
        }
    if ai_core:
        sub = ("RAG" if has_rag else "Fine-tuning" if has_finetune else "Computer Vision" if has_cv
               else "Speech AI" if has_speech else "Conversational AI" if re.search(r"chatbot|copilot", low) else "LLM Application")
        return {
            "primary_domain": "AI / GenAI",
            "secondary_domains": ["Predictive Machine Learning"] if has_pred_ml else [],
            "solution_subtype": sub,
            "ai_application_required": True,
            "confidence": 0.86,
            "reasoning": f"Detected explicit AI / GenAI signals ({sub}).",
            "user_override": False,
            "evidence_signals": [sub],
        }
    if has_pred_ml:
        return {
            "primary_domain": "Predictive Machine Learning",
            "secondary_domains": [],
            "solution_subtype": "Forecasting" if "forecast" in low else "Anomaly Detection" if "anomaly" in low else "Classification / Scoring",
            "ai_application_required": True,
            "confidence": 0.8,
            "reasoning": "Detected explicit ML model requirement (not LLM/GenAI).",
            "user_override": False,
            "evidence_signals": ["Predictive ML"],
        }
    if has_api_int or has_ais:
        return {
            "primary_domain": "Enterprise Integration",
            "secondary_domains": [],
            "solution_subtype": "API Integration" if "api" in low else "Workflow Automation",
            "ai_application_required": False,
            "confidence": 0.78,
            "reasoning": "Detected integration/API/workflow signals without explicit AI model requirements.",
            "user_override": False,
            "evidence_signals": ["Enterprise Integration"],
        }
    if has_cloud_mig:
        return {
            "primary_domain": "Cloud Migration",
            "secondary_domains": [],
            "solution_subtype": "Infrastructure Migration",
            "ai_application_required": False,
            "confidence": 0.76,
            "reasoning": "Detected cloud/infrastructure migration signals.",
            "user_override": False,
            "evidence_signals": ["Cloud Migration"],
        }
    if has_data_eng:
        return {
            "primary_domain": "Data Engineering",
            "secondary_domains": [],
            "solution_subtype": "Data Pipeline / ETL",
            "ai_application_required": False,
            "confidence": 0.78,
            "reasoning": "Detected data platform / ETL signals without explicit AI/LLM requirement.",
            "user_override": False,
            "evidence_signals": ["Data Engineering"],
        }
    return {
        "primary_domain": "Generic Software Development",
        "secondary_domains": [],
        "solution_subtype": "Custom Enterprise Software",
        "ai_application_required": False,
        "confidence": 0.65,
        "reasoning": "No explicit AI, middleware migration, or specialized platform signals detected.",
        "user_override": False,
        "evidence_signals": [],
    }


def active_capability_set(capabilities: Optional[Dict[str, Any]]) -> set:
    """Return capability keys that are allowed to activate implementation tasks.
    PROPOSED, EXCLUDED, and UNKNOWN capabilities NEVER activate tasks automatically."""
    if not capabilities:
        return set()
    out = set()
    for key, val in capabilities.items():
        if isinstance(val, dict):
            state = str(val.get("state") or "").upper()
            approved = bool(val.get("user_approved") or val.get("needed"))
            if state in ("CONFIRMED", "DERIVED") or (state == "PROPOSED" and val.get("user_approved")):
                out.add(key)
            elif not state and approved:
                out.add(key)
        elif val:
            out.add(key)
    return out


def gate_ai_task(task_id: str, capabilities: Optional[Dict[str, Any]]) -> Tuple[bool, str, str]:
    """Check whether a general AI task in the 98-task reference library is justified.
    Returns (allowed, reason, required_capability_label)."""
    gate = AI_TASK_GATES.get(task_id)
    if not gate or capabilities is None:
        return True, "", ""
    active = active_capability_set(capabilities)
    if active & set(gate["required_capabilities"]):
        return True, f"Required by active capability ({', '.join(sorted(active & set(gate['required_capabilities'])))})", gate["required_capabilities"][0]
    return False, f"Excluded automatically: no active AI/ML capability ({', '.join(gate['required_capabilities'])})", ", ".join(gate["required_capabilities"])


def select_domain_tasks(domain: str, capabilities: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Return candidate Enterprise Integration tasks justified by confirmed/derived capabilities."""
    if domain not in ("Enterprise Integration", "Hybrid Solutions"):
        return []
    active = active_capability_set(capabilities)
    if not active:
        return []
    selected = []
    for t in ENTERPRISE_INTEGRATION_TASKS:
        req = set(t.get("required_capabilities") or [])
        if not req or (active & req):
            selected.append(dict(t, source="Enterprise Integration Library",
                                 inclusion_reason=f"Required by active capability: {', '.join(sorted(active & req)) or domain}"))
    return selected


# --------------------------------------------------------------------------- Requirement-specific domain tasks (QIAGEN / Finance / Audit / Treasury)
CORPORATE_FINANCE_TASKS: List[Dict[str, Any]] = [
    # UC-001: Driver-based forecasting
    {"task_id": "CF-001", "phase": "P08", "task": "Driver-based forecasting logic and calculation engine",
     "pattern": r"driver[- ]based forecast|forecasting logic|forecast model|rolling forecast|sales outlook",
     "primary_role": "DE", "support_roles": ["BA", "SWE"], "base_days": 6.0, "scale_driver": "USECASES",
     "uplift": "NONE", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "forecasting",
     "dependencies": []},
    {"task_id": "CF-002", "phase": "P10", "task": "Deterministic calculation, scenario and version bridge comparison",
     "pattern": r"version comparison|version bridge|deterministic calc|scenario comparison|variance analysis|driver attribution",
     "primary_role": "SWE", "support_roles": ["BA"], "base_days": 4.0, "scale_driver": "USECASES",
     "uplift": "NONE", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "forecasting",
     "dependencies": ["CF-001"]},
    {"task_id": "CF-003", "phase": "P10", "task": "Source-to-driver forecast traceability and audit trail",
     "pattern": r"forecast traceability|source[- ]to[- ]driver|lineage|source attribution|traceability",
     "primary_role": "SWE", "support_roles": ["DE"], "base_days": 3.0, "scale_driver": "NONE",
     "uplift": "COMP", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "forecasting",
     "dependencies": ["CF-001"]},
    {"task_id": "CF-004", "phase": "P10", "task": "Exception thresholds, submission blocking and Corporate Controlling approval",
     "pattern": r"exception threshold|submission block|corporate controlling|investor relations|forecast kpi|backtest",
     "primary_role": "SWE", "support_roles": ["BA", "QA"], "base_days": 4.0, "scale_driver": "USECASES",
     "uplift": "COMP", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "forecasting",
     "dependencies": ["CF-002"]},
    # UC-002: Audit evidence & controls
    {"task_id": "CF-010", "phase": "P06", "task": "Multi-format audit evidence ingestion (screenshots, ZIP files, documents)",
     "pattern": r"audit evidence|evidence ingestion|zip file|screenshots?|control evidence",
     "primary_role": "DE", "support_roles": ["SWE"], "base_days": 5.0, "scale_driver": "DATASOURCES",
     "uplift": "NONE", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "evidence_processing",
     "dependencies": []},
    {"task_id": "CF-011", "phase": "P08", "task": "Audit evidence taxonomy, control-rule validation and exception detection",
     "pattern": r"control[- ]rule|evidence mapping|evidence taxonomy|audit control|sox control|compliance control|workpaper",
     "primary_role": "SWE", "support_roles": ["BA", "SEC"], "base_days": 5.0, "scale_driver": "USECASES",
     "uplift": "COMP", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "evidence_processing",
     "dependencies": ["CF-010"]},
    {"task_id": "CF-012", "phase": "P11", "task": "Evidence traceability, follow-up questions and two-step reviewer/Head of Audit sign-off",
     "pattern": r"evidence traceability|audit trail|evidence verification|audit evidence|two[- ]step sign|head of internal audit|follow[- ]up question",
     "primary_role": "QA", "support_roles": ["BA"], "base_days": 3.0, "scale_driver": "NONE",
     "uplift": "COMP", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "evidence_processing",
     "dependencies": ["CF-011"]},
    # UC-003: Treasury & tax approval workflows
    {"task_id": "CF-020", "phase": "P08", "task": "Entity balance ingestion, currency-specific netting and intercompany matching",
     "pattern": r"treasury|netting logic|cash[- ]flow|intercompany|liquidity|entity balance",
     "primary_role": "SWE", "support_roles": ["DE", "BA"], "base_days": 5.0, "scale_driver": "USECASES",
     "uplift": "COMP", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "treasury",
     "dependencies": []},
    {"task_id": "CF-021", "phase": "P10", "task": "Funding proposals, tax clearance, separation of duties and no-payment-initiation controls",
     "pattern": r"tax approval|tax clearance|approval workflow|treasury approval|sign[- ]off workflow|funding proposal|funding[- ]limit|transfer[- ]pricing|separation[- ]of[- ]duties|no[- ]payment",
     "primary_role": "SWE", "support_roles": ["BA", "SEC"], "base_days": 4.0, "scale_driver": "PERSONAS",
     "uplift": "COMP", "applies_to": "BOTH", "task_scope": "USE_CASE_SPECIFIC", "capability": "treasury",
     "dependencies": ["CF-020"]},
]

# Tasks that are production-only and should be gated in PoC tier (Phase 4)
# T077 (dashboards/SLO) and T080 (feedback capture) are allowed at PoC level when relevant.
PRODUCTION_ONLY_TASKS = {
    "T079": "Quality and drift monitoring in production",
    "T088": "Production deployment execution and smoke validation",
    "T089": "Go-live command centre and hypercare support",
    "T090": "Service transition, SLA agreement and operational readiness review",
}


def _tm(
    domains=None, req_caps=None, op="ANY", tiers=None, dep_scope="ALL",
    scope="USE_CASE_SPECIFIC", mandatory=False, deps=None, evidence=False,
) -> Dict[str, Any]:
    return {
        "applies_to_domains": domains or ["ALL"],
        "required_capabilities": req_caps or [],
        "capability_operator": op,
        "applicable_tiers": tiers or ["PoC", "Pilot", "MVP", "Production Grade"],
        "deployment_scope": dep_scope,
        "scope": scope,
        "mandatory": mandatory,
        "dependencies": deps or [],
        "evidence_required": evidence,
    }


# Complete applicability metadata for all 98 standard reference tasks (Phase 3 & 4)
STANDARD_TASK_METADATA: Dict[str, Dict[str, Any]] = {
    # P01-P02 Discovery & Requirements
    "T001": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T002": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T003": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T004": _tm(scope="USE_CASE_SPECIFIC", mandatory=False),
    "T005": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T006": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    "T007": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T008": _tm(req_caps=["user_interface", "conversation"], op="ANY", scope="USE_CASE_SPECIFIC"),
    "T009": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    "T010": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["conversation"], scope="USE_CASE_SPECIFIC"),
    "T011": _tm(scope="PROJECT_SHARED", mandatory=True),
    # P03 Data Discovery & Prep
    "T012": _tm(scope="USE_CASE_SPECIFIC", mandatory=False),
    "T013": _tm(scope="PROJECT_SHARED", mandatory=False),
    "T014": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T015": _tm(scope="PROJECT_SHARED", mandatory=False),
    "T016": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval", "documents"], op="ANY"),
    "T017": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "retrieval", "predictive_ml", "computer_vision", "speech", "documents"], op="ANY"),
    # P04 Architecture
    "T018": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T019": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    "T020": _tm(req_caps=["integration"], scope="USE_CASE_SPECIFIC"),
    "T021": _tm(scope="PROJECT_SHARED", mandatory=False),
    "T022": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T023": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T024": _tm(scope="PROJECT_SHARED", tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PILOT"),
    # P05 Platform Setup
    "T025": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T026": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T027": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "retrieval", "predictive_ml", "computer_vision", "speech", "fine_tuning"], op="ANY", scope="PROJECT_SHARED"),
    "T028": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"], scope="PROJECT_SHARED"),
    "T029": _tm(scope="PROJECT_SHARED", mandatory=False),
    "T030": _tm(scope="PROJECT_SHARED", mandatory=True),
    # P06 Data Pipeline, Chunking & Embedding
    "T031": _tm(scope="USE_CASE_SPECIFIC", mandatory=False),
    "T032": _tm(domains=["ALL"], req_caps=["documents"]),
    "T033": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"]),
    "T034": _tm(domains=["ALL"], req_caps=["documents", "retrieval"], op="ANY"),
    "T035": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"]),
    "T036": _tm(scope="USE_CASE_SPECIFIC", mandatory=False),
    "T037": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"]),
    # P07 Retrieval / Index
    "T038": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"]),
    "T039": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"]),
    "T040": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"]),
    "T041": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"]),
    # P08 Models, Prompts & Orchestration
    "T042": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"], op="ANY"),
    "T043": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm"]),
    "T044": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm", "agents"], op="ANY"),
    "T045": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm"]),
    "T046": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval", "documents", "llm"], op="ANY"),
    "T047": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm"], tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PILOT"),
    "T048": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm"], tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PILOT"),
    # P09 Fine-tuning
    "T049": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["fine_tuning"]),
    "T050": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["fine_tuning"], tiers=["Pilot", "MVP", "Production Grade"]),
    "T051": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["fine_tuning"]),
    # P10 Application, API & Integration
    "T052": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    "T053": _tm(req_caps=["user_interface"], scope="USE_CASE_SPECIFIC"),
    "T054": _tm(req_caps=["integration"], scope="USE_CASE_SPECIFIC"),
    "T055": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    "T056": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    "T057": _tm(req_caps=["multi_language"], scope="USE_CASE_SPECIFIC"),
    "T058": _tm(req_caps=["user_interface"], tiers=["PoC", "Pilot", "MVP", "Production Grade"], dep_scope="ALL"),
    # P11 Evaluation
    "T059": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech"], op="ANY"),
    "T060": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech"], op="ANY"),
    "T061": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm", "retrieval"], op="ANY"),
    "T062": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm", "documents", "retrieval"], op="ANY"),
    "T063": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml"], op="ANY", tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PILOT"),
    # P12 Responsible AI & Security
    "T064": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech", "agents", "fine_tuning"], op="ANY"),
    "T065": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm"]),
    "T066": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech", "agents"], op="ANY"),
    "T067": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm", "agents"], op="ANY"),
    "T068": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T069": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"], op="ANY"),
    "T070": _tm(scope="PROJECT_SHARED", mandatory=True),
    # P13 MLOps, IaC & CI/CD
    "T071": _tm(scope="PROJECT_SHARED", mandatory=False),
    "T072": _tm(scope="PROJECT_SHARED", mandatory=False),
    "T073": _tm(scope="PROJECT_SHARED", mandatory=False),
    "T074": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"], op="ANY", scope="PROJECT_SHARED"),
    "T075": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["retrieval"], scope="PROJECT_SHARED"),
    # P14 Observability & FinOps
    "T076": _tm(scope="PROJECT_SHARED", dep_scope="ALL", mandatory=True),
    "T077": _tm(scope="PROJECT_SHARED", dep_scope="ALL", mandatory=False),
    "T078": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm"], scope="PROJECT_SHARED"),
    "T079": _tm(domains=["AI / GenAI", "Predictive Machine Learning", "Hybrid Solutions"],
                req_caps=["llm", "predictive_ml", "computer_vision", "speech", "fine_tuning"], op="ANY",
                tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PRODUCTION", scope="PROJECT_SHARED"),
    "T080": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm", "user_interface", "conversation"], op="ANY", dep_scope="ALL"),
    # P15 Testing
    "T081": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T082": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    "T083": _tm(scope="USE_CASE_SPECIFIC", mandatory=False),
    "T084": _tm(tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PILOT"),
    "T085": _tm(tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PILOT"),
    "T086": _tm(scope="USE_CASE_SPECIFIC", mandatory=True),
    # P16 Deployment & Hypercare
    "T087": _tm(tiers=["Pilot", "MVP", "Production Grade"], dep_scope="PILOT", scope="PROJECT_SHARED"),
    "T088": _tm(tiers=["MVP", "Production Grade"], dep_scope="PRODUCTION", scope="PROJECT_SHARED"),
    "T089": _tm(tiers=["MVP", "Production Grade"], dep_scope="PRODUCTION", scope="PROJECT_SHARED"),
    "T090": _tm(tiers=["MVP", "Production Grade"], dep_scope="PRODUCTION", scope="PROJECT_SHARED"),
    # P17 Documentation & Handover
    "T091": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T092": _tm(domains=["AI / GenAI", "Hybrid Solutions"], req_caps=["llm"]),
    "T093": _tm(scope="USE_CASE_SPECIFIC", mandatory=False),
    "T094": _tm(scope="PROJECT_SHARED", mandatory=False),
    # P18 PM & Governance
    "T095": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T096": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T097": _tm(scope="PROJECT_SHARED", mandatory=True),
    "T098": _tm(scope="PROJECT_SHARED", mandatory=True),
}


def evaluate_task_applicability_decision(
    task: Dict[str, Any],
    effective_config: Optional[Dict[str, Any]] = None,
    requirement_registry: Optional[List[Dict[str, Any]]] = None,
    *,
    tier: str = "PoC",
    domain: str = "AI / GenAI",
) -> Dict[str, Any]:
    """Authoritative structured task applicability evaluator (Phase 7 & 8).
    Used identically by BOTH task selection (engine.build_tasks) AND validation (validation.py)."""
    tid = str(task.get("task_id") or "")
    meta = STANDARD_TASK_METADATA.get(tid) or _tm(
        req_caps=task.get("required_capabilities"),
        scope=task.get("task_scope") or "USE_CASE_SPECIFIC",
        dep_scope=task.get("deployment_scope") or "ALL",
    )

    def _dec(applicable: bool, status: str, reason: str, cap_refs=None) -> Dict[str, Any]:
        return {
            "task_id": tid,
            "applicable": applicable,
            "status": status,
            "reason": reason,
            "requirement_refs": list(task.get("requirement_refs") or []),
            "capability_refs": list(cap_refs or []),
            "evidence_refs": [],
            "decision_source": "RULE",
            "rule_version": "2.2.0",
            "meta": meta,
        }

    if effective_config is None:
        return _dec(True, "INCLUDED", "Reference parity mode (no effective config)")

    mode = effective_config.get("mode") or "PROJECT_ESTIMATION"
    caps = effective_config.get("capabilities") or {}
    eff_tier = effective_config.get("tier") or tier
    eff_domain = effective_config.get("domain") or domain
    owner_cap = effective_config.get("owner_capability") or ""
    params = effective_config.get("parameters") or {}

    if mode == "REFERENCE_PARITY" and not caps:
        return _dec(True, "INCLUDED", "Reference parity mode")

    # 1. Explicit user exclusion
    if tid in (effective_config.get("excluded_tasks") or []):
        return _dec(False, "EXCLUDED", f"Explicitly excluded by user ({tid})")

    # 2. Domain applicability (Enterprise Integration skips AI-only library tasks unless Hybrid)
    allowed_domains = meta.get("applies_to_domains") or ["ALL"]
    if "ALL" not in allowed_domains and eff_domain not in allowed_domains:
        if not (eff_domain == "Hybrid Solutions" and any(d in ("AI / GenAI", "Enterprise Integration") for d in allowed_domains)):
            return _dec(False, "EXCLUDED", f"Excluded automatically: task domain ({', '.join(allowed_domains)}) does not match '{eff_domain}'")

    # 3. Tier / deployment_scope applicability
    dep_scope = str(meta.get("deployment_scope") or "ALL").upper()
    if eff_tier == "PoC" and dep_scope == "PRODUCTION":
        desc = PRODUCTION_ONLY_TASKS.get(tid) or task.get("task") or tid
        return _dec(False, "EXCLUDED", f"Excluded automatically: production-only task ({desc}) not applicable for PoC tier")

    # 4. Use-case ownership isolation (split projects)
    if owner_cap and task.get("capability") and task.get("capability") != owner_cap:
        return _dec(False, "EXCLUDED", f"Excluded automatically: belongs to '{task['capability']}', not '{owner_cap}'", [task["capability"]])

    # 5. Requirement / parameter evidence overrides for non-AI tasks (T008, T020, T032, T034, T053, T054)
    req_text = " ".join(
        f"{r.get('title', '')} {r.get('description', '')}"
        for r in (requirement_registry or []) if r.get("kind") != "profile"
    ).lower()

    def _pval(name: str, default: float = 0.0) -> float:
        v = params.get(name)
        if isinstance(v, dict):
            v = v.get("value")
        try:
            return float(v) if v not in (None, "") else default
        except (TypeError, ValueError):
            return default

    active = active_capability_set(caps)
    if tid == "T008":
        if ("user_interface" in active or "conversation" in active or _pval("personas") >= 2
                or re.search(r"\b(persona|user journey|stakeholder|reviewer|approver|auditor|analyst|role)\b", req_text)):
            return _dec(True, "INCLUDED", "Persona / user-journey analysis required", ["personas"])
        return _dec(False, "EXCLUDED", "Excluded automatically: no multi-persona or user-journey requirement", ["personas"])

    if tid in ("T020", "T054"):
        if ("integration" in active or _pval("integrations") >= 1
                or re.search(r"\b(integrat|api|erp|sap|sftp|connector|interface|service bus|logic apps|source system)\b", req_text)):
            return _dec(True, "INCLUDED", "System integration / interface requirement confirmed", ["integration"])
        return _dec(False, "EXCLUDED", "Excluded automatically: no integration requirement or interface count", ["integration"])

    if tid == "T053":
        if ("user_interface" in active or _pval("channels") >= 1
                or re.search(r"\b(ui|user interface|dashboard|portal|screen|front[- ]?end|web app|workbench)\b", req_text)):
            return _dec(True, "INCLUDED", "User interface / channel implementation required", ["user_interface"])
        return _dec(False, "EXCLUDED", "Excluded automatically: backend-only scope with no UI/channel requirement", ["user_interface"])

    if tid == "T032":
        if "documents" in active and not caps.get("documents", {}).get("user_excluded"):
            # Skip OCR-heavy parsing if requirements explicitly state structured DB/CSV-only with no files/PDF/images
            if req_text and re.search(r"\b(text[- ]only|plain text|csv only|structured sql)\b", req_text) and not re.search(r"\b(ocr|pdf|scan|screenshot|zip|image)\b", req_text):
                return _dec(False, "EXCLUDED", "Excluded automatically: text-only structured input does not require OCR/layout parsing", ["documents"])
            return _dec(True, "INCLUDED", "Document / multi-format evidence parsing required", ["documents"])
        if re.search(r"\b(ocr|pdf|scan|screenshot|zip file|multi[- ]format|document parsing|extract)\b", req_text) and not caps.get("documents", {}).get("user_excluded"):
            return _dec(True, "INCLUDED", "Document parsing required by requirements", ["documents"])
        return _dec(False, "EXCLUDED", "Excluded automatically: required capability (documents) is not active", ["documents"])

    if tid == "T034":
        if ("documents" in active or "retrieval" in active
                or re.search(r"\b(metadata|taxonomy|classification|evidence organization|tagging|categor)\b", req_text)):
            return _dec(True, "INCLUDED", "Metadata taxonomy / evidence classification required", ["documents"])
        return _dec(False, "EXCLUDED", "Excluded automatically: required capability (documents, retrieval) is not active", ["documents", "retrieval"])

    if tid == "T058":
        if ("user_interface" in active or _pval("channels") >= 1
                or re.search(r"\b(accessibility|wcag|ui|user interface|portal|dashboard|role[- ]based)\b", req_text)):
            return _dec(True, "INCLUDED", "Accessibility conformance for user interface", ["user_interface"])
        return _dec(False, "EXCLUDED", "Excluded automatically: no UI/accessibility requirement", ["user_interface"])

    if tid == "T080":
        if ("llm" in active or "user_interface" in active or "conversation" in active or _pval("channels") >= 1
                or re.search(r"\b(feedback|continuous improvement|reviewer|explanation|sign[- ]off)\b", req_text)):
            return _dec(True, "INCLUDED", "Feedback capture and continuous-improvement loop", ["user_interface"])
        return _dec(False, "EXCLUDED", "Excluded automatically: no user-facing feedback requirement", ["user_interface"])

    # 6. General capability applicability
    req_caps = list(meta.get("required_capabilities") or task.get("required_capabilities") or [])
    if req_caps:
        op = str(meta.get("capability_operator") or "ANY").upper()
        matched = (all(c in active for c in req_caps) if op == "ALL" else bool(active & set(req_caps)))
        if not matched:
            return _dec(
                False,
                "EXCLUDED",
                f"Excluded automatically: required capability ({', '.join(req_caps)}) is not CONFIRMED/DERIVED",
                req_caps,
            )

    return _dec(True, "INCLUDED", "Applicable to effective project configuration", req_caps)


def evaluate_task_applicability(
    task: Dict[str, Any],
    effective_config: Optional[Dict[str, Any]] = None,
    *,
    tier: str = "PoC",
    domain: str = "AI / GenAI",
    requirements: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[bool, str, str, Dict[str, Any]]:
    """Tuple wrapper around evaluate_task_applicability_decision for backward compatibility."""
    d = evaluate_task_applicability_decision(
        task, effective_config, requirements, tier=tier, domain=domain
    )
    return d["applicable"], d["reason"], ", ".join(d["capability_refs"]), d["meta"]

# Approval-gate detection (Problem 6)
APPROVAL_GATE_PATTERN = r"\bqsirt\b|\bhld approval\b|high[- ]level design.*approv|architecture review board|\bsecurity approval\b|\bcab\b|change advisory"


def detect_approval_gates(text: str, duration_weeks: float) -> Dict[str, Any]:
    """Detect mandatory approval gates (e.g. QSIRT, HLD approval, security approval)
    and check whether the planned delivery duration leaves enough time after the gate.
    Never assumes a fixed lead time unless explicitly stated in text."""
    low = (text or "").lower()
    gates = []
    if "qsirt" in low:
        m = re.search(r"qsirt[^.\n]{0,40}?(\d+)\s*week", low)
        lead = int(m.group(1)) if m else 4
        gates.append({"gate": "QSIRT Security Approval", "typical_lead_weeks": lead, "confirmed_lead_time": bool(m)})
    if re.search(r"\bhld\b.*approv|high[- ]level design.*approv", low):
        gates.append({"gate": "High-Level Design (HLD) Approval", "typical_lead_weeks": 1, "confirmed_lead_time": False})
    if re.search(r"architecture review board|\barb\b", low):
        gates.append({"gate": "Architecture Review Board (ARB)", "typical_lead_weeks": 1, "confirmed_lead_time": False})
    if not gates and re.search(APPROVAL_GATE_PATTERN, low):
        gates.append({"gate": "Mandatory Security / Governance Approval", "typical_lead_weeks": 2, "confirmed_lead_time": False})

    max_lead = max((g["typical_lead_weeks"] for g in gates), default=0)
    conflict = bool(gates and duration_weeks and max_lead >= duration_weeks * 0.6)
    alt_weeks = round(max_lead + max(4.0, duration_weeks * 0.6), 1) if conflict else duration_weeks
    return {
        "gates": gates,
        "lead_time_uncertain": any(not g["confirmed_lead_time"] for g in gates),
        "dependency_chain": [
            "Requirements", "High-Level Design",
            *[g["gate"] for g in gates],
            "Environment Access", "Dependent Implementation", "Testing", "PoC Acceptance",
        ] if gates else [],
        "max_lead_weeks": max_lead,
        "schedule_conflict": conflict,
        "alternative_duration_weeks": alt_weeks,
        "scenarios": [
            {"scenario": "Approval completed before start", "estimated_weeks": duration_weeks},
            {"scenario": "Approval runs within timeline", "estimated_weeks": alt_weeks},
            {"scenario": "Approval delayed (+2 weeks)", "estimated_weeks": round(alt_weeks + 2, 1)},
        ] if gates else [],
        "conflict_note": (
            f"Approval gate(s) ({', '.join(g['gate'] for g in gates)}) may require ~{max_lead} week(s) "
            f"(leaving insufficient implementation time inside a {duration_weeks:g}-week plan). "
            f"Suggested feasible alternative: ~{alt_weeks:g} weeks or complete approval before project start."
            if conflict else ""
        ),
    }


def _infer_capability_owner(text: str) -> str:
    """Identify the dominant functional domain capability of a use case or requirement
    so USE_CASE_SPECIFIC tasks never leak across independent use cases."""
    low = (text or "").lower()
    # Weighted domain signals: treasury-specific terms (netting, intercompany, tax clearance, liquidity, entity/currency positions)
    # and audit-specific terms (audit evidence, workpaper, control-rule) outrank incidental words.
    scores = {
        "forecasting": (
            3 * len(re.findall(r"driver[- ]based forecast|always[- ]on.*forecast|sales outlook|version bridge|driver attribution|corporate controlling|investor relations|kpi backtest|forecasting control", low))
            + len(re.findall(r"\bforecast|\bvariance", low))
        ),
        "evidence_processing": (
            3 * len(re.findall(r"audit evidence|workpaper|head of internal audit|control[- ]rule|two[- ]step sign|screenshot|zip file|sox control|personal data in audit", low))
            + len(re.findall(r"\bevidence\b|audit trail|audit control", low))
        ),
        "treasury": (
            3 * len(re.findall(r"treasury|intercompany|netting|liquidity|tax clearance|tax approval|funding proposal|funding[- ]limit|transfer[- ]pricing|no[- ]payment|entity balance|positions per entity|entity and currency|separation[- ]of[- ]duties", low))
            + len(re.findall(r"cash[- ]flow", low))
        ),
    }
    best, val = max(scores.items(), key=lambda x: x[1])
    return best if val > 0 else ""


def select_requirement_specific_tasks(
    requirements: List[Dict[str, Any]],
    *,
    owner_capability: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Derive specialized candidate tasks directly from requirement text (Problem 3 & 5).
    When owner_capability is specified (e.g. inside a split single-use-case project),
    ONLY tasks owned by that capability are selected — preventing cross-use-case leakage."""
    if not requirements:
        return []
    out = []
    for t in CORPORATE_FINANCE_TASKS:
        if owner_capability and t.get("capability") != owner_capability:
            continue
        pat = t["pattern"]
        refs = [
            r["ref"] for r in requirements
            if r.get("kind") != "profile" and re.search(pat, f"{r.get('title', '')} {r.get('description', '')}".lower())
        ]
        if refs:
            clean = {k: v for k, v in t.items() if k != "pattern"}
            clean["requirement_refs"] = refs
            clean["source"] = "Requirement-derived"
            clean["inclusion_reason"] = f"Derived from requirement(s): {', '.join(refs)}"
            out.append(clean)
    return out


# --------------------------------------------------------------------------- Requirement-to-task traceability (Problem 2)
def map_task_requirements(task: Dict[str, Any], requirements: List[Dict[str, Any]]) -> Tuple[List[str], str]:
    """Deterministically link a task to matching requirement refs, or label it as mandatory
    governance/delivery work so no active task is silently untraced."""
    existing = [x for x in (task.get("requirement_refs") or []) if x]
    if existing:
        return existing, task.get("inclusion_reason") or f"Linked to {', '.join(existing)}"
    tid = str(task.get("task_id") or "")
    phase = str(task.get("phase") or "")
    role = str(task.get("primary_role") or "")
    if phase == "P18" or tid in ("T001", "T002", "T003"):
        return ["MANDATORY-GOVERNANCE"], task.get("inclusion_reason") or "Mandatory governance / mobilisation activity"

    func_reqs = [r for r in (requirements or []) if r.get("kind") != "profile" and r.get("ref")]
    if func_reqs:
        # Score by token overlap between task text and requirement title/description
        t_words = {w for w in re.findall(r"[a-z]{4,}", str(task.get("task") or "").lower())}
        t_words -= {"build", "design", "setup", "with", "from", "that", "this", "plan", "test", "testing", "data", "model", "layer"}
        scored = []
        for r in func_reqs:
            r_text = f"{r.get('title', '')} {r.get('description', '')}".lower()
            r_words = {w for w in re.findall(r"[a-z]{4,}", r_text)}
            hits = len(t_words & r_words)
            if phase == "P12" and ("security" in str(r.get("category", "")).lower() or re.search(r"security|rbac|sso|encrypt|audit|privacy|compliance", r_text)):
                hits += 2
            if phase in ("P03", "P06") and re.search(r"ingest|document|data|extract|source|parse|pipeline", r_text):
                hits += 1
            if phase in ("P11", "P15") and re.search(r"test|accept|eval|accuracy|validat|parity|uat", r_text):
                hits += 1
            if hits > 0:
                scored.append((hits, r["ref"]))
        scored.sort(key=lambda x: (-x[0], x[1]))
        if scored:
            top = [ref for _, ref in scored[:3]]
            return top, task.get("inclusion_reason") or f"Mapped by requirement match: {', '.join(top)}"

    meta = STANDARD_TASK_METADATA.get(tid) or {}
    if role in ("PM", "SA", "SEC", "SRE", "APE") or meta.get("mandatory"):
        label = "MANDATORY-GOVERNANCE" if meta.get("scope") == "PROJECT_SHARED" else "MANDATORY-DELIVERY"
        return [label], task.get("inclusion_reason") or "Mandatory foundational / delivery / governance activity"
    req_caps = meta.get("required_capabilities") or []
    if req_caps:
        return [f"CAPABILITY:{req_caps[0]}"], task.get("inclusion_reason") or f"Required by active capability ({', '.join(req_caps)})"
    if phase in ("P03", "P06", "P08", "P10", "P11", "P13", "P14", "P15", "P17"):
        label = "MANDATORY-GOVERNANCE" if meta.get("scope") == "PROJECT_SHARED" else "MANDATORY-DELIVERY"
        return [label], task.get("inclusion_reason") or f"Standard delivery/foundation activity in phase {phase}"
    return [], task.get("inclusion_reason") or ""


def map_task_requirements_detail(task: Dict[str, Any], requirements: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Return structured requirement traceability metadata for Phase 4 & 7."""
    refs, reason = map_task_requirements(task, requirements)
    tid = str(task.get("task_id") or "")
    if str(task.get("source") or "").startswith("Manual"):
        mtype, conf = "APPROVED_MANUAL_JUSTIFICATION", 1.0
    elif refs == ["MANDATORY-GOVERNANCE"] or (refs and refs[0].startswith("CAPABILITY:")):
        mtype, conf = "MANDATORY_DEPENDENCY", 0.90
    elif refs == ["MANDATORY-DELIVERY"]:
        mtype, conf = ("SHARED_FOUNDATION" if tid in SHARED_TASK_IDS else "MANDATORY_DEPENDENCY"), 0.85
    elif refs:
        mtype, conf = "DIRECT_REQUIREMENT", (0.95 if str(tid).startswith(("CF-", "EI-")) else 0.75)
    else:
        mtype, conf = "UNRESOLVED", 0.0
    return {"requirement_refs": refs, "mapping_type": mtype, "mapping_reason": reason, "mapping_confidence": conf}


def classify_requirement_ownership(
    requirements: List[Dict[str, Any]],
    uc_names: List[str],
) -> List[Dict[str, Any]]:
    """Build canonical requirement ownership registry (Phase 5).
    Preserves manual ownership overrides when present on rubric._ownership."""
    # First learn each UC's dominant capability from its name + any requirements explicitly tagged with it
    uc_cap_map: Dict[str, str] = {}
    for u in uc_names:
        c = _infer_capability_owner(u)
        if c:
            uc_cap_map[u] = c
    for r in requirements:
        if r.get("kind") == "profile":
            continue
        text = f"{r.get('title', '')} {r.get('description', '')}".lower()
        for u in uc_names:
            m_uc = re.search(r"\b(uc[-_ ]?\d{1,3})\b", u, re.I)
            if u.lower() in text or (m_uc and re.search(r"\b" + re.escape(m_uc.group(1)) + r"\b", text, re.I)):
                c = _infer_capability_owner(text)
                if c and u not in uc_cap_map:
                    uc_cap_map[u] = c

    out: List[Dict[str, Any]] = []
    for r in requirements:
        if r.get("kind") == "profile":
            continue
        rub = r.get("rubric") if isinstance(r.get("rubric"), dict) else {}
        manual = rub.get("_ownership") if isinstance(rub.get("_ownership"), dict) else None
        if manual and manual.get("scope") in ("PROJECT_SHARED", "USE_CASE_SPECIFIC", "CROSS_USE_CASE", "UNRESOLVED_SCOPE"):
            out.append({
                "requirement_id": r.get("ref") or r.get("id"),
                "primary_use_case_id": manual.get("primary_use_case_id") or "",
                "applicable_use_case_ids": list(manual.get("applicable_use_case_ids") or []),
                "scope": manual["scope"],
                "source_verified": bool(r.get("source_verified", 1)),
                "ownership_confidence": float(manual.get("ownership_confidence") or 1.0),
            })
            continue
        text = f"{r.get('title', '')} {r.get('description', '')}".lower()
        explicit_ucs = [u for u in uc_names if u.lower() in text or (re.search(r"\b(uc[-_ ]?\d{1,3})\b", u, re.I) and re.search(r"\b" + re.escape(re.search(r"\b(uc[-_ ]?\d{1,3})\b", u, re.I).group(1)) + r"\b", text, re.I))]
        if len(explicit_ucs) == 1:
            scope, primary, app, conf = "USE_CASE_SPECIFIC", explicit_ucs[0], explicit_ucs, 0.95
        elif len(explicit_ucs) > 1:
            scope, primary, app, conf = "CROSS_USE_CASE", explicit_ucs[0], explicit_ucs, 0.85
        else:
            # Explicit shared security/governance check ONLY when no domain-specific UC signal is present
            cap_owner = _infer_capability_owner(text)
            cap_ucs = [u for u in uc_names if uc_cap_map.get(u) == cap_owner] if cap_owner else []
            if len(cap_ucs) == 1:
                scope, primary, app, conf = "USE_CASE_SPECIFIC", cap_ucs[0], cap_ucs, 0.8
            elif re.search(r"\b(shared|identity and access|sso|rbac|managed identit|key vault|audit log|landing zone|ci/cd|governance|qsirt|hld|non-production deployment|role-based user)\b", text):
                scope, primary, app, conf = "PROJECT_SHARED", "SHARED", list(uc_names), 0.85
            else:
                scope, primary, app, conf = "UNRESOLVED_SCOPE", "", [], 0.3
        out.append({
            "requirement_id": r.get("ref") or r.get("id"),
            "primary_use_case_id": primary,
            "applicable_use_case_ids": app,
            "scope": scope,
            "source_verified": bool(r.get("source_verified", 1)),
            "ownership_confidence": conf,
        })
    return out


def check_requirement_coverage(
    requirements: List[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
) -> List[str]:
    """Bidirectional coverage check (Phase 7): return mandatory Must/Should requirement refs
    that have no active task covering them."""
    active_refs = set()
    for t in tasks:
        if not t.get("excluded") and float(t.get("effort_days") or 0) > 0:
            for ref in (t.get("requirement_refs") or []):
                active_refs.add(ref)
    uncovered = []
    for r in requirements:
        if r.get("kind") == "profile":
            continue
        if str(r.get("priority") or "Must") in ("Must", "Should") and r.get("ref") and r["ref"] not in active_refs:
            uncovered.append(r["ref"])
    return uncovered


# --------------------------------------------------------------------------- Deliverable-based Shared-Effort Registry (Phases 13-15)
# FULLY_SHARED: genuinely single program-level deliverable reused once across use cases.
# NOT_SHARED: distinct per-use-case deliverables even when task IDs match.
# UNRESOLVED: candidate shared/partial work requiring explicit reuse evidence or architect approval
#             (conservative baseline retains gross effort until approved — never silently removes 12->4 or 20.7->6.9).
FULLY_SHARED_DELIVERABLES = {
    "T001": ("DELIV-KICKOFF", "Program Kick-off, Stakeholder Map & RACI"),
    "T005": ("DELIV-GOVPLAN", "Program Delivery Plan, RAID & Governance Cadence"),
    "T025": ("DELIV-LANDING", "Shared Cloud Landing Zone & Network Foundation"),
    "T030": ("DELIV-TOOLCHAIN", "Shared Repository, Branch Policy & Developer Toolchain"),
    "T095": ("DELIV-PMO", "Program Management & Stakeholder Governance"),
    "T096": ("DELIV-RAID", "Program Risk, Issue, Dependency & Assumption Management"),
    "T097": ("DELIV-PROC", "Vendor, Licence & Procurement Coordination"),
    "T098": ("DELIV-QA-GATE", "Program Deliverable QA & Phase-Gate Reviews"),
}
NOT_SHARED_DELIVERABLES = {
    "T013": "Separate data access, entitlement and data-sharing agreements per source system",
    "T022": "Independent capacity & sizing profile per use case",
    "T029": "Distinct data platform & storage configuration per use case",
    "T070": "Separate DPIA & privacy assessment per processing purpose",
}


def classify_shared_deliverable(
    task_id: str,
    task_name: str,
    occurrences: List[Dict[str, Any]],
    manual_reuse: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify a candidate shared task across multiple use cases using deliverable-based rules.
    Never deduplicates solely because task IDs match.
    Preserves gross effort for UNRESOLVED / NOT_SHARED tasks."""
    manual = (manual_reuse or {}).get(task_id) if isinstance(manual_reuse, dict) else None
    gross = round(sum(float(x.get("effort_days") or 0) for x in occurrences), 2)
    uc_ids = [str(x.get("_project_name") or x.get("owner_use_case_id") or "") for x in occurrences]
    if manual and manual.get("reuse_status") in ("FULLY_SHARED", "PARTIALLY_SHARED", "NOT_SHARED", "UNRESOLVED"):
        st = manual["reuse_status"]
        if st == "FULLY_SHARED":
            foundation = round(max(float(x.get("effort_days") or 0) for x in occurrences), 2)
            uc_eff = 0.0
        elif st == "PARTIALLY_SHARED":
            foundation = round(float(manual.get("shared_effort") or 0.0), 2)
            uc_eff = round(float(manual.get("use_case_specific_effort") or max(0.0, gross - foundation)), 2)
        else:
            foundation, uc_eff = 0.0, gross
        retained = round(min(gross, foundation + uc_eff), 2)
        return {
            "deliverable_id": manual.get("deliverable_id") or f"DELIV-{task_id}",
            "deliverable_name": task_name,
            "reuse_status": st,
            "reuse_evidence": manual.get("reuse_evidence") or "Architect-approved manual reuse decision",
            "applicable_use_case_ids": uc_ids,
            "shared_foundation_effort": foundation,
            "use_case_specific_effort": uc_eff,
            "retained_effort": retained,
            "removed_effort": round(max(0.0, gross - retained), 2),
            "approval_status": "Approved" if manual.get("approved", True) else "Pending",
        }

    if task_id in FULLY_SHARED_DELIVERABLES:
        did, dname = FULLY_SHARED_DELIVERABLES[task_id]
        foundation = round(max(float(x.get("effort_days") or 0) for x in occurrences), 2)
        return {
            "deliverable_id": did,
            "deliverable_name": dname,
            "reuse_status": "FULLY_SHARED",
            "reuse_evidence": "Single program-level foundation/governance deliverable reused across use cases",
            "applicable_use_case_ids": uc_ids,
            "shared_foundation_effort": foundation,
            "use_case_specific_effort": 0.0,
            "retained_effort": foundation,
            "removed_effort": round(max(0.0, gross - foundation), 2),
            "approval_status": "Rule-Verified",
        }

    if task_id in NOT_SHARED_DELIVERABLES:
        return {
            "deliverable_id": f"DELIV-{task_id}",
            "deliverable_name": task_name,
            "reuse_status": "NOT_SHARED",
            "reuse_evidence": NOT_SHARED_DELIVERABLES[task_id],
            "applicable_use_case_ids": uc_ids,
            "shared_foundation_effort": 0.0,
            "use_case_specific_effort": gross,
            "retained_effort": gross,
            "removed_effort": 0.0,
            "approval_status": "Rule-Verified",
        }

    # Candidate partial/shared tasks (T002, T003, T007, T014, T015, T018, T021, T023, T026, T027, T068, T071-T078, T081, T091, T094):
    # Without explicit reuse confirmation, mark UNRESOLVED and retain conservative gross effort (removed = 0).
    return {
        "deliverable_id": f"DELIV-{task_id}",
        "deliverable_name": task_name,
        "reuse_status": "UNRESOLVED",
        "reuse_evidence": "Requires architect confirmation of shared foundation vs use-case-specific scope; gross effort retained conservatively",
        "applicable_use_case_ids": uc_ids,
        "shared_foundation_effort": 0.0,
        "use_case_specific_effort": gross,
        "retained_effort": gross,
        "removed_effort": 0.0,
        "approval_status": "Unresolved",
    }


# --------------------------------------------------------------------------- Per-use-case decomposition (Problem 1)
def decompose_use_cases(
    requirements: List[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    scope_lists: Optional[Dict[str, Any]] = None,
    *,
    is_split_child: bool = False,
) -> List[Dict[str, Any]]:
    """Group requirements and active tasks into independent use-case buckets + SHARED + UNRESOLVED_SCOPE.
    Already-split child projects are NEVER re-decomposed as multi-use-case projects (Defect G)."""
    if is_split_child:
        return []
    uc_names = list((scope_lists or {}).get("use_cases") or [])
    if len(uc_names) < 2:
        found = []
        for r in requirements:
            m = re.search(r"\b(UC[-_ ]?\d{1,3})\b", f"{r.get('title', '')} {r.get('description', '')}", re.I)
            if m and m.group(1).upper().replace(" ", "-") not in found:
                found.append(m.group(1).upper().replace(" ", "-"))
        uc_names = found
    if not uc_names:
        return []

    ownership_rows = classify_requirement_ownership(requirements, uc_names)
    owner_by_ref = {row["requirement_id"]: row for row in ownership_rows}

    buckets: Dict[str, Dict[str, Any]] = {
        name: {"use_case": name, "requirements": [], "task_ids": [], "effort_days": 0.0}
        for name in uc_names
    }
    buckets["SHARED"] = {"use_case": "Shared Infrastructure & Governance", "requirements": [], "task_ids": [], "effort_days": 0.0}
    buckets["UNRESOLVED"] = {"use_case": "UNRESOLVED_SCOPE", "requirements": [], "task_ids": [], "effort_days": 0.0}

    req_to_uc: Dict[str, str] = {}
    for r in requirements:
        if r.get("kind") == "profile":
            continue
        ref = r["ref"]
        own = owner_by_ref.get(ref) or {}
        sc = own.get("scope")
        if sc == "PROJECT_SHARED":
            uc = "SHARED"
        elif sc in ("USE_CASE_SPECIFIC", "CROSS_USE_CASE") and own.get("primary_use_case_id") in buckets:
            uc = own["primary_use_case_id"]
        else:
            uc = "UNRESOLVED"
        req_to_uc[ref] = uc
        buckets[uc]["requirements"].append(ref)

    for t in tasks:
        if t.get("excluded") or float(t.get("effort_days") or 0) <= 0:
            continue
        tid = str(t.get("task_id") or "")
        if t.get("task_scope") == "PROJECT_SHARED" or t.get("phase") == "P18" or tid in SHARED_TASK_IDS:
            uc = "SHARED"
        elif t.get("owner_use_case_id") in buckets:
            uc = t["owner_use_case_id"]
        else:
            refs = [ref for ref in (t.get("requirement_refs") or []) if ref in req_to_uc]
            if refs:
                uc = req_to_uc[refs[0]]
            else:
                cap = t.get("capability") or _infer_capability_owner(str(t.get("task") or ""))
                cap_ucs = [u for u in uc_names if _infer_capability_owner(u) == cap] if cap else []
                uc = cap_ucs[0] if len(cap_ucs) == 1 else "UNRESOLVED"
        buckets[uc]["task_ids"].append(t.get("task_id"))
        buckets[uc]["effort_days"] = round(buckets[uc]["effort_days"] + float(t["effort_days"]), 2)

    return [b for b in buckets.values() if b["requirements"] or b["task_ids"]]
