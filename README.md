<p align="center">
  <img src="docs/brand/autopilot.webp" alt="A hawk clutching a checked resume. JobHawk. Find jobs. Apply on autopilot." width="100%">
</p>

<p align="center">
  <a href="CHANGELOG.md"><img height="24" src="https://img.shields.io/badge/version-2.6.0-0078BF" alt="JobHawk version 2.6.0"></a>
  <a href="https://github.com/hannsxpeter/jobhawk/actions/workflows/tests.yml"><img height="24" src="https://github.com/hannsxpeter/jobhawk/actions/workflows/tests.yml/badge.svg?branch=main" alt="Linux and Windows tests"></a>
  <a href="docs/autopilot.md"><img height="24" src="https://img.shields.io/badge/Autopilot-form_or_email-0078BF" alt="Set up automatic applications"></a>
  <a href="docs/harnesses.md"><img height="24" src="https://img.shields.io/badge/Assistant_guides-8-106752" alt="Setup guides for eight assistants"></a>
  <a href="LICENSE"><img height="24" src="https://img.shields.io/badge/license-AGPL_3.0-24242C" alt="License, AGPL version 3 only"></a>
</p>

**Give JobHawk your resume. It finds jobs and can apply for you while you’re away.**

Start with a ranked shortlist. JobHawk explains why each opening fits, what’s missing and how much effort it takes to apply. You don’t need to supply job titles, companies or links to start searching.

| What you want | Where to start |
| --- | --- |
| Find jobs in a conversation | [Start in chat](#start-in-chat) or [choose your assistant](docs/harnesses.md) |
| Keep your resume on your computer | [Run a local search](#run-a-local-search) without a search key |
| Apply on a schedule | [Set up Autopilot](#run-automatically) and choose which forms or emails to allow |

[What’s new in 2.6.0](CHANGELOG.md) · [Upgrade an existing installation](docs/local.md#upgrading-to-jobhawk) · [All guides](docs/README.md)

## Start in chat

Share the [instructions](skills/jobhawk/SKILL.md) and a copy of your resume with a web-enabled assistant. Remove contact details first if you prefer. Your chat provider sees what you share.

> Find up to five jobs that fit me. Check each opening with the employer. Which should I apply for first, and why?

Without live search, paste listings for comparison. [Chat and connected JobHawk tools](docs/assistants.md) can help you decide and draft. They can't apply or turn on Autopilot.

**[Choose your assistant](docs/harnesses.md).** Get a ready-to-use task or skill for ChatGPT Dot, Meta Muse, OpenClaw, Hermes, Claude Cowork, Claude Code, Grok Bot or Google Antigravity. Try one search, then schedule a private shortlist in your assistant.

## Build a resume

To tailor a single resume in chat, share the posting with your assistant. Try this request.

> Use this posting to put my strongest examples first. Show what moved, flag missing evidence and ask me before adding a claim.

To work offline, [try the resume builder](docs/resume-builder.md). Run these commands from the downloaded JobHawk folder. The first previews a fictional example. The second saves a new Word file.

```sh
python3 -m jobhawk resume --demo --tailor
python3 -m jobhawk resume --demo --tailor --out "example-analyst.docx"
```

You can also save a PDF, an editable master, Markdown or plain text. A new draft leaves your Autopilot settings alone.

## Run a local search

Prefer to keep your resume on your computer? With Python 3.11 or later, unzip the [download](https://github.com/hannsxpeter/jobhawk/archive/refs/heads/main.zip) and open a terminal in that folder. Replace the quoted path with your own. See the [local guide](docs/local.md#try-a-search) for Windows, PDFs and an offline demo.

```sh
python3 -m jobhawk scout "path/to/resume.docx" --discover-companies
```

This one-time search matches your skills locally against a public directory, checks employer boards and looks for remote jobs on [Himalayas](https://himalayas.app). It needs no search key, saves no history and never applies. Check each lead with the employer.

Without the flag, `scout` searches the web through Exa. [Compare sources and see what each receives](docs/platforms.md#preview-search-sources).

## Run automatically

[Set up Autopilot](docs/autopilot.md#first-setup) on a computer that stays awake. **Review is the default.** You can approve automatic applications on supported [employer forms](docs/platforms.md#what-jobhawk-can-verify-and-submit) and separately authorize [email applications](docs/autopilot.md#apply-by-email). Form setup defaults to Lever. You can also enable Greenhouse, Ashby, Workable and Workday. An assistant’s scheduled shortlist cannot grant those permissions.

1. **Find jobs.** Choose [search sources](docs/autopilot.md#choose-search-sources). Autopilot can look for new employers and move to another approved source when one is rate limited.
2. **Choose what to send.** Use one resume or let JobHawk [choose from approved Word resumes](docs/autopilot.md#let-jobhawk-choose-the-resume). With saved [Profile DNA](docs/autopilot.md#choose-a-profile-automatically), it can match the role for each job. Optional [tailoring](docs/autopilot.md#tailor-each-application) puts relevant experience first, checks readability for applicant tracking systems and prepares a matching cover letter.
3. **Apply and report.** If a form is unavailable before an attempt starts, Autopilot can [hold that job](docs/autopilot.md#when-one-job-is-blocked) and try the next eligible one. If information may have been shared, it flags the job for you to check. The [report](docs/autopilot.md#reports) distinguishes confirmed applications from emails sent.

Autopilot allows at most one employer action per rolling hour. The [company waiting period](docs/assisted-apply.md#choose-a-company-wait) defaults to seven days. [Connect your application log](docs/assisted-apply.md#connect-a-markdown-log) and [reserve jobs before applying in a separate browser](docs/assisted-apply.md#apply-in-a-separate-browser) so those attempts count too.

**Already set up?** Use these commands to check the plan, read the latest report and see which jobs need attention. They won’t start a run.

```sh
jobhawk autopilot status
jobhawk autopilot report
jobhawk autopilot holds
```

[Track replies separately](docs/autopilot.md#track-employer-replies) with a scheduled assistant that has read access to Gmail or Outlook. It can update your connected log for clear confirmations, rejections and interview requests. You decide when to respond.

## What to do next

- [See how jobs are ranked](docs/decision-tree.md) and [improve your CV](docs/profile-dna.md).
- [Check a private pay range and suggested ask](docs/salary.md) when reliable figures are available.
- [Apply one job at a time](docs/assisted-apply.md) or [review a longer form](docs/review.md#work-through-a-longer-form).
- [Practice for an interview](docs/next-steps.md) and [track offers privately](docs/next-steps.md#keep-a-private-timeline).

## Guides and downloads

- [All guides](docs/README.md) and [architecture map](docs/architecture.md)
- [How JobHawk compares with other projects](docs/project-comparison.md)
- [Current instructions](skills/jobhawk/SKILL.md), [GitHub releases](https://github.com/hannsxpeter/jobhawk/releases) and [the latest published skill ZIP](https://github.com/hannsxpeter/jobhawk/releases/latest/download/jobhawk-skill.zip)
- [Download the writing pack](https://github.com/hannsxpeter/jobhawk/releases/latest/download/jobhawk-writing-pack.zip) with JobHawk and Voiceprint.
- [How the writing tools work](docs/assistants.md#companion-skills) covers Voiceprint, Humanizer and Authenticity Check.

## About the project

[Hanns Peter](https://github.com/hannsxpeter) built JobHawk as an independent
adaptation of [Sellbird's](https://github.com/ethanplusai/sellbird) local
discovery and review workflow. This project is unaffiliated with Sellbird.

[Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/hannsxpeter/jobhawk/issues) · [License](LICENSE) · [Credits](NOTICE)
