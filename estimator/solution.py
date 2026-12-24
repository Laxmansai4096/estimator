"""Solution narrative, technical design, bill of materials and sizing for a project.

The workbook's sheets 11, 12, 30 and 31. Sizing is arithmetic (sizing.py). The narrative, the design and the names of the
items to procure are written by the AI from the clarified requirements, or taken as they are from an uploaded estimator
workbook. Quantities on the bill of materials always come from the sizing, never from the AI.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from . import llm, model_store, sizing, store

SECTIONS = ["Problem restated in business terms", "Solution summary", "Scope - what is in", "Scope - what is explicitly out",
            "Target architecture narrative", "Data flow, end to end", "Model and retrieval strategy", "Integration approach",
            "Security and identity approach", "Responsible AI approach and human oversight",
            "Non-functional approach - performance, availability, resilience", "Operating model after go-live",
            "Key risks and how the design mitigates them", "Options considered and rejected, with the reason"]
COMPONENT_FIELDS = {"purpose": "Purpose in this solution", "technology": "Technology / service choice", "decisions": "Key design decisions",
                    "interfaces": "Interfaces in / out", "data": "Data handled and classification",
                    "scalability": "Scalability and performance approach", "security": "Security and Responsible AI controls",
                    "failure_modes": "Failure modes and mitigation", "dependencies": "Dependencies", "open_items": "Open items"}
BOM_CATEGORIES = ["AI and model services", "Vector and search services", "Data platform and storage", "Compute and hosting",
                  "Integration and API management", "Identity", "Secrets and key management", "Networking and private connectivity",
                  "Observability", "CI/CD and source control", "Security tooling", "Content safety", "Backup and DR", "Non-cloud items"]
ENVIRONMENTS = ["Production", "Non-production", "All"]
UNITS = ["tokens/month", "GB", "instances", "seats", "requests", "endpoints", "vCPU", "licences", "users"]

# Objective of this AI call: Write the solution outline and the technical design of each component from the clarified
# requirements, answers and assumptions, so the estimate comes with a description of what will be built.
SOLUTION_SYSTEM = """You are a principal solution architect writing the solution outline and technical design for one project.
Use ONLY what the clarified requirements, answers, assumptions and delivery parameters say. Do not invent facts about the
client, volumes, systems or commitments. Where the material does not settle something, say that it is open (in the
section, or in a component's open_items) instead of guessing. Do not quote prices. Do not name a product tier or version;
name the kind of service and say that the exact offering is to be verified.
Write plainly, in full sentences, for a reader who was not in the workshops. Each section at most 110 words. Each field of
a component at most 55 words. References are requirement refs such as REQ-001."""

# Objective of this AI call: List what has to be procured or provisioned for the solution (services, licences,
# environments) and say which sizing metric sets each quantity. The AI gives no quantities: the application fills them
# from its own sizing arithmetic.
BOM_SYSTEM = """You are a principal solution architect listing what has to be procured or provisioned for one solution: the
bill of materials. One line per item. Go through the CATEGORIES one by one and list what a real deployment of this
solution needs in each: not only the AI services, but also storage, hosting, identity and sign-in, secrets, network
boundary, logging and monitoring, source control and release pipeline, security tooling, content safety, backup, and
items outside the cloud (licences, people's tools, third-party services). A complete list normally has 12 to 25 lines.
Leave out a category only when the solution truly has no use for it. Do not give quantities or prices: the quantity is taken from the sizing metric you name. For sizing_metric use the
exact name of one of the SIZING METRICS, or NONE when the item is not sized by any of them. For the offering name, name
the kind of service on the stated platform and say it is to be verified; never name a tier, version or price."""


def _clean(v: Any, limit: int = 1500) -> str:
    return " ".join(str(v or "").split())[:limit]


def _context(s: store.Scope) -> str:
    """The clarified picture of the project, as text for a prompt."""
    reqs = [r for r in store.list_requirements(s) if r["kind"] != "profile" and r["priority"] != "Won't"]
    ref = {r["id"]: r["ref"] for r in store.list_requirements(s)}
    prof = store.get_project(s)["profile"] or {}
    scope = (prof.get("_scope") or {}).get("value") or {}
    from .requirements_engine import PROFILE_FIELDS
    lines = ["REQUIREMENTS:"]
    lines += [f"{r['ref']} [{r['category']}/{r['priority']}] {r['title']}: {r['description'][:500]} | understanding: "
              f"{((r['rubric'] or {}).get('_understanding') or {}).get('text', '')[:300]}" for r in reqs]
    answered = [q for q in store.list_client_questions(s) if q.get("answer")]
    if answered:
        lines += ["", "ANSWERED QUESTIONS:"] + [f"{ref.get(q['requirement_id'], '')} Q: {q['question'][:300]} A: {q['answer'][:400]}" for q in answered[:80]]
    asm = [a for a in store.list_assumptions(s) if a["status"] != "rejected"]
    if asm:
        lines += ["", "ASSUMPTIONS:"] + [f"{ref.get(a.get('requirement_id'), '')} {a['text'][:300]}" for a in asm[:80]]
    still_open = [q for q in store.list_client_questions(s) if q["status"] == "open"]
    if still_open:
        lines += ["", "QUESTIONS STILL OPEN:"] + [f"{ref.get(q['requirement_id'], '')} {q['question'][:250]}" for q in still_open[:40]]
    lines += ["", "DELIVERY PARAMETERS:"] + [f"{PROFILE_FIELDS[f]['label']}: {v.get('value')}" + (" (typical value, not confirmed)" if v.get("source") == "derived" else "")
                                             for f, v in prof.items() if f in PROFILE_FIELDS and v.get("value") not in (None, "")]
    if scope:
        needs = [k for k, v in (scope.get("capabilities") or {}).items() if v.get("needed")]
        lines += ["", f"KIND OF SOLUTION: {scope.get('solution_type')}. Building blocks needed: {', '.join(needs)}"]
    return "\n".join(lines)


def generate(s: store.Scope) -> Dict[str, Any]:
    """Write the solution outline, the technical design and the bill of materials with the AI, and keep them on the project."""
    reqs = [r for r in store.list_requirements(s) if r["kind"] != "profile"]
    if not reqs:
        raise ValueError("Analyse the requirements first (step 1). The solution is written from them.")
    ctx = _context(s)
    refs = {r["ref"] for r in reqs}
    prof = store.get_project(s)["profile"] or {}
    n_comp = (prof.get("components") or {})
    want = f"exactly {int(float(n_comp['value']))}" if n_comp.get("value") and n_comp.get("source") != "derived" else "between 4 and 8"
    out = llm.call_json(SOLUTION_SYSTEM, f"""{llm.wrap('client_material', ctx)}

Write these sections, in this order, with these exact names: {json.dumps(SECTIONS)}
Then the technical design: {want} architecture components, one entry each.

Return JSON:
{{"sections": [{{"section": "<name from the list>", "content": "...", "references": ["REQ-..."], "confidence": "High|Medium|Low"}}],
  "components": [{{"component": "<name>", {", ".join(f'"{k}": "{v}"' for k, v in COMPONENT_FIELDS.items())}}}]}}""",
                        max_tokens=14000, required=("sections", "components"))
    sections = []
    by_name = {_clean(x.get("section"), 120).lower(): x for x in out.get("sections") or [] if isinstance(x, dict)}
    for i, name in enumerate(SECTIONS, 1):
        x = by_name.get(name.lower())
        if not x or not _clean(x.get("content")):
            continue
        rr = x.get("references") if isinstance(x.get("references"), list) else str(x.get("references") or "").replace("/", ",").split(",")
        sections.append({"id": f"S{i:03d}", "section": name, "content": _clean(x.get("content"), 2500),
                         "references": ", ".join(r for r in (_clean(v, 12) for v in rr) if r in refs),
                         "confidence": x.get("confidence") if x.get("confidence") in ("High", "Medium", "Low") else "Medium", "source": "AI"})
    components = []
    for x in out.get("components") or []:
        if isinstance(x, dict) and _clean(x.get("component")):
            components.append({"id": f"C{len(components) + 1:03d}", "component": _clean(x.get("component"), 160),
                               **{k: _clean(x.get(k)) for k in COMPONENT_FIELDS}})
    if not sections or not components:
        raise llm.LLMUnavailable("The AI reply did not contain a usable solution. Try again.")

    hosting = (prof.get("hosting") or {}).get("value") or "not stated"
    bom_out = llm.call_json(BOM_SYSTEM, f"""{llm.wrap('client_material', ctx)}

COMPONENTS OF THE DESIGN:
{chr(10).join(f"{c['id']} {c['component']}: {c['technology'][:300]}" for c in components)}

PLATFORM: {hosting}
CATEGORIES: {json.dumps(BOM_CATEGORIES)}
SIZING METRICS: {json.dumps(sizing.METRIC_NAMES)}
ENVIRONMENTS: {json.dumps(ENVIRONMENTS)}

Return JSON:
{{"items": [{{"category": "<one of CATEGORIES>", "component": "<what it is>", "purpose": "<what it does in this solution, naming the component id>",
            "platform": "...", "sku": "<kind of offering, to be verified>", "unit": "<one of {'|'.join(UNITS)}>",
            "sizing_metric": "<one of SIZING METRICS, or NONE>", "environment": "<one of ENVIRONMENTS>",
            "licence": "Consumption|Per-seat|Subscription|Licence|Not known", "note": "<lead time or procurement note, or empty>"}}]}}""",
                            max_tokens=7000, required=("items",))
    bom = []
    metric = {m.lower(): m for m in sizing.METRIC_NAMES}
    for x in bom_out.get("items") or []:
        if not isinstance(x, dict) or not _clean(x.get("component")) or x.get("category") not in BOM_CATEGORIES:
            continue
        named = metric.get(_clean(x.get("sizing_metric"), 80).lower(), "")
        unit = _clean(x.get("unit"), 30)
        if unit not in UNITS:   # the unit of the metric the line is sized by, or none
            unit = next((m["unit"] for m in sizing.compute({}) if m["metric"] == named), "")
        bom.append({"id": f"B{len(bom) + 1:03d}", "category": x["category"], "component": _clean(x.get("component"), 200),
                    "purpose": _clean(x.get("purpose"), 500), "platform": _clean(x.get("platform"), 80), "sku": _clean(x.get("sku"), 300),
                    "unit": unit, "sizing_metric": named,
                    "environment": x.get("environment") if x.get("environment") in ENVIRONMENTS else "All",
                    "licence": _clean(x.get("licence"), 40), "note": _clean(x.get("note"), 400), "source": "AI"})
    bom.sort(key=lambda b: BOM_CATEGORIES.index(b["category"]))
    for i, b in enumerate(bom, 1):
        b["id"] = f"B{i:03d}"
    sol = {"source": "ai", "generated_at": store.now(), "sections": sections, "components": components, "bom": bom}
    extras = store.get_project(s).get("extras") or {}
    extras["solution"] = sol
    store.update_project(s, extras_json=extras)
    store.audit(s, "solution.generate", f"{len(sections)} sections, {len(components)} components, {len(bom)} items")
    return sol


def _workbook(s: store.Scope) -> Dict[str, Any]:
    """What the uploaded estimator workbook (if there is one) holds besides its inputs. Documents uploaded before this
    was read get it read now, once."""
    from pathlib import Path
    from . import documents
    for d in store.list_documents(s):
        meta = d["meta"] or {}
        if "profile" not in meta:
            continue
        if "workbook" not in meta:
            try:
                meta["workbook"] = documents.workbook_extras(Path(d["stored_path"]))
            except Exception:  # noqa: BLE001 - the file may have been moved; the project must still open
                meta["workbook"] = {}
            store._update("documents", s, d["id"], meta_json=meta)
        if meta["workbook"]:
            return dict(meta["workbook"], filename=d["filename"])
    return {}


def extras(s: store.Scope) -> Dict[str, Any]:
    """Everything beyond the effort estimate, ready to show or export: solution, design, sizing, bill of materials, and
    the questions and assumptions an uploaded workbook already carried."""
    p = store.get_project(s)
    saved = p.get("extras") or {}
    wb = _workbook(s)
    sol = saved.get("solution")
    if not sol and wb.get("sections"):
        sol = {"source": "workbook", "generated_at": "", "sections": wb["sections"], "components": wb.get("components", []),
               "bom": wb.get("bom", [])}
    model = model_store.get_model()
    from . import domain_model, effective_config
    prof = p["profile"] or {}
    inputs = sizing.resolve_inputs(saved.get("sizing_inputs"), wb.get("sizing"), prof)
    ha = (prof.get("ha_dr") or {}).get("value") or "None (single instance)"
    ha_mult = float(model["ha_dr"].get(ha, 1))
    scope_obj = prof.get("_scope") if isinstance(prof.get("_scope"), dict) else None
    corpus_text = (p.get("intake_text") or "") + "\n" + "\n".join(d["text"] for d in store.list_documents(s))
    cls = domain_model.classify_solution(corpus_text) if corpus_text.strip() else {}
    eff_cfg = effective_config.build_effective_config(
        project_id=s.project_id,
        profile={k: (v.get("value") if isinstance(v, dict) else v) for k, v in prof.items() if not k.startswith("_")},
        raw_profile=prof,
        scope=scope_obj,
        classification=cls,
        mode=effective_config.MODE_PROJECT_ESTIMATION,
        corpus_text=corpus_text,
    )
    sz_out = sizing.compute_for_domain(
        {i["field"]: i["value"] for i in inputs},
        eff_cfg["domain"],
        capabilities=eff_cfg["capabilities"],
        ha_multiplier=ha_mult,
    )
    metrics = sz_out["metrics"]
    bom = []
    for b in (sol or {}).get("bom", []):
        q = sizing.quantity(metrics, b.get("sizing_metric", ""))
        bom.append(dict(b, quantity=q, sizing_metric="" if q is None else b.get("sizing_metric", "")))
    return {"solution": None if not sol else {k: sol[k] for k in ("source", "generated_at", "sections", "components")},
            "bom": bom, "sizing": {"inputs": inputs, "metrics": metrics, "ha_dr": ha},
            "workbook": {"filename": wb.get("filename", ""), "questions": wb.get("questions", []), "assumptions": wb.get("assumptions", [])}}


def save_sizing_inputs(s: store.Scope, values: Dict[str, Any]) -> None:
    saved = store.get_project(s).get("extras") or {}
    cur = dict(saved.get("sizing_inputs") or {})
    for f, v in values.items():
        if f not in sizing.INPUTS:
            raise ValueError(f"Unknown sizing input {f}")
        if v in (None, ""):
            cur.pop(f, None)
            continue
        try:
            n = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{sizing.INPUTS[f]['label']} must be a number")
        if n < 0:
            raise ValueError(f"{sizing.INPUTS[f]['label']} cannot be negative")
        cur[f] = n
    saved["sizing_inputs"] = cur
    store.update_project(s, extras_json=saved)
    store.audit(s, "sizing.inputs", ", ".join(f"{k}={v:g}" for k, v in cur.items())[:300])
