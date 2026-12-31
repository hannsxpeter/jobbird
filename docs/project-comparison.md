# What we learned from other job search tools

After reading ten postings, how do you decide which skill is worth
working on, what to rehearse and which applications need attention?

Version 2.0 could assess a posting and keep a record of each attempt. It left
people to put the answers together. With [JobHawk 2.5.1](next-steps.md)
you can check fresh leads, work through longer applications and track
what happens after applying.

## Where other tools go further

| Project and evidence | Advantage over version 2.0 | What we used in 2.5 |
| --- | --- | --- |
| Career Ops has an [interview planner](https://github.com/career-ops-hq/career-ops/blob/833407408a423cb2f0b8f0a8608d42038087d753/modes/interview/plan.md), a [follow-up calculator](https://github.com/career-ops-hq/career-ops/blob/833407408a423cb2f0b8f0a8608d42038087d753/followup-cadence.mjs) and [outcome analysis](https://github.com/career-ops-hq/career-ops/blob/833407408a423cb2f0b8f0a8608d42038087d753/analyze-patterns.mjs). | Connects interview timing, application history and what happened after applying. | A practice plan with a time budget and a list of status checks. Show counts by stage and channel. No prediction from a handful of replies. |
| AI Job Search compares jobs in [upskill](https://github.com/ai-job-search-dev/ai-job-search/blob/51fd2300f0624f74175253841d83831b75ab53aa/.claude/skills/upskill/SKILL.md) and organizes [interview examples](https://github.com/ai-job-search-dev/ai-job-search/blob/51fd2300f0624f74175253841d83831b75ab53aa/.claude/skills/job-application-assistant/07-interview-prep.md). | Its larger archive can show repeated requirements and guide a learning plan. | Count repeated gaps within a shortlist. Ask what the person actually did before suggesting a story. No archive or extra model needed. |
| [JobNavigator](https://github.com/vesaias/JobNavigator) has [application and interview records](https://github.com/vesaias/JobNavigator/blob/2754a8572f6ac991580a1a237645566d1b1bf085/backend/api/routes_applications.py#L27-L65) and a self-hosted dashboard. | A user can manage multiple profiles, compare resumes and keep interview records beyond a single run. | Review a snapshot or import one run at a time into a private timeline. Add interview and offer events for each anonymous ID. |
| [Interview Coach](https://github.com/noamseg/interview-coach-skill) matches a bank of stories to questions and runs mock interviews. | Supports extended coaching and negotiation. | Give the applicant a short rehearsal they can use on paper or in a chat. A skill mention is a prompt to recall an example, never proof of one. |

## Which gaps did we close?

| What we studied | What JobHawk now does | Where it stops |
| --- | --- | --- |
| [FreeHire's career index](https://github.com/strelov1/freehire/blob/62a90dcd71d50eadd487fd66126916bebcbf1dad/internal/api/handler/search.go) and [JobSpy's filters](https://github.com/speedyapply/JobSpy/blob/c3faa19e3cfbf509b623e15f0add276a36986822/jobspy/__init__.py#L63-L87) | [Choose extra sources](platforms.md#check-recent-listings), filter listings by age and rank them locally. Each lead retains its source and link. | One batch per selected provider. The applicant checks that a job is still open. Neither FreeHire nor JobSpy runs inside JobHawk. |
| Repeating sections in [FormFilla](https://github.com/AhmadHassan-BTed/FormFilla) and multiple pages in [Workday Autofill](https://github.com/HarshadLambate/workday-autofill) | [Review questions by page and entry](review.md#read-a-form-offline), including repeated positions or degrees, changed fields and missing answers. | The checklist works from supplied information. The applicant handles ambiguous answers, consent, sign-in and complex pages. |
| [AIHawk](https://github.com/feder-cr/Jobs_Applier_AI_Agent) links an application to a resume version in its [sender](https://github.com/feder-cr/Jobs_Applier_AI_Agent/blob/a0ed6e1d30ec79c73b411659baf17ccd4a1dc3c7/crates/server/src/applications/send.rs#L25-L54). | [Compare a local CV](next-steps.md#check-the-cv-version) with the version listed for a reported attempt. Check changed files before applying elsewhere. | A short version label can help identify a file. It cannot prove an employer received it. AIHawk's separate submission service is outside this project. |
| Longer-term tracking in [Career Ops](https://github.com/career-ops-hq/career-ops) and [AI Job Search](https://github.com/ai-job-search-dev/ai-job-search) | [Save anonymous stage changes](next-steps.md#keep-a-private-timeline), count outcomes by route and see upcoming checks. | No automatic mailbox reconciliation, follow-up messages or hiring predictions. A person records the outcome. |

## What remains open

The comparison also surfaced features that would need separate work.
JobHawk has no hosted dashboard for managing multiple candidates, no
automatic negotiation coach and no general-purpose browser extension.
This release keeps existing plans and the duplicate log independent of
the new research, coaching and tracking tools.

## How we compared them

We used GitHub's [job search](https://github.com/topics/job-search),
[job application](https://github.com/topics/job-application) and
[job hunting automation](https://github.com/topics/job-hunting-automation)
topics and the [Towards AI roundup](https://pub.towardsai.net/github-repos-job-search-claude-code-codex-4a0db1e33e2f)
to find projects. We checked the maintainers' descriptions and selected
source files linked above. Links to specific revisions identify the code
we inspected. We compared workflows. Hiring success rates were outside the scope
of the review. No competitor code was imported and no live applications
were made.

Keep real resumes, employer notes and application histories out of public
forks. A search index might miss jobs. A browser integration may conflict
with site rules or stop working when a form changes. Check the
[platform guide](platforms.md) and review every new claim before it goes
into a CV.
