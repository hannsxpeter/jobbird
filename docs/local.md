# Run JobHawk on your computer

For hands-off applications, start with [Autopilot](autopilot.md).
For a local CV review, see [Profile DNA and ATS readiness](profile-dna.md).
To update existing search titles and research plans after an upgrade,
[refresh saved profiles](profile-dna.md#refresh-saved-profiles).

If you already have a web-enabled assistant, the [chat instructions](../README.md#start-in-chat)
are enough. The local version lets you search without attaching your resume
to a chat. It needs Python 3.11 or later. No model key is required.

## Upgrading to JobHawk

**Already using JobHawk?** Keep your existing `.jobhawk` folders,
`jobhawk.toml` and application records in place. Use the steps below.
If you still use Jobbird or see a `.jobbird` folder, follow the
[Jobbird migration](#moving-from-jobbird) instead.

### Update an existing JobHawk installation

1. Pause scheduled checks, let any application in progress finish and
   close any persistent runner, watch loop or MCP client. Keep a private
   backup of your records. Use the same computer and user account.
2. Update the code using your original installation method. For a checkout
   on `main`, use `git pull --ff-only`. If you downloaded the source, unzip
   the update separately and keep your private files outside the checkout.
3. If you installed JobHawk with pip, activate the same environment,
   open the updated project folder and reinstall the features you use.
   For example, with local forms, verification and PDF support, run
   `python -m pip install --upgrade '.[pdf,apply,crawl]'` and
   `python -m playwright install chromium --only-shell`. Include `mcp`
   or `builder` if you used those extras. For an installed package,
   `python -m pip show jobhawk` displays its version and location.
4. Update every installation sharing your records. Check that the
   scheduler points to the updated command and the same working folder.
   If you have a plan, use `jobhawk autopilot status` to check it.
   Review `jobhawk applications` before resuming. Restart one loop or
   resume one schedule. Resume any separate inbox task in its own host.

Updating leaves approved plans and permissions in place. You can use
[the hold list](autopilot.md#when-one-job-is-blocked) after a completed
pass. Run [setup](autopilot.md#first-setup) again only when you want to
replace the plan or approve changed documents. Replacing a plan starts
a new report and hold list while preserving history and waiting periods.

### Moving from Jobbird

**Stop all schedules and commands before using JobHawk.** Pause scheduled
tasks, let any current action finish and close watch loops, Autopilot
runners and MCP clients. Use the same computer and user account. Back up
your records privately.

### Rename in place

Open your home folder and show hidden files.

- **macOS** In Finder, press `Command+Shift+H`, then `Command+Shift+.` (period).
- **Linux** In your file manager, open Home and enable Show Hidden Files,
  usually with `Ctrl+H`.
- **Windows** In File Explorer, enter `%USERPROFILE%` in the address bar.
  Under View, enable Hidden items and File name extensions.

Check every location below first. **If both names exist, stop.** Leave both
intact. Never merge, overwrite or delete either one. If you find a conflict,
a link instead of a folder or missing records, keep schedules paused and
get help reconciling your records privately.

Use **Rename** in the same location only when the old name exists and the
new name is absent. Rename each folder once, with all its contents.

| Where | Old name | New name | What you keep |
| --- | --- | --- | --- |
| Home | `.jobbird` | `.jobhawk` | Application ledger, duplicate checks, cooldowns, saved plans and timeline |
| Beside each resume or config, including any MCP working folder | `.jobbird` | `.jobhawk` | Search history in `history.sqlite3` |
| Each folder with the old default config | `jobbird.toml` | `jobhawk.toml` | Your search settings |

Renaming `~/.jobbird` to `~/.jobhawk` keeps the original ledger. JobHawk
never moves, copies or merges data automatically. At home and beside each
resume or config, it refuses to open or create history while the corresponding
`.jobbird` path exists, even if `.jobhawk` exists too. Switching to an empty
folder could bypass duplicate checks.

### Update launchers before restarting

1. Use the original installer to uninstall the old package and launchers.
   [Install JobHawk](#optional-installation) with the extras you use.
   The old commands and Python package are no longer included.
2. Update shortcuts, scripts and each paused scheduler to the full path
   of `jobhawk` or use `python -m jobhawk`. Update your
   [MCP configuration](assistants.md#local-mcp-clients) to use
   `jobhawk-mcp` or `python -m jobhawk.mcp`. Keep the same working
   folders. Search defaults only to `jobhawk.toml`. An explicit `--config`
   still selects the file you name, so update any renamed paths.
3. Check your [application log](assisted-apply.md#application-log) and
   saved plan, if used, with `jobhawk applications` and `jobhawk autopilot status`.
   If a pinned CV or letter was inside a renamed folder, its path changed.
   Resolve missing files and repeat [setup](autopilot.md#first-setup)
   yourself to approve changed paths or versions. Previous approval
   does not cover a replacement. Never edit saved approvals.
4. Resume only after checking your history and permissions. Do not
   resubmit earlier applications or run two schedulers for the same task.

## Try a search

Download and unzip [JobHawk](https://github.com/hannsxpeter/jobhawk/archive/refs/heads/main.zip).
Open a terminal in the folder containing `pyproject.toml`. On Windows
you can use `py` in place of `python3` and your own file paths.

```sh
python3 -m jobhawk demo
python3 -m jobhawk scout "$HOME/Documents/resume.docx" --limit 5
```

The demo uses fictional jobs and works offline. The second command uses
Exa. Replace the quoted resume path with your own.
Use a text, Markdown or DOCX resume, or install PDF support below.
Use files up to 5 MiB. The reader selects from a list of English titles.
For example, it groups Tech Lead under Technology Lead and ServiceNow
Business Analyst under ServiceNow Analyst. A tool name alone doesn't
establish a specialist role. If it misses your role, a web-enabled
assistant can search in your own words.

To [find employers without Exa](platforms.md#preview-search-sources),
use this one-time search. It starts with a public directory and needs
no account or company list. Check each lead with the employer.

```sh
python3 -m jobhawk scout "path/to/resume.docx" --discover-companies
```

## Choose a search

| When you want to | Command after `python3 -m jobhawk` |
| --- | --- |
| Look across public job sites and employer pages | [`scout resume.docx`](platforms.md) |
| Find employer boards by role and skills | [`scout "resume.docx" --discover-companies`](platforms.md#how-jobhawk-finds-companies) |
| See new web, remote and LinkedIn leads in one pass | [`watch resume.docx --once`](assistants.md#repeat-a-search) |
| Check recent listings from one or two more sources | [`feeds resume.docx --source arbeitnow --max-age 7`](platforms.md#check-recent-listings) |
| Focus on remote work and optional public alert links | [`discover resume.docx`](boards.md) |
| Check specific employers you saved | [`search --config jobhawk.toml`](boards.md#optional-employer-watchlist) |
| Look for LinkedIn jobs and hiring posts | [`linkedin resume.docx`](review.md#linkedin-without-email) |
| Compare listings you already have | [`rank resume.docx openings.json`](decision-tree.md#rank-a-supplied-shortlist) |

Add `--help` to any command for its options. Read the coverage and errors
before treating an empty result as meaningful. A web match still needs
an employer check. For form review, [inspect a link](review.md#inspect-a-link).

## Work offline

[Build a resume](resume-builder.md) and review which examples match a job.
Previewing works without an installation. Only `--out` creates a file.

```sh
python3 -m jobhawk resume --demo --tailor
```

JobHawk can automatically suggest a [private pay range and an amount to ask for](salary.md)
from reliable posted pay or government wage quartiles. Your stated
amounts take priority. The suggestion stays out of forms, email, Google
Sheets, CSV files, workbooks and remote queries.

Use [interview practice and pipeline review](next-steps.md) without a
search connection. Try either with fictional data first.

```sh
python3 -m jobhawk practice --demo
python3 -m jobhawk pipeline --demo
```

## Optional installation

For a text PDF of up to 25 pages, install the PDF reader. Export scans
as text first. On macOS or Linux run these commands in the same folder.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install '.[pdf]'
.venv/bin/jobhawk scout "$HOME/Documents/resume.pdf"
```

In Windows PowerShell use the following commands.

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install '.[pdf]'
.venv\Scripts\jobhawk.exe scout "$HOME\Documents\resume.pdf"
```

To create PDFs as well as read them, use `'.[builder]'` in place of
`'.[pdf]'` in the installation command above. Word, JSON, Markdown and text
exports work with Python alone.

Other optional features have separate instructions for
[board verification](platforms.md#verify-the-shortlist-with-crawlee),
[local MCP](assistants.md#local-mcp-clients), [Agent Reach](review.md#agent-reach)
and [assisted applications](assisted-apply.md). Install only what you plan to use.

## What leaves your computer

- By default, `scout`, `linkedin` and `watch` send a generic job title
  with standard search terms to Exa. Himalayas receives role names.
  For [one scout preview](platforms.md#preview-search-sources), `--no-exa`
  alone checks Himalayas and the six starter boards. You can also choose
  each `--provider` yourself.
- `--discover-companies` adds a directory check before Himalayas and the
  starter boards. JobHawk downloads [Open Jobs Data](https://github.com/ConorsCode/open-jobs-data)
  from `raw.githubusercontent.com` without search terms and matches your
  skills locally. Board requests use public identifiers and, when needed,
  a posting ID. Ordinary search never sends the resume or follows a result link.
- To keep [a private timeline](next-steps.md#keep-a-private-timeline), import a saved report or record a stage yourself. This is separate from the application log.
- `scout`, `feeds` and `linkedin` write no history. `discover`, `search` and `watch`
  store identifiers and public links for results you see. See the
  [history rules](boards.md). Use a private folder for each person's files.
- An application can share your information as soon as a form is filled.
  Read the [approval steps](assisted-apply.md#two-separate-approvals-by-default)
  first. Application history is separate from search history.
- [Autopilot setup](autopilot.md#choose-search-sources) keeps discovery
  separate from [company research](profile-dna.md#two-kinds-of-company-research).
  Review the exact queries for past roles and prospective employers
  separately. Optional Wikipedia and SearXNG research works without Exa.
  Your local SearXNG forwards queries to its configured engines. Check
  these before opting in. Previous plans gain no new permissions.
- An approved email application shares the selected CV with the connector, mail service
  and recipient. A text-only introduction has no attachment.
- [Hunter lookups](outreach.md#hunter-from-a-terminal) can spend credits
  and change contact records. Each requires separate permission.
  Your chat provider handles any material you share with it.
