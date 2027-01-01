# JobHawk architecture map

Search finds openings. Profile DNA helps recover missing examples.
The resume builder turns the applicant's own evidence into a separate
draft for a specific role. The applicant controls which file to use
and what can leave the computer.

```mermaid
flowchart TD
  CV["CV or profile export"] --> P["Profile DNA by role"]
  CV --> ROLE["Identify search roles locally"]
  ROLE --> Q["Search approved sources"]
  ROLE --> X
  CV --> EDIT["Offline resume review"]
  POST["Optional supplied posting"] --> EDIT
  W -->|Applicant chooses draft| EDIT
  EDIT -->|Local CLI with output path| NEW["New resume file"]
  NEW -->|Review and select separately| U
  U["Applicant setup"] -->|Approve roles, files and sources| Q
  P --> X["Past employers and responsibilities"]
  U -->|Approve history sources and exact queries| X
  X --> E["Questions about missing experience"]
  P --> E
  E -->|Applicant confirms| W["New CV draft"]
  W -->|Review new version| U
  CV -->|Local matching only| B["Extra leads ranked by fit and effort"]
  U -->|One request per source| Z["Arbeitnow or Remotive listings"]
  Z --> B
  B --> Y["Applicant checks the employer and decides"]
  Q -->|Optional directory download| I["Match role and skills locally"]
  I -->|Up to six public board IDs| V["Check employer posting"]
  Q -->|Index or fixed boards| V
  P --> PAY["Private pay range and suggested ask"]
  V -->|Reliable posted pay| PAY
  PAY --> PR["Local estimate in CLI and private JSON"]
  V --> HIRING["Hiring company and current needs"]
  U -->|Approve prospect sources and exact queries| HIRING
  HIRING --> N["Private profile notes"]
  N -->|Questions for the applicant| E
  N -->|Progress only| R
  V --> F["Fit, effort and eligibility"]
  P --> F
  F --> A["Screening outlook and ATS checks"]
  A -->|Evidence gap| E
  A --> M["Manual review or hold"]
  Q -->|Himalayas leads| M
  A -->|Fixed documents| G["Check consent and history"]
  A -->|Tailoring approved| T["Compare CVs and prepare a letter"]
  P -->|Approved source lines| T
  P -->|Registered library| MATCH["Match a profile to each verified opening"]
  U -->|Approve job families| MATCH
  V --> MATCH
  MATCH -->|Single approved CV| T
  U -->|Approve exact Word files| POOL["Local resume library"]
  POOL --> PICK["Compare each resume against the posting and profile"]
  MATCH --> PICK
  PICK -->|One approved source| T
  PICK -->|No clear winner| M
  MATCH -->|Weak or ambiguous| M
  T -->|Check selected files| G
  T -->|Unresolved requirement| M
  U -->|Separate permissions| G
  LOG["Opted-in Markdown application log"] -->|Import| DB["Application ledger"]
  TIMER["Authorized inbox schedule"] --> MAIL["Gmail or Outlook through the assistant"]
  MAIL -->|Read-only search| CHECK["Match employer, role and date"]
  CHECK -->|Verified responses| LOG
  CHECK -->|Record outcomes| DB
  DB -->|Posting and employer check| G
  DB -->|Check and reserve| EXT["Separate browser handoff"]
  EXT -->|Record outcome| DB
  G --> H["Reserve one shared hourly slot"]
  H -->|Form| L["Check guest form and receipt"]
  H -->|Mail| O["Email a CV or send a text introduction"]
  H -->|Verified blocker before action| WAIT["Hold opening and release unused slot"]
  WAIT -->|Next distinct eligible job| G
  WAIT --> R
  M --> R["Local run report"]
  R -->|Advisory timing only| HOLDS["Private hold list"]
  HOLDS -->|Delay only on fresh discovery| A
  L --> R
  O --> R
  R --> D["Chat, CSV or Excel"]
  R -->|If approved| S["Email or Google Sheets"]
```

The [local runner](autopilot.md) acts only under an existing applicant plan.
A search, assistant prompt or MCP call cannot grant permission. One-off
[assisted applications](assisted-apply.md) have their own approval flow.
[Employer API adapters](assisted-apply.md#employer-integrations) require separate employer authorization.

## Choose a way in

- **Chat only.** The [portable skill](../skills/jobhawk/SKILL.md) guides an
  assistant's own tools. It can try synonyms, regions and languages beyond
  the local role vocabulary. A chat attachment follows the host's data
  policies. A chat without web access or connected search can compare
  supplied jobs.
- **Local.** The [command line](../jobhawk/cli.py) and optional
  [MCP server](../jobhawk/mcp.py) share report functions. MCP lets a
  compatible assistant call local tools over standard input and output.
  [Setup and examples](assistants.md#local-mcp-clients) cover both a
  configured file and redacted text.

| Task | Local command after `jobhawk` | MCP tool |
| --- | --- | --- |
| Build role profiles offline | `profile` | `profile_dna` uses supplied text only |
| Broad search from a resume | `scout` | `scout_jobs` |
| Repeat searches and skip seen links | `watch` | `watch_jobs` runs one pass |
| Remote feed and approved alert links | `discover` | `discover_jobs` |
| Configured employer boards | `search` | `search_jobs` |
| Public LinkedIn jobs and hiring posts | `linkedin` | `linkedin_scout` |
| Compare supplied jobs offline | `rank` | `rank_jobs` |
| Check a link and application form | `inspect` | `inspect_job` |
| Build a resume | `resume` | `review_resume` reviews inline text only |
| Review application materials | `prepare` | `prepare_application` |
| Practice for an interview | `practice` | `practice_interview` uses supplied text |
| Review application stages | `pipeline` | `review_pipeline` uses anonymous rows |
| Test preferences offline | `autoresearch` | `autoresearch` |
| Fictional shortlist | `demo` | `demo_jobs` |

The four MCP prompts are `application_draft`, `cold_email`, `linkedin_lab`
and `hunter_contact`. They guide the assistant. The local commands
`autopilot`, `harness`, `linkedin-lab`, `hunter`, `apply`, `applications`, `feeds`
and `timeline` have no MCP tool. File comparisons also stay local.

[Harness templates](../jobhawk/harness.py) generate instructions offline.
The [host guide](harnesses.md) links the downloadable copies. Hosts own
their schedules. They can search with available tools or, when authorized,
read local hold counts. The templates never grant employer actions.

## From a master CV to a job-specific draft

1. [Local inputs](../jobhawk/cv_command.py) use the existing document reader
   or a versioned JobHawk JSON file. MCP takes redacted text inline.
2. [The builder](../jobhawk/cv.py) separates header and sections, compares
   the posting to the applicant's words and checks the original and draft
   with [the ATS rules](../jobhawk/ats.py). It returns a private document
   and a separate report of line numbers, skill labels and review questions.
   Optional tailoring moves eligible bullets within an entry.
3. Only `resume --out` passes the document to [the exporter](../jobhawk/cv_export.py).
   [The renderer](../jobhawk/cv_render.py) checks Word and PDF reading order
   before the exporter creates a new file. The applicant can reopen JobHawk
   JSON for editing or select a reviewed document for an existing workflow.

## From a shortlist to an interview

The [offline tools](next-steps.md) reuse information the person already
has. Running a report never schedules an action. The only link back to
an application is a decision the applicant makes.

```mermaid
flowchart LR
  A["Verified openings or saved list"] --> B["Scout or rank"]
  B --> C["Fit and gaps for each job"]
  C --> D["Repeated gaps on the displayed list"]
  E["CV and one posting"] --> F["Practice interview"]
  F --> G["Questions and examples to rehearse"]
  D --> H["Applicant reviews evidence"]
  G --> H
  I["One local Autopilot report"] -->|CLI only| J["Pipeline review"]
  K["Anonymous stage list"] --> J
  J --> L["Check receipts, dates and next steps"]
  I -->|Explicit import| M["Private timeline"]
  N["Applicant records a change"] --> M
  M --> O["Outcomes by channel and next checks"]
  P["Selected CV"] -->|Compare version label| J
  Q["Visible form fields"] --> R["Checklist for manual answers"]
```

- [CLI](../jobhawk/cli.py) and [MCP](../jobhawk/mcp.py) use the same
  [coaching code](../jobhawk/coach.py). `rank` and `scout` summarize the
  displayed subset after ranking. The summary never changes eligibility,
  scores, order or the list sent to the application runner.
- `practice` uses [the same requirement checks](../jobhawk/suitability.py)
  on one supplied posting. The report uses recognized labels and questions.
  It cannot confirm an applicant's experience or edit Profile DNA.
- [Pipeline review](../jobhawk/pipeline.py) accepts the applicant's
  snapshot. The CLI can also read a saved Autopilot report. It never
  opens the application ledger, sends reminders or schedules retries.
  A sent email can still lack employer confirmation. The [optional CV comparison](../jobhawk/receipts.py)
  checks the version label from the report.
- The [timeline](../jobhawk/timeline.py) projects a saved run into anonymous
  stages on explicit import. The applicant records later events. It uses
  the same stage and due date rules as pipeline review.
- [Form review](../jobhawk/review.py) adds a checklist to `inspect` and
  `prepare`. A group of questions cannot authorize an answer or a submission.
- [Feed tests](../tests/test_feeds.py) intercept the two public endpoints.
  [Timeline tests](../tests/test_timeline.py) use a temporary home, and
  [checklist tests](../tests/test_form_guide.py) cover repeated entries.
  [Integration tests](../tests/test_guidance.py) check CLI and MCP access. [Interview and trend tests](../tests/test_coach.py)
  and [pipeline tests](../tests/test_pipeline.py) cover the individual reports.

## How the parts connect

1. [Resume inference](../jobhawk/resume.py) extracts generic titles and
   skills locally. The [public index client](../jobhawk/webindex.py)
   builds queries from a supported title and fixed terms. It never sends
   the resume or follows a search result.
2. For default `scout` and MCP, [hunt.report](../jobhawk/hunt.py) calls
   [sources.find](../jobhawk/sources.py) for a general web query plus six
   targeted queries. Supplied index results replace those queries. The
   optional Crawlee step checks matching records on four public board APIs.
   The applicant workflow can separately verify up to three [Workday postings](../jobhawk/workday.py)
   from structured job data on public tenant pages. Other sites remain eligible for discovery. See [coverage](platforms.md).
3. For `watch`, [watch.combine](../jobhawk/watch.py) adds public LinkedIn
   jobs, hiring posts and a general web query to [remote listings](../jobhawk/discovery.py)
   and optional [alert matches](../jobhawk/alerts.py). The module
   [scout.py](../jobhawk/scout.py) handles the LinkedIn queries and this
   extra web query. It can use [Agent Reach](../jobhawk/reach.py) on
   request. A failed source is visible in the report.
4. [Link handling](../jobhawk/links.py) removes tracking parameters and
   preserves recognized posting IDs. [Review](../jobhawk/review.py) and
   [shortlist ranking](../jobhawk/shortlist.py) use the same link rules.
   An index snippet alone cannot confirm an opening. Different links can
   still describe the same vacancy.
5. [Priority](../jobhawk/priority.py) combines [fit](../jobhawk/fit.py),
   constraints, status and [route estimates](../jobhawk/routes.py).
   [Form questions](../jobhawk/forms.py) can change the estimated effort.
   [Preparation](../jobhawk/preparation.py) helps check the applicant's
   evidence. See the [decision tree](decision-tree.md).

## Preview and Autopilot search order

The [one-time CLI preview](platforms.md#preview-search-sources) passes
the selected providers and starter board IDs to `hunt.report` only for
`scout --discover-companies`, `scout --no-exa` or `scout --provider`.
It validates the selection before reading the CV. It cannot combine those
flags with `--index`. The directory shortcut selects `directory`, `himalayas`
and `boards` in order. `--no-exa` alone selects the last two.

Only [local Autopilot setup](autopilot.md#choose-search-sources) can enroll
an ordered `search_providers` list and pin direct board IDs in
`fallback_boards`. Setup with a CV defaults to Exa, Himalayas and the
starter boards. Plans without the list keep the Exa discovery path.
`scout`, `watch`, chat and MCP do not inherit the plan. The directory
and custom source options are local CLI choices.

For a plan with that list, [the runner](../jobhawk/pilot.py) passes
`providers`, `board_ids` and an `active` callback to [hunt.report](../jobhawk/hunt.py).
It calls [routing.validate](../jobhawk/routing.py) before provider I/O.
The internal result uses
`source="fallback"` and records `coverage` by provider. An Exa HTTP 429
marks Exa as `rate_limited` even if it returned some leads. Supplied hits
never trigger fallback, online research or applications.

[Ordered discovery](../jobhawk/fallback.py) keeps leads across partial,
empty, failed or rate-limited sources. It stops on a complete source with
a verified opening or when the selected sources run out.

- Exa and local SearXNG search by generic role. SearXNG forwards queries
  to its configured engines. [Himalayas](https://himalayas.app) leads stay manual.
- `directory.py` reads a fixed [Open Jobs Data](https://github.com/ConorsCode/open-jobs-data)
  CSV from `raw.githubusercontent.com` without search terms. It validates
  the platform, posting ID and link locally. The best title and skill
  match per board determines order. Only the official board APIs supply
  listings. No directory URL is fetched as a job.
- The preview starts at the top. The runner derives `directory_round`
  from the reserved pass number divided by the track count, rounded down.
  It selects up to six boards, advancing six places per round and wrapping
  around. Waiting calls reserve no pass. Local reports show
  `directory.eligible` and `directory.selected` when the step runs.
- Fixed `boards` come last. Directory, fixed and indexed board checks
  have separate limits and share results and throttles for a pass.
  Without the crawl extra, direct reads produce unverified leads.
  Approved Workday tenant checks are separate. No discovery result
  grants permission for research or an application.

## Saved profile refresh

The local [profile command](profile-dna.md#refresh-saved-profiles) uses
[profile refresh](../jobhawk/profile_refresh.py) to recompute
`search_titles` and `research_plan` from saved evidence. It does not need
the original CV. The private `~/.jobhawk/autopilot/profile-refresh.json`
file identifies the locations selected for automatic updates. A pass
checks at most 512 profiles and reads up to 64 MiB of snapshot data,
with a 4 MiB limit per file. A library scan stops at 10,000 entries
and skips folders more than 16 levels deep.
The user selects a folder for a one-time update or explicitly enables
future checks. A normal profile save triggers those checks outside the
active profile lock. The refresh never updates application records, changes
an approved plan or calls a provider. MCP accepts supplied text only.

## From a profile to an outcome

1. [Local setup](../jobhawk/plans.py) validates the plan and files and obtains
   separate terminal consent for applications, outreach, research and each
   report destination. A transaction reserves a due pass before any search.
2. [Profile DNA](../jobhawk/dna.py) extracts evidence and transferable skills.
   [Context](../jobhawk/context.py) proposes public topics. [Profile updates](../jobhawk/profiles.py)
   use [separate company research](../jobhawk/companies.py) to ask about
   previous responsibilities and identify the hiring team's needs. Each pass
   uses local information first. [Online research](autopilot.md#choose-research-sources)
   needs separate approvals for history and hiring companies. Public information never
   fills an evidence gap by itself. Only confirmed details can enter a
   [new draft](../jobhawk/draft.py).
3. [Suitability](../jobhawk/suitability.py) and [ATS checks](../jobhawk/ats.py)
   compare the posting to the CV. A blocking gap holds the application.
   New facts can explain a gap. Changing the authorized document requires setup.
   With [separate permission](autopilot.md#tailor-each-application),
   [tailoring](../jobhawk/tailor.py) uses the matching Profile DNA and
   verified description to rank examples within a job. The selected resume
   supplies the facts. The selected CV, posting text and optional letter
   travel together in memory. Delivery rechecks the posting and the source.
   For [automatic selection](autopilot.md#choose-a-profile-automatically),
   the [library reader](../jobhawk/profile_library.py) checks registered
   files against the approved snapshot. Search rotates by family. The
   [matcher](../jobhawk/profile_match.py) compares each verified job with
   every profile locally. It uses the job family and shared duties, skills
   and transferable experience to prioritize lines in the master. The
   strongest matches cover at least two distinct actions. A profile with
   just one recorded action can rank behind those matches for its primary
   family when the duty and at least two supporting skills or strengths
   overlap, including a transferable strength. This cannot relax screening
   against the master. The first family anchors setup and research.
   The verified job title drives
   screening and delivery. No profile text goes to search or employers.
   With an [approved resume folder](autopilot.md#let-jobhawk-choose-the-resume),
   [the reader](../jobhawk/resume_library.py) pins each eligible DOCX.
   The first file seeds discovery. [Selection](../jobhawk/resume_choice.py)
   compares the full set locally and reassesses each verified opening using
   the chosen document. This mode skips online research and profile refresh.
   The runner binds the selected file to that opening. It rebuilds the
   attachment, rechecks the file list and keeps source IDs in local reports.
   [Integration tests](../tests/test_resume_journey.py) inspect the actual
   form uploads and email attachments in a fictional application.
   [Offline tests](../tests/test_tailored_journey.py) inspect the actual
   multipart uploads and the email connector payload.
4. [Autopilot](../jobhawk/pilot.py) runs the approved search, then checks the
   plan, role, location, route and application log. [The engine](../jobhawk/engine.py)
   reserves a durable shared slot before any employer action. The
   [approval workflow](../jobhawk/approval.py) rechecks a one-use authorization
   and the listing for [Lever](../jobhawk/lever.py) or the other
   [hosted forms](../jobhawk/hosted.py). An exact mail rule can select
   [CV delivery](../jobhawk/mailapply.py) or text-only outreach instead.
   For tailored Lever submissions, guest forms and CV emails, final dispatch shares a lock
   with plan changes and cancellation. A send receipt and a confirmed
   form submission have distinct outcomes.
   An explicit `PreflightHold` means the posting failed before any
   application claim, form fill or mail handoff. The runner rechecks the
   plan and files before releasing just the matching pending ticket
   under the pacing lock. Ordinary holds, uncertain outcomes and
   completed actions consume the turn. The same posting cannot run twice
   in a pass. [Continuation tests](../tests/test_hold_journey.py) exercise
   interrupted searches for a form and an email application.
5. [Reports](../jobhawk/reports.py) export the local record before optional
   [Composio delivery](../jobhawk/delivery.py). A report failure cannot start
   another application. [The offline journey](../tests/test_pilot_browser.py)
   exercises a fictional DOCX through the real scheduler, crawler, browser and ledger.
   [Guest form tests](../tests/test_guest_journey.py) check the other four
   providers through the same workflow and a second pass. [Mail tests](../tests/test_mailapply.py)
   intercept the connector and verify the exact attachment and recipient.

[Holds](../jobhawk/holds.py) carry forward at most 200 job summaries in
the latest private report for the configured plan. A timed hold can delay
a freshly verified posting. It cannot initiate an action or override the
pacing ledger, application log, fit or consent checks. The counts-only
view omits titles, companies, application links and document details.

## Salary estimates

[pay.py](../jobhawk/pay.py) matches the role and location against a
[local wage table](../jobhawk/examples/wages.json) or a user-supplied
market reference. The local CLI and Autopilot add estimates after job
ranking. Autopilot checks the complete approved plan while keeping salary
preferences out of its working copies for actions. The local report
retains the estimate. Shared digests and exports omit it.

## Research permissions

[Profile DNA](profile-dna.md#what-a-research-plan-means) and discovery
can use the same generic occupation when a title has several parts.
[Research planning](../jobhawk/context.py) proposes topics locally and
rechecks the public fields before building queries. A broader search
role never establishes that the applicant held that job.

Without `research_providers`, only Exa discovery can offer Exa research.
An explicit ordered list selects Wikipedia, SearXNG or both for research,
independently of discovery. Setup uses `research_sources.py` to show
the exact topic for English Wikipedia and the full query for local SearXNG
when selected. The saved approvals bind those requests to their purpose,
providers and order. The runner rechecks them. An old approval can't
authorize a new destination.

Each pass can try one topic per approved purpose. Hiring company lookups
also require a verified opening on a matching `prospect_boards` account.
Each request rechecks the active plan. [Provider errors and empty responses](profile-dna.md#when-a-lookup-has-no-results)
can move the topic to the next approved source. JobHawk never follows
result links. Cached context stays in the local profile, separate from CV
evidence. Reports show research progress. Snippets stay in the profile.

## What gets saved or sent

The [manual upgrade](local.md#upgrading-to-jobhawk) preserves the original
ledger and each local search history. If the previous data path exists
beside the target, JobHawk refuses to open or create that history. It
never combines the two directories.

| Boundary | What happens |
| --- | --- |
| [Resume builder](resume-builder.md) | No network or history. Only a local `--out` request saves a new file containing applicant details. No approval, profile or plan changes. |
| [Pay guidance](salary.md) | JobHawk automatically estimates a private range and suggested ask from reliable posted pay or government wage quartiles. Explicit amounts take priority. Pay preferences and suggestions stay out of remote queries, forms, email, Sheets, CSV files and workbooks. |
| Interview practice and pipeline | The new reports are computed on demand. They write no profile, settings or application records. MCP accepts inline inputs for these tools. The chat host can retain what it receives. |
| Optional listings | [Feeds](../jobhawk/feeds.py) fetches one batch per selected provider. Role matching and age filters run locally. No feed request carries a CV, a role or personal details. |
| Timeline | The local [history command](next-steps.md#keep-a-private-timeline) stores anonymous stage changes separately. No background import. The application ledger and duplicate checks are independent. |
| Search history | [Selection](../jobhawk/search.py) stores keys for returned jobs in `.jobhawk/history.sqlite3` beside the resume or configuration for `search`, `discover` and `watch`. A failed report write rolls back. `scout` and `rank` skip history. Supplemental chat results need the host's own history. |
| Autopilot | Private settings, enrollment, pacing, Profile DNA, confirmed details and reports live in `~/.jobhawk/autopilot/`. See [data and controls](autopilot.md#data-and-controls) for what leaves the device. |
| Connected services | The host reads [mail alerts](assistants.md#job-alerts-and-recruiter-emails) and [application receipts](assistants.md#application-receipts) with separate permission. [Recurring inbox checks](#recurring-employer-replies) need their own schedule and consent. [Hunter](outreach.md) requires separate permission for a lookup. LinkedIn practice runs offline. |
| Applications | [Assisted apply](assisted-apply.md) uses the [local application workflow](../jobhawk/apply.py). The separate [ledger](../jobhawk/ledger.py) in `~/.jobhawk/applications/` tracks attempts, browser reservations and [imported application history](assisted-apply.md#connect-a-markdown-log). It blocks repeat postings and spaces attempts at one employer by seven days by default. The user can select 1 to 365 days. The recurring hourly limit is separate. |

## Application history across routes

On the applicant's explicit request, the [Markdown reader](../jobhawk/application_log.py)
reads one local table. Links in the file identify postings. JobHawk
never follows them during sync. The [ledger](../jobhawk/ledger.py)
matches a public posting ID or a fingerprint and checks known employer
aliases across previous observations. A later attempt keeps its own
outcome and cannot shorten an existing wait.
A date-only observation keeps its calendar date. The next local midnight
serves as the upper bound for calculating the cooldown.

The ledger checks the connected log when processing an attempt. JobHawk
can record several past applications to one employer in a single import.
Only the import can do this. A new attempt still needs a clear job and
employer check. A separate browser must participate through
[an explicit reservation](assisted-apply.md#apply-in-a-separate-browser).
Unrelated browser tabs cannot be observed. Disconnecting the file retains
the existing ledger. The separate enrollment marker tells JobHawk to stop
if a registered database disappears. Keep it with the database during
backups and upgrades. Profile refresh and the interview timeline stay separate.

### Email confirmation

An assistant with an authorized mailbox runs the local
`applications --receipt-plan` command and searches the selected provider. The assistant
verifies the sender, incoming message and acknowledgment. It supplies
only selected fields to `--sync-receipts` over standard input. The CLI
cannot authenticate the message itself. The [matcher](../jobhawk/mail_receipts.py)
checks the local date, employer and exact role, including explicit alternate
titles. A shared thread or a second opening at the same company can never
substitute for a role match.

The [local write](assisted-apply.md#check-application-receipts) adds
evidence to the existing Result and updates the matching imported ledger
status. The ledger remembers which posting and date used each provider's
message digest even after the log is replaced. Preview leaves the database
format unchanged. Saving or importing the first marker upgrades it. The
[importer](../jobhawk/ledger.py) can replay the marker if publication
finished before the SQLite transaction committed.

### Recurring employer replies

The [Autopilot inbox pass](autopilot.md#track-employer-replies) runs on a
separate schedule held by the local assistant. The assistant owns account
selection, mail access, message classification and cancellation. It never
invokes the application runner. Ordinary imports, search plans, MCP tools
and `autopilot run` never grant mailbox access.

1. The [matcher](../jobhawk/inbox_match.py) supplies bounded date queries
   and a separate local list of eligible applications. A later reply can
   match a previously confirmed application. Competing roles can prevent a
   match even when one of them is ineligible for updates.
2. The assistant searches only the approved accounts. It passes verified
   fields and a snapshot identifier over private standard input. A preview
   lets the host review the exact changes before saving.
3. The [inbox writer](../jobhawk/inbox_sync.py) checks the connected log
   again and records each new outcome in the Markdown row and SQLite.
   Message digests prevent reuse. The original application date, company
   wait and duplicate block stay in place. Neither a rejection nor an
   interview request triggers another employer action.

## Check a change

Run the [project checks](../AGENTS.md#checks) with fictional data.
[Mail tests](../tests/test_mail_receipts.py) check search queries and
ambiguous messages. [Receipt tests](../tests/test_receipts.py) cover
preview, replay and interrupted saves. The [inbox matcher tests](../tests/test_inbox_match.py), [inbox sync tests](../tests/test_inbox_sync.py) and [two-account workflow](../tests/test_inbox_workflow.py)
cover delayed replies, ambiguous roles and repeated checks.
`test_directory.py` checks local selection, rotation, board reads and
closure evidence. `test_discovery_setup.py` checks the preview, setup
prompts and approved destinations. [Runner tests](../tests/test_pilot_search.py)
cover older plans, rotation by track and discovery failures.
[Automatic selection tests](../tests/test_auto_profile_journey.py) check a
fictional library, enrollment, document uploads and approved CV email.
`test_research_sources.py` covers exact queries, denied lookups, provider
failures and separate caches. [Resume tests](../tests/test_resume.py)
check specialist job titles and aliases.
[Salary tests](../tests/test_pay.py) check occupation and location matching,
explicit pay preferences and the exclusion of private estimates from
applications and shared reports.
[Preview tests](../tests/test_scout_preview.py) check source selection,
status handling and feed credit. [Interface tests](../tests/test_open_search.py)
compare CLI, MCP and review results. [Source tests](../tests/test_sources.py) cover filtering
and limits. [Watch tests](../tests/test_watch.py) cover repeated searches
and outages. Update this map and the [chat instructions](../skills/jobhawk/SKILL.md)
when a tool, source or permission changes.
