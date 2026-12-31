# Jobbird autoresearch

Should a job with three matching skills come before one that takes four
minutes less to apply for? When you write to a hiring lead, do you prefer
opening with their project or with something you built?

Give Jobbird a few choices you've made. It tests the alternatives offline
and reports how well they predict choices you set aside. **A resume is still
enough for a normal search.** Run an experiment only when asked.

## Try both experiments

In a virtual environment, run `python -m pip install .` from the
[Jobbird checkout](README.md#run-a-local-search). Try this from any directory.

```sh
jobbird autoresearch --demo
```

The fictional ranking example improves from 1 of 3 to 3 of 3 on the first
set and from 1 of 2 to 2 of 2 on the second. In the email example, leading
with the candidate's work looks best at first. It loses both comparisons
in the second set, so Jobbird recommends no change. Neither example changes
your settings.

With a chat assistant, try this instruction.

```text
Help me test how I prioritize jobs. Show two comparable openings from my
shortlists at a time. Ask which one I'd work on first. Hide the current rank.
Use only my actual choices. Set aside the last two comparisons before you
run Jobbird autoresearch. Show me the default and the result before using it.
```

## Collect choices

Pick one question and use the same criteria throughout. Decide the split
before looking at results. Use different openings in each set. Start with
at least three training choices and two fresh choices for the final check
(`holdout`). Five choices demonstrate the mechanics. A single changed vote
can reverse the result. Collect more independent choices before relying on it.

- **Ranking.** Use one search setup and comparable jobs with the same
  `decision.priority` and `decision.fit`. Exclude conflicts, skips,
  deferred jobs and unknown effort. Read `decision.minutes` and `score`
  from each job in a JSON report. Ask which the person would tackle
  first. The score counts matching terms. Configured searches count
  keyword hits and offline `rank` counts shared resume terms. Keep the
  same scoring method throughout.
- **Email.** For each verified opening where contact is welcome, compare
  two original versions in chat with the same evidence, recipient and
  purpose. Vary the opening. Lead with a verified team detail (`team_first`),
  a relevant candidate action (`example_first`) or one practical question
  (`question_first`). Alternate which option appears first. Ask which
  sounds more like the person. Include all three styles in each set.
  Follow the [writing rules](docs/cold-email.md). Never send a test email.

Record one pair per independent decision. Skip ties. Never infer votes from
clicks, delivery history, silence or a model's opinion. Never label your own
drafts on the person's behalf.

## Make a private feedback file

Start from [ranking.json](jobbird/examples/ranking.json) or
[email.json](jobbird/examples/email.json). Replace **every** fictional
pair. Save the file outside the checkout as `feedback.json`. Use only the
fields shown. The CLI accepts UTF-8 JSON up to 512 KiB.

```json
{
  "track": "ranking",
  "train": [
    {"id": "a", "preferred": {"minutes": 9, "score": 3}, "other": {"minutes": 5, "score": 1}},
    {"id": "b", "preferred": {"minutes": 8, "score": 4}, "other": {"minutes": 3, "score": 2}},
    {"id": "c", "preferred": {"minutes": 3, "score": 1}, "other": {"minutes": 7, "score": 2}}
  ],
  "holdout": [
    {"id": "d", "preferred": {"minutes": 8, "score": 3}, "other": {"minutes": 4, "score": 1}},
    {"id": "e", "preferred": {"minutes": 5, "score": 2}, "other": {"minutes": 10, "score": 3}}
  ]
}
```

Each set takes up to 200 pairs. Use unique arbitrary IDs of 1 to 48 ASCII
letters, digits, underscores or hyphens. Case differences do not make IDs
unique. Minutes must be whole numbers from 1 to 1440 and scores from 0 to
1000. Jobbird rejects a repeated ranking pair across sets, even in reverse.
It cannot tell whether two anonymous rows describe the same real opening.
For email use style names as the two values, for example
`{"id":"a","preferred":"example_first","other":"team_first"}`. Keep resumes,
job titles, addresses, links, message bodies and names out of both files.

## Run one bounded experiment

```sh
jobbird autoresearch feedback.json
jobbird autoresearch feedback.json --json > results.json
```

The second command saves the same experiment as an aggregate trial log.
No network, model training, API key, mailbox or search history is involved.

1. Freeze the data, scoring rule and trial budget. Count one correct choice
   whenever the preferred option comes first. Every pair has equal weight.
2. For ranking, start with the shorter application. Try 0, 1, 2, 3, 5, 8
   and 13 minutes of extra effort per additional matching term. Sort by
   `minutes - weight * score`, lowest first. Break ties by actual time,
   then more matches. Estimates stay intact.
3. For email, start with team, example, question as the comparison order.
   Try all six orders of preference. This order is for comparing possible
   openings. It does not prescribe the sequence of sentences in a note.
4. Log the baseline. Keep a strategy only when it improves the best
   training count so far. Discard ties and losses. The JSON `trials`
   array records each strategy, count and decision.
5. Compare just the baseline and training winner on the holdout. Promote
   only if both counts strictly improve. The first email style also needs
   at least one win in each set. Otherwise `selected` stays at baseline.
   Stop here. Never choose another candidate based on the holdout. Use
   fresh examples for the final check if you change the experiment.

## Use the result

For ranking, pass the original pairs with the search you want to adjust.

```sh
jobbird rank resume.txt openings.json --feedback feedback.json
jobbird watch resume.txt --once --feedback feedback.json
```

`rank` is offline. [Watch](docs/assistants.md#repeat-a-search) checks public
sources. `search` and `discover` also accept `--feedback`. Each pass reads
the file again and reports the experiment. Invalid feedback stops the pass
before any provider query. Omit the flag to return to ordinary ordering.
No preference is written to search history. Priority, fit and known
effort still come first. When jobs in the same group need different checks,
such as verifying the opening and confirming eligibility, Jobbird keeps
the original order for that group. Skipped and deferred jobs also keep
their original order. Preferences never change the recommended route or
the form requirements.

For email, show the result to the assistant when asking for a draft. Use
the preferred style only if `promoted` is true, the person wants it and
the evidence supports it. Keep the usual originality checks. A formal
application always follows the employer's instructions.

With [local MCP](docs/assistants.md#local-mcp-clients), call `autoresearch`
with the object as `feedback`. Pass the same ranking object to `rank_jobs`,
`search_jobs`, `discover_jobs` or `watch_jobs` to use it. Without code
execution or MCP, an assistant can help collect choices and read the
aggregate report. It should never claim to have run a test it could not run.

## Why this design

[Andrej Karpathy's autoresearch](https://github.com/karpathy/autoresearch)
lets an agent vary a training program under a fixed budget and compare
results with a stable evaluator. Jobbird adapts the
[experiment protocol](https://github.com/karpathy/autoresearch/blob/228791fb499afffb54b46200aca536f79142f117/program.md)
with a small set of allowed strategies and a separate final check. No
upstream code runs here. The results measure agreement with the person's
choices. They provide no estimate of replies, interviews or offers.
