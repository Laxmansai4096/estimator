"""Write notes/AI_Prompts.md: every prompt the application sends to the AI model, copied from the code in use.

    python scripts/build_prompt_notes.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from estimator import llm, scoping, solution  # noqa: E402
from estimator import requirements_engine as rq  # noqa: E402

OBJECTIVES = {'ANALYZE_SYSTEM': "Turn the client's raw material into a clean list of requirements a team can estimate: one per capability, each traced to the client's own sentence, with stated assumptions, out-of-scope items and any delivery parameters the material gives. It must not invent anything.", 'SCOPE_SYSTEM': 'Decide what kind of solution this is and which building blocks it needs, so the standard task list can be fitted to it (tasks left out or added), and name the things the estimate scales by: use cases, integrations, data sources, personas, channels and languages.', 'ASSESS_SYSTEM': 'Judge how well one requirement is understood (scope, inputs, logic, outcome, non-functional needs), with evidence for each point, and ask the single most useful question about what is still unclear, with an assumption to use if nobody answers.', 'PROFILE_SYSTEM': 'Fill the delivery parameters the calculation needs (tier, duration, complexity, compliance, security, counts) from what the material or the answers state, and ask for the ones still missing. It must not count or judge for itself.', 'MATCH_SYSTEM': 'Take a reply the architect pasted (an email, meeting notes, a filled questionnaire) and work out which part answers which open question, so the architect can confirm the matches instead of retyping every answer.', 'TAILOR_SYSTEM': 'Propose tasks this particular solution needs beyond the standard library, and standard tasks it does not need, each with a reason tied to a requirement. These are proposals only: nothing changes the estimate until the architect accepts it.', 'SOLUTION_SYSTEM': 'Write the solution outline and the technical design of each component from the clarified requirements, answers and assumptions, so the estimate comes with a description of what will be built.', 'BOM_SYSTEM': 'List what has to be procured or provisioned for the solution (services, licences, environments) and say which sizing metric sets each quantity. The AI gives no quantities: the application fills them from its own sizing arithmetic.'}

CALLS = [
    ("1. Read the requirements", "requirements_engine.py", "ANALYZE_SYSTEM", rq.ANALYZE_SYSTEM,
     "Step 1, when the architect clicks Analyse. Once per part of the material (long material is split into parts).",
     "Requirements with a quote each, stated assumptions, out-of-scope items, and delivery parameters the material states.",
     "8,000"),
    ("2. Work out the kind of solution", "scoping.py", "SCOPE_SYSTEM", scoping.SCOPE_SYSTEM,
     "Straight after the requirements are read, and again when the architect clicks to detect it again.",
     "The kind of solution, which building blocks it needs (each with a quote), and the named use cases, integrations, "
     "data sources, personas, channels and languages.", "3,000"),
    ("3. Check one requirement and ask the next question", "requirements_engine.py", "ASSESS_SYSTEM", rq.ASSESS_SYSTEM,
     "Step 2, once per requirement in the automatic first pass, and again each time an answer is saved.",
     "A score and evidence for each aspect of the requirement, what the AI understood, and at most one next question "
     "with options, a reason and an assumption to use if unanswered.", "see code"),
    ("4. Collect the delivery parameters", "requirements_engine.py", "PROFILE_SYSTEM", rq.PROFILE_SYSTEM,
     "Step 2, for the 'Delivery & sizing parameters' item, until every parameter is set or parked as a question.",
     "Parameter values with the sentence that states each, and the next question about missing parameters.", "2,000"),
    ("5. Match a pasted reply to the open questions", "requirements_engine.py", "MATCH_SYSTEM", rq.MATCH_SYSTEM,
     "Step 2, when the architect uses 'Paste a reply' with an email, meeting notes or a filled questionnaire.",
     "For each open question, the part of the reply that answers it. The architect confirms before anything is saved.", "see code"),
    ("6. Propose optional tasks for this solution", "requirements_engine.py", "TAILOR_SYSTEM", rq.TAILOR_SYSTEM,
     "Step 3, Parameters & tasks, when the architect asks for task proposals.",
     "Tasks to add or leave out, each with a reason and the requirement it comes from. Nothing applies until the architect accepts it.",
     "see code"),
    ("7. Write the solution outline and technical design", "solution.py", "SOLUTION_SYSTEM", solution.SOLUTION_SYSTEM,
     "Step 3, Solution & design, when the architect clicks 'Write solution and design'. Refused while a Blocker question is open.",
     "The solution sections and the technical design of each component.", "see code"),
    ("8. List the bill of materials", "solution.py", "BOM_SYSTEM", solution.BOM_SYSTEM,
     "Immediately after call 7, in the same click.",
     "Lines to procure or provision. Quantities are NOT taken from the AI: each line names a sizing metric and the "
     "application fills the quantity from its own sizing arithmetic.", "see code"),
]


def template(filename: str, const: str) -> str:
    """The text sent after the system prompt, as written in the code. {...} marks what the application fills in."""
    src = (ROOT / "estimator" / filename).read_text(encoding="utf-8")
    m = re.search(r"call_json\(" + const + r",\s*f\"\"\"(.*?)\"\"\"", src, re.S)
    return m.group(1).replace("{{", "{").replace("}}", "}") if m else "(not found)"


def block(text: str) -> list:
    return ["````text", text.strip("\n"), "````", ""]


def main():
    L = ["# AI prompts used by the estimator", "",
         "Every prompt the application sends to the AI model, copied from the code in use by `scripts/build_prompt_notes.py`. "
         "Run that script again after changing a prompt.", "",
         "## How every call is made", "",
         "- All calls go through one function, `llm.call_json` in `estimator/llm.py`.",
         "- Temperature is 0, and the model is asked for one JSON object.",
         "- If the reply is not valid JSON or lacks a required key, the call is repeated once with the reason added. A second failure is reported to the user.",
         "- The client's text is wrapped in `<client_material>` tags and the architect's answers in `<architect_answer>` tags.",
         "- The AI does not calculate effort, dates, team size, sizing or quantities. Those are arithmetic in `engine.py` and `sizing.py`.",
         "- Quotes the AI returns are checked word for word against the client's material before they are used.", "",
         "The following text is added to the end of every system prompt:", ""]
    L += block(llm.GUARD + "\nReturn ONLY one valid JSON object. No markdown, no commentary.")
    L += ["## The calls in order", "", "| Call | When | Prompt in the code |", "|---|---|---|"]
    L += [f"| {title} | {when} | `{const}` in `estimator/{fname}` |" for title, fname, const, _, when, _, _ in CALLS]
    L += ["| 9. Provider check | AI provider page, 'Save and test connection' | in `estimator/api.py` |", ""]
    for title, fname, const, system, when, returns, tokens in CALLS:
        L += [f"## {title}", "", f"**Objective:** {OBJECTIVES[const]}", "", f"- **When:** {when}", f"- **Returns:** {returns}",
              f"- **Where:** `{const}` in `estimator/{fname}`", "", "**System prompt**", ""]
        L += block(system)
        L += ["**Message sent with it** (`{...}` is filled in by the application)", ""] + block(template(fname, const))
        if const == "ASSESS_SYSTEM":
            L += ["In the automatic first pass, when a second question on the same requirement is allowed, this is added to the end of that message:", ""] + block(rq.MORE_QUESTIONS)
    L += ["## 9. Provider check", "", "**Objective:** Prove that the chosen model can return a correct structured reply, which is what "
          "every other call depends on. A model that connects but cannot do this would fail at the first analysis.", "", "- **When:** AI provider page, 'Save and test connection', after the connection itself answered.",
          "- **Returns:** a fixed small JSON object. A wrong or malformed reply means the model cannot be used for analysis.", "",
          "**System prompt**", ""] + block("You are a connection check.")
    L += ["**Message sent with it**", ""] + block('Return the JSON object {"ready": true, "sum": <the sum of 17 and 25>}.')
    L += ["The connection test before it sends one line to the provider: `Respond with 'AI_ONLINE' to verify live connection.`", ""]
    out = ROOT / "notes" / "AI_Prompts.md"
    out.write_text("\n".join(L), encoding="utf-8")
    print("wrote", out, len(L), "lines")


if __name__ == "__main__":
    main()
