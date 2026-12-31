<p align="center">
  <img src="docs/brand/autopilot.webp" alt="Jobbird. Find jobs. Apply on autopilot." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hannsxpeter/jobbird/releases/latest"><img height="24" src="https://img.shields.io/github/v/release/hannsxpeter/jobbird?label=release&amp;color=0078BF" alt="Latest Jobbird release"></a>
  <a href="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml"><img height="24" src="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml/badge.svg?branch=main" alt="Linux and Windows tests"></a>
  <a href="docs/autopilot.md"><img height="24" src="https://img.shields.io/badge/Autopilot-form_or_email-0078BF" alt="Set up automatic applications"></a>
  <a href="docs/next-steps.md"><img height="24" src="https://img.shields.io/badge/Interview-practice-106752" alt="Practice for an interview"></a>
  <a href="LICENSE"><img height="24" src="https://img.shields.io/badge/license-AGPL_3.0-24242C" alt="License, AGPL version 3 only"></a>
</p>

**Give Jobbird your resume. It finds jobs, ranks them and can apply while you’re away.**

No company list needed. Jobbird searches career pages, job boards and public LinkedIn results. It shows which jobs fit, which requirements need a closer look and how long each application might take.

## Start in chat

1. [Download the instructions](https://github.com/hannsxpeter/jobbird/releases/latest/download/SKILL.md) or [copy them](skills/jobbird/SKILL.md).
2. Give them to ChatGPT, Claude or another assistant that can search the web. Attach your resume. You can remove your contact information first.
3. Ask for your shortlist.

> Find five jobs that fit my experience. Check each one with the employer. Which should I apply for first? What’s missing from my resume across several of these jobs?

Chat helps you search, draft and practice. [Set up Autopilot](docs/autopilot.md) on a computer that stays on if you want Jobbird to apply for you.

## Run automatically

Choose a role, location and CV. **Manual review is the default.** To go hands-off, choose which actions Jobbird can take on a schedule.

- **By form.** Jobbird can submit eligible applications on Lever and try simple guest forms on Greenhouse, Ashby, Workable and Workday. The four newer routes are experimental. Sign-in, extra questions, verification and LinkedIn applications need you. [Check site limits](docs/platforms.md).
- **By email.** Approve a work address, message and CV for a matching opening. Choose an invited application or a cold pitch. You can also approve an introduction without a CV. [Set up email](docs/autopilot.md#apply-by-email).

Jobbird takes one route per opening. By default, it waits at least an hour between employer actions and seven days between attempts at the same company.

### What happened while you were away?

Here’s a fictional morning report.

| Job | Result | Next step |
| --- | --- | --- |
| Systems Analyst at Paper Museum | Submitted | Keep the confirmation. Jobbird used Analyst CV v2. |
| Project Manager at North Studio | Needs you | Answer the budget question. Use Project CV v3 and Project Letter v1. |
| Data Analyst at Field Press | CV emailed | Check Sent. The employer hasn’t confirmed receipt. |

Read the [report](docs/autopilot.md#reports) locally, share it in chat or choose email, Google Sheets, Excel or CSV.

## What to do next

- **Improve your CV.** [Profile DNA](docs/profile-dna.md) compares past roles with the hiring team’s needs. If you wrote “helped with a rollout,” did you organize testing or fix issues afterward? Confirm what you did before adding it to a draft. Jobbird also checks how hiring software might read your CV.
- **Check recent listings.** Set an age limit for jobs on Arbeitnow or Remotive. Jobbird compares them with your resume on your computer. [Try another source](docs/platforms.md#check-recent-listings).
- **Find a pattern.** See which gaps recur in your shortlist. Three roles asking for SQL might be a reason to describe a relevant project or learn the skill.
- **Finish a longer form.** Group questions by page, past job or degree. See which details need your attention.
- **Practice for an interview.** Pick a posting and spend 10, 20 or 45 minutes rehearsing examples from your experience.
- **Check your applications.** Check which CV version a report lists. Keep a private timeline if you want to track interviews and offers across runs.

[Try an interview or review a fictional report](docs/next-steps.md)

## Run a local search

With Python 3.11 or later, unzip the [download](https://github.com/hannsxpeter/jobbird/archive/refs/heads/main.zip) and open a terminal in that folder. The first command runs an offline demo. The second searches using your own resume.

```sh
python3 -m jobbird autopilot demo
python3 -m jobbird scout "$HOME/Documents/resume.docx"
```

- [Installation and PDF support](docs/local.md)
- [Review a multi-page form](docs/review.md#work-through-a-longer-form)
- [Apply one job at a time](docs/assisted-apply.md)
- [How jobs are ranked](docs/decision-tree.md)

## Guides and downloads

- [All guides](docs/README.md) and [architecture map](docs/architecture.md)
- [How Jobbird compares with other projects](docs/project-comparison.md)
- [Download the skill ZIP](https://github.com/hannsxpeter/jobbird/releases/latest/download/jobbird-skill.zip)
- [Download the writing pack with Voiceprint, Humanizer and Authenticity Check](https://github.com/hannsxpeter/jobbird/releases/latest/download/jobbird-writing-pack.zip)

## About the project

[Hanns Peter](https://github.com/hannsxpeter) built Jobbird as an independent
adaptation of [Sellbird's](https://github.com/ethanplusai/sellbird) local
discovery and review workflow. This project is unaffiliated with Sellbird
and with the Dutch job board [Jobbird.com](https://www.jobbird.com/nl).

[Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/hannsxpeter/jobbird/issues) · [License](LICENSE) · [Credits](NOTICE)
