<p align="center">
  <img src="docs/brand/autopilot.webp" alt="Jobbird. Find jobs. Apply on autopilot." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hannsxpeter/jobbird/releases/latest"><img src="https://img.shields.io/github/v/release/hannsxpeter/jobbird?label=release&amp;color=0078BF" alt="Latest release"></a>
  <a href="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml"><img src="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml/badge.svg?branch=main" alt="Linux and Windows tests"></a>
  <a href="docs/autopilot.md"><img src="https://img.shields.io/badge/Autopilot-forms_%26_email-0078BF" alt="Autopilot by form and email"></a>
  <a href="docs/profile-dna.md#two-kinds-of-company-research"><img src="https://img.shields.io/badge/research-past_%26_future_employers-106752" alt="Research past and prospective employers"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL_3.0-24242C" alt="AGPL version 3 only"></a>
</p>

**Give Jobbird your resume. It finds jobs, ranks them and can apply while you’re away.**

You don’t need a list of companies. Jobbird searches career pages, job boards and public LinkedIn results. It explains why each job fits, what’s missing and how much work it would take to apply.

- [Start in chat](#start-in-chat) for a shortlist you control.
- [Set up Autopilot](docs/autopilot.md) to keep searching, apply and get a report.
- [Try the demo](#run-a-local-search) with fictional data first.

## Run automatically

Choose a role, location and CV. Setup asks what Jobbird can send. Leave it in review mode to make every decision yourself. For hands-off runs, keep your computer on.

- **[By form](docs/platforms.md)** on Lever, Greenhouse, Ashby, Workable or Workday. Jobbird can try simple public forms without an employer account. Sign-in, security checks and extra questions need you. LinkedIn stays manual.
- **[By email](docs/autopilot.md#apply-by-email)** for a vacancy or a cold pitch. Approve the recipient, message and CV. You can also send an introduction without a CV.

Jobbird takes one route per opening. The default limit is **one employer action per hour**, with at least seven days between attempts at the same company.

### What happened while you were away?

A fictional morning report might look like this.

| Job | Result | Next step |
| --- | --- | --- |
| Systems Analyst at Paper Museum | Submitted | Keep the confirmation. Jobbird used Analyst CV v2. |
| Project Manager at North Studio | Needs you | Answer the budget question. Use Project CV v3 and Project Letter v1. |
| Data Analyst at Field Press | CV emailed | Check Sent. Delivery to the hiring team is still unconfirmed. |

Get the report in your terminal or share it with your chat assistant. You can also choose email, Google Sheets, Excel or CSV. [See report options](docs/autopilot.md#reports).

## Start in chat

1. [Download the instructions](https://github.com/hannsxpeter/jobbird/releases/latest/download/SKILL.md) or [copy them](skills/jobbird/SKILL.md).
2. Attach them and your resume to your assistant. Feel free to remove personal contact details.
3. Ask for a first search.

> Find five jobs that fit my experience. Check each posting with the employer. Tell me what’s missing, how much time applying might take and which CV to use. Show me the links.

Chat can use your job alerts and help write a personal email. Only the local application tools can submit.

## What’s missing from your resume?

**[Profile DNA](docs/profile-dna.md)** builds a profile for each kind of work you’re pursuing. A systems analyst exploring project management might have written “supported a rollout.” Jobbird can check similar roles and ask who organized testing, tracked issues or managed the deadline. Your answers help you explain what you actually did.

Jobbird [researches past and prospective employers separately](docs/profile-dna.md#two-kinds-of-company-research). It uses your former roles to suggest questions about your experience. It uses the hiring team’s needs to suggest which examples to highlight. You choose what can go to a search provider.

Before applying, Jobbird compares the job description to your CV. It explains your screening prospects, checks whether hiring software can read key information and suggests ways to close gaps. You can create a new Word draft using details you confirm.

You’ll also get suggestions for your LinkedIn profile and GitHub projects.

## Run a local search

On a computer with Python 3.11 or later, open the [downloaded copy](https://github.com/hannsxpeter/jobbird/archive/refs/heads/main.zip) in a terminal. The first command uses fictional data. The second searches using a role from your resume.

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
