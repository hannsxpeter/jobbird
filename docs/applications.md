# What gets a resume and cover letter noticed?

Start with the work the employer needs done. Give the reviewer a concrete
reason to believe you can do it. Make the file readable and answer the
actual application questions. Each of those steps solves a different problem.

[Try the review](#try-the-review) · [See a worked example](#one-vacancy-two-documents) · [Use Agent Reach](review.md#agent-reach)

## What the evidence supports

| Finding | How to use it | Limit |
| --- | --- | --- |
| In a randomized experiment with nearly half a million jobseekers, access to resume writing suggestions raised hiring by **8% in relative terms**. [NBER working paper](https://www.nber.org/papers/w30886) and [MIT's account of the intervention](https://mitsloan.mit.edu/ideas-made-to-matter/job-seekers-ai-boosted-resumes-more-likely-to-be-hired) | Fix spelling, grammar, ambiguous wording and needless repetition. Read the final version aloud. | The study involved new entrants to one online marketplace. It tested editing help. It cannot tell you your odds or how an entire AI-written resume would perform. |
| A study following **183 Canadian co-op applicants** linked clear, detailed, organized writing across the two documents with more interviews per application and shorter searches. [Wingate and colleagues](https://doi.org/10.1111/ijsa.70022) | Put the relevant work near the top. Give one specific example and explain what you did. | Observational study of students. It cannot isolate the benefit of adding an optional letter. |
| After an AI letter tool became available on one labor platform, letters resembled postings more closely, but that resemblance became a weaker predictor of callbacks. [Cowles Foundation working paper](https://cowles.yale.edu/research/cfdp-2577-signaling-age-ai-evidence-cover-letters) | Use the employer's terminology when accurate. Give evidence the employer could ask you about in an interview. | A change in correlation says little about the effect of any individual letter. |
| Greenhouse documents [resume parsing problems](https://support.greenhouse.io/hc/en-us/articles/200989175-Unsuccessful-resume-parse) and separately supports [employer-configured rejection rules](https://support.greenhouse.io/hc/en-us/articles/360000653472-Auto-reject). | Keep essential text in the body, check reading order and verify eligibility questions carefully. | A parsing failure can leave the file attached. Screening rules depend on the employer. A keyword count cannot reproduce them. |

These findings inform the following editorial choices. They do not establish
a universal winning template, page count, keyword threshold or ATS score.
[Harvard's career center](https://careerservices.fas.harvard.edu/ai-resumes-and-cover-letters/)
also recommends reviewing suggestions against your own experience and voice.

## One vacancy, two documents

A fictional operations team needs someone to reconcile sales and refunds
before its Monday review. The candidate's notes say they joined order and
refund records in SQL, found duplicates and added a weekly exception list.
They have no documented time savings. The posting mentions Tableau but
the notes say nothing about it.

**Resume**

A vague bullet such as "Responsible for sales reporting" buries the work.
Give the reader the action, method and consequence.

> Joined sales and refund records in SQL and flagged duplicate orders
> in a weekly exception list.

**Cover letter**

Use the letter to explain a decision or constraint that a short bullet
leaves out. Here is one possible paragraph from the same facts.

> Your posting asks who will check refunds before the Monday sales meeting.
> When I joined our order and refund records, I found duplicate orders.
> I put those rows on a separate list so the team could review them each
> week. That reconciliation work is what drew me to this role.

**What stays out**

No invented percentage, savings, proficiency in Tableau or claim that the
new employer has a duplicate-order problem. Ask whether the candidate has
used Tableau. If so, get an example. Otherwise flag the gap. A skill
mentioned in a course, a negation or a job objective needs context too.

## Decide whether to write a letter

1. Follow the employer's instructions on format, prompts, assistance and
   length. Respect a request for no letter. If two instructions conflict,
   check the current employer page before continuing.
2. If required, address the prompt directly. If optional, include a letter
   when it adds useful information, such as a career change, a work sample
   or a decision that explains your contribution. Skip filler.
3. Name the right role and company. Explain one reason for this particular
   job. Support it with one relevant example. A formal letter can close with
   a simple expression of interest. A [cold email](cold-email.md) has a
   different purpose and never substitutes for an application.
4. Remove placeholders. Compare dates, titles, numbers and names across
   the resume, letter and form. Confirm every claim with the person.

## Try the review

In chat, after finding a promising opening, ask your assistant to do the following.

```text
Prepare my application for the strongest verified match. Show the two
most important duties and where my resume supports each one. Tell me
which facts are missing. Suggest exact resume edits. If a letter is
required or adds evidence, draft it in my voice and explain what it adds.
Flag any questions I must answer myself. Leave submission to me.
```

To make a copy for one posting, use the [offline resume builder](resume-builder.md).
Review which examples it selects first and what still needs evidence. Open
the saved file before using it with `prepare`. Keep the original as your master.

In a [local checkout](../README.md#run-a-local-search), use the employer
posting URL from the shortlist, preferably `review_url`. These commands
use illustrative paths. Replace the example URL with the employer listing.

```sh
python3 -m jobhawk prepare resume.docx "https://example.org/jobs/analyst"
python3 -m jobhawk prepare resume.txt "https://example.org/jobs/analyst" --letter letter.md --json
```

For a completely offline review, supply the posting text or the
[visible field labels](review.md#read-a-form-offline). Supplying either
disables all board requests. This example uses a fictional employer.

```sh
python3 -m jobhawk prepare resume.txt https://example.org/jobs/analyst --text posting.txt --fields fields.json --letter letter.md
```

The CLI checks the materials and returns a plan. The assistant writes edits
and drafts in chat when you ask. With local MCP, use `prepare_application`
and the `application_draft` prompt. The assistant needs your actual work
examples in context to write accurately. A server-side resume stays local.

See [platform coverage](platforms.md) for the `application` instructions
that accompany each review. The suggested route never gives permission
to submit.

### Read the report

- **Stop** means the opening looks closed or a firm constraint conflicts.
- **Verify** means check the employer, application requirements or
  conflicting evidence. LinkedIn and offline inputs are unverified.
- **Review** means a recognized public posting was found and can be reviewed.
  Check the fit and priority separately. A weak match can still be open.

A required answer about a letter does not by itself make the letter
mandatory. If the wording is unclear or the instructions contradict the
form, verify with the employer.

The `preparation` section points to matching terms by nonempty line in
extracted resume text. Check the surrounding words. A missing term can
mean different phrasing or incomplete extraction. The letter check flags
terms to verify, possible placeholders and an accidental duplicate of the entire resume. It cannot
verify claims, inspect the visual layout or guarantee how an ATS parses a
file. Follow the employer's format requirements. When possible, copy the
exported document into plain text and check names, roles, dates and order.

Read each question in the employer's own form. The applicant controls work
authorization, availability, compensation, consent, attestations and
voluntary disclosures. The `prepare` command keeps this review local to your session.
Private files belong outside the repository.

## Where submission happens

[Agent Reach](https://github.com/Panniantong/Agent-Reach/blob/6b0b283ef90c6078ba1e49d84bfd8b1b24b05722/docs/README_en.md)
offers read-only research. For a lead it finds, locate the same role on the
employer's site and check its job ID and location. Use that listing to
prepare materials. Never treat a search snippet as an open application.

[Greenhouse](https://developers.greenhouse.io/job-board.html) and
[Lever](https://github.com/lever/postings-api)
require employer credentials for their submission APIs.
[Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api)
publishes candidate application links. JobHawk points back to a recognized
job page when the review permits it. The applicant uses the employer's
own form and checks any extra questions before submitting.

On supported hosted pages, [assisted apply](assisted-apply.md) can enter
contact details and attach the approved file. The applicant approves
each submission by default or explicitly authorizes one automatic run in
a local terminal. For a recurring search that can submit, see [Autopilot](autopilot.md).
Check the [screening outlook and ATS readiness](profile-dna.md) before choosing a version.
[Employer integrations](assisted-apply.md#employer-integrations)
require separate access. Record applications made elsewhere in the
[local log](assisted-apply.md#application-log) to avoid repeats.
