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
