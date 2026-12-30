# Why Jobbird works this way

The question behind Jobbird is simple. Which openings are worth a closer
look today?

| What we examined | What Jobbird takes from it |
| --- | --- |
| [Sellbird](https://github.com/ethanplusai/sellbird/tree/b9787e43dd06f75fb000b42aab8cd611fd93abb4) runs discovery locally and gives a person a review step before outreach. | A resume or a saved watchlist guides discovery. The review queue becomes a shortlist. That is where the workflow ends. |
| [JobSpy](https://github.com/speedyapply/JobSpy) supports multi-board searches and [MCP](https://github.com/speedyapply/JobSpy/blob/main/mcp/README.md). | Keep the command line usable on its own. Use the same report in chat and in tools. |
| [JobOps](https://github.com/DaKheera47/job-ops) combines discovery with resume editing, fit scoring and tracking. | Focus on discovery. Show the words that affected ranking. Leave interview odds and resume edits out. |

## What the sources can tell us

- [Himalayas](https://himalayas.app/docs/remote-jobs-api) offers public
  remote job search across employers. Use generic role names, preserve its
  listing link and credit the source. Feeds can lag employer changes.
- [Gmail](https://support.google.com/mail/answer/7190) and
  [Microsoft Graph](https://learn.microsoft.com/en-us/graph/search-query-parameter)
  support scoped message searches. The assistant handles authorized mailbox
  access. The local tool checks public posting IDs independently.
- [Greenhouse](https://docs.greenhouse.io/job-board.html) publishes job lists
  with optional content. Its update timestamp can reflect an edit. Jobbird
  does not use it as a posting date.
- [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) can
  return secondary locations, remote status and listings hidden from the
  public board. Jobbird skips entries explicitly marked unlisted.
- [Lever](https://github.com/lever/postings-api) distinguishes a hosted
  description from the application form. Jobbird links to the description.

Resume discovery covers remote roles and public leads from alerts. An
optional watchlist checks specific employers. The
[portable skill](../skills/jobbird/SKILL.md) can find additional employers. Browser coverage, source access and search quality vary by client.
A zero-result run only describes the sources that responded.

## Improvements worth testing next

1. **Make the first board easier to add.** Recognize supported career page
   links and preview the employer and listing count before saving. Test
   custom domains, renamed boards and the EU Lever endpoint.
2. **Distinguish remote from eligible.** Show the source sentence about
   permitted countries or time zones next to the location. Preserve an
   unknown state when the page is silent or contradictory.
3. **Compare pay carefully.** Show original currency, period and a source
   link before adding pay filters. Test hourly, annual and multi-region
   ranges. Keep missing pay visible.
4. **Spot changed listings.** Report material edits and possible reposts
   separately from first sightings. Never infer that a job closed from
   a failed board fetch.

These are proposals. The current behavior is covered in the
[search guide](boards.md).
