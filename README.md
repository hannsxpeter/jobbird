<p align="center">
  <img src="docs/brand/banner.png" alt="Jobbird. A job scout for any AI assistant." width="100%">
</p>

<p align="center">
  <a href="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml"><img src="https://github.com/hannsxpeter/jobbird/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-0078BF" alt="AGPL version 3 only"></a>
  <a href="#run-a-local-search"><img src="https://img.shields.io/badge/python-3.11%2B-24242C" alt="Python 3.11 or later"></a>
  <a href="docs/assistants.md"><img src="https://img.shields.io/badge/MCP-stdio-0078BF" alt="Optional MCP over stdio"></a>
</p>

**Which jobs are worth opening today?** Give Jobbird the roles you want,
where you can work and what matters to you. Get a shortlist with direct
employer links and a reason for each match. You decide where to apply.

[Start in chat](#start-in-chat) · [Run locally](#run-a-local-search) · [Connect an agent](docs/assistants.md) · [Search settings](docs/boards.md)

## Start in chat

Copy this into ChatGPT, Claude or another assistant with web access.
Change the role and constraints to your own.

```text
Use Jobbird to find five product design jobs in Toronto or remote within
Canada. Prioritize accessibility and design systems. No management roles.

Check each employer's posting. Give me the link, why it fits, and one
thing to verify. Flag unclear location rules. Don't apply or contact anyone.
If you can't browse, ask me for a Jobbird report instead.
```

For the full instructions, [open the skill](skills/jobbird/SKILL.md) or
[download the skill ZIP](https://github.com/hannsxpeter/jobbird/releases/latest/download/jobbird-skill.zip).
In a web chat, the assistant does the browsing. In a chat without web access,
paste a [JSON shortlist](docs/assistants.md) from the local tool.

## Run a local search

The local tool checks a list of employers on Greenhouse, Ashby and Lever.
It runs with **Python 3.11+**, without an AI account or API key.

```sh
git clone https://github.com/hannsxpeter/jobbird.git
cd jobbird
python3 -m jobbird demo
```

The demo works offline. Here is its fictional shortlist.

| Role at Example Works | Location | Why it ranked here |
| --- | --- | --- |
| Python Engineer | Remote, Canada | Matched the title and location, plus Python and SQL |
| Product Designer | Toronto, Canada | Matched the title and location, with no keyword points |

For live results, copy [the starter profile](jobbird.example.toml) once,
then edit `jobbird.toml` with your titles, locations and employers.

```sh
cp -n jobbird.example.toml jobbird.toml
python3 -m jobbird search --limit 5
```

On Windows, use `Copy-Item jobbird.example.toml jobbird.toml` on first
setup and `py -3` in place of `python3`.

Run this next time to see only jobs you haven't seen before.

```sh
python3 -m jobbird search --new --limit 5
```

Jobbird remembers only the results it returned. If 30 jobs match and you
ask for five, the other 25 can still appear on later runs. **New** means
new to your local history. A posting may have been open for weeks.

## Choose how to use it

| Your setup | What to use |
| --- | --- |
| ChatGPT, Claude or another web-enabled chat | [Copy the search brief](docs/assistants.md#chatgpt-claude-or-another-chat) and let the assistant check employer pages. |
| A local agent with shell access | Run `python3 -m jobbird search --json`. Read the `errors` field for missing sources. |
| A client that launches local MCP servers | [Connect Jobbird](docs/assistants.md#local-mcp-clients) and call `search_jobs`. |
| A model without tools | Paste a saved report and ask it to compare the openings. |
| No AI | Run the CLI directly. Each result includes the words that matched. |

## What stays on your machine

The CLI requests public listings for your chosen employers and filters them
locally. It keeps seen posting IDs and links in `.jobbird/` next to your profile.
Both that directory and `jobbird.toml` are ignored by Git. Reports you share
with an assistant go to that assistant. Review them first.

Jobbird doesn't apply, send messages or ask for a resume. A location match
cannot establish work eligibility. Check the employer's terms before applying.

## About the project

[Hanns Peter](https://github.com/hannsxpeter) built Jobbird as an independent
adaptation of [Sellbird's](https://github.com/ethanplusai/sellbird) local
discovery and review workflow. This project is unaffiliated with Sellbird
and with the Dutch job board [Jobbird.com](https://www.jobbird.com/nl).

[How the sources work](docs/research.md) · [Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/hannsxpeter/jobbird/issues) · [AGPL-3.0-only](LICENSE) · [Credits](NOTICE)
