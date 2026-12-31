# Jobbird architecture map

A resume gives Jobbird a starting role. Discovery is open to public sites.
Verification depends on evidence from the employer. A match can appear in
the shortlist even when the applicant needs to verify it and apply by hand.

```mermaid
flowchart TD
  R["Resume or short work history"] --> C["Assistant with Jobbird instructions"]
  R --> L["Local command line or MCP server"]
  C --> H["Assistant web search"]
  C -->|Optional local tools| L
  L --> I["Public web index and targeted queries"]
  L --> F["Job feeds and saved boards"]
  I --> V["Check posting identity and evidence"]
  F --> V
  H --> V
  V --> D["Rank by fit, effort and constraints"]
  D --> S["Shortlist with links and next steps"]
  S --> A["Applicant reviews a posting"]
  A --> M["Manual application or message"]
  A -->|Separate local command| P["Eligible Lever form"]
  P --> G["Approval or explicit automatic run"]
  G --> B["Duplicate and company checks"]
  B --> T["Submit and record outcome"]
```

The map shows decisions. Moving from a shortlist to an application requires
the applicant to start a separate workflow. No scheduler, search tool or
assistant prompt can authorize a submission. The map follows the job
seeker's route. [Employer API adapters](assisted-apply.md#employer-integrations)
for Greenhouse, Ashby and Workable require separate employer authorization.

## Choose a way in

- **Chat only.** The [portable skill](../skills/jobbird/SKILL.md) guides an
  assistant's own tools. It can try synonyms, regions and languages beyond
  the local role vocabulary. A chat attachment follows the host's data
  policies. A chat without web access or connected search can compare
  supplied jobs.
- **Local.** The [command line](../jobbird/cli.py) and optional
  [MCP server](../jobbird/mcp.py) share report functions. MCP lets a
  compatible assistant call local tools over standard input and output.
  [Setup and examples](assistants.md#local-mcp-clients) cover both a
  configured file and redacted text.

| Task | Local command after `jobbird` | MCP tool |
| --- | --- | --- |
| Broad search from a resume | `scout` | `scout_jobs` |
| Repeat searches and skip seen links | `watch` | `watch_jobs` runs one pass |
| Remote feed and approved alert links | `discover` | `discover_jobs` |
| Configured employer boards | `search` | `search_jobs` |
| Public LinkedIn jobs and hiring posts | `linkedin` | `linkedin_scout` |
| Compare supplied jobs offline | `rank` | `rank_jobs` |
| Check a link and application form | `inspect` | `inspect_job` |
| Review application materials | `prepare` | `prepare_application` |
| Test preferences offline | `autoresearch` | `autoresearch` |
| Fictional shortlist | `demo` | `demo_jobs` |

The four MCP prompts are `application_draft`, `cold_email`, `linkedin_lab`
and `hunter_contact`. They guide the assistant. The local commands
`linkedin-lab`, `hunter`, `apply` and `applications` have no MCP tool.

## How the parts connect

1. [Resume inference](../jobbird/resume.py) extracts generic titles and
   skills locally. The [public index client](../jobbird/webindex.py)
   builds queries from a supported title and fixed terms. It never sends
   the resume or follows a search result.
2. For `scout`, [hunt.report](../jobbird/hunt.py) calls
   [sources.find](../jobbird/sources.py) for a general web query plus six
   targeted queries. Supplied index results replace those queries. The
   optional Crawlee step checks matching records on four public board APIs.
   Other sites remain eligible for discovery. See [coverage](platforms.md).
3. For `watch`, [watch.combine](../jobbird/watch.py) adds public LinkedIn
   jobs, hiring posts and a general web query to [remote listings](../jobbird/discovery.py)
   and optional [alert matches](../jobbird/alerts.py). The module
   [scout.py](../jobbird/scout.py) handles the LinkedIn queries and this
   extra web query. It can use [Agent Reach](../jobbird/reach.py) on
   request. A failed source is visible in the report.
4. [Link handling](../jobbird/links.py) removes tracking parameters and
   preserves recognized posting IDs. [Review](../jobbird/review.py) and
   [shortlist ranking](../jobbird/shortlist.py) use the same link rules.
   An index snippet alone cannot confirm an opening. Different links can
   still describe the same vacancy.
5. [Priority](../jobbird/priority.py) combines [fit](../jobbird/fit.py),
   constraints, status and [route estimates](../jobbird/routes.py).
   [Form questions](../jobbird/forms.py) can change the estimated effort.
   [Preparation](../jobbird/preparation.py) helps check the applicant's
   evidence. See the [decision tree](decision-tree.md).

## What gets saved or sent

| Boundary | What happens |
| --- | --- |
| Search history | [Selection](../jobbird/search.py) stores keys for returned jobs in `.jobbird/history.sqlite3` beside the resume or configuration for `search`, `discover` and `watch`. A failed report write rolls back. `scout` and `rank` skip history. Supplemental chat results need the host's own history. |
| Connected services | The host reads [mail alerts](assistants.md#job-alerts-and-recruiter-emails) only on request. [Hunter](outreach.md) requires separate permission for a lookup. LinkedIn practice runs offline. |
| Applications | [Assisted apply](assisted-apply.md) uses the [local application workflow](../jobbird/apply.py). The separate [ledger](../jobbird/ledger.py) in `~/.jobbird/applications/` tracks attempts and manually recorded outcomes. It blocks repeat submissions and spaces applications to the same company by seven days by default. |

## Check a change

Run the [project checks](../AGENTS.md#checks) with fictional data.
[Interface tests](../tests/test_open_search.py) compare CLI, MCP and
review results. [Source tests](../tests/test_sources.py) cover filtering
and limits. [Watch tests](../tests/test_watch.py) cover repeated searches
and outages. Update this map and the [chat instructions](../skills/jobbird/SKILL.md)
when a tool, source or permission changes.
