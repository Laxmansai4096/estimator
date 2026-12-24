"""Centralized EffectiveProjectConfig for deterministic estimation pipelines.

Unifies domain classification, capability states, parameter provenance, role/phase
exclusions, and execution mode (REFERENCE_PARITY vs PROJECT_ESTIMATION) so every
downstream module (task selection, effort calculation, scheduling, sizing,
validation, exports, consolidation) reads one authoritative configuration.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

CONFIG_VERSION = "1.0.0"

MODE_REFERENCE_PARITY = "REFERENCE_PARITY"
MODE_PROJECT_ESTIMATION = "PROJECT_ESTIMATION"

VALID_CAPABILITY_STATES = ("CONFIRMED", "DERIVED", "PROPOSED", "EXCLUDED", "UNKNOWN")


def normalize_capabilities(
    raw_caps: Optional[Dict[str, Any]],
    *,
    corpus_text: str = "",
    allow_derived_inference: bool = True,
) -> Dict[str, Dict[str, Any]]:
    """Normalize capability definitions into canonical state objects.

    Rules:
    - EXCLUDED is sticky and can never be reactivated by AI inference.
    - PROPOSED never activates implementation tasks unless user_approved=True.
    - Only CONFIRMED, valid DERIVED, and explicitly approved PROPOSED activate tasks.
    """
    from . import scoping
    out: Dict[str, Dict[str, Any]] = {}
    raw = raw_caps or {}
    low = (corpus_text or "").lower()

    for key in scoping.CAPABILITIES:
        val = raw.get(key)
        if isinstance(val, dict):
            state = str(val.get("state") or "").upper()
            needed = bool(val.get("needed"))
            user_approved = bool(val.get("user_approved"))
            user_excluded = bool(val.get("user_excluded")) or state == "EXCLUDED"
            by = str(val.get("by") or "scope")
            quote = str(val.get("quote") or "")
            if user_excluded or (state == "" and "needed" in val and not needed and by == "architect"):
                out[key] = {
                    "state": "EXCLUDED", "needed": False, "user_approved": False,
                    "user_excluded": True, "by": by, "quote": "",
                }
                continue
            if state not in VALID_CAPABILITY_STATES:
                if needed and by == "architect":
                    state = "CONFIRMED"
                    user_approved = True
                elif needed and quote:
                    state = "CONFIRMED"
                elif needed:
                    state = "DERIVED"
                elif allow_derived_inference and low:
                    state = "UNKNOWN"
                else:
                    state = "EXCLUDED"
            if state == "PROPOSED" and user_approved:
                needed = True
            elif state == "PROPOSED":
                needed = False
            elif state in ("CONFIRMED", "DERIVED"):
                needed = True
            else:
                needed = False
            out[key] = {
                "state": state,
                "needed": needed,
                "user_approved": user_approved,
                "user_excluded": False,
                "by": by,
                "quote": quote,
            }
        elif isinstance(val, bool):
            out[key] = {
                "state": "CONFIRMED" if val else "EXCLUDED",
                "needed": val,
                "user_approved": val,
                "user_excluded": not val,
                "by": "architect",
                "quote": "",
            }
        else:
            out[key] = {
                "state": "UNKNOWN",
                "needed": False,
                "user_approved": False,
                "user_excluded": False,
                "by": "missing",
                "quote": "",
            }

    # Preserve any extra domain capability keys (e.g. middleware_migration, workflow_orchestration)
    for key, val in raw.items():
        if key in out:
            continue
        if isinstance(val, dict):
            st = str(val.get("state") or ("CONFIRMED" if val.get("needed") else "EXCLUDED")).upper()
            if st not in VALID_CAPABILITY_STATES:
                st = "CONFIRMED" if val.get("needed") else "UNKNOWN"
            out[key] = {
                "state": st,
                "needed": st in ("CONFIRMED", "DERIVED") or (st == "PROPOSED" and bool(val.get("user_approved"))),
                "user_approved": bool(val.get("user_approved")),
                "user_excluded": st == "EXCLUDED",
                "by": str(val.get("by") or "scope"),
                "quote": str(val.get("quote") or ""),
            }
        elif isinstance(val, bool):
            out[key] = {
                "state": "CONFIRMED" if val else "EXCLUDED",
                "needed": val,
                "user_approved": val,
                "user_excluded": not val,
                "by": "architect",
                "quote": "",
            }
    return out


def _infer_capabilities_from_evidence(
    prof: Dict[str, Any],
    reqs: List[Dict[str, Any]],
    corpus_text: str,
    classification: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Deterministically derive capability states from requirements, scale drivers, and corpus text."""
    import re
    req_text = " ".join(f"{r.get('title', '')} {r.get('description', '')}" for r in (reqs or []) if r.get("kind") != "profile")
    combined = f"{corpus_text or ''}\n{req_text}".lower()
    pdom = (classification or {}).get("primary_domain") or prof.get("domain") or ""
    sub = (classification or {}).get("solution_subtype") or ""
    out: Dict[str, Any] = {}

    # Integration & UI & Personas (non-AI capabilities — never gated by AI/RAG)
    if float(prof.get("integrations") or 0) > 0 or re.search(r"\b(integrat|api|erp|sap|sftp|connector|interface|service bus|logic apps)\b", combined):
        out["integration"] = {"state": "DERIVED", "needed": True, "by": "evidence"}
    if float(prof.get("channels") or 0) > 0 or re.search(r"\b(ui|user interface|dashboard|portal|screen|front[- ]end|web app|workbench)\b", combined):
        out["user_interface"] = {"state": "DERIVED", "needed": True, "by": "evidence"}
    if re.search(r"\b(ocr|pdf|scan|screenshot|zip file|document|parse|extract|multi[- ]format|workpaper)\b", combined):
        out["documents"] = {"state": "DERIVED", "needed": True, "by": "evidence"}
    if re.search(r"\b(rag|retrieval[- ]augmented|vector|semantic search|embeddings?|knowledge[- ]base)\b", combined):
        out["retrieval"] = {"state": "DERIVED", "needed": True, "by": "evidence"}
    if re.search(r"\b(fine[- ]?tun|lora|qlora)\b", combined):
        out["fine_tuning"] = {"state": "DERIVED", "needed": True, "by": "evidence"}
    if re.search(r"\b(chatbot|conversational|dialogue|copilot)\b", combined):
        out["conversation"] = {"state": "DERIVED", "needed": True, "by": "evidence"}

    if pdom == "Enterprise Integration":
        out["integration"] = {"state": "DERIVED", "needed": True, "by": "domain_model"}
        if "Middleware" in sub or "biztalk" in combined:
            out["middleware_migration"] = {"state": "DERIVED", "needed": True, "by": "domain_model"}
        out["workflow_orchestration"] = {"state": "DERIVED", "needed": True, "by": "domain_model"}
    elif pdom == "Predictive Machine Learning":
        out["predictive_ml"] = {"state": "DERIVED", "needed": True, "by": "domain_model"}
    elif pdom in ("AI / GenAI", "Hybrid Solutions"):
        if (classification or {}).get("ai_application_required", True) and re.search(
            r"\b(llm|genai|gen ai|gpt|gemini|claude|explanation|plain[- ]language|narrative|follow[- ]up question|summar|ai support)\b",
            combined,
        ):
            out["llm"] = {"state": "DERIVED", "needed": True, "by": "domain_model"}
        if re.search(r"\b(predictive ml|machine learning|time[- ]series model|anomaly|unusual[- ]submission|liquidity forecasting)\b", combined):
            out["predictive_ml"] = {"state": "DERIVED", "needed": True, "by": "domain_model"}
    return out


def build_effective_config(
    *,
    project_id: str = "",
    parent_project_id: str = "",
    use_case_id: str = "",
    consolidation_group_id: str = "",
    owner_capability: str = "",
    estimate_version: Optional[int] = None,
    model_version: str = "1.2.0",
    profile: Optional[Dict[str, Any]] = None,
    raw_profile: Optional[Dict[str, Any]] = None,
    scope: Optional[Dict[str, Any]] = None,
    requirements: Optional[List[Dict[str, Any]]] = None,
    classification: Optional[Dict[str, Any]] = None,
    excluded_tasks: Optional[List[str]] = None,
    excluded_roles: Optional[List[str]] = None,
    excluded_phases: Optional[List[str]] = None,
    role_capacities: Optional[Dict[str, float]] = None,
    manual_overrides: Optional[Dict[str, Any]] = None,
    mode: str = MODE_PROJECT_ESTIMATION,
    corpus_text: str = "",
) -> Dict[str, Any]:
    """Construct the single normalized EffectiveProjectConfig consumed by all modules."""
    prof = dict(profile or {})
    rprof = dict(raw_profile or {})
    raw_caps = (scope or {}).get("capabilities") if isinstance(scope, dict) else None
    missing_scope = raw_caps is None

    if mode == MODE_PROJECT_ESTIMATION and missing_scope:
        from . import domain_model
        cls = classification or (domain_model.classify_solution(corpus_text) if corpus_text.strip() else {})
        derived_caps = _infer_capabilities_from_evidence(prof, requirements or [], corpus_text, cls)
        caps = normalize_capabilities(derived_caps, corpus_text=corpus_text, allow_derived_inference=True)
    elif mode == MODE_REFERENCE_PARITY and missing_scope:
        caps = {}
    else:
        caps = normalize_capabilities(raw_caps, corpus_text=corpus_text)

    # Parameter provenance: preserve assumed/confirmed/derived/unknown status
    param_provenance: Dict[str, Dict[str, Any]] = {}
    for k, v in prof.items():
        if str(k).startswith("_"):
            continue
        meta = rprof.get(k) if isinstance(rprof.get(k), dict) else {}
        src = meta.get("source") or "assumed"
        confirmed = bool(meta.get("confirmed")) or src in ("client", "document", "confirmed")
        status = meta.get("status") or (
            "Confirmed" if confirmed else
            "Derived" if src == "derived" else
            "Assumed" if src == "architect" else
            "Unknown" if v in (None, "") else "Assumed"
        )
        param_provenance[k] = {
            "value": v,
            "status": status,
            "source": src,
            "confirmed": confirmed,
        }

    domain_eff = (classification or {}).get("primary_domain") or prof.get("domain") or "AI / GenAI"
    cfg = {
        "config_version": CONFIG_VERSION,
        "mode": mode,
        "missing_scope_capabilities": missing_scope,
        "project_id": project_id,
        "parent_project_id": parent_project_id,
        "use_case_id": use_case_id,
        "consolidation_group_id": consolidation_group_id,
        "estimate_version": estimate_version,
        "model_version": model_version,
        "owner_capability": owner_capability,
        "domain": domain_eff,
        "profile_domain": prof.get("domain") or "AI / GenAI",
        "tier": prof.get("tier") or "PoC",
        "capabilities": caps,
        "parameters": param_provenance,
        "excluded_tasks": sorted(set(excluded_tasks or [])),
        "excluded_roles": sorted(set(excluded_roles or [])),
        "excluded_phases": sorted(set(excluded_phases or [])),
        "role_capacities": dict(role_capacities or {}),
        "manual_overrides": dict(manual_overrides or {}),
        "source_evidence": {
            "classification": classification or {},
            "scope_enabled": bool((scope or {}).get("enabled", True)) if isinstance(scope, dict) else False,
        },
    }
    digest = hashlib.sha256(json.dumps({
        "mode": mode, "domain": cfg["domain"], "tier": cfg["tier"],
        "capabilities": caps, "excluded_roles": cfg["excluded_roles"],
        "excluded_phases": cfg["excluded_phases"], "owner_capability": owner_capability,
    }, sort_keys=True).encode()).hexdigest()[:12]
    cfg["config_hash"] = digest
    return cfg
