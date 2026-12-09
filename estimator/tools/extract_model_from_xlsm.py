"""Extract the estimation model (task library, multipliers, roles, config) from the
reference Excel workbook into estimator/data/default_model.json.

Usage:  python -m estimator.tools.extract_model_from_xlsm "reference/AI_Effort_Estimation_Calculator_v1 2.xlsm"

The JSON is client-neutral: it contains coefficients only, never engagement inputs.
"""
import json
import sys
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parent.parent / "data" / "default_model.json"
CAL = Path(__file__).resolve().parents[2] / "admin_data" / "calendars.json"


def _rows(ws, start, end, ncols):
    for r in ws.iter_rows(min_row=start, max_row=end, max_col=ncols, values_only=True):
        if r and r[0] not in (None, ""):
            yield r


MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def _parse_fixed(text: str) -> list:
    """'26 Jan Republic Day; 02-03 Dec National Day' -> [{'md': '01-26', 'name': ...}, ...]"""
    import re
    out = []
    for part in text.split(";"):
        m = re.match(r"\s*(\d{1,2})(?:-(\d{1,2}))?\s+([A-Z][a-z]{2})\s+(.+)", part)
        if not m or m.group(3) not in MONTHS:
            continue
        first, last = int(m.group(1)), int(m.group(2) or m.group(1))
        for day in range(first, last + 1):
            out.append({"md": f"{MONTHS[m.group(3)]:02d}-{day:02d}", "name": m.group(4).strip()})
    return out


def extract(path: str) -> dict:
    wb = openpyxl.load_workbook(path, data_only=True)
    cfg = wb["01 Config"]
    mul = wb["03 Multipliers"]
    lib = wb["04 Task Library"]
    roles = wb["05 Roles"]

    tiers = {}
    for name, kind, src, tgt, *_rest in _rows(mul, 5, 15, 10):
        definition = mul.cell(row=[c.row for c in mul["A"] if c.value == name][0], column=10).value
        tiers[name] = {"kind": kind, "source": src if src != "-" else "", "target": tgt, "definition": definition}

    def table(a, b):
        return {str(r[0]): float(r[1]) for r in _rows(mul, a, b, 2)}

    phases = {}
    for code, name, poc, pilot, mvp, prod, *_ in _rows(mul, 60, 77, 9):
        phases[code] = {"name": name, "PoC": poc, "Pilot": pilot, "MVP": mvp, "Production Grade": prod}

    drivers = {}
    for name, base, elast, *_ in _rows(mul, 45, 54, 5):
        drivers[name] = {"baseline": float(base), "elasticity": float(elast)}

    tasks = []
    for r in lib.iter_rows(min_row=5, max_col=10, values_only=True):
        if not r[0]:
            continue
        tid, ph, _phn, task, prim, sup, base, drv, applies, upl = r
        tasks.append({"task_id": tid, "phase": ph, "task": task, "primary_role": prim,
                      "support_roles": [s.strip() for s in str(sup or "").split(",") if s.strip()],
                      "base_days": float(base), "scale_driver": drv, "applies_to": applies, "uplift": upl})

    role_list = {}
    for code, title, resp, *_ in _rows(roles, 4, 17, 5):
        if code in ("Code",) or str(code).startswith("TOTAL"):
            continue
        role_list[code] = {"title": title, "responsibilities": resp}

    calendars = {}
    if CAL.exists():
        for code, c in json.loads(CAL.read_text(encoding="utf-8")).items():
            calendars[c["country_name"]] = {"code": code, "hours_per_day": c.get("daily_working_hours", 8),
                                            "holidays": [{"date": h["date"], "name": h["name"]} for h in c.get("holidays", [])]}
    by_code = {v["code"]: k for k, v in calendars.items()}
    cal = wb["06 Calendar"]
    for geo, code, fixed, *_ in cal.iter_rows(min_row=10, max_row=40, max_col=4, values_only=True):
        if not geo or not code or code in ("XX", "Code"):
            continue
        name = by_code.get(code, str(geo).replace(" (generic)", ""))
        entry = calendars.setdefault(name, {"code": code, "hours_per_day": 8, "holidays": []})
        entry["recurring"] = _parse_fixed(str(fixed or ""))

    return {
        "model_version": "1.0.0",
        "source": Path(path).name,
        "tiers": tiers,
        "phases": phases,
        "scale_drivers": drivers,
        "scale_floor": float(mul["B56"].value),
        "transition_rework_uplift": float(mul["B17"].value),
        "transition_mobilisation_floor": float(mul["B18"].value),
        "incremental_scope_share": float(mul["B19"].value),
        "complexity": table(21, 24),
        "compliance": table(27, 30),
        "security": table(33, 35),
        "ha_dr": table(38, 41),
        "roles": role_list,
        "tasks": tasks,
        "config": {
            "hours_per_day": float(cfg["B13"].value),
            "working_days_per_week": int(cfg["B14"].value),
            "productive_utilisation": float(cfg["B16"].value),
            "leave_and_buffer": float(cfg["B17"].value),
            "contingency": float(cfg["B18"].value),
            "pm_overhead": float(cfg["B19"].value),
            "max_fte_per_role": float(cfg["B22"].value),
            "max_ramp_per_week": float(cfg["B23"].value),
            "phase_overlap": float(cfg["B24"].value),
            "min_fte_granularity": float(cfg["B25"].value),
            "confidence_threshold": 0.95,
            "max_rounds_per_requirement": 10,
            "range_base_pct": 0.10,
            "range_per_assumption_pct": 0.015,
            "range_cap_pct": 0.35,
        },
        "rate_card": {
            "currency": "USD",
            "is_placeholder": True,
            "day_rates": {code: 200.0 for code in role_list},
        },
        "calendars": calendars,
    }


if __name__ == "__main__":
    model = extract(sys.argv[1])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUT} - {len(model['tasks'])} tasks, {len(model['roles'])} roles, {len(model['tiers'])} tiers")
