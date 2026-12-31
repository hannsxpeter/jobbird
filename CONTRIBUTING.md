# Contributing to Jobbird

Use [GitHub issues](https://github.com/hannsxpeter/jobbird/issues) for bugs
or suggestions. Include the command, Python version, provider and a small
fictional example that reproduces the problem. Keep personal job searches,
resumes, access tokens and local history out of public issues.

For a change, run the [full checks](AGENTS.md#checks) and describe a case that
failed before your fix. Keep provider tests offline with synthetic listings.
For a new job source, link to its official listing documentation, show how to
identify a posting, and cover empty, malformed and unavailable responses.

Changes to [assisted applications](docs/assisted-apply.md) must preserve
separate permission to fill and per-application approval to submit. Use
fictional browser fixtures with intercepted traffic. Show that cancellation,
changed answers and uncertain outcomes cannot cause an extra submission.
Keep search, schedules and MCP independent of browser actions.
