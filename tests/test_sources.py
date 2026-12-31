"""Fictional indexed openings. Only the mocked public search transport may run."""

import json
import unittest
from unittest.mock import MagicMock, call, patch
from urllib.parse import urlsplit

from jobbird import boards, shortlist, sources, webindex


ROLE = "Data Analyst"
SITES = {
    "greenhouse": "job-boards.greenhouse.io",
    "ashby": "jobs.ashbyhq.com",
    "lever": "jobs.lever.co",
    "workable": "apply.workable.com",
    "workday": "myworkdayjobs.com",
    "linkedin": "linkedin.com/jobs/view",
}
URLS = {
    "greenhouse": "https://job-boards.greenhouse.io/Sun_1/jobs/40{}",
    "ashby": "https://jobs.ashbyhq.com/Sun_1/aa000000-11bb-22cc-33dd-00000000000{}",
    "lever": "https://jobs.lever.co/Sun_1/aa000000-11bb-22cc-33dd-00000000000{}",
    "workable": "https://apply.workable.com/sun/j/ABC12{}/",
    "workday": "https://sun.wd5.myworkdayjobs.com/en-US/External/job/Ottawa/Analyst_R4{}",
    "linkedin": "https://www.linkedin.com/jobs/view/40{}/",
}


def hit(provider, n=0):
    return {"url": URLS[provider].format(n) + "?token=private#hidden", "title": ROLE}


def opening(provider, n=0):
    company = "Sun_1" if provider in ("greenhouse", "ashby", "lever") else "Employer unverified"
    return {"url": URLS[provider].format(n), "title": ROLE, "company": company,
            "description": "", "status": "unverified"}


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected request")))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.wait = self.enterContext(patch("jobbird.sources.sleep"))

    def test_fixed_exa_queries_and_no_result_fetches(self):
        self.assertEqual(sources.PROVIDERS, tuple(SITES))
        connection = self.https.return_value
        replies = []
        for provider in SITES:
            text = f"Title: {ROLE}\nURL: {hit(provider)['url']}\nHighlights: SQL"
            reply = MagicMock(status=200, length=None)
            reply.headers.get_content_type.return_value = "application/json"
            reply.read1.side_effect = [json.dumps({
                "jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]},
            }).encode(), b""]
            reply.__enter__.return_value = reply
            replies.append(reply)
        connection.getresponse.side_effect = replies
        self.assertEqual(sources.find(ROLE), {
            "openings": [dict(opening(p), description="SQL") for p in SITES],
            "coverage": {p: {"status": "ok", "accepted": 1} for p in SITES}, "errors": [],
        })
        self.assertEqual(self.https.call_args_list, [call("mcp.exa.ai", timeout=8)] * 6)
        self.assertEqual(self.wait.call_args_list, [call(7)] * 5)
        for request, site in zip(connection.request.call_args_list, SITES.values(), strict=True):
            self.assertEqual(request.args, ("POST", "/mcp?tools=web_search_exa"))
            params = json.loads(request.kwargs["body"])["params"]
            self.assertEqual(params["name"], "web_search_exa")
            self.assertEqual(params["arguments"]["query"], f'site:{site} "{ROLE}" job opening')
            self.assertEqual(params["arguments"]["numResults"], 10)
            self.assertNotIn("private", str(request))

    def test_only_exact_roles_and_providers_before_any_request(self):
        class Forged(str):
            def __format__(self, spec):
                return "private"

        for role in (None, [], "data analyst", ROLE + "\nprivate", Forged(ROLE)):
            with self.subTest(role=role), self.assertRaises(boards.BoardError):
                webindex.lookup_provider(role, "lever")
            for hits in (None, {}):
                with self.assertRaises(ValueError):
                    sources.find(role, hits=hits)
        for provider in (None, [], "Lever", "job", "post", "lever site:example.invalid", Forged("lever")):
            with self.subTest(provider=provider), self.assertRaises(boards.BoardError):
                webindex.lookup_provider(ROLE, provider)
        with self.assertRaises(boards.BoardError):
            webindex.lookup(ROLE, "lever")
        self.https.assert_not_called()

    def test_offline_caps_each_source_and_ranks_all_48(self):
        hits = {p: [hit(p, n) for n in range(10)] for p in reversed(SITES)}
        report = sources.find(ROLE, hits=hits)
        expected = [opening(p, n) for p in SITES for n in range(8)]
        self.assertEqual(report, {"openings": expected,
                                  "coverage": {p: {"status": "ok", "accepted": 8} for p in SITES},
                                  "errors": []})
        ranked = shortlist.rank("Data Analyst\nSQL", report["openings"])
        self.assertCountEqual([(job["url"], job["decision"]["status"]) for job in ranked],
                              [(row["url"], "unverified") for row in expected])
        self.https.assert_not_called()
        self.wait.assert_not_called()

    def test_offline_canonical_duplicates_and_untrusted_text(self):
        hits = {
            "ashby": [dict(hit("ashby"), url=URLS["ashby"].format(0) + "/application"), hit("ashby")],
            "workable": [hit("workable"), dict(hit("workable"), url=URLS["workable"].format(0).rstrip("/"))],
            "linkedin": [
                {"url": "https://ca.linkedin.com/jobs/view/analyst-400?trk=private",
                 "title": "Data Analyst pat@example.invalid ?trk=private", "published": "2026-03-01",
                 "snippet": "SQL\n<b>Excel</b> https://example.invalid/?token=private access_token=private"},
                hit("linkedin"),
            ],
            "lever": [],
        }
        skipped = {p: {"status": "skipped", "accepted": 0} for p in SITES}
        self.assertEqual(sources.find(ROLE, hits={}), {"coverage": skipped, "openings": [], "errors": []})
        self.assertEqual(sources.find(ROLE, hits=hits), {
            "coverage": skipped | {p: {"status": "ok", "accepted": int(bool(rows))} for p, rows in hits.items()},
            "openings": [opening("ashby"), opening("workable"), dict(opening("linkedin"), description="SQL Excel")],
            "errors": [],
        })
        self.https.assert_not_called()
        self.wait.assert_not_called()

    def test_duplicate_closure_wins_in_either_order_before_the_cap(self):
        for provider in ("lever", "linkedin"):
            listing = hit(provider)
            others = [dict(hit(provider, n), snippet="Manage closed accounts.") for n in range(1, 8)]
            expected = [(opening(provider, n)["url"], "closed" if n == 0 else "unverified")
                        for n in range(8)]
            for evidence in ({"snippet": "Job is closed."}, {"title": "Data Analyst (Closed)"},
                             {"title": "", "snippet": "Position filled."}):
                duplicate = dict(listing, url=URLS[provider].format(0), **evidence)
                for first, last in ((listing, duplicate), (duplicate, listing)):
                    with self.subTest(provider=provider, evidence=evidence, first=first):
                        rows = [first, *others, last]
                        openings = sources.find(ROLE, hits={provider: rows})["openings"]
                        self.assertCountEqual([(r["url"], r["status"]) for r in openings], expected)
                        ranked = shortlist.rank(ROLE, openings)
                        self.assertCountEqual([(r["url"], r["decision"]["status"]) for r in ranked], expected)

    def test_hiring_headlines_use_safe_details_and_keep_the_actual_role(self):
        hits = {p: [
            dict(hit(p), title="+1 (613) 555-0100 hiring Senior BI Analyst in Ottawa | LinkedIn"),
            dict(hit(p, 1), title="Example Works hiring Data Analyst in Doe, Jane | LinkedIn"),
            dict(hit(p, 2), title="Lead Reporting Analyst"),
            dict(hit(p, 3), title="Data Engineer"),
            dict(hit(p, 4), title="Data Analyst II"),
            dict(hit(p, 5), title="Data Analyst +1 613 555 0100"),
            dict(hit(p, 6), title="Jane Doe hiring now +1 613 555 0100"),
        ] for p in SITES}
        hits["linkedin"].append(dict(hit("linkedin", 7),
                                     title="Example Works hiring Senior Data Analyst in Ottawa | LinkedIn"))
        hits["linkedin"].append(dict(hit("linkedin", 8), title="Jane Doe | Senior Data Analyst"))
        report = sources.find(ROLE, hits=hits)
        titles = ("Senior BI Analyst", ROLE, "Lead Reporting Analyst", "Data Engineer", "Data Analyst II", ROLE)
        expected = [dict(opening(p, n), title=title) for p in SITES for n, title in enumerate(titles)]
        expected.append(dict(opening("linkedin", 7), title="Senior Data Analyst at Example Works in Ottawa"))
        expected.append(dict(opening("linkedin", 8), title="Senior Data Analyst"))
        self.assertEqual(report["openings"], expected)
        self.assertNotIn("555-0100", json.dumps(report))
        self.assertNotIn("Doe", json.dumps(report))

    def test_hiring_matches_only_the_advertised_position(self):
        rows = [
            dict(hit("linkedin"), title="Data Analyst Association hiring Data Engineer in Ottawa | LinkedIn"),
            dict(hit("linkedin", 1), title="Example Works hiring Data Engineer in Data Analyst City | LinkedIn"),
            dict(hit("linkedin", 2), title="Data Analyst Association HIRING: Senior BI Analyst in Ottawa"),
        ]
        self.assertEqual(sources.find(ROLE, hits={"linkedin": rows})["openings"],
                         [dict(opening("linkedin", 2), title="Senior BI Analyst")])

    def test_hiring_requires_a_position_before_employer_or_location(self):
        headings = (
            "Example Works hiring Data Engineer for Data Analyst Association",
            "We are hiring for Data Engineer at Data Analyst Association",
            "Example Works hiring Data Engineer in Data Analyst City",
            "Example Works hiring Data Engineer - Data Analyst Association",
            "Example Works hiring Data Engineer | Data Analyst Association",
            "We are hiring for Data Analyst Association",
            "We are hiring at Data Analyst Association",
            "We are hiring for Data Analyst",
            "Example Works hiring for Senior BI Analyst for Jane Doe",
            "We are hiring for Entry-Level Data Analysts at Example Works",
        )
        hits = {p: [dict(hit(p, n), title=t) for n, t in enumerate(headings)] for p in SITES}
        titles = {7: ROLE, 8: "Senior BI Analyst", 9: "Entry-Level Data Analyst"}
        self.assertEqual(sources.find(ROLE, hits=hits)["openings"],
                         [dict(opening(p, n), title=t) for p in SITES for n, t in titles.items()])

    def test_trailing_hiring_tags_require_a_matching_standalone_role(self):
        headings = (
            "Senior Data Analyst #NowHiring",
            "Lead BI Analyst | We are hiring!",
            "Data Analyst - We are hiring",
            "Senior BI Analyst #NowHiring +1 613 555 0100",
            "Data Analyst Association #NowHiring",
            "Jane Doe Data Analyst | We are hiring",
            "Senior Data Engineer #NowHiring",
            "Senior Data Engineer | We are hiring for Data Analyst Association",
            "Data Analyst #NowHiring Data Engineer",
            "Data Engineer #NowHiring Senior BI Analyst",
        )
        hits = {p: [dict(hit(p, n), title=t) for n, t in enumerate(headings)] for p in SITES}
        titles = {0: "Senior Data Analyst", 1: "Lead BI Analyst", 2: ROLE,
                  3: "Senior BI Analyst", 9: "Senior BI Analyst"}
        self.assertEqual(sources.find(ROLE, hits=hits)["openings"],
                         [dict(opening(p, n), title=t) for p in SITES for n, t in titles.items()])

    def test_compound_hiring_hashtags_and_unicode_phone_separators_hide_contacts(self):
        for title in ("Jane Doe #WeAreHiring Data Analyst +1 613\u2011555\u20110100",
                      "Jane Doe #WeAreHiring Data Analyst", "Jane Doe #NowHiring Data Analyst",
                      "Data Analyst +1 613\u2011555\u20110100", "Data Analyst 613\u00b7555\u00b70100"):
            with self.subTest(title=title):
                rows = [dict(hit("lever"), title=title)]
                self.assertEqual(sources.find(ROLE, hits={"lever": rows})["openings"], [opening("lever")])

    def test_non_postings_wrong_providers_and_spoofed_sites_do_not_qualify(self):
        paths = {
            "greenhouse": ["job-boards.greenhouse.io/sun", "job-boards.greenhouse.io/sun/jobs/search"],
            "ashby": ["jobs.ashbyhq.com/sun", "jobs.ashbyhq.com/sun/123"],
            "lever": ["jobs.lever.co/sun/", "jobs.lever.co/sun/abc"],
            "workable": ["other.workable.com/sun/j/ABC123", "apply.workable.com/sun/jobs/search",
                         "apply.workable.com/sun/j/ABC123/more", "apply.workable.com/sun/j/",
                         "apply.workable.com/sun/j/search"],
            "workday": ["myworkdayjobs.com/job/123", "sun.wd5.myworkdayjobs.com/External/jobs",
                        "sun.wd5.myworkdayjobs.com/External/job/search",
                        "sun.wd5.myworkdayjobs.com/External/job/Analyst_R123/apply"],
            "linkedin": ["linkedin.com/posts/hiring-activity-123", "linkedin.com/jobs/search/?currentJobId=123",
                         "linkedin.com/jobs/view/analyst", "linkedin.com/jobs/collections/?currentJobId=123",
                         "help.linkedin.com/jobs/view/123"],
        }
        hits = {}
        for p, urls in paths.items():
            wrong = hit("ashby" if p == "lever" else "lever")
            parts = urlsplit(URLS[p].format(0))
            spoof = parts._replace(netloc=parts.netloc + ".invalid").geturl()
            hits[p] = [{"title": ROLE, "url": "https://" + path} for path in urls] + [
                wrong, dict(hit(p), url=spoof), dict(hit(p), title=" \n "), hit(p, 1)]
        self.assertEqual(sources.find(ROLE, hits=hits)["openings"], [opening(p, 1) for p in SITES])
        self.https.assert_not_called()

    def test_malformed_supplied_data_fails_offline_without_echo(self):
        row = hit("lever")
        for hits in ([], False, {"private@example.invalid": []}, {"lever": None}, {"lever": {}},
                     {"lever": [row] * 11}, {"lever": [None]}, {"lever": [{"url": row["url"]}]},
                     {"lever": [{"title": ROLE}]}, {"lever": [dict(row, status="open")]},
                     {"lever": [dict(row, title="a" * 501)]}, {"lever": [dict(row, url="x" * 2049)]},
                     {"lever": [dict(row, snippet=["private"])]}, {"lever": [dict(row, published="x" * 65)]},
                     {"lever": [row] * 9 + [dict(row, snippet="x" * 4097)]}):
            with self.subTest(hits=hits), self.assertRaises(ValueError) as error:
                sources.find(ROLE, hits=hits)
            self.assertNotIn("private", str(error.exception))
        self.https.assert_not_called()
        self.wait.assert_not_called()

    def test_failures_continue_but_rate_limit_stops_and_preserves_results(self):
        detail = "pat@example.invalid https://example.invalid/?token=private"
        with patch.object(webindex, "lookup_provider", side_effect=[
            boards.BoardError(detail), [hit("ashby")], OSError(detail), [], webindex.RateLimited(detail),
        ]) as lookup:
            report = sources.find(ROLE)
        self.assertEqual(lookup.call_args_list, [call(ROLE, p) for p in list(SITES)[:5]])
        self.assertEqual(self.wait.call_args_list, [call(7)] * 4)
        self.assertEqual(report["openings"], [opening("ashby")])
        self.assertEqual(report["coverage"], {
            "greenhouse": {"status": "failed", "accepted": 0},
            "ashby": {"status": "ok", "accepted": 1},
            "lever": {"status": "failed", "accepted": 0},
            "workable": {"status": "ok", "accepted": 0},
            "workday": {"status": "rate_limited", "accepted": 0},
            "linkedin": {"status": "skipped", "accepted": 0},
        })
        self.assertEqual(report["errors"], [
            "Exa greenhouse search failed.", "Exa lever search failed.",
            "Exa rate limit during workday search. Stopped public index requests.",
        ])
