# Run Jobbird on your computer

For hands-off applications, start with [Autopilot](autopilot.md).
For a local CV review, see [Profile DNA and ATS readiness](profile-dna.md).

If you already have a web-enabled assistant, the [chat instructions](../README.md#start-in-chat)
are enough. The local version lets you search without attaching your resume
to a chat. It needs Python 3.11 or later. No model key is required.

## Try a search

Download and unzip [Jobbird](https://github.com/hannsxpeter/jobbird/archive/refs/heads/main.zip).
Open a terminal in the folder containing `pyproject.toml`. On Windows
you can use `py` in place of `python3` and your own file paths.

```sh
python3 -m jobbird demo
python3 -m jobbird scout ~/Documents/resume.docx --limit 5
```

The demo uses fictional jobs and works offline. Replace the resume path
in the second command with your own. Quote paths with spaces.
Use a text, Markdown or DOCX resume, or install PDF support below.
Use files up to 5 MiB. The reader selects from a list of English titles.
If it misses your role, a web-enabled assistant can search in your own words.

## Choose a search

| When you want to | Command after `python3 -m jobbird` |
| --- | --- |
| Look across public job sites and employer pages | [`scout resume.docx`](platforms.md) |
| See new web, remote and LinkedIn leads in one pass | [`watch resume.docx --once`](assistants.md#repeat-a-search) |
| Check recent listings from one or two more sources | [`feeds resume.docx --source arbeitnow --max-age 7`](platforms.md#check-recent-listings) |
| Focus on remote work and optional public alert links | [`discover resume.docx`](boards.md) |
| Check specific employers you saved | [`search --config jobbird.toml`](boards.md#optional-employer-watchlist) |
| Look for LinkedIn jobs and hiring posts | [`linkedin resume.docx`](review.md#linkedin-without-email) |
| Compare listings you already have | [`rank resume.docx openings.json`](decision-tree.md#rank-a-supplied-shortlist) |

Add `--help` to any command for its options. Read the coverage and errors
before treating an empty result as meaningful. A web match still needs
an employer check. For form review, [inspect a link](review.md#inspect-a-link).

## Work offline

Use [interview practice and pipeline review](next-steps.md) without a
search connection. Try either with fictional data first.

```sh
python3 -m jobbird practice --demo
python3 -m jobbird pipeline --demo
```

## Optional installation

For a text PDF of up to 25 pages, install the PDF reader. Export scans
as text first. On macOS or Linux run these commands in the same folder.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[pdf]'
.venv/bin/jobbird scout ~/Documents/resume.pdf
```

In Windows PowerShell use the following commands.

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install '.[pdf]'
.venv\Scripts\jobbird.exe scout "$HOME\Documents\resume.pdf"
```

Other optional features have separate instructions for
[board verification](platforms.md#verify-the-shortlist-with-crawlee),
[local MCP](assistants.md#local-mcp-clients), [Agent Reach](review.md#agent-reach)
and [assisted applications](assisted-apply.md). Install only what you plan to use.

## What leaves your computer

- A local web search sends a generic job title with standard search terms
  to Exa. The remote feed receives inferred role names. Public board
  requests use board identifiers and, when needed, a posting ID.
  Ordinary search never sends your resume file or follows a result link.
- To keep [a private timeline](next-steps.md#keep-a-private-timeline), import a saved report or record a stage yourself. This is separate from the application log.
- `scout`, `feeds` and `linkedin` write no history. `discover`, `search` and `watch`
  store identifiers and public links for results you see. See the
  [history rules](boards.md). Use a private folder for each person's files.
- An application can share your information as soon as a form is filled.
  Read the [approval steps](assisted-apply.md#two-separate-approvals-by-default)
  first. Application history is separate from search history.
- [Autopilot](autopilot.md) asks separately about public research for
  your work history and the companies hiring now. An approved email
  application shares the selected CV with the connector, mail service
  and recipient. A text-only introduction has no attachment.
- [Hunter lookups](outreach.md#hunter-from-a-terminal) can spend credits
  and change contact records. Each requires separate permission.
  Your chat provider handles any material you share with it.
