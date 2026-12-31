# Apply while you’re away

JobHawk runs on your computer. You choose the kind of work, exact location,
CV and permissions once. While the runner is on, it checks for new jobs,
applies to eligible openings and reports what happened. You can start in
review mode and keep every decision.

Already have a plan? Stop all schedules and runners, then
[upgrade your saved plan and history](local.md#upgrading-to-jobhawk)
before running JobHawk.

**Try it without sharing anything.** Open a terminal in the
[downloaded JobHawk folder](https://github.com/hannsxpeter/jobhawk/archive/refs/heads/main.zip)
with Python 3.11 or later. This example uses fictional data.

```sh
python3 -m jobhawk autopilot demo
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

1. Put your CV in a private folder outside the repository. [Choose search
   sources](#choose-search-sources) before setup. For recommendations
   without applying, use `jobhawk autopilot setup "$HOME/Documents/analyst.docx"`.
2. To allow automatic applications instead, run the command below. Check
   the suggested contact fields. Your current city and the target job
   location are separate. Review the plan and type each displayed confirmation
   yourself. Cancel with Ctrl+C if anything is wrong.
3. Start the loop in that terminal. Keep the computer awake and connected.

```sh
jobhawk autopilot setup "$HOME/Documents/analyst.docx" --title "Systems Analyst" --location "Remote" --apply
jobhawk autopilot run --loop
```

`--apply` alone keeps the original Lever scope. To choose specific sites,
list each one in the same setup command. This example requests all five.

```sh
jobhawk autopilot setup "$HOME/Documents/analyst.docx" \
  --title "Systems Analyst" --location "Remote" --apply \
  --platform lever --platform greenhouse --platform ashby \
  --platform workable --platform workday
```

The list replaces the default. Review your first and last names for
forms that ask for them separately. Each new site needs its own approval.
Existing authorizations stay as they were until you repeat setup.

You don't need to pick companies for forms. The consent covers **any employer**
that matches these rules. Filling can disclose your data before submission.
Check the [site limits](platforms.md) and employer rules before enabling it.
Only allow this if you are comfortable with that scope.

`jobhawk autopilot status` tells you whether a plan is configured.
It cannot tell whether a runner is alive. `jobhawk autopilot report` reads
the latest result. `jobhawk autopilot stop` revokes the plan, including for
scheduled calls. A connector send or guest application already in progress
can delay a stop. Check the result. JobHawk cannot recall a request
already sent. Ctrl+C alone ends
the foreground process. The plan stays authorized.

For background operation, use your computer's scheduler under your own
account to call the absolute path to `jobhawk autopilot run` at regular
intervals. It performs at most one due pass and exits. An early call returns
a waiting result. Schedule checks every few minutes to avoid missing the
hourly boundary. Use either this or the loop. Restart the loop after changing
your plan. A chat-only assistant or an MCP connection cannot run this service.

## Choose search sources

Setup with a CV path or `--cv` proposes **Exa, then Himalayas, then public
employer boards**. Review the order and exact boards in your terminal. Only your
confirmation enables new destinations for recurring searches. Applications,
email and online research need separate approvals. You can [preview the
order once with `scout`](platforms.md#preview-search-sources) before setup.
The preview uses the starter list for `boards` and leaves your plan unchanged.

**Without Exa**, use `--no-exa` for [Himalayas](https://himalayas.app)
then boards. Company research stays local. This example keeps applications
manual. To request automatic forms, add `--apply` and review site permissions.

```sh
jobhawk autopilot setup --cv "$HOME/Documents/analyst.docx" \
  --title "Systems Analyst" --location "Remote" --no-exa
```

**To search the web first**, run your own SearXNG at
`http://127.0.0.1:8080/search` and enable `json` under `search.formats`
in `settings.yml`. SearXNG forwards searches to other engines. Check
your upstream choices and exclude Exa before approving this order.

```sh
jobhawk autopilot setup --cv "$HOME/Documents/analyst.docx" \
  --provider searxng --provider himalayas --provider boards
```

For a custom order, use `--provider` once per source and leave out
`--no-exa`. Choose at least one of `exa`, `searxng`, `himalayas` and
`boards`. Put `boards` last if included. Search services receive a generic
role. Direct board requests use public board IDs. Your CV and contact
details stay local during discovery.

**Changing a plan.** Older enrollments and JSON plans without
`search_providers` keep Exa alone, with no extra calls or prompts.
Pause the runner and any schedule before changing sources. Repeat setup
with a CV as above or edit your private [JSON plan](#multiple-roles-and-file-versions)
and run `jobhawk autopilot setup --plan "$HOME/Documents/plan.json"`.
Review all recurring permissions before restarting. Keep your existing history.

For a remote search followed by three boards, add these fields alongside
`tracks`. The same provider order rules apply. Without Exa, remove
`"research": true` and any entries in `prospect_boards` before setup.
The `--research` flag also requires Exa.

```json
{
  "search_providers": ["himalayas", "boards"],
  "fallback_boards": ["greenhouse:gitlab", "ashby:linear", "lever:waabi"]
}
```

With `boards`, choose one to six distinct lowercase `provider:slug` IDs
from Greenhouse, Ashby or Lever. URLs are invalid. Omit `fallback_boards`
to review a starter list of six. It includes the three above plus
`greenhouse:reddit`, `ashby:notion` and `lever:veeva`. Setup saves the
exact list you approve. Omit the field when you leave out `boards`.

## Which jobs qualify?

- JobHawk keeps earlier leads and tries the next approved source after a
  failure, rate limit, empty or partial response, or no employer-verified
  matches. A complete search with verified matches stops the sequence.
  [Himalayas](https://himalayas.app) remote listings always need manual
  review. Keep the credit and original links when sharing results.
- Direct searches cover only the listed boards and work without Crawlee.
  Automatic applications still require Crawlee. It can separately check
  up to six public boards for matches to indexed leads. Other employers
  can still appear through those searches and qualify for approved applications.
- Only a **verified opening on an approved site** with the approved title
  (case-insensitive), exact location, strong fit and clear constraints can
  proceed. A broad label like Remote still needs a check for geographic
  restrictions. Custom forms, declarations and unresolved requirements
  may need you. Workday often requires an applicant account. JobHawk
  can try a verified single-page guest form. It leaves sign-in,
  verification and multi-page flows to you. [See the form rules](assisted-apply.md).
- [Screening and ATS checks](profile-dna.md) can hold an application. A
  keyword match is insufficient. JobHawk uses only the approved DOCX or
  text PDF and contact fields. Cover letters are for manual follow-up.
  Required letters, unknown questions and challenges stay manual.
- JobHawk checks for previous attempts and allows at most **one employer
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
`jobhawk autopilot setup --plan "$HOME/Documents/plan.json"`.
A plan alone grants no permission. Changes require setup again.

- Use one to eight tracks. Each pass checks one track in rotation. Use
  `search` for a generic [supported role](../jobhawk/resume.py) when the
  exact `title` differs. JobHawk uses the generic title for search queries.
- Set `apply` to `true` to request automatic form applications. Add
  `"platforms": ["lever", "greenhouse", "ashby", "workable", "workday"]`
  and remove any sites you don't want. Omitting the list keeps Lever only.
  Use `hours` from 1 to 168 and `days` from 7 to 365. Setup preserves prior waiting periods.
- [Profile DNA](profile-dna.md#two-kinds-of-company-research) keeps both
  company checks local without Exa. With Exa, review the exact queries
  about past employers separately from those about hiring companies.
  Press Enter to skip either search. Set `"research": false` to skip the
  past employer prompt. No employer search receives your CV.
- The runner checks the document contents before a search. If you edit a
  file, approve the new version in setup. A document error stops that loop.
  Use `report` for the reason. Earlier history remains in effect.

### Research a hiring company online

You can find and apply for jobs without choosing companies. JobHawk
already compares each verified posting with your experience locally.
For more background with Exa, add up to 12 distinct board names to
`prospect_boards` alongside `tracks`. This list is independent of
`fallback_boards`. Use 2 to 40 English letters per name. For
example, a posting on `jobs.lever.co/papermuseum` uses `papermuseum`.

```json
{
  "prospect_boards": ["papermuseum"]
}
```

Repeat setup and review the exact search text before confirming
`PROSPECTS`. JobHawk can run that query when it finds a verified
opening on the matching board. Other hiring companies stay local.
[See both research passes](profile-dna.md#two-kinds-of-company-research).

## Reports

Each completed pass prints a digest and writes a local JSON report. CSV
is on by default. Use `"files": ["csv", "xlsx"]` for both formats or
`"files": []` for JSON alone. Export to a **new** file or share only a
reviewed report with your assistant.

```sh
jobhawk autopilot report --out "$HOME/Documents/jobhawk-report.xlsx"
jobhawk autopilot report --json
```

> Summarize this run in chat. What was actually submitted? What should I
> check first? For each remaining job, show me the link, screening outlook,
> missing evidence, next step and the right CV and letter version.

`recommended` identifies a possible automatic match subject to final checks.
`deferred` waits for a later opportunity if the job appears again.
`manual` and `held` need attention. Check `errors` and `coverage` even
when there are no results. Plans with `search_providers` show a status and
an `accepted` lead count for each source. A source can be `ok`, `partial`,
`empty`, `failed`, `rate_limited` or `skipped`. An accepted lead can still
need verification.

A version label normally shows the filename and the first ten
characters of its SHA-256 digest. For roles with CV email rules,
reports use `CV` or `LETTER` and the fingerprint to keep personal
filenames private. The local JSON includes detailed gaps.

### Review what needs your attention

Use [pipeline review](next-steps.md#check-application-updates) with a saved
JSON report. It distinguishes confirmed forms from sent mail and uncertain
attempts. You can also [check the CV version](next-steps.md#check-the-cv-version)
against a file you select. These checks read only the supplied files.

For later interviews or offers, review an anonymous stage list or
[import the report into your private timeline](next-steps.md#keep-a-private-timeline).
Only an explicit import or record command saves timeline events.
Neither feature sends follow-ups or changes the duplicate log.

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

## Apply by email

Use this when an employer asks for a CV by email, or when you want
to send a personal introduction with your CV. These are separate
choices from browser submissions and from [text-only outreach](#optional-employer-outreach).
They work with Gmail or Outlook through the same named Composio
connection used for reports. Review the exact work address and wording
yourself. A job posting or a guessed email pattern cannot grant permission.

Here’s a complete fictional plan for a job that says “Please email
your CV to careers@example.test.” Replace the sample values and save
the file privately as `plan.json`, next to your CV. Use the exact
board identifier, such as `papermuseum` from
`job-boards.greenhouse.io/papermuseum/jobs/123`. Each title must
identify one CV and location. You can use email on its own. The
`apply` switch controls forms.

```json
{
  "apply": false,
  "tracks": [{"title": "Systems Analyst", "location": "Remote", "cv": "analyst-v2.docx"}],
  "mail": {"service": "gmail", "account": "my_mail"},
  "email_applications": [{
    "kind": "application",
    "provider": "greenhouse",
    "company": "papermuseum",
    "title": "Systems Analyst",
    "to": "careers@example.test",
    "subject": "Systems Analyst application",
    "body": "I built a duplicate check for catalogue imports at a small archive. I saw your team is merging two collections. I’ve attached my CV for the Systems Analyst opening."
  }]
}
```

Run `jobhawk autopilot setup --plan "$HOME/Documents/plan.json"`
with your private file’s location. Confirm only the routes you want,
then start `jobhawk autopilot run --loop`.

- **Application** (`application`) sends the approved CV when the verified
  vacancy directs applicants to that exact address. Check any extra
  requirements yourself.
- **Cold pitch** (`cold`) sends a personal note and CV to a work contact
  you have verified and approved for a matching vacancy. Write something
  specific to that team. Respect the employer's contact rules.
- **Text-only outreach** (`outreach`) sends a note without an attachment.
  Existing outreach rules keep that behavior.

Use one address per rule and one rule per board and job title. The
email check is deliberately strict. Extra instructions, competing
routes, missing CV evidence or uncertain contact rules can hold a job.
The runner takes one route. It does not follow an email with a form
submission. A mail receipt means the connector reported a send. Check
Sent and any employer reply before deciding what remains to do.
JobHawk gives Composio a private temporary copy named `CV.docx` or
`CV.pdf`. The approved document contents and embedded metadata pass
through Composio and your mail provider. The application history stays
unconfirmed because the employer has not issued a form receipt.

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

Use a trusted private computer account and local storage. JobHawk saves
unencrypted settings, contacts, optional message text, fingerprints,
profiles, history and reports under `~/.jobhawk/`. Protect backups. Signed-in
mail and Sheets providers and Composio can process and retain delivery data.
Reports include public listings, links and filenames. Use neutral filenames.
Keep the executable search path and connected account aliases under your control.

Stop the plan before changing accounts. Stopping disables the active settings.
Historical files and copies held by others can remain. You can archive
old reports and profiles privately. Keep both application and pacing history
intact. Restoring an old backup or switching machines can defeat deduplication.
