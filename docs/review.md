# Review an opening before applying

Jobbird can tell you which terms it recognized, where the posting came from
and which questions an employer publishes. It never enters answers, uploads
files, submits applications or changes a LinkedIn account.

## Start in chat

Attach the [skill](../skills/jobbird/SKILL.md) and your resume. Try this prompt.

```text
Find five roles for me. Include public LinkedIn job and hiring-post leads.
Check the employer posting for each one. Separate required skills from
preferences and tell me what the application form asks for. Flag questions
only I can answer. Leave my email and LinkedIn account alone.
```

An assistant can use public search results, manually shared links and text,
or an authorized read-only connector. Ask it to compare the title, employer,
location and requisition ID before treating two links as the same job.

## What each source supports

| Source | What Jobbird can verify | Form coverage |
| --- | --- | --- |
| Greenhouse public job or embed link | Requests that posting ID through the [Job Board API](https://docs.greenhouse.io/job-board.html) | Public questions, control types, required flags and published consent requirements |
| Lever global and Ashby | Checks that the ID appears on the public employer board | Custom form questions need supplied labels |
| Workday, SmartRecruiters, Workable, iCIMS, Lever EU | Identifies common provider URLs locally | Supplied labels only |
| LinkedIn jobs and hiring posts | Normalizes a shared link locally | Supplied labels only, including questions you can see in Easy Apply |
| Other public HTTPS links | Identifies the host as unknown | Supplied labels only |

A board match means the provider returned the posting when checked. Check
the employer's deadline, location and eligibility rules. Later steps and
conditional questions can be invisible. **Unknown does not mean optional.**

## Inspect a link

From the checkout, use the `review_url` from a Jobbird result when present.
It points to a provider's job ID even if the usual link opens a custom
employer site. Use the regular posting link to read the job.

```sh
python3 -m jobbird inspect "$POSTING_URL" --resume ~/Documents/resume.docx --json
```

Set `POSTING_URL` to a public job link first. Only Greenhouse, Lever global
and Ashby job IDs can trigger network reads. Jobbird builds the API request
itself. It never opens the supplied URL. A bare LinkedIn or other unsupported
link produces `source: link_only`, with no evidence that the position is open.

With a resume, `skills.matched` lists terms in both sources and
`skills.not_seen` lists posting terms Jobbird didn't see in the resume.
Without a resume, `skills.terms` lists recognized posting terms. These are
literal matches against a [fixed vocabulary](../jobbird/resume.py). Check
synonyms, negation, seniority and which terms are actually required.
Only claim experience you have. No tool here knows an employer's screening
logic or your likelihood of an interview.

### Read a form offline

For a dynamic site or later application step, save just the visible question
labels in a private `fields.json` file. Include the control type and required
flag only when shown. Here's a fictional example.

```json
[
  {"label": "Resume", "type": "file", "required": true},
  {"label": "Portfolio URL", "type": "url", "required": false},
  {"label": "Will you need visa sponsorship?", "type": "radio"},
  {"label": "Describe a project you led.", "type": "textarea", "required": true}
]
```

```sh
python3 -m jobbird inspect "$POSTING_URL" --resume ~/Documents/resume.docx \
  --text ~/Documents/posting.txt --fields ~/Documents/fields.json
```

Providing **either** `--text` or `--fields` switches the entire inspection
to offline mode. Use both to review the description and form together.
Never include answers, pasted form HTML, names, private links or hidden
controls. Use up to 100 fields with labels of at most 1,000 characters.
Allowed types are `text`, `textarea`, `file`, `select`, `radio`, `checkbox`,
`email`, `tel`, `url`, `number` and `date`. Unknown types should be omitted.
Posting text must be UTF-8, up to 100,000 characters. Each input file
for text, fields or saved leads has a 512 KiB limit.

The example has two required questions, one optional question and one
unspecified flag. Greenhouse can offer file upload or pasted text for
a single question. Jobbird counts that question once. Treat classifications
as suggestions. Read the actual wording before making decisions about
work authorization, compensation, consent and voluntary disclosures.

## LinkedIn without email

```sh
python3 -m jobbird linkedin ~/Documents/resume.docx
```

Open the generated **jobs**, **hiring posts** or **people** searches yourself.
Jobbird uses up to three recognized role titles. No resume text, personal
name or mail account is needed by LinkedIn to build the links. Set your
own location and date filters in LinkedIn. Save a job, follow a company or
set up a job alert there if you choose. Jobbird doesn't sign in, read your
saved jobs or perform those actions.

To compare leads locally, save public links and optional public posting text
in a private `saved.json` file. These IDs are fictional.

```json
[
  {"url": "https://www.linkedin.com/jobs/view/1234567890/", "text": "Data analyst. SQL and Power BI."},
  {"url": "https://www.linkedin.com/feed/update/urn:li:activity:1234567890123456789/", "text": "Hiring a reporting analyst. Excel and SQL."}
]
```

```sh
python3 -m jobbird linkedin ~/Documents/resume.docx --saved ~/Documents/saved.json --json
```

Use up to 25 entries. Jobbird strips tracking parameters, merges repeated IDs
within the same kind of lead and sorts by matching skill count. Duplicate
descriptions contribute distinct terms once. If no title can be inferred,
Jobbird still compares saved leads and returns an empty search list. URLs alone
cannot establish fit. Keep the employer's original posting as the final
source. Never store a profile, message, connection list or signed link in
this file. See [LinkedIn's automation policy](https://www.linkedin.com/help/linkedin/answer/a1341543).

## Use local MCP

After [connecting Jobbird](assistants.md#local-mcp-clients), call
`linkedin_scout` with `{}` to use the resume configured at startup, or pass
`resume_text` with a role and skills. Optional `saved` takes the same array
as `saved.json`. `discover_jobs` also includes manual `linkedin_searches`.

Call `inspect_job` with a public `url`, optional `resume_text` and optional
`job_text` or `fields`. The last two switch to offline mode. This example
runs without any network request.

```json
{
  "url": "https://www.linkedin.com/jobs/view/1234567890/",
  "resume_text": "Data Analyst. SQL, Excel.",
  "job_text": "SQL, Power BI",
  "fields": [{"label": "Resume", "required": true, "type": "file"}]
}
```

Both commands leave search history untouched. Exit code 0 means the
requested analysis ran. Always check `source` or `verified`. A board or
metadata error returns 1, and invalid input returns 2. MCP reports failures
with `isError`. Tool arguments and results follow the host's data policy.
