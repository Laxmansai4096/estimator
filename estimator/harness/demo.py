"""Simulated AI for trying the application without an AI provider key.

It only knows the sample and benchmark projects (it works from their answer keys), so it is for testing the
application's features, not for real client work. An Admin switches it on under Settings; a real provider key,
once configured, always takes precedence.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from . import cases as C
from .analysts import Analyst, _n
from .sample import SAMPLE

KNOWN: List[Dict[str, Any]] = [SAMPLE] + C.CASES
VAGUE = ("don t know", "do not know", "not sure", "no idea", "tbd", "tbc", "to be confirmed", "will confirm", "confirm later", "later")


class NotASampleProject(RuntimeError):
    pass


def _signature(case: Dict[str, Any]) -> List[str]:
    out = [case["outcome"]] + [r["statement"] for r in case["requirements"]] + [r["title"] for r in case["requirements"]]
    out += [g["question"] for g in C.gap_list(case)]
    return [_n(x) for x in out]


def pick_case(prompt: str) -> Dict[str, Any]:
    text = _n(prompt)
    best, hits = None, 0
    for case in KNOWN:
        n = sum(1 for sig in _signature(case) if sig in text)
        if n > hits:
            best, hits = case, n
    if best is None:
        raise NotASampleProject("The simulated AI only works with the sample projects (for example samples/calder_energy). "
                                "For your own client documents an Admin must add an AI provider key.")
    return best


class DemoAnalyst(Analyst):
    """Like the reference analyst, but it accepts any real answer a person types, not only the answer key's wording."""

    def _gold_req(self, prompt: str) -> Optional[Dict[str, Any]]:
        m = re.search(r"\nREQUIREMENT REQ-\d+ \([^\n]*?\): ([^\n]+)", prompt)
        title = _n(m.group(1)) if m else ""
        return next((r for r in self.case["requirements"] if _n(r["title"]) == title), None)

    def _answered(self, req, dim, gap, history_norm: str, prompt: str) -> Optional[str]:
        if _n(gap["answer"]) in history_norm:
            return gap["answer"]
        raw = prompt.split("CLARIFICATION SO FAR ON THIS REQUIREMENT:", 1)[-1].split("DIMENSIONS:", 1)[0]
        answers = [a.strip() for a in re.findall(r"(?:Architect|Client) answered: (.+)", raw)]
        real = [a for a in answers if len(a) >= 12 and not (len(a) < 80 and any(v in _n(a) for v in VAGUE))]
        order = [d for d in C.DIMS if d in req["gaps"]]
        i = order.index(dim)
        return real[i][:300] if i < len(real) else None

    def _assess(self, prompt: str) -> Dict[str, Any]:
        if self._gold_req(prompt) is None:  # a requirement the tester added or renamed: there is no answer key for it
            dims = {d: {"score": 0, "status": "missing", "evidence": [], "gap": "The simulated AI has no answer key for this requirement."} for d in C.DIMS}
            return {"understanding": "The simulated AI has no answer key for this requirement. Close it with assumptions, or use a real AI provider.",
                    "dimensions": dims, "next_question": None, "profile_updates": [], "scope_items": {}}
        return super()._assess(prompt)


def call(system: str, prompt: str, max_tokens: int = 4000, required=()) -> Dict[str, Any]:
    out = DemoAnalyst(pick_case(prompt))(system, prompt, max_tokens, required)
    out["_meta"] = {"provider": "simulated", "model": "sample answer key", "latency_ms": 0}
    return out
