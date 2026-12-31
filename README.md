<p align="center">
  <img src="docs/brand/banner.png" alt="Jobbird. A job scout for any AI assistant." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml"><img src="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-0078BF" alt="AGPL version 3 only"></a>
  <a href="#run-a-local-search"><img src="https://img.shields.io/badge/python-3.11%2B-24242C" alt="Python 3.11 or later"></a>
  <a href="docs/assistants.md"><img src="https://img.shields.io/badge/MCP-stdio-0078BF" alt="Optional MCP over stdio"></a>
</p>

**Give Jobbird your resume. Get five jobs worth a closer look.**

Jobbird picks out the work you've done, searches across employers and
ranks openings by fit and application effort. Each result recommends a
next step. You can start without a company list, a
target title or a configuration file. You decide where to apply.

[Start in chat](#start-in-chat) · [Run locally](#run-a-local-search) · [Run automatically](#run-automatically) · [Check an application](docs/review.md) · [LinkedIn](docs/review.md#linkedin-without-email) · [Hunter and LinkedIn lab](docs/outreach.md) · [Alerts](docs/assistants.md#job-alerts-and-recruiter-emails) · [Applications](docs/applications.md) · [Assisted apply](docs/assisted-apply.md) · [Cold emails](docs/cold-email.md) · [Autoresearch](#test-your-preferences) · [Use MCP](docs/assistants.md#local-mcp-clients)

## Start in chat

Download [Jobbird's instructions](https://github.com/hannsxpeter/jobbird/releases/latest/download/SKILL.md) once.
Attach them with your resume to ChatGPT, Claude or another assistant that can read files and search the web.
Or [copy the instructions](skills/jobbird/SKILL.md) into your chat. Then ask one question.

```text
Find jobs for me using my resume. Choose the roles and companies yourself.
Rank five openings by fit and application effort. Show the best route,
the time estimate and one thing I should check. Don't apply or contact anyone.
```

Jobbird also looks for **LinkedIn job listings and hiring posts** in public
web search results. No LinkedIn sign-in, company list or pasted links required.
It checks promising leads against employer sites when browsing is available.

Want your job alerts included? Add **"Check my Gmail job alerts from the
last 14 days too."** Swap Gmail for Outlook or another connected mail tool.
Jobbird checks leads against public vacancies. It leaves your mail alone
unless you ask for a search.

[Download the skill ZIP](https://github.com/hannsxpeter/jobbird/releases/latest/download/jobbird-skill.zip) · [Get Jobbird with Voiceprint](https://github.com/hannsxpeter/jobbird/releases/latest/download/jobbird-writing-pack.zip)

### Check the job before you apply

- **Is it worth your time?** Jobbird uses the [decision tree](docs/decision-tree.md)
  to compare accepted routes, estimate the work and prioritize your shortlist.
  Unverified listings and hidden requirements get a specific check first.
- **ATS and skills.** Compare your resume with the posting. See which skills
  appear in both and which terms deserve a second look.
- **Forms.** Preview required documents, screening questions and consent
  fields on supported Greenhouse forms. On other sites, provide visible
  question labels. Jobbird leaves every answer to you.
- **LinkedIn without email.** Find job listings and posts from hiring teams
  separately. Check which resume skills appear in each result. Public indexes
  can miss openings or show old posts, so check the employer's listing.

[See what each job board supports](docs/review.md) · [Read the open-source research](docs/research.md#ats-forms-and-linkedin-research)

### Choose a way to reach out

Ask in ChatGPT, Claude or another assistant with the [Jobbird skill](skills/jobbird/SKILL.md).

> Draft a LinkedIn message for the best verified opening. Use the hiring
> team's post and one example from my resume. Leave it here for review.

> Check whether my Hunter connection can find a work email for Jo Lane
> at northwind.example. Show me the inputs and credit cost first.

The **[experimental LinkedIn lab](docs/outreach.md#linkedin-lab)** rehearses
Easy Apply and drafts a message offline. You send or submit personally.
Unauthorized automation can lead to [account restrictions](https://www.linkedin.com/help/linkedin/answer/a1339697),
including permanent restrictions after repeated violations.

**[Hunter](docs/outreach.md#hunter-in-chat)** can find one work address,
check an existing one or report a company's email format, depending on
the tools your assistant has. The standard ChatGPT plugin supports
verification and counts. Finder and Domain Search need the full Hunter
MCP connection or another connector with those tools.

### What a match looks like

> **Data Analyst at Example Works** · Remote within Canada · Fictional example
>
> **Worth investing** · Strong fit · High effort · About 25 minutes
>
> **Best route** · The employer requires a form and a cover letter.
> The hiring manager's email is for questions.
>
> You built a weekly SQL report for store managers. This team needs someone
> to own its retail dashboard and explain changes to regional leads.
> The listing asks for Power BI. Your resume mentions Tableau, so check
> whether they accept experience with a different tool.

The [writing pack](docs/assistants.md#companion-skills) includes Voiceprint,
which combines Authenticity Check and Humanizer. It can edit the reasons for
a match while leaving the job details, your resume and the ranking intact.

### Prepare an application

```text
Prepare my application for the best verified match. Show which duties my
resume supports, what needs checking and which lines to revise. Draft a
cover letter if the employer wants one. Leave submission to me.
```

Jobbird checks required questions, points to resume lines and flags claims
in a letter that need confirmation. Your assistant writes the drafts in
chat. You review and submit on the employer's site.

[What gets a resume and letter noticed?](docs/applications.md) · [See an example](docs/applications.md#one-vacancy-two-documents)

### Apply with approval or opt in to one automatic run

Run this optional command yourself from a [local checkout](#run-a-local-search).
Use the verified Lever link from your shortlist. The example below uses a fictional opening.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[apply]'
.venv/bin/python -m playwright install chromium
.venv/bin/jobbird apply ~/Documents/resume.pdf "https://jobs.lever.co/fictional/01234567-89ab-cdef-0123-456789abcdef"
```

Jobbird suggests contact details from your resume. Check them, then give
permission to enter them and attach the file. **The site can receive data
during filling.** Complete other questions and review the whole form in
the browser. **By default, Jobbird asks again before sending each application.**

To let Jobbird find and submit up to three strong matches on supported
Lever forms, install the crawler and opt in from a private terminal.

```sh
.venv/bin/python -m pip install '.[apply,crawl]'
.venv/bin/jobbird apply ~/Documents/resume.pdf --auto-submit --scout
.venv/bin/jobbird applications
```

You see the exact jobs, details and file before authorizing one 15-minute
run. Jobbird then sends eligible applications without further prompts.
It leaves questions, signatures and consent to you. Chat, MCP and scheduled
searches cannot grant permission.

**Duplicate protection** keeps the same job blocked and spaces different
jobs at the same company seven days apart by default. Use `--cooldown-days`
to set the wait for a new attempt. Record outside applications locally with
`jobbird applications --record URL`.

[Automatic runs, employer API access, application log and limits](docs/assisted-apply.md)

### Write a cold email for one opening

Ask your assistant after reviewing the shortlist.

```text
Draft a cold email for the strongest verified opening. Find one detail
about the team's work, connect it to something I've done, and ask one
question that person can answer. Show the sources below the draft.
```

Jobbird asks the assistant to rewrite a note if another employer could
receive it after a name swap. Missing evidence or a request for no contact
stops the draft. See [two examples and the research](docs/cold-email.md).
Drafts stay in chat. The CLI finds jobs and never writes or sends emails.

## Run a local search

Use Python 3.11 or later. No model account or API key is required.

```sh
git clone https://github.com/hannsxpeter/jobbird.git
cd jobbird
python3 -m jobbird discover ~/Documents/resume.docx --limit 5
```

Text, Markdown and DOCX work with the standard library. For a PDF with a
text layer, install the PDF reader in a virtual environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[pdf]'
.venv/bin/jobbird discover ~/Documents/resume.pdf --limit 5
```

On Windows use `py -3` for `python3` and `.venv\Scripts\jobbird.exe`
for the installed command. For an offline preview, run `python3 -m jobbird demo`.

To find postings on Greenhouse, Ashby, Lever, Workable, Workday and
LinkedIn, run `scout` with your resume. No list of employers is needed.

```sh
python3 -m jobbird scout ~/Documents/resume.docx --limit 10
```

For optional local verification, install `.[crawl]` and add `--crawlee`.
Jobbird checks up to six public boards and ranks matches by fit and
effort. [See the coverage and application options for each platform](docs/platforms.md).
Search never submits an application.

To find LinkedIn jobs and hiring posts, run the first command with just
your resume. To inspect one opening, use its public URL or `review_url`
in the second command.

```sh
python3 -m jobbird linkedin ~/Documents/resume.docx
python3 -m jobbird inspect "https://job-boards.greenhouse.io/example/jobs/123" --resume ~/Documents/resume.docx
```

The MCP equivalents are [`linkedin_scout` and `inspect_job`](docs/review.md#use-local-mcp).

To review materials for a role, replace the example URL with the employer
link from your shortlist. Omit `--letter` if you haven't written one.

```sh
python3 -m jobbird prepare resume.txt "https://example.org/jobs/analyst" --letter letter.md
```

[Review a posting offline](docs/applications.md#try-the-review) or use
[Agent Reach](docs/review.md#agent-reach) for LinkedIn listings and hiring
posts with `python3 -m jobbird linkedin resume.txt --agent-reach`.

## Run automatically

Give a scheduling assistant the [Jobbird skill](skills/jobbird/SKILL.md)
and a resume it can still access on future runs. Try this request.

```text
Every morning at 8 AM local time, find up to five new openings that fit
my resume. Include public LinkedIn jobs and hiring posts. Verify openings
with employers, rank by fit and effort, and tell me what to do next.
Flag incomplete searches. Never apply or contact anyone.
```

For a local search that repeats without a chat assistant, run this from
the checkout.

```sh
python3 -m jobbird watch ~/Documents/resume.docx
```

The first check starts immediately. Jobbird waits 24 hours after each pass
and rereads the resume on the next one. Keep the process running. Press
Ctrl+C to stop. Results go to the terminal. No one receives an email.

Use [`watch --once` or `watch_jobs`](docs/assistants.md#repeat-a-search)
for a fixed time of day, delivery through a host or runs after a restart.
The host sets the schedule. Watch returns up to five unseen results by
default and reports unavailable sources even when there are no matches.

## Test your preferences

Would you spend four more minutes applying for a job that matches two more
skills? Jobbird can test that tradeoff against your past choices. It can
also compare three ways to open a cold email. Try both with fictional data.

```sh
python3 -m jobbird autoresearch --demo
```

Inspired by [Karpathy's autoresearch](https://github.com/karpathy/autoresearch),
Jobbird tests one change at a time and checks the winner against choices
it held back. The experiment runs offline. It measures your preferences
and leaves the default search alone. [Collect five choices and try it](program.md).

## Choose your coverage

| Where you run it | What it searches |
| --- | --- |
| [Web-enabled assistant](docs/assistants.md) | Employer career pages, public job boards and indexed LinkedIn jobs and posts. Includes on-site, hybrid and remote roles. Optional connected mail provides leads. |
| `jobbird discover` or `discover_jobs` over [MCP](docs/assistants.md#local-mcp-clients) | Remote openings across employers from [Himalayas](https://himalayas.app), plus any supported [public links from alerts](docs/assistants.md#job-alerts-and-recruiter-emails). |
| [`jobbird scout` or `scout_jobs`](docs/platforms.md) | Find and rank indexed openings across six platforms. The optional local Crawlee queue verifies public board records on four of them. |
| [`jobbird linkedin` or `linkedin_scout`](docs/review.md#linkedin-without-email) | LinkedIn jobs and hiring posts via Exa, directly or through [Agent Reach](docs/review.md#agent-reach). Public search is rate limited. |
| `jobbird watch` or `watch_jobs` | One ranked list of unseen remote openings, LinkedIn job listings, hiring posts and optional public alert links. |
| `jobbird search` or `search_jobs` | [Your saved employer boards](docs/boards.md) on Greenhouse, Lever and Ashby. |
| Chat without tools | Compare a report from `python3 -m jobbird discover resume.txt --json` or pasted postings. Live searches require a source of current listings. |

The CLI compares work examples, titles and skills using
[English matching rules](jobbird/fit.py). Keyword counts help break ties.
Web search can cover other titles and languages. Check
each listing's location and work requirements. Remote jobs can be restricted
to a single country.

For `discover` or `search`, add `--new` to skip jobs you've seen. Only
returned roles count as seen. A new result can be an older posting.
[See the ranking and history rules](docs/boards.md).

Already have listings from different sources? Use
[`jobbird rank` or `rank_jobs`](docs/decision-tree.md#rank-a-supplied-shortlist)
to compare them offline, including different application routes for one job.

## What stays private

Local discovery reads your file on your machine. It sends generic role
titles to Himalayas and, if you include public alert links, employer board
identifiers to the relevant providers. It stores returned posting IDs and
links in `.jobbird/` alongside the input. Keep resumes and reports outside
this checkout. Files shared with a chat follow that service's data policies.

The `scout` command sends a generic role and six fixed site filters to
Exa. Use `--index` to supply saved results instead. Only `--crawlee` adds
public board checks to `scout`. These use employer identifiers and keep
the queue in memory.

The `linkedin` command sends one inferred job title to [Exa](https://exa.ai/docs/get-started/exa-mcp)
in two public searches. The resume and skill comparison stay local. These
searches write no history in `linkedin`. Use `--offline` to generate
search links only. Watch uses both discovery and Exa, and remembers the
links it returns in the same local history as discovery.

The LinkedIn lab runs offline. Hunter lookups are separate and optional.
After you approve a lookup, the connected service receives only the
requested work identity, company domain or address. Hunter may charge
credits and save or update leads. [Check the effects first](docs/outreach.md#hunter-in-chat).

Searches never apply or send mail. The optional [apply command](docs/assisted-apply.md)
can share your approved details and file through a supported Lever form
or an explicitly authorized employer API. The private application log in
`~/.jobbird/applications/` stores job IDs, employer identifiers, times, modes
and outcomes. Keep this directory private and outside the checkout.

## About the project

[Hanns Peter](https://github.com/hannsxpeter) built Jobbird as an independent
adaptation of [Sellbird's](https://github.com/ethanplusai/sellbird) local
discovery and review workflow. This project is unaffiliated with Sellbird
and with the Dutch job board [Jobbird.com](https://www.jobbird.com/nl).

[How the sources work](docs/research.md) · [Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/hannsxpeter/jobbird/issues) · [AGPL-3.0-only](LICENSE) · [Credits](NOTICE)
