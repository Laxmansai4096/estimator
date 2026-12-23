# AI Delivery Estimator: guide for architects

You give the estimator a client's requirements. It gives you an effort estimate, the questions the requirements leave open, and the assumptions it made in the meantime. When you answer a question or correct an assumption, the estimate is recalculated.

## Before you start

- Open the application at the address your administrator gave you (for example `http://server-name:8100`).
- On the sign-in page choose **Create account**: a user name and a password of at least 8 characters.
- Open **AI provider** in the sidebar and choose the AI model you want to use (Google Gemini, Azure OpenAI, OpenAI or AWS Bedrock). Click **Save and test connection**. The check does two things and shows each result: it confirms the provider answers, and it confirms the model returns the structured reply the analysis needs. If either fails, the reason is shown; correct the settings or click **Use the shared default instead**. The choice is saved for your account only. If you do not choose one, the shared default set by the administrator is used.
- You see only the clients you created or were given access to. To work on a client with a colleague, open the client in the sidebar and choose **Share with a colleague**.

## The three steps

The three steps are always at the top of the page, next to your name: **1 Requirements**, **2 Questions**, **3 Estimate**.
They open once you choose a project in the list on the left. A tick shows a step that is complete.

**Analyse and estimate** in step 1 does the whole first pass for you, usually in under 30 seconds (about a minute for a
long document): it lists the requirements, raises the questions that matter most (15 at most; lesser gaps become stated
assumptions), works out the kind of solution, and calculates a first estimate.

### 1. Requirements

1. In the sidebar, add a client, then a project.
2. Paste the client's text, or upload the documents (PDF, Word, Excel, CSV, text).
3. Click **Analyse and estimate**. The AI:
   - lists the requirements, each with the sentence it came from and a short statement of how it understood it;
   - checks each requirement and writes a question for anything the material does not say;
   - notes an assumption for each question, so work can continue without the answer.
4. A first estimate is then calculated and the Estimate step opens. Nobody has to answer anything first.

A requirement marked "Not found in the client material" was inferred by the AI. Keep it if it is real, delete it if not.

### 2. Questions and assumptions

This step shows everything the estimate rests on.

**Open questions.** Each question shows its priority, why it matters, who can answer it, and what is assumed until it is answered.

| Priority | Meaning |
|---|---|
| Blocker | The solution cannot be designed without it. The solution and design are not written while a Blocker question is open. |
| High | It changes the effort or the design noticeably. |
| Medium | It refines the estimate. |
| Low | Good to know; the assumption is normally safe. |

The list is sorted with Blocker questions first. A question keeps the priority it was given, also after it is answered. The Word and Excel question files carry the priority and the category (Functional, Non-Functional, Key Decision), as the estimation workbook does.

- Type the answers you know and click **Save answers and recalculate**. You do not have to answer all of them.
- To ask someone else, download the questions as **Word** or **Excel** and send them. When the reply comes, use **Paste a reply** (the AI matches each part to its question and you confirm) or **Upload filled Excel**.

**Assumptions the estimate is built on.** One list, with where each assumption comes from:

| Where it comes from | Meaning |
|---|---|
| Stated in the client's material | The client wrote it. |
| Unanswered question | Used in place of an answer you chose not to wait for. |
| Gap in the material | The AI filled a gap nobody was asked about. |
| Typical value | A delivery parameter (for example duration or number of integrations) that the material does not give. |
| Added by you | Your own assumption. |

For each one you can:

- **Change** it: say what is true instead. Your statement is treated as the answer, and the estimate is recalculated.
- **Remove** it: it is not valid. Its question becomes open again and the estimate is recalculated without it.
- For a typical value, enter the real value and click **Use this value**.

**Accept all as they are** keeps every remaining assumption, so the estimate can be marked as final.

### 3. Estimate

The top of the page shows the version, whether it is a draft or final, and how many open questions and assumptions it rests on.

| View | What it shows |
|---|---|
| Summary | Total person-days and hours, duration and dates, team, and what changed since the previous version. |
| Plan & team | Phase plan with dates, weekly loading per role, holidays applied, and the day-by-day list of who works on which task. |
| AI workstream | The AI part of the estimate by domain, with tasks, team and milestones. |
| Solution & design | The solution outline and the technical design of each component. Click **Write solution and design** and the AI writes them, with the bill of materials, from the clarified requirements (about half a minute). Every Blocker question must first be answered or accepted as an assumption. Review it before sending; write it again after the requirements or answers change. |
| Sizing & materials | The sizing inputs (users, requests, documents and so on), the sizing for the first year, and the bill of materials: what has to be procured, with quantities taken from the sizing. There are no prices. Change an input and click **Save and resize**; this does not change the effort estimate. |
| Parameters & tasks | The kind of solution, every delivery parameter, and optional tasks the AI can propose for this particular solution. |
| Versions & files | Every version, with its Excel and PDF, and where the files are saved. |
| Activity | Who did what and when. |

- **Recalculate** makes a new version from everything known now. Earlier versions are kept.
- **Kind of solution** (in Parameters & tasks) is what the application worked out from the requirements: for example a
  chatbot over documents, a prediction model, computer vision, a voice assistant, an AI agent, or software without AI.
  It decides which tasks apply. Standard tasks the solution has no use for are left out, and tasks are added for
  prediction models, computer vision, speech and agents. Tick or untick what the solution needs, or switch the fitting
  off to use the full standard list, then **Save and recalculate**. For a project loaded from the estimation workbook the
  fitting starts switched off, so the result matches the workbook.
- Counts such as use cases, integrations and personas are named from the client's material and shown with the names
  counted. They stay marked as not confirmed until you confirm or change them.
- **Mark as final** declares the newest version the final estimate. It needs every question answered or accepted as an assumption.

## The output files

Every version is saved automatically in the project's folder on the computer that runs the estimator:

```
estimator_data/projects/<Client>/<Project>/
    input/     the documents you uploaded
    output/    Estimate_v1.xlsx, Estimate_v1.pdf, Estimate_v2.xlsx, Estimate_v2.pdf, ...
```

- **Excel workbook**: summary, tasks, roles, weekly loading, phase plan, AI workstream, requirements, assumptions, open
  questions, solution, technical design, sizing, bill of materials and day-wise tasks. A project loaded from the estimation
  workbook also has the workbook's own questions and assumptions.
- **PDF report**: the same estimate as a document to read or send: summary, effort, parameters, requirements, assumptions,
  open questions, phase plan, team, AI workstream, solution outline, technical design, sizing, bill of materials
  and tasks.

**When you upload the estimation workbook**, its own sheets are carried over as they are: its questions and answers and
its assumptions and prerequisites (shown at the bottom of step 2), and its solution, technical design and bill of
materials (shown in step 3). The answers in the workbook are also used as client material when the requirements are read.

You can also download both from the Estimate step.

## Good practice

- Upload everything the client sent, including emails and meeting notes. The AI can only cite what it was given.
- Read the assumptions list before you share a number. It is what the number depends on.
- Treat the first estimate on a new kind of project as a starting point and compare it with your own judgement.
- The estimate is effort only, like the estimation workbook: person-days, hours, duration and team. It shows no cost and no low-to-high range unless the administrator has switched them on. If they are on, do not quote the cost while the estimate warns that the rate card is a placeholder.

## Who to ask

| Question | Where |
|---|---|
| "Choose an AI provider" at the top of the page | The AI provider page in the sidebar. |
| Working hours, public holidays, day rates, contingency | Your administrator, under Default settings. They apply to new estimates only. |
| How a number was calculated | Your administrator has the calculation notes and can export the calculation detail for any estimate. |

## Leave, buffer and the day-by-day plan

- **Leave and buffer (%)** is a delivery parameter on the Parameters & tasks page. It is the share of working time the plan holds back for leave, sickness and unforeseen delays. It does not change the effort; it raises the number of people needed for the same dates.
- The application asks for it as an open question after the automatic check. If you let it be assumed, the organisation's default is used, or 10% when no default is set.
- An estimate with no buffer shows a warning.
- **Day-by-day tasks** (Plan & team) follows the calendar of the delivery geography: no work on that region's days off each week or on its public holidays. Each row shows the task's effort that day, the planned figure including the contingency reserve, and the people needed after leave and buffer. Management overhead has its own row each day. The Excel sheet "Day-wise tasks" has the same columns.
- Holidays and days off come from the data the administrator keeps. After the administrator changes them, generate the estimate again to re-plan.

## Estimate slides for the solution pack (PowerPoint)

Every estimate version also gives a PowerPoint file. Use **⬇ PowerPoint** next to the Excel and PDF buttons, or take
`Estimate_v<number>.pptx` from the project's output folder. It holds the estimate slides of the solution pack:

- the estimate at a glance, phase-wise estimates, and effort and labour cost by role
- role against week resource loading
- why the estimate is the size it is, and the task breakdown with the reason for each task
- what each role does day by day, one slide for each week
- the bill of materials, when the project has one
- the dependencies, prerequisites and assumptions behind the estimate

Things to know:

- Labour cost on the slides uses one blended rate of USD 30 an hour for every role. The slides show it even when cost
  is switched off elsewhere in the application.
- Roles appear under the pack's names: ML Engineer (fine-tuning and model adaptation work), AI Engineer, Fullstack
  Developer, UI Developer, Data Engineer, Cloud Engineer (MLOps, security and platform work) and Responsible AI
  Specialist. Other roles keep their own title.
- Every slide has presenter notes, the footer line "client × TCS | project | TCS Confidential" and its number at the
  top right.
- The slides cover the estimate only. The rest of the solution pack (architecture, process flows, screens and so on) is
  not produced here.
