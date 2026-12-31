# Review an opening before applying

JobHawk can tell you which terms it recognized, where the posting came from
and which questions an employer publishes. These review commands never
enter answers, upload files, submit applications or change a LinkedIn
account. For a separate, interactive application workflow, see
[assisted apply](assisted-apply.md).

## Start in chat

Attach the [skill](../skills/jobhawk/SKILL.md) and your resume. Try this prompt.

```text
Find five roles for me. Include public LinkedIn job and hiring-post leads.
Check the employer posting for each one. Separate required skills from
preferences and tell me what the application form asks for. Flag questions
only I can answer. Leave my email and LinkedIn account alone.
```

An assistant can use public search results, manually shared links and text,
or an authorized read-only connector. Ask it to compare the title, employer,
location and requisition ID before treating two links as the same job.

## What each source supports

| Source | What JobHawk can verify | Form coverage |
| --- | --- | --- |
| Greenhouse public job or embed link | Requests that posting ID through the [Job Board API](https://docs.greenhouse.io/job-board.html) | Public questions, control types, required flags and published consent requirements |
| Lever global and Ashby | Checks that the ID appears on the public employer board | Custom form questions need supplied labels |
| Workable | Matches the employer slug and code from `apply.workable.com/company/j/CODE/` against a public feed | Supplied labels only |
| Workday, SmartRecruiters, iCIMS, Lever EU | Identifies common provider URLs locally | Supplied labels only |
| LinkedIn jobs and hiring posts | Finds indexed leads and checks link type locally. Verify vacancies with employers | Supplied labels only, including questions you can see in Easy Apply |
| Other public HTTPS links | Identifies the host as unknown | Supplied labels only |

Use `decision.next_step` to see what to check or which route to take.
The [decision tree](decision-tree.md) explains how JobHawk estimates effort.
A board match means the provider returned the posting when checked. Check
the employer's deadline, location and eligibility rules. Later steps and
conditional questions can be invisible. **Unknown does not mean optional.**

## Inspect a link

From the checkout, use the `review_url` from a JobHawk result when present.
It points to a provider's job ID even if the usual link opens a custom
employer site. Use the regular posting link to read the job. Replace the
example URL with a public job link.

```sh
python3 -m jobhawk inspect "https://example.org/jobs/analyst" --resume "$HOME/Documents/resume.docx" --json
```

Only Greenhouse, Lever global, Ashby and supported Workable job IDs can
trigger network reads. JobHawk builds the API request itself. It never
opens the supplied URL. A bare LinkedIn or other unsupported
link produces `source: link_only`, with no evidence that the position is open.
Use a direct link with a unique path or a [recognized job ID](decision-tree.md).
JobHawk strips tracking parameters and rejects ambiguous identifiers.

With a resume, `skills.matched` lists terms in both sources and
`skills.not_seen` lists posting terms JobHawk didn't see in the resume.
Without a resume, `skills.terms` lists recognized posting terms. These are
literal matches against a [fixed vocabulary](../jobhawk/resume.py). Check
synonyms, negation, seniority and which terms are actually required.
Only claim experience you have. No tool here knows an employer's screening
logic or your likelihood of an interview.

### Read a form offline

For a dynamic site or later application step, save just the visible question
labels in a private `fields.json` file. Include the control type and required
flag only when shown. Here's a fictional example.

```json
[
  {"label": "Resume", "type": "file", "required": true},
  {"label": "Portfolio URL", "type": "url", "required": false},
  {"label": "Will you need visa sponsorship?", "type": "radio"},
  {"label": "Describe a project you led.", "type": "textarea", "required": true}
]
```

```sh
python3 -m jobhawk inspect "https://example.org/jobs/analyst" --resume "$HOME/Documents/resume.docx" \
  --text "$HOME/Documents/posting.txt" --fields "$HOME/Documents/fields.json"
```

Providing **either** `--text` or `--fields` switches the entire inspection
to offline mode. Use both to review the description and form together.
Never include answers, pasted form HTML, names, private links or hidden
controls. Use up to 100 fields with labels of at most 1,000 characters.
Allowed types are `text`, `textarea`, `file`, `select`, `radio`, `checkbox`,
`email`, `tel`, `url`, `number` and `date`. Unknown types should be omitted.
Posting text must be UTF-8, up to 100,000 characters. Each input file
for text, fields or saved leads has a 512 KiB limit.

The example has two required questions, one optional question and one
unspecified flag. Greenhouse can offer file upload or pasted text for
a single question. JobHawk counts that question once. Treat classifications
as suggestions. Read the actual wording before making decisions about
work authorization, compensation, consent and voluntary disclosures.

### Work through a longer form

For `inspect` and `prepare`, add the page and entry number when you
know them. Two fields both called “Start date” can belong to different
jobs. These fictional rows help JobHawk keep them apart.

```json
[
  {"label": "Start date", "page": 2, "section": "employment", "repeat": 1, "required": true, "answered": true},
  {"label": "Start date", "page": 2, "section": "employment", "repeat": 2, "required": true, "answered": false},
  {"label": "Degree", "page": 3, "section": "education", "repeat": 1, "changed": true}
]
```

Use `page` and `repeat` numbers from 1 to 100. Set `section` to
`employment` or `education`. Mark a blank with `answered: false` and an
edit since your last review with `changed: true`. Omit flags when you
don't know. Never include the answer itself.

Use the checklist to look up the second start date and review the changed
degree field before you continue. JobHawk cannot see later pages, confirm
that an answer is correct or automatically detect edits to a live form.
Use only the basic labels, types and required flags for ranking jobs
or rehearsing LinkedIn questions.

## LinkedIn without email

```sh
python3 -m jobhawk linkedin "$HOME/Documents/resume.docx"
```

Your resume is the only input. JobHawk picks its strongest recognized role
and searches the public web for LinkedIn job listings and hiring posts.
It sends that generic title in two queries to
[Exa's hosted web search](https://exa.ai/docs/get-started/exa-mcp). There is
a seven-second pause between searches. No LinkedIn credentials, API key,
email, company list or pasted links are required. The command never
opens returned URLs, reads a private feed or operates a LinkedIn account.

You get two groups of **unverified leads**. Each search requests up to ten
results. The default displays up to five per group. Change that with
`--limit`. Within each group, JobHawk merges repeated IDs and sorts by
[priority, fit and effort](decision-tree.md), then matching skills
and publication date. Each group has its own ranks. Snippets can omit requirements.
The command filters obvious job seekers, advice, closed roles and dates
outside the last 30 days. It can use an activity ID to reject an old post
when the published date is missing. An unknown date stays unknown.

**Check the employer page before relying on a lead.** Public indexes can
miss private or recent posts and include expired jobs. Use the chat skill
to check employer pages and search other titles or regions.

To rehearse Easy Apply or draft one message for a lead, use the
[experimental LinkedIn lab](outreach.md#linkedin-lab). It stays offline.
You control any real submission or message.

### Agent Reach

If [Agent Reach](https://github.com/Panniantong/Agent-Reach) is already
installed, you can choose it for public search. JobHawk also works without
it. Run `agent-reach channels` to check that your version offers LinkedIn
`jobs` with the `public-web` backend and `web search` with `exa`. We
tested the local CLI format in version 1.6.1.

```sh
python3 -m jobhawk linkedin resume.txt --agent-reach
python3 -m jobhawk watch resume.txt --agent-reach --once
jobhawk-mcp --resume resume.txt --agent-reach
```

JobHawk uses the `agent-reach` executable on your PATH. Use a trusted local
installation. For a data analyst, the two fixed searches are equivalent to
the following commands. JobHawk supplies the inferred role automatically.
For `watch`, a third search uses the same public web backend with the
generic role and `job opening`, without a site filter.

```sh
agent-reach linkedin jobs "Data Analyst" --backend public-web --limit 10
agent-reach web search 'site:linkedin.com/posts "Data Analyst" "hiring"' --backend exa --limit 10
```

The [job channel](https://github.com/Panniantong/Agent-Reach/blob/6b0b283ef90c6078ba1e49d84bfd8b1b24b05722/agent_reach/channels/linkedin.py)
covers listings. The separate web query looks for hiring posts.
[Public search](https://github.com/Panniantong/Agent-Reach/blob/6b0b283ef90c6078ba1e49d84bfd8b1b24b05722/agent_reach/runtime/public_web.py)
routes through the [web channel](https://github.com/Panniantong/Agent-Reach/blob/6b0b283ef90c6078ba1e49d84bfd8b1b24b05722/agent_reach/channels/web.py).
Both paths rely on Exa. They share its coverage limits. Never use Agent
Reach to retry a throttled search. JobHawk does not ask for a login,
visit a result, use a browser session, install tools or contact anyone.

Only a generic role goes into the search. JobHawk reads version 1 JSON,
uses titles, URLs, snippets and dates for local filtering and ignores raw
metadata. Results remain unverified. The CLI reports `source: agent_reach`
for `linkedin` and `linkedin_source: agent_reach` for `watch`. A missing
executable, rate limit or incompatible response can leave a search failed
or skipped. Check `job` and `post` coverage, plus `web` for watch. Watch can still return jobs from
other sources. Remove the flag to restore the default on your next run.

With MCP the server owner controls the option at startup. Supplied
`index_hits`, `saved` or `offline` requests stay offline. On the CLI, choose
either `--agent-reach` or an offline mode. Use the employer's verified
posting to [prepare the application](applications.md#try-the-review).

### Read a partial search

With `--json`, `coverage.job` and `coverage.post` each show a `status` and
the number `accepted` before the display limit. An `ok` with zero accepted
means none of those results qualified. A `failed` or `rate_limited` search
leaves a gap. A rate limit stops further requests and marks any remaining
search `skipped`. JobHawk keeps earlier matches. A web-enabled assistant can
search for the missing category independently. No results are stored.

### Work offline

Use `python3 -m jobhawk linkedin resume.txt --offline` to prepare links for
job, hiring post and people searches without contacting Exa. The previous
saved-link workflow also runs entirely offline.

To compare leads locally, save public links and optional public posting text
in a private `saved.json` file. These IDs are fictional.

```json
[
  {"url": "https://www.linkedin.com/jobs/view/1234567890/", "text": "Data analyst. SQL and Power BI."},
  {"url": "https://www.linkedin.com/feed/update/urn:li:activity:1234567890123456789/", "text": "Hiring a reporting analyst. Excel and SQL."}
]
```

```sh
python3 -m jobhawk linkedin "$HOME/Documents/resume.docx" --saved "$HOME/Documents/saved.json" --json
```

Use up to 25 entries. JobHawk strips tracking parameters, merges repeated IDs
within the same kind of lead and ranks by the same decision rules. Duplicate
descriptions contribute distinct terms once. If no title can be inferred,
JobHawk still compares saved leads and returns an empty search list. URLs alone
cannot establish fit. Keep the employer's original posting as the final
source. Never store a profile, message, connection list or signed link in
this file. See [LinkedIn's automation policy](https://www.linkedin.com/help/linkedin/answer/a1341543).

## Use local MCP

After [connecting JobHawk](assistants.md#local-mcp-clients), call
`linkedin_scout` with `{}` to use the resume configured at startup, or pass
`resume_text` with a role and skills. This runs both searches by default.
Set `offline` to true for search links or pass `saved` in the format above
for offline comparison. `discover_jobs` includes `linkedin_searches` as a
convenience. Call `linkedin_scout` to retrieve the leads.

A host with its own web search can instead pass up to 30 results as
`index_hits`. Each object must have a public `url` and `title`. Optionally
include `snippet` and `published` (ISO date or timestamp), all strings.
JobHawk ranks those results locally without contacting Exa. Don't combine
this option with `saved` or `offline`. Only pass public listing information.

Call `inspect_job` with a public `url`, optional `resume_text` and optional
`job_text` or `fields`. The last two switch to offline mode. This example
runs without any network request.

```json
{
  "url": "https://www.linkedin.com/jobs/view/1234567890/",
  "resume_text": "Data Analyst. SQL, Excel.",
  "job_text": "SQL, Power BI",
  "fields": [{"label": "Resume", "required": true, "type": "file"}]
}
```

Both commands leave search history untouched. Exit code 0 means the
requested analysis ran or at least one index search succeeded. Check
`coverage` and `errors` for gaps even on success. Total search failure,
board or metadata errors return 1. Invalid input returns 2. MCP reports
nonzero exits with `isError`. Tool arguments and results follow the host's data policy.
