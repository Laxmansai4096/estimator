# AI Delivery Estimator

Takes a client's requirements and gives an effort estimate, the questions the requirements leave open, and the assumptions made meanwhile. Answer a question or correct an assumption and the estimate is recalculated. Every version is saved as an Excel workbook and a PDF report in the project's output folder. The calculation matches the reference workbook.

## Run

```
pip install -r requirements.txt
python run_estimator.py        # the application: http://127.0.0.1:8100
python run_harness.py          # evaluation against benchmark projects (about 3 minutes)
python -m pytest               # tests
```

Create an account on the sign-in page. There are two roles. An architect gives requirements, chooses their own AI provider and gets estimates. The administrator (the first account) keeps the default data: working hours, public holidays per region, day rates and factors. For a team: `python run_estimator.py --share` (or `start_estimator.bat`), see `docs/Admin_Setup.md`.

## Folders

| Path | What it is |
|---|---|
| `estimator/` | The application: web server, clarification logic, estimation engine, exports, web page (`static/`), evaluation (`harness/`). |
| `estimator_data/` | Run-time data: database, AI provider settings, evaluation reports, and one folder per project under `projects/<Client>/<Project>/` with `input/` (uploaded documents) and `output/` (the Excel and PDF of every estimate version). Not source code; back it up, do not share it. |
| `docs/` | Documents for people: overview, dry runs, architect guide, admin setup, technical reference, project structure. |
| `notes/` | `Estimation_Formulas.md`: every formula and factor. The application itself shows results only. |
| `samples/` | Projects to try: `calder_energy/` (works without an AI provider) and `rag_chatbot/` (for a live provider). |
| `reference/` | The estimation workbook the engine reproduces. |
| `scripts/` | Housekeeping: backup, load demonstration projects, rebuild samples and notes. |
| `tests/` | Automated tests. |
| `backups/` | Zip backups. |

What every file does: `docs/Project_Structure.md`. Start reading at `docs/Application_Overview.md`.
