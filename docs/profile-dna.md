# Profile DNA and ATS readiness

A short CV can leave years of useful work unexplained. JobHawk builds a
working profile for each role, checks a posting against it and helps you
recover examples you might have forgotten.

## Try a role change

A systems analyst might have written “Supported the rollout of a new
inventory system.” A project manager posting mentions user acceptance
testing. JobHawk can ask who organized testing, recorded issues and followed
up. You might remember that you coordinated testing for three stores, while
a manager signed off. That distinction matters.

| Evidence | What JobHawk does with it |
| --- | --- |
| CV, resume or LinkedIn export you supply | Indexes employment, dates, education, training, certificates, skills, projects and volunteering. Keeps excerpts and source line numbers. |
| Related duties | Suggests transferable examples for a target role without changing your past titles. |
| Employer and peer context | Looks for responsibilities worth asking about. Public context stays separate from personal facts. |
| Your answer | Saves the detail locally. You choose whether to include it in a new CV draft. |
| Missing skill or qualification | Suggests a work sample, training, qualification check or a better-fitting job. A writing change cannot create experience. |

For instance, compare the work described for [systems analysts](https://www.onetonline.org/link/summary/15-1211.00)
and [project management specialists](https://www.onetonline.org/link/details/13-1082.00).
Use those descriptions to prompt your memory. Keep the actual title and scope
of your contribution.

## Check a job before applying

With [JobHawk installed](local.md), save the public job description as
`posting.txt`. Use a private directory. This works offline.

```sh
jobhawk profile "analyst.docx" --role "Project Manager" --job "posting.txt"
```

You’ll see a **screening outlook** based on the duties and evidence in the
CV. Promising, possible, unlikely and unknown describe how well the written
evidence fits. They cannot predict the interview, competition or final
hiring decision. Check the full posting for unrecognized requirements.

When reliable posted pay or government wage quartiles are available,
JobHawk automatically suggests a [private pay range and an amount to ask for](salary.md).
Your stated amounts take priority. Check the employer's actual offer
separately. A suggestion never fills in a pay question for you.

The **ATS check** looks at what an applicant tracking system might read.
It checks extracted text, contact placement, section headings and recognizable
posting terms. Word documents get additional layout checks. Confirm PDF
reading order yourself. A scan may need OCR before JobHawk can read it.
No check guarantees a particular employer's software will accept a file.

- **Ready** means no issue was detected by these checks.
- **Review** gives you suggested fixes. Minor formatting suggestions alone
  do not prevent automatic submission.
- **Blocked** means the file needs attention before automatic use.

A required gap can block a strong match. Add a term only if your work or
training supports it. Optional terms are suggestions. A known qualification
missing from the approved file needs a document update. The [decision tree](decision-tree.md)
also checks eligibility, effort and where to apply.

## Recover details and make a new CV

```sh
jobhawk profile "analyst.docx" --role "Project Manager" --job "posting.txt" --review --draft "projects-v2.docx"
jobhawk profile "projects-v2.docx" --role "Project Manager" --job "posting.txt"
```

Type a factual sentence for each relevant question. Include the setting,
what you did and a verifiable result. Press Enter to skip, or type `-` to
remove an earlier answer to that question. Choose which details to include.
The draft uses the extracted original text in a new single-column Word file
and appends the selected details. It cannot preserve the layout of the source.
Check the reading order, move examples under the correct employer, then review
your contact details, dates and claims. No answer goes to an employer on its own.

When the document is accurate, approve the updated file in [Autopilot setup](autopilot.md).
On the next due search, JobHawk evaluates live openings again. A hold before
reservation can clear if the evidence now fits. A recorded attempt is never
retried automatically.

## What happens in the background

Autopilot builds profiles at setup and refreshes the selected role during
each pass. `profile` alone is a private preview. Use `--save` to load
and update a role's local snapshot. Use `--review` to revisit questions.
Specify the same CV and `--role` as your plan. A new file version gets a new
profile. Answers for an unchanged CV can be useful in multiple roles.
Use `--json` for the source lines, profile and detailed checks. Review
that output before sharing it.

### What a research plan means

The `research_plan` field lists topics you can review. For a specialized
title, JobHawk can suggest a broader occupation to research. An unclear
title can leave that topic blank even if the plan includes a school or a
past employer. A topic alone says nothing about your qualifications or
whether a search has run. Preview a fresh plan without changing saved
profiles or approvals with `jobhawk profile "resume.docx" --json`.

## Two kinds of company research

JobHawk keeps two sets of notes even if you apply to a former employer.

| Research | Starting point | What to look for |
| --- | --- | --- |
| Past employer | Your original title, dates and CV evidence | Which responsibilities might you have left out? Check what that role involved at the time. |
| Prospective employer | A verified opening and its requirements | Which current priorities match a project you can describe? Which requirements need stronger evidence? |

For example, a former employer's team description might mention planning
acceptance tests. Compare that with “supported a rollout” on your CV.
Did you organize the test sessions, attend them or fix issues afterward?
A new employer might want someone to coordinate testing. If you organized
the sessions, that is an example to highlight. If you attended them, say
what you checked and how you reported problems.

The local `profile` command and MCP `profile_dna` never run these searches.
In [Autopilot setup](autopilot.md#choose-research-sources), review each
destination and its exact queries before approving either kind of research.
Press Enter to skip either one. Choosing a search source or approving
an application grants no research permission.

- **History** queries can reveal employers, roles, schools, training or
  volunteer organizations. Check even short topics before approving them.
- **Hiring company** queries can reveal your interest in an employer.
  [Choose board account names](autopilot.md#research-a-hiring-company-online)
  separately. Only a verified opening with a matching account can trigger
  its approved query. JobHawk keeps your work history out of that query.

| Research source | What leaves your computer |
| --- | --- |
| Wikipedia | A short topic goes to `en.wikipedia.org/w/rest.php/v1/search/page` through [MediaWiki REST](https://www.mediawiki.org/wiki/API:REST_API/Reference/Sample_code:Search_pages/en). Treat results as basic background. A board name such as `papermuseum` may match the wrong organization or nothing at all. |
| [SearXNG](https://docs.searxng.org/dev/search_api.html) | The full approved query goes to `http://127.0.0.1:8080/search`. Enable JSON and review which upstream engines receive it before approval. |
| Exa | With Exa discovery and no separate research provider list, approved queries go only to `mcp.exa.ai`. Previous approvals never extend to Wikipedia or SearXNG. |

### When a lookup has no results

Each run can check one history topic and one hiring company. With Wikipedia
or SearXNG, JobHawk tries providers in order until one returns usable
snippets. An empty response, error or rate limit can move the same topic
to the next approved provider. A failed or rate-limited provider is skipped
for the rest of that run, including SearXNG if it failed during discovery.

If discovery fails entirely, online lookups pause. With Exa research,
lookups also pause when Exa discovery fails, is skipped or hits a rate limit.

When providers run out, check `errors` and the two research statuses in
the local report. `unavailable` can mean no usable results or no verified
posting. JobHawk never follows result links or adds an unapproved source.
It remembers up to 64 hiring company queries per profile, normally for
30 days with results or one day for an empty search. A provider failure
alone doesn't count as a completed Wikipedia or SearXNG search. The next
run gives another eligible employer a turn before retrying that lookup.

If a CV topic changes, review the new query in setup. Separately approved
hiring company checks can continue. Changing research providers keeps
your saved questions and starts a fresh set of search results.

Read the findings and source links with
`jobhawk profile "analyst.docx" --role "Project Manager" --save`,
using the same role and CV version as setup. Confirm the company and dates
before relying on a snippet. No one else's experience becomes your own.

### Use verified examples on your profile

With your approval of the exact searches, an assistant can also compare
public employer descriptions and team accounts. Ask for a LinkedIn headline,
an About section and two examples to feature. For GitHub, choose a public sample you own, write
how to reproduce it, and [pin it to your profile](https://docs.github.com/en/account-and-profile/how-tos/profile-customization/pinning-items-to-your-profile).
Use synthetic data for any example based on confidential work. No public
profile is edited automatically.
