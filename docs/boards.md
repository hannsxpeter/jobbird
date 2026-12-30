# Set up your search

Copy [jobbird.example.toml](../jobbird.example.toml) to `jobbird.toml`.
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
  Repetition adds nothing. Ties sort by company, title, location and URL.

Matching ignores case and uses word boundaries. `US` won't match `Austin`.
It also won't match `United States`. Add both variants if you want both.
A score measures text matches. It cannot tell whether you will get an interview.

## Reruns and output

```sh
python3 -m jobbird search --config jobbird.toml --limit 10
python3 -m jobbird search --new --json > shortlist.json
```

The CLI defaults to 20 results and accepts limits from 1 to 100.
Each returned role includes a URL, source, employer, location, score and
reasons. Deduplication uses the URL and, when supplied, the board's
posting ID. Reposts with a new ID and URL can appear again.

Profiles in one folder share `.jobbird/history.sqlite3`. Use separate
folders for independent histories. Keep personal profiles and exported
reports outside version control. The default names are in `.gitignore`.

| Exit code | Meaning |
| --- | --- |
| `0` | Demo or at least one board succeeded. Check `errors` for partial failures. An empty list can be a valid result. |
| `1` | All boards failed or there was a local history or output failure. |
| `2` | Invalid arguments or profile. Check the file path, TOML keys and board slugs. |

With `--json` a search report contains `sample`, `mode`, `new_only`,
`ranking`, `boards_total`, `boards_succeeded`, `errors` and `jobs`.
Invalid command syntax goes to standard error. Use the process exit code
even if you received JSON.
