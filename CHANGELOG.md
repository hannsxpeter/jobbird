# JobHawk changes

## 2.6.0

### Apply on a schedule

- Autopilot can [hold a blocked opening](docs/autopilot.md#when-one-job-is-blocked)
  and try the next eligible job in the same pass when it verifies that no
  attempt started. If the opening appears again, waits start at one hour,
  then six hours and finally 24 hours. Possible submissions require review.
- With [registered Profile DNA](docs/autopilot.md#choose-a-profile-automatically),
  JobHawk can choose the profile for each opening. Approve a
  [folder of Word resumes](docs/autopilot.md#let-jobhawk-choose-the-resume)
  to skip the master CV as well as the job title.
- Optional [tailoring](docs/autopilot.md#tailor-each-application) selects
  evidence from one approved resume, checks readability and prepares a
  matching letter. The [offline builder](docs/resume-builder.md) can also
  save a draft for you to review.

### Find and track opportunities

- [Discover companies](docs/platforms.md#how-jobhawk-finds-companies)
  from a resume. Choose fallback sources for rate limits or a search
  without Exa. [Research](docs/autopilot.md#choose-research-sources)
  has its own permissions for past and prospective employers.
- [Refresh saved profiles](docs/profile-dna.md#refresh-saved-profiles)
  to update search titles and research topics. [Pay estimates](docs/salary.md)
  stay local and respect your stated expectations.
- [Connect a Markdown application log](docs/assisted-apply.md#connect-a-markdown-log)
  and [reserve an application before using a separate browser](docs/assisted-apply.md#apply-in-a-separate-browser).
  The employer waiting period defaults to seven days and can be set from
  one to 365 days.
- A [separate inbox task](docs/autopilot.md#track-employer-replies)
  can match Gmail or Outlook confirmations, rejections and interview
  requests to the log and ledger. Ambiguous matches stay open for review.
- [Eight assistant guides](docs/harnesses.md) include ready-to-use
  shortlist tasks or skills. Run `jobhawk harness` to list them offline.

### Updating

[Update the installation](docs/local.md#upgrading-to-jobhawk) and restart
any persistent loop. Existing permissions stay in place. Use
`jobhawk autopilot holds` for details or `jobhawk autopilot holds --summary`
for counts after a run. Replacing a plan resets its latest report and
hold list. It keeps previous files, application history and waiting periods.

## 2.5.1

Jobbird became JobHawk. If you still use the old name or folders, follow
the [migration steps](docs/local.md#moving-from-jobbird) to preserve
history and duplicate checks. [Earlier releases](https://github.com/hannsxpeter/jobhawk/releases)
are available on GitHub.
