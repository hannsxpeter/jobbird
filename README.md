<p align="center">
  <img src="docs/brand/autopilot.webp" alt="A hawk clutching a checked resume. JobHawk. Find jobs. Apply on autopilot." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hannsxpeter/jobhawk/releases/latest"><img height="24" src="https://img.shields.io/github/v/release/hannsxpeter/jobhawk?label=release&amp;color=0078BF" alt="Latest JobHawk release"></a>
  <a href="https://github.com/hannsxpeter/jobhawk/actions/workflows/tests.yml"><img height="24" src="https://github.com/hannsxpeter/jobhawk/actions/workflows/tests.yml/badge.svg?branch=main" alt="Linux and Windows tests"></a>
  <a href="docs/autopilot.md"><img height="24" src="https://img.shields.io/badge/Autopilot-form_or_email-0078BF" alt="Set up automatic applications"></a>
  <a href="docs/next-steps.md"><img height="24" src="https://img.shields.io/badge/Interview-practice-106752" alt="Practice for an interview"></a>
  <a href="LICENSE"><img height="24" src="https://img.shields.io/badge/license-AGPL_3.0-24242C" alt="License, AGPL version 3 only"></a>
</p>

**Give JobHawk your resume and get a ranked shortlist.**

JobHawk searches career pages, job boards and public LinkedIn results. No company list needed. See why a job fits, what to double-check and how long it might take to apply.

**Upgrading?** [Follow the upgrade steps](docs/local.md#upgrading-to-jobhawk) before running JobHawk to keep your application log and search history.

## Start in chat

1. [Download the instructions](https://github.com/hannsxpeter/jobhawk/releases/latest/download/SKILL.md) or [copy them](skills/jobhawk/SKILL.md).
2. Share them with ChatGPT, Claude or another assistant that can search the web. Attach your resume. You can remove your contact information first.
3. Try this prompt.

> Find five jobs that fit my experience. Check each one with the employer. Which should I apply for first? What’s missing from my resume across several of these jobs?

Chat helps you search, draft and practice. Only you can turn on automatic applications on your computer.

## Run automatically

**Manual review is the default.** [Set up Autopilot](docs/autopilot.md) on a computer that stays on. Choose a role, location, CV, search sources and the actions you approve.

**Search without Exa.** Run this in the downloaded folder to review a plan that checks [Himalayas](https://himalayas.app) for remote leads, then a small set of public employer boards. You don’t need a company list or search key.

```sh
python3 -m jobhawk autopilot setup --cv "$HOME/Documents/resume.docx" --no-exa
```

[Preview the sources once](docs/platforms.md#preview-search-sources) before setup. You can also [search local SearXNG first or change the boards](docs/autopilot.md#choose-search-sources). Older plans stay on Exa until you approve new sources in setup.

To allow applications, approve each route separately in setup.

- **By form.** JobHawk supports eligible Lever applications. Simple guest forms on Greenhouse, Ashby, Workable and Workday are experimental. Sign-in, extra questions, verification and LinkedIn applications need you. [Check site limits](docs/platforms.md).
- **By email.** Approve a work address, message and CV for a matching opening. Choose an invited application or a cold pitch. You can also approve an introduction without a CV. [Set up email](docs/autopilot.md#apply-by-email).

JobHawk takes one route per opening. By default, it waits at least an hour between employer actions and seven days between attempts at the same company.

### What happened while you were away?

Here’s a fictional morning report.

| Job | Result | Next step |
| --- | --- | --- |
| Systems Analyst at Paper Museum | Submitted | Keep the confirmation. JobHawk used Analyst CV v2. |
| Project Manager at North Studio | Needs you | Answer the budget question. Use Project CV v3 and Project Letter v1. |
| Data Analyst at Field Press | CV emailed | Check Sent. The employer hasn’t confirmed receipt. |

Read the [report](docs/autopilot.md#reports) locally, share it in chat or choose email, Google Sheets, Excel or CSV.

## What to do next

- [Improve your CV](docs/profile-dna.md). If you wrote “helped with a rollout,” did you organize testing or fix issues afterward? Add the details you can confirm.
- [Check recent listings](docs/platforms.md#check-recent-listings) on Arbeitnow or Remotive and compare them with your resume locally.
- [Practice for an interview](docs/next-steps.md). Pick a posting and rehearse examples from your experience for 10, 20 or 45 minutes.
- [Track interviews and offers](docs/next-steps.md#keep-a-private-timeline) on a private timeline.

## Run a local search

With Python 3.11 or later, unzip the [download](https://github.com/hannsxpeter/jobhawk/archive/refs/heads/main.zip) and open a terminal in that folder. The first command runs an offline demo. The second searches with Exa by default.

```sh
python3 -m jobhawk autopilot demo
python3 -m jobhawk scout "$HOME/Documents/resume.docx"
```

For one read-only search without Exa, try [Himalayas](https://himalayas.app) and six starter boards. This saves no history and leaves Autopilot unchanged.

```sh
python3 -m jobhawk scout "$HOME/Documents/resume.docx" --no-exa
```

- [Installation and PDF support](docs/local.md)
- [Review a multi-page form](docs/review.md#work-through-a-longer-form)
- [Apply one job at a time](docs/assisted-apply.md)
- [How jobs are ranked](docs/decision-tree.md)

## Guides and downloads

- [All guides](docs/README.md) and [architecture map](docs/architecture.md)
- [How JobHawk compares with other projects](docs/project-comparison.md)
- [Download the skill ZIP](https://github.com/hannsxpeter/jobhawk/releases/latest/download/jobhawk-skill.zip)
- [Download the writing pack](https://github.com/hannsxpeter/jobhawk/releases/latest/download/jobhawk-writing-pack.zip) with JobHawk and Voiceprint.
- [How the writing tools work](docs/assistants.md#companion-skills) covers Voiceprint, Humanizer and Authenticity Check.

## About the project

[Hanns Peter](https://github.com/hannsxpeter) built JobHawk as an independent
adaptation of [Sellbird's](https://github.com/ethanplusai/sellbird) local
discovery and review workflow. This project is unaffiliated with Sellbird.

[Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/hannsxpeter/jobhawk/issues) · [License](LICENSE) · [Credits](NOTICE)
