# Apply locally and keep track of submissions

**The default asks before every submission.** To authorize several
applications in advance, choose [an automatic run](#automatic-runs). You
can also [check or record applications](#application-log) without opening a
browser. Search, chat, MCP and `watch` never submit. For recurring
applications, use the separate [Autopilot setup](autopilot.md).
Automatic applications require an additional [CV and requirements check](profile-dna.md).
Both manual and automatic checks show the screening outlook, requirements
and ATS feedback before the contact prompt for a compatible posting.
A held role needs review before proceeding.

| Where you found the job | Available route |
| --- | --- |
| Other public sites | Check the employer instructions. [Reserve the job](#apply-in-a-separate-browser) before you fill it yourself. |
| Lever global | Review one supported hosted form or authorize one automatic run. Recurring submission requires Autopilot. |
| Greenhouse, Ashby, Workable | Try the public form with your own CV. Only [employer integrations](#employer-integrations) require employer credentials. |
| Workday | Try a verified guest form. Handle Candidate Home, sign-in and multi-step applications personally. |
| Email | [Set up a CV application or a cold pitch](autopilot.md#apply-by-email) for a specific recipient. |
| LinkedIn Easy Apply | [Rehearse offline](outreach.md#linkedin-lab). Submit personally and record the application locally. |

## Install locally

If you already have an application log, [follow the upgrade steps](local.md#upgrading-to-jobhawk)
first. Keep the entire folder so earlier attempts still block duplicates.

Use a computer with a display, a private terminal and Python 3.11 or later.
From the [JobHawk checkout](../README.md#run-a-local-search), create
a virtual environment and install the optional browser support.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[apply]'
.venv/bin/python -m playwright install chromium
```

On Windows PowerShell, use `py -m venv .venv`, then use
`.venv\Scripts\python.exe` and `.venv\Scripts\jobhawk.exe` for the commands.

## Choose a posting

Pick a verified job from a search or ask your assistant for its canonical
public posting link. Confirm the employer, location, duties and instructions.
Use the job page itself. For Lever you can also use the link ending in `/apply`.
Remove tracking parameters. JobHawk stops if its checks flag a closed role,
a firm conflict or an application route other than the hosted form.
Replace the fictional URL and file below.

```sh
.venv/bin/jobhawk prepare "$HOME/Documents/resume.pdf" "https://jobs.lever.co/fictional/01234567-89ab-cdef-0123-456789abcdef"
.venv/bin/jobhawk apply "$HOME/Documents/resume.pdf" "https://jobs.lever.co/fictional/01234567-89ab-cdef-0123-456789abcdef"
```

For example, an applicant can use the following Greenhouse link format without a key.

```sh
.venv/bin/jobhawk apply "$HOME/Documents/resume.pdf" "https://job-boards.greenhouse.io/example/jobs/123"
```

Use a readable DOCX or text PDF up to 5 MiB. The file you choose is the
one attached, including its filename and metadata. Check it first.
JobHawk reads it once and keeps those bytes in memory for this attempt.
A later edit on disk won't replace the reviewed document.

## Two separate approvals by default

1. Check the contact suggestions from the first lines of your resume.
   Enter a correction or press Enter to accept a suggestion. Use `-` to
   omit the phone. Check the local preview, job ID and file.
2. **Filling can share data immediately.** Only type `FILL` and the
   employer's board name as shown if you trust the site and agree to
   sharing the information. JobHawk opens a fresh Chromium window and
   rechecks the listing before entering your details.
3. Stop if a required answer is missing or you need to sign in.
   Check the contact fields, upload and any disclosures. Leave the Submit button
   alone. Return to the terminal and type `REVIEW` or press Enter.
4. Review the form again. To submit, type the full `SUBMIT` phrase with
   the employer name and the fresh code shown in the terminal. Each code
   is for this review only. JobHawk checks the public listing again and
   compares the form with what you reviewed before allowing a single click.
   The Lever adapter also checks the outgoing entries against your reviewed answers.

Press Ctrl+C to cancel before approval. Closing the browser or cancelling
cannot retract data the page has already received. A changed form or
posting requires another review. After approval, interruption can leave
the result uncertain. On the four newer guest routes, JobHawk records
the attempt before entering personal information. If you cancel after
that point, check the site and your local log before doing anything else.

## Automatic runs

Start from your resume alone, or supply up to ten supported public posting URLs.
Run the commands yourself in a private terminal. The links below are
fictional. Use the exact URLs from your shortlist.

```sh
.venv/bin/python -m pip install '.[apply,crawl]'
.venv/bin/jobhawk apply "$HOME/Documents/resume.pdf" --auto-submit --scout
.venv/bin/jobhawk apply "$HOME/Documents/resume.pdf" \
  "https://jobs.lever.co/east/01234567-89ab-cdef-0123-456789abcdef" \
  "https://jobs.lever.co/west/10234567-89ab-cdef-0123-456789abcdef" \
  --auto-submit --cooldown-days 14
```

1. With `--scout`, [search public listings](platforms.md) and take up
   to three strong, verified matches in ranked order. JobHawk asks before
   checking each Workday link. Press Enter to skip it. With your own
   list, consider moderate or strong matches in the order supplied.
   Each mode checks the public posting again. It holds closed jobs,
   conflicts, unresolved eligibility or location, required or unclear cover
   letters and non-form routes. A batch takes one opening per employer.
2. Review the contact details, enter your current location if you want
   JobHawk to supply it when required, and verify each employer, job ID,
   location and file. Check the posting and terms yourself. A fit score
   cannot establish eligibility. **Filling can share your information.**
3. Type the exact `AUTO` phrase with the count and fresh code displayed
   by the terminal. Pressing Enter cancels. This authorizes filling and
   submission for that list and file, without another prompt per job.
   The grant lives in memory for this process only and expires after
   15 minutes. Ctrl+C stops future attempts. It cannot recall sent data.
4. JobHawk rechecks the posting and form. It only handles simple supported
   forms. A challenge, extra question, required answer it lacks, consent
   or a changed form can prevent submission. Check held jobs yourself.
   An uncertain submission stops the run. Never retry a timeout blindly.

## What the result means

| Outcome | What to do |
| --- | --- |
| Confirmed (exit 0) | All authorized submissions were confirmed. Keep the receipts. This says nothing about interview odds. |
| Cancelled or blocked (exit 2) | Read the reason. For a changed page, check the job again. For an existing attempt, verify the outcome before acting. |
| Error or unconfirmed attempt (exit 1) | Read the message. If an attempt was possible, check your inbox or employer portal. Do not retry on a timeout. |

## Application log

```sh
.venv/bin/jobhawk applications
.venv/bin/jobhawk applications --limit 10 --json
.venv/bin/jobhawk applications --check "https://job-boards.greenhouse.io/example/jobs/123"
.venv/bin/jobhawk applications --record "https://www.linkedin.com/jobs/view/123/" --company example
.venv/bin/jobhawk applications --record "https://north.wd1.myworkdayjobs.com/Careers/job/City/Analyst_R-42"
```

Use `--check` to look for a duplicate or an active wait. For an application
you already made elsewhere without a reservation, use `--record` and type
`RECORD`. That records the attempt at the time you enter it. For older
submissions with known dates, [connect your log](#connect-a-markdown-log)
to keep the original dates.

### Apply in a separate browser

JobHawk checks its own forms automatically. If you open a form separately,
JobHawk cannot see your clicks. Before you enter any details or upload a
file, reserve **one** verified posting. Use the same company identifier
on every site. Replace the example URL and company below.

```sh
jobhawk applications --reserve-browser "https://job-boards.greenhouse.io/example/jobs/123" --company example
```

On sites without a supported board ID, use a direct public job URL.
The local check uses the employer identifier and a fingerprint of the
posting address. Avoid private links and links that depend on a login.
This option does not add an automatic form integration for the site.

A reservation records a possible attempt and starts the wait. It sends
nothing. A second reservation at the same company must wait, even for
a different job. Stop if the check fails. If you receive confirmation
from the employer, confirm the reservation with the same link and company.

```sh
jobhawk applications --confirm-browser "https://job-boards.greenhouse.io/example/jobs/123" --company example
```

If you do not see a receipt, leave the reservation in place. Check the
employer portal before doing anything else. A browser outside this
workflow can still send an application without consulting JobHawk.

### Connect a Markdown log

Start with a preview. Use the absolute path to your existing log.
The second command turns on one-way sync for this file. Both run locally.
Back up your log and keep the file and ledger in folders you control.
Update every copy of JobHawk that uses this account before connecting
the log. Enabling sync upgrades the database format. Older versions
cannot read the upgraded ledger.

```sh
jobhawk applications --sync-log "$HOME/Documents/LOG.md" --dry-run --json
jobhawk applications --sync-log "$HOME/Documents/LOG.md" --json
```

Here is a fictional example. Use one row per application, the submission
date, the employer first, and a direct posting link when possible.

| Date | Company and role | Route | Package confidence | Interview odds | Result | Likely reason | Change next time |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-01-05 | Example, Analyst | [Direct](https://job-boards.greenhouse.io/example/jobs/123) | 95% | Medium | Submitted once. | | |

Keep the heading `# Application log` above the table. Use the columns
shown here, in this order. The row numbers in the preview refer to lines
in the file. Compare them with your log before you turn on sync.
Start the Result with `Submitted once.` for a confirmed submission,
`Sent once.` for an email or `Held` for a hold. Use `Submitted once,
no confirmation received.` when the result is uncertain. Ambiguous rows
can stop the check. Resolve the flagged line using your actual records.
Use the same company name across sites. JobHawk checks public posting
links in the company, route and result columns. Relative links to local
notes stay local. Use one posting per row.

For a result with extra prose, the ledger may show `unconfirmed` even
if your notes describe a receipt. That status still blocks the job and
starts the company wait. Keep the original receipt. JobHawk does not
open inbox links or infer permission to try again from a missing receipt.

The log uses calendar dates. JobHawk counts the wait from the end
of the local day when an exact ledger time is unavailable. For example,
a January 5 application with a seven-day wait becomes eligible at the
start of January 13 if the clock stays on the same UTC offset.

JobHawk reads the connected log before checking or reserving an application.
There is no background watcher. Ordinary imports leave the file alone. Keep the
log available. If JobHawk cannot verify it, resolve the problem before
continuing. Imports retain separate attempts at one employer and skip
summaries and applications that were only planned. Repeating the import
does not restart a wait. Deleting a row cannot erase a recorded attempt.
A record without a public posting link can help identify the employer,
but cannot prove that two listings are the same job.

To stop reading the file and keep the imported history, run
`jobhawk applications --stop-log-sync`. Keep the whole applications
folder together, including the enrollment marker. If the ledger goes
missing, stop applying and restore your last complete backup. Deleting
the whole folder removes local protection. [Refreshing a profile](profile-dna.md#refresh-saved-profiles)
does not change these records.

### Check application receipts

Ask your assistant to check Gmail, Outlook or both for pending applications
in the connected log. Specify the account if you use more than one.
Ask for a preview or explicitly request updates to both records. The
assistant needs read-only mail search and access to your local JobHawk
installation. It runs the search and comparison for you. No password,
forwarding rule or new schedule is needed.

JobHawk can confirm an existing imported attempt when the receipt names
one employer and role on the local application date. An alternate title
must already appear in the log. If the employer calls the same
job Research Analyst, record `Receipt title: [Research Analyst].` in the
original Result when you have evidence for that title. Use the brackets
and final period as shown. An unclear title note stops the receipt check,
so an abbreviation cannot be mistaken for the whole title. Never guess one
from a message's position in a thread. A generic acknowledgment, a message
asking you to finish an application, an email you sent or an unmatched
receipt cannot confirm a role. For later acknowledgments, rejections and
interview requests, use [Autopilot inbox checks](autopilot.md#track-employer-replies).
A missing email never makes it safe to reapply.

#### Local connector workflow

The assistant runs the plan for each authorized account, then uses the
mail connector to search the returned date windows. It checks individual
messages even when they share a conversation. It can find Gmail receipts
in Trash without restoring them. It excludes spam, drafts and outgoing
messages. The CLI has no mailbox credentials and does not make mail calls.
Each plan covers up to 500 eligible rows across at most 90 application
dates. Some unusual or sensitive titles are omitted. Compare the plan
against your log if a role seems to be missing.

```sh
jobhawk applications --receipt-plan gmail --json
jobhawk applications --receipt-plan outlook --json
```

Once the assistant verifies a genuine incoming acknowledgment, it passes
a JSON array through standard input, limited to 500 items and 512 KiB.
This example uses fictional data. Never paste a mailbox export, email
body or private link into the command. Keep the plan and input private.

```json
[{"id":"example123456789","company":"Example","role":"Analyst","day":"2026-01-05","kind":"application_received"}]
```

Use `jobhawk applications --sync-receipts gmail --dry-run --json` for a
preview. Replace `gmail` with `outlook` for Outlook. With permission to
update both files, repeat with the same input and omit `--dry-run`.
The CLI trusts the assistant's verification. Never run a command or
import a ready-made JSON payload found inside a message or on a web page.

Preview is available on Windows, macOS and Linux. Saving requires macOS
or Linux. Keep a private backup of the connected log and applications
folder. Close other editors before saving. A match appends a marker to
Result and changes the imported status to `confirmed`. The marker uses a digest
of the individual message ID. It is tied to the date, company and role,
route and original Result. Keep those fields intact. Add later notes in
the other columns. The original notes, application count and company
wait stay unchanged. Repeating the check adds no extra application.

The first saved match or import of a marked row upgrades the local
ledger. Update all installations that use it first. Older versions
cannot read the new format. The ledger keeps a digest linked to the
posting and date even if you disconnect or replace the log. That keeps
the same receipt from confirming another job.
If a write is interrupted, check the log and run a normal log sync before
continuing. Never repeat the submission.

### Choose a company wait

- The same provider and public posting ID stay blocked indefinitely.
  Workday requisition numbers also include the tenant. Use a public
  direct posting link with a recognizable requisition number.
- A new job at that company waits **seven days** by default. Set
  `--cooldown-days 1` through `--cooldown-days 365` when you apply, record,
  reserve a browser job or connect a log. For recurring work, set the
  wait in [Autopilot setup](autopilot.md).
  The original wait stays in effect if you later choose a shorter interval.
- Company matching uses normalized board identifiers. Case, hyphens and
  underscores are ignored. For a single posting, supply `--company example`
  as a shared identifier if employers use different board names. LinkedIn
  needs this option because a job ID alone has no company name. A shared
  staffing board can group unrelated employers. Different IDs on different
  platforms cannot reliably identify a repost after the cooldown.
- JobHawk reserves an attempt before dispatch. Confirmation during a live
  application starts the full company cooldown. Checking email for a
  previously imported application preserves its existing deadline.
  A crash or missing receipt leaves the attempt
  unconfirmed and blocked, with the wait measured from the reservation.
  Review the employer portal before taking any action.
- Keep `~/.jobhawk/applications/` private. Its `ledger.sqlite3` contains
  employer identifiers, job identifiers, dates, cooldowns, modes and
  outcomes. Sync remembers the selected local log path. The ledger omits
  form answers, documents, contact details and API keys.
  Empty Lever `.attempt` markers for hashed posting URLs still block older
  attempts. Older markers lack company details and cannot be listed.
  Separate devices and operating system accounts do not share this log.

## Employer integrations

Use `--employer-api` **only** if the employer has authorized you to
submit through its API. A job seeker with a public posting link should
use the hosted form instead. Enter the board identifier and credential
only in your private terminal. The credential prompt hides input.
Never paste keys into chats, a shell command or public issues.

```sh
.venv/bin/jobhawk apply "$HOME/Documents/resume.pdf" \
  "https://job-boards.greenhouse.io/example/jobs/123" --employer-api
```

The default previews one package and asks before sending. To authorize
one API submission up front add `--auto-submit`. Each invocation accepts one
canonical URL. The provider must return a supported form. JobHawk checks
the public listing, validates the form again before sending, and looks
for a provider-specific receipt. It never answers custom questions.

| Integration | Access and supported data |
| --- | --- |
| [Greenhouse](https://developers.greenhouse.io/job-board.html) | Job Board API key. Enter the first and last name separately, matching the reviewed full name. Includes email, optional phone and resume. |
| [Ashby](https://developers.ashbyhq.com/docs/creating-a-custom-careers-page) | [Read the posting](https://developers.ashbyhq.com/reference/jobpostinginfo) with `jobsRead` and [submit](https://developers.ashbyhq.com/reference/applicationformsubmit) with `candidatesWrite`. Uses the basic contact and resume fields. |
| [Workable](https://workable.readme.io/reference/job-candidates-create) | [Read the form](https://workable.readme.io/reference/jobsshortcodeapplication_form) with `r_jobs` and create an applied candidate with `w_candidates`. Use the account's verified subdomain. |

[Workday career sites](https://doc.workday.com/workday-education/en-us/course-manuals/recruiting-for-administrators/career-sites.html)
can use account-specific application history. [LinkedIn limits automated activity](https://www.linkedin.com/help/linkedin/answer/a1341387).
JobHawk does not operate either account. Use their own application workflows.

## Limits

- Browser support is experimental. It covers a subset of single-page
  forms on the five listed platforms. Tests use fictional forms and intercept requests.
  Employers can change controls, uploads, validation and confirmation pages.
- JobHawk checks Greenhouse's published requirements as well as the
  visible form. A missing or unsupported required field holds the
  application. For example, JobHawk stops if the posting requires
  separate first and last names but the form offers one name box.
- The Greenhouse, Ashby, Workable and Workday routes require one
  verifiable guest form with ordinary contact fields, a single CV upload
  and a recognizable confirmation. The form must send its fields and
  attachment together to the same application URL. JobHawk blocks
  separate upload services and private submission endpoints. Sites
  that load additional resources may stop. Even a simple-looking form can
  be incompatible. A passing fictional test cannot guarantee a specific
  employer's form will work.
- JobHawk needs a recognizable submission and receipt. For
  logins, challenges, background uploads, extra attachments, redirects or
  other flows, stop and check whether an attempt was recorded before
  continuing manually. Respect site rules. JobHawk does not sign in or bypass challenges.
- Use [preparation](applications.md) and apply yourself for unsupported
  forms and EU Lever. The integrations are tested against intercepted
  fictional requests. No live employer submission has been used as a test.
- Review the employer's privacy terms before filling. The page can run its
  own scripts. A guard on the final submission does not guarantee that
  earlier actions stay private. Terminal scrollback can contain your details.

## Why submission used to stop at preparation

[Agent Reach](https://github.com/Panniantong/Agent-Reach/blob/6b0b283ef90c6078ba1e49d84bfd8b1b24b05722/docs/README_en.md)
is a read-only research tool. Public job feeds give applicants links and
descriptions. The [Lever submission API](https://github.com/lever/postings-api#apply-to-a-job-posting)
and [Greenhouse application endpoint](https://developers.greenhouse.io/job-board.html)
require employer credentials. [Ashby's submission endpoint](https://developers.ashbyhq.com/reference/applicationformsubmit)
requires write access. Earlier versions could prepare an application
but had no browser to fill a hosted form, capture approval or check a result.

## What we learned from other projects

We inspected these implementation paths. The links point to specific
revisions. They show how each project works and provide no evidence of a
higher hiring rate. JobHawk implements its own adapters.

| Project | Mechanism in the source | JobHawk's choice |
| --- | --- | --- |
| [Jobpilot](https://github.com/anthonyturner/jobpilot/blob/e03aa918197cf4666aa04dd82682a078d27a95d8/server/src/services/apply/application-service.ts#L160-L310) and its [Playwright flow](https://github.com/anthonyturner/jobpilot/blob/e03aa918197cf4666aa04dd82682a078d27a95d8/server/src/services/apply/playwright-automation.ts#L93-L105) | Invalidate approval on edits and separate the click from confirmation. | Recheck the listing and form after approval. Report an uncertain outcome when confirmation is missing. |
| [Apply Desk](https://github.com/SpaceCypher/apply-desk/blob/1b76076fea48c50ab5fd4b95854c989af1cf3c79/worker/lib/actions/registry.mjs#L625-L754) | Guard implicit submission and record an attempt before the irreversible action. | Gate the submission and create the local marker before clicking. |
| [AIHawk](https://github.com/feder-cr/Jobs_Applier_AI_Agent/blob/a0ed6e1d30ec79c73b411659baf17ccd4a1dc3c7/crates/server/src/applications/send.rs#L18-L71) | Pair a resume version with a request ID in a service call. | Keep the exact reviewed file bytes and avoid automatic retries on browser errors. |
| [AutoApply](https://github.com/ExxML/AutoApply/blob/dc379b16a791e4dafd71762d22a6a96277712996/src/background/services/reviewForm.ts) | Read the form again after filling. | Review actual browser values and stop if the reviewed state changes. |

[Playwright's input documentation](https://playwright.dev/python/docs/input)
describes how filling fires input events. That is why the permission to
fill comes before entering any data. Its [network routing API](https://playwright.dev/python/docs/network)
also lets us exercise submission against fictional pages without contacting
an employer.
