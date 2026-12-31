# Which jobs are worth your time?

Before automatic submission, the [screening and ATS review](profile-dna.md)
checks the CV against the actual posting. A missing required credential,
unclear evidence or unreadable file can hold a strong match. Resolve the
gap, check the new document and approve the version in [Autopilot](autopilot.md).
A screening outlook describes the available evidence. The chance of an offer remains unknown.

Use this guide once per opening, even if you found it on LinkedIn, in an
email and on the employer's site. Compare the routes the employer accepts.
JobHawk applies this tree automatically. Try `python3 -m jobhawk demo`
to compare four fictional openings. No account or setup is needed.

Each search result includes `rank` and a `decision` with fit, status,
constraints, priority, effort, estimated minutes, route and next step.
`inspect` returns the same decision for a single listing. The local
rules estimate effort for the applicant. They cannot predict an interview.

## 1. Check the opening

```mermaid
flowchart TD
    A{"Is the opening current?"}
    A -->|Closed| X["Skip"]
    A -->|Unconfirmed| U["Verify with the employer"]
    A -->|Confirmed| B{"Any hard constraints?"}
    B -->|Conflict| Y["Skip"]
    B -->|Unclear| V["Check the specific requirement"]
    B -->|All met| F{"How well does the work fit?"}
    F -->|Weak| Z["Skip"]
    F -->|Unclear| W["Check the core duties"]
    F -->|Strong or moderate| C{"Is an accepted route clear?"}
    C -->|No| R["Check application instructions"]
    C -->|Yes| D["Compare effort below"]
```

**Verify first.** Check the [original posting](review.md#inspect-a-link)
for the employer, requisition, location and deadline. A hiring post or
email can point to a vacancy. A recent date alone cannot confirm it.
After resolving an unknown, return to that question.

**Hard constraints** include an explicit work location, a mandatory
credential or the candidate's stated minimum pay. Missing information
is a reason to check. Never infer work authorization from a resume.

**Fit** comes from examples of the work. A strong fit has evidence for
the main duties at a similar level. A moderate fit has relevant experience
and a clear, learnable gap. A weak fit has little overlap with the core
work. A missing keyword alone cannot establish a gap.

The local matcher looks for actions and nearby subjects in both the resume
and the job, such as building dashboards and automating reports. It also
checks role titles, seniority and skills. It may miss synonyms, split
sentences or work outside its English vocabulary. Watchlists without a
resume can show a preference match but cannot establish a strong fit.

A public employer board can confirm a listing. JobHawk treats remote feed
results, LinkedIn leads and pasted text as unverified until checked. An
explicit closure overrides an open flag. The local constraint check can
flag location, authorization, credentials and pay. It also checks required
form questions for eligibility conditions. `clear` means no
specific unresolved condition was detected. Always confirm eligibility.

## 2. Compare application routes

Follow any required route. If the employer accepts several, prefer the
one they recommend. Otherwise choose the least work that still lets you
show the strongest relevant evidence. Count every required step once.
If both a form and an email are mandatory, check the combined time.
Optional outreach is separate. A message only replaces a form when the
employer explicitly accepts it as the application.

| What the route requires | Example effort | Planning estimate |
| --- | --- | --- |
| Ready resume and contact details only, including a confirmed short Easy Apply form | Very low | Up to 5 min |
| Short screening questions or a brief email accepted as the full application | Low | 6 to 10 min |
| Several work history fields and screening questions | Medium | 11 to 20 min |
| Tailored letter, detailed work history or several written answers | High | 21 to 44 min |
| A required assessment or new portfolio sample | Very high | 45 min or more |

These are starting estimates for the applicant's time, rounded to whole
minutes. Use the actual [form requirements](review.md#read-a-form-offline)
and any stated assessment duration. An existing portfolio link takes
less work than a new sample. If a required step is hidden or the estimate
crosses the 10-minute cutoff, mark effort **unknown** until you can check.

The local estimator starts with five minutes for a ready resume and
contact details. It adds time for required questions and documents.
A stated application duration takes precedence over a general estimate.
JobHawk checks up to five public Greenhouse forms per search. For other
roles it relies on posting instructions or supplied evidence. A platform
name alone never sets the time. A check can miss later or conditional steps.

A required yes or no question about a cover letter counts as a short
answer. A required letter upload counts as writing a letter. With a
ready resume and no other steps, JobHawk estimates seven minutes for
the first form and 25 for the second. These are planning estimates.
Check [letter instructions and conflicting signals](applications.md#decide-whether-to-write-a-letter)
before preparing documents.

## 3. Set the priority

```mermaid
flowchart TD
    A{"Total time for the chosen route?"}
    A -->|Unknown| B["Check effort first"]
    A -->|Up to 10 min| C{"Fit for a short application?"}
    A -->|Over 10 min| D{"Fit for a longer application?"}
    C -->|Strong| Q["Quick win"]
    C -->|Moderate| O["Opportunistic"]
    D -->|Strong| I["Worth investing"]
    D -->|Moderate| S["Skip for now"]
```

Do quick wins first. Reserve time for strong matches that need more work,
especially near a deadline. Use spare time for opportunistic applications.
Revisit a deferred role if you find a shorter accepted route or stronger
evidence of fit.

JobHawk sorts quick wins first, then roles worth investing in, opportunistic
roles, unresolved checks, deferred roles and skips. Within each group it
prefers stronger fit, then shorter known times, then more matching terms.
Unknown effort never counts as zero. Confirmed applications and unverified
leads keep their own status. A lead can rank first in its group and still
need verification.

### Same opening, different routes

In this fictional example, a strong match appears in a hiring post and
on an employer's careers page. The employer requires a 25-minute form.
The hiring manager invites questions by email. A five-minute note would
still leave the form to complete, so the role is **worth investing**.
If the employer instead accepts a resume by email as a complete,
equally preferred application, the role becomes a **quick win**.

Ranking stops at the recommendation. You decide whether to apply.
For a verified, supported job you can start [assisted apply](assisted-apply.md)
separately. [Autopilot](autopilot.md) needs a separate local authorization
for each route. An approved email application or cold pitch uses the
same hourly slot as a form. If an email route is selected, the runner
leaves the form alone. An introduction may still leave a formal
application to complete.

## Rank a supplied shortlist

The [skill summary](next-steps.md#spot-repeated-gaps) looks across
the ranked list for recurring missing evidence. Use the `trends` field
in JSON output to see how many jobs qualified and which were excluded.
A repeated gap changes neither the order nor the submission rules.

Use this optional path to combine evidence from web search, public boards
and job alerts. Normal resume discovery needs no additional file. Save
a private list outside the checkout, or try these fictional examples.

```json
[
  {
    "company": "Example Works",
    "title": "Senior Data Analyst",
    "url": "https://example.org/jobs/1",
    "description": "Build sales dashboards in SQL. Automate weekly reports in Excel.",
    "status": "open",
    "routes": [
      {"kind": "form", "minutes": 25, "preference": "required"},
      {"kind": "email", "minutes": 5}
    ]
  },
  {
    "company": "Example Studio",
    "title": "Senior Data Analyst",
    "url": "https://example.org/jobs/2",
    "description": "Build sales dashboards in SQL. Automate weekly reports in Excel.",
    "status": "open",
    "fields": [{"label": "Resume", "type": "file", "required": true}]
  }
]
```

```sh
python3 -m jobhawk rank "$HOME/Documents/resume.docx" "$HOME/Documents/openings.json" --json
```

For MCP, pass the array as `openings` to `rank_jobs` with the configured
resume or redacted `resume_text`. The command and tool make no network
requests and write no history. The CLI accepts a UTF-8 JSON file up to
512 KiB. Each report reflects what you supplied.

- Provide 1 to 50 distinct public openings. Include `company`, `title` and
  a public HTTPS `url`. Include `description` and `location` when available.
  Combine routes for the same job in one entry. Use the employer's direct
  listing URL when verified. For custom sites, use a unique path or one
  numeric `jobId`, `job_id`, `requisitionId`, `requisition_id` or `gh_jid`.
  On `/viewjob` links JobHawk also recognizes a single hexadecimal `jk`
  value of 6 to 32 characters. It removes common tracking and language
  parameters such as `gh_src` and `lang`. If an unknown
  parameter could be the only job ID, use the employer's direct link.
- Set `status` to `open` only after checking the employer. The default is
  `unverified`. Use `closed` for a known closure. A LinkedIn URL alone
  stays unverified. Leave `constraints` out for automatic checks. Supply
  `clear`, `check` or `conflict` only with additional evidence.
- Leave `fields` and `routes` out to infer the route from posting text.
  For one form, supply [visible fields](review.md#read-a-form-offline).
  Alternatively, supply up to three accepted `routes`, once per `kind`
  (`form`, `email` or `easy_apply`). Include the total `minutes` from 1
  to 1440, or omit if unknown. Mark each `preference` as `required`,
  `preferred` or `accepted` (default). Represent mandatory steps together
  as one required route. Supplied routes replace inferred instructions.
  Leave out inquiry addresses and routes the employer does not accept.
- Never pass private messages, contact details, answers or authenticated
  links. Review the recommendation before acting.
