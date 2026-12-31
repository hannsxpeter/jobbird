# Apply while you’re away

Jobbird runs on your computer. You choose the kind of work, exact location,
CV and permissions once. While the runner is on, it checks for new jobs,
applies to eligible openings and reports what happened. You can start in
review mode and keep every decision.

**Try it without sharing anything.** Open a terminal in the
[downloaded Jobbird folder](https://github.com/hannsxpeter/jobbird/archive/refs/heads/main.zip)
with Python 3.11 or later. This example uses fictional data.

```sh
python3 -m jobbird autopilot demo
```

## First setup

On macOS or Linux, install in a private environment from that folder.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[pdf,apply,crawl]'
python -m playwright install chromium --only-shell
```

In Windows PowerShell, use `py -3 -m venv .venv` and
`.venv\Scripts\Activate.ps1` for the first two lines. Replace the example
document paths with your own. Activate the environment in each new terminal.

1. Put your CV in a private folder outside the repository. To see
   recommendations without applying, use `jobbird autopilot setup "$HOME/Documents/analyst.docx"`.
2. To allow automatic applications instead, run the command below. Check
   the suggested contact fields. Your current city and the target job
   location are separate. Review the plan and type each displayed confirmation
   yourself. Cancel with Ctrl+C if anything is wrong.
3. Start the loop in that terminal. Keep the computer awake and connected.

```sh
jobbird autopilot setup "$HOME/Documents/analyst.docx" --title "Systems Analyst" --location "Remote" --apply
jobbird autopilot run --loop
```

You don't need to pick companies. The consent covers **any employer**
that matches these rules. Filling can disclose your data before submission.
Check the [site limits](platforms.md) and employer rules before enabling it.
Only allow this if you are comfortable with that scope.

`jobbird autopilot status` tells you whether a plan is configured.
It cannot tell whether a runner is alive. `jobbird autopilot report` reads
the latest result. `jobbird autopilot stop` revokes the plan, including for
scheduled calls. It waits for any connector send already in progress.
It cannot recall a request already sent. Ctrl+C alone ends
the foreground process. The plan stays authorized.

For background operation, use your computer's scheduler under your own
account to call the absolute path to `jobbird autopilot run` at regular
intervals. It performs at most one due pass and exits. An early call returns
a waiting result. Schedule checks every few minutes to avoid missing the
hourly boundary. Use either this or the loop. Restart the loop after changing
your plan. A chat-only assistant or an MCP connection cannot run this service.

## Which jobs qualify?

- Search covers the public web. Indexing can miss roles. When Crawlee is
  installed, Jobbird checks up to six matching public boards per pass.
- Only a **verified global Lever opening** with the approved title
  (case-insensitive), exact location, strong fit and clear constraints can
  proceed. A broad label like Remote still needs a check for geographic
  restrictions. Custom forms, declarations and unresolved requirements
  may need you. [See the form rules](assisted-apply.md).
- [Screening and ATS checks](profile-dna.md) can hold an application. A
  keyword match is insufficient. Jobbird uses only the approved DOCX or
  text PDF and contact fields. Cover letters are for manual follow-up.
  Required letters, unknown questions and challenges stay manual.
- Jobbird checks for previous attempts and allows at most **one employer
  action per rolling hour**, across both applications and outreach. The
  default company cooldown is seven days. Employers are identified by
  board account. Different brands or accounts can represent one company.
  The same posting or outreach recipient is never automatically tried twice.
  Reserving a slot before sending protects against simultaneous runners.
  Even a hold after reservation consumes that slot and attempt.
- `submitted` needs a receipt. `sent` means the mail service reported a
  send. `uncertain` means check the portal or Sent yourself. A crash can
  leave a pending reservation that blocks later actions. Never clear history
  to force a retry. Record outside applications in the [application log](assisted-apply.md#application-log).
  The separate interactive `apply --auto-submit` command approves one fixed
  batch. Its application log is shared, its cadence is separate.

## Multiple roles and file versions

Copy [the example plan](../autopilot.example.json) to a private folder.
Keep the CV and letter paths relative to the plan or use absolute paths.
Edit the example to match your documents, then run
`jobbird autopilot setup --plan "$HOME/Documents/plan.json"`.
A plan alone grants no permission. Changes require setup again.

- Use one to eight tracks. Each pass checks one track in rotation. Use
  `search` for a generic [supported role](../jobbird/resume.py) when the
  exact `title` differs. Only the generic title goes to the search index.
- Set `apply` to `true` to request automatic applications. Use `hours`
  from 1 to 168 and `days` from 7 to 365. Setup preserves prior waiting periods.
- Set `research` to `true` or use `--research` during simple setup to review
  the exact public research queries. [Profile DNA](profile-dna.md) works
  locally when this is off.
- The runner checks the document contents before a search. If you edit a
  file, approve the new version in setup. A document error stops that loop.
  Use `report` for the reason. Earlier history remains in effect.

## Reports

Each completed pass prints a digest and writes a local JSON report. CSV
is on by default. Use `"files": ["csv", "xlsx"]` for both formats or
`"files": []` for JSON alone. Export to a **new** file or share only a
reviewed report with your assistant.

```sh
jobbird autopilot report --out "$HOME/Documents/jobbird-report.xlsx"
jobbird autopilot report --json
```

> Summarize this run in chat. What was actually submitted? What should I
> check first? For each remaining job, show me the link, screening outlook,
> missing evidence, next step and the right CV and letter version.

`recommended` identifies a possible automatic match subject to final checks.
`deferred` waits for a later opportunity if the job appears again.
`manual` and `held` need attention. Check `errors` and `coverage` even
when there are no results. A version label is the filename with the first
ten characters of its SHA-256 digest. The local JSON includes detailed gaps.

### Optional email and Google Sheets

Use an installed, signed-in [Composio CLI](https://docs.composio.dev/)
and existing named connections. Add either or both objects below to your
private plan. Replace all examples. Use `outlook` instead of `gmail` for
Microsoft mail. Use a private spreadsheet and an existing tab. Check any
provider charges and sharing permissions first.

```json
{
  "mail": {"service": "gmail", "account": "personal_mail", "report_to": "me@example.test"},
  "sheet": {"account": "private_sheets", "spreadsheet_id": "replace_with_private_spreadsheet_id", "tab": "Jobs"}
}
```

Confirm each destination separately. Use your own report inbox. An outreach
recipient cannot also be a report destination in the same plan. Aliases and
forwarding rules are your responsibility. Each email contains a digest. Each
Sheets append includes column headers and job rows, using raw text.
The runner attempts each delivery once per completed pass. Check the local
report for failures. Reports to yourself are separate from employer pacing.
A connector response can be ambiguous, so check the destination before
doing anything manually.

### Optional employer outreach

Approve a specific message, employer, role and recipient. Verify the person's
current work address, permission and the employer's contact rules yourself.
You can use [the writing guide](cold-email.md) and a separately approved
[Hunter lookup](outreach.md) beforehand. Keep sender and recipient details
out of public repositories. The example below is fictional.

```json
{
  "mail": {"service": "outlook", "account": "my_mail"},
  "outreach": [{
    "company": "papermuseum",
    "title": "Systems Analyst",
    "to": "team@example.test",
    "subject": "Archive imports",
    "body": "Your archive team is moving two collections into one catalogue. Who checks duplicate accession numbers before import?"
  }]
}
```

Add these fields alongside `tracks`. The company is the exact Lever board
slug. When an eligible role matches an outreach rule, that approved email
takes the place of an automatic application. No attachments or inferred
addresses. Known contact restrictions result in a hold. The check cannot
recognize every possible instruction. No automatic follow-ups.

## Data and controls

Use a trusted private computer account and local storage. Jobbird saves
unencrypted settings, contacts, optional message text, fingerprints,
profiles, history and reports under `~/.jobbird/`. Protect backups. Signed-in
mail and Sheets providers and Composio can process and retain delivery data.
Reports include public listings, links and filenames. Use neutral filenames.
Keep the executable search path and connected account aliases under your control.

Stop the plan before changing accounts. Stopping disables the active settings.
Historical files and copies held by others can remain. You can archive
old reports and profiles privately. Keep both application and pacing history
intact. Restoring an old backup or switching machines can defeat deduplication.
