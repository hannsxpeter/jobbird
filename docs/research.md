# Why JobHawk works this way

The question behind JobHawk is simple. Which openings are worth a closer
look today? For the 2.5 review of search, coaching, tracking and forms,
see [the project comparison](project-comparison.md).

| What we examined | What JobHawk takes from it |
| --- | --- |
| [Sellbird](https://github.com/ethanplusai/sellbird/tree/b9787e43dd06f75fb000b42aab8cd611fd93abb4) runs discovery locally and gives a person a review step before outreach. | A resume or a saved watchlist guides discovery. The review queue becomes a shortlist. The user can request [a cold email in chat](cold-email.md). |
| [JobSpy](https://github.com/speedyapply/JobSpy) supports multi-board searches and [MCP](https://github.com/speedyapply/JobSpy/blob/main/mcp/README.md). | Keep the command line usable on its own. Use the same report in chat and in tools. |
| [JobOps](https://github.com/DaKheera47/job-ops) combines discovery with resume editing, fit scoring and tracking. | Explain what affected ranking. Keep a local CV draft separate from the approved document. Report evidence gaps without estimating a hiring probability. |

## What the sources can tell us

- [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) and
  [Remotive](https://github.com/remotive-com/remote-jobs-api) offer
  public listings. [Use a date limit](platforms.md#check-recent-listings)
  to narrow a batch. A recent feed date cannot confirm that an employer
  still accepts applications. Remotive publishes with a 24-hour delay.
- [Himalayas](https://himalayas.app/docs/remote-jobs-api) offers public
  remote job search across employers. Use generic role names, preserve its
  listing link and credit the source. Feeds can lag employer changes.
- [Gmail](https://support.google.com/mail/answer/7190) and
  [Microsoft Graph](https://learn.microsoft.com/en-us/graph/search-query-parameter)
  support scoped message searches. The assistant handles authorized mailbox
  access. The local tool checks public posting IDs independently.
- [Greenhouse](https://docs.greenhouse.io/job-board.html) publishes job lists
  with optional content. Its update timestamp can reflect an edit. JobHawk
  does not use it as a posting date.
- [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) can
  return secondary locations, remote status and listings hidden from the
  public board. JobHawk skips entries explicitly marked unlisted.
- [Lever](https://github.com/lever/postings-api) distinguishes a hosted
  description from the application form. JobHawk links to the description.

[Open web discovery](platforms.md) reaches beyond the named platforms.
The remote feed, public alert links and saved employer boards are
additional sources. The
[portable skill](../skills/jobhawk/SKILL.md) can find additional employers. Browser coverage, source access and search quality vary by client.
A zero-result run only describes the sources that responded.

## Search without Exa

The [local preview](platforms.md#preview-search-sources) tries a search order
once. [Autopilot setup](autopilot.md#choose-search-sources) requires
approval for recurring searches. Open source describes
the software license. Free access describes the cost of a request.

| Option | Coverage and tradeoff |
| --- | --- |
| [Open Jobs Data](https://github.com/ConorsCode/open-jobs-data) | A daily, tech-leaning public directory with employer links. JobHawk [selects board IDs locally](platforms.md#how-jobhawk-finds-companies) and requests current listings separately. Directory entries can outlast a vacancy. |
| [SearXNG](https://github.com/searxng/searxng) | Open-source metasearch under the AGPL. The local [search API](https://docs.searxng.org/dev/search_api.html) takes `q` at `/search`. Enable JSON in `settings.yml` for `format=json`. The operator chooses which upstream engines receive queries. |
| [Himalayas API](https://himalayas.app/api) | Free, keyless access to remote leads. Preserve original links, credit [Himalayas](https://himalayas.app) and check each opening manually. |
| [Greenhouse](https://docs.greenhouse.io/job-board.html), [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) and [Lever](https://github.com/lever/postings-api) | Fixed public APIs provide employer listings directly. A starter list can miss entire industries or regions. |
| [DDGS](https://github.com/deedy5/ddgs) and [JobSpy](https://github.com/speedyapply/JobSpy) | Alternatives considered. DDGS defaults to automatic backend selection, making destinations harder to predict. JobSpy scrapes job boards and can encounter rate limits. Neither runs in Autopilot. |

For [separately approved company research](autopilot.md#choose-research-sources),
JobHawk can query English Wikipedia through [MediaWiki REST](https://www.mediawiki.org/wiki/API:REST_API/Reference/Sample_code:Search_pages/en)
or your local SearXNG. Wikipedia can supply basic context. A search by
board identifier can return an unrelated article. Neither service can
confirm an opening or establish what the applicant did.

## ATS, forms and LinkedIn research

We compared source code and public documentation for the following
projects. JobHawk implements these ideas independently with its existing
Python stack. It bundles none of these projects or their browser extensions.

| Project and source | What we used | Where the behavior stops |
| --- | --- | --- |
| [Resume Matcher, keyword matching](https://github.com/srbhr/Resume-Matcher/blob/0732f44c19febc00709c35403a86156bef369433/apps/frontend/lib/utils/keyword-matcher.ts) | Compare terms in the job description against the resume. Print the matched and unseen terms so a reader can check them. | A missing term can be a synonym, a preference or an irrelevant mention. JobHawk leaves the resume unchanged. |
| [ApplyAI, Greenhouse adapter](https://github.com/muhammad-saadd/applyai/blob/d4a97b5643aa219592883a43b068fc18dff94678/content_scripts/greenhouse.js) and [Work Pls, provider rules](https://github.com/jeffistyping/workpls/blob/be9fada0f18551b7a9cfdd7d8a7a9f279d708420/providers/greenhouse.js) | Separate provider-specific extraction from identifying shared field labels. JobHawk groups resume upload and paste alternatives under one question. | For Greenhouse, use only labels and question metadata. No autofill or saved answers. |
| [JobOps, Greenhouse URL parsing](https://github.com/DaKheera47/job-ops/blob/c28135328ddcac31cafffbc614f8b8725610abd5/career-boards/greenhouse/src/greenhouse-url.ts) | Resolve board identity and posting ID independently of a tracking URL. | Live checks use fixed official API hosts. Unrecognized URLs remain unverified. |
| [JobSpy, posting fields](https://github.com/speedyapply/JobSpy#jobpost-schema) | Keep the discovery link separate from the direct employer link. Deduplicate shared LinkedIn links by job or activity ID. | Use indexed results or optional saved leads. Do not operate a LinkedIn crawler. |

[Greenhouse's job detail endpoint](https://docs.greenhouse.io/job-board.html)
documents `questions=true`, multiple controls per question, compliance
groups and explicit consent flags. [Lever](https://github.com/lever/postings-api)
and [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) offer
public listing data. JobHawk leaves their form details unknown unless a user
or assistant supplies visible labels.

[LinkedIn restricts third-party site automation](https://www.linkedin.com/help/linkedin/answer/a1341543).
Its [Job Posting API](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview)
serves authorized posting partners. JobHawk uses a public web index for
discovery and looks to employers for confirmation.

## Find LinkedIn vacancies and hiring posts automatically

Three open-source projects informed the design. JobHawk implements these
ideas independently. None of their code or dependencies is bundled.

| Project and source | What JobHawk uses |
| --- | --- |
| [Between Jobs, hiring signal search](https://github.com/Career-Forge/between-jobs/blob/5112d5c7d6ecade348428d1179cc668cbbc95128/src/between_jobs/api/hiring_signal_search.py) | Query a search provider for hiring leads. Bound the results and treat returned URLs as data. |
| [Vigía, LinkedIn posts](https://github.com/joseguzmann/vigia/blob/52857710d268a48e5bffe548c2e270673f7771b6/src/vigia/sources/linkedin_posts.py) | Search posts separately. Filter candidate pitches and stale activity. A post timestamp inferred from its ID is a heuristic. |
| [Sarthi, hiring posts](https://github.com/tech-shubh7/Sarthi/blob/47afceb0bead5c48fb7e9f15dd7ecfada9a23648/src/sarthi/profile/hiring_posts.py) | Build targeted queries from role titles. Collapse different public links to the same activity ID. |

JobHawk calls the read-only web search tool on
[Exa's hosted MCP server](https://exa.ai/docs/get-started/exa-mcp)
using its [public interface](https://github.com/exa-labs/exa-mcp-server).
That lets the basic CLI run without installing an SDK or configuring a key.
Free access can be throttled. Results depend on indexing and their format
can change. A supported host can search the public web independently and
send hits to JobHawk for [offline ranking](review.md#use-local-mcp).
No sign-in, LinkedIn session, automated feed reading or browser extension
is involved.

## Resume and cover letter screening

[The application evidence review](applications.md) separates a randomized
resume study from observational findings about letters and from ATS vendor
documentation. These sources inform editing and form checks. JobHawk
does not assign an interview probability or a universal ATS score.

[Agent Reach](review.md#agent-reach) can provide public job listings and
posts through its existing CLI. Its public route uses the same web index
as JobHawk. We keep the original ranking, deduplication and employer checks.
Applicants choose which sites or email recipients can receive their CV.
Our [comparison of application tools](assisted-apply.md#what-we-learned-from-other-projects)
explains how JobHawk handles approval and uncertain results across hosted forms.

## What can we learn from a shortlist?

[Recurring gaps](next-steps.md#spot-repeated-gaps) count missing skill
evidence across distinct qualifying openings. This gives you a place to
start reviewing your experience. It never changes the ranking.


[Karpathy's experiment loop](https://github.com/karpathy/autoresearch)
gave us a way to compare a small change against a fixed baseline.
[JobHawk's version](../program.md) scores anonymous pairs of choices and
checks the training winner against a separate set. The objective is narrow.
Someone may prefer a particular opening line even if it has no effect on
replies. A better ranking on a handful of decisions can also reflect chance.

## Improvements worth testing next

1. **Make the first board easier to add.** Turn a recognized link into a
   preview of the employer and listing count before saving. Test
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
