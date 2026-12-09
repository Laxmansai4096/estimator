# End-to-end test: Calder Energy, Field Engineer Knowledge Assistant Pilot

A script that exercises every feature of the estimator once, with the result to expect at each step. Tick the box when what you see matches.

The expected values were captured by performing these same steps against the application with the simulated AI, on the default estimation settings. With a real AI provider the question wording, and possibly the number of requirements and questions, will differ; the effort figures should not, as long as the delivery parameters end up the same.

You need three accounts. Create them on the sign-in page (**Create account**), then sign in as your administrator and, under **Users**, set `reviewer1` to Reviewer. The script calls your administrator account `admin`.

| Name | Role | Used for |
|---|---|---|
| `admin` | Admin | Settings, evaluation |
| `tester` | Architect | The project |
| `reviewer1` | Reviewer | Approving the estimate |

## Part 1. Admin: prepare

1. Sign in as `admin` (Admin). Open **Settings & AI provider**.
2. If no AI provider key is configured, switch on **Simulated AI for sample projects**.
3. Under Estimation settings, click **Reset to workbook defaults** so you start from the same settings as this script.

- [ ] The pill at the top right reads `Simulated AI · sample projects only` (or shows your real provider).
- [ ] Contingency is 0.1, Productive utilisation is 1, Working hours per day is 9.

## Part 2. Architect: requirements

1. Log out, sign in as `tester` (Architect). Click **+** beside Client workspaces: client `Calder Energy`, then create a project in it.
2. Requirements tab: upload `Calder_Energy_Requirements.docx`.
3. Click **Analyse requirements**.

- [ ] The document row shows about 5,465 characters.
- [ ] 6 requirements are listed (plus `REQ-000 Delivery & sizing parameters`):
  - REQ-001 Answer maintenance questions
  - REQ-002 Index technical manuals
  - REQ-003 Look up asset history
  - REQ-004 Mobile app for field engineers
  - REQ-005 Safeguards for safety-critical procedures
  - REQ-006 Usage and feedback reporting
- [ ] No requirement carries the red `Not found in the client material` flag.
- [ ] Assumptions tab: 2 stated assumptions and 2 out-of-scope items, none of them turned into requirements.
- [ ] Estimate tab: 15 delivery parameters are already filled from the document (for example tier `Pilot`, duration `10`, documents `12000`). Planned start date and Environments are empty.

## Part 3. Architect: clarification, one of each kind of response

The app opens **Discovery & clarify** and asks one question at a time. Handle each as below. This covers answering directly, saying you don't know, and parking for three different owners.

| # | About | The app asks | What you do |
|---|---|---|---|
| 1 | REQ-000 Delivery & sizing parameters | What is the planned start date for the pilot? | Type `18 January 2027` and click **Send** |
| 2 | REQ-000 Delivery & sizing parameters | How many environments does the pilot need? | Choose **Our internal team** and click **Park for** (it should already be suggested) |
| 3 | REQ-002 Index technical manuals | What share of the manuals are scanned paper or image-only PDFs rather than digital text, and do they contain wiring diagrams the assistant must read? | Click **Don't know: assume** |
| 4 | REQ-003 Look up asset history | How can the assistant read asset records from the asset management system: is there a REST API, and how are requests authenticated? | Choose **Client IT** and click **Park for** (it should already be suggested) |
| 5 | REQ-004 Mobile app for field engineers | Many sites have no mobile signal. What must the app do offline: nothing, show recently viewed procedures, or search a downloaded set of manuals? | Type `Offline it only needs to show the procedures the engineer opened in the last 7 days. New questions need a signal.` and click **Send** |
| 6 | REQ-006 Usage and feedback reporting | Which figures decide whether the pilot succeeded, and what targets must they reach? | Choose **Client business** and click **Park for** (it should already be suggested) |

- [ ] Exactly these six questions are asked, in this order, and none about anything the document already states.
- [ ] Question 1: the start date typed in words is accepted (Estimate tab shows `2027-01-18`).
- [ ] Question 3: an assumption is logged on the Assumptions tab: "30% of manuals are scanned and need OCR; diagrams are displayed, not interpreted."
- [ ] Question 5: after your own-words answer, REQ-004 becomes Clear without a follow-up question.
- [ ] After the last question a banner says the first pass is complete. Project confidence 98%; open questions 3 (Client business 1, Client IT 1, Our internal team 1).
- [ ] Requirement statuses:
  - REQ-000 Delivery & sizing parameters: Waiting on open questions, 94%
  - REQ-001 Answer maintenance questions: Clear, 100%
  - REQ-002 Index technical manuals: Clear, 100%
  - REQ-003 Look up asset history: Waiting on open questions, 94%
  - REQ-004 Mobile app for field engineers: Clear, 100%
  - REQ-005 Safeguards for safety-critical procedures: Clear, 100%
  - REQ-006 Usage and feedback reporting: Waiting on open questions, 92%

## Part 4. No estimate while a required parameter is missing

1. Estimate tab: click **Generate estimate**.

- [ ] No estimate is produced. The message says: `Cannot estimate yet. Missing delivery parameter(s): Environments. Answer their questions on the Open questions tab, or set them on the Estimate tab.`

2. Open questions tab: on the Environments question type `3` and click **Save answer**.
3. Estimate tab: click **Generate estimate**.

- [ ] REQ-000 is now Clear and Environments shows 3.
- [ ] Version 1 appears with a yellow DRAFT banner: `DRAFT: 2 Must/Should requirement(s) not clarified; 2 open question(s) still unanswered.`

| Version | Total (person-days) | Range | Weeks | Dates | Average team | Hours | Marked DRAFT |
|---|---|---|---|---|---|---|---|
| v1 (draft) | 334.3 | 317.6 to 386.7 | 10.0 | 2027-01-18 to 2027-03-26 | 6.69 | 3,009 | DRAFT |

- [ ] The total is 334.3 person-days. The upper end of the range is wide (386.7) because 2 questions are open and 1 assumption stands.

## Part 5. Change the assumptions

1. Assumptions tab: click **+ Add assumption** and add `Company tablets run Android 13 or later.`
2. On the AI-proposed assumption for REQ-002 (the one about scanned manuals), change the status to **rejected**.
3. Go to Discovery & clarify.

- [ ] Your own assumption is listed with origin `manual`.
- [ ] Rejecting the assumption re-opens REQ-002 and the app asks again, in different words: "Please confirm input data, sources, formats, quality, volumes and availability for 'Index technical manuals'."

4. Answer it: `About 30 percent of the manuals are scanned image PDFs. Wiring diagrams only need to be displayed.` and click **Send**.

- [ ] REQ-002 becomes Clear. It is now backed by an answer, not an assumption.
- [ ] Open questions: 2 left (Client business 1, Client IT 1).

## Part 6. Answers come back from the client

1. Open questions tab: click **Excel** to download the question sheet.

- [ ] The workbook has one sheet per owner: Client business, Client IT. Each row has the question, why it is asked, typical answers and an empty Answer column.

2. Click **Paste a reply**, paste the text below, and click **Match answers**.

```
Hi,

Here are our answers.

IBM Maximo exposes a REST API for asset and work-order records; access uses an API key issued per application.

The pilot succeeds if 60 percent of pilot engineers use it weekly and the average answer rating is at least 4 out of 5.

We may also want Welsh language support next year.

Regards,
Calder Energy
```

- [ ] 2 answers are proposed, for REQ-003 and REQ-006, each marked as found in the reply (2 verified).
- [ ] The sentence about Welsh language support is not matched to any question.

3. Click **Save selected answers**, then go to Discovery & clarify and let it re-assess.

- [ ] All 6 requirements are Clear, open questions 0, project confidence 100%.
- [ ] No new question is asked.

## Part 7. The estimate

1. Estimate tab: click **Generate estimate**.

| Version | Total (person-days) | Range | Weeks | Dates | Average team | Hours | Marked DRAFT |
|---|---|---|---|---|---|---|---|
| v2 | 334.3 | 317.6 to 367.7 | 10.0 | 2027-01-18 to 2027-03-26 | 6.69 | 3,009 | no |

- [ ] No DRAFT banner.
- [ ] Total 334.3 person-days: delivery 261.0, PM tasks 11.6, PM overhead 31.3, contingency 30.4.
- [ ] The range is narrower than version 1 (upper end 367.7 instead of 386.7).
- [ ] 98 tasks; cost 66,838 USD with a warning that the rate card is a placeholder.
- [ ] Roadmap tab: phases, weekly resource loading and holidays in the window are shown.

Effort by role in version 2:

| Role | Person-days |
|---|---|
| AI / ML Engineer | 73.8 |
| Business Analyst | 28.8 |
| Data Engineer | 27.3 |
| Software Engineer (Full-stack) | 25.9 |
| Solution Architect | 22.3 |
| Project / Delivery Manager | 18.1 |
| MLOps / LLMOps Engineer | 16.5 |
| SRE / Platform Engineer | 15.1 |
| QA / Test Engineer | 13.1 |
| Security Engineer | 12.3 |
| UX / UI Designer | 10.4 |
| Responsible AI / Compliance Lead | 9.1 |

## Part 8. AI-suggested task changes

1. Estimate tab: under **Solution-specific tailoring** click **Propose tailoring**.

- [ ] 2 tasks to add and 1 to remove are proposed, none ticked:
  - Add: Offline cache of recently viewed procedures in the mobile app (5 base days, SWE)
  - Add: Safety-critical passage detection and verbatim display (4 base days, AIE)
  - Remove: T050 (No fine-tuning: answers come from the indexed manuals.)
- [ ] The total is still 334.3 until you accept and regenerate.

2. Tick all three, click **Save selection**, then **Generate estimate**.

| Version | Total (person-days) | Range | Weeks | Dates | Average team | Hours | Marked DRAFT |
|---|---|---|---|---|---|---|---|
| v3 | 338.1 | 321.2 to 371.9 | 10.0 | 2027-01-18 to 2027-03-26 | 6.76 | 3,043 | no |

- [ ] The total changes from 334.3 to 338.1. The task list shows the two added tasks as `AI-tailored (accepted)` and T050 as excluded.

## Part 9. What-if on delivery parameters, including location

1. Estimate tab: change **System integrations** from 2 to 4 and generate.

| Version | Total (person-days) | Range | Weeks | Dates | Average team | Hours | Marked DRAFT |
|---|---|---|---|---|---|---|---|
| v4 (4 integrations) | 346.4 | 329.1 to 381.0 | 10.0 | 2027-01-18 to 2027-03-26 | 6.93 | 3,118 | no |

- [ ] Effort rises from 338.1 to 346.4.

2. Set System integrations back to 2. Change **Delivery geography** to India and generate.

| Version | Total (person-days) | Range | Weeks | Dates | Average team | Hours | Marked DRAFT |
|---|---|---|---|---|---|---|---|
| v5 (India) | 338.1 | 321.2 to 371.9 | 10.0 | 2027-01-18 to 2027-03-29 | 6.76 | 3,043 | no |

- [ ] Effort is back to 338.1: location does not change effort, it changes the calendar.
- [ ] The end date is 2027-03-29 (United Kingdom: 2027-03-26). Holidays in the window: India Republic Day; United Kingdom none.

3. Set Delivery geography back to United Kingdom and generate.

| Version | Total (person-days) | Range | Weeks | Dates | Average team | Hours | Marked DRAFT |
|---|---|---|---|---|---|---|---|
| v6 | 338.1 | 321.2 to 371.9 | 10.0 | 2027-01-18 to 2027-03-26 | 6.76 | 3,043 | no |

- [ ] Version 6 equals version 3.

4. Open the **AI workstream** tab. It shows the AI part of version 6: the tasks your AI team would do, grouped by AI domain.

- [ ] AI effort 129.0 person-days in 45 tasks, 49% of delivery effort. With its share of project management and contingency: 165.2 person-days (1,487 hours).
- [ ] AI work runs 2027-01-21 to 2027-03-26 with about 3.53 people on average.

| AI domain | Effort (person-days) | Start | End | Tasks |
|---|---|---|---|---|
| Data and knowledge preparation | 24.0 | 2027-01-27 | 2027-02-17 | 7 |
| Retrieval and knowledge base | 16.8 | 2027-02-11 | 2027-02-22 | 4 |
| Models, prompts and orchestration | 36.6 | 2027-02-16 | 2027-03-08 | 8 |
| Fine-tuning and model adaptation | 4.0 | 2027-02-25 | 2027-03-01 | 2 |
| Evaluation and quality | 14.5 | 2027-03-08 | 2027-03-15 | 5 |
| Responsible AI, safety and security | 10.5 | 2027-03-10 | 2027-03-18 | 5 |
| AI platform and LLMOps | 16.2 | 2027-02-04 | 2027-03-25 | 12 |
| AI experience and enablement | 6.4 | 2027-01-21 | 2027-03-26 | 2 |

- [ ] Click a domain: each task shows its lead role, support roles, person-days and hours. No formulas are shown anywhere in the application; they are in `notes/Estimation_Formulas.md`.
- [ ] The two tasks you accepted in Part 8 appear marked "added for this project"; the removed fine-tuning task does not appear.

## Part 10. Export, submit, review

1. On version 6 click **Excel**.

- [ ] The workbook opens with sheets: Summary, Tasks, Roles, Resource loading, Phase plan, AI workstream, Requirements, Assumptions, Open questions. The Summary total is 338.1.

2. Click **Submit for review**. Log out and sign in as `reviewer1` (Reviewer). Open **Review queue**.

- [ ] The estimate is in the queue (1 item). The reviewer can open the project but cannot edit it.

3. Reject it with the comment `Please confirm the integration count with Client IT before approval.` (a rejection without a comment is refused).
4. Sign in as `tester` again. Generate a new estimate (version 7) and submit it.

- [ ] Version 6 shows as rejected with the reviewer's comment.
- [ ] The architect cannot approve their own estimate (the app answers 403, not allowed).

5. Sign in as `reviewer1` and approve version 7.

- [ ] Version 7 shows as approved. The Activity tab lists every step you took, with who and when.

## Part 11. Admin: change working hours and other estimation settings

1. Sign in as `admin`. Settings & AI provider > Estimation settings. Set **Contingency** to 0.15, **Productive utilisation** to 0.8 and **Working hours per day** to 8. Click **Save settings**.

- [ ] A message confirms the settings were saved as model 1.1.0.

2. Sign in as `tester`, open the project and generate a new estimate.

| Version | Total (person-days) | Range | Weeks | Dates | Average team | Hours | Marked DRAFT |
|---|---|---|---|---|---|---|---|
| v7 (approved, old settings) | 338.1 | 321.2 to 371.9 | 10.0 | 2027-01-18 to 2027-03-26 | 6.76 | 3,043 | no |
| v8 (new settings) | 353.5 | 335.8 to 388.9 | 10.0 | 2027-01-18 to 2027-03-26 | 8.84 | 2,828 | no |

- [ ] Total rises from 338.1 to 353.5 (contingency 30.7 to 46.1).
- [ ] Average team rises from 6.76 to 8.84 people: at 80% utilisation more people are needed to finish in the same 10.0 weeks.
- [ ] Hours: 2,828 at 8 hours per day (version 7: 3,043 at 9).
- [ ] Version 7 is unchanged: still 338.1 and approved. An approved estimate keeps the settings it was made with.

3. Sign in as `admin` and click **Reset to workbook defaults**. Other projects use these settings too.

Location is a project setting (Part 9), not an Admin setting. The Admin maintains the holiday calendars behind each location, in the advanced model editor.

## Part 12. Client isolation

1. Create a new account, for example `other` (it starts as Architect), and sign in with it.

- [ ] Calder Energy is not listed. Each architect sees only the clients they created or were added to.

## Part 13. Performance of the application

1. Sign in as `admin`. Open **Evaluation** and click **Run evaluation** (about three minutes).

- [ ] Overall score 100.0 / 100, 310 of 310 checks passed (last run on this machine: 2026-12-07 07:00:05).
- [ ] Score by area:
  - Estimation engine: 17 / 17
  - Clarification workflow: 85 / 85
  - AI guardrails: 95 / 95
  - Evidence verification: 25 / 25
  - Reading typed answers: 38 / 38
  - Estimates and exports: 45 / 45
  - Client isolation: 5 / 5
- [ ] The benchmark table shows, for five other projects, requirements found, gaps asked, false questions, owner routing and the estimate.

The score measures the application against synthetic projects with the simulated AI. It does not measure a real AI model (tick "Use the configured AI provider" for that, once a key is set), and it cannot tell you how close an estimate is to a project's real cost.

## Your result

| Part | Feature | Pass / fail | Notes |
|---|---|---|---|
| 1 | Admin setup, simulated AI | | |
| 2 | Upload and requirement analysis | | |
| 3 | Clarification: answer, don't know, park | | |
| 4 | Estimate blocked until parameters known; draft | | |
| 5 | Assumptions: add, reject, question returns | | |
| 6 | Question sheet and pasted reply | | |
| 7 | Estimate | | |
| 8 | AI-suggested task changes | | |
| 9 | What-if: integrations and location | | |
| 10 | Export, submit, review | | |
| 11 | Admin settings change the estimate | | |
| 12 | Client isolation | | |
| 13 | Evaluation | | |
