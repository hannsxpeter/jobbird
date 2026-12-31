# Find jobs on six hiring platforms

Use `scout` to search across employers without picking companies first.
It looks for your strongest inferred role on Greenhouse, Ashby, Lever,
Workable, Workday and LinkedIn. It ranks results by the same [fit and
effort rules](decision-tree.md) as the rest of Jobbird.

From the [local checkout](../README.md#run-a-local-search), run a search
or ask your assistant to use [`scout_jobs`](assistants.md#local-mcp-clients).

```sh
python3 -m jobbird scout ~/Documents/resume.docx --limit 10
```

The index receives a generic role and a fixed site filter. It gets no
resume, contact details or account credentials. One run makes up to six
public [Exa](https://exa.ai/docs/get-started/exa-mcp) queries seven seconds
apart. Allow at least 35 seconds for a full run. Rate limits stop further
queries. Inspect `coverage` and `errors` to distinguish a failed or skipped
source from a search that found no leads.

Jobbird considers up to eight distinct links per source before limiting
the ranked list. Index results can be stale, duplicated across different
sites or missing a region. A company label may be a board identifier.
Check the employer, job ID, deadline and location. For hiring posts as
well as listings, use [LinkedIn discovery](review.md#linkedin-without-email).

## Verify the shortlist with Crawlee

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[crawl,pdf]'
.venv/bin/jobbird scout ~/Documents/resume.pdf --crawlee --json
```

[Python Crawlee](https://crawlee.dev/python/api/class/BasicCrawler) runs a
local in-memory queue of up to six distinct employer boards, taking turns
between the supported providers. Jobbird builds the API URLs from
validated identifiers. The queue uses one worker, the existing bounded
HTTP reader, no proxy, no login and no automatic retries. It never opens
search-result links. No search history, browser or paid Apify service is
needed. Public index availability and provider limits still apply.

A matching public posting replaces the snippet before ranking. A
different job code, ambiguous match, missing record or unavailable feed
leaves the lead unverified. When Workable publishes one row per city for
the same job code, Jobbird combines locations only if the title and
posting details agree. `boards.verified` counts matched postings
before the display limit. `boards.failed` counts unavailable board reads.
Neither count predicts the outcome of an application.

## What happens on each platform

| Platform | What Jobbird can check | How to apply |
| --- | --- | --- |
| Greenhouse | Match a public posting. Use `prepare` for published questions and required uploads. | Review the hosted form yourself. The [submission API](https://developers.greenhouse.io/job-board.html) needs the employer's Job Board API key. |
| Ashby | Match a listed job in the [public feed](https://developers.ashbyhq.com/docs/public-job-posting-api). | Check custom questions in the application tab. [API submission](https://developers.ashbyhq.com/reference/applicationformsubmit) requires `candidatesWrite`. |
| Lever | Verify the global job ID and board. | [Assisted apply](assisted-apply.md) can submit compatible forms with per-job approval or one explicitly authorized automatic run. |
| Workable | Check the employer slug and job code against the [published jobs feed](https://help.workable.com/hc/en-us/articles/115012771647-Using-the-Workable-API-to-create-a-careers-page). | Complete screening questions in Workable. The [candidate creation endpoint](https://workable.readme.io/reference/job-candidates-create) requires `w_candidates`. |
| Workday | Find indexed job pages. Match the requisition and location on the employer site. | Use the employer's process. [Candidate Home](https://doc.workday.com/workday-education/en-us/course-manuals/recruiting-for-administrators/introduction-to-workday-recruiting.html?toc=1) can require a personal account. Verify imported work history. |
| LinkedIn | Find public indexed job links. The URL alone cannot verify Easy Apply availability. | Check manually or use a verified employer link. [LinkedIn](https://www.linkedin.com/help/linkedin/answer/a1341387) restricts unauthorized automation. [Apply Connect](https://learn.microsoft.com/en-us/linkedin/talent/apply-connect/apply-connect-overview) serves ATS partners. |

The `application` section gives a next step tailored to the provider.
`verify` means check the posting first. `manual` means use the employer's
instructions. `assisted` identifies a possible local Lever workflow and
does not guarantee compatibility. `stop` flags closure or a firm conflict.
Searching or ranking never authorizes a submission. The applicant can
opt in through [the local command](assisted-apply.md#automatic-runs).
For authorized operators, the [employer API adapters](assisted-apply.md#employer-integrations)
support a limited set of Greenhouse, Ashby and Workable applications.
[Local history](assisted-apply.md#application-log) covers all six platforms.

## Use another search engine

A web-enabled assistant can supply an object keyed by provider. Keep
only public listing details. Save outside the repository as `index.json`.

```json
{
  "greenhouse": [
    {"title": "Data Analyst", "url": "https://job-boards.greenhouse.io/example/jobs/123", "snippet": "SQL reporting"}
  ],
  "workable": [
    {"title": "Data Analyst", "url": "https://apply.workable.com/example/j/ABC123/"}
  ]
}
```

```sh
python3 -m jobbird scout ~/Documents/resume.docx --index ~/Documents/index.json --json
```

These are fictional links. Use up to ten records per provider. Each needs
`title` and `url`. Optional strings are `snippet` and `published`.
Supported keys are `greenhouse`, `ashby`, `lever`, `workable`, `workday` and
`linkedin`. The JSON file limit is 512 KiB. With `--index` alone, the
comparison is offline. Adding `--crawlee` explicitly enables public board
checks while skipping Exa. With MCP, pass the same object as `index_hits`.
MCP does not expose the crawler or any submission action.

## Which crawler fits Jobbird?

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
