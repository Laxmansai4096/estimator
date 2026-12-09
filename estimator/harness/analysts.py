"""Stand-ins for the AI provider, used by the evaluation harness.

`reference` behaves like a careful analyst: it cites the brief verbatim, scores a dimension low when the brief
does not state it, and asks the question that closes the gap. Because it is driven by the case's answer key,
any wrong outcome with this analyst is a defect in the application, not in the AI.

The other analysts each misbehave in one way a real model can. They measure whether the application's own
guardrails hold when the AI is wrong:
  hallucinate  claims everything is clear and cites text that is not in the client material
  lazy         scores honestly but never asks a question
  repeat       keeps asking the same question whatever the architect answers
  overask      asks about things the brief already states
  malformed    returns JSON of the wrong shape (strings for numbers, lists for objects, missing keys)
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from .. import requirements_engine as rq
from . import cases as C

FAULTS = ("hallucinate", "lazy", "repeat", "overask", "malformed")
VAGUE_ANSWER = "We will confirm this later."


def _n(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _json_after(prompt: str, marker: str, default: Any) -> Any:
    try:
        return json.loads(prompt.split(marker, 1)[1].split("\n", 1)[0])
    except (IndexError, ValueError):
        return default


class Analyst:
    def __init__(self, case: Dict[str, Any], fault: str = ""):
        self.case, self.fault, self.calls = case, fault, 0
        self.kinds: List[str] = []

    # ------------------------------------------------------------------ dispatch
    def __call__(self, system: str, prompt: str, max_tokens: int = 4000, required=()):
        self.calls += 1
        for name, prefix in (("analyze", rq.ANALYZE_SYSTEM), ("assess", rq.ASSESS_SYSTEM), ("profile", rq.PROFILE_SYSTEM),
                             ("match", rq.MATCH_SYSTEM), ("tailor", rq.TAILOR_SYSTEM)):
            if system.startswith(prefix[:40]):
                self.kinds.append(name)
                out = getattr(self, "_" + name)(prompt)
                if self.fault == "malformed":
                    out = self._mangle(name, out)
                return out
        raise RuntimeError("unexpected AI call: " + system[:60])

    # ------------------------------------------------------------------ analysis
    def _analyze(self, prompt: str) -> Dict[str, Any]:
        c = self.case
        reqs = [{"title": r["title"], "category": r["category"], "priority": r["priority"], "source_quote": r["statement"],
                 "description": " ".join([r["statement"]] + [r["dims"][d] for d in C.DIMS if d in r["dims"]])}
                for r in c["requirements"]]
        params = [{"field": f, "value": v, "evidence": sentence} for f, (v, sentence) in c["stated"].items()]
        if self.fault == "hallucinate":
            reqs.append({"title": "Executive mobile app", "category": "Reporting & UI", "priority": "Must",
                         "description": "Executives approve items from a native mobile app with offline access.",
                         "source_quote": "Executives must be able to approve items from a native mobile app with offline access."})
            params += [{"field": f, "value": c["profile"][f], "evidence": f"The client confirmed {f} as {c['profile'][f]} in the kick-off call."}
                       for f in c["profile_gaps"]]
        return {"project_summary": f"{c['client']}: {c['project']}. {c['outcome']}",
                "requirements": reqs,
                "stated_assumptions": [{"text": a, "source_quote": a} for a in c["assumptions"]],
                "out_of_scope": [{"text": x, "source_quote": x} for x in c["out_of_scope"]],
                "delivery_parameters": params}

    # ------------------------------------------------------------------ requirement assessment
    def _gold_req(self, prompt: str) -> Optional[Dict[str, Any]]:
        m = re.search(r"\nREQUIREMENT (REQ-(\d+)) ", prompt)
        idx = int(m.group(2)) if m else 0
        reqs = self.case["requirements"]
        return reqs[idx - 1] if 1 <= idx <= len(reqs) else None

    def _assess(self, prompt: str) -> Dict[str, Any]:
        c, r = self.case, self._gold_req(prompt)
        if r is None:  # a requirement that is not in the answer key (e.g. one the hallucinating analyst invented)
            dims = {d: {"score": 1.0, "status": "clear", "evidence": ["This was agreed with the sponsor in the kick-off call."], "gap": ""} for d in C.DIMS}
            return {"understanding": "Not in the answer key.", "dimensions": dims, "next_question": None, "profile_updates": [], "scope_items": {}}
        history = _n(prompt.split("CLARIFICATION SO FAR ON THIS REQUIREMENT:", 1)[-1].split("DIMENSIONS:", 1)[0])
        assumed = _json_after(prompt, "ALREADY COVERED BY ASSUMPTIONS (do not ask): ", {})
        awaiting = _json_after(prompt, "AWAITING CLIENT (do not ask): ", [])
        dims, open_gaps = {}, []
        for d in C.DIMS:
            sentence = C.dim_sentence(c, r, d)
            gap = r["gaps"].get(d)
            if gap is None and sentence is None:
                dims[d] = {"score": 0, "status": "not_applicable", "evidence": [], "gap": ""}
            elif gap is None:
                dims[d] = {"score": 1.0, "status": "clear", "evidence": [sentence], "gap": ""}
            elif self.fault != "repeat" and self._answered(r, d, gap, history, prompt):
                dims[d] = {"score": 1.0, "status": "clear", "evidence": [self._answered(r, d, gap, history, prompt)], "gap": ""}
            elif self.fault == "hallucinate":
                dims[d] = {"score": 1.0, "status": "clear", "evidence": [gap["answer"]], "gap": ""}  # asserts the answer; it is not in the material
            else:
                dims[d] = {"score": 0.4, "status": "partial", "evidence": [r["statement"]], "gap": "Not stated: " + gap["question"]}
                if d not in assumed:
                    open_gaps.append(d)
        nq = None
        askable = [d for d in open_gaps if d not in awaiting]
        if self.fault in ("hallucinate", "lazy"):
            nq = None
        elif self.fault == "repeat":
            if open_gaps:
                nq = self._question(r["gaps"][open_gaps[0]], open_gaps[0])
        elif self.fault == "overask":
            clear = next((d for d in ("scope", "inputs", "outputs", "logic") if d not in r["gaps"] and d not in awaiting), None)
            if clear and open_gaps:
                nq = {"dimension": clear, "question": f"Can you describe the {rq.RUBRIC[clear]['label'].lower()} for '{r['title']}' in more detail?",
                      "why": "More detail is always useful.", "options": ["Yes", "No"], "assumption_if_unknown": "As stated in the brief.",
                      "owner": "client_business"}
        elif askable:
            nq = self._question(r["gaps"][askable[0]], askable[0])
        return {"understanding": r["statement"], "dimensions": dims, "next_question": nq, "profile_updates": [],
                "scope_items": {"integrations": [], "data_sources": [], "personas": [], "channels": []}}

    def _answered(self, req, dim, gap, history_norm: str, prompt: str) -> Optional[str]:
        """The text that answers this gap, if the conversation contains it. The reference analyst accepts only the answer key."""
        return gap["answer"] if _n(gap["answer"]) in history_norm else None

    @staticmethod
    def _question(gap: Dict[str, Any], dim: str) -> Dict[str, Any]:
        return {"dimension": dim, "question": gap["question"], "why": gap["why"], "options": gap["options"],
                "assumption_if_unknown": gap["assumption"], "owner": gap["owner"]}

    # ------------------------------------------------------------------ delivery parameters
    def _profile(self, prompt: str) -> Dict[str, Any]:
        c = self.case
        missing = list(_json_after(prompt, "PARAMETERS STILL MISSING: ", {}))
        parked = _json_after(prompt, "PARKED ON THE OPEN-QUESTIONS BOARD (do not ask): ", [])
        updates = []
        if self.fault == "hallucinate":
            updates = [{"field": f, "value": c["profile"].get(f), "evidence": f"The client confirmed {f} in the kick-off call."} for f in missing]
            return {"profile_updates": updates, "next_question": None}
        if self.fault == "lazy":
            return {"profile_updates": [], "next_question": None}
        todo = [f for f in missing if f in c["profile_gaps"] and f not in parked]
        nq = None
        if todo:
            g = c["profile_gaps"][todo[0]]
            nq = {"fields": [todo[0]], "question": g["question"], "why": g["why"], "options": g["options"],
                  "assumption_if_unknown": g["assumption"], "owner": g["owner"]}
        return {"profile_updates": updates, "next_question": nq}

    # ------------------------------------------------------------------ reply matching and tailoring
    def _match(self, prompt: str) -> Dict[str, Any]:
        listing, reply = prompt.split("REPLY:", 1)
        gaps = C.gap_list(self.case)
        matches = []
        for line in listing.splitlines():
            m = re.match(r"(Q\d+): \[.*?\] (.*)", line)
            if not m:
                continue
            g = next((g for g in gaps if g["question"] == m.group(2).strip()), None)
            if g and _n(g["answer"]) in _n(reply):
                matches.append({"q": m.group(1), "answer": g["answer"], "quote": g["answer"]})
        return {"matches": matches, "unmatched_information": []}

    def _tailor(self, prompt: str) -> Dict[str, Any]:
        return self.case.get("tailoring") or {"add": [], "remove": []}

    # ------------------------------------------------------------------ wrong-shape replies
    def _mangle(self, kind: str, out: Dict[str, Any]) -> Dict[str, Any]:
        v = self.calls % 4
        if kind == "analyze":
            out["requirements"] = out["requirements"] + [{"description": "no title here"}, "not an object",
                                                         {"title": "Odd one", "priority": "High", "description": ["a", "list"], "category": None}]
            out["delivery_parameters"] = {p["field"]: p["value"] for p in out["delivery_parameters"]}
            out["stated_assumptions"] = [a["text"] for a in out["stated_assumptions"]]
            out["out_of_scope"] = None
        elif kind == "assess":
            if v == 0:
                for d in out["dimensions"].values():
                    d["score"] = str(d["score"]) if d["score"] else "low"
                    d["evidence"] = d["evidence"][0] if d["evidence"] else ""
            elif v == 1 and out["next_question"]:
                out["next_question"] = dict(out["next_question"], options="Yes or no", owner="nobody", why=None)
            elif v == 2:
                out["dimensions"] = [dict(v2, name=k) for k, v2 in out["dimensions"].items()]
                out["next_question"] = "What else should we know?"
            else:
                out["scope_items"], out["understanding"], out["profile_updates"] = ["a", "b"], None, {"field": "tier"}
        elif kind == "profile":
            if out.get("next_question"):
                out["next_question"] = dict(out["next_question"], fields=out["next_question"]["fields"][0], options=None)
            out["profile_updates"] = "none"
        elif kind == "match":
            out["matches"] = {"Q1": "yes"}
        elif kind == "tailor":
            out["add"] = (out.get("add") or []) + ["bad", {"phase": "P08", "task": "x", "primary_role": "AIE", "base_days": "many"}]
            out["remove"] = "T001"
        return out
