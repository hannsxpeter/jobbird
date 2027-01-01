# What we learned from other job search tools

After reading ten postings, how do you decide which skill is worth
working on, what to rehearse and which applications need attention?

Version 2.0 could assess a posting and keep a record of each attempt. It left
people to put the answers together. The [2.5 tools](next-steps.md)
added checks for fresh leads, longer applications and progress after
applying. [Version 2.6.0](../CHANGELOG.md) adds automatic profile and
resume selection, a hold list and separate inbox checks.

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
| Longer-term tracking in [Career Ops](https://github.com/career-ops-hq/career-ops) and [AI Job Search](https://github.com/ai-job-search-dev/ai-job-search) | [Save anonymous stage changes](next-steps.md#keep-a-private-timeline), count outcomes by route and see upcoming checks. | The timeline stays manual. A separate [Autopilot inbox check](autopilot.md#track-employer-replies) can update the connected application log and ledger. |

## Resume builders

Before the offline builder, JobHawk could check a CV against a posting, ask for
missing facts and append approved answers to a Word draft. Someone with
a good CV still had to rearrange the evidence, rebuild each version and
check the result. The [resume builder](resume-builder.md) connects those
steps. We used the [resume builder](https://github.com/topics/resume-builder),
[resume maker](https://github.com/topics/resume-maker),
[online builders](https://github.com/topics/online-resume-builder) and
[LaTeX builders](https://github.com/topics/latex-resume-builder) directories
to compare the following workflows.

| Project | Strength we studied | What JobHawk uses |
| --- | --- | --- |
| [Reactive Resume](https://github.com/reactive-resume/reactive-resume) | Visual editing, reversible versions, application tracking and [PDF character checks](https://github.com/reactive-resume/reactive-resume/blob/d7c902319476e79859281678d5dfef2f4325ede7/apps/web/src/features/resume/export/render.ts). | Keep a master copy, show the proposed moves before writing, identify the exported file and check its text. The applicant chooses which file to use. |
| [RenderCV](https://github.com/rendercv/rendercv) | [Validated sections](https://github.com/rendercv/rendercv/blob/d7414127c931a3b6095017bcf95e44d0e61798bd/src/rendercv/schema/models/cv/cv.py) and a design independent of the content. | Edit the same structured source across roles and switch spacing without changing facts. JobHawk uses its own small JSON format. |
| [OpenResume](https://github.com/xitanggg/open-resume) | A local [PDF parser](https://github.com/xitanggg/open-resume/blob/4f8255a2c763479837f69f1dccf2a3338730cd79/src/app/lib/parse-resume-from-pdf/index.ts) groups text into lines and sections. | Show what survived extraction from the original. Check the generated Word or PDF text against the intended order. |
| [sadanandpai/resume-builder](https://github.com/sadanandpai/resume-builder/blob/a056c1757cdd04104adb17a84493528060b3f254/USER_GUIDE.md) | Quick template selection and [editable imports](https://github.com/sadanandpai/resume-builder/blob/a056c1757cdd04104adb17a84493528060b3f254/src/modules/builder/nav-bar/normalizeImportedResume.ts). | Offer a compact layout and make it easy to reopen a draft. Keep all content even when it takes a second page. |
| [ResumeSkills](https://github.com/Paramchoudhary/ResumeSkills) | Separate prompts for bullet writing, evidence, tailoring and [managing versions](https://github.com/Paramchoudhary/ResumeSkills/blob/74ae19e7c62b0516d1c298328e5544976c12da5d/skills/resume-version-manager/SKILL.md). | Show which source lines might support a requirement, ask about unclear outcomes and leave unsupported claims out. |
| [YAMLResume](https://github.com/yamlresume/yamlresume) and [EasyLaTeXResume](https://github.com/aniketbankapur02/LaTeX-Resume-Builder) | Consistent typesetting across versions and a choice of layouts. | One document supplies every output. Neither a TeX installation nor a hosted editor is needed. |
| [CVAurum](https://github.com/akhil-dara/CVAurum) and [SimpleResu.me](https://github.com/vydyas/Free-Resume-Builder-Simple-Resume) | Switching between the document, layout options and parsing checks. | Compare source and draft checks, then inspect the actual file. A successful text check cannot establish how an employer will rank someone. |

JobHawk leaves free-form editing to your preferred editor or assistant.
The local builder supports two single-column designs. It does not include
a drag-and-drop editor, shared public links, OCR, automatic cloud backups
or imports of other builders' proprietary formats. We examined source
and documentation. We did not measure hiring outcomes or copy builder
code, templates or agent instructions.

## What remains open

The comparison also surfaced features that would need separate work.
JobHawk has no hosted dashboard for managing multiple candidates, no
automatic negotiation coach and no general-purpose browser extension.
The [timeline](next-steps.md#keep-a-private-timeline) and interview
practice stay independent of automatic applications. Separately authorized
[inbox checks](autopilot.md#track-employer-replies) can update the connected
log and ledger.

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
