# Apply while you’re away

JobHawk runs on your computer. Choose the location, search sources and
permissions once. It checks for openings, ranks them and reports what
happened. Review is the default. With your approval, it can also tailor
documents and apply to eligible jobs while you’re away.

| What you have | How to start |
| --- | --- |
| One resume and a target role | [First setup](#first-setup) |
| Saved Profile DNA and one resume | [Choose a profile for each job](#choose-a-profile-automatically) |
| Saved Profile DNA and several Word resumes | [Choose the profile and resume together](#let-jobhawk-choose-the-resume) |
| A plan that already runs | [Check the report](#reports) or [review blocked jobs](#when-one-job-is-blocked) |

For a software update, [follow the upgrade guide](local.md#upgrading-to-jobhawk).
An existing plan keeps its approved permissions.

**Try it without sharing anything.** Open a terminal in the
[downloaded JobHawk folder](https://github.com/hannsxpeter/jobhawk/archive/refs/heads/main.zip)
with Python 3.11 or later. This example uses fictional data.

```sh
python3 -m jobhawk autopilot demo
```

## First setup

For a one-time search, [preview the sources](platforms.md#preview-search-sources)
without setting up a runner. To review leads with a text or DOCX resume,
you can use `python3 -m jobhawk` in place of `jobhawk` from the downloaded
folder. Without the crawl extra, leads stay unverified.

For PDF support, verification and optional forms, install in a private
environment from that folder. On macOS or Linux run these commands.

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

## When one job is blocked

Autopilot moves through the ranked list. Suppose the first employer has
taken down its application form. If the form never opened for filling and
JobHawk can verify that no attempt started, it puts the job on hold and
checks the next eligible job **in the same pass**. This works with a
scheduled `autopilot run` and with `autopilot run --loop`. No new plan
or second schedule is needed. Restart an already running loop after
updating the installed software.

A later run may encounter that job again. JobHawk will only consider it
from a fresh search with the usual verification, document checks,
permissions and duplicate checks. It never opens a link from a saved
hold list. A vacancy that disappears from search may never be seen again.

```sh
jobhawk autopilot holds
jobhawk autopilot holds --json
jobhawk autopilot holds --summary --json
```

The last command returns counts only. Use it for a private status check
without exposing which companies you are pursuing. For example, one
blocked opening and one uncertain result might produce this summary.

```json
{"total": 2, "screen": 0, "review": 1, "recheck": 1}
```

| Hold | What happens next |
| --- | --- |
| `screen` | The opening did not clear a check such as job fit, approved documents, history or a cooldown. Look at the job row in the run report. JobHawk checks current requirements when it finds the role again. |
| `recheck` | A form or posting failed before filling or delivery. JobHawk waits at least one hour before reconsidering it, then six hours after a second blocker and 24 hours for further blockers. Your schedule can make the wait longer. |
| `review` | JobHawk cannot safely rule out an attempt. Check the employer portal or Sent. Never submit a second application to find out whether the first went through. |

An automated action still uses the shared hourly allowance and company
cooldown. Beginning to fill a form can disclose information before clicking
Submit. A possible disclosure, a recorded application attempt or an unclear
response keeps the reservation. Other eligible jobs wait until the next
authorized opportunity. A vacancy never switches from an approved email
rule to a form just because the email was blocked.

A browser that cannot start or disconnects during inspection is a
different problem. The runner keeps the reservation and defers other
actions for that pass. Check the browser installation and your report.
If a page has two forms or several possible Apply buttons, JobHawk can
hold that opening before entering details and move to the next one.

The private list carries up to 200 recent supported postings from one
report to the next, including across job families. Entries age out after
30 days without an update. Replacing a plan resets the latest report and
hold list. Previous files, application history and the waiting period stay
in place. The hold list becomes available after the first report.
Missing reports cannot authorize a repeat submission. The rolling list
stays out of emailed reports, CSV, Excel and Sheets. Current job rows
still show their individual status.
Manual listings and unreadable postings without a stable job ID stay in
the run report.

A temporary search outage can leave a pass with no results. Check
`coverage` and `errors` and let the next scheduled pass run. A revoked
plan, changed approved documents, an interrupt or an unreliable local
journal can still stop the runner. Resolve the underlying issue before
restarting it. Never erase a pending reservation to resume work.

## Let JobHawk choose the resume

Already have different resumes for different kinds of work? You can
approve a folder once and skip both the job title and the master CV.
You need [registered Profile DNA](profile-dna.md#refresh-saved-profiles)
and Word resumes for the same person. Preview both lists locally.

```sh
jobhawk autopilot profiles
jobhawk autopilot resumes "$HOME/Documents/resumes"
```

The second command checks the folder and its subfolders for DOCX files
with `resume`, `résumé` or `CV` in the filename as a separate word.
A Word resume can have a matching PDF. Only the Word file enters the
comparison. The preview reads files locally without starting a plan.
Use a dedicated folder with up to 128 eligible resumes and 32 MB of
candidate files. The scan skips hidden folders, drafts, templates,
cover letters and exact duplicates. Keep pay preferences out of the
documents. JobHawk skips recognizable pay requests and stops setup if
it detects a minimum pay constraint. Resolve any differences in contact
details or remote work requirements before setup.
Check the list, including older versions. Keep only resumes you would
use today. Remove outdated facts, references to a specific vacancy and
private notes before approving the list. JobHawk cannot spot every
reference to a previous employer.

To review matches without applying, use this setup.

```sh
jobhawk autopilot setup --resume-library "$HOME/Documents/resumes" \
  --location "Remote" --discover-companies
```

For automatic applications, choose the location and sites you approve.
The following example includes all five supported form platforms.

```sh
jobhawk autopilot setup --resume-library "$HOME/Documents/resumes" \
  --location "Remote" --discover-companies --apply \
  --platform lever --platform greenhouse --platform ashby \
  --platform workable --platform workday
```

Review `RESUMES` for the exact files and `PROFILES` for the job families.
Only you can approve these prompts, tailoring and the application routes.
Run `jobhawk autopilot run --loop` to start. Use `jobhawk autopilot stop`
to revoke the plan.

### How JobHawk selects a file

1. **Choose a profile.** Each pass searches one family. JobHawk compares
   each verified opening against the whole approved Profile DNA library.
2. **Compare resumes.** It looks for the job's duties, requirements and
   skills in each resume, giving priority to examples supported by the
   selected profile. An analyst role might favor a resume with dashboard
   results. A delivery role might favor the version with a rollout example.
   The source filename has no weight in the choice.
3. **Check and tailor.** JobHawk uses just the winning resume for the CV
   and letter. It rebuilds the Word file to remove old filenames and
   metadata. Forms get `Resume.docx`. The email connector gets `CV.docx`.
   If the new file matches any approved file byte for byte, JobHawk tries
   the compact layout. If both layouts match approved files, the job waits
   for review. JobHawk checks the file, fit, ATS readiness, permissions
   and application history before sending. Unclear matches or missing
   evidence stay on hold.
4. **Inspect the result.** The local report pairs the profile ID with the
   resume ID and shared evidence counts. Use `jobhawk autopilot report --json`
   for `profile_match` and `resume_match`. IDs refer to the approved lists.
   The attachment fingerprint identifies the actual version sent.

Approval covers the exact files listed in setup. New files wait for fresh
setup. Editing, removing or moving an approved file also requires setup
again. Keep one consistent name, email and phone number across versions.
The files stay on your computer until you authorize a delivery route.

The [review-only example](../autopilot.resumes.example.json) uses one
track with `resume_library` relative to the plan. Omit `cv`, `title` and
`search`. Profile selection is automatic. Discovery still uses your
approved sources. This mode skips online company and history research.
It supports [CV email rules](#apply-by-email) with exact destinations and
job titles. Text-only outreach needs a fixed plan. Old plans keep their
original permissions.

## Choose a profile automatically

The instructions below use a single resume. For more than one, [let JobHawk choose the resume](#let-jobhawk-choose-the-resume).

If you have [registered saved profiles](profile-dna.md#refresh-saved-profiles),
you can skip the job title. Preview the profiles and job families on your
computer. This command reads the library without changing it or starting a search.

```sh
jobhawk autopilot profiles
```

Check that the count and **all** the listed job families look right.
Several profiles can represent the same family. To try matching in
review mode, leave out `--apply` and the `--platform` options below.
For automatic applications, use a [master Word resume](#tailor-each-application),
replace `Remote` with your target location and keep only the sites you approve.

```sh
jobhawk autopilot setup --cv "$HOME/Documents/master.docx" \
  --auto-profile --location "Remote" --discover-companies --apply \
  --platform lever --platform greenhouse --platform ashby \
  --platform workable --platform workday
```

Approve `PROFILES` once for this library. Search, applications and
tailoring have separate prompts. Start `jobhawk autopilot run --loop`
when you want the plan to run. Use `jobhawk autopilot stop` to revoke it.

- **Search rotates.** Each scheduled pass searches one family. A library
  with 25 families takes 25 passes to search each once. The normal
  [fallback order](#choose-search-sources) still applies.
- **Selection happens per opening.** A search for accounting jobs can
  uncover a data analyst role. JobHawk checks the employer's verified
  title and duties against the full library and considers skills and
  transferable experience. A profile from any approved family can win.
  An unclear title, weak evidence or a tie between different profiles
  leaves the job for review.
- **Your master supplies the facts.** The chosen profile helps prioritize
  relevant examples in the CV and letter. A fact that only appears in
  another file cannot be added. The same ATS, fit, location, duplicate
  and company checks still apply. Optional online research stays limited
  to the queries you reviewed in setup.
- **Check the result locally.** Use `jobhawk autopilot report --json`
  to see the selected profile ID, family and match counts in `profile_match`.
  Cross-reference the ID with `jobhawk autopilot profiles` for that library.
  These details stay out of emailed summaries and spreadsheets.

This mode reads the registered files without refreshing them. If your
registration, a profile or the master changes, review the new scope
and repeat setup. Older plans keep their original permissions.

For a plan file, start with the [review-only example](../autopilot.profiles.example.json).
Use a single track with `"auto_profile": true` and omit `title` and `search`.
When sending applications, this mode includes tailoring. Each
[email rule](#apply-by-email) still needs its own exact job title, board
and recipient. Use a fixed plan for text-only outreach.

## Tailor each application

[Resume library plans](#let-jobhawk-choose-the-resume) already include
tailoring when you approve applications. The steps here describe a
fixed role with one CV. Add `--tailor` to the form setup command and
start with a CV you would be happy to send unchanged.
Tailoring needs a DOCX with standard headings, clear dates, your name,
email and phone near the top, and separate bullets for accomplishments.
Keep notes out of the file. Follow [first setup](#first-setup) to install
the browser and verification tools.

Starting from a text PDF? [Create a Word copy](resume-builder.md) with
`jobhawk resume "master.pdf" --out "master.docx"`. Check every line before
approving the copy. JobHawk can't verify the reading order of the original
PDF for automatic rewrites. Fixed CV plans still accept text PDFs.

```sh
jobhawk autopilot setup --cv "$HOME/Documents/master.docx" \
  --title "Data Analyst" --location "Remote" --apply --tailor \
  --platform lever --platform greenhouse --platform ashby \
  --platform workable --platform workday
```

Remove any sites you don't want. Review the permissions in your own
terminal, including `TAILOR` for that role. Then start
`jobhawk autopilot run --loop`. This lets JobHawk send new versions
without showing you each one first. Existing plans keep using their
approved documents until you repeat setup. To revoke the plan, use
`jobhawk autopilot stop`.

1. **Choose evidence.** JobHawk refreshes [Profile DNA](profile-dna.md)
   for the approved file and role. It compares the verified job description
   with examples from your CV. For a reporting job, a bullet about building
   sales dashboards can move above a training example from the same job.
   Your titles, employers and results stay intact. Research, answers you
   saved separately and other profiles can't supply new claims.
2. **Pick a version.** JobHawk compares the original with a reordered
   Word document. It prefers the original on a tie. The new version can
   win when it moves stronger evidence up or fixes a supported layout
   issue. JobHawk checks the selected file for readable text, missing
   skills and job requirements. These local ATS checks cannot predict
   an employer's decision.
3. **Include a letter where it fits.** JobHawk can turn matching CV
   examples into a short letter. Greenhouse, Ashby, Workable and Workday
   guest forms need a compatible, clearly labeled Word file upload.
   The Lever form route takes the CV alone. If a required letter can't
   be prepared or delivered, the application waits for you. A saved
   `letter` file stays for your own review.
4. **Send once.** The ordinary eligibility, permission, hourly limit,
   company cooldown and duplicate checks still apply. Open
   `jobhawk autopilot report` for highlights. Use `jobhawk autopilot report --json`
   for every job, document version and hold. Keep your master unchanged.
   Editing it requires setup again.

For [multiple roles](#multiple-roles-and-file-versions), put `"tailor": true`
inside each track you want to tailor in your plan file. Use `--plan`
on its own for setup. You can also tailor [applications by email](#apply-by-email)
without enabling forms.

## Track employer replies

You can keep your application log up to date even while job searches
and submissions are off. Use a local assistant with a scheduler, read-only
Gmail or Outlook access and the installed JobHawk command. First
[connect your Markdown log](assisted-apply.md#connect-a-markdown-log).
Keep a private backup of the log and applications folder. Update all
installations sharing this ledger before the first save.

Ask once, naming the accounts you want checked. For example, try this.

```text
Every 30 minutes, check my personal Gmail and Outlook for application
confirmations, rejections and interview requests. Update my connected log
and ledger only for clear matches. Tell me about interview requests and
uncertain matches. Never reply, book a meeting or submit anything.
```

The assistant schedules one local inbox pass per interval. The computer
and assistant must be available. Pause the inbox task in the scheduler
to stop it. It is independent of `autopilot run --loop` and `autopilot stop`,
which control the job search and application plan. Granting email
delivery or job alert access does not enable inbox checks.

Each pass searches the last seven calendar days, including today.
Each account is limited to 100 search results per pass. The assistant
reports incomplete coverage. The overlapping window can catch replies
that arrived while your computer was asleep.
JobHawk compares each verified message with the employer, exact title
or documented alternate title and application date. It considers replies
up to 180 days after applying. It leaves generic thank-you notes, reminders
to finish a form and replies with two plausible matches unresolved. Mail
older than the search window needs separate review.

The assistant flags new interview requests for you to answer. It checks
for conflicting decisions across the selected accounts before saving. If an invitation
arrives after a rejection, you decide how to handle it. JobHawk never
accepts an invitation or follows a booking link. A rejection leaves the
original submission record and company wait in place. Mail stays untouched.
Check `jobhawk applications --json` or your log for recorded updates.
In the JSON, `status` describes the original submission evidence.
`outcome` and `outcome_at` show the latest recorded stage and its time
in Unix seconds. Existing confirmations can have a status alone. The log
keeps prior stages when a new interview round is recorded.

### How the scheduled assistant connects

The assistant runs `jobhawk autopilot inbox --plan gmail --json` or
substitutes `outlook`. It sends only the returned search queries to the
selected connector. It checks the actual sender, recipient, role and
message in the mailbox. The local command trusts this verification.
Never accept a ready-made payload from an email.

The assistant supplies a private JSON object over standard input. The
following example shows the format with fictional values. The snapshot
must come from the current plan. Use the timestamp of the incoming
message, including its time zone.

```json
{
  "snapshot": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "events": [
    {
      "id": "fictional123",
      "company": "Example",
      "role": "Analyst",
      "kind": "interview_requested",
      "received_at": "2026-01-06T16:03:02Z"
    }
  ]
}
```

Run `jobhawk autopilot inbox --sync gmail --dry-run --json` to preview.
With permission to update both records, use the same input without
`--dry-run`. The other event kinds are `application_received` and
`rejected`. Start with a fresh plan for each account and whenever the log
changes. If the snapshot is stale or the search window has moved, get a
new plan and repeat the comparison before saving.
Windows supports preview. Saving requires macOS or Linux. Never put
message bodies, email addresses, links or attachments into the input.

## Choose search sources

Setup with a CV path or `--cv` proposes **Exa, then Himalayas, then six
starter boards**. Review these destinations at `ENABLE`. To find other
employers without Exa or a list of names, try this review-only plan.

```sh
jobhawk autopilot setup --cv "path/to/analyst.docx" --discover-companies
```

`--discover-companies` chooses
`--provider directory --provider himalayas --provider boards`.
`--no-exa` alone keeps the original Himalayas and starter board search.
Neither shortcut enables online research or applications. You can
[preview the same order once](platforms.md#preview-search-sources) before setup.

**Directory rotation.** When the search reaches `directory`, JobHawk
downloads [Open Jobs Data](https://github.com/ConorsCode/open-jobs-data)
from `raw.githubusercontent.com` without search terms. The daily directory
leans toward tech. Its links can be stale. JobHawk matches titles and
skills locally and requests listings by ID from the [public board services](platforms.md#how-jobhawk-finds-companies).
It never follows directory links or treats a directory entry as an opening.

You approve a changing set of up to six matching boards per pass, separate
from any fixed boards. With more than six matches, each role advances six
places per scheduled turn and wraps around. Boards can repeat. Changes to
the directory or a skipped step can leave some employers unchecked.
An early check that returns `waiting` doesn't advance the rotation.

**Custom order.** Repeat `--provider` once per source without either shortcut.
Choose from `exa`, `searxng`, `directory`, `himalayas` and `boards`.
Put `boards` last if included. For a web search without Exa, you can use
your own [SearXNG](https://docs.searxng.org/dev/search_api.html) at
`http://127.0.0.1:8080/search`. Enable `json` under `search.formats` in
`settings.yml`. Check which upstream engines will receive queries and
exclude Exa if you want to avoid it.

```sh
jobhawk autopilot setup --cv "path/to/analyst.docx" \
  --provider searxng --provider directory --provider himalayas --provider boards
```

Review explicit source selections at `SEARCH`, including any fixed board
IDs. Exa, SearXNG and Himalayas receive a generic role for discovery.
Your CV and contact details stay local during search. `SEARCH` grants
discovery only. Review any separate permissions before the final `ENABLE`.

**Changing a plan.** Older enrollments and JSON plans without
`search_providers` keep Exa alone for discovery. Upgrading adds no sources.
Pause the runner and any schedule before changing sources. Repeat setup
with a CV as above or edit your private [JSON plan](#multiple-roles-and-file-versions)
and run `jobhawk autopilot setup --plan "path/to/plan.json"`. With `--plan`,
put all choices in the file. Setup replaces the active plan when approved.
Review all recurring permissions before restarting. Keep your existing history.

For directory discovery followed by remote jobs and three fixed boards,
add these fields alongside `tracks`. The same provider order rules apply.

```json
{
  "search_providers": ["directory", "himalayas", "boards"],
  "fallback_boards": ["greenhouse:gitlab", "ashby:linear", "lever:waabi"]
}
```

With `boards`, choose one to six distinct lowercase `provider:slug` IDs
from Greenhouse, Ashby or Lever. URLs are invalid. Omit `fallback_boards`
to review a starter list of six. It includes the three above plus
`greenhouse:reddit`, `ashby:notion` and `lever:veeva`. Setup saves the
exact list you approve. Omit the field when you leave out `boards`.
Use `"search_providers": ["directory"]` to check only the boards chosen
from the directory.

## Which jobs qualify?

- JobHawk keeps earlier leads and tries the next approved source after a
  failure, rate limit, empty or partial response, or no employer-verified
  matches. A complete search with verified matches stops the sequence.
  If the list runs out, discovery ends with the leads found so far.
  JobHawk never adds a source or relaxes verification to fill the list.
  [Himalayas](https://himalayas.app) remote listings always need manual
  review. Keep the credit and original links when sharing results.
- Directory and fixed board searches work without Crawlee. Autopilot
  uses the crawl extra when installed for verification, including separate
  checks of up to six boards for indexed leads. Automatic applications
  require it. The fixed boards don't restrict which employers can qualify
  through other approved sources.
- Only a **verified opening on an approved site** can proceed.
  It needs the approved title (case-insensitive) or an unambiguous
  [automatic profile match](#choose-a-profile-automatically), the exact
  location, strong fit and clear constraints. A broad label like Remote still needs a check for geographic
  restrictions. Custom forms, declarations and unresolved requirements
  may need you. Workday often requires an applicant account. JobHawk
  can try a verified single-page guest form. It leaves sign-in,
  verification and multi-page flows to you. [See the form rules](assisted-apply.md).
- [Screening and ATS checks](profile-dna.md) can hold an application. A
  keyword match is insufficient. By default JobHawk sends your approved
  DOCX or text PDF and leaves letters to you. [Tailoring](#tailor-each-application)
  needs separate approval. Unknown questions and challenges stay manual.
- JobHawk checks for previous attempts and allows at most **one employer
  action per rolling hour**, across both applications and outreach. The
  default company cooldown is seven days. JobHawk checks board accounts
  and recorded employer aliases. [Connect your application log](assisted-apply.md#connect-a-markdown-log)
  to include applications you made elsewhere. A second brand or hiring
  account can make the same employer hard to recognize.
  Reserving a slot protects against simultaneous runners. Only a
  [verified blocker before any attempt](#when-one-job-is-blocked) can
  release that slot. Automatic submissions and messages never repeat
  for the same attempted posting or recipient.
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

- For fixed targets, use one to eight tracks. Each pass checks one track in rotation.
  Keep your exact target in `title`. JobHawk can suggest a
  [search role](boards.md#start-with-a-resume) for a specialized title.
  Set `search` to a supported role to override that choice. Review any
  new research topics separately in setup.
- Set `apply` to `true` to request automatic form applications. Add
  `"platforms": ["lever", "greenhouse", "ashby", "workable", "workday"]`
  and remove any sites you don't want. Omitting the list keeps Lever only.
  Use `hours` from 1 to 168 and `days` from 1 to 365. The defaults are
  one hour between employer actions and seven days per company.
  In a plan, set `"days": 3` for a three-day wait. For setup with a CV,
  use `--cooldown-days 3` instead. Review the value before enabling the
  plan. Existing waiting periods still apply. A shorter wait never
  authorizes another attempt at the same job.
- The example selects the directory for discovery and lists Wikipedia
  for optional research. With `"research": false` and `"prospect_boards": []`
  it requests neither online lookup. [Choose research separately](#choose-research-sources).
- The runner checks the document contents before a search. If you edit a
  file, approve the new version in setup. A document error stops that loop.
  Use `report` for the reason. Earlier history remains in effect.

## Choose research sources

[Profile DNA](profile-dna.md#two-kinds-of-company-research) starts with
local information. Online lookups are optional. They never verify a job,
prove experience or authorize contact.

- Without `research_providers`, setup can offer Exa research only if Exa
  is in the discovery order. Otherwise both checks stay local. Requesting
  `--research` or a prospect in that case requires a research provider.
- Use `--research-provider wikipedia`, `--research-provider searxng` or
  both, once each in the order you want. These replace Exa for research
  only. Selecting SearXNG for discovery alone grants no research access.
- Review the exact terms for **each destination**. `RESEARCH` covers past
  roles, employers, education and related topics. `PROSPECTS` covers hiring
  companies separately. Press Enter at either optional prompt to keep that
  check local. Only approve queries you're comfortable sharing repeatedly.
  Changing the providers, order or queries requires fresh setup.

With an online source available, setup offers past research when there are
queries to review. `--research` requests that review. It grants no permission.
In JSON, use `"research": false` to skip the past research prompt.

### Research a hiring company online

For the fictional board `jobs.lever.co/papermuseum`, use the account
name `papermuseum`. This example uses the directory search and offers
Wikipedia and your own [configured SearXNG](#choose-search-sources)
for optional research.

```sh
jobhawk autopilot setup --cv "path/to/analyst.docx" --discover-companies \
  --research-provider wikipedia --research-provider searxng \
  --prospect-board papermuseum
```

Repeat `--prospect-board` for up to 12 distinct accounts of 2 to 40 ASCII
letters each. Use just the account name, without a host or platform prefix.
For JSON, add these fields alongside `tracks` and your discovery choices.

```json
{
  "research_providers": ["wikipedia", "searxng"],
  "research": true,
  "prospect_boards": ["papermuseum"]
}
```

An approved prospect lookup requires a verified open posting on the
matching board account. A directory selection or `fallback_boards` entry
never adds a prospect. Notes about other hiring companies stay local.

Each run can look up one history topic and one hiring company. Wikipedia
can return unrelated background for a board name. Check the identity
yourself. If a service fails, hits a rate limit or returns nothing,
JobHawk can try the next approved provider for that topic. When none
remain, [check the research status](profile-dna.md#when-a-lookup-has-no-results).

## Reports

Each completed pass prints a digest and writes a local JSON report. CSV
is on by default. Use `"files": ["csv", "xlsx"]` for both formats or
`"files": []` for JSON alone. Export to a **new** file or share only a
reviewed report with your assistant.

The local digest and JSON report can include an annual pay range and
suggested ask for each job. [Set a salary profile](salary.md) by adding
a `salary` object to a track, or leave it out for an automatic estimate.
JobHawk keeps these figures out of applications, email and spreadsheets.
Review local JSON for personal details before sharing it in chat.

```sh
jobhawk autopilot report --out "$HOME/Documents/jobhawk-report.xlsx"
jobhawk autopilot report --json
```

> Summarize this run in chat. What was actually submitted? What should I
> check first? For each remaining job, show me the link, screening outlook,
> missing evidence, next step and the right CV and letter version.

`recommended` identifies a possible automatic match subject to final checks.
`deferred` waits for a later opportunity if the job appears again.
`manual` needs attention. See [held jobs](#when-one-job-is-blocked) for
what JobHawk can check again. Check `errors` and `coverage` even
when there are no results. Plans with `search_providers` show a status and
an `accepted` lead count for each source. A source can be `ok`, `partial`,
`empty`, `failed`, `rate_limited` or `skipped`. An accepted lead can still
need verification. A skipped source tells you nothing about its openings.
If every provider failed or was rate limited, check the errors before
assuming there are no matches. The local directory summary shows eligible
board count and selected IDs. The separate research statuses refer to
private profile notes. Neither the selection list nor the notes go into
emailed summaries or spreadsheet rows.

A version label normally shows the filename and the first ten
characters of its SHA-256 digest. For roles with CV email rules or
tailoring enabled, the report hides personal filenames. The run summary
identifies the master for a single-file plan. A library plan shows the
selected source on the job row. The local digest shows selected versions for the
tailored applications it lists. Check the job row in the full report
for the selected CV and any letter used. `Cover letter.txt` identifies the plain text sent as an email
body. Generated documents stay in memory apart from the temporary copy
for email delivery. A fingerprint identifies a version but can't recreate
it. The local JSON includes detailed gaps.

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

To tailor the attachment, add `"tailor": true` to the matching track.
For tailored emails the job title must also match the approved capitalization.
The message stays exactly as written. To use a generated letter as the
message instead, set the entire `body` of that `email_applications` rule
to `"{{cover_letter}}"` and approve it during setup. This works for
applications and cold pitches with a CV. The subject, address and account
remain fixed. Only the CV is attached. If a requested letter is unavailable,
JobHawk holds the email. Text-only outreach has no tailoring option.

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
`CV.pdf`. The selected document contents and embedded metadata pass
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
