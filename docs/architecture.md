# JobHawk architecture map

A CV starts two connected paths. Profile DNA helps the applicant recover
missing examples. Search finds jobs and checks the approved version of the CV
against each opening. The applicant controls what can leave the computer.

```mermaid
flowchart TD
  CV["CV or profile export"] --> P["Profile DNA by role"]
  CV --> Q["Search approved sources"]
  U["Applicant setup"] -->|Choose role, files and sources| Q
  P --> X["Past employers and responsibilities"]
  U -->|Approve exact history queries| X
  X --> E["Questions about missing experience"]
  P --> E
  E -->|Applicant confirms| W["New CV draft"]
  W -->|Review new version| U
  CV -->|Local matching only| B["Extra leads ranked by fit and effort"]
  U -->|One request per source| Z["Arbeitnow or Remotive listings"]
  Z --> B
  B --> Y["Applicant checks the employer and decides"]
  Q --> V["Check employer posting"]
  V --> T["Hiring company and current needs"]
  U -->|Approve exact employer queries| T
  T --> N["Private profile notes"]
  N -->|Questions for the applicant| E
  N -->|Progress only| R
  V --> F["Fit, effort and eligibility"]
  P --> F
  F --> A["Screening outlook and ATS checks"]
  A -->|Evidence gap| E
  A --> M["Manual review or hold"]
  Q -->|Himalayas leads| M
  A -->|Eligible| G["Check consent and history"]
  U -->|Separate permissions| G
  G --> H["Reserve one shared hourly slot"]
  H -->|Form| L["Check guest form and receipt"]
  H -->|Mail| O["Email a CV or send a text introduction"]
  M --> R["Local run report"]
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
| Review application materials | `prepare` | `prepare_application` |
| Practice for an interview | `practice` | `practice_interview` uses supplied text |
| Review application stages | `pipeline` | `review_pipeline` uses anonymous rows |
| Test preferences offline | `autoresearch` | `autoresearch` |
| Fictional shortlist | `demo` | `demo_jobs` |

The four MCP prompts are `application_draft`, `cold_email`, `linkedin_lab`
and `hunter_contact`. They guide the assistant. The local commands
`autopilot`, `linkedin-lab`, `hunter`, `apply`, `applications`, `feeds`
and `timeline` have no MCP tool. File comparisons also stay local.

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
`scout --no-exa` or `scout --provider`. It validates the selection before
reading the CV. It cannot combine those flags with `--index`.

Only [local Autopilot setup](autopilot.md#choose-search-sources) can enroll
an ordered `search_providers` list and pin direct board IDs in
`fallback_boards`. Older plans without the list keep the Exa search path.
`scout`, `watch`, chat and MCP do not inherit the plan.

For a plan with that list, [the runner](../jobhawk/pilot.py) passes
`providers`, `board_ids` and an `active` callback to [hunt.report](../jobhawk/hunt.py).
It calls `routing.validate` before any I/O. The internal result uses
`source="fallback"` and records `coverage` by provider. An Exa HTTP 429
marks Exa as `rate_limited` even if it returned some leads. Supplied hits
never trigger fallback, online research or applications.

Exa and local SearXNG search by generic role. SearXNG forwards queries
to the engines its operator selects. [Himalayas](https://himalayas.app) links stay
manual. Incomplete searches and searches without verified matches retain
their leads and continue in order. The final optional `boards` step reads
the approved public feeds directly, even without Crawlee. Verifying
indexed leads on canonical boards and approved Workday tenants is separate.
Neither a lead nor a provider choice authorizes an application or research.

## From a profile to an outcome

1. [Local setup](../jobhawk/plans.py) validates the plan and files and obtains
   separate terminal consent for applications, outreach, research and each
   report destination. A transaction reserves a due pass before any search.
2. [Profile DNA](../jobhawk/dna.py) extracts evidence and transferable skills.
   [Context](../jobhawk/context.py) proposes public topics. [Profile updates](../jobhawk/profiles.py)
   use [separate company research](../jobhawk/companies.py) to ask about
   previous responsibilities and identify the hiring team's needs. Each pass
   uses local information first. Public research requires Exa and separate
   approval of the exact queries during setup. Public information never
   fills an evidence gap by itself. Only confirmed details can enter a
   [new draft](../jobhawk/draft.py).
3. [Suitability](../jobhawk/suitability.py) and [ATS checks](../jobhawk/ats.py)
   compare the posting to the CV. A blocking gap holds the application.
   New facts can explain a gap. Changing the authorized document requires setup.
4. [Autopilot](../jobhawk/pilot.py) runs the approved search, then checks the
   plan, role, location, route and application log. [The engine](../jobhawk/engine.py)
   reserves a durable shared slot before any employer action. The
   [approval workflow](../jobhawk/approval.py) rechecks a one-use authorization
   and the listing for [Lever](../jobhawk/lever.py) or the other
   [hosted forms](../jobhawk/hosted.py). An exact mail rule can select
   [CV delivery](../jobhawk/mailapply.py) or text-only outreach instead.
   For new guest routes and CV emails, final dispatch shares a lock
   with plan changes and cancellation. A send receipt and a confirmed
   form submission have distinct outcomes.
5. [Reports](../jobhawk/reports.py) export the local record before optional
   [Composio delivery](../jobhawk/delivery.py). A report failure cannot start
   another application. [The offline journey](../tests/test_pilot_browser.py)
   exercises a fictional DOCX through the real scheduler, crawler, browser and ledger.
   [Guest form tests](../tests/test_guest_journey.py) check the other four
   providers through the same workflow and a second pass. [Mail tests](../tests/test_mailapply.py)
   intercept the connector and verify the exact attachment and recipient.

## What gets saved or sent

The [manual upgrade](local.md#upgrading-to-jobhawk) preserves the original
ledger and each local search history. If the previous data path exists
beside the target, JobHawk refuses to open or create that history. It
never combines the two directories.

| Boundary | What happens |
| --- | --- |
| Interview practice and pipeline | The new reports are computed on demand. They write no profile, settings or application records. MCP accepts inline inputs for these tools. The chat host can retain what it receives. |
| Optional listings | [Feeds](../jobhawk/feeds.py) fetches one batch per selected provider. Role matching and age filters run locally. No feed request carries a CV, a role or personal details. |
| Timeline | The local [history command](next-steps.md#keep-a-private-timeline) stores anonymous stage changes separately. No background import. The application ledger and duplicate checks are independent. |
| Search history | [Selection](../jobhawk/search.py) stores keys for returned jobs in `.jobhawk/history.sqlite3` beside the resume or configuration for `search`, `discover` and `watch`. A failed report write rolls back. `scout` and `rank` skip history. Supplemental chat results need the host's own history. |
| Autopilot | Private settings, enrollment, pacing, Profile DNA, confirmed details and reports live in `~/.jobhawk/autopilot/`. See [data and controls](autopilot.md#data-and-controls) for what leaves the device. |
| Connected services | The host reads [mail alerts](assistants.md#job-alerts-and-recruiter-emails) only on request. [Hunter](outreach.md) requires separate permission for a lookup. LinkedIn practice runs offline. |
| Applications | [Assisted apply](assisted-apply.md) uses the [local application workflow](../jobhawk/apply.py). The separate [ledger](../jobhawk/ledger.py) in `~/.jobhawk/applications/` tracks attempts and manually recorded outcomes. It blocks repeat submissions and spaces applications to the same company by seven days by default. |

## Check a change

Run the [project checks](../AGENTS.md#checks) with fictional data.
[Preview tests](../tests/test_scout_preview.py) check source selection,
status handling and feed credit. [Interface tests](../tests/test_open_search.py)
compare CLI, MCP and review results. [Source tests](../tests/test_sources.py) cover filtering
and limits. [Watch tests](../tests/test_watch.py) cover repeated searches
and outages. Update this map and the [chat instructions](../skills/jobhawk/SKILL.md)
when a tool, source or permission changes.
