"""Put the benchmark projects into the application as client workspaces, each taken through the whole journey.

    python scripts/load_showcase_projects.py            add the ones that are not there yet
    python scripts/load_showcase_projects.py --replace  rebuild them

For each of the six sample projects it does what an architect would do in the application: analyse the brief,
send every question to its owner, make a draft estimate, load the answers, accept the suggested task changes,
make the final estimate and have it approved. Open the clients in the sidebar afterwards to see the result.

The AI answers come from the reference analyst (the answer key of each sample project), not from a live model:
this is the outcome the application is designed to reach, reproducible and free of charge. The projects belong
to the `admin` account.
"""
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ["ESTIMATOR_OPEN_SIGNIN"] = "1"   # this process only: the script acts as existing accounts on this machine

from estimator import llm, store  # noqa: E402
from estimator.harness import analysts as A, cases as C, runner, sample  # noqa: E402

OWNER = "admin"


class Showcase(runner.Run):
    def __init__(self, api, case, owner_role):
        self.api, self.case, self.analyst_name, self.live = api, case, "reference", False
        self.h = self._login(OWNER, owner_role)
        cid = api.post("/api/clients", json={"name": case["client"], "industry": case["industry"]}, headers=self.h).json()["id"]
        pid = api.post(f"/api/clients/{cid}/projects", json={"name": case["project"]}, headers=self.h).json()["id"]
        self.cid, self.pid, self.b = cid, pid, f"/api/clients/{cid}/projects/{pid}"
        self.asked, self.problems, self.map = [], [], {}
        self.analyst = A.Analyst(case, "")
        llm.call_json = self.analyst
        llm.is_configured = lambda: True


def main() -> int:
    replace = "--replace" in sys.argv
    store.init()
    users = {u["username"]: u for u in store.list_users()}
    if OWNER not in users:
        print(f"There is no '{OWNER}' account yet. Create it on the sign-in page first.")
        return 1
    api = runner.API()
    owner_h = {"Authorization": "Bearer " + store.login(OWNER, users[OWNER]["role"])["token"]}
    existing = {c["name"]: c["id"] for c in api.get("/api/clients", headers=owner_h).json()}
    rows = []
    for case in [sample.SAMPLE] + C.CASES:
        if case["client"] in existing:
            if not replace:
                print(f"  {case['client']}: already there, left as it is")
                continue
            for p in api.get(f"/api/clients/{existing[case['client']]}/projects", headers=owner_h).json():
                api.request("DELETE", f"/api/clients/{existing[case['client']]}/projects/{p['id']}", headers=owner_h)
            with store.db() as c:
                c.execute("DELETE FROM client_members WHERE client_id=?", (existing[case["client"]],))
                c.execute("DELETE FROM clients WHERE id=?", (existing[case["client"]],))
        run = Showcase(api, case, users[OWNER]["role"])
        if not run.analyse():
            print(f"  {case['client']}: analysis failed: {run.problems}")
            continue
        run.drive("park")                                    # every question goes to its owner
        first = run.state()
        run.bring_answers("typed", "parameters")             # our own team supplies the missing delivery parameters
        draft = run.estimate()                               # version 1: a draft while client questions are open
        run.bring_answers(case["second_pass"], "requirements")
        t = api.post(run.b + "/tailoring", headers=run.h)
        tj = t.json() if t.status_code == 200 else {}
        api.put(run.b + "/tailoring/accept", headers=run.h,
                json={"add": [x["task_id"] for x in tj.get("add", [])], "remove": [x["task_id"] for x in tj.get("remove", [])]})
        final = run.estimate()                               # version 2: final
        st = run.state()
        status = "no final estimate"
        if final:
            r = api.post(run.b + f"/estimates/{final['id']}/final", headers=run.h)
            status = "final" if r.status_code == 200 else f"not final ({r.status_code})"
        res = (final or draft or {}).get("result") or {}
        ai = res.get("ai_workstream") or {}
        rows.append((case["client"], case["project"], case["profile"]["tier"], sum(1 for r in st["requirements"] if r["kind"] != "profile"),
                     len(first["client_questions"]), (draft or {}).get("result", {}).get("summary", {}).get("total"),
                     res.get("summary", {}).get("total"), res.get("schedule", {}).get("resolved_weeks"), ai.get("effort_days"), status,
                     "; ".join(run.problems + api.errors)))
        api.errors.clear()
    if rows:
        print(f"\n{'Client':22} {'Project':40} {'Tier':17} Reqs Qs  Draft PD  Final PD  Weeks  AI PD  Status")
        for r in rows:
            print(f"{r[0]:22} {r[1]:40} {r[2]:17} {r[3]:>4} {r[4]:>2}  {r[5]!s:>8}  {r[6]!s:>8}  {r[7]!s:>5}  {r[8]!s:>5}  {r[9]}" + (f"   PROBLEMS: {r[10]}" if r[10] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
