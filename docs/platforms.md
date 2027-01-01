# Search the open web

JobHawk can surface a job on a small company's website, a university
careers page, a public sector portal or a specialist board. A site does
not need a JobHawk integration to appear. The search index still has to
find the listing, and some pages are private, blocked, stale or missing.

## Start a broad search

Use [the chat instructions](../README.md#start-in-chat), ask a connected
assistant to use [`scout_jobs`](assistants.md#local-mcp-clients) or run
the following from a [local checkout](local.md).

```sh
python3 -m jobhawk scout "$HOME/Documents/resume.docx" --limit 10
```

By default, `scout` sends one generic role to [Exa](https://exa.ai/docs/get-started/exa-mcp).
It starts with a web query without a site filter, then makes targeted
searches for Greenhouse, Ashby, Lever, Workable, Workday and LinkedIn.
A full pass makes seven queries spaced seven seconds apart. Allow at
least 42 seconds plus network time. A rate limit stops subsequent index
queries. `coverage.web` reports the general search. Each targeted search
has its own status. Check `errors` for partial failures.

JobHawk considers up to ten results per query and keeps up to eight
distinct leads per source. It combines evidence from matching links before
[ranking by fit and effort](decision-tree.md). It keeps recognized job
IDs and skips ambiguous links that could merge different openings. If more than 50 qualify,
it trims the largest groups first. A domain or board identifier in the
company field is a clue. Confirm the employer, location, job ID and
deadline. Different links can describe the same job.

An indexed lead starts unverified. Ordinary search never opens a result
link automatically. Use the employer's own hiring page for confirmation.
For a mix of web results, remote jobs and LinkedIn hiring posts, use
[`watch --once`](assistants.md#repeat-a-search).

## Preview search sources

To find employers without a company list or Exa, try this from the
[downloaded folder](local.md#try-a-search). This local preview saves no
history, changes no [Autopilot plan](autopilot.md#choose-search-sources)
and never applies. MCP and `watch` keep their existing sources.

```sh
python3 -m jobhawk scout "path/to/resume.docx" --discover-companies
```

| Choose after the resume path | Sources in order |
| --- | --- |
| No option | Exa only, for the web and targeted searches above |
| `--discover-companies` | Directory, Himalayas, starter boards |
| `--no-exa` alone | Himalayas, starter boards |
| `--provider directory` | Directory and the public boards it selects |

`--discover-companies` is short for
`--provider directory --provider himalayas --provider boards`.
Adding `--no-exa` to the shortcut gives the same order. For a custom
order, use `--provider` once per source without either shortcut. Choose
from `exa`, `searxng`, `directory`, `himalayas` and `boards`. Put `boards`
last if included. Keep [saved results](#use-another-search-engine)
(`--index`) separate from all these options.

### How JobHawk finds companies

[Open Jobs Data](https://github.com/ConorsCode/open-jobs-data) publishes
a daily public directory with links to employer listings. It leans toward
tech jobs and can miss employers or include jobs that have closed.

1. JobHawk downloads the same [CSV](https://raw.githubusercontent.com/ConorsCode/open-jobs-data/main/data/jobs.csv)
   for everyone from `raw.githubusercontent.com`. It sends no search terms.
2. On your computer, it matches job titles to the role and its synonyms.
   It ranks distinct boards using the title match and skills shared with
   the title or department. A preview selects up to six top boards.
3. JobHawk uses public board IDs to request current listings from
   `boards-api.greenhouse.io`, `api.ashbyhq.com` or `api.lever.co`.
   It never opens the directory links. Only listings returned by the boards
   can appear as jobs from this step.

In `--json` output, check `directory.eligible` for the number of matching
boards and `directory.selected` for the IDs chosen this time. Selection doesn't
guarantee a successful read. [Autopilot can rotate through the list](autopilot.md#choose-search-sources).
The separate `boards` source uses the [six starter boards](autopilot.md#choose-search-sources)
in a preview, even if none match the directory.

### What other services receive

Exa (`mcp.exa.ai`) receives a generic role and standard search terms.
[Himalayas](https://himalayas.app) receives a generic role. Keep the
original Himalayas links and credit when sharing its remote leads. Check
each one manually. Discovery keeps your CV, skill list and contact details
local. Services can see your network address. Board requests can reveal
your interest in an employer.

For optional [SearXNG](https://docs.searxng.org/dev/search_api.html),
use your own instance at `http://127.0.0.1:8080/search`. Enable `json`
under `search.formats` in `settings.yml`. Review the upstream engines
that receive your generic role query and exclude Exa if you want to avoid it.

```sh
python3 -m jobhawk scout "path/to/resume.docx" \
  --provider searxng --provider directory --provider boards --json
```

### Read the results

Without [`--crawlee`](#verify-the-shortlist-with-crawlee), preview leads
stay unverified. With it, a complete source with a verified opening stops
the search. Otherwise JobHawk keeps earlier leads and tries the next
selected source, even after an empty result, partial response, failure
or rate limit. When the list runs out, the search ends. It never adds
another provider to fill a gap.

Check `coverage` and `errors` even if you see jobs. A failed directory
download can also show zero eligible boards. A preview exits successfully
with leads or a completed search with no matches. If no source completes
and there are no leads, it exits with code 1. Invalid input returns 2.

## Check recent listings

Use the local `feeds` command to try two more sources. Choose either
`--source` option or include both. In this example, keep listings dated
within seven days.

```sh
python3 -m jobhawk feeds "$HOME/Documents/resume.docx" --source arbeitnow --source remotive --max-age 7
```

- [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) collects
  jobs from employer boards. Its creation date may differ from the date
  on the employer's posting.
- [Remotive](https://github.com/remotive-com/remote-jobs-api) lists remote
  work. Its public results are delayed by 24 hours. Limit checks to
  four per day. Keep the Remotive credit and original listing link.
  Don't redistribute its listings to other job boards.

This command makes one request per selected source. Each site sees
your network request. Your role, search filters and resume stay on your
computer. JobHawk checks the returned batch locally. With an age limit,
listings without a usable date are left out. A missing match only tells
you about that batch. Choose an age of 1 to 365 UTC calendar days.
JobHawk alternates between the newest matches from each source and
ranks up to 50. It shows 10 by default. Use `--limit` for 1 to 50.
Check each source's status even when the other returns matches.

Look up the vacancy on the employer's site and
check location restrictions before you apply.

These sources are separate from `scout`, `watch` and Autopilot.
Running `feeds` never changes your schedule or submission permissions.

## Verify the shortlist with Crawlee

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[crawl,pdf]'
.venv/bin/jobhawk scout "$HOME/Documents/resume.pdf" --crawlee --json
```

For default `scout` or supplied results,
[Python Crawlee](https://crawlee.dev/python/api/class/BasicCrawler) runs a
local in-memory queue of up to six distinct employer boards, taking turns
between the supported providers. JobHawk builds the API URLs from
validated identifiers. The queue uses one worker, the existing bounded
HTTP reader, no proxy, no login and no automatic retries. It never opens
search-result links. No search history, browser or paid Apify service is
needed. Public index availability and provider limits still apply.

With a selected search order, JobHawk checks up to six boards for indexed
leads separately from the directory and starter boards. It reuses board
responses across steps in the same pass. A rate limit on a board service
stops new reads from that service for the pass.

A matching public posting replaces the snippet before ranking. A
different job code, ambiguous match, missing record or unavailable feed
leaves the lead unverified. When Workable publishes one row per city for
the same job code, JobHawk combines locations only if the title and
posting details agree. `boards.verified` counts matched postings
before the display limit. `boards.failed` counts unavailable board reads.
Neither count predicts the outcome of an application.

In the local applicant workflow, Workday has an additional check.
JobHawk validates the tenant and requisition in the public job URL and
requires a single, self-contained job description in the page's structured
data. Pages with multiple or linked records stay unverified.
Approving an email to one Workday employer lets JobHawk check that
employer's listings. Approving Workday forms also allows checks on
other Workday career sites. No check signs in. Missing or ambiguous
records stay unverified. If a posting lists a required applicant
location in its structured data, JobHawk leaves it for manual review,
even when the job is remote.

## What JobHawk can verify and submit

| Platform | What JobHawk can check | How to apply |
| --- | --- | --- |
| Other public sites | Review the link, employer and date. Supply visible form labels for an offline review. | Follow the employer's instructions yourself. |
| Greenhouse | Match a public posting. Use `prepare` for published questions and required uploads. | Use the hosted applicant form for supported jobs. Some employers request [identity verification](https://support.greenhouse.io/hc/en-us/articles/40497797083419-CLEAR-FAQ-for-candidates). The [submission API](https://developers.greenhouse.io/job-board.html) needs the employer's Job Board API key. |
| Ashby | Match a listed job in the [public feed](https://developers.ashbyhq.com/docs/public-job-posting-api). | Try the hosted application tab. Answer custom questions personally. [API submission](https://developers.ashbyhq.com/reference/applicationformsubmit) requires `candidatesWrite`. |
| Lever | Verify the global job ID and board. | [Assisted apply](assisted-apply.md) can submit compatible forms with per-job approval or one automatic run. [Autopilot](autopilot.md) can apply on a schedule after separate setup. |
| Workable | Check the employer slug and job code against the [published jobs feed](https://help.workable.com/hc/en-us/articles/115012771647-Using-the-Workable-API-to-create-a-careers-page). | Try the public form. Check [how employers handle automated applications](https://help.workable.com/hc/en-us/articles/35293126257815-Managing-AI-assisted-and-automated-job-applications). The [candidate creation endpoint](https://workable.readme.io/reference/job-candidates-create) requires `w_candidates`. |
| Workday | Check the exact employer tenant, requisition and location. Ordinary discovery returns leads. | Only verified guest forms can qualify. Some employers [require a candidate account](https://kb.wisconsin.edu/workday/152462). Complete those applications yourself. |
| LinkedIn | Find public indexed job links. The URL alone cannot verify Easy Apply availability. | Check manually or use a verified employer link. [LinkedIn](https://www.linkedin.com/help/linkedin/answer/a1341387) restricts unauthorized automation. [Apply Connect](https://learn.microsoft.com/en-us/linkedin/talent/apply-connect/apply-connect-overview) serves ATS partners. |

The `application` section gives a next step tailored to the provider.
`verify` means check the posting first. `manual` means use the employer's
instructions. `assisted` identifies a possible local browser workflow and
does not guarantee compatibility. `stop` flags closure or a firm conflict.
Searching or ranking never authorizes a submission. The applicant can
authorize a [single batch](assisted-apply.md#automatic-runs) or [recurring applications](autopilot.md).
Applicant forms use a fresh browser on the public site. No employer
credentials are needed. Sign-in, interactive verification, multi-step
forms and unsupported uploads require your attention. See [email applications](autopilot.md#apply-by-email)
when the employer accepts a CV by email.

[Autopilot tailoring](autopilot.md#tailor-each-application) can select a
CV for any of the five supported form routes. A generated DOCX letter
requires a dedicated compatible guest upload on Greenhouse, Ashby,
Workable or Workday. Lever receives the CV alone. A required unsupported
letter keeps the application on hold.

For authorized operators, the [employer API adapters](assisted-apply.md#employer-integrations)
support a limited set of Greenhouse, Ashby and Workable applications.
[Local history](assisted-apply.md#application-log) covers all six platforms.

## Use another search engine

A web-enabled assistant can supply public results from any site under
`web`. Use the optional platform keys when known. Keep only public
listing details. Save this example outside the repository as `index.json`.

```json
{
  "web": [
    {"title": "Data Analyst", "url": "https://museum.example/careers/data-analyst", "snippet": "SQL and Excel"}
  ],
  "greenhouse": [
    {"title": "Data Analyst", "url": "https://job-boards.greenhouse.io/example/jobs/123", "snippet": "SQL reporting"}
  ],
  "workable": [
    {"title": "Data Analyst", "url": "https://apply.workable.com/example/j/ABC123/"}
  ]
}
```

```sh
python3 -m jobhawk scout "$HOME/Documents/resume.docx" --index "$HOME/Documents/index.json" --json
```

These are fictional links. Use up to ten records per provider. Each needs
`title` and `url`. Optional strings are `snippet` and `published`.
Supported keys are `web`, `greenhouse`, `ashby`, `lever`, `workable`, `workday` and
`linkedin`. The JSON file limit is 512 KiB. With `--index` alone, the
comparison is offline. Adding `--crawlee` explicitly enables public board
checks while skipping Exa. With MCP, pass the same object as `index_hits`.
MCP does not expose the crawler or any submission action.

## Which crawler fits JobHawk?

| Tool | Where it helps | Decision |
| --- | --- | --- |
| [Crawlee for Python](https://github.com/apify/crawlee-python) | Queue public requests with per-run limits and a Python handler. | Used by `--crawlee`. Existing parsers already understand the structured job feeds. |
| [Crawl4AI](https://docs.crawl4ai.com/) | Extract Markdown or structured fields from permitted, unstructured career pages. | Consider for employers without usable feeds. The current search needs no HTML-to-Markdown service. |
| [Scrapy](https://docs.scrapy.org/en/latest/topics/autothrottle.html) | Large scheduled HTTP collections with per-site throttling. | Useful for a larger independent index. Six board checks fit the current queue. |
| [Spider](https://github.com/spider-rs/spider) | Run a dedicated Rust crawler. | Benchmark if profiling shows a need for a separate service. |
| [Firecrawl](https://docs.firecrawl.dev/contributing/self-host) | Share a self-hosted extraction API across applications. | Adds a Docker stack, storage and maintenance to a local CLI. |

None of these libraries grants permission to access an account or submit
a job application. A provider integration needs a supported submission
path, an exact job and document match, and a way to distinguish a receipt
from a timeout without retrying the same application.
