# After the shortlist

JobHawk can help you decide what to learn, prepare for an interview and
see which applications need attention. These tools work offline. They never
send a message, apply again or change your saved plan.

## Try it in chat

Give your assistant the [JobHawk instructions](../skills/jobhawk/SKILL.md).
You can leave your contact details out. Choose one request.

> I’m considering these roles. Which requirements appear in more than
> one job? Separate things I may have left off my CV from skills I’d
> actually need to learn. Ask me before deciding which is which.

> I have 20 minutes before my interview. Compare this posting with my
> resume. Ask me one question at a time. If my answer is vague, ask
> what I did personally and what changed.

> Here are my application stages and dates. What needs checking today?
> Keep anything without a receipt separate. Don’t contact anyone.

For the same calculations on your computer, use the [local version](local.md)
or a [connected assistant](assistants.md#interview-practice-and-application-updates).
The examples below use fictional data. Open a terminal in the JobHawk
folder. On Windows you can use `py` in place of `python3`.

```sh
python3 -m jobhawk practice --demo
python3 -m jobhawk pipeline --demo
```

## Spot repeated gaps

When you [rank a shortlist](decision-tree.md#rank-a-supplied-shortlist)
or [search from a resume](platforms.md), look for the summary of recurring
requirements. It covers the jobs shown in that result. Changing the list or
the result limit can change the summary.

For example, imagine two roles require SQL and a third calls it a bonus.
If your CV never mentions SQL, check whether you wrote queries, ran
existing reports or worked from exported data. Those are different
experiences. If you never used SQL, a small practice project might help.
Describe it as practice.

JobHawk looks for recognized terms across distinct open roles with
moderate or strong fit and clear constraints. It excludes closed jobs,
unverified leads and jobs marked to skip. A repeated requirement needs
at least two qualifying openings. Required evidence and optional skills
are separate. A broad web search can return only unverified leads. Check
the employers' postings and rank the verified list before drawing conclusions.

This summary cannot tell you what the entire market wants. It does not
change any job’s rank or decide whether to apply.

## Practice for an interview

Save the job description as a plain UTF-8 text file with up to 100,000
characters. Use a CV with up to 100,000 characters and the title from the
opening. Choose 10, 20 or 45 minutes. The default
is 20.

```sh
python3 -m jobhawk practice "$HOME/Documents/analyst.docx" --title "Systems Analyst" --text "$HOME/Documents/posting.txt" --minutes 20
```

In a 20-minute session, spend four minutes on the opening questions,
seven on one example, four on gaps, three preparing a question for the
team and two reviewing the answer. The STAR structure helps you tell
one story.

| Part | Question to answer |
| --- | --- |
| Situation | What was happening before the rollout? |
| Task | Which part were you responsible for? |
| Action | What did you personally change, check or decide? |
| Result | What improved, and how do you know? |

The local command prints a plan. You can rehearse on your own or ask
an assistant to play the interviewer. If the posting calls for something
you haven’t done, describe related work and be clear about the gap.
A suggested topic never becomes a claim in your profile.

## Check application updates

**For one Autopilot run**, save a copy of the latest JSON report to a
new file in a private folder outside the repository. You can also open a
report you already saved. A report can contain job links and filenames.

```sh
jobhawk autopilot report --json > "$HOME/Documents/jobhawk-latest.json"
jobhawk pipeline "$HOME/Documents/jobhawk-latest.json"
```

The first command requires an existing local plan and report. It never
starts a run. Use a fresh filename each time because `>` replaces an
existing file. The second command assigns an anonymous ID by row number.
A single report is a snapshot. It cannot tell whether an employer replied
later. Jobs left for manual review or deferred are counted separately.

**For your own tracking**, keep one row per job in a private JSON file.
Update the existing row when its stage changes. Use an anonymous ID like
`A1` that you can look up privately. Leave out names, emails, job links
and notes. Try this [sample file](../jobhawk/examples/pipeline.json).

```sh
python3 -m jobhawk pipeline jobhawk/examples/pipeline.json --as-of 2030-04-12
```

```json
[
  {"id": "A1", "stage": "submitted", "date": "2030-04-05", "channel": "form"},
  {"id": "A2", "stage": "sent", "date": "2030-04-11", "channel": "email"},
  {"id": "A3", "stage": "interview", "date": "2030-04-10", "next_date": "2030-04-14", "channel": "manual"}
]
```

`date` is when the current stage started. Use `next_date` for an agreed
deadline or a check you want to make. Use dates in YYYY-MM-DD format.
Without `--as-of`, the review uses the local date for an anonymous
list and UTC for an Autopilot report, matching its timestamp.
Supply at most 500 rows in a file up to 512 KiB. Each ID is one uppercase English letter followed by one to five
digits. Set `channel` to `form`, `email` or `manual`.

| Stage | What to do |
| --- | --- |
| `submitted` | Keep the receipt. Without a specific date, check your records after seven days. |
| `sent` | Check Sent and look for a receipt. An email alone cannot establish employer acceptance. |
| `uncertain` | Check the portal or mailbox before doing anything else. Avoid a repeat attempt. |
| `interview` | Confirm the timing and prepare an example. |
| `offer` | Check the reply deadline and terms. |
| `rejected` or `withdrawn` | Keep the outcome in the totals. No follow-up is due. |

Stage and channel counts describe the supplied snapshot. They cannot
establish conversion rates or predict the chance of an offer. Only the
applicant can confirm a stage change. No mailbox is read and no
application history is modified.

## Check the CV version

If you have several copies of a resume, compare one with the saved
Autopilot JSON report. Choose the file yourself. Use ordinary local
files without symbolic links. The report can be up to 512 KiB and the
CV up to 5 MiB.

```sh
jobhawk pipeline "$HOME/Documents/jobhawk-latest.json" --compare-cv "$HOME/Documents/analyst.docx"
```

Match each anonymous ID to its original row in the report. The check
uses the first ten characters of the file's SHA-256 fingerprint. Renaming
a file keeps its fingerprint. Editing and saving the contents can change
it. A difference is a reason to check your files before the next application.

In the JSON output, `cv_comparison.attempts` shows `matching`,
`changed` or `missing` for the listed version. A text-only message
shows `no_attachment`. An unrecognized method shows `unknown`.

A short fingerprint is a version hint. It cannot prove that the entire
file is identical or that the employer received it. A text-only introduction
has no attachment. When a send is uncertain, check your records before
trying again. This check does not open any path named inside the report.

## Keep a private timeline

Upgrading with an existing timeline? [Follow the upgrade steps](local.md#upgrading-to-jobhawk)
before importing or recording another event.

Use this option if you want to remember outcomes across runs. The timeline
is off until you import a saved run or record an event. Both actions are
local. You can use the read-only `pipeline` report without saving anything.

```sh
jobhawk timeline import "$HOME/Documents/jobhawk-latest.json"
jobhawk timeline show
```

The import gives each attempt a stable ID such as `T1`. Keep the original
report in a private folder so you can match that ID to the listed row.
Only submitted, sent or uncertain attempts get an ID. Reimporting the same
run in the same order keeps later updates. Leave the original order intact.

When something changes, record the actual date and use the ID you received.
For example, if `T1` led to an interview and you applied to another job
yourself, you could enter these two events. Replace the example IDs and
dates before running the commands. They write to your local history.

```sh
jobhawk timeline record T1 interview --date 2026-04-10 --next-date 2026-04-14
jobhawk timeline record M1 submitted --channel manual --date 2026-04-11
jobhawk timeline show
```

Use the same stages and channels as the [snapshot](#check-application-updates).
For a new ID, the channel defaults to `manual`. Keep the channel fixed
and enter events in chronological order through today (UTC). An import uses
the run identifier and original row number. Older reports without a run
identifier use the UTC timestamp. The timeline can hold 500 IDs and 5,000
events within 512 KiB.

The timeline counts each ID once per milestone. Two interview rounds for
one job still count as one job that reached interview. These counts describe
only the outcomes you recorded. No mailbox access or automatic follow-ups.

JobHawk keeps unencrypted timeline data in
`~/.jobhawk/autopilot/timeline.json`. Keep your account and backups private.
Use a private local folder on Windows, macOS or Linux. The first save
requires a filesystem that can publish the file in one step without
overwriting another file. If a privacy or storage check fails, leave the
original file intact and check your account and folder permissions.

To forget this history, close any timeline commands and remove just that
file. Removing it leaves your original reports, plan and duplicate protection
intact. A manual timeline entry does not block a later application. To
prevent duplicates, use the [application log](assisted-apply.md#application-log).
