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

Find openings on career pages, job boards and public LinkedIn results without making a company list. See why a job fits, what to check and how long it might take to apply.

**Upgrading?** [Follow the upgrade steps](docs/local.md#upgrading-to-jobhawk) before running JobHawk to keep your application log and search history.

## Start in chat

Share the [instructions](skills/jobhawk/SKILL.md) and a copy of your resume with a web-enabled assistant. Remove contact details first if you prefer. Your chat provider sees what you share.

> Find up to five jobs that fit me. Check each opening with the employer. Which should I apply for first, and why?

Without live search, paste listings for comparison. [Chat and connected JobHawk tools](docs/assistants.md) can help you decide and draft. They can't apply or turn on Autopilot.

**[Choose your assistant](docs/harnesses.md).** Get a ready-to-use task or skill for ChatGPT Dot, Meta Muse, OpenClaw, Hermes, Claude Cowork, Claude Code, Grok Bot or Google Antigravity. Try one search, then schedule a private shortlist in your assistant.

## Build a resume

Keep one master resume and make a copy for each job. In chat, try asking

> Use this posting to put my strongest examples first. Show what moved, flag missing evidence and ask me before adding a claim.

To work privately, [try the offline builder](docs/resume-builder.md). Review a fictional example first, then save a new Word file if you like the result.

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

**Manual review is the default.** Only you can [set up Autopilot](docs/autopilot.md) on a computer that stays on. Choose recurring searches and review any company research queries separately. Existing plans keep their permissions.

**[Let JobHawk choose the role](docs/autopilot.md#choose-a-profile-automatically).** Already have saved profiles? Run `jobhawk autopilot profiles` to see which ones are registered. With `--auto-profile`, Autopilot searches across their job families and picks the best match for each verified opening. You can skip the job title.

**[Let JobHawk choose the resume](docs/autopilot.md#let-jobhawk-choose-the-resume).** With `--resume-library`, approve a folder of Word resumes once. JobHawk compares them against each job description and its matching Profile DNA. You can skip both the job title and the master CV.

**[Tailor each application](docs/autopilot.md#tailor-each-application).** Use one approved resume per job. For each eligible job, Profile DNA helps JobHawk put relevant experience first. It checks the selected resume for ATS readability and can send a matching cover letter where the employer accepts one. Missing evidence or an unsupported requirement puts the job on hold.

[Supported forms](docs/platforms.md#what-jobhawk-can-verify-and-submit) and [email applications](docs/autopilot.md#apply-by-email) each need your approval. The [report](docs/autopilot.md#reports) separates confirmed submissions, emails sent and steps that need you.

**[One blocked form doesn't end the search](docs/autopilot.md#when-one-job-is-blocked).** If nothing was filled or sent, Autopilot can put the opening aside and try the next eligible job in the same run. Use `jobhawk autopilot holds` to see what needs attention. A possible submission stays protected against duplicates.

**Avoid repeat applications.** JobHawk waits seven days between applications to the same employer by default. You can choose 1 to 365 days. [Connect an existing application log](docs/assisted-apply.md#connect-a-markdown-log) and [reserve a job before using a separate browser](docs/assisted-apply.md#apply-in-a-separate-browser). JobHawk cannot see clicks in unrelated tabs.

**Track replies automatically.** Ask your assistant to [run Autopilot inbox checks](docs/autopilot.md#track-employer-replies) every 30 minutes. It checks Gmail or Outlook for confirmations, rejections and interview requests and updates your connected log and JobHawk history. Unclear matches stay put. You decide how to respond.

## What to do next

- [See how jobs are ranked](docs/decision-tree.md) and [improve your CV](docs/profile-dna.md).
- [Check a private pay range and suggested ask](docs/salary.md) when reliable figures are available.
- [Apply one job at a time](docs/assisted-apply.md) or [review a longer form](docs/review.md#work-through-a-longer-form).
- [Practice for an interview](docs/next-steps.md) and [track offers privately](docs/next-steps.md#keep-a-private-timeline).

## Guides and downloads

- [All guides](docs/README.md) and [architecture map](docs/architecture.md)
- [How JobHawk compares with other projects](docs/project-comparison.md)
- [Download the instructions](https://github.com/hannsxpeter/jobhawk/releases/latest/download/SKILL.md) or [the skill ZIP](https://github.com/hannsxpeter/jobhawk/releases/latest/download/jobhawk-skill.zip)
- [Download the writing pack](https://github.com/hannsxpeter/jobhawk/releases/latest/download/jobhawk-writing-pack.zip) with JobHawk and Voiceprint.
- [How the writing tools work](docs/assistants.md#companion-skills) covers Voiceprint, Humanizer and Authenticity Check.

## About the project

[Hanns Peter](https://github.com/hannsxpeter) built JobHawk as an independent
adaptation of [Sellbird's](https://github.com/ethanplusai/sellbird) local
discovery and review workflow. This project is unaffiliated with Sellbird.

[Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/hannsxpeter/jobhawk/issues) · [License](LICENSE) · [Credits](NOTICE)
