# LinkedIn practice and Hunter lookups

Choose a verified opening before reaching out. Check the employer's
instructions and the person's current role. Skip optional contact if
the employer rules it out. A message never replaces a required application.

## LinkedIn lab

> **Experimental. For educational use only.** LinkedIn prohibits
> unauthorized automation, including automated messaging. You could
> lose functionality or access to your account. Repeated temporary
> restrictions can become permanent. You are responsible for real
> submissions, messages and compliance with LinkedIn's rules. JobHawk
> comes without warranty. Its maintainers disclaim liability to the
> extent permitted by law. This warning grants no permission to automate.
> [User Agreement](https://www.linkedin.com/legal/user-agreement) ·
> [Prohibited software](https://www.linkedin.com/help/linkedin/answer/a1341387) ·
> [Account restrictions](https://www.linkedin.com/help/linkedin/answer/a1339697)

In chat, ask **"Use the LinkedIn lab to draft a note about the top verified
job. Use one detail from the team's post and one example from my resume."**
You can also ask to rehearse Easy Apply. Select `linkedin_lab` in clients
with MCP prompts. The assistant can start with a lead from the shortlist.

Try either fictional example from a [local checkout](../README.md#run-a-local-search).

```sh
python3 -m jobhawk linkedin-lab apply --demo
python3 -m jobhawk linkedin-lab message --demo
```

The local lab never visits LinkedIn, signs in, enters answers, sends
messages or submits applications. It works without a browser. No
`--auto-submit` option applies here. LinkedIn's
[Apply Connect](https://learn.microsoft.com/en-us/linkedin/talent/apply-connect)
accepts applications into partner recruiting systems. The
[open developer permissions](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access)
do not include sending private member messages. A disclaimer cannot
provide either permission.

### Rehearse the application

Keep your file outside the checkout. Save the example as
`~/linkedin-lab-apply.json`. Use only visible field labels and the
numbers of fields you've reviewed. Leave out answers, files and credentials.
All examples in this guide are fictional.

```json
{
  "url": "https://www.linkedin.com/jobs/view/500/",
  "company": "northwind",
  "fields": [
    {"label": "Resume", "type": "file", "required": true},
    {"label": "Do you need visa sponsorship?", "required": true}
  ],
  "reviewed": [1]
}
```

```sh
python3 -m jobhawk linkedin-lab apply --input "$HOME/linkedin-lab-apply.json"
```

JobHawk flags the second question. After you review that question
yourself, change `reviewed` to `[1, 2]` to try the next step. Numbers start
at one. Reset the list if the form changes. The lab only knows the labels
you provide. A completed rehearsal says nothing about eligibility or
whether LinkedIn received anything.

For a supplied job the lab checks your [application log](assisted-apply.md#application-log)
for the job ID and employer cooldown. Use the same public company identifier
across job boards. A block is a reason to stop. A rehearsal checks connected
log entries in memory and leaves your saved history alone.
Chat cannot see your application log by default. If a rehearsal says
**unchecked**, run `jobhawk applications --check URL --company COMPANY`
using your own local installation and confirmed job details.
If you proceed personally, [reserve the job before filling the form](assisted-apply.md#apply-in-a-separate-browser).
Confirm the reservation only after you see a receipt. For an earlier
submission without a reservation, use `jobhawk applications --record URL
--company COMPANY` or [connect an existing log](assisted-apply.md#connect-a-markdown-log).

### Draft a message

Save one verified hiring post or public profile link and your own facts
as `~/linkedin-lab-message.json`. The CLI assembles the text locally.
It cannot verify a person's identity, your claims or permission to contact.

```json
{
  "url": "https://www.linkedin.com/in/fictional-jo/",
  "name": "Jo",
  "role": "Fleet Planner",
  "team_fact": "Your team is testing night pickups at two depots.",
  "evidence": "I built a report that flags pickups outside the planned window.",
  "question": "How do dispatchers handle exceptions overnight?"
}
```

```sh
python3 -m jobhawk linkedin-lab message --input "$HOME/linkedin-lab-message.json"
```

Review the draft, length and destination. If you decide to use the
message, check the recipient in LinkedIn and [send it yourself](https://www.linkedin.com/help/linkedin/answer/a554575).
Keep any output containing personal information private.

## Hunter in chat

Attach the [skill](../skills/jobhawk/SKILL.md) or select the
`hunter_contact` MCP prompt. Ask **"Check which Hunter tools I have.
Can I look up Northwind's email format? Show me what you'd share first."**
JobHawk uses the tools your chat actually exposes. Its local MCP server
supplies instructions and never receives a contact or an API key for this.

| You want | Hunter operation | Minimum input | What to expect |
| --- | --- | --- | --- |
| A named person's work email | Email Finder | Confirmed name and employer domain | A match or no result. Check whether the address was found or inferred. |
| The company format | Domain Search | Employer domain | A pattern such as `{first}.{last}` if available. Never generate addresses from it. |
| To check an address | Email Verifier | One existing work address | Delivery status. Catch-all, pending and unknown results are inconclusive. |
| Coverage at a company | Email Count | Employer domain | A count only. |

- **ChatGPT.** The [standard Hunter plugin](https://help.hunter.io/en/articles/15702684-how-to-connect-hunter-to-chatgpt)
  supports verification and counts. It lacks Finder and Domain Search.
- **Claude and other compatible hosts.** If a needed tool is missing,
  use Hunter's [official MCP instructions](https://hunter.io/api-documentation/v2).
  Add `https://mcp.hunter.io/mcp` as a remote connector where supported
  and authorize with Hunter. This also works on eligible ChatGPT
  workspaces. Your host or administrator controls availability.
- **Without the tool.** Use [Hunter's website](https://hunter.io/) yourself.
  Never paste a key into a chat. JobHawk does not guess an address or
  try variants when a lookup fails.

For teams with a shared credit pool, Hunter's [MCP tool list](https://hunter.io/api-documentation/v2)
lists one credit for Finder, one per ten returned contacts rounded up for
Domain Search, half a credit for Verifier and free counts. Check your
plan and connector for the actual charge. An approved format lookup can
consume a credit even if you only see a pattern.

**Review the account effects first.** Use only one confirmed work
identity, business domain or professional email. Before each call check
the destination, input, credits and account settings. Hunter can
[save leads automatically](https://help.hunter.io/en/articles/9492140-how-to-save-leads-or-companies-in-hunter).
Verification may update an existing lead and cancel unsent sequence
emails for an invalid address. A domain search can return and save
individual contacts even if you only display the format. A verification
must return the same mailbox, including the exact spelling and case
before `@`. Conflicting results cannot verify the recipient. Decline if
you are unsure. No lookup is part of discovery or scheduled searches.

## Hunter from a terminal

Try a fictional result with `python3 -m jobhawk hunter find --demo`.
For a preview, save one of these objects as `~/hunter-request.json`.
Choose the matching action. Keep the name and address out of your
command history.

| Action | JSON file contents |
| --- | --- |
| `find` | `{"domain":"northwind.example","first_name":"Jo","last_name":"Lane"}` |
| `pattern` or `count` | `{"domain":"northwind.example"}` |
| `verify` | `{"email":"jo.lane@northwind.example"}` |

```sh
python3 -m jobhawk hunter find --input "$HOME/hunter-request.json"
```

The preview is offline. For a live lookup you need an installed, trusted
[Composio CLI](https://docs.composio.dev/docs/cli) with an existing
Hunter connection. Replace `work` with its account alias and use your
own confirmed inputs. Run this command yourself in an interactive terminal.

```sh
python3 -m jobhawk hunter find --input "$HOME/hunter-request.json" --composio-account work
```

Read the disclosure and confirm only if you approve that single lookup
through Composio and Hunter. Both services' policies and costs apply.
JobHawk does not retry, launch a campaign or save a local contact list.
Add `--json` for structured output. Treat terminal output and redirected
files as sensitive.
