# Setting the estimator up for a team

## 1. Run it where architects can reach it

```
pip install -r requirements.txt
python run_estimator.py --share
```

On Windows you can double-click `start_estimator.bat` instead. The window prints the address to give your colleagues, for example `http://your-machine:8100`. Without `--share`, only this machine can open it.

The application has to stay running on that machine while people use it. It speaks plain HTTP, so keep it on the internal network, not on the internet.

## 1a. Accounts

- Everyone creates their own account on the sign-in page: user name and a password of at least 8 characters.
- **The first account created becomes the administrator.** Create yours before you share the address.
- The two roles see different pages. A **Solutions Architect** sees client workspaces, the three steps and their own AI
  provider. An **Administrator** sees only Default settings, Users, Evaluation and the shared AI provider, and does not
  work on client projects. Someone who needs both should have two accounts.
- Every later account is a Solutions Architect. There are two roles only. Under **Users** you can make someone an Administrator, and set a new password for someone who forgot theirs.
- Accounts that existed before passwords were introduced show "no password yet" on the Users page. The first sign-in with that user name sets its password, so sign in to the ones you use now and set a password on the rest.
- An architect sees only the clients they created. To work together on a client, use **Share with a colleague** under the client in the sidebar.

## 2. The AI provider

Each architect chooses their own AI provider on the **AI provider** page in the sidebar, and it is saved for their account only.

As administrator you set the **shared default**, used by anyone who has not chosen their own: open **AI provider**, choose the provider, enter the key (or, for Gemini, the Google Cloud project when the server is signed in with the Google Cloud CLI), tick **Also make this the shared default**, then **Save and test connection**. The evaluation also uses the shared default.

Client documents are sent to the provider. Tell architects which providers your organisation has approved for client data.

Keep **Simulated AI** (under Default settings) switched off. It only understands the sample projects.

## 3. Default settings

The administrator's page is **Default settings**. It holds the standing data every estimate uses:

- **Working time**: working hours per day, working days per week, productive share, leave and buffer.
- **Public holidays by region**: choose a region and edit its list, one holiday per line as `YYYY-MM-DD Name`. Add a region with **Add**. An estimate skips the holidays of the project's delivery location. Fixed holidays are built in; add each year's moving holidays.
- **Estimation factors**: contingency, PM overhead, phase overlap, team caps, the range settings.
- **Cost and range**: off by default, so screens, Excel and PDF show effort only, as the estimation workbook does. Tick **Show cost and the low-to-high range** to add them. The switch applies at once to the screens and to files downloaded from then on; files already saved in a project's output folder are not rewritten.
- **Rate cards** (used only when cost is switched on): one per delivery location, plus a default. Pick the location in "Rate card for", tick "This location has its own rate card", and enter its currency and day rates. A location without one uses the default card and the estimate says so. Enter real rates and untick "placeholder" on each card you rely on; until then estimates warn that cost is not for quoting.

Click **Save settings**. Settings apply to new estimates. Existing versions keep the settings they were made with.

## 4. Check it works

- `python run_harness.py` (or Admin > **Evaluation** > Run evaluation): should report 100/100.
- With an AI key configured, `python run_harness.py --live` runs the same benchmark projects through your real AI provider and shows how well it finds gaps and asks questions.
- `samples/calder_energy/End_to_End_Test.md` is a hand test of every feature.

## 5. Day to day

- Back up regularly: `python scripts/backup_data.py` writes one zip of the database, the project folders (uploaded documents and saved estimates) and settings to `backups/`. It is safe to run while the application is in use. The zip holds client documents and the AI keys, so store it carefully.
- Formulas are not shown in the application. They are in `notes/Estimation_Formulas.md` (rebuild with `python scripts/build_formula_notes.py` after changing settings). For one estimate's line-by-line factors, use **Calculation detail** next to its Excel button (Admin only).
- Give new architects `docs/Architect_Guide.md`.

## Region calendars: days off and public holidays

Under Default settings, "Public holidays by region":

- **Days off each week.** Tick the days nobody works in the selected region (for example Friday and Saturday). A region you have not changed uses the standard week from "Working days per week".
- **Holidays.** One per line: the date, a space, the name. Enter each year's festival dates; without them the plan only skips fixed-date holidays and the estimate says so.
- **Default leave and buffer** (Working time card) is used by any project that has not set its own figure.

Changes apply to estimates generated after you save. Existing estimates keep the calendar they were made with.

## Logos on the estimate slides

The PowerPoint file of an estimate puts the TCS logo at the left of the footer and the Tata logo at the right, when it
finds the logo files. Put the official files in the folder `estimator_data/branding/` with these names (`.png`, `.jpg`
or `.jpeg`):

- `tcs_black` and `tata_black` for slides with a light background
- `tcs_white` and `tata_white` for slides with a dark background

A logo whose file is missing is left out; nothing is drawn in its place.
