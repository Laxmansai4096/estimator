"""Fit the estimate to the kind of solution.

The task library was written for a retrieval-based GenAI programme. Applied whole, it charges every project for retrieval,
fine-tuning or a user interface whether it has one or not, and it has no tasks for a prediction model, a vision model, a
voice channel or an acting agent. This module works out which building blocks ("capabilities") a project needs and turns
that into two lists for the engine: library tasks to leave out, and extension tasks to add.

* One AI call reads the requirements and names the capabilities, the use cases and the systems, each with a quote.
  Quotes are checked against the client's text like everywhere else.
* A capability is left out only when the AI does not ask for it AND none of its words appear in the material, so a
  missed capability errs towards keeping the work in.
* The architect can switch any capability on or off, and can switch the whole fitting off.
* The arithmetic stays in engine.py: this module only chooses tasks.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from . import llm, store

# key -> label shown to the architect, words that reveal it in the material, the library tasks that exist only for it,
# and extension tasks for capabilities the library does not cover. Extension base days are starting values to calibrate.
CAPABILITIES: Dict[str, Dict[str, Any]] = {
    "retrieval": {
        "label": "Search over documents or a knowledge base (retrieval, RAG)",
        "words": r"\brag\b|retriev|knowledge base|knowledge-base|vector|semantic search|search index|embedding|\bcite|citation|"
                 r"answers? (questions|queries)|question answering|q&a|chatbot|assistant|grounded",
        "tasks": ["T028", "T033", "T035", "T037", "T038", "T039", "T040", "T041", "T046", "T075"],
    },
    "documents": {
        "label": "Reading documents (parsing, OCR, extraction)",
        "words": r"\bocr\b|scanned|\bpdfs?\b|\bpars(e|ing)|\bextract|document|contract|invoice|\bforms?\b|clause|handwrit",
        "tasks": ["T032", "T034"],
    },
    "llm": {
        "label": "A large language model (prompts, generation, summaries, chat)",
        "words": r"\bllm\b|\bgpt\b|gemini|claude|generative|genai|gen ai|prompt|summar|draft|generate|chatbot|assistant|"
                 r"conversation|natural language|copilot|\bagent",
        "tasks": ["T043", "T044", "T045", "T047", "T048", "T061", "T065", "T067", "T078", "T092"],
    },
    "fine_tuning": {
        "label": "Fine-tuning a language model on the client's data",
        "words": r"fine-tun|fine tun|finetun|\blora\b|(train|adapt)(ed|ing)? (a |the |our |an )?(custom )?(language|llm|foundation) model",
        "tasks": ["T049", "T050", "T051"],
    },
    "conversation": {
        "label": "A conversation with users (chat or voice dialogue)",
        "words": r"chat|conversation|dialogue|assistant|copilot|\bbot\b|voice|ask (a )?questions?",
        "tasks": ["T010"],
    },
    "user_interface": {
        "label": "A screen or channel built for end users",
        "words": r"\bui\b|user interface|screen|dashboard|portal|web app|mobile|front-end|frontend|teams|slack|whatsapp|"
                 r"channel|widget|workbench|chat",
        "tasks": ["T053", "T058"],
    },
    "integration": {
        "label": "Connections to other systems",
        "words": r"integrat|\bapi\b|connect|interface with|sharepoint|salesforce|\bsap\b|servicenow|\bcrm\b|\berp\b|"
                 r"single sign-on|\bsso\b|active directory|entra|webhook|core banking|\bfhir\b|\bhris\b",
        "tasks": ["T020", "T054"],
    },
    "multi_language": {
        "label": "More than one language",
        "words": r"multi-?lingual|multiple languages|languages|translation|translate|localis|localiz|hindi|arabic|spanish|french|german",
        "tasks": ["T057"],
    },
    "predictive_ml": {
        "label": "A prediction model trained on business data (forecast, scoring, recommendation)",
        "words": r"forecast|predict|propensity|churn|scoring model|risk score|regression|classifier|recommendation engine|"
                 r"recommender|anomaly detection|fraud detection|time series|machine learning model|\bml model",
        "tasks": [],
        "add": [
            ("X-ML1", "P03", "Feature engineering and training dataset build", "DE", ["AIE"], 8, "DATASOURCES"),
            ("X-ML2", "P08", "Model training, algorithm comparison and hyper-parameter tuning", "AIE", ["DE"], 10, "USECASES"),
            ("X-ML3", "P11", "Model validation: hold-out testing, cross-validation and error analysis", "AIE", ["BA"], 6, "USECASES"),
            ("X-ML4", "P10", "Model serving: batch scoring or real-time inference endpoint", "MLO", ["SWE"], 6, "USECASES"),
            ("X-ML5", "P13", "Retraining pipeline and model promotion through the registry", "MLO", ["AIE"], 5, "NONE"),
        ],
    },
    "computer_vision": {
        "label": "Understanding images or video (computer vision)",
        "words": r"computer vision|image (classif|recogn|analys|analyz|detect|segment)|object detection|video analy|camera|cctv|"
                 r"defect detection|visual inspection|photo(s|graph)? of",
        "tasks": [],
        "add": [
            ("X-CV1", "P03", "Image and video collection, labelling guidelines and annotation", "DE", ["BA"], 10, "USECASES"),
            ("X-CV2", "P08", "Vision model training or adaptation, with augmentation", "AIE", ["DE"], 10, "USECASES"),
            ("X-CV3", "P10", "Inference optimisation and deployment (GPU or edge device)", "MLO", ["SRE"], 6, "NONE"),
            ("X-CV4", "P11", "Vision accuracy evaluation per class and failure analysis", "AIE", ["QA"], 5, "USECASES"),
        ],
    },
    "speech": {
        "label": "Speech (voice in or out, telephony)",
        "words": r"speech|voice (bot|assistant|channel|call)|\bivr\b|telephony|call cent(er|re)|speech-to-text|text-to-speech|"
                 r"\basr\b|\btts\b|transcri|audio",
        "tasks": [],
        "add": [
            ("X-SP1", "P08", "Speech-to-text and text-to-speech set-up, vocabulary and accent tuning", "AIE", ["DE"], 6, "LANGUAGES"),
            ("X-SP2", "P10", "Telephony or voice channel integration and call flow", "SWE", ["SA"], 8, "CHANNELS"),
            ("X-SP3", "P11", "Voice quality evaluation (word error rate, latency, interruptions)", "QA", ["AIE"], 4, "NONE"),
        ],
    },
    "agents": {
        "label": "An AI agent that takes actions in other systems",
        "words": r"\bagent(s|ic)?\b|autonomous|takes? actions?|tool use|tool calling|function calling|orchestrat|"
                 r"automat(e|es|ically) (the |a )?(creat|updat|submit|book|rais|fil|send|approv|rout)",
        "tasks": [],
        "add": [
            ("X-AG1", "P08", "Tool and action catalogue design, with permissions and confirmations", "AIE", ["SA", "SEC"], 5, "INTEGRATIONS"),
            ("X-AG2", "P11", "Agent task-completion evaluation and failure-mode testing", "AIE", ["QA"], 5, "USECASES"),
            ("X-AG3", "P12", "Human approval points and action audit trail", "RAI", ["SWE"], 4, "NONE"),
        ],
    },
}

# corpus curation serves both retrieval and document reading: it is left out only when the project has neither
SHARED_TASKS = {"T016": ("retrieval", "documents")}

SOLUTION_TYPES = [
    "Knowledge assistant or chatbot over documents (RAG)",
    "Document intelligence (classification and extraction)",
    "AI agent or workflow automation",
    "Content generation or summarisation",
    "Prediction model (forecast, scoring, recommendation)",
    "Computer vision",
    "Speech or voice assistant",
    "Data and analytics platform",
    "Software application without AI",
    "Mixed AI solution",
]
GENAI = ("retrieval", "documents", "llm", "fine_tuning", "conversation", "agents", "speech")
COUNT_FIELDS = {"use_cases": "usecases", "integrations": "integrations", "data_sources": "datasources", "personas": "personas",
                "channels": "channels", "languages": "languages"}

# Objective of this AI call: Decide what kind of solution this is and which building blocks it needs, so the standard
# task list can be fitted to it (tasks left out or added), and name the things the estimate scales by: use cases,
# integrations, data sources, personas, channels and languages.
SCOPE_SYSTEM = """You are a principal solution architect sizing a project before it is estimated.
Read the requirements and the client's material and state, only from what they say:
1. solution_type: the one entry of SOLUTION TYPES that fits best.
2. capabilities: for EVERY key in CAPABILITIES, whether this project needs it (true or false). When true, give a quote: one
   short contiguous span copied character for character from the client's material that shows it. Say true only for what the
   material asks for. Do not add a capability because it is commonly used or would be nice to have.
   What each one means:
   - retrieval: the solution must SEARCH a body of documents or a knowledge base to answer or to ground its output.
   - documents: it must read files (PDFs, scans, contracts, invoices, forms) to classify them or pull content out of them.
   - llm: a large language model writes, summarises, converses or reasons.
   - conversation: users talk with it in a chat or voice dialogue.
   - user_interface: a screen, app or dashboard is built for people to use.
   - integration: it connects to at least one named other system.
   - multi_language: it must work in two or more human languages.
   - agents: the AI itself decides and carries out actions in other systems (posting, booking, updating records). A chatbot
     that only hands over to a person or raises a ticket when asked is integration, not agents.
   Keep these apart: predictive_ml is a model trained on tabular or time-series business data; a model that reads images is
   computer_vision ONLY and a speech model is speech ONLY, not predictive_ml as well. fine_tuning means adapting a language
   model; training a vision or prediction model is not fine_tuning.
3. The distinct things the estimate scales by, each as a list of {"name", "quote"}:
   - use_cases: the separate business outcomes the solution delivers, each one a piece of work that could be built and
     accepted on its own. A use case is NOT a requirement and NOT a step. Count this way:
       * Steps of one flow are ONE use case: read an invoice, match it, post it and raise exceptions is one use case.
       * Things that only support a use case are NOT use cases: sign-in, approvals, review and correction screens,
         notifications, audit trails, storage, exports, reports and dashboards about the solution itself, administration
         of reference data, accuracy targets, hosting.
       * Add a second use case only for a different outcome for a different purpose (for example "answer policy
         questions" and "draft the follow-up letter").
     Most projects have between 1 and 3. Name each in a few words.
   - integrations: ONLY distinct source-to-target integration interfaces or connection contracts (e.g. "Siebel to MECOMS").
     Do NOT count technologies or platforms (e.g. BizTalk, Logic Apps, Service Bus, API Management, Azure Functions) as separate integrations.
   - data_sources: ONLY distinct logical source systems or datasets.
     Do NOT count technical artifacts (schemas, maps, orchestrations, adapters, sample code, configs) as data sources.
   - personas: distinct groups of people who use it.
   - channels: ONLY distinct end-user interaction surfaces (a web app, Teams, mobile app, phone line).
     Do NOT count protocols or integration mechanisms (HTTP, SFTP, APIs, queues, messaging, files) as end-user channels.
   - languages: human languages it must work in.
   List only what the material names. An empty list is a correct answer. Never invent a name.
   Do NOT treat "automation", "workflow", "document", "agent", or "forecasting" alone as requiring AI/GenAI or RAG."""


def _corpus(s: store.Scope) -> str:
    p = store.get_project(s)
    docs = "\n".join(d["text"] for d in store.list_documents(s))
    return (p.get("intake_text") or "") + "\n" + docs


def _by_words(text: str) -> Dict[str, bool]:
    low = text.lower()
    return {k: bool(re.search(c["words"], low)) for k, c in CAPABILITIES.items()}


def detect(s: store.Scope, verify) -> Dict[str, Any]:
    """Work out the kind of solution. `verify(quote, corpus)` is the application's quote checker.
    Works without an AI provider too: the words in the material then decide on their own."""
    from .requirements_engine import _norm   # local import: requirements_engine imports this module
    text = _corpus(s)
    corpus = " " + _norm(text) + " "
    reqs = [r for r in store.list_requirements(s) if r["kind"] != "profile" and r["priority"] != "Won't"]
    words = _by_words(text + "\n" + "\n".join(f"{r['title']} {r['description']}" for r in reqs))
    out: Dict[str, Any] = {}
    by = "words"
    try:
        # the client's own text is the input, so the same material gives the same answer on every run; our requirement
        # summaries (which differ a little from one analysis to the next) are used only when there is no text to read
        listing = "" if text.strip() else "REQUIREMENTS:\n" + "\n".join(
            f"- {r['ref']} [{r['category']}] {r['title']}: {r['description']}" for r in reqs) + "\n\n"
        out = llm.call_json(SCOPE_SYSTEM, f"""SOLUTION TYPES: {SOLUTION_TYPES}
CAPABILITIES: { {k: c['label'] for k, c in CAPABILITIES.items()} }

{listing}CLIENT MATERIAL (quote from here, exactly):
{llm.wrap('client_material', text[:60000])}

Return JSON:
{{"solution_type": "...", "capabilities": {{"<key>": {{"needed": true, "quote": "..."}}}},
  "use_cases": [{{"name": "...", "quote": "..."}}], "integrations": [], "data_sources": [], "personas": [], "channels": [], "languages": []}}""",
                            max_tokens=3000, required=("capabilities",))
        by = "ai"
    except Exception:  # noqa: BLE001 - no provider, a sample-only simulator, a bad reply: the words in the material still decide
        out = {}
    said = out.get("capabilities") if isinstance(out.get("capabilities"), dict) else {}
    caps = {}
    for key, spec in CAPABILITIES.items():
        item = said.get(key) if isinstance(said.get(key), dict) else {}
        quote = str(item.get("quote") or "")[:400]
        ai_yes = bool(item.get("needed")) and verify(quote, corpus)
        if by == "ai":
            # the AI decides. Where it says yes but its quote cannot be found in the material, the material's own words decide
            # for library work; work the library does not hold is added only on a verified quote.
            needed = ai_yes or (bool(item.get("needed")) and not spec.get("add") and words[key])
        else:
            needed = words[key]   # no AI: the words in the material decide on their own
        caps[key] = {"needed": needed, "by": "ai" if ai_yes else ("words" if needed else by), "quote": quote if ai_yes else ""}
    lists = {}
    for key in COUNT_FIELDS:
        seen, names = set(), []
        for item in out.get(key) if isinstance(out.get(key), list) else []:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            name = str(item["name"]).strip()[:80]
            if name.lower() in seen or not verify(str(item.get("quote") or ""), corpus):
                continue
            seen.add(name.lower())
            names.append(name)
        lists[key] = names[:30]
    stype = out.get("solution_type") if out.get("solution_type") in SOLUTION_TYPES else _type_from(caps)
    return {"solution_type": stype, "capabilities": caps, "lists": lists, "by": by}


def _type_from(caps: Dict[str, Any]) -> str:
    on = {k for k, v in caps.items() if v["needed"]}
    for key, label in (("computer_vision", SOLUTION_TYPES[5]), ("speech", SOLUTION_TYPES[6]), ("predictive_ml", SOLUTION_TYPES[4]),
                       ("agents", SOLUTION_TYPES[2]), ("retrieval", SOLUTION_TYPES[0]), ("documents", SOLUTION_TYPES[1]),
                       ("llm", SOLUTION_TYPES[3])):
        if key in on:
            return label
    return SOLUTION_TYPES[8]


def plan(model: Dict[str, Any], scope: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The scope as task changes for the engine: library tasks to leave out, extension tasks to add."""
    empty = {"remove": [], "add": [], "left_out": 0, "added": 0}
    if not scope or not scope.get("enabled", True):
        return empty
    caps = scope.get("capabilities") or {}
    need = {k: bool((caps.get(k) or {}).get("needed", True)) for k in CAPABILITIES}
    library = {t["task_id"] for t in model["tasks"]}
    remove, add = [], []
    for key, spec in CAPABILITIES.items():
        if need[key]:
            for tid, phase, task, role, support, days, driver in spec.get("add", []):
                if phase in model["phases"] and role in model["roles"]:
                    add.append({"task_id": tid, "phase": phase, "task": task, "primary_role": role,
                                "support_roles": [r for r in support if r in model["roles"]], "base_days": days, "scale_driver": driver,
                                "uplift": "NONE", "source": "Added for this kind of solution",
                                "rationale": f"Needed for: {spec['label']}"})
        else:
            remove += [{"task_id": tid, "reason": f"Not needed: this solution has no {_plain(spec['label'])}"}
                       for tid in spec["tasks"] if tid in library]
    for tid, keys in SHARED_TASKS.items():
        if tid in library and not any(need[k] for k in keys):
            remove.append({"task_id": tid, "reason": "Not needed: this solution has no document search or document reading"})
    return {"remove": remove, "add": add, "left_out": len(remove), "added": len(add)}


def _plain(label: str) -> str:
    text = label.split(" (")[0]
    return text[0].lower() + text[1:]


def suggested_domain(scope: Dict[str, Any]) -> str:
    """The engine's solution domain that matches the capabilities."""
    on = {k for k, v in (scope.get("capabilities") or {}).items() if v.get("needed")}
    ai = on & (set(GENAI) | {"predictive_ml", "computer_vision"})
    return "AI / GenAI" if ai else "Generic Software"


def public(scope: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The scope in the shape the screen shows."""
    if not scope:
        return None
    caps = scope.get("capabilities") or {}
    return {"enabled": scope.get("enabled", True), "solution_type": scope.get("solution_type"), "by": scope.get("by"),
            "capabilities": [{"key": k, "label": c["label"], "needed": bool((caps.get(k) or {}).get("needed", True)),
                              "by": (caps.get(k) or {}).get("by", ""), "quote": (caps.get(k) or {}).get("quote", ""),
                              "adds_tasks": bool(c.get("add"))} for k, c in CAPABILITIES.items()],
            "lists": scope.get("lists") or {}}
