"""Requirement decomposition and the per-requirement clarification loop.

Flow
  1. analyze(): the LLM splits client material into atomic requirements (REQ-001..n), stated assumptions,
     exclusions and any delivery parameters it can quote. REQ-000 'Delivery & sizing parameters' is added.
  2. next_step(): walks requirements in order. For the active one, the LLM scores 8 rubric dimensions and
     proposes ONE targeted question for the weakest dimension, regenerated from all context every turn.
  3. Confidence is computed HERE, not trusted from the LLM:
       confidence = sum(weight x score) / sum(weight of applicable dimensions)
     A score above 0.3 needs a verbatim quote that is actually found in the client material or answers.
     Dimensions covered by an accepted/proposed assumption count as 1.0 (and are listed as assumptions).
  4. confidence >= threshold (default 0.95) -> 'clarified', move on. 'I don't know' -> logged assumption.
     'Park' -> the question goes to the open-questions board with an owner (client business, client IT,
     internal team, architect). Only that dimension is parked; the AI keeps asking about the others, and the
     requirement waits ('awaiting_client') only when nothing else can be asked. After max rounds -> 'needs_decision'.
  5. Second pass: answers come back per owner (typed, pasted email matched by the LLM, or the exported sheet
     filled in). Answered requirements are reopened and re-scored; leftovers can be converted to assumptions.
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import logging
import re
import threading
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from . import llm, model_store, scoping, store

log = logging.getLogger("estimator.requirements")
from .engine import DOMAINS, DRIVER_FIELDS, REQUIRED_PROFILE, validate_profile

RUBRIC: Dict[str, Dict[str, Any]] = {
    "outcome": {"label": "Business outcome", "weight": 1.5, "optional": False,
                "ask": "the business objective, who benefits and how success is measured"},
    "scope": {"label": "Scope boundary", "weight": 2.0, "optional": False,
              "ask": "what is in and out of scope, volumes and variants covered (e.g. which categories, how many)"},
    "inputs": {"label": "Inputs & data", "weight": 1.5, "optional": False,
               "ask": "input data, sources, formats, quality, volumes and availability"},
    "logic": {"label": "Processing & rules", "weight": 2.0, "optional": False,
              "ask": "the processing steps, business rules, decision logic, AI/ML behaviour expected"},
    "outputs": {"label": "Outputs & users", "weight": 1.5, "optional": False,
                "ask": "outputs, screens/reports/APIs produced, and which user roles consume them"},
    "integration": {"label": "Integrations", "weight": 1.0, "optional": True,
                    "ask": "systems to integrate with, direction, protocol, authentication, frequency"},
    "nfr": {"label": "Non-functional", "weight": 1.0, "optional": True,
            "ask": "performance, accuracy, security, privacy, compliance, availability constraints"},
    "acceptance": {"label": "Acceptance criteria", "weight": 1.5, "optional": False,
                   "ask": "measurable acceptance criteria and how they will be tested or validated"},
}

PROFILE_FIELDS: Dict[str, Dict[str, Any]] = {
    "tier": {"label": "Delivery tier", "hint": 'delivery stage. Use the stage the material names. If it names none: Production Grade when the '
             'material describes live use by all intended users with a go-live, availability or support target; Pilot when a limited '
             'group of real users tries it; PoC when it only proves feasibility on sample data. Quote the sentence that shows it.',
             "type": "select", "required": True},
    "duration_weeks": {"label": "Reference duration (weeks)", "hint": 'how many weeks the work is planned to take; convert months to weeks only if stated in months', "type": "number", "required": True},
    "start_date": {"label": "Planned start date", "hint": 'the date work starts or kicks off', "type": "date", "required": True},
    "geography": {"label": "Delivery geography (calendar)", "hint": 'the country or region the delivery team works in (decides the holiday calendar)', "type": "select", "required": True},
    "domain": {"label": "Solution domain", "type": "select", "required": True, "options": DOMAINS},
    "complexity": {"label": "Technical complexity", "hint": 'fill ONLY when the material itself says how complex the work is; never judge it yourself',
                   "type": "select", "required": True},
    "compliance": {"label": "Compliance posture", "hint": 'None = nothing stated. Internal policy only = a company security or architecture review. '
                   'Regulated - moderate = a general data-protection law (GDPR, DPDP, CCPA) or sector rules outside finance, health and government. '
                   'Regulated - high = ONLY banking, insurance, payments, healthcare or government regulation (for example HIPAA, PCI DSS, RBI).',
                   "type": "select", "required": True},
    "security": {"label": "Security posture", "hint": 'Standard = normal company controls. Enhanced = sensitive or personal data on a normal cloud: '
                 'encryption, masking, data residency in a region, role-based access, penetration test. Restricted / Air-gapped = ONLY when the '
                 'material says the system is isolated from the internet, on-premises only, sovereign or classified.',
                 "type": "select", "required": True},
    "ha_dr": {"label": "HA / DR tier", "type": "select", "required": False},
    "leave_buffer": {"label": "Leave and buffer (%)", "hint": 'percentage of working time the plan holds back for leave, sickness and '
                     'unforeseen delays; fill ONLY when the material or an answer states it', "type": "number", "required": False},
    "usecases": {"label": "Distinct use cases / capabilities", "hint": 'number of distinct use cases or business capabilities in scope', "type": "number", "required": True},
    "personas": {"label": "User personas", "hint": 'number of distinct kinds of user (roles), not the number of people', "type": "number", "required": True},
    "integrations": {"label": "System integrations", "hint": 'number of other systems the solution connects to', "type": "number", "required": True},
    "datasources": {"label": "Data sources", "hint": 'number of separate sources the solution reads data from', "type": "number", "required": True},
    "channels": {"label": "Delivery channels", "hint": 'number of ways users reach the solution (web, mobile, chat, email, API ...)', "type": "number", "required": True},
    "languages": {"label": "Languages supported", "hint": 'number of human languages the solution must handle', "type": "number", "required": True},
    "envs": {"label": "Environments", "hint": 'number of environments (for example dev, test, production)', "type": "number", "required": True},
    "components": {"label": "Architecture components", "hint": 'number of major architecture building blocks', "type": "number", "required": True},
    "docs": {"label": "Documents in corpus", "hint": 'number of documents, records, cases, articles or items the solution processes or searches (a total, or per year). A per-day or per-month figure is NOT this field: put it in requests per day', "type": "number", "required": True},
    "hosting": {"label": "Primary cloud / hosting", "type": "text", "required": False},
    "region": {"label": "Deployment region / data residency", "type": "text", "required": False},
    "named_users": {"label": "Named users", "hint": 'number of people who will have an account', "type": "number", "required": False},
    "concurrent_users": {"label": "Peak concurrent users", "type": "number", "required": False},
    "requests_per_day": {"label": "Requests per day", "hint": 'how many requests, transactions, emails, cases or documents the solution handles in one day', "type": "number", "required": False},
}

TRUSTED_SOURCES = {"architect", "document", "workbook", "assumption", "client", "evidence"}
_locks: Dict[str, threading.RLock] = defaultdict(threading.RLock)


def project_lock(s: store.Scope):
    return _locks[f"{s.client_id}:{s.project_id}"]


def profile_options(model) -> Dict[str, List[str]]:
    return {"tier": list(model["tiers"]), "geography": list(model.get("calendars", {})), "domain": DOMAINS,
            "complexity": list(model["complexity"]), "compliance": list(model["compliance"]),
            "security": list(model["security"]), "ha_dr": list(model["ha_dr"])}


# --------------------------------------------------------------------------- evidence
STOPWORDS = set("a an the of to and or in on for with by is are was were be been as at from that this these those it its "
                "their our your we they will shall can may each every all any".split())
NEGATIONS = {"not", "no", "never", "without", "cannot", "nor", "none", "neither", "except", "excluding", "excluded", "out",
             "unless", "non", "only"}
LEADING_NEGATIONS = {"no", "not", "never", "without", "cannot", "non"}
COUNT_WORDS = set("zero two three four five six seven eight nine ten eleven twelve twenty thirty fifty hundred thousand million "
                  "half double twice daily weekly monthly hourly yearly annual".split())


def _norm(t: str) -> str:
    t = (t or "").lower().replace(">=", "≥").replace("<=", "≤")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)          # 50,000 -> 50000
    t = re.sub(r"([≥≤])", r" \1 ", t)                       # the sign is a token of its own
    return re.sub(r"[^a-z0-9%≥≤]+", " ", t).strip()


def build_corpus(s: store.Scope) -> str:
    p = store.get_project(s)
    parts = [p.get("intake_text") or ""]
    parts += [d["text"] for d in store.list_documents(s)]
    parts += [t["content"] for t in store.list_turns(s) if t["role"] in ("architect", "client")]
    parts += [q["answer"] for q in store.list_client_questions(s) if q.get("answer")]
    return " " + _norm("\n".join(parts)) + " "


EXCERPT_ALL, EXCERPT_BUDGET = 24000, 12000


def source_excerpts(s: store.Scope, req: Dict[str, Any]) -> str:
    """The client's own words that bear on one requirement, for the AI to quote from.

    Short material is passed whole. Long material is cut to the paragraphs that share the most distinctive words with the
    requirement (plus the paragraph after each, which usually carries the detail), in document order."""
    p = store.get_project(s)
    material = "\n\n".join([p.get("intake_text") or ""] + [d["text"] for d in store.list_documents(s)]).strip()
    if len(material) <= EXCERPT_ALL:
        return material
    paras = [x.strip() for x in re.split(r"\n\s*\n|(?<=[.!?])\n", material) if x.strip()]
    merged: List[str] = []
    for x in paras:   # keep headings and one-line bullets with what follows
        if merged and len(merged[-1]) < 200:
            merged[-1] += "\n" + x
        else:
            merged.append(x)
    want = set(_norm(" ".join([req["title"], req["description"], req.get("source_quote") or ""])).split()) - STOPWORDS
    freq: Dict[str, int] = defaultdict(int)
    toks = [set(_norm(x).split()) for x in merged]
    for t in toks:
        for w in t & want:
            freq[w] += 1
    scores = [sum(1.0 / freq[w] for w in t & want) for t in toks]   # rare shared words count more
    order = sorted(range(len(merged)), key=lambda i: -scores[i])
    keep, used = set(), 0
    for i in order:
        if scores[i] <= 0 or used >= EXCERPT_BUDGET:
            break
        for j in (i, i + 1):
            if j < len(merged) and j not in keep and used < EXCERPT_BUDGET:
                keep.add(j)
                used += len(merged[j])
    out, last = [], -2
    for i in sorted(keep):
        if i != last + 1 and out:
            out.append("[...]")
        out.append(merged[i][:4000])
        last = i
    return "\n".join(out)


def _critical(tok: str) -> bool:
    """Tokens that change the meaning if they differ: numbers and negations."""
    return tok in NEGATIONS or tok in COUNT_WORDS or any(ch.isdigit() for ch in tok)


def _occurrences(needle: str, hay: str, limit: int = 6) -> List[int]:
    out, i = [], hay.find(needle)
    while i >= 0 and len(out) < limit:
        out.append(i)
        i = hay.find(needle, i + 1)
    return out


def _segment_found(seg: str, corpus: str) -> bool:
    # 1. word-for-word, on word boundaries, and not directly after a negation ("no data is used" vs "data is used")
    for i in _occurrences(f" {seg} ", corpus):
        before = corpus[:i].rsplit(" ", 1)[-1]
        if before not in LEADING_NEGATIONS:
            return True
    # 2. nearly word-for-word: a few ordinary words may differ or be left out, numbers and negations may not
    q = seg.split()
    if len(q) < 6:
        return False
    anchors = []
    for k in list(range(0, len(q) - 2)):
        hits = _occurrences(" " + " ".join(q[k:k + 3]) + " ", corpus, 3)
        if hits:
            anchors += [(pos, k) for pos in hits]
            if len(anchors) >= 6:
                break
    for pos, k in anchors:
        lead = len(" ".join(q[:k])) + 120
        w = corpus[max(0, pos - lead): pos + len(seg) + 120].split()[1:-1]
        sm = difflib.SequenceMatcher(None, w, q, autojunk=False)
        blocks = [b for b in sm.get_matching_blocks() if b.size]
        if not blocks:
            continue
        matched = sum(b.size for b in blocks)
        a0, a1 = blocks[0].a, blocks[-1].a + blocks[-1].size
        b0, b1 = blocks[0].b, blocks[-1].b + blocks[-1].size
        extra_q = q[:b0] + q[b1:]            # quote words with no counterpart in the text
        skipped_w: List[str] = []            # text words the quote leaves out
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal" or i2 <= a0 or i1 >= a1:
                continue
            skipped_w += w[max(i1, a0):min(i2, a1)]
            extra_q += q[max(j1, b0):min(j2, b1)]
        if matched / len(q) < 0.85 or len(skipped_w) > 8:
            continue
        if any(_critical(t) for t in extra_q + skipped_w):
            continue
        # words the quote adds must be filler or a spelling variant of a word it replaces ("labeled" for "labelled");
        # a different word ("manager" for "clerk") is a different claim
        if any(t not in STOPWORDS and not any(difflib.SequenceMatcher(None, t, x).ratio() >= 0.8 for x in skipped_w) for t in extra_q):
            continue
        if a0 > 0 and w[a0 - 1] in LEADING_NEGATIONS:
            continue
        return True
    return False


def verify_quote(quote: str, corpus: str, strict: bool = True) -> bool:
    """Is the quote really in the text? An ellipsis may join fragments. With strict (evidence for a score or a value)
    the quote must also say something: at least two meaningful words."""
    segs = [x for x in (_norm(part) for part in re.split(r"\.{3,}|…|\[\.\.\.\]", quote or "")) if x]
    whole = " ".join(segs)
    if len(whole) < 2:
        return False
    if strict:
        content = [t for t in whole.split() if t not in STOPWORDS]
        if len(content) < 2 or len(whole) < 8:
            return False
    return all(_segment_found(x, corpus) for x in segs)


# --------------------------------------------------------------------------- profile
NUMBER_WORDS = {"zero": 0, "nil": 0, "none": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "dozen": 12, "fifteen": 15, "twenty": 20}
MAGNITUDE = {"k": 1e3, "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "million": 1e6, "mn": 1e6,
             "crore": 1e7, "crores": 1e7, "billion": 1e9, "bn": 1e9}
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
SELECT_ALIASES = {
    "tier": {"proof of concept": "PoC", "minimum viable product": "MVP", "production": "Production Grade", "prod": "Production Grade"},
    "geography": {"uk": "United Kingdom", "u k": "United Kingdom", "britain": "United Kingdom", "england": "United Kingdom",
                  "usa": "United States", "u s a": "United States", "u s": "United States", "america": "United States",
                  "uae": "United Arab Emirates", "u a e": "United Arab Emirates", "emirates": "United Arab Emirates",
                  "dubai": "United Arab Emirates", "eu": "European Union", "europe": "European Union"},
}


def _plain(t: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(t).lower()).strip()


def _coerce_number(field: str, value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    text = str(value).lower().strip()
    if re.search(r"(?<![\w.])-\s*\d", text):
        return None  # a negative count or duration is never valid
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|lakhs?|lacs?|million|mn|crores?|billion|bn)?\b", text)
    if m:
        return float(m.group(1).replace(",", "")) * MAGNITUDE.get(m.group(2) or "", 1)
    words = _plain(text).split()
    if words and words[0] == "no" and len(words) > 1:
        label = _plain(PROFILE_FIELDS[field]["label"]) + " " + field
        return 0.0 if words[1][:5] in label else None  # "no integrations" is zero; "no idea" is not an answer
    for w in words:
        if w in NUMBER_WORDS:
            return float(NUMBER_WORDS[w])
    return None


def _coerce_date(value: Any) -> Optional[str]:
    import datetime as _dt
    text = str(value)
    found: List[Tuple[int, int, int]] = []
    for m in re.finditer(r"(\d{4})-(\d{2})-(\d{2})", text):
        found.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-/.]+([A-Za-z]{3,9})[\s\-/.,]+(\d{4})\b", text):
        if m.group(2)[:3].lower() in MONTHS:
            found.append((int(m.group(3)), MONTHS[m.group(2)[:3].lower()], int(m.group(1))))
    for m in re.finditer(r"\b([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", text):
        if m.group(1)[:3].lower() in MONTHS:
            found.append((int(m.group(3)), MONTHS[m.group(1)[:3].lower()], int(m.group(2))))
    for y, mo, d in found:
        try:
            return _dt.date(y, mo, d).isoformat()
        except ValueError:
            continue
    return None


def _coerce_select(field: str, value: Any, opts: List[str]) -> Optional[str]:
    v = _plain(value)
    if len(v) < 2:
        return None
    plain = {o: _plain(o) for o in opts}
    for o, po in plain.items():
        if po == v:
            return o
    inside = [o for o, po in plain.items() if f" {po} " in f" {v} "]       # the answer contains an option name
    if inside:
        return max(inside, key=lambda o: len(plain[o]))                    # "pilot to mvp uplift" -> Pilot to MVP, not Pilot
    for alias, target in SELECT_ALIASES.get(field, {}).items():
        if target in opts and (f" {alias} " in f" {v} "):
            return target
    part = [o for o, po in plain.items() if f" {v} " in f" {po} "]         # the answer is part of an option name
    if part:
        starts = [o for o in part if plain[o].startswith(v)]
        return min(starts or part, key=lambda o: len(plain[o]))
    return None


def coerce_profile_value(model, field: str, value: Any) -> Any:
    spec = PROFILE_FIELDS.get(field)
    if spec is None or value in (None, ""):
        return None
    if spec["type"] == "number":
        n = _coerce_number(field, value)
        if field == "leave_buffer" and n is not None and not 0 <= n <= MAX_LEAVE_BUFFER:
            return None   # a percentage of working time; more than half is not a plan
        return n
    if spec["type"] == "date":
        return _coerce_date(value)
    if spec["type"] == "select":
        return _coerce_select(field, value, profile_options(model).get(field, []))
    return str(value).strip()


MAX_LEAVE_BUFFER = 50
TYPICAL_LEAVE_BUFFER = 10   # per cent, proposed when the organisation has set no default of its own
LEAVE_BUFFER_QUESTION = ("What buffer should the plan keep for leave, sickness and unforeseen delays, as a percentage of "
                         "working time?")


def ask_leave_buffer(s: store.Scope) -> bool:
    """Ask once, as an open question, how much of the team's time the plan should hold back. Every plan needs the figure
    and no client document states it, so it is asked plainly and not left to the AI. Not asked when the figure is already
    set, or when the parameters came from a workbook (its own planning figures apply)."""
    prof = store.get_project(s)["profile"] or {}
    if prof.get("leave_buffer") or any((v or {}).get("source") == "workbook" for v in prof.values()):
        return False
    req = next((r for r in store.list_requirements(s) if r["kind"] == "profile"), None)
    if req is None or any(q["dimension"] == "leave_buffer" for q in store.list_client_questions(s)):
        return False
    default = round(float(model_store.get_model()["config"]["leave_and_buffer"]) * 100, 1)
    assume = (f"{default:g}% of working time (the organisation's default)" if default > 0
              else f"{TYPICAL_LEAVE_BUFFER}% of working time (a typical allowance; the organisation has set no default)")
    store.add_client_question(s, req["id"], "leave_buffer", LEAVE_BUFFER_QUESTION, "internal_team",
                              why="People take leave and fall ill, and things overrun. The plan needs more people for the same dates "
                                  "to allow for it; the effort itself does not change.",
                              options=["0%", "5%", "10%", "15%", "20%"], assumption_if_unknown=assume)
    store.add_turn(s, req["id"], "system", f"Filed as an open question for: {store.QUESTION_OWNERS['internal_team']}.",
                   {"dimension": "leave_buffer", "owner": "internal_team"})
    return True


COUNT_SUBJECT = {"usecases": ("use case", "capabilit"), "personas": ("persona", "user", "role", "group"),
                 "integrations": ("integrat", "system", "interface"), "datasources": ("source",), "channels": ("channel",),
                 "languages": ("language",), "envs": ("environment",), "components": ("component",)}


def count_supported(field: str, value: Any, evidence: str) -> bool:
    """A count read by the AI stands only when its evidence states that number. Without this the model counts for itself
    ("SharePoint ... single sign-on" as 2 integrations) and the figure drifts upwards with every answer it reads."""
    if field not in DRIVER_FIELDS.values():
        return True
    want = _coerce_number(field, value)
    if want is None:
        return False
    text = _plain(evidence).replace(",", "")
    # a sentence must also be about that thing: "triaged within five minutes" does not state five components.
    # A short reply ("8", "6 in total") is an answer to the question that was asked, so it needs no such word.
    about = COUNT_SUBJECT.get(field)
    if about and len(text.split()) > 6 and not any(w in text for w in about):
        return False
    found = {float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text)} | {float(NUMBER_WORDS[w]) for w in text.split() if w in NUMBER_WORDS}
    whole = _coerce_number(field, evidence)
    return want in found or (whole is not None and whole == want)


# --------------------------------------------------------------------------- reading the graded parameters soberly
# Words that must be in the client's sentence before the AI's reading of the top grade is accepted. Without them the
# model reads "data must stay in the region" as air-gapped and any data-protection law as the banking/health grade.
ISOLATED_WORDS = ("air-gap", "air gap", "airgap", "isolated", "no internet", "offline", "on-premise", "on premise", "on-prem",
                  "classified", "sovereign", "disconnected", "private data centre", "private data center")
HIGH_REGULATION_WORDS = ("bank", "insur", "financ", "lending", "payment", "pci", "health", "hospital", "patient", "clinical",
                         "medical", "hipaa", "pharma", "gxp", "government", "public sector", "ministry", "defence", "defense",
                         "rbi", "sebi", "irdai", "fca", "sox", "fda")
COMPLEXITY_WORDS = ("complex", "simple", "straightforward")
STATED_NUMBERS = ("requests_per_day", "docs")   # user counts may be a sum the client spells out ("300 agents and 25 leads")
# the sentence must give the figure as a rate: "6,000 emails a day", "900 discharges per day", "about 400 calls daily"
DAILY_RATE = r"\d[\d.]*\s*[km]?\s+(?:[a-z-]+\s+){0,5}?(?:a day|per day|each day|every day|daily|/ ?day|per working day|a working day)"
STAGE_WORDS = {"poc": ("poc", "proof of concept", "proof-of-concept", "feasib", "prototype"), "pilot": ("pilot", "trial"),
               "mvp": ("mvp", "minimum viable"),
               "production": ("go live", "go-live", "goes live", "production", "available 9", "availability", "roll out", "rollout", "rolled out")}
ENVIRONMENT_NAMES = (("pre-production", r"pre[- ]?prod(?:uction)?"), ("production", r"prod(?:uction)?|live"), ("development", r"dev(?:elopment)?"),
                     ("test", r"test(?:ing)?|sit"), ("quality", r"qa|quality"), ("staging", r"staging|stage"),
                     ("acceptance", r"uat|acceptance"), ("pilot", r"pilot"), ("sandbox", r"sandbox"), ("training", r"training"),
                     ("recovery", r"dr|disaster recovery"))


def sober_choice(model, field: str, value: Any, evidence: str) -> Any:
    """What the AI may take from a client's sentence for security, compliance and complexity. A short reply is the
    architect's or client's own answer and is taken as given. Returns the value to store, or None to store nothing."""
    text = (evidence or "").lower()
    if len(text.split()) <= 6:
        return value
    v = str(value or "").lower()
    if field == "security" and ("restricted" in v or "air" in v) and not any(w in text for w in ISOLATED_WORDS):
        return next((o for o in model["security"] if o.lower().startswith("enhanced")), value)
    if field == "compliance" and "high" in v and not any(w in text for w in HIGH_REGULATION_WORDS):
        return next((o for o in model["compliance"] if "moderate" in o.lower()), value)
    if field == "complexity" and not any(w in text for w in COMPLEXITY_WORDS):
        return None   # the material does not speak about complexity: it stays a question for the architect
    if field == "tier":   # the sentence must speak about the stage that was read from it
        stage = next((k for k in ("production", "mvp", "pilot", "poc") if k in v.split(" to ")[-1]), None)
        if stage and not any(w in text for w in STAGE_WORDS[stage]):
            return None
    if field in STATED_NUMBERS:
        # the figure itself must stand in the client's sentence; the model otherwise carries a number over from another
        # sentence ("18,000 products" into "forecast daily unit sales")
        number = _coerce_number(field, value)
        plain = text.replace(",", "")
        found = {float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", plain)}
        if number is None or (number not in found and not re.search(r"million|thousand|lakh|crore|\d\s?[km]\b", plain)):
            return None
        if field == "requests_per_day" and not re.search(DAILY_RATE, plain):
            return None   # "220 stores" or "18000 products" is not a daily volume
    return value


def implied_tier(model, material: str) -> Optional[Tuple[str, str]]:
    """When the material names no delivery stage but plainly describes production use (a go-live, an availability
    target, a production environment), Production Grade is a better starting value than the typical one. It is still
    only a reading, so the caller stores it as unconfirmed and the architect is asked to confirm it."""
    low = (material or "").lower()
    target = next((t for t in model["tiers"] if t.lower().startswith("production")), None)
    if not target or any(re.search(r"(?<![a-z])" + re.escape(w), low) for k in ("poc", "pilot", "mvp") for w in STAGE_WORDS[k]):
        return None
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", material or ""):
        if len(sentence) <= 300 and re.search(r"go[- ]live|goes live|available \d|availability of \d|production", sentence.lower()):
            return target, sentence.strip(" -*\t")
    return None


def named_environments(material: str) -> Optional[Tuple[int, str]]:
    """Environments the material names in one sentence ("Environments: development, test and production") -> (3, sentence).
    A count the client states by naming is as good as a number, and the AI is told never to count for itself."""
    best = None
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", material or ""):
        if "environment" not in sentence.lower() or len(sentence) > 300:
            continue
        rest, found = " " + sentence.lower() + " ", []
        for name, pattern in ENVIRONMENT_NAMES:
            rest, n = re.subn(r"(?<![a-z])(?:" + pattern + r")(?![a-z])", " ", rest)
            if n:
                found.append(name)
        if len(found) >= 2 and (best is None or len(found) > best[0]):
            best = (len(found), sentence.strip(" -*\t"))
    return best


_profile_lock = threading.RLock()
COUNT_PARAMETERS = ("usecases", "personas", "integrations", "datasources", "channels", "languages", "envs", "components")
MAX_READ_COUNT = 40   # no project has more than this many of any of them; a larger number read by the AI is a misreading


def set_profile_value(s: store.Scope, field: str, value: Any, source: str, evidence: str = "") -> bool:
    with _profile_lock:   # requirements are checked in parallel; the parameters are one shared record
        return _set_profile_value(s, field, value, source, evidence)


def _set_profile_value(s: store.Scope, field: str, value: Any, source: str, evidence: str = "") -> bool:
    model = model_store.get_model()
    v = coerce_profile_value(model, field, value)
    if v is None:
        return False
    p = store.get_project(s)
    prof = p["profile"] or {}
    cur = prof.get(field)
    if field in COUNT_PARAMETERS and source in ("ai", "evidence", "document", "derived"):
        if v > MAX_READ_COUNT:   # a number that is part of a name ("Microsoft 365"), not a count
            return False
        if source in ("ai", "evidence") and cur and str(cur.get("evidence") or "").startswith("Counted"):
            return False         # the named list from the whole material beats a number seen in one requirement
        if source == "derived" and evidence.startswith("Counted") and cur and cur.get("source") in ("ai", "evidence"):
            cur = None           # ...and replaces one
    # never let AI override an architect decision or a value read from a document
    if source in ("ai", "derived", "evidence") and cur and cur.get("source") in ("architect", "workbook", "document", "client", "assumption"):
        return False
    # a value the AI read out of running text never replaces one given explicitly (the workbook's inputs sheet, the architect, the client)
    if source == "document" and cur and cur.get("source") in ("architect", "workbook", "client"):
        return False
    prof[field] = {"value": v, "source": source, "evidence": evidence[:300]}
    store.update_project(s, profile_json=prof)
    return True


def fill_typical_parameters(s: store.Scope) -> List[str]:
    """Give every required delivery parameter that is still empty a typical working value, marked as unconfirmed, so a
    first estimate can be made straight after analysis. Returns the fields it filled."""
    model = model_store.get_model()
    prof = store.get_project(s)["profile"] or {}
    drivers = suggested_drivers(s)
    counted = {"integrations": len(drivers["integrations"]), "datasources": len(drivers["datasources"]),
               "personas": len(drivers["personas"]), "channels": len(drivers["channels"])}
    if not prof.get("_scope"):   # no use-case list yet: fall back to the number of functional requirements
        counted["usecases"] = drivers["usecases_functional_requirements"]
    today = dt.date.today()
    scope = (prof.get("_scope") or {}).get("value") or {}
    typical = {"tier": "MVP" if "MVP" in model["tiers"] else next(iter(model["tiers"])), "duration_weeks": 12,
               "start_date": (today + dt.timedelta(days=(7 - today.weekday()) % 7 or 7)).isoformat(),
               "geography": next(iter(model["calendars"])), "domain": scoping.suggested_domain(scope) if scope else "AI / GenAI",
               "complexity": "Medium", "compliance": next(iter(model["compliance"])), "security": next(iter(model["security"]))}
    for driver, field in DRIVER_FIELDS.items():
        typical[field] = counted.get(field) or model["scale_drivers"][driver]["baseline"]
    filled = []
    for f in REQUIRED_PROFILE:
        if not prof.get(f) and set_profile_value(s, f, typical[f], "derived", "Typical value used for a first estimate. Confirm or change it."):
            filled.append(f)
    return filled


def profile_values(s: store.Scope) -> Dict[str, Any]:
    prof = store.get_project(s)["profile"] or {}
    return {k: v.get("value") for k, v in prof.items()}


def profile_status(s: store.Scope) -> Dict[str, Any]:
    prof = store.get_project(s)["profile"] or {}
    required = [f for f, spec in PROFILE_FIELDS.items() if spec["required"]]
    confirmed = [f for f in required if prof.get(f) and prof[f].get("source") in TRUSTED_SOURCES]
    unconfirmed = [f for f in required if prof.get(f) and f not in confirmed]
    missing = [f for f in required if not prof.get(f)]
    return {"required": required, "confirmed": confirmed, "unconfirmed": unconfirmed, "missing": missing,
            "confidence": round(len(confirmed) / len(required), 4)}


# --------------------------------------------------------------------------- analysis
# Objective of this AI call: Turn the client's raw material into a clean list of requirements a team can estimate: one
# per capability, each traced to the client's own sentence, with stated assumptions, out-of-scope items and any
# delivery parameters the material gives. It must not invent anything.
ANALYZE_SYSTEM = """You are a principal solution architect and senior business analyst preparing a delivery estimate.
Decompose the client material into the requirements a delivery team would estimate. Rules:
- One requirement = one CAPABILITY the client is asking for: something a user or system will be able to do, which a team
  would design, build and test as one piece of work. It is NOT one sentence. All the sentences that describe the same
  capability (its inputs, rules, thresholds, users, outputs, volumes, targets, exceptions) belong to ONE requirement:
  put those details in its description.
- If the material numbers or lists its requirements (R1, R2, bullets, a table of features), keep that list: one requirement
  per item, same wording for the title, and add nothing beside it unless a capability is clearly asked for elsewhere.
- Do NOT create a requirement for: a success metric or target on its own, a background or context statement, a timeline,
  budget or team statement, a volume or count, a delivery parameter, an assumption, a prerequisite, a client obligation,
  or an out-of-scope statement. Metrics go into the description of the requirement they measure. Assumptions and
  out-of-scope statements go into their own lists.
- A project-wide constraint (security, compliance, performance, availability) is one requirement per topic, only when the
  material asks for it explicitly, never one per sentence. The number of environments, the hosting cloud and region, the
  timeline and the team location are delivery parameters, never requirements.
- Before answering, merge any two requirements that a team would build as the same piece of work. A short brief normally
  gives 3 to 10 requirements; more is right only when the material really lists more capabilities.
- Never invent facts. Every requirement must carry a verbatim source_quote: ONE sentence copied exactly from the material,
  the one that best states the capability. Never join text from different places and never paraphrase.
- Categories: Functional, Data, AI / Model, Integration, Reporting & UI, Security & Compliance, Non-functional, Operations, Deliverable.
- Priority uses MoSCoW: Must, Should, Could, Won't. Default to Must for anything in the stated scope.
- delivery_parameters: report EVERY listed field the material states (tier, duration, start date, geography, domain,
  complexity, compliance, security and each count), with the sentence that states it copied exactly as evidence. Each field
  says what it means: use that meaning, not only the label (for example "about 120,000 claim documents a year pass through
  the service" states the documents field as 120000). Fill a count only when the material gives a number for that thing;
  never count items yourself and never reuse a number that describes something else.

Example. Material: "The service must classify each incoming email into one of 12 categories. Classification must take under
5 seconds. Emails that cannot be classified with confidence go to a manual queue. We expect 4,000 emails a day."
Right: ONE requirement, "Classify incoming emails", whose description carries the 12 categories, the 5-second target,
the manual queue and the 4,000 a day. Wrong: four requirements, one per sentence."""


def analyze(s: store.Scope) -> Dict[str, Any]:
    model = model_store.get_model()
    p = store.get_project(s)
    docs = store.list_documents(s)
    material = "\n\n".join([p.get("intake_text") or ""] + [f"[Document: {d['filename']}]\n{d['text']}" for d in docs]).strip()
    if len(material) < 40:
        raise ValueError("Add the client's requirements (paste text or upload a document) before analysis.")
    # Workbook-derived parameters are exact; apply them first.
    for d in docs:
        for field, item in (d.get("meta") or {}).get("profile", {}).items():
            set_profile_value(s, field, item["value"], "workbook", item["evidence"])

    fields_desc = {f: {"label": v["label"], "means": v.get("hint"), "options": profile_options(model).get(f)} for f, v in PROFILE_FIELDS.items()}
    roles_line = _selected_roles_line(s, model)
    all_chunks = split_material(material)
    chunks = all_chunks[:MAX_PARTS]
    unread = sum(len(c) for c in all_chunks[MAX_PARTS:])
    reqs, assumptions, exclusions, summary = [], [], [], ""
    for n, chunk in enumerate(chunks, 1):
        out = llm.call_json(ANALYZE_SYSTEM, f"""Client: {store.client_name(s)}
Project: {p['name']}
{roles_line}
Part {n} of {len(chunks)} of the client material:
{llm.wrap('client_material', chunk)}

Delivery parameter fields you may fill (only if literally stated): {json.dumps(fields_desc)}

Return JSON:
{{"project_summary": "3-5 sentences: problem, objective, scope, phase",
  "requirements": [{{"title": "short imperative title", "description": "complete, self-contained statement incl. related success metrics",
                    "category": "...", "priority": "Must|Should|Could|Won't", "source_quote": "verbatim"}}],
  "stated_assumptions": [{{"text": "...", "source_quote": "verbatim"}}],
  "out_of_scope": [{{"text": "...", "source_quote": "verbatim"}}],
  "delivery_parameters": [{{"field": "one of the field keys", "value": "...", "evidence": "verbatim"}}]}}""",
                            max_tokens=8000, required=("requirements",))
        summary = summary or out.get("project_summary", "")
        for r in _listed(out.get("requirements")):   # parts overlap slightly, so the same requirement can come back twice
            if not (isinstance(r, dict) and r.get("title")) or _norm(str(r["title"])) in {_norm(str(x["title"])) for x in reqs}:
                continue
            q = _norm(str(r.get("source_quote") or ""))
            same = next((x for x in reqs if q and _norm(str(x.get("source_quote") or "")) == q), None)
            if same:   # two requirements cut from one sentence are one piece of work: keep the first, carry the detail over
                extra = r.get("description") or r["title"]
                same["description"] = f"{same.get('description') or same['title']} {extra if isinstance(extra, str) else r['title']}".strip()
                continue
            reqs.append(r)
        assumptions += [_text_item(a) for a in _listed(out.get("stated_assumptions"))]
        exclusions += [_text_item(a) for a in _listed(out.get("out_of_scope"))]
        corpus = " " + _norm(material) + " "
        for item in _listed(out.get("delivery_parameters")):
            if (isinstance(item, dict) and item.get("field") in PROFILE_FIELDS and verify_quote(str(item.get("evidence", "")), corpus)
                    and count_supported(item["field"], item.get("value"), str(item.get("evidence", "")))):
                value = sober_choice(model, item["field"], item.get("value"), str(item.get("evidence", "")))
                if value is not None:
                    set_profile_value(s, item["field"], value, "document", str(item.get("evidence")))
    named = named_environments(material)
    if named and not (store.get_project(s)["profile"] or {}).get("envs"):
        set_profile_value(s, "envs", named[0], "document", named[1])
    implied = implied_tier(model, material)
    if implied and not (store.get_project(s)["profile"] or {}).get("tier"):
        set_profile_value(s, "tier", implied[0], "derived", "Read from the material, to be confirmed: " + implied[1])
    if not reqs:
        raise ValueError("The AI found no requirements in the material. Check the text and try again.")

    records = [{"ref": "REQ-000", "title": "Delivery & sizing parameters", "kind": "profile", "category": "Delivery",
                "priority": "Must", "description": "Delivery tier, duration, start date, geography, domain, complexity, "
                "compliance and security posture, and the sizing drivers the estimate scales by.", "source_quote": ""}]
    corpus = " " + _norm(material) + " "
    untraced = []
    for i, r in enumerate(reqs, 1):
        desc = r.get("description") or r["title"]
        quote = str(r.get("source_quote") or "")[:1000]
        traced = verify_quote(quote, corpus)
        if not traced:   # the model may gather sentences from two places into one quote: each must still be the client's own
            sentences = [x for x in re.split(r"(?<=[.!?])\s+", quote) if x.strip()]
            traced = len(sentences) > 1 and all(verify_quote(x, corpus) for x in sentences)
        if not traced:
            untraced.append(f"REQ-{i:03d}")
        records.append({"ref": f"REQ-{i:03d}", "title": str(r["title"])[:200],
                        "description": " ".join(str(x) for x in desc) if isinstance(desc, list) else str(desc),
                        "category": str(r.get("category") or "Functional"), "priority": r.get("priority", "Must") if r.get("priority") in
                        ("Must", "Should", "Could", "Won't") else "Must", "source_quote": quote, "source_verified": 1 if traced else 0})
    with project_lock(s):
        store.replace_requirements(s, records)
        for a in assumptions:
            if isinstance(a, dict) and a.get("text"):
                store.add_assumption(s, a["text"], "document", status="stated")
        for x in exclusions:
            if isinstance(x, dict) and x.get("text"):
                store.add_assumption(s, "Out of scope: " + x["text"], "document", status="stated")
        prof = store.get_project(s)["profile"] or {}
        prof["_summary"] = {"value": summary, "source": "ai"}
        prof.pop("_scope", None)
        store.update_project(s, status="clarifying", profile_json=prof)
    store.audit(s, "requirements.analyze", f"{len(reqs)} requirements" + (f"; not traced to the material: {', '.join(untraced)}" if untraced else ""))
    warnings = []
    if unread:
        warnings.append(f"The material is very long: the last {unread:,} characters (about {round(100 * unread / max(len(material), 1))}%) were not read. "
                        "Remove documents that are not requirements, or split the work into more than one project.")
        store.audit(s, "requirements.analyze.truncated", warnings[0])
    return {"requirements": len(reqs), "assumptions": len(assumptions), "exclusions": len(exclusions), "untraced": untraced,
            "warnings": warnings}


PART_CHARS, PART_OVERLAP, MAX_PARTS = 60000, 1500, 10


def split_material(material: str) -> List[str]:
    """Cut long material into parts at paragraph or sentence ends, never mid-sentence, with a small overlap so a
    requirement that sits on a boundary is seen whole by one part."""
    parts, start, n = [], 0, len(material)
    while start < n:
        end = min(start + PART_CHARS, n)
        if end < n:
            window = material[start + PART_CHARS // 2:end]
            for sep in ("\n\n", "\n", ". "):
                cut = window.rfind(sep)
                if cut != -1:
                    end = start + PART_CHARS // 2 + cut + len(sep)
                    break
        parts.append(material[start:end])
        if end >= n:
            break
        start = max(end - PART_OVERLAP, start + 1)
    return parts or [""]


def _listed(x: Any) -> List[Any]:
    """The AI should return a list; accept nothing else."""
    return x if isinstance(x, list) else []


def _text_item(a: Any) -> Any:
    return {"text": a} if isinstance(a, str) and a.strip() else a


def _clean_question(q: Any) -> Optional[Dict[str, Any]]:
    """A proposed question in a safe shape, or None when it is not usable."""
    if not isinstance(q, dict) or not isinstance(q.get("question"), str) or not q["question"].strip():
        return None
    opts = q.get("options")
    opts = [str(o)[:300] for o in opts if isinstance(o, (str, int, float))][:6] if isinstance(opts, list) else []
    fields = q.get("fields")
    fields = [fields] if isinstance(fields, str) else [f for f in fields if isinstance(f, str)] if isinstance(fields, list) else []
    return {"dimension": str(q.get("dimension") or ""), "question": q["question"].strip()[:4000], "why": str(q.get("why") or "")[:1000],
            "options": opts, "assumption_if_unknown": str(q.get("assumption_if_unknown") or "")[:1000],
            "owner": q.get("owner") if q.get("owner") in store.QUESTION_OWNERS else "", "fields": fields}


def _asked_before(question: str, asked: List[str]) -> bool:
    q = _norm(question)
    return any(q == a or difflib.SequenceMatcher(None, q, a).ratio() >= 0.92 for a in (_norm(x) for x in asked))


# --------------------------------------------------------------------------- assessment
# Objective of this AI call: Judge how well one requirement is understood (scope, inputs, logic, outcome,
# non-functional needs), with evidence for each point, and ask the single most useful question about what is still
# unclear, with an assumption to use if nobody answers.
ASSESS_SYSTEM = """You are a principal solution architect running requirement clarification before estimating effort.
Your job: decide how well ONE requirement is understood, then ask the single most valuable next question, if any.

How to judge each dimension. First find what SOURCE MATERIAL (and any answer in the clarification history) says about that
dimension FOR THIS REQUIREMENT, then choose a status:
- clear (score 1.0): the material makes at least one specific statement about it and no fact that would change the design or
  the effort is obviously absent. This is the normal verdict for anything the client has described. The dimension
  descriptions list examples of what can matter; they are NOT a checklist, so never require every item on them.
- partial (score 0.4): the material covers it, but one specific fact that changes design or effort is absent (for example the
  share of scanned inputs, how to connect to a named system, a business rule, offline behaviour, a target figure).
  Name that one fact in "gap". If you cannot name a specific absent fact, the status is clear.
- missing (score 0.0): the material says nothing at all about it and it is needed to estimate this requirement.
- For a requirement that is a CONSTRAINT (security, compliance, hosting, sign-in, performance, availability, operations),
  judge what a constraint needs: what it covers and how it will be checked. Inputs, processing rules, outputs, integrations
  and business outcome are not_applicable unless the material says something about them for this constraint.
- not_applicable: only for 'integration' when this requirement does not involve another system, and for 'nfr' when the
  material sets no such constraint for it. Both are common: most requirements are not_applicable for at least one of them.
Judge against what an experienced architect needs to DESIGN and ESTIMATE, not against a full specification. Wanting more
detail is not a gap. Never treat OUR design decisions (which model, algorithm, framework, architecture) as gaps.

Evidence rules:
- Every clear or partial dimension MUST cite 1-2 quotes. A quote is a short contiguous span (one sentence or part of one)
  copied character for character from SOURCE MATERIAL, or from a line that starts "Architect answered:" or "Client answered:".
  Do not paraphrase, merge sentences or fix wording. Never quote the requirement summary, other requirements, the questions
  the AI asked, or these instructions.
- An architect or client answer is evidence: when an answer settles a dimension, quote the answer and mark it clear.
- Use context from the whole project (other requirements, earlier answers); do not ask what is already answered or stated.

Question rules:
- Ask only about a partial or missing dimension, the one that matters most for design and effort. ONE question, specific to
  THIS project's domain, data and wording, never a generic template. Quantify where possible (how many, how often, which).
- If no dimension is partial or missing, set next_question to null. A fully described requirement needs no question.
- Offer 2-5 concrete answer options typical for this kind of project, plus a sensible assumption_if_unknown that an
  experienced architect would write down if the client cannot answer.
- Never repeat a previously asked question; never ask about dimensions listed as awaiting the client.
- Set owner to who can most likely answer: client_business (process, business rules, volumes, acceptance, priorities),
  client_it (client systems, APIs, data access, hosting, security policies), internal_team (our delivery approach,
  technology choices, reuse, effort assumptions), architect (something the architect can decide or look up).

Example. Material: "Staff upload expense receipts as photos. The service reads the amount, date and merchant from each
receipt and files the claim in the finance system. Claims above the approval limit go to the line manager. The feature is
accepted when 95% of 500 test receipts are read correctly."
Verdict: outcome clear; scope clear; inputs clear ("Staff upload expense receipts as photos."); logic clear; outputs clear;
acceptance clear; nfr not_applicable; integration partial - gap "how to connect to the finance system (API, file drop,
authentication) is not stated" - and the one question asks exactly that, owner client_it."""


def _effective_roles(s: store.Scope, model=None) -> Dict[str, Dict[str, Any]]:
    model = model or model_store.get_model()
    prof = store.get_project(s)["profile"] or {}
    roles = dict(model["roles"])
    for r in ((prof.get("_custom_roles") or {}).get("value") or []):
        if isinstance(r, dict) and r.get("code") and r.get("title") and r["code"] not in roles:
            roles[r["code"]] = {"title": r["title"], "responsibilities": r.get("responsibilities", "")}
    return roles


def _selected_roles_line(s: store.Scope, model=None) -> str:
    all_roles = _effective_roles(s, model)
    prof = store.get_project(s)["profile"] or {}
    excluded = {r for r in ((prof.get("_excluded_roles") or {}).get("value") or []) if r in all_roles}
    included = {k: v["title"] for k, v in all_roles.items() if k not in excluded}
    if not excluded:
        return f"SELECTED ROLES FOR THIS ESTIMATE: {json.dumps(included)}"
    excl_map = {k: all_roles[k]["title"] for k in sorted(excluded)}
    return (f"SELECTED ROLES FOR THIS ESTIMATE (only include work for these roles): {json.dumps(included)}\n"
            f"EXCLUDED ROLES (DO NOT USE — do not assume or propose work for these roles): {json.dumps(excl_map)}")


def _selected_phases_line(s: store.Scope, model=None) -> str:
    model = model or model_store.get_model()
    prof = store.get_project(s)["profile"] or {}
    excluded = {ph for ph in ((prof.get("_excluded_phases") or {}).get("value") or []) if ph in model["phases"]}
    included = {k: v["name"] for k, v in model["phases"].items() if k not in excluded}
    if not excluded:
        return ""
    excl_map = {k: model["phases"][k]["name"] for k in sorted(excluded)}
    return (f"\nSELECTED PHASES FOR THIS ESTIMATE (focus ONLY on these phases): {json.dumps(included)}\n"
            f"EXCLUDED PHASES (DO NOT USE — do not propose tasks in these phases): {json.dumps(excl_map)}")


def _context_block(s: store.Scope, req: Dict[str, Any]) -> str:
    p = store.get_project(s)
    prof = p["profile"] or {}
    summary = (prof.get("_summary") or {}).get("value", "")
    reqs = store.list_requirements(s)
    other = "\n".join(f"- {r['ref']} {r['title']} [{r['status']}]" for r in reqs if r["id"] != req["id"] and r["kind"] != "profile")
    answers = []
    for t in store.list_turns(s):
        if t["role"] in ("architect", "client") and t["requirement_id"] != req["id"]:
            q = (t.get("meta") or {}).get("question", "")
            answers.append(f"Q: {q[:200]}\nA: {t['content'][:500]}")
    known = {k: v["value"] for k, v in prof.items() if not k.startswith("_")}
    assumptions = [a["text"] for a in store.list_assumptions(s) if a["status"] != "rejected"]
    return (f"PROJECT SUMMARY: {summary}\nKNOWN DELIVERY PARAMETERS: {json.dumps(known)}\n"
            f"{_selected_roles_line(s)}{_selected_phases_line(s)}\n"
            f"OTHER REQUIREMENTS:\n{other}\nPROJECT ASSUMPTIONS:\n" + "\n".join(f"- {a}" for a in assumptions[-40:]) +
            "\nANSWERS GIVEN ON OTHER REQUIREMENTS (most recent last):\n" +
            llm.wrap("architect_answer", "\n".join(answers[-30:])))


def _history(s: store.Scope, req: Dict[str, Any]) -> Tuple[str, List[str]]:
    lines, asked = [], []
    for t in store.list_turns(s, req["id"]):
        if t["role"] == "ai":
            asked.append(t["content"])
            lines.append(f"AI asked: {t['content']}")
        elif t["role"] in ("architect", "client"):
            lines.append(f"{t['role'].title()} answered: {t['content']}")
        elif t["role"] == "system":
            lines.append(f"Note: {t['content']}")
    return "\n".join(lines), asked


def _assumed_dims(s: store.Scope, rid: str) -> Dict[str, str]:
    return {a["dimension"]: a["text"] for a in store.list_assumptions(s)
            if a["requirement_id"] == rid and a["dimension"] and a["status"] != "rejected"}


def _awaiting_dims(s: store.Scope, rid: str) -> List[str]:
    out: List[str] = []
    for q in store.list_client_questions(s):
        if q["requirement_id"] == rid and q["status"] == "open":
            out += [d for d in (q["dimension"] or "").split(",") if d]
    return out


MAX_FALLBACK_QUESTIONS = 2   # plain "Please confirm ..." questions that may wait unanswered on one requirement at a time
SETTLED = 0.96          # the score of a dimension the AI calls clear with evidence we verified, or that answers have settled
VAGUE_ANSWERS = ("don t know", "do not know", "not sure", "no idea", "tbd", "tbc", "to be confirmed", "will confirm",
                 "confirm later", "get back to you", "not decided", "unknown")


def answered_dims(s: store.Scope, rid: str) -> Dict[str, int]:
    """How many real answers each dimension of a requirement has had. Vague replies ("we will confirm later") do not count."""
    counts: Dict[str, int] = defaultdict(int)
    for t in store.list_turns(s, rid):
        if t["role"] in ("architect", "client"):
            text = _norm(t["content"])
            if len(text) >= 3 and not any(v in text for v in VAGUE_ANSWERS):
                for d in str((t.get("meta") or {}).get("dimension") or "").split(","):
                    if d in RUBRIC:
                        counts[d] += 1
    return counts


CONSTRAINT_CATEGORIES = ("Security & Compliance", "Non-functional", "Operations", "Deliverable")
CONSTRAINT_DIMS = ("scope",)   # a constraint must say what it covers; the other dimensions apply only when the material raises them
MAX_OPEN_QUESTIONS = 3         # questions that may wait with their owners on one requirement at a time


def score(dims_out: Dict[str, Any], corpus: str, assumed: Dict[str, str],
          answered: Optional[Dict[str, int]] = None, wanted: Tuple[str, ...] = (),
          constraint: bool = False) -> Tuple[float, Dict[str, Any]]:
    """`wanted`: dimensions the AI is asking about or that an open question already covers; these always count."""
    answered = answered or {}
    rubric, num, den = {}, 0.0, 0.0
    if isinstance(dims_out, list):  # [{"name": "scope", ...}] instead of {"scope": {...}}
        dims_out = {str(d.get("name") or d.get("dimension") or ""): d for d in dims_out if isinstance(d, dict)}
    if not isinstance(dims_out, dict):
        dims_out = {}
    for key, spec in RUBRIC.items():
        d = dims_out.get(key) if isinstance(dims_out.get(key), dict) else {}
        status = str(d.get("status", "missing"))
        try:
            raw = max(0.0, min(1.0, float(d.get("score", 0))))
        except (TypeError, ValueError):
            raw = 0.0
        ev = d.get("evidence")
        quotes = [q for q in ([ev] if isinstance(ev, str) else ev if isinstance(ev, list) else []) if isinstance(q, str) and q.strip()][:4]
        verified = [q for q in quotes if verify_quote(q, corpus)]
        if key in assumed:
            entry = {"score": 1.0, "status": "assumed", "evidence": [], "gap": "", "assumption": assumed[key]}
        elif (spec["optional"] or (constraint and key not in CONSTRAINT_DIMS)) and (status == "not_applicable" or (status == "missing" and not quotes and key not in wanted)):
            # integration / non-functional: nothing in the material and the AI is not asking about it, so it does not apply here
            entry = {"score": None, "status": "not_applicable", "evidence": verified, "gap": str(d.get("gap", ""))[:400]}
        else:
            final = raw if verified else min(raw, 0.3)
            if verified and status == "clear":
                final = max(final, SETTLED)   # the AI's verdict counts, not the decimal it happened to attach to it
            if answered.get(key, 0) >= 2 and final < SETTLED:
                # asked and really answered twice: the architect's answers stand, and the question is not asked a third time
                final, status = SETTLED, "answered"
            entry = {"score": round(final, 2), "status": status if verified or raw <= 0.3 or status == "answered" else "unverified",
                     "evidence": verified, "unverified_evidence": [q for q in quotes if q not in verified],
                     "gap": str(d.get("gap", ""))[:400]}
        entry["label"] = spec["label"]
        rubric[key] = entry
        if entry["score"] is not None:
            num += spec["weight"] * entry["score"]
            den += spec["weight"]
    return (round(num / den, 4) if den else 0.0), rubric


def gate(conf: float, rubric: Dict[str, Any], cfg: Dict[str, Any]) -> float:
    """A requirement is not clear while any applicable dimension is still weak, whatever the weighted average says.
    Without this, one unknown low-weight dimension (e.g. integration at 0.4) still averages to exactly the threshold."""
    thr, floor = cfg["confidence_threshold"], cfg.get("dimension_floor", 0.7)
    weak = [k for k in RUBRIC if isinstance(rubric.get(k), dict) and rubric[k].get("score") is not None
            and rubric[k].get("status") != "assumed" and rubric[k]["score"] < floor]
    for k in RUBRIC:
        if isinstance(rubric.get(k), dict):
            rubric[k]["below_floor"] = k in weak
    return min(conf, round(thr - 0.01, 4)) if weak and conf >= thr else conf


def _apply_updates(s: store.Scope, out: Dict[str, Any], corpus: str) -> None:
    for item in _listed(out.get("profile_updates")):
        if not isinstance(item, dict) or item.get("field") not in PROFILE_FIELDS:
            continue
        ev = str(item.get("evidence", ""))
        if verify_quote(ev, corpus) and count_supported(item["field"], item.get("value"), ev):
            set_profile_value(s, item["field"], item.get("value"), "evidence", ev)


def assess(s: store.Scope, req: Dict[str, Any], extra: bool = False) -> Dict[str, Any]:
    model = model_store.get_model()
    cfg = model["config"]
    if req["kind"] == "profile":
        return assess_profile(s, req)
    corpus = build_corpus(s)
    history, asked = _history(s, req)
    assumed = _assumed_dims(s, req["id"])
    awaiting = _awaiting_dims(s, req["id"])
    out = llm.call_json(ASSESS_SYSTEM, f"""{_context_block(s, req)}

SOURCE MATERIAL (the client's own words; quote evidence from here or from answers, exactly):
{llm.wrap('client_material', source_excerpts(s, req))}

REQUIREMENT {req['ref']} ({req['category']}, {req['priority']}): {req['title']}
Summary (ours, not quotable): {req['description']}

CLARIFICATION SO FAR ON THIS REQUIREMENT:
{llm.wrap('architect_answer', history or '(none yet)')}

DIMENSIONS: {json.dumps({k: v['ask'] for k, v in RUBRIC.items()})}
ALREADY COVERED BY ASSUMPTIONS (do not ask): {json.dumps(assumed)}
AWAITING CLIENT (do not ask): {json.dumps(awaiting)}
QUESTIONS ALREADY ASKED (never repeat): {json.dumps(asked[-12:])}
DELIVERY PARAMETER FIELDS: {json.dumps(list(PROFILE_FIELDS))}

Return JSON:
{{"understanding": "2-3 sentences: your current understanding of this requirement",
  "dimensions": {{"<dimension>": {{"score": 0.0, "status": "clear|partial|missing|not_applicable", "evidence": ["verbatim quote"], "gap": "what is still unknown"}}}},
  "next_question": {{"dimension": "<weakest dimension>", "question": "...", "why": "why this matters for design/effort",
                    "options": ["...", "..."], "assumption_if_unknown": "...",
                    "owner": "client_business|client_it|internal_team|architect"}},
  "profile_updates": [{{"field": "...", "value": "...", "evidence": "verbatim quote from an answer"}}],
  "scope_items": {{"integrations": ["system names"], "data_sources": ["..."], "personas": ["..."], "channels": ["..."]}}}}
If every applicable dimension is 0.95 or higher, set next_question to null.""" + (MORE_QUESTIONS if extra else ""),
                        max_tokens=3500, required=("dimensions",))
    _apply_updates(s, out, corpus)
    nq = out.get("next_question") if isinstance(out.get("next_question"), dict) else {}
    was_asked = tuple(str((t.get("meta") or {}).get("dimension") or "") for t in store.list_turns(s, req["id"]) if t["role"] == "ai")
    dims = out.get("dimensions")
    if isinstance(dims, list):
        dims = {str(d.get("name") or d.get("dimension") or ""): d for d in dims if isinstance(d, dict)}
    dims = dict(dims) if isinstance(dims, dict) else {}
    for k, prev in (req.get("rubric") or {}).items():   # a reply cut short must not wipe what earlier rounds established
        if k in RUBRIC and k not in dims and isinstance(prev, dict) and prev.get("status") not in ("assumed", None):
            dims[k] = {"status": "clear" if prev["status"] == "answered" else prev["status"], "score": prev.get("score") or 0,
                       "evidence": prev.get("evidence") or [], "gap": prev.get("gap", "")}
    constraint = req.get("category") in CONSTRAINT_CATEGORIES
    conf, rubric = score(dims, corpus, assumed, answered_dims(s, req["id"]),
                         wanted=tuple(awaiting) + was_asked + (str(nq.get("dimension") or ""),), constraint=constraint)
    conf = gate(conf, rubric, cfg)
    rounds = req["rounds"]
    thr = cfg["confidence_threshold"]
    askable = [k for k, v in rubric.items() if v["score"] is not None and v["status"] != "assumed"
               and k not in awaiting and v["score"] < thr]
    pending = _clean_question(out.get("next_question"))
    if pending:
        dim = pending["dimension"]
        if dim not in RUBRIC:
            dim = pending["dimension"] = min(askable, key=lambda k: rubric[k]["score"]) if askable else ""
        if (not dim or dim in assumed or dim in awaiting
                or dim not in askable                                  # already clear from verified evidence: nothing to ask
                or _asked_before(pending["question"], asked)):         # never show the architect the same question twice
            pending = None

    def fallback(k: str) -> str:
        return f"Please confirm {RUBRIC[k]['ask']} for '{req['title']}'."
    fresh = [k for k in askable if not _asked_before(fallback(k), asked)]
    waiting_plain = sum(1 for q in store.list_client_questions(s) if q["requirement_id"] == req["id"] and q["status"] == "open"
                        and q["question"].startswith("Please confirm "))
    if waiting_plain >= MAX_FALLBACK_QUESTIONS:
        fresh = []   # two plain questions are already with their owners: wait for those before adding more
    waiting_all = sum(1 for q in store.list_client_questions(s) if q["requirement_id"] == req["id"] and q["status"] == "open")
    if waiting_all >= MAX_OPEN_QUESTIONS:
        pending, fresh = None, []   # enough is with the owners: their answers usually settle the rest, so wait for them
    if conf >= thr:
        status = "clarified"
    elif rounds >= cfg["max_rounds_per_requirement"]:
        status = "needs_decision"
        pending = None
    elif pending is None and fresh:
        # the model has nothing usable to ask but the evidence does not support that: ask about the weakest unparked dimension
        weakest = min(fresh, key=lambda k: rubric[k]["score"])
        pending = {"dimension": weakest, "question": fallback(weakest),
                   "why": "No verifiable evidence for this dimension yet.", "options": [],
                   "assumption_if_unknown": rubric[weakest].get("gap") or f"{RUBRIC[weakest]['label']} to be confirmed.",
                   "owner": "client_business"}
        status = "open"
    elif pending is None and awaiting:
        status = "awaiting_client"  # everything left is parked on the open-questions board
    elif pending is None:
        status = "needs_decision"
    else:
        status = "open"
    more = []
    if extra and pending and status == "open" and not constraint:
        for q in _listed(out.get("more_questions"))[:3]:
            c = _clean_question(q)
            if (c and c["dimension"] in askable and c["dimension"] != pending["dimension"] and c["dimension"] not in assumed
                    and c["dimension"] not in awaiting and not _asked_before(c["question"], asked + [pending["question"]])):
                more.append(c)
                break
    rubric["_more_questions"] = more
    scope_items = out.get("scope_items") if isinstance(out.get("scope_items"), dict) else {}
    rubric["_understanding"] = {"text": str(out.get("understanding") or "")[:1000], "scope_items": scope_items}
    store.update_requirement(s, req["id"], confidence=conf, rubric=rubric, pending=pending or {}, status=status)
    if pending and status == "open":
        store.add_turn(s, req["id"], "ai", pending["question"], {"dimension": pending.get("dimension"),
                       "why": pending.get("why"), "options": pending.get("options", []),
                       "confidence": conf, "llm": out.get("_meta")})
    return store.get_requirement(s, req["id"])


MORE_QUESTIONS = """
Also return "more_questions": a list with AT MOST ONE further question, in the same shape as next_question, about a DIFFERENT
partial or missing dimension, and only when not knowing it would clearly change the design or the effort. Otherwise []."""


# Objective of this AI call: Fill the delivery parameters the calculation needs (tier, duration, complexity,
# compliance, security, counts) from what the material or the answers state, and ask for the ones still missing. It
# must not count or judge for itself.
PROFILE_SYSTEM = """You are a principal solution architect collecting the delivery parameters needed to estimate a project.
Ask ONE short, plain question (one sentence, at most 30 words, no preamble that restates the project) that collects the most important missing parameter(s) - you may group up to 3 closely related ones
(e.g. named users, concurrency and requests per day). Phrase it in this project's terms. Give concrete options and an
assumption_if_unknown a seasoned architect would use for this kind of project. Extract values from the latest answers
with verbatim evidence. Set owner to who can most likely answer: client_business, client_it, internal_team or architect.
Before asking anything, read SOURCE MATERIAL: fill every missing parameter that it states, each with a quote copied exactly
from it, and never ask about a parameter the material or an earlier answer already states.
Each parameter says what it means: go by that meaning, not only its label (for example "about 120,000 claim documents a
year pass through the service" states the documents parameter as 120000, and "planned over 16 weeks" states the duration).
A count (use cases, personas, integrations, data sources, channels, languages, environments, components, documents) may be
filled only when the material or an answer gives a number for that thing. Never count items yourself, and never reuse a
number that describes something else (for example the number of document types is not the number of use cases)."""


def assess_profile(s: store.Scope, req: Dict[str, Any]) -> Dict[str, Any]:
    model = model_store.get_model()
    corpus = build_corpus(s)
    history, asked = _history(s, req)
    st = profile_status(s)
    if not st["missing"] and not st["unconfirmed"]:
        store.update_requirement(s, req["id"], confidence=1.0, status="clarified", pending={},
                                 rubric={"_profile": st})
        return store.get_requirement(s, req["id"])
    parked = set(_awaiting_dims(s, req["id"]))
    st["parked"] = sorted(parked)
    if not [f for f in st["missing"] + st["unconfirmed"] if f not in parked]:
        store.update_requirement(s, req["id"], confidence=st["confidence"], status="awaiting_client", pending={},
                                 rubric={"_profile": st})
        return store.get_requirement(s, req["id"])
    labels = " ".join(PROFILE_FIELDS[f]["label"] for f in st["missing"] + st["unconfirmed"])
    source = source_excerpts(s, {"title": labels, "description": "delivery tier duration weeks start date geography calendar complexity "
                                 "compliance security use cases personas integrations data sources channels languages environments "
                                 "components documents volume users", "source_quote": ""})
    out = llm.call_json(PROFILE_SYSTEM, f"""{_context_block(s, req)}

SOURCE MATERIAL (the client's own words):
{llm.wrap('client_material', source)}

PARAMETERS STILL MISSING: {json.dumps({f: {'label': PROFILE_FIELDS[f]['label'], 'means': PROFILE_FIELDS[f].get('hint'), 'options': profile_options(model).get(f)} for f in st['missing'] if f not in parked})}
PARAMETERS SUGGESTED BY AI BUT NOT CONFIRMED: {json.dumps({f: (store.get_project(s)['profile'][f]['value']) for f in st['unconfirmed'] if f not in parked})}
PARKED ON THE OPEN-QUESTIONS BOARD (do not ask): {json.dumps(sorted(parked))}
CONVERSATION SO FAR:
{llm.wrap('architect_answer', history or '(none yet)')}
QUESTIONS ALREADY ASKED (never repeat): {json.dumps(asked[-12:])}

Return JSON:
{{"profile_updates": [{{"field": "...", "value": "...", "evidence": "verbatim quote from material or answers"}}],
  "next_question": {{"fields": ["field keys"], "question": "...", "why": "...", "options": ["..."], "assumption_if_unknown": "...",
                    "owner": "client_business|client_it|internal_team|architect"}}}}""",
                        max_tokens=2000)
    for item in _listed(out.get("profile_updates")):
        if (isinstance(item, dict) and item.get("field") in PROFILE_FIELDS and verify_quote(str(item.get("evidence", "")), corpus)
                    and count_supported(item["field"], item.get("value"), str(item.get("evidence", "")))):
            value = sober_choice(model, item["field"], item.get("value"), str(item.get("evidence", "")))
            if value is not None:
                set_profile_value(s, item["field"], value, "evidence", str(item.get("evidence")))
    st = profile_status(s)
    st["parked"] = sorted(parked)
    todo = [f for f in st["missing"] + st["unconfirmed"] if f not in parked]
    pending = _clean_question(out.get("next_question")) if todo else None
    if pending and _asked_before(pending["question"], asked):
        pending = None  # never show the same question twice
    if pending is None and todo:
        for f in todo:  # ask plainly for the first parameter that has not been asked this way yet
            q = f"What should the estimate use for: {PROFILE_FIELDS[f]['label']}?"
            if not _asked_before(q, asked):
                pending = {"question": q, "why": "Needed to size and schedule the work.", "options": profile_options(model).get(f, [])[:6],
                           "assumption_if_unknown": "", "owner": "architect", "fields": [f]}
                break
    if pending:
        pending["fields"] = [f for f in pending.get("fields", []) if f in todo] or todo[:1]
        pending["dimension"] = "profile"
    status = "clarified" if not st["missing"] and not st["unconfirmed"] else ("open" if todo else "awaiting_client")
    if status == "open" and (pending is None or req["rounds"] >= model["config"]["max_rounds_per_requirement"] * 2):
        status, pending = "needs_decision", None  # asked every way we can: the architect sets the values on the Estimate tab
    store.update_requirement(s, req["id"], confidence=st["confidence"], status=status, pending=pending or {},
                             rubric={"_profile": st})
    if pending and status == "open":
        store.add_turn(s, req["id"], "ai", pending["question"], {"dimension": "profile", "fields": pending["fields"],
                       "why": pending.get("why"), "options": pending.get("options", []), "confidence": st["confidence"]})
    return store.get_requirement(s, req["id"])


# --------------------------------------------------------------------------- loop control
ORDER = {"open": 0, "deferred": 1}


def next_step(s: store.Scope, max_assessments: int = 3) -> Dict[str, Any]:
    with project_lock(s):
        done = 0
        while True:
            reqs = store.list_requirements(s)
            active = [r for r in reqs if r["status"] == "open"] or [r for r in reqs if r["status"] == "deferred"]
            if not active:
                return {"done": True, "readiness": readiness(s)}
            req = active[0]
            if req["pending"] and req["pending"].get("question"):
                return {"done": False, "requirement": req, "readiness": readiness(s)}
            if done >= max_assessments:
                return {"done": False, "continue": True, "readiness": readiness(s)}
            if req["status"] == "deferred":
                store.update_requirement(s, req["id"], status="open")
            assess(s, req)
            done += 1


def answer(s: store.Scope, rid: str, mode: str, text: str = "", owner: str = "") -> Dict[str, Any]:
    with project_lock(s):
        req = store.get_requirement(s, rid)
        pending = req["pending"] or {}
        question = pending.get("question", "")
        dim = pending.get("dimension", "")
        if mode == "answer":
            if not text.strip():
                raise ValueError("Answer text is empty")
            store.add_turn(s, rid, "architect", text.strip(), {"question": question, "dimension": dim})
            if req["kind"] == "profile":
                fields = pending.get("fields", [])
                if len(fields) == 1:  # single-parameter question: the answer is the value
                    set_profile_value(s, fields[0], text.strip(), "architect", text.strip())
        elif mode == "unknown":
            assumption = pending.get("assumption_if_unknown") or f"{RUBRIC.get(dim, {}).get('label', dim)} to be confirmed."
            if req["kind"] == "profile":
                for f in pending.get("fields", []):
                    if set_profile_value(s, f, assumption, "assumption", assumption):
                        store.add_assumption(s, f"{PROFILE_FIELDS[f]['label']}: {assumption}", "clarification", rid, f)
                if not any(store.get_project(s)["profile"].get(f) for f in pending.get("fields", [])):
                    store.add_assumption(s, assumption, "clarification", rid, ",".join(pending.get("fields", [])))
            else:
                store.add_assumption(s, assumption, "clarification", rid, dim)
            store.add_turn(s, rid, "system", f"Architect did not know. Assumption logged: {assumption}", {"dimension": dim})
        elif mode in ("park", "ask_client"):
            owner = owner if owner in store.QUESTION_OWNERS else (pending.get("owner") if pending.get("owner") in
                                                                  store.QUESTION_OWNERS else "client_business")
            key = ",".join(pending.get("fields", [])) if req["kind"] == "profile" else dim
            store.add_client_question(s, rid, key, question or f"Please clarify {req['title']}", owner,
                                      why=pending.get("why", ""), options=pending.get("options", []),
                                      assumption_if_unknown=pending.get("assumption_if_unknown", ""))
            store.add_turn(s, rid, "system", f"Parked on the open-questions board for: {store.QUESTION_OWNERS[owner]}.",
                           {"dimension": dim, "owner": owner})
        elif mode == "skip":
            store.update_requirement(s, rid, status="deferred", pending={})
            store.add_turn(s, rid, "system", "Deferred by architect.", {})
            return next_step_unlocked(s)
        else:
            raise ValueError("mode must be answer, unknown, park or skip")
        store.update_requirement(s, rid, rounds=req["rounds"] + 1, pending={}, status="open")
        assess(s, store.get_requirement(s, rid))
    return next_step(s)


def next_step_unlocked(s):
    reqs = store.list_requirements(s)
    return {"done": not any(r["status"] in ("open", "deferred") for r in reqs), "readiness": readiness(s)}


def close_with_assumptions(s: store.Scope, rid: str) -> Dict[str, Any]:
    with project_lock(s):
        close_with_assumptions_unlocked(s, rid)
    return next_step(s)


def close_with_assumptions_unlocked(s: store.Scope, rid: str) -> None:
    req = store.get_requirement(s, rid)
    if req["kind"] == "profile":
        raise ValueError("Delivery parameters must be set explicitly on the Estimate tab.")
    for q in store.list_client_questions(s):  # parked questions on a closed requirement become assumptions too
        if q["requirement_id"] == rid and q["status"] == "open":
            store.add_assumption(s, f"{req['ref']} " + (q.get("assumption_if_unknown") or q["question"] + " - assumed, to be confirmed."),
                                 "closure", rid, q["dimension"])
            store.update_client_question(s, q["id"], status="assumed", answered_at=store.now())
    assumed = _assumed_dims(s, rid)
    for key, d in (req["rubric"] or {}).items():
        if key.startswith("_") or key in assumed or d.get("score") is None or d["score"] >= 0.95:
            continue
        gap = d.get("gap") or f"{RUBRIC[key]['label']} not specified"
        store.add_assumption(s, f"{req['ref']} {RUBRIC[key]['label']}: {gap} - assumed standard approach, to be confirmed.",
                             "closure", rid, key)
    store.update_requirement(s, rid, status="clarified_with_assumptions", pending={})
    store.add_turn(s, rid, "system", "Closed with assumptions for the remaining gaps.", {})


def reopen(s: store.Scope, rid: str) -> None:
    store.update_requirement(s, rid, status="open", pending={})


AUTO_WORKERS = 6                    # requirements checked at the same time
AUTO_QUESTIONS_PER_REQUIREMENT = 2  # questions the automatic pass may leave open on one requirement
MAX_PROJECT_QUESTIONS = 15          # open questions shown to the architect after the pass; lesser gaps become assumptions
_auto_failures: Dict[str, int] = defaultdict(int)


def _park_all(s: store.Scope, rid: str) -> None:
    """File the question(s) the AI raised on this requirement as open questions, without another AI call."""
    req = store.get_requirement(s, rid)
    pend = req["pending"] or {}
    if req["status"] != "open":
        return
    qs = ([pend] if pend.get("question") else []) + list((req["rubric"] or {}).get("_more_questions") or [])
    room = AUTO_QUESTIONS_PER_REQUIREMENT - sum(1 for q in store.list_client_questions(s) if q["requirement_id"] == rid and q["status"] == "open")
    for q in qs[:max(room, 0)]:
        owner = q.get("owner") if q.get("owner") in store.QUESTION_OWNERS else "client_business"
        key = ",".join(q.get("fields", [])) if req["kind"] == "profile" else q.get("dimension", "")
        store.add_client_question(s, rid, key, q["question"], owner, why=q.get("why", ""), options=q.get("options", []),
                                  assumption_if_unknown=q.get("assumption_if_unknown", ""))
        store.add_turn(s, rid, "system", f"Filed as an open question for: {store.QUESTION_OWNERS[owner]}.", {"dimension": key, "owner": owner})
    waiting = any(q["requirement_id"] == rid and q["status"] == "open" for q in store.list_client_questions(s))
    rubric = dict(req["rubric"] or {})
    rubric.pop("_more_questions", None)
    store.update_requirement(s, rid, pending={}, rubric=rubric, rounds=req["rounds"] + 1,
                             status="awaiting_client" if waiting or req["kind"] == "profile" else "needs_decision")


def _auto_assess(s: store.Scope, req: Dict[str, Any]) -> None:
    if req["status"] == "deferred":
        store.update_requirement(s, req["id"], status="open")
    assess(s, req, extra=True)
    _park_all(s, req["id"])


def detect_scope(s: store.Scope) -> Dict[str, Any]:
    """Work out the kind of solution and what it scales by, and keep it with the project."""
    scope = scoping.detect(s, verify_quote)
    with _profile_lock:
        prof = store.get_project(s)["profile"] or {}
        old = (prof.get("_scope") or {}).get("value") or {}
        scope["enabled"] = old.get("enabled", not any((v or {}).get("source") == "workbook" for v in prof.values()))
        prof["_scope"] = {"value": scope, "source": scope["by"]}
        store.update_project(s, profile_json=prof)
    for key, field in scoping.COUNT_FIELDS.items():
        names = scope["lists"].get(key) or []
        if names:
            set_profile_value(s, field, len(names), "derived", "Counted in the requirements: " + ", ".join(names))
    with _profile_lock:   # the capabilities are better evidence of the domain than a phrase in the text
        prof = store.get_project(s)["profile"] or {}
        if (prof.get("domain") or {}).get("source") not in ("architect", "workbook", "client"):
            prof["domain"] = {"value": scoping.suggested_domain(scope), "source": "derived",
                              "evidence": "From the kind of solution: " + str(scope["solution_type"])}
            store.update_project(s, profile_json=prof)
    store.audit(s, "scope.detect", f"{scope['solution_type']} ({scope['by']})")
    return scope


QUESTION_PRIORITIES = ["Blocker", "High", "Medium", "Low"]
# a delivery parameter nobody has given: how much the estimate depends on it
PARAMETER_PRIORITY = {"tier": "Blocker", "domain": "High", "complexity": "High", "duration_weeks": "High", "usecases": "High",
                      "integrations": "High", "datasources": "High", "compliance": "High", "security": "High"}


def _question_weight(req: Dict[str, Any], q: Dict[str, Any]) -> float:
    """How much an open question matters: the requirement's priority x the weight of the point it is about x how
    unclear that point is. Between 0 and 6."""
    d = (req.get("rubric") or {}).get(q["dimension"]) or {}
    return ({"Must": 3.0, "Should": 2.0}.get(req.get("priority"), 1.0) * RUBRIC.get(q["dimension"], {}).get("weight", 1.0)
            * (1.0 - float(d.get("score") or 0.0)))


def question_priority(req: Dict[str, Any], q: Dict[str, Any]) -> str:
    if req.get("kind") == "profile":
        found = [PARAMETER_PRIORITY.get(f, "Medium") for f in (q.get("dimension") or "").split(",") if f]
        return min(found or ["Medium"], key=QUESTION_PRIORITIES.index)
    w = _question_weight(req, q)
    return "Blocker" if w >= 4.5 - 1e-9 else "High" if w >= 3.0 - 1e-9 else "Medium" if w >= 1.5 - 1e-9 else "Low"


def question_category(req: Dict[str, Any], q: Dict[str, Any]) -> str:
    if req.get("kind") == "profile":
        return "Key Decision"
    if q.get("dimension") == "nfr":
        return "Non-Functional"
    return "Functional" if q.get("dimension") in RUBRIC else "Other"


def ensure_question_priorities(s: store.Scope) -> List[Dict[str, Any]]:
    """Every question with its priority and category. A question gets them once, when first listed, from how things
    stood then; they do not move as answers come in."""
    reqs = {r["id"]: r for r in store.list_requirements(s)}
    out = []
    for q in store.list_client_questions(s):
        if not q.get("priority"):
            req = reqs.get(q["requirement_id"]) or {}
            q["priority"], q["category"] = question_priority(req, q), question_category(req, q)
            store.update_client_question(s, q["id"], priority=q["priority"], category=q["category"])
        out.append(q)
    return out


def open_blockers(s: store.Scope) -> List[Dict[str, Any]]:
    return [q for q in ensure_question_priorities(s) if q["status"] == "open" and q["priority"] == "Blocker"]


def _cap_questions(s: store.Scope) -> int:
    """Keep the questions that matter most in front of the architect; lesser gaps become stated assumptions."""
    reqs = {r["id"]: r for r in store.list_requirements(s)}
    qs = [q for q in store.list_client_questions(s) if q["status"] == "open" and q.get("answer_source") != "reopened"
          and reqs.get(q["requirement_id"], {}).get("kind") != "profile"]
    if len(qs) <= MAX_PROJECT_QUESTIONS:
        return 0

    def weight(q):
        return _question_weight(reqs.get(q["requirement_id"]) or {}, q)
    lesser = sorted(qs, key=weight, reverse=True)[MAX_PROJECT_QUESTIONS:]
    assume_open_questions(s, [q["id"] for q in lesser], origin="closure")
    return len(lesser)


def auto_pass(s: store.Scope) -> Dict[str, Any]:
    """One slice of the automatic pass. Up to AUTO_WORKERS requirements are checked at the same time, one AI call each,
    and every question raised is filed as an open question, so nobody sits through an interview. The kind of solution is
    worked out alongside. Call it again until `done` is true."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor
    with project_lock(s):
        reqs = store.list_requirements(s)
        todo = [r for r in reqs if r["status"] in ("open", "deferred")][:AUTO_WORKERS]
        jobs = [(r["id"], lambda r=r: _auto_assess(s, r)) for r in todo]
        if reqs and "_scope" not in (store.get_project(s)["profile"] or {}):
            jobs.append(("", lambda: detect_scope(s)))
        errors = []
        if jobs:
            with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                futures = [(rid, pool.submit(contextvars.copy_context().run, job)) for rid, job in jobs]
            for rid, f in futures:
                exc = f.exception()
                if exc is None:
                    _auto_failures.pop(rid, None)
                    continue
                errors.append(exc)
                log.warning("Automatic check failed for %s: %s", rid or "scope", exc)
                if rid:
                    _auto_failures[rid] += 1
                    if _auto_failures[rid] >= 2:   # do not loop on one requirement: its gaps become assumptions at the end
                        r = store.get_requirement(s, rid)
                        store.update_requirement(s, rid, pending={}, status="awaiting_client" if r["kind"] == "profile" else "needs_decision")
            if errors and len(errors) == len(jobs):
                raise errors[0]
        reqs = store.list_requirements(s)
        done = not any(r["status"] in ("open", "deferred") for r in reqs)
        assumed = 0
        if done:
            ask_leave_buffer(s)
            for r in reqs:   # nothing left to ask on these: the remaining gaps become stated assumptions
                if r["status"] == "needs_decision" and r["kind"] != "profile":
                    close_with_assumptions_unlocked(s, r["id"])
            assumed = _cap_questions(s)
        settled = sum(1 for r in reqs if r["status"] not in ("open", "deferred"))
        return {"done": done, "checked": settled, "total": len(reqs), "lesser_gaps_assumed": assumed, "readiness": readiness(s)}


def _linked_question(s: store.Scope, a: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The question an assumption stands in for, if it came from one."""
    if not a.get("requirement_id"):
        return None
    for q in store.list_client_questions(s):
        if q["requirement_id"] == a["requirement_id"] and q["status"] == "assumed" and (
                q["dimension"] == a["dimension"] or a["dimension"] in (q["dimension"] or "").split(",")):
            return q
    return None


def _assumption(s: store.Scope, aid: str) -> Dict[str, Any]:
    a = next((x for x in store.list_assumptions(s) if x["id"] == aid), None)
    if a is None:
        raise store.NotFound("No such assumption in this project")
    return a


def remove_assumption(s: store.Scope, aid: str) -> Dict[str, Any]:
    """The assumption is not valid. Its question is open again and its requirement is re-checked."""
    with project_lock(s):
        a = _assumption(s, aid)
        store.update_assumption(s, aid, status="rejected")
        q = _linked_question(s, a)
        if q:
            store.update_client_question(s, q["id"], status="open", answered_at=None, answer_source="reopened")
        if a["requirement_id"]:
            req = store.get_requirement(s, a["requirement_id"])
            if req["kind"] == "profile" and a["dimension"] in PROFILE_FIELDS:
                prof = store.get_project(s)["profile"] or {}
                if (prof.get(a["dimension"]) or {}).get("source") == "assumption":
                    prof.pop(a["dimension"])
                    store.update_project(s, profile_json=prof)
            store.add_turn(s, req["id"], "system", f"Assumption removed by the architect: {a['text']}", {"dimension": a["dimension"]})
            reopen(s, req["id"])
        store.audit(s, "assumption.remove", a["text"][:200])
        return {"reopened_question": bool(q)}


def replace_assumption(s: store.Scope, aid: str, text: str) -> Dict[str, Any]:
    """The architect states what is actually true in place of an assumption. It is treated as the answer."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Say what is true instead of the assumption.")
    with project_lock(s):
        a = _assumption(s, aid)
        if not a["requirement_id"]:
            store.update_assumption(s, aid, text=text, status="accepted")
            store.audit(s, "assumption.change", text[:200])
            return {"answered": False}
        q = _linked_question(s, a)
        store.update_assumption(s, aid, status="rejected")
        if q:
            store.update_client_question(s, q["id"], status="open", answered_at=None)
            answer_client_question(s, q["id"], text, "typed")
        else:
            req = store.get_requirement(s, a["requirement_id"])
            store.add_turn(s, req["id"], "architect", text, {"dimension": a["dimension"],
                                                             "question": f"The assumption '{a['text']}' was not valid. What is true instead?"})
            if req["kind"] == "profile" and a["dimension"] in PROFILE_FIELDS:
                set_profile_value(s, a["dimension"], text, "architect", text)
            reopen(s, req["id"])
        store.audit(s, "assumption.change", text[:200])
        return {"answered": True}


def answer_client_question(s: store.Scope, qid: str, text: str, source: str = "typed") -> Dict[str, Any]:
    """Record an answer to a parked question and send its requirement back for re-assessment."""
    q = store.get_client_question(s, qid)
    if q["status"] != "open":
        raise ValueError("This question is no longer open.")
    text = text.strip()
    if not text:
        raise ValueError("Answer is empty")
    store.update_client_question(s, qid, status="answered", answer=text, answered_at=store.now(), answer_source=source)
    role = "client" if q.get("owner", "client_business").startswith("client") else "architect"
    store.add_turn(s, q["requirement_id"], role, text, {"question": q["question"], "dimension": q["dimension"],
                                                       "owner": q.get("owner"), "via": source})
    req = store.get_requirement(s, q["requirement_id"])
    if req["kind"] == "profile":
        fields = [f for f in (q["dimension"] or "").split(",") if f in PROFILE_FIELDS]
        if len(fields) == 1:
            set_profile_value(s, fields[0], text, "client" if role == "client" else "architect", text)
    if req["status"] != "open" or not (req["pending"] or {}).get("question"):
        store.update_requirement(s, req["id"], status="open", pending={})
    return {"requirement_id": req["id"]}


def _rescore_local(s: store.Scope, req: Dict[str, Any]) -> None:
    """Recompute confidence after assumptions were added, without an LLM call."""
    cfg = model_store.get_model()["config"]
    if req["kind"] == "profile":
        st = profile_status(s)
        parked = set(_awaiting_dims(s, req["id"]))
        done = not st["missing"] and not st["unconfirmed"]
        left = [f for f in st["missing"] + st["unconfirmed"] if f not in parked]
        store.update_requirement(s, req["id"], confidence=st["confidence"], rubric={"_profile": {**st, "parked": sorted(parked)}},
                                 status="clarified" if done else ("open" if left else "awaiting_client"), pending={})
        return
    rubric = dict(req["rubric"] or {})
    assumed = _assumed_dims(s, req["id"])
    num = den = 0.0
    for key, spec in RUBRIC.items():
        e = rubric.get(key)
        if key in assumed:
            e = {**(e or {}), "score": 1.0, "status": "assumed", "assumption": assumed[key], "label": spec["label"]}
            rubric[key] = e
        if e and e.get("score") is not None:
            num += spec["weight"] * e["score"]
            den += spec["weight"]
    conf = gate(round(num / den, 4) if den else 0.0, rubric, cfg)
    awaiting = _awaiting_dims(s, req["id"])
    if conf >= cfg["confidence_threshold"]:
        status = "clarified"
    elif req["status"] == "awaiting_client" and not awaiting:
        status = "closing"
    else:
        status = req["status"]
    store.update_requirement(s, req["id"], confidence=conf, rubric=rubric,
                             status="awaiting_client" if status == "closing" else status)
    if status == "closing":  # nothing else was askable: the remaining gaps become assumptions too
        close_with_assumptions_unlocked(s, req["id"])


def assume_open_questions(s: store.Scope, qids: Optional[List[str]] = None, owner: str = "", origin: str = "clarification") -> Dict[str, Any]:
    """Proceed without answers: each open question becomes a logged assumption."""
    with project_lock(s):
        qs = [q for q in store.list_client_questions(s) if q["status"] == "open"
              and (qids is None or q["id"] in qids) and (not owner or q.get("owner") == owner)]
        touched = set()
        for q in qs:
            req = store.get_requirement(s, q["requirement_id"])
            text = q.get("assumption_if_unknown") or f"{q['question']} - assumed standard approach, to be confirmed."
            fields = [f for f in (q["dimension"] or "").split(",") if f in PROFILE_FIELDS] if req["kind"] == "profile" else []
            if fields:
                for f in fields:
                    if set_profile_value(s, f, text, "assumption", text):
                        store.add_assumption(s, f"{PROFILE_FIELDS[f]['label']}: {text}", "clarification", req["id"], f)
                    else:
                        store.add_assumption(s, f"{PROFILE_FIELDS[f]['label']}: {text} (set the value on the Estimate tab)",
                                             "clarification", req["id"], f)
            else:
                store.add_assumption(s, f"{req['ref']} {text}", origin, req["id"], q["dimension"])
            store.update_client_question(s, q["id"], status="assumed", answered_at=store.now())
            store.add_turn(s, req["id"], "system", f"No answer yet; proceeding with assumption: {text}", {"dimension": q["dimension"]})
            touched.add(req["id"])
        for rid in touched:
            _rescore_local(s, store.get_requirement(s, rid))
        store.audit(s, "questions.assume", f"{len(qs)} question(s)")
        return {"assumed": len(qs), "readiness": readiness(s)}


# Objective of this AI call: Take a reply the architect pasted (an email, meeting notes, a filled questionnaire) and
# work out which part answers which open question, so the architect can confirm the matches instead of retyping every
# answer.
MATCH_SYSTEM = """You match answers in a reply (an email, meeting notes or a filled-in questionnaire) to a list of open
clarification questions for a delivery estimate. Only match an answer when the reply clearly addresses that question.
For every match copy the exact answering text verbatim from the reply as quote, and give a concise answer that keeps all
numbers, names and conditions. Never invent an answer; if a question is not addressed, leave it out. Also list any
statement in the reply that is new information not tied to a question."""


def match_answers(s: store.Scope, text: str, owner: str = "") -> Dict[str, Any]:
    """LLM maps a pasted reply onto open questions. Nothing is saved: the architect confirms first."""
    text = (text or "").strip()
    if len(text) < 5:
        raise ValueError("Paste the reply text first.")
    reqs = {r["id"]: r for r in store.list_requirements(s)}
    qs = [q for q in store.list_client_questions(s) if q["status"] == "open" and (not owner or q.get("owner") == owner)]
    if not qs:
        raise ValueError("There are no open questions to match.")
    listing = "\n".join(f"Q{i}: [{reqs.get(q['requirement_id'], {}).get('ref', '')} "
                        f"{reqs.get(q['requirement_id'], {}).get('title', '')}] {q['question']}" for i, q in enumerate(qs, 1))
    out = llm.call_json(MATCH_SYSTEM, f"""OPEN QUESTIONS:
{listing}

REPLY:
{llm.wrap('client_material', text[:60000])}

Return JSON:
{{"matches": [{{"q": "Q1", "answer": "...", "quote": "verbatim from the reply"}}],
  "unmatched_information": ["..."]}}""", max_tokens=4000, required=("matches",))
    corpus = " " + _norm(text) + " "
    proposals, seen = [], set()
    for m in _listed(out.get("matches")):
        if not isinstance(m, dict):
            continue
        try:
            idx = int(str(m.get("q", "")).lstrip("Qq")) - 1
        except ValueError:
            continue
        if not 0 <= idx < len(qs) or idx in seen or not str(m.get("answer", "")).strip():
            continue
        quote = str(m.get("quote", ""))
        seen.add(idx)
        q = qs[idx]
        proposals.append({"question_id": q["id"], "question": q["question"], "owner": q.get("owner"),
                          "ref": reqs.get(q["requirement_id"], {}).get("ref", ""),
                          "answer": str(m["answer"]).strip()[:4000], "quote": quote[:1000],
                          "verified": verify_quote(quote, corpus, strict=False)})
    return {"proposals": proposals, "unmatched_questions": len(qs) - len(proposals),
            "unmatched_information": [str(x)[:500] for x in (out.get("unmatched_information") or [])][:20]}


def apply_answers(s: store.Scope, items: List[Dict[str, str]], source: str) -> Dict[str, Any]:
    with project_lock(s):
        done, skipped = 0, []
        for it in items:
            try:
                answer_client_question(s, it["question_id"], it.get("answer", ""), source)
                done += 1
            except (store.NotFound, ValueError) as exc:
                skipped.append({"question_id": it.get("question_id"), "reason": str(exc)})
        store.audit(s, "questions.answer", f"{done} answer(s) via {source}")
        return {"applied": done, "skipped": skipped, "readiness": readiness(s)}


def parse_answer_sheet(path, s: store.Scope) -> List[Dict[str, str]]:
    """Read the exported open-questions workbook back: rows with an ID and a filled Answer column."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    open_ids = {q["id"] for q in store.list_client_questions(s) if q["status"] == "open"}
    items = []
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        header = None
        for row in rows:
            cells = [str(c).strip() if c is not None else "" for c in row]
            if header is None:
                low = [c.lower() for c in cells]
                if "id" in low and "answer" in low:
                    header = (low.index("id"), low.index("answer"))
                continue
            if len(cells) <= max(header):
                continue
            qid, ans = cells[header[0]], cells[header[1]]
            if qid in open_ids and ans:
                items.append({"question_id": qid, "answer": ans})
    wb.close()
    return items


# --------------------------------------------------------------------------- readiness and drivers
RESOLVED = ("clarified", "clarified_with_assumptions")


def readiness(s: store.Scope) -> Dict[str, Any]:
    model = model_store.get_model()
    reqs = store.list_requirements(s)
    real = [r for r in reqs if r["kind"] != "profile" and r["priority"] != "Won't"]
    blocking = [r for r in real if r["priority"] in ("Must", "Should") and r["status"] not in RESOLVED]
    untraced = [{"id": r["id"], "ref": r["ref"], "title": r["title"]} for r in real if r.get("source_verified") == 0]
    prof = profile_status(s)
    errors = validate_profile(model, profile_values(s))
    counts = defaultdict(int)
    for r in real:
        counts[r["status"]] += 1
    avg = round(sum(r["confidence"] for r in real) / len(real), 4) if real else 0.0
    weights = {"Must": 3.0, "Should": 2.0, "Could": 1.0}
    wsum = sum(weights.get(r["priority"], 1.0) for r in real)
    project_conf = round(sum(weights.get(r["priority"], 1.0) * r["confidence"] for r in real) / wsum, 4) if wsum else 0.0
    qs = store.list_client_questions(s)
    by_owner = {o: sum(1 for q in qs if q["status"] == "open" and q.get("owner") == o) for o in store.QUESTION_OWNERS}
    first_pass_done = bool(reqs) and not any(r["status"] in ("open", "deferred") for r in reqs)
    return {"total": len(real), "by_status": dict(counts), "avg_confidence": avg, "project_confidence": project_conf,
            "open_questions_by_owner": by_owner, "answered_questions": sum(1 for q in qs if q["status"] == "answered"),
            "first_pass_done": first_pass_done,
            "blocking": [{"id": r["id"], "ref": r["ref"], "title": r["title"], "status": r["status"]} for r in blocking],
            "profile": prof, "profile_errors": errors, "untraced_requirements": untraced,
            "open_client_questions": sum(by_owner.values()),
            "ready": bool(real) and not blocking and not untraced and not errors and not prof["unconfirmed"] and not prof["missing"],
            "threshold": model["config"]["confidence_threshold"]}


def suggested_drivers(s: store.Scope) -> Dict[str, Any]:
    """Count distinct systems/data sources/personas/channels the clarified requirements mention."""
    sets = defaultdict(set)
    use_cases = 0
    for r in store.list_requirements(s):
        if r["kind"] == "profile" or r["priority"] == "Won't":
            continue
        if r["category"] in ("Functional", "AI / Model", "Reporting & UI"):
            use_cases += 1
        items = ((r["rubric"] or {}).get("_understanding") or {}).get("scope_items") or {}
        for key in ("integrations", "data_sources", "personas", "channels"):
            for name in items.get(key, []) or []:
                if isinstance(name, str) and name.strip():
                    sets[key].add(name.strip().lower())
    # the lists named from the whole material (kind of solution) are steadier than what single requirements mention
    lists = ((((store.get_project(s)["profile"] or {}).get("_scope") or {}).get("value") or {}).get("lists")) or {}
    pick = lambda key: list(lists.get(key) or []) or sorted(sets[key])   # noqa: E731
    return {"usecases_functional_requirements": use_cases, "usecases": list(lists.get("use_cases") or []),
            "integrations": pick("integrations"), "datasources": pick("data_sources"),
            "personas": pick("personas"), "channels": pick("channels")}


# --------------------------------------------------------------------------- tailoring
# Objective of this AI call: Propose tasks this particular solution needs beyond the standard library, and standard
# tasks it does not need, each with a reason tied to a requirement. These are proposals only: nothing changes the
# estimate until the architect accepts it.
TAILOR_SYSTEM = """You are a principal solution architect tailoring a standard effort task library to one specific solution.
Propose (a) solution-specific tasks the library does not cover and (b) library tasks that do not apply. Base days must be
for a PRODUCTION GRADE build of a medium-complexity solution - the engine scales them by tier, drivers and complexity,
so do not pre-scale. Be conservative: add only work that is clearly implied by the clarified requirements, and do not
duplicate library tasks. Reference the requirement refs that justify each change.
Assign every proposed task's primary_role and support_roles ONLY from the included ROLES provided. Do not propose tasks
for excluded roles, and do not rely on excluded roles to deliver any task."""


def propose_tailoring(s: store.Scope) -> Dict[str, Any]:
    model = model_store.get_model()
    reqs = [r for r in store.list_requirements(s) if r["kind"] != "profile" and r["priority"] != "Won't"]
    if not reqs:
        raise ValueError("Analyse requirements first.")
    prof = store.get_project(s)["profile"] or {}
    all_roles = _effective_roles(s, model)
    excluded_roles = {r for r in ((prof.get("_excluded_roles") or {}).get("value") or []) if r in all_roles}
    included_roles = {k: v for k, v in all_roles.items() if k not in excluded_roles}
    if not included_roles:
        raise ValueError("At least one role must remain included before tailoring tasks.")
    excluded_phases = {ph for ph in ((prof.get("_excluded_phases") or {}).get("value") or []) if ph in model["phases"]}
    included_phases = {k: v for k, v in model["phases"].items() if k not in excluded_phases}
    if not included_phases:
        raise ValueError("At least one phase must remain included before tailoring tasks.")
    domain = profile_values(s).get("domain") or "AI / GenAI"
    from .engine import task_applies
    lib = [f"{t['task_id']} {t['phase']} {t['primary_role']} {t['base_days']}d {t['task']}" for t in model["tasks"]
           if task_applies(t["applies_to"], domain) and t["primary_role"] in included_roles and t["phase"] in included_phases]
    req_txt = "\n".join(f"{r['ref']} [{r['category']}/{r['priority']}] {r['title']}: {r['description'][:400]} | understanding: "
                        f"{((r['rubric'] or {}).get('_understanding') or {}).get('text', '')[:300]}" for r in reqs)
    excl_line = (f"\nEXCLUDED ROLES (DO NOT USE — tasks for these roles are excluded from the estimate): "
                 f"{json.dumps({k: all_roles[k]['title'] for k in sorted(excluded_roles)})}"
                 if excluded_roles else "")
    ph_excl_line = (f"\nEXCLUDED PHASES (DO NOT USE — propose tasks ONLY in included PHASES): "
                    f"{json.dumps({k: model['phases'][k]['name'] for k in sorted(excluded_phases)})}"
                    if excluded_phases else "")
    out = llm.call_json(TAILOR_SYSTEM, f"""PHASES (included in this estimate — use ONLY these): {json.dumps({k: v['name'] for k, v in included_phases.items()})}{ph_excl_line}
ROLES (included in this estimate — use ONLY these): {json.dumps({k: v['title'] for k, v in included_roles.items()})}{excl_line}
SCALE DRIVERS: {json.dumps(list(model['scale_drivers']))}
TASK LIBRARY:
{chr(10).join(lib)}

CLARIFIED REQUIREMENTS:
{llm.wrap('client_material', req_txt)}

Return JSON:
{{"add": [{{"phase": "P..", "task": "...", "primary_role": "...", "support_roles": ["..."], "base_days": 0.0,
           "scale_driver": "NONE|...", "uplift": "NONE|SEC|COMP", "rationale": "...", "requirement_refs": ["REQ-..."]}}],
  "remove": [{{"task_id": "T...", "reason": "...", "requirement_refs": []}}]}}""", max_tokens=5000)
    ids = {t["task_id"] for t in model["tasks"]}
    add, remove = [], []
    for i, t in enumerate(_listed(out.get("add")), 1):
        if not isinstance(t, dict):
            continue
        try:
            bd = float(t.get("base_days", 0))
        except (TypeError, ValueError):
            continue
        if t.get("phase") in included_phases and t.get("primary_role") in included_roles and 0.25 <= bd <= 40 and t.get("task"):
            add.append({"task_id": f"X{i:03d}", "phase": t["phase"], "task": str(t["task"])[:200],
                        "primary_role": t["primary_role"],
                        "support_roles": [r for r in _listed(t.get("support_roles")) if r in included_roles],
                        "base_days": bd, "scale_driver": t.get("scale_driver") if t.get("scale_driver") in model["scale_drivers"] else "NONE",
                        "uplift": t.get("uplift") if t.get("uplift") in ("SEC", "COMP") else "NONE",
                        "rationale": str(t.get("rationale", ""))[:400], "requirement_refs": _listed(t.get("requirement_refs")),
                        "accepted": False})
    for t in _listed(out.get("remove")):
        if isinstance(t, dict) and t.get("task_id") in ids:
            remove.append({"task_id": t["task_id"], "reason": str(t.get("reason", ""))[:400], "accepted": False})
    tailoring = {"add": add, "remove": remove, "generated_at": store.now()}
    store.update_project(s, tailoring_json=tailoring)
    store.audit(s, "tailoring.propose", f"+{len(add)} / -{len(remove)}")
    return tailoring
