# Sample project: HR Policy Assistant (RAG chatbot)

A short brief for a simple retrieval chatbot, to try the application with a live AI provider. It is the project used in `docs/Dry_Run_RAG_Chatbot.md`.

## Files

| File | What it is |
|---|---|
| `HR_Policy_Assistant_Brief.txt` | The client brief. Paste it on the Requirements tab, or upload the file. |
| `Answers_And_Expected_Results.md` | This file: the answers to give when the application asks, and what the run on 8 December 2026 produced. |
| `model_calls.jsonl` | The log of all 50 AI calls of that run: system prompt, user prompt and reply for each. One JSON object per line. |

## How to run it

1. Create a client and a project, paste the brief, click **Analyse requirements**.
2. On the Clarify tab, park each question for its owner.
3. Optional: click **Quick estimate** on the Estimate tab for a first draft.
4. On the Open questions tab, type the answers below. The model words its questions differently on each run, so match by topic.
5. For any further question, choose "I don't know" to log the suggested assumption.
6. On the Estimate tab, propose and accept the tailoring, check the delivery parameters, and generate the estimate.

## Answers to give

| Requirement | Topic of the question | Answer |
|---|---|---|
| Delivery parameters | Architecture components | 6 components: ingestion pipeline, vector index, orchestration and answer service, web chat, admin reporting, monitoring. |
| Delivery parameters | Use cases | 2 |
| Delivery parameters | Complexity | Low |
| Delivery parameters | Languages | 1 |
| Ingest HR policy documents | Integrations | Use the Microsoft Graph API with an app registration in our Entra ID tenant; IT will grant read access to the HR SharePoint site. |
| Ingest HR policy documents | Processing rules | A nightly check of the last-modified date is enough; changed and new documents are re-indexed and deleted ones are removed. |
| Ingest HR policy documents | Business outcome | Employees must always get answers from the current version of each policy, so HR does not have to correct outdated answers. |
| Answer employee questions | Processing rules | The assistant says it cannot answer when no retrieved passage supports an answer; we do not want a guess. The supplier may propose the threshold and tune it on the 100 sample questions. |
| Answer employee questions | Integrations | Question answering itself connects to no other system; the hand-over is the ticket feature described separately. |
| Answer employee questions | Acceptance | Accepted when at least 85 of the 100 sample questions get an answer HR marks as correct, and every answer shows its source documents. |
| Hand-over to HR | Integrations | The HR helpdesk is Freshservice. Tickets are created through its REST API with an API key that IT provides. |
| Hand-over to HR | Processing rules | The hand-over is offered whenever the assistant says it cannot answer, and also when the employee gives a thumbs down. |
| Hand-over to HR | Acceptance | Accepted when 20 test hand-overs each create a Freshservice ticket with the full conversation attached. |
| Feedback and reports | Integrations | The weekly report is a page in the assistant's admin area, with a CSV download. No other system is involved. |
| Feedback and reports | Acceptance | Accepted when the report figures for a test week match the stored conversations and ratings exactly. |
| Feedback and reports | Processing rules | Show the count of thumbs up and thumbs down and the percentage of thumbs up. |
| Web chat interface | Integrations | The chat is a standalone web page opened from a link on the intranet home page; no embedding is needed. |
| Web chat interface | Inputs | Typed text only. No voice and no file upload. |
| Web chat interface | Acceptance | Accepted when an employee can sign in, ask a question and get an answer with sources within 10 seconds on the current versions of Edge and Chrome. |
| Data residency | Acceptance | Our IT security team will review the Azure resource list and confirm every resource is in Central India. |
| Single sign-on | Integrations | Microsoft Entra ID with OpenID Connect. HR administrators are identified by membership of the HR-Admins group. |
| Single sign-on | Acceptance | Accepted when an employee and an HR administrator can both sign in and the administrator alone sees the report page. |

## What the run produced

| | |
|---|---|
| Requirements | 7, all traced to the brief |
| Questions on the first pass | 22 |
| Follow-up questions closed as assumptions | 12 |
| Tasks added by tailoring | 7 |
| Final estimate | 418.3 person-days, range 397.4 to 535.4 |
| Schedule | 1 March to 7 May 2027, 10 weeks, 8.4 people on average |
| AI workstream | 157.6 person-days of task effort |

Delivery parameters used: MVP, 10 weeks, start 1 March 2027, India, AI / GenAI, complexity Low, compliance "internal policy only", security standard, 2 use cases, 2 personas, 3 integrations, 1 data source, 1 channel, 1 language, 3 environments, 6 components, 400 documents.

A live model does not give identical output twice. Expect the same requirements and a total close to this one when the parameters match; the number and wording of the questions will differ.
