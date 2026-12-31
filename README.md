<p align="center">
  <img src="docs/brand/autopilot.webp" alt="Jobbird. Find jobs. Apply on autopilot." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hannsxpeter/jobbird/releases/latest"><img src="https://img.shields.io/github/v/release/hannsxpeter/jobbird?label=release&amp;color=0078BF" alt="Latest release"></a>
  <a href="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml"><img src="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml/badge.svg?branch=main" alt="Linux and Windows tests"></a>
  <a href="docs/autopilot.md"><img src="https://img.shields.io/badge/auto_apply-opt_in-0078BF" alt="Automatic applications are optional"></a>
  <a href="docs/profile-dna.md"><img src="https://img.shields.io/badge/Profile_DNA-local-106752" alt="Profile DNA on your computer"></a>
  <a href="#run-a-local-search"><img src="https://img.shields.io/badge/local-Python_3.11%2B-24242C" alt="Local version needs Python 3.11 or later"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL_3.0-24242C" alt="AGPL version 3 only"></a>
</p>

**Give Jobbird your resume. It finds jobs, ranks them and can apply for you while you’re away.**

No company list or job links needed. Jobbird searches across the public web, including career pages, job boards and public LinkedIn results.

- **[Run automatically](#run-automatically)** if you want Jobbird to keep looking, apply for eligible roles and send you a report. Set it up once on a computer that stays on.
- **[Start in chat](#start-in-chat)** if you want a shortlist and prefer to decide what to send. Works with ChatGPT, Claude and other assistants with web search.

## Run automatically

Choose the jobs, locations and CV you’re comfortable sending. Turn on automatic applications in [the setup guide](docs/autopilot.md). You can keep it in review mode as long as you like.

Jobbird can submit **simple, verified Lever forms** for strong matches. If a form asks a question it can’t answer, you’ll see what needs your attention. LinkedIn and other sites stay manual.

You can also approve specific outreach emails. Automatic applications and outreach share a limit of **one attempt per hour** with at least seven days between attempts at the same employer. An employer email counts as outreach, never as an application.

### What happened while you were away?

A fictional morning report might look like this.

| Job | Result | Next step |
| --- | --- | --- |
| Systems Analyst at Paper Museum | Submitted | Keep the confirmation. Jobbird used Analyst CV v2. |
| Project Manager at North Studio | Needs you | Answer the budget question. Use Project CV v3 and Project Letter v1. |
| Data Analyst at Field Press | Recommended | Check the location before applying. |

Get the report in your terminal or share it with your chat assistant. You can also choose email, Google Sheets, Excel or CSV. [See report options](docs/autopilot.md#reports).

## Start in chat

1. [Download the instructions](https://github.com/hannsxpeter/jobbird/releases/latest/download/SKILL.md) or [copy them](skills/jobbird/SKILL.md).
2. Attach them and your resume to your assistant. Feel free to remove personal contact details.
3. Ask for a first search.

> Find five jobs that fit my experience. Check each posting with the employer. Tell me what’s missing, how much time applying might take and which CV to use. Show me the links.

Chat can use your job alerts and help write a personal email. Only the local application tools can submit.

## What’s missing from your resume?

**[Profile DNA](docs/profile-dna.md)** builds a profile for each kind of work you’re pursuing. A systems analyst exploring project management might have written “supported a rollout.” Jobbird can check similar roles and ask who organized testing, tracked issues or managed the deadline. Your answers help you explain what you actually did.

Before applying, Jobbird compares the job description to your CV. It explains your screening prospects, checks whether hiring software can read key information and suggests ways to close gaps. You can create a new Word draft using details you confirm.

You’ll also get suggestions for your LinkedIn profile and GitHub projects.

## Run a local search

From a [downloaded copy](https://github.com/hannsxpeter/jobbird/archive/refs/heads/main.zip), try the fictional report with Python 3.11 or later. The second command searches using a role inferred from your resume.

```sh
python3 -m jobbird autopilot demo
python3 -m jobbird scout "$HOME/Documents/resume.docx"
```

- [Local installation and PDF support](docs/local.md)
- [Apply one job at a time](docs/assisted-apply.md)
- [Supported sites](docs/platforms.md)
- [How jobs are ranked](docs/decision-tree.md)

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
