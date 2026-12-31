<p align="center">
  <img src="docs/brand/banner.png" alt="Jobbird. A job scout for any AI assistant." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hannsxpeter/jobbird/releases/latest"><img src="https://img.shields.io/github/v/release/hannsxpeter/jobbird?label=release&amp;color=0078BF" alt="Latest release"></a>
  <a href="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml"><img src="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml/badge.svg?branch=main" alt="Linux and Windows tests"></a>
  <a href="docs/assistants.md"><img src="https://img.shields.io/badge/chat-no_install-0078BF" alt="Use in chat without installing software"></a>
  <a href="#run-a-local-search"><img src="https://img.shields.io/badge/local-Python_3.11%2B-24242C" alt="Local version needs Python 3.11 or later"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL_3.0-24242C" alt="AGPL version 3 only"></a>
</p>

**Give Jobbird your resume. Get a shortlist of jobs worth your time.**

Jobbird helps your AI assistant find openings across the public web, explain
why each one fits and estimate how much work it takes to apply. You can
start without a list of companies, job titles or links.

## Start in chat

1. **[Download the Jobbird instructions](https://github.com/hannsxpeter/jobbird/releases/latest/download/SKILL.md)** or [copy the text](skills/jobbird/SKILL.md).
2. Attach the instructions and your resume to ChatGPT, Claude or another assistant with web search. You can remove your name and contact details first.
3. Paste this request.

> Find up to five jobs that fit my resume. Search across employers and job
> sites. Check each opening on the employer's website. Tell me why it
> fits, what I might be missing, how long applying could take and where
> to apply. Keep unverified leads separate. Don't contact anyone.

That's all you need for a first search. With web search turned off,
Jobbird can compare listings you provide.

![From your resume through a public web search to your shortlist](docs/brand/how-it-works.webp)

### What you'll get

**Data Analyst at Example Works** · Fictional example · Remote within Canada

| Your question | Jobbird's answer |
| --- | --- |
| Why this job? | You built weekly SQL reports for store managers. This team needs someone to explain sales trends to regional leads. |
| What should I check? | They ask for Power BI. Your resume mentions Tableau. Check whether they accept similar tools. |
| How much time? | About 25 minutes for the required form and a short cover letter. |
| What's next? | Apply through the employer's form. The hiring manager's email is for questions. |

Real results include links. Jobbird looks on company career pages, job
boards, public sector sites and other public sources. It also looks for
LinkedIn jobs and hiring posts. Search indexes can miss openings or show
old ones. [See how Jobbird checks a listing](docs/platforms.md).

## What else can I ask?

| Try saying | Learn more |
| --- | --- |
| "Include the job alerts in my Gmail or Outlook." | [Connect your email](docs/assistants.md#job-alerts-and-recruiter-emails) |
| "Help me tailor my resume and cover letter for the first job." | [Prepare an application](docs/applications.md) |
| "Draft a short note to the hiring manager in my voice." | [Write a personal email](docs/cold-email.md) |
| "Check a work email with Hunter" or "Help me practice LinkedIn Easy Apply." | [Hunter and LinkedIn](docs/outreach.md) |
| "Prioritize jobs I can apply to quickly." | [How ranking works](docs/decision-tree.md) |

**You control what gets sent.** Searching and drafting never submit an
application or send a message. Connected services need your permission.
The separate [local application tool](docs/assisted-apply.md) asks for
approval by default. You can opt into one automatic run on eligible
forms. LinkedIn messages and applications stay manual.

## Run automatically

Ask a scheduling assistant to **"Check every weekday at 8 AM and show
me only new matches."** It needs access to your resume for future checks.
If your assistant can't schedule searches, the [local watch guide](docs/assistants.md#repeat-a-search)
explains how to run them on your computer.

## Run a local search

For people who prefer a terminal, use Python 3.11 or later. From a
[downloaded copy of the repository](https://github.com/hannsxpeter/jobbird/archive/refs/heads/main.zip),
run the first command for an offline example. The second searches the web
using a generic job title from your own resume.

```sh
python3 -m jobbird demo
python3 -m jobbird scout ~/Documents/resume.docx
```

Text, Markdown and DOCX work out of the box. For PDFs and setup help,
see the [local guide](docs/local.md). Keep your resume and results outside
the repository. Files attached to a chat follow that service's data policies.

## Guides and downloads

- [All guides](docs/README.md) and [architecture map](docs/architecture.md)
- [Download the skill ZIP](https://github.com/hannsxpeter/jobbird/releases/latest/download/jobbird-skill.zip)
- [Download the writing pack with Voiceprint](https://github.com/hannsxpeter/jobbird/releases/latest/download/jobbird-writing-pack.zip)

## About the project

[Hanns Peter](https://github.com/hannsxpeter) built Jobbird as an independent
adaptation of [Sellbird's](https://github.com/ethanplusai/sellbird) local
discovery and review workflow. This project is unaffiliated with Sellbird
and with the Dutch job board [Jobbird.com](https://www.jobbird.com/nl).

[Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/hannsxpeter/jobbird/issues) · [License](LICENSE) · [Credits](NOTICE)
