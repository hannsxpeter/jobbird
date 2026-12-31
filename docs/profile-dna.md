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

Both passes stay local when you [set up Autopilot without Exa](autopilot.md#choose-search-sources).
With Exa, each pass needs separate permission for online research.
For history, review the exact queries in setup. They can
reveal past employers, schools, training or volunteer organizations.
For hiring companies, [choose public board names](autopilot.md#research-a-hiring-company-online)
and review each exact query in setup. JobHawk checks the name against
a verified vacancy and keeps your work history out of the query. A
search can still reveal your interest in that employer.

A pass can look up one history topic and one prospective employer.
A rate limit pauses lookups. Prospect searches use only verified board
identifiers of 2 to 40 letters. Other identifiers keep local notes.
JobHawk caches up to 64 employer queries per profile for 30 days, or
one day for an empty result. Check the two statuses in your local report.
Read the findings and source links with
`jobhawk profile "analyst.docx" --role "Project Manager" --save`,
using the same role and CV version as setup. Confirm the company and dates
before relying on a snippet. No one else's experience becomes your own.

The assistant can also compare public employer descriptions and team
accounts you authorize. Ask for a LinkedIn headline, an About section and
two examples to feature. For GitHub, choose a public sample you own, write
how to reproduce it, and [pin it to your profile](https://docs.github.com/en/account-and-profile/how-tos/profile-customization/pinning-items-to-your-profile).
Use synthetic data for any example based on confidential work. No public
profile is edited automatically.
