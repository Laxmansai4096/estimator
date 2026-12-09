"""Infrastructure sizing: the workbook's '31 Sizing' sheet as code.

Pure arithmetic on the sizing inputs ('02 Inputs' section D) and a few fixed sizing assumptions. Nothing here is written
by the AI. The derivations are described in notes/Estimation_Formulas.md, not on screen.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

# field -> label, typical value (the reference workbook's own defaults), '02 Inputs' cell
INPUTS: Dict[str, Dict[str, Any]] = {
    "named_users": {"label": "Total named users", "typical": 200, "cell": "B34"},
    "concurrent_users": {"label": "Peak concurrent users", "typical": 50, "cell": "B35"},
    "requests_per_day": {"label": "Requests per day", "typical": 2000, "cell": "B36"},
    "peak_rps": {"label": "Peak requests per second", "typical": 3, "cell": "B37"},
    "prompt_tokens": {"label": "Average user prompt tokens", "typical": 500, "cell": "B38"},
    "completion_tokens": {"label": "Average completion tokens", "typical": 2000, "cell": "B39"},
    "top_k": {"label": "Retrieved chunks per request", "typical": 5, "cell": "B40"},
    "chunk_tokens": {"label": "Tokens per chunk", "typical": 512, "cell": "B41"},
    "docs": {"label": "Documents in corpus", "typical": 50000, "cell": "B42"},
    "chunks_per_doc": {"label": "Average chunks per document", "typical": 40, "cell": "B43"},
    "corpus_gb": {"label": "Raw corpus size (GB)", "typical": 1, "cell": "B44"},
    "embed_dims": {"label": "Embedding dimensions", "typical": 1536, "cell": "B45"},
    "retention_months": {"label": "Data retention (months)", "typical": 12, "cell": "B46"},
    "cpu_ms": {"label": "Average CPU-ms per application request", "typical": 120, "cell": "B47"},
    "nonprod_factor": {"label": "Non-production environment factor", "typical": 0.6, "cell": "B49"},
    "growth": {"label": "Annual growth factor", "typical": 1.3, "cell": "B50"},
}
FROM_PROFILE = ("named_users", "concurrent_users", "requests_per_day", "docs")   # delivery parameters that are also sizing inputs

# the workbook's "SIZING ASSUMPTIONS" block
ASSUMPTIONS = {"system_tokens": 350, "days_per_month": 22, "index_overhead": 1.6, "bytes_per_dim": 4, "processed_ratio": 1.4,
               "log_bytes": 12000, "target_cpu": 0.65, "ram_per_vcpu": 4, "vcpu_per_instance": 4, "min_instances": 2}


def _ceil(x: float) -> int:
    return int(math.ceil(x - 1e-9))


def resolve_inputs(saved: Optional[Dict[str, Any]], workbook: Optional[Dict[str, Any]], profile: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each sizing input with its value and where the value comes from: the architect, the workbook, the delivery
    parameters, or a typical value."""
    out = []
    for f, spec in INPUTS.items():
        value, source = spec["typical"], "typical"
        pv = (profile or {}).get(f) if f in FROM_PROFILE else None
        if isinstance(pv, dict) and pv.get("value") not in (None, "") and pv.get("source") != "derived":
            value, source = pv["value"], "parameters"
        if (workbook or {}).get(f) not in (None, ""):
            value, source = workbook[f], "workbook"
        if (saved or {}).get(f) not in (None, ""):
            value, source = saved[f], "architect"
        try:
            value = float(value)
        except (TypeError, ValueError):
            value, source = float(spec["typical"]), "typical"
        out.append({"field": f, "label": spec["label"], "value": value, "source": source})
    return out


def compute(inputs: Dict[str, float], ha_multiplier: float = 1.0) -> List[Dict[str, Any]]:
    """The sizing metrics, in the order and with the names of the workbook's '31 Sizing' sheet."""
    v = {f: float(inputs.get(f, spec["typical"])) for f, spec in INPUTS.items()}
    a = ASSUMPTIONS
    req_month = v["requests_per_day"] * a["days_per_month"]
    context = v["top_k"] * v["chunk_tokens"]
    tok_in = v["prompt_tokens"] + context + a["system_tokens"]
    tok_out = v["completion_tokens"]
    in_month, out_month = tok_in * req_month, tok_out * req_month
    vectors = v["docs"] * v["chunks_per_doc"]
    raw_vec = vectors * v["embed_dims"] * a["bytes_per_dim"] / 1e9
    index = raw_vec * a["index_overhead"]
    chunk_text = vectors * v["chunk_tokens"] * 4 / 1e9
    search = index + chunk_text
    processed = v["corpus_gb"] * a["processed_ratio"]
    logs = req_month * a["log_bytes"] * v["retention_months"] / 1e9
    history = req_month * (tok_in + tok_out) * 4 * v["retention_months"] / 1e9
    storage = v["corpus_gb"] + processed + logs + history
    vcpu = _ceil(v["peak_rps"] * v["cpu_ms"] / 1000 / a["target_cpu"])
    inst = max(a["min_instances"], _ceil(vcpu / a["vcpu_per_instance"]))
    inst_ha = _ceil(inst * ha_multiplier)
    storage_ha, search_ha = storage * ha_multiplier, search * ha_multiplier
    inst_all = _ceil(inst_ha * (1 + v["nonprod_factor"]))
    storage_all = storage_ha * (1 + v["nonprod_factor"])
    rows = [
        ("Workload", "Requests per day", v["requests_per_day"], "requests"),
        ("Workload", "Requests per month", req_month, "requests"),
        ("Workload", "Peak requests per second", v["peak_rps"], "req/s"),
        ("Workload", "Retrieved context tokens per request", context, "tokens"),
        ("Workload", "Total input tokens per request", tok_in, "tokens"),
        ("Workload", "Output tokens per request", tok_out, "tokens"),
        ("Workload", "Input tokens per month", in_month, "tokens"),
        ("Workload", "Output tokens per month", out_month, "tokens"),
        ("Workload", "Total tokens per month", in_month + out_month, "tokens"),
        ("Workload", "Peak tokens per minute", v["peak_rps"] * 60 * (tok_in + tok_out), "tokens/min"),
        ("Knowledge", "Vector count", vectors, "vectors"),
        ("Knowledge", "Raw vector payload", raw_vec, "GB"),
        ("Knowledge", "Vector index footprint", index, "GB"),
        ("Knowledge", "Chunk text and metadata", chunk_text, "GB"),
        ("Knowledge", "Searchable index total", search, "GB"),
        ("Storage", "Raw corpus", v["corpus_gb"], "GB"),
        ("Storage", "Processed corpus", processed, "GB"),
        ("Storage", "Logs and traces at retention", logs, "GB"),
        ("Storage", "Conversation history at retention", history, "GB"),
        ("Storage", "Total persistent storage", storage, "GB"),
        ("Compute", "Application vCPU at peak", vcpu, "vCPU"),
        ("Compute", "Application RAM at peak", vcpu * a["ram_per_vcpu"], "GB"),
        ("Compute", "Instances per production environment", inst, "instances"),
        ("Resilience", "HA/DR footprint multiplier", ha_multiplier, "x"),
        ("Resilience", "Production instances including HA/DR", inst_ha, "instances"),
        ("Resilience", "Production storage including HA/DR", storage_ha, "GB"),
        ("Resilience", "Searchable index including HA/DR", search_ha, "GB"),
        ("Environments", "Non-production footprint factor", v["nonprod_factor"], "x"),
        ("Environments", "Total instances all environments", inst_all, "instances"),
        ("Environments", "Total storage all environments", storage_all, "GB"),
        ("Growth", "Year 2 tokens per month", (in_month + out_month) * v["growth"], "tokens"),
        ("Growth", "Year 2 searchable index", search_ha * v["growth"], "GB"),
        ("Growth", "Year 2 total storage", storage_all * v["growth"], "GB"),
        ("Growth", "Year 2 instances all environments", _ceil(inst_all * v["growth"]), "instances"),
    ]
    return [{"category": c, "metric": m, "value": round(float(x), 4), "unit": u} for c, m, x, u in rows]


METRIC_NAMES = [m["metric"] for m in compute({})]


def quantity(metrics: List[Dict[str, Any]], name: str) -> Optional[float]:
    """The value of the sizing metric a bill-of-materials line is sized by, or None when it has no sizing basis."""
    key = (name or "").strip().lower()
    return next((m["value"] for m in metrics if m["metric"].lower() == key), None)
