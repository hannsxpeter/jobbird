# Set up your search

For jobs across the web, start with [`scout`](platforms.md). This guide
covers two narrower searches for remote jobs and saved employers.

If you used Jobbird, [rename your local history and config](local.md#moving-from-jobbird)
before your first JobHawk search. Existing JobHawk users keep their current paths.

## Start with a resume

```sh
python3 -m jobhawk discover "$HOME/Documents/resume.docx" --limit 5
python3 -m jobhawk discover "$HOME/Documents/resume.docx" --new --json
```

No employer list or TOML file is read in this mode. Use a UTF-8 text or
Markdown file, DOCX or a text PDF with the [PDF extra](local.md#optional-installation).
Use files up to 5 MiB and PDFs of at most 25 pages. Export scans as text first.

The [local reader](../jobhawk/resume.py) selects up to three English job
titles. It checks familiar job names, including titles from the
[O*NET database](https://www.onetcenter.org/database.html), and can
recognize a broader role when a heading includes a specialty or seniority.
For example, “Executive Sous Chef” can lead to a search for “Chef”.
Your original title stays on your CV.

To focus your search, put a line such as `Target: Restaurant Manager`
near the top of a private text copy. For work outside the built-in
vocabulary, try [web search in chat](assistants.md).

JobHawk checks one page per role on [Himalayas](https://himalayas.app)
and drops expired listings. This is a sample of remote jobs. Check country
and time zone restrictions before deciding whether to apply. You can add
[public links from alerts](assistants.md#check-alert-links-locally) for
openings on supported boards, including on-site work. The CLI matches
inferred titles and their synonyms, then compares work examples, skills
and level of responsibility. Verify location eligibility separately.

For resume searches, each opening includes `skills.matched` and
`skills.not_seen`. These use a fixed vocabulary. Skill overlap can
support a fit estimate. Missing words alone never disqualify a job.
`linkedin_searches` provides manual search links for the inferred roles. [`jobhawk linkedin`](review.md#linkedin-without-email) searches
for actual listings and hiring posts. If a board result includes a
`review_url`, pass it to [`jobhawk inspect`](review.md). JobHawk checks up
to five distinct matching Greenhouse IDs for public form details before
final ranking. A rate limit stops further form checks. `form_checks` records
attempts and failures. A form response with no description keeps the
listing's requirements. Other providers receive no per-job requests.

The JSON report adds `profile` (inferred titles and keywords), `attribution`,
`alert_links` and `alerts_found`. Each role search or alert board counts as
one source in `boards_total`. HTTP 429 stops further Himalayas queries for
that run. Alert boards can still return results.

## Optional employer watchlist

For a new watchlist, copy [jobhawk.example.toml](../jobhawk.example.toml)
to `jobhawk.toml`. This is the only default filename. Use `--config`
to select a different file.
Start with a broad role, check the wording in the results, then add constraints.
The example employers are a starting point. Add your own to change coverage.

```toml
titles = ["Product Designer", "Design Engineer"]
locations = ["Canada", "Toronto", "Vancouver"]
exclude = ["Intern", "Manager"]
keywords = ["accessibility", "design systems", "Figma"]

[[boards]]
provider = "greenhouse"
slug = "stripe"
company = "Stripe"

[[boards]]
provider = "ashby"
slug = "linear"
company = "Linear"

[[boards]]
provider = "lever"
slug = "matchgroup"
company = "Match Group"
```

Keep the four search settings above the first `[[boards]]` line.
Each board needs its provider, a public board identifier (slug) and the
employer name to display. Use the identifier from the company's hiring
platform. It may differ from the brand name.

| Provider | Example public URL | Slug |
| --- | --- | --- |
| `greenhouse` | `job-boards.greenhouse.io/stripe` | `stripe` |
| `ashby` | `jobs.ashbyhq.com/linear` | `linear` |
| `lever` | `jobs.lever.co/matchgroup` | `matchgroup` |

Use 1 to 12 boards per file. Only the global Lever endpoint is supported.
Employers can change platforms. Verify the slug on the company's careers
page if a source fails or returns nothing. Respect each provider's terms
and request limits.

## How matching works

- At least one `titles` phrase must appear in the title.
- When `locations` is nonempty, one phrase must match the listed location.
  `[]` accepts any location. `["Remote", "Canada"]` means **either**
  phrase. For a Canadian remote search, filter on Canada first and verify
  remote status in the posting.
- Any `exclude` phrase in the title removes that role.
- Each distinct `keywords` phrase in the title or description adds one point.
  Repetition adds nothing. This score breaks ties after
  [priority, fit and estimated effort](decision-tree.md). Remaining ties
  sort by company, title, location and URL.

Matching ignores case and uses word boundaries. `US` won't match `Austin`.
It also won't match `United States`. Add both variants if you want both.
A score measures text matches. It cannot tell whether you will get an interview.

## Reruns and output

```sh
python3 -m jobhawk search --config jobhawk.toml --limit 10
python3 -m jobhawk search --config jobhawk.toml --resume "$HOME/Documents/resume.docx"
python3 -m jobhawk search --new --json > shortlist.json
```

The CLI defaults to 20 results and accepts limits from 1 to 100.
Use `--resume` to compare work examples against a saved watchlist. Without
one, fit describes your search preferences. Each returned role includes
`rank`, a `decision`, URL, source, employer, location, score and reasons.
Deduplication uses the URL and, when supplied, the board's posting ID. Reposts with a new ID and URL can appear again.

Resumes and profiles in the same folder share `.jobhawk/history.sqlite3`. Use separate
folders for independent histories. Keep personal profiles and exported
reports outside version control. The default names are in `.gitignore`.

| Exit code | Meaning |
| --- | --- |
| `0` | Demo or at least one board succeeded. Check `errors` for partial failures. An empty list can be a valid result. |
| `1` | All boards failed or there was a local history or output failure. |
| `2` | Invalid arguments or input. Check the resume, alert links or TOML settings. |

With `--json` a search report contains `sample`, `mode`, `new_only`,
`ranking`, `boards_total`, `boards_succeeded`, `errors` and `jobs`.
Invalid command syntax goes to standard error. Use the process exit code
even if you received JSON.
