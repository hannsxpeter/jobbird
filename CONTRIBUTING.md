# Contributing to JobHawk

Use [GitHub issues](https://github.com/hannsxpeter/jobhawk/issues) for bugs
or suggestions. Include the command, Python version, provider and a small
fictional example that reproduces the problem. Keep personal job searches,
resumes, access tokens and local history out of public issues.

Start with the [architecture map](docs/architecture.md) to see which tools
share a search, ranking or review path. Update the map and chat instructions
when those paths change.

For a change, run the [full checks](AGENTS.md#checks) and describe a case that
failed before your fix. Keep provider tests offline with synthetic listings.
For a new job source, link to its official listing documentation, show how to
identify a posting, and cover empty, malformed and unavailable responses.

Changes to [assisted applications](docs/assisted-apply.md) must preserve
separate permission to fill and per-application approval by default. Keep
a single batch limited to approved jobs and files. For [Autopilot](docs/autopilot.md)
verify the exact recurring scope, file versions, pacing and separate permissions.
Use fictional browser and API fixtures with intercepted traffic. Show that
cancellation, concurrent runs, changed answers and uncertain outcomes cannot
cause an extra submission. Test the company cooldown across providers.
Keep ordinary search, `watch` and MCP independent of browser actions.

When changing interview practice, trends or pipeline review, compare
the [offline examples](docs/next-steps.md) with the corresponding MCP
reports. Verify that a local Autopilot report produces a read-only
review, the email and form outcomes stay distinct, and new summaries
leave the order of ranked jobs unchanged.

For `feeds`, intercept both hosts and check that the selected source
receives only the fixed request. For `timeline`, use a disposable home
directory and reimport the same report after a later outcome. Check that
the entry survives once and that the application ledger stays untouched.
Keep long-form checklists independent of the automated form controls.

## Check a version update

Use the version in [pyproject.toml](pyproject.toml) for the package and
the matching Git tag with a leading `v`. Summarize changes since the last
tag in [the changelog](CHANGELOG.md). Match the version badge and change
link in the README. Review the [quick start](README.md),
[upgrade guide](docs/local.md#upgrading-to-jobhawk) and
[architecture map](docs/architecture.md) against the same checkout.

In the clean environment used for the [full checks](AGENTS.md#checks),
compare `python -m pip show jobhawk` with the package version and check
`jobhawk --help` against the command list. Run `jobhawk harness` and check
that each host has a matching [task or skill](integrations). The test
suite compares each file with the command output.

For a GitHub release, the standalone `SKILL.md` and `jobhawk/SKILL.md` in
both `jobhawk-skill.zip` and `jobhawk-writing-pack.zip` should match the
[tagged skill](skills/jobhawk/SKILL.md) byte for byte. Include the license
and notice in both archives. Check the [companion skill version and
license](docs/assistants.md#companion-skills) in the writing pack.
Build downloads from tracked files and the reviewed companion bundle.
Exclude personal documents, settings, history and generated reports.
