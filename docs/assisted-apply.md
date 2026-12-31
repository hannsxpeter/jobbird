# Apply to one Lever job

Jobbird can enter your name, email and optional phone number, attach a
resume and ask for approval before submitting one supported Lever form.
You answer the employer's questions and review the actual form.

| Task | What Jobbird does |
| --- | --- |
| Find and rank openings | Runs on request or on your existing search schedule. |
| Check your resume and cover letter | `prepare` reviews the evidence and flags gaps. |
| Enter contact details and attach the file | Waits for your permission to fill one verified Lever form. |
| Answer custom questions, select location, agree to terms or sign | Leaves these decisions to you. |
| Submit the reviewed application | Requires a separate, one-time approval in your terminal. |
| Apply to a list or send unattended applications | Unavailable. Every application needs its own review. |

## Install locally

Use a computer with a display, a private terminal and Python 3.11 or later.
From the [Jobbird checkout](../README.md#run-a-local-search), create
a virtual environment and install the optional browser support.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[apply]'
.venv/bin/python -m playwright install chromium
```

On Windows PowerShell, use `py -m venv .venv`, then use
`.venv\Scripts\python.exe` and `.venv\Scripts\jobbird.exe` for the commands.

## Choose a posting

Pick a verified job from a search or ask your assistant for its canonical
Lever link. Confirm the employer, location, duties and instructions. Use
the public `jobs.lever.co` posting URL or the same URL ending in `/apply`.
Remove tracking parameters. Jobbird stops if its checks flag a closed role,
a firm conflict or an application route other than the hosted form.
Replace the fictional URL and file below.

```sh
.venv/bin/jobbird prepare ~/Documents/resume.pdf "https://jobs.lever.co/fictional/01234567-89ab-cdef-0123-456789abcdef"
.venv/bin/jobbird apply ~/Documents/resume.pdf "https://jobs.lever.co/fictional/01234567-89ab-cdef-0123-456789abcdef"
```

Use a readable DOCX or text PDF up to 5 MiB. The file you choose is the
one attached, including its filename and metadata. Check it first.
Jobbird reads it once and keeps those bytes in memory for this attempt.
A later edit on disk won't replace the reviewed document.

## Two separate approvals

1. Check the contact suggestions from the first lines of your resume.
   Enter a correction or press Enter to accept a suggestion. Use `-` to
   omit the phone. Check the local preview, job ID and file.
2. **Filling can share data immediately.** Only type `FILL` and the
   employer's board name as shown if you trust the site and agree to
   sharing the information. Jobbird opens a fresh Chromium window and
   rechecks the listing before entering your details.
3. Complete the remaining questions yourself. Check every selection,
   upload, disclosure and consent on the page. Leave the Submit button
   alone. Return to the terminal and type `REVIEW` or press Enter.
4. Review the form again. To submit, type the full `SUBMIT` phrase with
   the employer name and the fresh code shown in the terminal. Each code
   is for this review only. Jobbird checks the public listing again and
   compares the form with what you reviewed before allowing a single click.
   It also checks the outgoing form entries against your reviewed answers.

Press Ctrl+C to cancel before approval. Closing the browser or cancelling
cannot retract data the page has already received. A changed form or
posting requires another review. After approval, interruption can leave
the result uncertain.

## What the result means

| Outcome | What to do |
| --- | --- |
| Confirmed (exit 0) | Keep the employer's receipt. A submission says nothing about interview odds. |
| Cancelled or blocked (exit 2) | Read the reason. For a changed page, check the job again. For an existing attempt, verify the outcome before acting. |
| Error or unconfirmed attempt (exit 1) | Read the message. If an attempt was possible, check your inbox or employer portal. Do not retry on a timeout. |

Before clicking, Jobbird creates a local, empty `.attempt` file under
`~/.jobbird/applications/` named with a hash of the canonical job URL.
The file can reveal that you tried to apply to a known posting. It holds
no answers, resume, receipt or account credentials. A second run for
that job under the same home directory stops, even after an interruption.
It cannot detect a submission from another device or outside Jobbird.

## Limits

- This is an experimental browser adapter for recognizable, single-page
  Lever hosted forms. Tests use fictional forms and intercept requests.
  Employers can change controls, uploads, validation and confirmation pages.
- Only an immediate form submission to the same page is supported. For
  logins, challenges, background uploads, extra attachments, redirects or
  other flows, stop and check whether an attempt was recorded before
  continuing manually. Respect site rules. Jobbird does not sign in, bypass challenges or use employer keys.
- For Greenhouse, Ashby, Workday, LinkedIn Easy Apply, EU Lever and other
  providers, use [preparation](applications.md) and complete the application
  yourself. The assistant can hand you the verified link. Chat, MCP, mail
  plugins, Agent Reach and `watch` cannot approve or run this workflow.
- Review the employer's privacy terms before filling. The page can run its
  own scripts. A guard on the final submission does not guarantee that
  earlier actions stay private. Terminal scrollback can contain your details.

## Why submission used to stop at preparation

[Agent Reach](https://github.com/Panniantong/Agent-Reach/blob/6b0b283ef90c6078ba1e49d84bfd8b1b24b05722/docs/README_en.md)
is a read-only research tool. Public job feeds give applicants links and
descriptions. The [Lever submission API](https://github.com/lever/postings-api#apply-to-a-job-posting)
and [Greenhouse application endpoint](https://developers.greenhouse.io/job-board.html)
require employer credentials. [Ashby's submission endpoint](https://developers.ashbyhq.com/reference/applicationformsubmit)
requires write access. Earlier Jobbird versions could prepare an application
but had no browser to fill a hosted form, capture approval or check a result.

## What we learned from other projects

We inspected these implementation paths. The links point to specific
revisions. They show how each project works and provide no evidence of a
higher hiring rate. Jobbird implements its own adapter.

| Project | Mechanism in the source | Jobbird's choice |
| --- | --- | --- |
| [Jobpilot](https://github.com/anthonyturner/jobpilot/blob/e03aa918197cf4666aa04dd82682a078d27a95d8/server/src/services/apply/application-service.ts#L160-L310) and its [Playwright flow](https://github.com/anthonyturner/jobpilot/blob/e03aa918197cf4666aa04dd82682a078d27a95d8/server/src/services/apply/playwright-automation.ts#L93-L105) | Invalidate approval on edits and separate the click from confirmation. | Recheck the listing and form after approval. Report an uncertain outcome when confirmation is missing. |
| [Apply Desk](https://github.com/SpaceCypher/apply-desk/blob/1b76076fea48c50ab5fd4b95854c989af1cf3c79/worker/lib/actions/registry.mjs#L625-L754) | Guard implicit submission and record an attempt before the irreversible action. | Gate the submission and create the local marker before clicking. |
| [AIHawk](https://github.com/feder-cr/Jobs_Applier_AI_Agent/blob/a0ed6e1d30ec79c73b411659baf17ccd4a1dc3c7/crates/server/src/applications/send.rs#L18-L71) | Pair a resume version with a request ID in a service call. | Keep the exact reviewed file bytes and avoid automatic retries on browser errors. |
| [AutoApply](https://github.com/ExxML/AutoApply/blob/dc379b16a791e4dafd71762d22a6a96277712996/src/background/services/reviewForm.ts) | Read the form again after filling. | Review actual browser values and stop if the reviewed state changes. |

[Playwright's input documentation](https://playwright.dev/python/docs/input)
describes how filling fires input events. That is why the permission to
fill comes before entering any data. Its [network routing API](https://playwright.dev/python/docs/network)
also lets us exercise submission against fictional pages without contacting
an employer.
