# Profile DNA and ATS readiness

A short CV can leave years of useful work unexplained. Jobbird builds a
working profile for each role, checks a posting against it and helps you
recover examples you might have forgotten.

## Try a role change

A systems analyst might have written “Supported the rollout of a new
inventory system.” A project manager posting mentions user acceptance
testing. Jobbird can ask who organized testing, recorded issues and followed
up. You might remember that you coordinated testing for three stores, while
a manager signed off. That distinction matters.

| Evidence | What Jobbird does with it |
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

With [Jobbird installed](local.md), save the public job description as
`posting.txt`. Use a private directory. This works offline.

```sh
jobbird profile "analyst.docx" --role "Project Manager" --job "posting.txt"
```

You’ll see a **screening outlook** based on the duties and evidence in the
CV. Promising, possible, unlikely and unknown describe how well the written
evidence fits. They cannot predict the interview, competition or final
hiring decision. Check the full posting for unrecognized requirements.

The **ATS check** looks at what an applicant tracking system might read.
It checks extracted text, contact placement, section headings and recognizable
posting terms. Word documents get additional layout checks. Confirm PDF
reading order yourself. A scan may need OCR before Jobbird can read it.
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
jobbird profile "analyst.docx" --role "Project Manager" --job "posting.txt" --review --draft "projects-v2.docx"
jobbird profile "projects-v2.docx" --role "Project Manager" --job "posting.txt"
```

Type a factual sentence for each relevant question. Include the setting,
what you did and a verifiable result. Press Enter to skip, or type `-` to
remove an earlier answer to that question. Choose which details to include.
The draft uses the extracted original text in a new single-column Word file
and appends the selected details. It cannot preserve the layout of the source.
Check the reading order, move examples under the correct employer, then review
your contact details, dates and claims. No answer goes to an employer on its own.

When the document is accurate, approve the updated file in [Autopilot setup](autopilot.md).
On the next due search, Jobbird evaluates live openings again. A hold before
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

With `--research`, setup shows the proposed queries. A run can send one
approved topic to Exa after discovery, up to twelve distinct queries per
role and CV version. Employer and school names can identify your work or
education history. Skip research if those searches are sensitive. Topics
can include general duties, company-specific roles, comparable work,
education, credentials and volunteer organizations. Ambiguous names may
be left out. Index snippets are leads. Jobbird stores public source links
and excerpts locally without visiting people's profiles. Check sources and
dates yourself before relying on a comparison. A rate limit pauses research.

The assistant can also compare public employer descriptions and team
accounts you authorize. Ask for a LinkedIn headline, an About section and
two examples to feature. For GitHub, choose a public sample you own, write
how to reproduce it, and [pin it to your profile](https://docs.github.com/en/account-and-profile/how-tos/profile-customization/pinning-items-to-your-profile).
Use synthetic data for any example based on confidential work. No public
profile is edited automatically.
