"""Automatic discovery tests with fictional data and no live search."""

from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from jobbird import boards, cli, review, routes, webindex


BIO = "Data Analyst\nSQL | Excel\nPrivate Example\npat@example.test"
JOB = {"url": "https://ca.linkedin.com/jobs/view/example-123?trk=hidden",
       "title": "Example hiring Data Analyst in Ottawa | LinkedIn",
       "snippet": "SQL. Internal demo only.", "published": ""}
POST = {"url": "https://linkedin.com/posts/studio_hiring-activity-123-xyz/",
        "title": "We are hiring a Data Analyst",
        "snippet": "Excel and Power BI", "published": ""}


class ScoutTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.folder / "synthetic.txt"
        self.resume.write_text(BIO, encoding="utf-8")
        self.wait = self.enterContext(patch("jobbird.scout.sleep"))
        self.lookup = self.enterContext(patch.object(webindex, "lookup", return_value=[]))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected request")))

    def invoke(self, *args):
        with redirect_stdout(StringIO()) as output:
            status = cli.main(["linkedin", str(self.resume), *args])
        data = output.getvalue()
        return status, json.loads(data) if "--json" in args else data

    def test_only_resume_required_for_both_queries(self):
        self.lookup.side_effect = [[JOB], [POST]]
        status, report = self.invoke("--json")
        self.assertEqual(status, 0)
        self.assertEqual(self.lookup.call_args_list,
                         [call("Data Analyst", "job"), call("Data Analyst", "post")])
        self.wait.assert_called_once_with(7)
        self.assertEqual(report["source"], "exa")
        self.assertFalse(report["verified"])
        self.assertEqual([x["kind"] for x in report["leads"]], ["job", "post"])
        self.assertEqual(report["leads"][1]["skills"], {"matched": ["Excel"], "not_seen": ["Power BI"]})
        for private in ("Private Example", "pat@", "Internal demo", "hidden", "studio_"):
            self.assertNotIn(private, json.dumps(report))
        self.assertEqual(list(self.folder.iterdir()), [self.resume])

    def test_merge_and_rank_before_independent_limits(self):
        today = datetime.now(timezone.utc).date().isoformat()
        second = dict(JOB, url="https://linkedin.com/jobs/view/456", published=today)
        duplicate = dict(JOB, url="https://linkedin.com/jobs/view/123", snippet="SQL Excel")
        self.lookup.side_effect = [[second, JOB, duplicate], [POST, POST]]
        status, report = self.invoke("--limit", "1", "--json")
        self.assertEqual(status, 0)
        self.assertEqual(report["coverage"]["job"], {"status": "ok", "accepted": 2})
        self.assertEqual(report["coverage"]["post"], {"status": "ok", "accepted": 1})
        job, post = report["leads"]
        self.assertTrue(job["url"].endswith("/123/"))
        self.assertEqual(job["matches"], 2)
        self.assertTrue(post["url"].endswith("activity:123/"))
        self.assertEqual(post["matches"], 1)
        self.assertEqual(review.linkedin(BIO, index_hits=[JOB, second])["leads"][0]["published"], today)

    def test_supplied_duplicate_evidence_reaches_the_snippet_limit(self):
        details = dict(JOB, title="Job details ?ref=Tableau",
                       snippet="word " * 995 + "Must work on-site. Excel.")
        self.assertEqual(len(details["snippet"]), 5000)
        for rows in ([JOB, details], [details, JOB]):
            with self.subTest(first=rows[0]["title"]):
                lead, = review.linkedin(BIO + "\nRemote only", index_hits=rows)["leads"]
                self.assertCountEqual(lead["skills"]["matched"], ["SQL", "Excel"])
                self.assertEqual(lead["skills"]["not_seen"], [])
                self.assertEqual(lead["decision"]["constraints"], "conflict")
        self.lookup.assert_not_called()

    def test_supplied_closure_check_extends_beyond_the_single_lead_excerpt(self):
        prefix = "SQL. " + "word " * 990
        lead, = review.linkedin(BIO, index_hits=[dict(JOB, snippet=prefix + "Excel.")])["leads"]
        self.assertEqual(lead["skills"]["matched"], ["SQL"])
        frozen = dict(JOB, snippet=prefix + "Hiring freeze. Excel.")
        self.assertEqual(review.linkedin(BIO, index_hits=[frozen])["leads"], [])

    def test_extended_closure_requires_listing_evidence_in_either_order(self):
        for tail, closed in (("?status=closed", False), ("We handle closed accounts.", False),
                             ("We renew expired contracts.", False), ("The office is closed.", False),
                             ("Applications closed today.", True), ("This job has expired.", True),
                             ("Job details. Closed.", True), ("?status=closed Hiring freeze.", True)):
            details = dict(JOB, title="Job details", snippet="word " * 640 + tail)
            for rows in ([JOB, details], [details, JOB]):
                with self.subTest(tail=tail, first=rows[0]["title"]):
                    leads = review.linkedin(BIO, index_hits=rows)["leads"]
                    self.assertEqual([lead["url"] for lead in leads],
                                     [] if closed else ["https://www.linkedin.com/jobs/view/123/"])

    def test_truncated_duplicate_requirements_in_either_order(self):
        copies = [dict(JOB, snippet=f"{n:04d} " + "word " * 999) for n in range(20)]
        for requirement, bio, expected in (("Degree required.", BIO, "check"),
                                            ("Must work on-site.", BIO + "\nRemote only", "conflict")):
            detail = dict(JOB, snippet=requirement)
            for rows in ([*copies, detail], [detail, *copies]):
                with self.subTest(requirement=requirement, first=rows[0] is detail):
                    with patch.object(routes, "recommend", wraps=routes.recommend) as route:
                        lead, = review.linkedin(bio, index_hits=rows)["leads"]
                    route.assert_called_once()
                    self.assertEqual(len(route.call_args.args[0]), 100000)
                    self.assertEqual(lead["decision"]["constraints"], expected)
                    if expected == "check":
                        self.assertEqual(lead["decision"]["constraint_reason"],
                                         "Check requirements beyond the text limit.")

    def test_closed_or_stale_duplicate_excludes_its_id_in_either_order(self):
        for hit in (JOB, POST):
            for evidence in ({"snippet": "Applications are closed"}, {"published": "2000-01-01"}):
                duplicate = dict(hit, **evidence)
                other = POST if hit is JOB else JOB
                for items in ([duplicate, hit, other], [other, hit, duplicate]):
                    with self.subTest(kind=hit["url"], evidence=evidence):
                        rows = review.linkedin(BIO, index_hits=items)["leads"]
                        self.assertEqual(len(rows), 1)
                        self.assertEqual(rows[0]["kind"], "post" if hit is JOB else "job")

    def test_closure_or_stale_evidence_in_other_response_also_excludes_the_id(self):
        for evidence in ({"snippet": "Applications closed"}, {"published": "2000-01-01"}):
            for job_hits, post_hits in (
                ([JOB], [POST, dict(JOB, url="https://linkedin.com/jobs/view/123", **evidence)]),
                ([JOB, dict(POST, url="https://www.linkedin.com/feed/update/urn:li:activity:123/", **evidence)],
                 [POST]),
            ):
                self.lookup.side_effect = [job_hits, post_hits]
                live = review.linkedin(BIO)
                supplied = review.linkedin(BIO, index_hits=job_hits + post_hits)
                self.assertEqual(len(live["leads"]), 1)
                self.assertEqual(live["leads"], supplied["leads"])
                self.assertEqual(live["coverage"], supplied["coverage"])

    def test_absent_employer_when_index_title_contains_control_codes(self):
        rows = webindex._records(["Title: Example Works\x1b[31m hiring Data Analyst in Ottawa | LinkedIn\n"
                                  "URL: https://www.linkedin.com/jobs/view/3/\nHighlights: SQL"])
        self.lookup.side_effect = [rows, []]
        report = review.linkedin(BIO)
        self.assertEqual(report["leads"][0]["headline"], "Data Analyst")
        self.assertNotIn(r"\u001b", json.dumps(report))

    def test_invalid_python_limit_rejected_before_search(self):
        for limit in (0, -1, 101, True, "5", 1.5, None):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                review.linkedin(BIO, limit=limit)
        self.lookup.assert_not_called()
        self.wait.assert_not_called()

    def test_partial_success_is_visible(self):
        self.lookup.side_effect = [[JOB], webindex.RateLimited("private")]
        status, text = self.invoke()
        self.assertEqual(status, 0)
        for detail in ("Jobs | ok", "Hiring posts | rate_limited", "Unverified", "/jobs/view/123/"):
            self.assertIn(detail, text)
        self.assertNotIn("private", text)
        self.lookup.side_effect = [boards.BoardError("Unavailable"), [POST]]
        status, report = self.invoke("--json")
        self.assertEqual(status, 0)
        self.assertEqual(report["coverage"]["job"]["status"], "failed")
        self.assertEqual(report["leads"][0]["kind"], "post")
        self.assertTrue(report["errors"])

    def test_throttle_stops_other_requests(self):
        self.lookup.side_effect = webindex.RateLimited("details")
        status, report = self.invoke("--json")
        self.assertEqual(status, 1)
        self.lookup.assert_called_once()
        self.wait.assert_not_called()
        self.assertEqual(report["coverage"]["job"]["status"], "rate_limited")
        self.assertEqual(report["coverage"]["post"]["status"], "skipped")
        self.assertNotIn("details", str(report))

    def test_distinguishes_unavailable_from_empty(self):
        status, text = self.invoke()
        self.assertEqual(status, 0)
        self.assertEqual(text.count("No qualifying results"), 2)
        self.lookup.side_effect = OSError("private")
        status, report = self.invoke("--json")
        self.assertEqual(status, 1)
        self.assertEqual(len(report["errors"]), 2)
        self.assertNotIn("private", str(report))

    def test_explicit_modes_do_not_search(self):
        status, report = self.invoke("--offline", "--json")
        self.assertEqual(status, 0)
        self.assertEqual(report["source"], "offline")
        self.assertTrue(report["searches"])
        self.assertEqual(review.linkedin(BIO, [])["source"], "offline")
        self.assertEqual(review.linkedin(BIO, index_hits=[])["leads"], [])
        report = review.linkedin(BIO, index_hits=[POST, JOB, dict(JOB, url="https://example.org")])
        self.assertEqual(report["source"], "assistant_index")
        self.assertEqual(len(report["leads"]), 2)
        self.lookup.assert_not_called()
        self.wait.assert_not_called()

    def test_invalid_modes_stop_before_network(self):
        for args in ({"index_hits": [POST] * 31}, {"index_hits": [dict(POST, private="data")]},
                     {"index_hits": [{"title": "data"}]}, {"index_hits": [], "saved": []},
                     {"index_hits": [], "offline": True}, {"index_hits": [dict(JOB, snippet="a" * 5001)]}):
            with self.assertRaises(ValueError):
                review.linkedin(BIO, **args)
        self.resume.write_text("pat@example.test", encoding="utf-8")
        self.assertEqual(self.invoke("--json")[0], 2)
        self.lookup.assert_not_called()
        self.wait.assert_not_called()
