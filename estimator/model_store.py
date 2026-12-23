"""Admin-editable estimation model (task library, coefficients, rate card, calendars).

The shipped default lives in estimator/data/default_model.json (extracted from the reference workbook).
Admin edits are validated and saved to estimator_data/model.json with a bumped version. Every estimate
stores a full copy of the model it was computed with, so approved estimates stay reproducible.
"""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any, Dict, List

from . import store

DEFAULT = Path(__file__).resolve().parent / "data" / "default_model.json"
_lock = threading.Lock()
_cache: Dict[str, Any] = {}


def _file() -> Path:
    return store.DATA_DIR / "model.json"


def get_model() -> Dict[str, Any]:
    with _lock:
        f = _file()
        key = str(f.stat().st_mtime_ns) if f.exists() else "default"
        if _cache.get("key") != key:
            src = f if f.exists() else DEFAULT
            _cache["model"] = json.loads(src.read_text(encoding="utf-8"))
            _cache["key"] = key
        return copy.deepcopy(_cache["model"])


def validate(m: Dict[str, Any]) -> List[str]:
    errs = []
    for k in ("tiers", "phases", "scale_drivers", "complexity", "compliance", "security", "ha_dr", "roles", "tasks",
              "config", "rate_card"):
        if k not in m:
            errs.append(f"missing section '{k}'")
    if errs:
        return errs
    ids = set()
    for t in m["tasks"]:
        tid = t.get("task_id")
        if tid in ids:
            errs.append(f"duplicate task id {tid}")
        ids.add(tid)
        if t.get("phase") not in m["phases"]:
            errs.append(f"{tid}: unknown phase {t.get('phase')}")
        if t.get("primary_role") not in m["roles"]:
            errs.append(f"{tid}: unknown role {t.get('primary_role')}")
        if t.get("scale_driver") not in m["scale_drivers"]:
            errs.append(f"{tid}: unknown driver {t.get('scale_driver')}")
        if t.get("applies_to") not in ("BOTH", "AI", "GEN"):
            errs.append(f"{tid}: applies_to must be BOTH, AI or GEN")
        try:
            if float(t.get("base_days")) < 0:
                errs.append(f"{tid}: negative base days")
        except (TypeError, ValueError):
            errs.append(f"{tid}: base_days must be a number")
    c = m["config"]
    for k, lo, hi in (("contingency", 0, 1), ("pm_overhead", 0, 1), ("phase_overlap", 0, 0.95),
                      ("productive_utilisation", 0.1, 1), ("leave_and_buffer", 0, 0.5), ("confidence_threshold", 0.5, 1),
                      ("max_fte_per_role", 0.25, 100), ("max_ramp_per_week", 0.25, 500),
                      ("hours_per_day", 1, 24), ("working_days_per_week", 1, 7)):
        try:
            if not lo <= float(c.get(k)) <= hi:
                errs.append(f"config.{k} must be between {lo} and {hi}")
        except (TypeError, ValueError):
            errs.append(f"config.{k} must be a number")
    if not errs and float(c["working_days_per_week"]) != int(float(c["working_days_per_week"])):
        errs.append("config.working_days_per_week must be a whole number")
    for geo, cal in (m.get("calendars") or {}).items():
        w = (cal or {}).get("weekend")
        if w is None:
            continue
        if (not isinstance(w, list) or any(not isinstance(x, int) or isinstance(x, bool) or not 0 <= x <= 6 for x in w)
                or len(set(w)) > 6):
            errs.append(f"calendar {geo}: weekend must list days of the week as numbers 0 (Monday) to 6 (Sunday), leaving at least one working day")
    cards = m.get("rate_cards") or {}
    if not isinstance(cards, dict):
        errs.append("rate_cards must be an object keyed by delivery location")
        cards = {}
    for geo, card in cards.items():
        if geo not in m.get("calendars", {}):
            errs.append(f"rate card for unknown delivery location {geo}")
        if not isinstance(card, dict) or not str(card.get("currency") or "").strip():
            errs.append(f"rate card for {geo} needs a currency")
            continue
        for r, v in (card.get("day_rates") or {}).items():
            if r not in m["roles"]:
                errs.append(f"rate card for {geo} has unknown role {r}")
            try:
                if float(v) < 0:
                    errs.append(f"rate card for {geo}: {r} cannot be negative")
            except (TypeError, ValueError):
                errs.append(f"rate card for {geo}: {r} must be a number")
    for r, v in m["rate_card"].get("day_rates", {}).items():
        if r not in m["roles"]:
            errs.append(f"rate card has unknown role {r}")
        try:
            float(v)
        except (TypeError, ValueError):
            errs.append(f"rate for {r} must be a number")
    return errs


def save_model(m: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    errs = validate(m)
    if errs:
        raise ValueError("; ".join(errs[:10]))
    cur = get_model()
    major, minor, patch = (cur.get("model_version", "1.0.0").split(".") + ["0", "0"])[:3]
    m["model_version"] = f"{major}.{int(minor) + 1}.0"
    m["last_edited_by"] = user["username"]
    m["last_edited_at"] = store.now()
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_file())
    return get_model()


def reset_model() -> None:
    if _file().exists():
        _file().unlink()
