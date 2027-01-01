# Build a resume for a specific job

The offline builder takes one CV and makes a separate copy for a specific
job. It needs no account, model, API key or job board. Your original stays
unchanged.

For recurring applications, [Autopilot can choose a resume](autopilot.md#let-jobhawk-choose-the-resume)
from an approved folder of Word files using the posting and your saved
Profile DNA. You can skip the master CV in that workflow. Exporting a
draft here never adds it to an approved plan.

## Try the example

From the downloaded JobHawk folder, run these commands. On Windows,
replace `python3` with `py`. If you installed JobHawk, you can use
`jobhawk` in place of `python3 -m jobhawk`.

```sh
python3 -m jobhawk resume --demo --tailor
python3 -m jobhawk resume --demo --tailor --out "example-analyst.docx"
```

The first command shows a review. The second creates a new Word document
from the same fictional example. Neither command submits anything.

The example posting asks for SQL and Tableau. Morgan's CV begins with a
training bullet. The next bullet says Morgan used SQL to cut weekly
reconciliation from six hours to 45 minutes. The tailored draft leads with
that SQL example under the same job. The training work stays on the CV.
Tableau appears in the review as a question, never as a new skill.

## Use your own CV

Work in a private folder outside a public repository. Supply an existing
Word document, plain text, Markdown, a PDF with selectable text or a
JobHawk JSON draft. Start a new CV in a text editor with your name,
contact information and simple headings such as Experience, Projects,
Skills and Education. Put the employer, role and dates above each group
of bullets. Use one line per bullet, starting with `- `.

Save a copy of the job description as `posting.txt`. Review the employer's
rules about assistance, file type and length. Do not include private
contacts or application links in the posting.

```sh
jobhawk resume "master.docx" --text "posting.txt"
jobhawk resume "master.docx" --text "posting.txt" --tailor
jobhawk resume "master.docx" --text "posting.txt" --tailor --out "analyst.docx"
```

- **Compare** the original and proposed reading order. A term match means
  the words appear. Check the cited line to see what you did and what
  changed. A course, goal or negation can mention a skill.
- **Choose the emphasis.** `--tailor` uses the posting to prioritize
  existing bullets within a work or project entry. Check ambiguous lists
  manually, especially wrapped PDF lines. You can also request
  `--first projects`, `--first skills`, `--first education` or
  `--first experience` to lead with a relevant section.
- **Answer the evidence questions.** For a vague line such as “Supported
  rollout,” identify your decision, who used the result and what changed.
  Use a number only if you can verify it. Add your answers to the source,
  then repeat the review. [Profile DNA](profile-dna.md#recover-details-and-make-a-new-cv)
  can help recover examples. Check its draft and place additional facts
  under the correct employer before using it as input here.

## Choose a layout and file

**Classic** gives headings more space. **Compact** uses tighter spacing
for a longer work history. Both keep a single reading column. The builder
does not cut content to force a one-page result. Open the file and inspect
page breaks. The original document's formatting, embedded images, headers
and footers may be lost during text extraction.

```sh
jobhawk resume "master.docx" --out "master.json"
jobhawk resume "master.json" --first projects --style compact --out "projects.docx"
jobhawk resume "master.json" --text "posting.txt" --tailor --out "analyst.pdf"
```

The extension on `--out` determines the new file. Choose a new filename in
an existing folder each time. Original files stay untouched.

| Extension | Best use |
| --- | --- |
| `.docx` | Make final edits in Word, then inspect the result again. |
| `.pdf` | Keep the layout fixed when the employer accepts PDF. |
| `.json` | Edit the master or a role-specific version and reopen it in JobHawk. |
| `.txt` | Check reading order or paste the text into a form yourself. |
| `.md` | Review the content in a Markdown editor. |

Use the [local installation instructions](local.md#optional-installation)
with `'.[builder]'` in place of `'.[pdf]'` to read and create PDFs.
The other output formats work with Python alone. If a character or layout
cannot be verified in PDF, use Word and check the final rendering yourself.
Scanned documents need text extraction first.

The Word and PDF builders check the recovered text against the draft.
This catches missing or reordered text in the generated file. It cannot
recover missing text from the input or predict how an employer's system
will score you. Review your contact details, job titles, dates and bullet
placement before applying.

## Keep an editable master

`--json` prints the **review report**. `--out "master.json"` writes the
**editable CV** with your personal information. Keep that file private.
Here is a small example of the JobHawk v1 format. You can add more
sections or change their order. Keep each item on one line.

```json
{
  "version": 1,
  "header": ["Morgan Chen", "Data Analyst", "morgan.chen@example.test"],
  "sections": [
    {
      "heading": "Experience",
      "lines": [
        "Data Analyst | Example Supply | 2022 to present",
        "- Trained 12 coordinators to review weekly order exceptions.",
        "- Wrote SQL queries that cut weekly reconciliation from six hours to 45 minutes."
      ]
    },
    {"heading": "Skills", "lines": ["SQL, Excel, Python"]},
    {"heading": "Education", "lines": ["Statistics | Example College | 2020"]}
  ]
}
```

JobHawk uses its own format. JSON from a different builder may have
different fields. Export a text copy from that tool and review the
import before making a new master.

## When a draft needs attention

- Line numbers refer to the extracted text. Word, PDF and JSON can count
  lines differently from an editor. `--json` includes the full source
  order and both ATS reports. The short text review shows up to ten
  bullet moves, ten posting terms and six questions.
- English section names, skills and action words work best. If a list is
  ambiguous or a skill is unfamiliar, JobHawk can leave good examples in
  their original order. Use the editable file to move them yourself.
- Keep the master as JSON for repeat editing. In Markdown, punctuation is
  escaped so file contents display as text. In a PDF, long lines can wrap.
  Neither format is designed to store the structure of your master.
- Use a folder you own on a local drive. Shared or linked folders, existing
  files, JobHawk state directories and filesystems without hard links may
  prevent a save. Avoid a folder that syncs to a cloud service.

## Choose among saved versions

[Automatic resume selection](autopilot.md#let-jobhawk-choose-the-resume)
uses registered profiles and an approved folder of Word resumes. The
runner selects one document for each verified job. It rebuilds the Word
file and uses `Resume.docx` for forms and `CV.docx` for the email connector.
Source files stay unchanged.

## Reuse a master in Autopilot

For [hands-off applications](autopilot.md#tailor-each-application),
approve a master DOCX with `autopilot setup --apply --tailor`.
JobHawk uses the builder in memory for each eligible job. It can send
the original or a reordered version and a matching letter where supported.
To skip choosing a job title, [use your saved profiles](autopilot.md#choose-a-profile-automatically)
with one approved master. The `resume --tailor` command on this page only prepares a draft.
It never gives Autopilot permission to use or send it.

## Use the draft

Use [the chat workflow](assistants.md#build-a-resume) for help rewording
an example. Check the exported file with [Profile DNA](profile-dna.md)
or [prepare an application](applications.md). A new file never replaces
the one approved in [Autopilot](autopilot.md). You choose when to approve
a different version. The short file version in the review helps compare
the file with an [application report](next-steps.md#check-the-cv-version).
Even a small edit can change it. The separate `content_version` value in
the JSON review compares parts of the CV body and skips contact-like lines.
Use `export.version` to identify the actual file.

See [the builder comparison](project-comparison.md#resume-builders) for the
features we adapted and the limits of this approach.
