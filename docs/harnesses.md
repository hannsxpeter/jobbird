# Set up JobHawk in your assistant

Choose **one** assistant to deliver a private shortlist. Open its file below
and try the instructions once before setting a schedule. Give the assistant
a resume or a short, redacted description of your experience separately.
It can infer job titles and look beyond familiar companies.

For example, a fictional applicant could provide this brief.

> I built SQL dashboards, analyzed sales trends and led reporting rollouts.
> I'm looking for remote work in Canada. Show me up to five verified jobs.
> If a listing is blocked, tell me what needs checking and keep looking.

Review what the assistant can access, how it stores files and where it
posts results. Use a private conversation. Don't add a resume, contact
details or credentials to a shared skill, public repository or command.

## Pick your assistant

| Assistant | File to open | How to repeat the search |
| --- | --- | --- |
| [ChatGPT Dot](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot) | [Dot task](../integrations/dot/TASK.md) | Paste the task in a private conversation. Ask Dot to repeat it at a chosen time. Check Scheduled for timing and Activity for progress. |
| [Meta Muse](https://www.meta.com/help/superintelligence/1484325780075655/) | [Muse task](../integrations/muse/TASK.md) | Ask Muse to repeat this task daily or at a custom interval. Ask it to list scheduled tasks to verify the result. Muse uses [built-in skills](https://www.meta.com/en-gb/help/superintelligence/2797651547267109/). |
| [OpenClaw](https://docs.openclaw.ai/cli/cron) | [OpenClaw skill](../integrations/openclaw/SKILL.md) | Use an isolated Gateway automation. Give the job access to the redacted brief. See the example below. |
| [Hermes Agent](https://hermesagent.com/docs/user-guide/features/cron) | [Hermes skill](../integrations/hermes/SKILL.md) | Attach the skill to a Gateway cron job. Detached jobs need their own task context. |
| [Claude Cowork](https://support.claude.com/en/articles/13854387-schedule-recurring-tasks-in-claude-cowork) | [Cowork task](../integrations/claude/TASK.md) | Use Scheduled. Supply the brief in the remote session and check connector access. A file path on your computer won't give it the file. |
| [Claude Code Desktop](https://code.claude.com/docs/en/desktop-scheduled-tasks) | [Claude Code skill](../integrations/claude-code/SKILL.md) | Open the project, choose Scheduled and New task, then select a local recurring task. Leave the app open and the computer awake. |
| [Grok Bot](https://docs.grok.com/grok-bot/skills-routines-and-automations) | [Grok Bot task](../integrations/grok-bot/TASK.md) | Run it once in private. Save the method as a skill, then create a scheduled cloud routine on that Bot. Confirm the time zone and private destination. |
| [Google Antigravity](https://antigravity.google/docs/commands/automation/) | [Antigravity skill](../integrations/antigravity/SKILL.md) | In the local App, use `/automation` and keep the computer awake. Include the brief in the available context for each run, especially with new conversations. |

These files provide instructions for the host. They do not install a
service, connect an account or turn on submissions. Search, timing, costs
and permissions depend on the host. Use only one recurring search per
shortlist and pause it in the host that created it.

## Use a skill locally

Save the relevant file as `SKILL.md` at the path below. Review any
existing JobHawk skill before replacing it. The short skill focuses on
recurring checks. The [full skill](../skills/jobhawk/SKILL.md) also
covers document review, interview practice and other workflows.

| Host documentation | Skill path |
| --- | --- |
| [OpenClaw workspace](https://docs.openclaw.ai/tools/skills) | `skills/jobhawk/SKILL.md` in the selected agent's workspace |
| [Hermes skills](https://hermesagent.com/docs/user-guide/features/skills) | `~/.hermes/skills/jobhawk/SKILL.md` |
| [Claude Code project](https://code.claude.com/docs/en/skills) | `.claude/skills/jobhawk/SKILL.md` |
| [Antigravity workspace](https://antigravity.google/docs/skills/) | `.agents/skills/jobhawk/SKILL.md` |

For **OpenClaw**, use the desired agent and time zone. This example creates
a daily search at 08:00 UTC when you run it yourself. Make a redacted brief
available in that agent's private workspace first. Check available tools
and disable messaging. `--no-deliver` alone does not block messaging tools.

```sh
openclaw automations create "0 8 * * *" --tz UTC --agent my-agent \
  --name "JobHawk shortlist" --session isolated --no-deliver \
  --message "Use the jobhawk skill once with my authorized redacted brief. Return a private shortlist. Skip blocked listings. Never contact employers."
```

For **Hermes**, use these fields with its `cronjob_manage` tool after
choosing a private destination. Review the Gateway's time zone and the
tools the job may use. Check the saved job with `hermes cron list`.

```json
{
  "action": "create",
  "name": "JobHawk shortlist",
  "schedule": "0 8 * * *",
  "skills": ["jobhawk"],
  "prompt": "Use the authorized redacted brief available to this job. Run one search. Return results privately. Skip blocked listings. Never contact employers."
}
```

On hosts with [local JobHawk MCP](assistants.md#local-mcp-clients),
`watch_jobs` can check once and remember returned IDs and links. This
requires explicit access to the redacted brief and local history. If
the tool is unavailable, use public search or report the missing access.
Never treat an unavailable source as evidence that no jobs exist.

## See which applications need help

The applicant can separately configure [local Autopilot](autopilot.md).
Only that runner handles recurring forms and email under its approved
plan. Keep one runner. A host must never approve prompts, run another
application loop, manually retry a hold or clear job history.

On a host with approved terminal access on the same computer, use this
instruction for a private monitoring task.

> Check my existing local JobHawk hold list once using
> `jobhawk autopilot holds --summary --json`. Give me just the counts.
> If the report is unavailable, say so. Stop there. Do not run a search,
> submit applications, use mail or start a schedule.

This reads the latest saved snapshot. It cannot prove a runner is still
online. A remote assistant without local access can use counts you share
yourself. [Read the hold categories](autopilot.md#when-one-job-is-blocked).

## Generate the same instructions offline

```sh
jobhawk harness
jobhawk harness dot --prompt
jobhawk harness hermes --skill
jobhawk harness openclaw --json
jobhawk harness --json
```

Use the names `dot`, `muse`, `openclaw`, `hermes`, `claude`, `claude-code`,
`grok-bot` or `antigravity`. The aliases `opencla` and `grok` also work.
A name alone prints setup steps and the task. `--prompt` prints the
copyable task. `--skill` prints a skill file for the four local hosts.
`--json` displays the guide as data. These commands never read your
resume, use the network or change a schedule.
