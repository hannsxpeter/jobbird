# JobHawk architecture map

An assistant can search, rank jobs and prepare drafts. A shortlist
never starts an application. Only the applicant can authorize recurring
employer actions in [local Autopilot](autopilot.md). Tracking
[employer replies](#recurring-employer-replies) takes separate permission,
even when the plan already allows sending mail.

```mermaid
flowchart LR
  A["Chat, CLI or MCP"] --> B["Search or rank"] --> C["Private shortlist"]
  D["Local setup"] --> E["Autopilot run"] --> F["Run report"]
  E -->|If approved| J["Form or mail"]
  G["Inbox permission"] --> H["Host checks mail"] --> I["Preview or sync replies"]
```

Trace [how jobs rank](#how-the-parts-connect) or [how Autopilot selects a
resume and records an attempt](#from-a-profile-to-an-outcome). One-off
[assisted applications](assisted-apply.md) have their own interactive
approval flow. [Employer API adapters](assisted-apply.md#employer-integrations)
require separate employer authorization.

## Choose a way in

- **Chat only.** The [portable skill](../skills/jobhawk/SKILL.md) guides
  the assistant's own tools. A host with web search can try additional
  titles, regions and languages. Without it, the assistant can compare
  supplied jobs. Attachments and drafts follow the host's data policies.
- **Local tools.** The [command line](../jobhawk/cli.py) and optional
  [MCP server](../jobhawk/mcp.py) share report functions. MCP uses standard
  input and output. [Client setup](assistants.md#local-mcp-clients) can
  provide a resume for search and review at startup. Tools also accept
  redacted text. No MCP tool can enroll a plan, submit or send mail.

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

The four MCP prompts `application_draft`, `cold_email`, `linkedin_lab`
and `hunter_contact` give the assistant instructions. The eight CLI
commands `autopilot`, `harness`, `linkedin-lab`, `hunter`, `apply`,
`applications`, `feeds` and `timeline` have no MCP tool. File comparisons
also stay local.

[Harness templates](../jobhawk/harness.py) generate instructions offline
for the eight assistants in the [host guide](harnesses.md). Each host
owns its shortlist schedule. With separate local access it can read
counts using `autopilot holds --summary --json`. That snapshot cannot
show whether a runner is live or authorize a retry.

## From a master CV to a job-specific draft

1. [Local inputs](../jobhawk/cv_command.py) use the document reader or a
   versioned JobHawk JSON file. MCP takes redacted text inline and returns
   guidance only.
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

The [offline tools](next-steps.md) turn supplied evidence into practice
questions, checklists and follow-up dates. None can schedule an action
or change an application's eligibility.

- The CLI and MCP share [coaching code](../jobhawk/coach.py). Skill
  trends summarize the displayed subset after `rank` or `scout` has
  finished. They never change scores or order.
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

## How the parts connect

1. [Resume inference](../jobhawk/resume.py) prefers explicit targets,
   then recognized titles in reading order. It keeps up to three distinct
   search roles. Without a title it needs at least two distinct skill
   matches to infer a role. The [public index client](../jobhawk/webindex.py)
   uses a generic role and fixed search terms. It never sends the resume
   or follows result links, including LinkedIn URLs.
2. Default `scout` and `scout_jobs` use the first role.
   [hunt.report](../jobhawk/hunt.py) calls [sources.find](../jobhawk/sources.py)
   for one open web query plus six targeted queries. Supplied hits replace
   those queries. `scout_jobs` returns unverified leads. The CLI can use
   `--crawlee` to check up to six boards through the Greenhouse, Ashby,
   Lever and Workable APIs. Only the applicant workflow can separately
   verify up to three canonical [Workday postings](../jobhawk/workday.py)
   on approved tenants. See [coverage](platforms.md).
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
5. [Priority](../jobhawk/priority.py) combines posting status, constraints,
   [fit](../jobhawk/fit.py) and [route estimates](../jobhawk/routes.py).
   [Form questions](../jobhawk/forms.py) can change the estimated effort.
   Within a priority group the default order favors stronger fit, shorter
   known times and then more matching terms. [Preparation](../jobhawk/preparation.py)
   checks the applicant's evidence. See the [decision tree](decision-tree.md).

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
The result uses `source="fallback"` and records `coverage` by provider.
An HTTP 429 marks Exa as `rate_limited` even if it returned some leads.
Supplied hits never trigger fallback, online research or applications.

[Ordered discovery](../jobhawk/fallback.py) keeps leads across partial,
empty, failed or rate-limited sources. It stops on a complete source with
a verified opening or when the selected sources run out.

- Exa and local SearXNG search by generic role. SearXNG forwards queries
  to its configured engines. [Himalayas](https://himalayas.app) leads stay manual.
- [Directory selection](../jobhawk/directory.py) reads a fixed
  [Open Jobs Data](https://github.com/ConorsCode/open-jobs-data) CSV
  from `raw.githubusercontent.com` without search terms. It validates
  the platform, posting ID and link locally. The best title and skill
  match per board determines order. Only the official board APIs supply
  listings. No directory URL is fetched as a job.
- The preview starts at the top. The runner advances `directory_round`
  after a full rotation of tracks or, with automatic profiles, job
  families. Each round advances six places and wraps around. A pass
  selects up to six boards. Waiting calls reserve no pass. Local reports show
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
an approved plan or calls a provider. `profile_dna` uses inline inputs only.

## From a profile to an outcome

[Local setup](../jobhawk/plans.py) pins the plan and files. The applicant
approves search sources, forms, CV email, text outreach, tailoring,
research and report destinations separately. A review plan can produce
recommendations without enabling employer actions.

**Which job and resume qualify?**

[Autopilot](../jobhawk/pilot.py) reserves a due search pass before
discovery. This advances the rotation even if a source fails. The runner
considers up to 50 ranked jobs from that pass. Only a verified opening
can proceed to an employer action.

```mermaid
flowchart TD
  J["Verified opening"] -->|Fixed track| T["Check approved title"]
  J -->|Automatic profiles| P["Match title and duties"]
  T --> M["Use the track CV"]
  P -->|One master| M
  P -->|Resume library| R["Choose one approved DOCX"]
  M --> S["Check fit, location and requirements"]
  R --> S
  S -->|Eligible| A["Check the approved route"]
  S -->|Unresolved| H["Leave for review"]
```

- **Fixed track.** Each pass uses one track's generic `search` role.
  The approved `title` can be more specific. A broad search never
  widens the approved title or location.
- **[Automatic profiles](autopilot.md#choose-a-profile-automatically).**
  A single track rotates through approved families, one per pass. The
  first family anchors setup and research. The
  [library reader](../jobhawk/profile_library.py) checks the registered
  profiles against the approved snapshot without updating them.
  The [matcher](../jobhawk/profile_match.py) compares each
  verified opening with the entire library. The employer's title must
  resolve to one approved family, which can differ from the search family.
  Shared duties with multiple distinct actions rank first. A profile
  with only one action can qualify in its primary family with a matching
  duty and at least two independent shared skills or strengths, including
  a transferable strength. Weak or ambiguous matches stay for review.
- **[Resume library](autopilot.md#let-jobhawk-choose-the-resume).**
  This option requires automatic profiles and separate approval of
  [the exact DOCX files](../jobhawk/resume_library.py). The first file
  seeds discovery. After a profile match, [selection](../jobhawk/resume_choice.py)
  ranks the files by shared duties, skills and transferable strengths.
  It screens candidates in rank order. If two different texts tie for
  the best eligible match, the job waits for review. The runner ranks
  jobs again using each winning CV. It never defaults to the first file.
  This mode skips online research and profile refresh.

[Suitability](../jobhawk/suitability.py) and [ATS checks](../jobhawk/ats.py)
test the CV against the posting. Automatic actions require strong fit,
clear constraints, the exact location and a supported route. A profile
can prioritize examples. Only the selected CV supplies applicant claims.
Profile text stays out of discovery queries and employer messages.

**Which job gets the next turn?**

The runner applies timed [holds](../jobhawk/holds.py) to freshly
recommended jobs before checking them in order. It checks the posting
identity, [application history](#application-history-across-routes),
employer cooldown and route. A matching [CV email rule](../jobhawk/mailapply.py)
uses an exact approved recipient. A blocked email cannot fall back to a
form. Text-only outreach requires a fixed plan and never carries a CV.

With [separate approval](autopilot.md#tailor-each-application),
[tailoring](../jobhawk/tailor.py) compares document versions and prepares
any letter in memory before the runner reserves a pacing slot. Automatic
profile applications require tailoring. Library mode rebuilds the
attachment from the winner and never sends a file straight from the
folder. Unresolved requirements or failed document checks can stop a
job here without using a slot.

```mermaid
flowchart TD
  A["Eligible job"] --> B["Reserve shared pacing slot"]
  B --> C["Recheck posting and route"]
  C -->|PreflightHold| D["Recheck plan, files and ticket"]
  D -->|Release succeeds| E["Consider next distinct job"]
  D -->|No release| G["Keep the slot"]
  C -->|Proceed| F["One form or mail attempt"]
  C -->|Ordinary hold| G
  F --> G
```

[The pacing ledger](../jobhawk/engine.py) limits forms, CV emails and
outreach together to at most one action per rolling hour. Only an
explicit `PreflightHold` proves a posting or form failed before any
application claim, fill or mail handoff. The runner rechecks the active
plan, deadline and approved files, then releases only the matching
pending ticket under the pacing lock. A successful release lets the
runner try a different job in the same pass. It skips other links
with the same posting identity.

**When does an application count?**

A pacing ticket and an [application ledger](../jobhawk/ledger.py)
claim are separate records. Filling can disclose applicant data before
submission. The [one-use approval](../jobhawk/approval.py) checks the
posting and form again before submission.

| Route | Order after the pacing reservation | Evidence of success |
| --- | --- | --- |
| [Lever](../jobhawk/lever.py) | Fill, verify the snapshot, claim the application, submit | `submitted` requires a form receipt and a successful ledger update |
| [Other guest forms](../jobhawk/hosted.py) | Claim the application, fill, verify the snapshot, submit | Same confirmation rule as Lever |
| [CV email](autopilot.md#apply-by-email) | Verify the mail rule and file, claim the application, recheck and send | `sent` records connector success. The application stays unconfirmed |
| [Text-only outreach](autopilot.md#optional-employer-outreach) | Check the Lever posting and contact restrictions, then send the approved note | `sent` records outreach only. There is no application claim |

Guest forms, tailored Lever submissions and CV email share a lock with
plan changes and cancellation during final dispatch. Tailored delivery
rechecks the selected source and posting. Library mode also rechecks
the approved file list.

The runner records the observed result in the job row before finalizing
the pacing ticket. An ordinary `held` result after reservation consumes
the turn even if filling stopped before a claim. An attempt without a
reliable result is `uncertain`. It consumes the turn just like `submitted`
or `sent`. Check the portal or Sent and never retry automatically.
An unresolved pacing ticket blocks further recurring actions.

**What carries forward?**

The [private hold list](autopilot.md#when-one-job-is-blocked) retains up
to 200 summaries across passes. Entries expire after 30 days without an
update. A released ticket produces a `recheck` hold with waits of one
hour, then six hours, then 24 hours for later blockers. A `screen` hold points
to a failed eligibility check. A `review` hold calls for a manual check
of a possible attempt. A saved report can delay a rediscovered job.
It cannot supply a job, clear history or grant consent.

[Reports](../jobhawk/reports.py) save private JSON before optional CSV
or Excel exports and approved [Composio delivery](../jobhawk/delivery.py)
to email or Google Sheets. Profile and resume IDs, shared evidence counts
and the rolling hold list stay local. A report failure cannot start
another application.

## Salary estimates

[pay.py](../jobhawk/pay.py) matches the role and location against a
[local wage table](../jobhawk/examples/wages.json) or a user-supplied
market reference. The local CLI and Autopilot add estimates after job
ranking. Autopilot checks the complete approved plan while keeping salary
preferences out of its working copies for actions. The local report
retains the estimate. Shared digests and exports omit it.

## Research permissions

[Profile DNA](../jobhawk/dna.py) extracts evidence and transferable skills.
[Research planning](../jobhawk/context.py) can use a generic occupation for
a compound title. A search role never establishes employment. The
[research plan](profile-dna.md#what-a-research-plan-means) starts locally.
[Profile updates](../jobhawk/profiles.py) keep past responsibilities and
[hiring company needs](../jobhawk/companies.py) separate. Both can
suggest questions. Only details the applicant confirms can supplement
the CV in a [new draft](../jobhawk/draft.py) from `profile --review --draft`.
Changing an approved document requires fresh setup.

[Online research](autopilot.md#choose-research-sources) requires separate
approval of exact queries for past employers and prospective employers.
Without `research_providers`, only Exa discovery can offer Exa research.
An explicit ordered list selects Wikipedia, SearXNG or both for research,
independently of discovery. [Setup](../jobhawk/research_sources.py) shows
the exact topic for English Wikipedia and the full query for local
SearXNG when selected. Saved approvals bind requests to their purpose,
providers and order. The runner rechecks them. An old approval can't
authorize a new destination.

Each pass can try one topic per approved purpose. Hiring company lookups
also require a verified opening on a matching `prospect_boards` account.
Each request rechecks the active plan. [Provider errors and empty responses](profile-dna.md#when-a-lookup-has-no-results)
can move the topic to the next approved source. JobHawk never follows
result links. Cached context stays in the local profile, separate from CV
evidence. Reports show research progress. Snippets stay in the profile.

## What gets saved or sent

Follow the [manual upgrade](local.md#upgrading-to-jobhawk) at home and
beside each resume or configuration. [Storage checks](../jobhawk/storage.py)
refuse to open or create `.jobhawk` history while the corresponding
`.jobbird` path exists, even if both exist. JobHawk never moves, copies
or merges private records automatically.

| Boundary | What happens |
| --- | --- |
| [Resume builder](resume-builder.md) | No network or history. Only a local `--out` request saves a new file containing applicant details. No approval, profile or plan changes. |
| [Pay guidance](salary.md) | JobHawk automatically estimates a private range and suggested ask from reliable posted pay or government wage quartiles. Explicit amounts take priority. Pay preferences and suggestions stay out of remote queries, forms, email, Sheets, CSV files and workbooks. |
| Interview practice and pipeline | Reports run on demand. They write no profile, settings or application records. MCP accepts inline inputs for these tools. The chat host can retain what it receives. |
| Optional listings | Only local [feeds](../jobhawk/feeds.py) requests fetch Arbeitnow or Remotive, one batch per selected provider. Matching and age filters run locally. Requests carry no search terms or personal details. These listings stay outside Autopilot. |
| Timeline | The local [history command](next-steps.md#keep-a-private-timeline) stores anonymous stage changes separately. No background import. The application ledger and duplicate checks are independent. |
| Search history | [Selection](../jobhawk/search.py) stores keys for returned jobs in `.jobhawk/history.sqlite3` beside the resume or configuration for `search`, `discover` and `watch`. A failed report write rolls back. `scout` and `rank` skip history. Supplemental chat results need the host's own history. |
| Autopilot | Private settings, enrollment, pacing, Profile DNA, confirmed details and reports live in `~/.jobhawk/autopilot/`. See [data and controls](autopilot.md#data-and-controls) for what leaves the device. |
| Connected services | The host needs separate permission for [mail alerts](assistants.md#job-alerts-and-recruiter-emails), [application receipts](assistants.md#application-receipts) and [recurring inbox checks](#recurring-employer-replies). Only clean public posting links from alerts enter discovery. [Hunter](outreach.md) requires approval for each lookup. LinkedIn practice runs offline. |
| CV delivery | [Email applications](autopilot.md#apply-by-email) pass a temporary copy of the selected CV through Composio and the mail provider. Document contents and embedded metadata can leave the device. A text-only grant cannot authorize an attachment. |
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

An assistant with an authorized mailbox runs `applications --receipt-plan`
locally and searches the selected provider. The assistant verifies the
sender, incoming message and acknowledgment. It supplies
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

The [inbox schedule](autopilot.md#track-employer-replies) belongs to
the assistant host. The applicant chooses the accounts and separately
authorizes mailbox reads and updates to the connected log and ledger.
Cancel the schedule in the host. Neither `autopilot run` nor
`autopilot stop` controls it. Search, alert access and outbound mail permissions
cannot authorize this workflow.

1. For each approved Gmail or Outlook account, `autopilot inbox --plan`
   uses the [matcher](../jobhawk/inbox_match.py) to prepare a seven-day
   query and a private candidate list. Only the query goes to the mail
   provider. A reply can match an application up to 180 days old,
   including one already confirmed. Competing roles can prevent a match
   even when one is ineligible for updates.
2. The host verifies the sender, recipient and message. It passes the
   snapshot ID and verified event fields to `autopilot inbox --sync`
   over private standard input. Bodies, addresses, links and attachments
   stay out of the input. Use `--dry-run` to preview changes.
3. The [inbox writer](../jobhawk/inbox_sync.py) rechecks the log and
   search window before saving the outcome in Markdown and SQLite.
   Message digests prevent reuse. The ledger distinguishes submission
   evidence (`status`) from the latest reply (`outcome` and `outcome_at`).
   A rejection or interview request leaves the original attempt, company
   wait and duplicate block intact. No reply triggers an employer action.

## Check a change

Run the [project checks](../AGENTS.md#checks) with fictional data.
Use these tests to trace a decision across modules.

| Area | What the tests cover |
| --- | --- |
| Assistant access | [MCP tools and prompts](../tests/test_mcp.py), [host permissions](../tests/test_harness.py) and [downloadable templates](../tests/test_harness_files.py) |
| Search | [Title inference and aliases](../tests/test_resume.py), [source filtering](../tests/test_sources.py), [CLI and MCP results](../tests/test_open_search.py), [watch history and outages](../tests/test_watch.py) and [optional feeds](../tests/test_feeds.py) |
| Discovery order | [Preview and attribution](../tests/test_scout_preview.py), [setup permissions](../tests/test_discovery_setup.py), [directory rotation](../tests/test_directory.py) and [older plans and failures](../tests/test_pilot_search.py) |
| Offline review | [Resume export](../tests/test_cv_export.py), [form checklists](../tests/test_form_guide.py), [CLI and MCP access](../tests/test_guidance.py), [practice and trends](../tests/test_coach.py), [pipeline](../tests/test_pipeline.py) and [timeline](../tests/test_timeline.py) |
| Local evidence | [Saved profile refresh](../tests/test_profile_refresh.py), [research queries and caches](../tests/test_research_sources.py), [company permissions](../tests/test_companies.py) and [private pay estimates](../tests/test_pay.py) |
| Selection | [Profile ties and supporting evidence](../tests/test_profile_match.py), [library enrollment](../tests/test_auto_profile_journey.py), [resume scoring](../tests/test_resume_choice.py), [job order after selection](../tests/test_resume_runner.py) and [actual attachments](../tests/test_resume_journey.py) |
| Attempts | [Lever receipt](../tests/test_pilot_browser.py), [guest forms](../tests/test_guest_journey.py), [tailored uploads](../tests/test_tailored_journey.py), [CV email](../tests/test_mailapply.py) and [uncertain submissions](../tests/test_engine.py) |
| Holds | [Release before filling](../tests/test_preflight.py), [shared pacing](../tests/test_engine_pacing.py), [same-pass continuation](../tests/test_hold_journey.py), [interrupts and failed releases](../tests/test_pilot_continuity.py) and [delay on rediscovery](../tests/test_holds.py) |
| History | [Manual upgrade](../tests/test_upgrade.py), [log import](../tests/test_application_log.py), [receipt matching](../tests/test_mail_receipts.py) and [interrupted saves](../tests/test_receipts.py) |
| Replies | [Ambiguous roles](../tests/test_inbox_match.py), [snapshot checks and replay](../tests/test_inbox_sync.py) and [two-account workflow](../tests/test_inbox_workflow.py) |

Update this map and the [chat instructions](../skills/jobhawk/SKILL.md)
when a tool, source or permission changes.
