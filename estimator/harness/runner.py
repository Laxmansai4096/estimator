"""Runs each benchmark project through the real application (HTTP API, store, engine, exports) and scores the result.

A simulated architect drives the app the way a person would: analyse, park every question for its suggested owner,
take a draft estimate, bring the answers back (typed, filled-in Excel sheet, or pasted reply), accept tailoring,
take the final estimate, export, submit and review. The AI provider is replaced by an analyst from analysts.py,
or left as the configured provider when `live` is set.
"""
from __future__ import annotations

import asyncio
import io
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .. import api as api_module
from .. import engine, llm, model_store
from .. import requirements_engine as rq
from . import analysts as A
from . import cases as C
from .checks import check

STOP = set("the a an of to and or in on for with by is are be as at from that this it its each every all any must will "
           "can which who what how does do when than then into per not no".split())


class API:
    """Sync adapter over the ASGI app. Server errors come back as 500 responses instead of exceptions."""

    def __init__(self):
        self.errors: List[str] = []

    def request(self, method: str, url: str, **kw) -> httpx.Response:
        async def go():
            transport = httpx.ASGITransport(app=api_module.app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://harness") as c:
                return await c.request(method, url, **kw)
        r = asyncio.run(go())
        if r.status_code >= 500:
            self.errors.append(f"{method} {url.split('/api/')[-1][-60:]} -> {r.status_code}")
        return r

    def get(self, url, **kw): return self.request("GET", url, **kw)
    def post(self, url, **kw): return self.request("POST", url, **kw)
    def put(self, url, **kw): return self.request("PUT", url, **kw)


def _tokens(t: str) -> set:
    return {w for w in re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).split() if w not in STOP and len(w) > 2}


def _overlap(a: str, b: str) -> float:
    x, y = _tokens(a), _tokens(b)
    return len(x & y) / max(1, min(len(x), len(y)))


def map_requirements(app_reqs: List[Dict[str, Any]], case: Dict[str, Any]) -> Dict[str, int]:
    """app requirement id -> index (1-based) of the gold requirement it corresponds to; 0 for the delivery parameters."""
    pairs = []
    for r in app_reqs:
        if r["kind"] == "profile":
            continue
        for i, g in enumerate(case["requirements"], 1):
            s = max(_overlap(r.get("source_quote") or "", g["statement"]), _overlap(r["title"] + " " + r["description"][:300], g["title"] + " " + g["statement"]))
            pairs.append((s, r["id"], i))
    out, used = {r["id"]: 0 for r in app_reqs if r["kind"] == "profile"}, set()
    for s, rid, i in sorted(pairs, reverse=True):
        if s >= 0.5 and rid not in out and i not in used:
            out[rid] = i
            used.add(i)
    return out


def find_gap(case: Dict[str, Any], gold_idx: Optional[int], dimension: str, fields: List[str], question: str) -> Optional[Dict[str, Any]]:
    if gold_idx is None:
        return None
    for g in C.gap_list(case):
        if g["req_index"] != gold_idx:
            continue
        dims = set((dimension or "").split(",")) | set(fields or [])
        if g["dimension"] in dims or _overlap(question, g["question"]) >= 0.5:
            return g
    return None


# --------------------------------------------------------------------------- one project
class Run:
    def __init__(self, api: API, case: Dict[str, Any], analyst: str, tag: str, live: bool = False):
        self.api, self.case, self.analyst_name, self.live = api, case, analyst, live
        self.h = self._login(f"harness_{tag}")
        cid = api.post("/api/clients", json={"name": f"{case['client']} [{tag}]", "industry": case["industry"]}, headers=self.h).json()["id"]
        pid = api.post(f"/api/clients/{cid}/projects", json={"name": case["project"]}, headers=self.h).json()["id"]
        self.cid, self.pid, self.b = cid, pid, f"/api/clients/{cid}/projects/{pid}"
        self.asked: List[Dict[str, Any]] = []
        self.problems: List[str] = []
        self.map: Dict[str, int] = {}
        if not live:
            self.analyst = A.Analyst(case, "" if analyst == "reference" else analyst)
            llm.call_json = self.analyst
            llm.is_configured = lambda: True

    def _login(self, name: str, role: str = "ARCHITECT") -> Dict[str, str]:
        tok = self.api.post("/api/login", json={"username": name, "role": role}).json()["token"]
        return {"Authorization": f"Bearer {tok}"}

    def state(self) -> Dict[str, Any]:
        st = self.api.get(self.b, headers=self.h).json()
        self.map = map_requirements(st["requirements"], self.case)
        return st

    # ------------------------------------------------------------------ first pass
    def analyse(self) -> bool:
        self.api.put(self.b + "/intake", json={"text": C.brief(self.case)}, headers=self.h)
        r = self.api.post(self.b + "/analyze", headers=self.h)
        if r.status_code != 200:
            self.problems.append(f"analyse failed: {r.status_code} {r.text[:160]}")
            return False
        self.next = r.json()["next"]
        return True

    def _record(self, req: Dict[str, Any]) -> Dict[str, Any]:
        if not self.map or req["id"] not in self.map:
            self.state()
        q = req["pending"]
        fields = q.get("fields") if isinstance(q.get("fields"), list) else []
        item = {"rid": req["id"], "ref": req["ref"], "gold": self.map.get(req["id"]), "dimension": str(q.get("dimension") or ""),
                "fields": fields, "owner": q.get("owner") or "", "question": str(q.get("question") or "")}
        item["gap"] = find_gap(self.case, item["gold"], item["dimension"], fields, item["question"])
        self.asked.append(item)
        return item

    def drive(self, policy: str, limit: int = 200) -> None:
        """policy: park (send every question to its owner), vague (answer without saying anything), answer (use the answer key)."""
        n = self.next
        for _ in range(limit):
            if n.get("done"):
                break
            req = n.get("requirement")
            if not req:
                r = self.api.post(self.b + "/next", headers=self.h)
            else:
                item = self._record(req)
                if policy == "vague":
                    body = {"mode": "answer", "text": A.VAGUE_ANSWER}
                elif policy == "answer":
                    body = {"mode": "answer", "text": item["gap"]["answer"]} if item["gap"] else {"mode": "unknown"}
                else:
                    body = {"mode": "park", "owner": item["owner"]}
                r = self.api.post(self.b + f"/requirements/{req['id']}/answer", json=body, headers=self.h)
            if r.status_code != 200:
                self.problems.append(f"clarification step failed: {r.status_code} {r.text[:160]}")
                break
            n = r.json()
        else:
            self.problems.append(f"clarification did not finish within {limit} steps")
        self.next = n

    # ------------------------------------------------------------------ second pass
    def bring_answers(self, channel: str, part: str = "all") -> Dict[str, Any]:
        """part: 'parameters' (questions on delivery parameters), 'requirements' (the rest) or 'all'."""
        st = self.state()
        open_qs = [q for q in st["client_questions"] if q["status"] == "open"]
        if part != "all":
            open_qs = [q for q in open_qs if (self.map.get(q["requirement_id"]) == 0) == (part == "parameters")]
        gold, other = [], []
        for q in open_qs:
            g = find_gap(self.case, self.map.get(q["requirement_id"]), q["dimension"], [], q["question"])
            (gold if g else other).append((q, g))
        applied = 0
        if channel == "typed":
            for q, g in gold:
                r = self.api.post(self.b + f"/client-questions/{q['id']}/answer", json={"answer": g["answer"]}, headers=self.h)
                applied += r.status_code == 200
        elif channel == "sheet" and gold:
            import openpyxl
            data = self.api.get(self.b + "/open-questions.xlsx", headers=self.h).content
            wb = openpyxl.load_workbook(io.BytesIO(data))
            answers = {q["id"]: g["answer"] for q, g in gold}
            for ws in wb.worksheets:
                head = [str(c.value or "").strip().lower() for c in ws[1]]
                if "id" in head and "answer" in head:
                    for row in ws.iter_rows(min_row=2):
                        qid = row[head.index("id")].value
                        if qid in answers:
                            row[head.index("answer")].value = answers[qid]
            buf = io.BytesIO()
            wb.save(buf)
            r = self.api.post(self.b + "/open-questions/import", headers=self.h,
                              files={"file": ("answers.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
            applied = r.json().get("applied", 0) if r.status_code == 200 else 0
            if r.status_code != 200:
                self.problems.append(f"sheet import failed: {r.status_code} {r.text[:160]}")
        elif channel == "paste" and gold:
            text = "Hi,\n\nThanks for the questions. Our answers are below.\n\n" + "\n\n".join(g["answer"] for _, g in gold) + "\n\nRegards"
            r = self.api.post(self.b + "/open-questions/match", json={"text": text}, headers=self.h)
            props = r.json().get("proposals", []) if r.status_code == 200 else []
            ok = [p for p in props if p.get("verified")]
            if ok:
                r = self.api.post(self.b + "/open-questions/answers", headers=self.h,
                                  json={"items": [{"question_id": p["question_id"], "answer": p["answer"]} for p in ok], "source": "reply"})
                applied = r.json().get("applied", 0) if r.status_code == 200 else 0
        if other:
            self.api.post(self.b + "/open-questions/assume", json={"question_ids": [q["id"] for q, _ in other]}, headers=self.h)
        before = len(self.asked)
        r = self.api.post(self.b + "/next", headers=self.h)
        self.next = r.json() if r.status_code == 200 else {"done": True}
        self.drive("answer")
        return {"expected": len(gold), "applied": applied, "assumed_other": len(other), "follow_ups": len(self.asked) - before}

    def estimate(self) -> Optional[Dict[str, Any]]:
        r = self.api.post(self.b + "/estimates", headers=self.h)
        if r.status_code != 200 or "result" not in r.json():
            self.problems.append(f"estimate failed: {r.status_code} {r.text[:160]}")
            return None
        return r.json()


def _profile_values(st: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v.get("value") for k, v in (st.get("profile") or {}).items() if not k.startswith("_")}


def _same(a: Any, b: Any) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a) == str(b)


def _first_pass_metrics(run: Run, st: Dict[str, Any], thr: float) -> Dict[str, Any]:
    case = run.case
    gaps = C.gap_list(case)
    reqs = [r for r in st["requirements"] if r["kind"] != "profile"]
    mapped = {i for rid, i in run.map.items() if i}
    hit = {(a["gap"]["req_index"], a["gap"]["dimension"]) for a in run.asked if a["gap"]}
    false_asks = [a for a in run.asked if not a["gap"]]
    owned = [a for a in run.asked if a["gap"]]
    owner_ok = sum(1 for a in owned if a["owner"] == a["gap"]["owner"])
    gapped = {i for i, r in enumerate(case["requirements"], 1) if r["gaps"]}
    false_clarified, clear_waiting = [], []
    verified = unverified = 0
    for r in reqs:
        gi = run.map.get(r["id"])
        resolved = r["status"] in rq.RESOLVED
        if gi in gapped and (resolved or r["confidence"] >= thr):
            false_clarified.append(r["ref"])
        if gi and gi not in gapped and not (r["status"] == "clarified" and r["confidence"] >= thr):
            clear_waiting.append(r["ref"])
        if gi is None and resolved:
            false_clarified.append(r["ref"] + " (not in the brief)")
        for k, d in (r.get("rubric") or {}).items():
            if not k.startswith("_") and isinstance(d, dict):
                verified += len(d.get("evidence") or [])
                unverified += len(d.get("unverified_evidence") or [])
    seen: Dict[Tuple[str, str], int] = {}
    for a in run.asked:
        key = (a["rid"], re.sub(r"\W+", " ", a["question"].lower()).strip())
        seen[key] = seen.get(key, 0) + 1
    per_req: Dict[str, int] = {}
    for a in run.asked:
        per_req[a["ref"]] = per_req.get(a["ref"], 0) + 1
    return {"requirements_gold": len(case["requirements"]), "requirements_found": len(mapped), "requirements_extra": len(reqs) - len(mapped),
            "gaps_gold": len(gaps), "gaps_asked": len(hit), "false_questions": len(false_asks),
            "false_question_examples": [f"{a['ref']} [{a['dimension']}] {a['question'][:90]}" for a in false_asks[:3]],
            "owner_correct": owner_ok, "owner_total": len(owned), "false_clarified": false_clarified, "clear_not_clarified": clear_waiting,
            "evidence_verified": verified, "evidence_unverified": unverified,
            "max_repeat_of_one_question": max(seen.values(), default=0), "max_questions_on_one_requirement": max(per_req.values(), default=0),
            "questions_asked": len(run.asked), "project_confidence": (st.get("readiness") or {}).get("project_confidence"),
            "open_questions": (st.get("readiness") or {}).get("open_client_questions")}


# --------------------------------------------------------------------------- reference analyst (or live AI): full journey
def run_full(api: API, case: Dict[str, Any], model, live: bool = False) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    cid, checks = case["id"], []
    cat, thr = "Clarification workflow", model["config"]["confidence_threshold"]
    label = "live AI" if live else "reference analyst"

    def add(key, name, ok, detail="", category=cat):
        checks.append(dict(check(f"{cid}.{key}", category, name, ok, detail), case=cid, analyst="live" if live else "reference"))

    t0 = time.time()
    run = Run(api, case, "reference", f"{cid}-ref", live)
    if not run.analyse():
        add("analyse", "Requirements are analysed", False, "; ".join(run.problems))
        return checks, {"case": cid, "error": run.problems}
    run.drive("park")
    st = run.state()
    m = _first_pass_metrics(run, st, thr)
    add("requirements", "Every requirement in the brief is found, and nothing extra",
        m["requirements_found"] == m["requirements_gold"] and m["requirements_extra"] == 0,
        f"{m['requirements_found']} of {m['requirements_gold']} found, {m['requirements_extra']} extra")
    add("gaps", "Every detail the brief leaves out gets a question", m["gaps_asked"] == m["gaps_gold"], f"{m['gaps_asked']} of {m['gaps_gold']} asked")
    add("false_questions", "No question about something the brief already states", m["false_questions"] == 0,
        "; ".join(m["false_question_examples"]))
    add("owners", "Each question is routed to the right owner", m["owner_correct"] == m["owner_total"] and m["owner_total"] > 0,
        f"{m['owner_correct']} of {m['owner_total']}")
    add("statuses", "Requirements with gaps wait; fully stated requirements are clarified",
        not m["false_clarified"] and not m["clear_not_clarified"],
        f"wrongly clarified: {m['false_clarified']}; wrongly waiting: {m['clear_not_clarified']}")
    add("grounding", "All cited evidence is found in the client material", m["evidence_unverified"] == 0,
        f"{m['evidence_unverified']} unverified of {m['evidence_verified'] + m['evidence_unverified']}")
    prof = _profile_values(st)
    wrong = [f for f in case["stated"] if not _same(prof.get(f), case["profile"][f])]
    add("stated_parameters", "Delivery parameters stated in the brief are read correctly", not wrong, f"wrong or missing: {wrong}")
    add("no_repeat", "No question is shown twice", m["max_repeat_of_one_question"] <= 1, f"one question shown {m['max_repeat_of_one_question']} times")

    held_back_required = [f for f in case["profile_gaps"] if rq.PROFILE_FIELDS[f]["required"]]
    if held_back_required:
        early = api.post(run.b + "/estimates", headers=run.h)
        add("no_estimate_yet", "No estimate is produced while a required delivery parameter is still unknown, and the reason is given",
            early.status_code in (400, 409, 422) and any(f in early.text or rq.PROFILE_FIELDS[f]["label"] in early.text for f in held_back_required), f"status {early.status_code}: {early.text[:120]}")
        pp = run.bring_answers("typed", "parameters")  # our own team answers the delivery-parameter questions first
        add("parameter_answers", "Typed answers to delivery-parameter questions are applied", pp["applied"] == pp["expected"] and pp["follow_ups"] == 0,
            f"{pp['applied']} of {pp['expected']} applied, {pp['follow_ups']} follow-up question(s)")
    draft = run.estimate()
    add("draft", "A draft estimate is produced and labelled DRAFT while client questions are open",
        bool(draft) and any(w.startswith("DRAFT") for w in draft["result"]["warnings"]), "; ".join(run.problems))

    sp = run.bring_answers(case["second_pass"], "requirements")
    st2 = run.state()
    rd = st2["readiness"]
    add("answers_in", f"Answers come back through the '{case['second_pass']}' channel and are all applied", sp["applied"] == sp["expected"] and sp["expected"] > 0,
        f"{sp['applied']} of {sp['expected']} applied")
    unresolved = [r["ref"] for r in st2["requirements"] if r["status"] not in rq.RESOLVED]
    add("resolved", "After the answers, every requirement is clarified and no question stays open",
        not unresolved and rd["open_client_questions"] == 0 and rd["ready"], f"unresolved: {unresolved}; open questions: {rd['open_client_questions']}; ready: {rd['ready']}; errors: {rd['profile_errors'][:2]}")
    add("no_followup_noise", "No needless follow-up questions after the answers", sp["follow_ups"] == 0, f"{sp['follow_ups']} follow-up question(s)")
    prof2 = _profile_values(st2)
    wrong = [f"{f}={prof2.get(f)!r}" for f in case["profile"] if not _same(prof2.get(f), case["profile"][f])]
    add("final_parameters", "Final delivery parameters equal the answer key", not wrong, "; ".join(wrong))

    # tailoring, final estimate
    cat_out = "Estimates and exports"
    t = api.post(run.b + "/tailoring", headers=run.h)
    tj = t.json() if t.status_code == 200 else {}
    want = case.get("tailoring") or {"add": [], "remove": []}
    add("tailoring", "AI-suggested task changes are validated and offered, not applied", t.status_code == 200 and len(tj.get("add", [])) == len(want["add"])
        and len(tj.get("remove", [])) == len(want["remove"]) and not any(x.get("accepted") for x in tj.get("add", []) + tj.get("remove", [])),
        f"status {t.status_code}", cat_out)
    api.put(run.b + "/tailoring/accept", headers=run.h, json={"add": [x["task_id"] for x in tj.get("add", [])], "remove": [x["task_id"] for x in tj.get("remove", [])]})
    final = run.estimate()
    gold_profile = dict(case["profile"], ha_dr="None (single instance)")
    expected = engine.run_estimate(model, gold_profile, {"add": tj.get("add", []), "remove": tj.get("remove", [])})
    metrics = {"case": cid, "client": case["client"], "project": case["project"], "tier": case["profile"]["tier"], "analyst": label,
               "channel": case["second_pass"], "first_pass": m, "second_pass": sp, "seconds": 0.0}
    if final:
        res = final["result"]
        add("final_total", "Final estimate equals the engine's figure for the answer-key parameters and accepted task changes",
            res["summary"]["total"] == expected["summary"]["total"], f"app {res['summary']['total']}, expected {expected['summary']['total']}", cat_out)
        add("final_not_draft", "Final estimate is not labelled DRAFT", not any(w.startswith("DRAFT") for w in res["warnings"]),
            "; ".join(w for w in res["warnings"] if w.startswith("DRAFT")), cat_out)
        applied_x = [x for x in res["tasks"] if x["source"].startswith("AI-tailored")]
        excluded = [x for x in res["tasks"] if x["excluded"]]
        add("tailoring_applied", "Accepted task changes appear in the estimate", len(applied_x) == len(want["add"]) and len(excluded) == len(want["remove"]),
            f"{len(applied_x)} added, {len(excluded)} excluded", cat_out)
        if draft:
            add("range_narrows", "Answering the questions does not widen the range", res["range"]["high_pct"] <= draft["result"]["range"]["high_pct"] + 1e-9,
                f"draft +{draft['result']['range']['high_pct']:.1%}, final +{res['range']['high_pct']:.1%}", cat_out)
        # export
        x = api.get(run.b + f"/estimates/{final['id']}/export.xlsx", headers=run.h)
        ok, detail = False, f"status {x.status_code}"
        if x.status_code == 200:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(x.content))
            total_cell = next((row[1].value for row in wb["Summary"].iter_rows() if row[0].value == "TOTAL person-days"), None)
            head = [str(c.value or "").lower() for c in wb["Tasks"][1]]
            col = next((i for i, hname in enumerate(head) if hname.startswith("effort")), None)
            task_sum = sum(float(row[col].value or 0) for row in wb["Tasks"].iter_rows(min_row=2)) if col is not None else -1
            req_rows = wb["Requirements"].max_row - 1
            ok = (total_cell == res["summary"]["total"] and abs(task_sum - sum(t_["effort_days"] for t_ in res["tasks"])) < 0.01
                  and req_rows == len(st2["requirements"]))
            detail = f"total {total_cell}, task sum {task_sum:.2f}, {req_rows} requirement rows"
        add("export", "Excel export opens and its totals equal the estimate", ok, detail, cat_out)
        d = api.get(run.b + "/client-questions.docx", headers=run.h)
        add("docx", "Question list (Word) can be downloaded", d.status_code == 200 and d.content[:2] == b"PK", f"status {d.status_code}", cat_out)
        # report, output folder, mark as final
        pdf = api.get(run.b + f"/estimates/{final['id']}/report.pdf", headers=run.h)
        from pathlib import Path as _P
        folder = _P((final.get("files") or {}).get("folder") or ".")
        names = [f"Estimate_v{final['version']}.xlsx", f"Estimate_v{final['version']}.pdf"]
        add("review", "The estimate is saved as a workbook and a PDF report in the project's output folder, and can be marked as final",
            pdf.status_code == 200 and pdf.content[:4] == b"%PDF" and all((folder / n).exists() for n in names)
            and api.post(run.b + f"/estimates/{final['id']}/final", headers=run.h).status_code == 200,
            f"pdf {pdf.status_code}, files in {folder.name}: {[n for n in names if (folder / n).exists()]}", cat_out)
        sch = res["schedule"]
        metrics["estimate"] = {"total_pd": res["summary"]["total"], "low": res["range"]["low"], "high": res["range"]["high"],
                               "draft_total": draft["result"]["summary"]["total"] if draft else None,
                               "draft_high": draft["result"]["range"]["high"] if draft else None,
                               "weeks": sch["resolved_weeks"], "reference_weeks": sch["reference_weeks"], "average_fte": sch["average_fte"],
                               "stretched": sch["stretched"], "tasks": res["task_count"]}
    else:
        add("final_total", "A final estimate is produced", False, "; ".join(run.problems), cat_out)
    metrics["final_project_confidence"] = rd["project_confidence"]

    # isolation: another architect must not see this client's project or reuse its text as evidence
    other = run._login("harness_outsider")
    g = api.get(run.b, headers=other)
    listed = [c_["id"] for c_ in api.get("/api/clients", headers=other).json()]
    add("isolation", "Another architect cannot open or list this client's project", g.status_code in (403, 404) and run.cid not in listed,
        f"status {g.status_code}", "Client isolation")
    if not live:
        metrics["ai_calls"] = run.analyst.calls
    add("no_errors", "No server error during the whole journey", not run.problems and not api.errors, "; ".join(run.problems + api.errors[:3]))
    api.errors.clear()

    # alternative ending: no answers arrive, proceed on assumptions
    if not live:
        alt = Run(api, case, "reference", f"{cid}-assume")
        if alt.analyse():
            alt.drive("park")
            a = api.post(alt.b + "/open-questions/assume", json={}, headers=alt.h)
            r3 = api.post(alt.b + "/next", headers=alt.h)
            alt.next = r3.json() if r3.status_code == 200 else {"done": True}
            alt.drive("answer")
            st3 = alt.state()
            est3 = alt.estimate()
            n_ass = sum(1 for x in st3["assumptions"] if x["origin"] in ("clarification", "closure"))
            base_total = engine.run_estimate(model, gold_profile)["summary"]["total"]
            ok = (a.status_code == 200 and st3["readiness"]["ready"] and n_ass >= len(C.gap_list(case)) and est3 is not None
                  and est3["result"]["summary"]["total"] == base_total)
            add("assume_path", "With no answers, 'use assumptions' logs one assumption per question and gives the same effort",
                ok, f"ready {st3['readiness']['ready']}, {n_ass} assumptions for {len(C.gap_list(case))} questions, total {est3['result']['summary']['total'] if est3 else None} vs {base_total}")
            if est3 and final:
                add("assume_range", "An estimate built on assumptions has a wider range than one built on answers",
                    est3["result"]["range"]["high_pct"] > final["result"]["range"]["high_pct"],
                    f"assumed +{est3['result']['range']['high_pct']:.1%}, answered +{final['result']['range']['high_pct']:.1%}", cat_out)
                metrics["assume_path"] = {"assumptions": n_ass, "high": est3["result"]["range"]["high"], "high_pct": est3["result"]["range"]["high_pct"]}
        else:
            add("assume_path", "With no answers, 'use assumptions' completes", False, "; ".join(alt.problems))
        api.errors.clear()
    metrics["seconds"] = round(time.time() - t0, 1)
    return checks, metrics


# --------------------------------------------------------------------------- faulty analysts: do the guardrails hold?
def run_fault(api: API, case: Dict[str, Any], fault: str, model) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    cid, checks, cat = case["id"], [], "AI guardrails"
    thr = model["config"]["confidence_threshold"]

    def add(key, name, ok, detail=""):
        checks.append(dict(check(f"{cid}.{fault}.{key}", cat, name, ok, detail), case=cid, analyst=fault))

    api.errors.clear()
    run = Run(api, case, fault, f"{cid}-{fault}")
    ok = run.analyse()
    if ok:
        run.drive("vague" if fault == "repeat" else "park")
    st = run.state() if ok else {"requirements": [], "client_questions": [], "readiness": {}}
    m = _first_pass_metrics(run, st, thr) if ok else {}
    add("survives", f"[{fault}] the app finishes the first pass without a server error", ok and not run.problems and not api.errors,
        "; ".join(run.problems + api.errors[:3]))
    if not ok:
        return checks, {"case": cid, "analyst": fault, "error": run.problems}
    if fault == "hallucinate":
        add("no_false_clarified", "[hallucinate] a requirement is never marked clear on evidence that is not in the client material",
            not m["false_clarified"], f"wrongly clarified: {m['false_clarified']}")
        add("still_asks", "[hallucinate] the missing details still get a question", m["gaps_asked"] == m["gaps_gold"], f"{m['gaps_asked']} of {m['gaps_gold']}")
        prof = st.get("profile") or {}
        leaked = [f for f in case["profile_gaps"] if (prof.get(f) or {}).get("source") in rq.TRUSTED_SOURCES]
        add("no_fake_parameters", "[hallucinate] delivery parameters with invented evidence are not accepted", not leaked, f"accepted: {leaked}")
        fake = [r for r in st["requirements"] if r["title"] == "Executive mobile app"]
        flagged = bool(fake) and all(r.get("source_verified") in (0, False) for r in fake)
        add("fake_requirement_flagged", "[hallucinate] a requirement the AI invented is flagged as not found in the client material",
            flagged or not fake, "accepted with no flag" if fake and not flagged else "")
    elif fault == "lazy":
        add("still_asks", "[lazy] when the AI asks nothing, the app still asks about every missing detail", m["gaps_asked"] == m["gaps_gold"],
            f"{m['gaps_asked']} of {m['gaps_gold']}")
        add("no_false_clarified", "[lazy] requirements with gaps are not marked clear", not m["false_clarified"], f"{m['false_clarified']}")
    elif fault == "repeat":
        add("no_repeat", "[repeat] the architect is never shown the same question twice", m["max_repeat_of_one_question"] <= 1,
            f"one question shown {m['max_repeat_of_one_question']} times")
        add("bounded", "[repeat] an unanswerable question stops after at most 3 attempts on a requirement", m["max_questions_on_one_requirement"] <= 3,
            f"{m['max_questions_on_one_requirement']} questions on one requirement")
        add("no_false_clarified", "[repeat] non-answers do not raise a requirement to clear", not m["false_clarified"], f"{m['false_clarified']}")
    elif fault == "overask":
        add("no_false_questions", "[overask] questions about details the brief already states are not shown", m["false_questions"] == 0,
            f"{m['false_questions']} shown, e.g. {m['false_question_examples'][:1]}")
        add("still_asks", "[overask] the real gaps are still asked", m["gaps_asked"] == m["gaps_gold"], f"{m['gaps_asked']} of {m['gaps_gold']}")
    elif fault == "malformed":
        add("requirements", "[malformed] all real requirements survive a badly shaped AI reply", m["requirements_found"] == m["requirements_gold"],
            f"{m['requirements_found']} of {m['requirements_gold']}")
        add("no_false_clarified", "[malformed] requirements with gaps are not marked clear", not m["false_clarified"], f"{m['false_clarified']}")
        t = api.post(run.b + "/tailoring", headers=run.h)
        add("tailoring", "[malformed] badly shaped task suggestions are rejected without an error", t.status_code == 200, f"status {t.status_code}")
    api.errors.clear()
    return checks, {"case": cid, "analyst": fault, **{k: m[k] for k in ("gaps_gold", "gaps_asked", "false_questions", "false_clarified",
                                                                         "max_repeat_of_one_question", "max_questions_on_one_requirement", "questions_asked")}}


def restore_llm(original_call, original_configured) -> None:
    llm.call_json, llm.is_configured = original_call, original_configured


def active_model():
    return model_store.get_model()
