"""The same arbitrary public employer should work through each entry point."""

import asyncio
from contextlib import redirect_stdout
import importlib.util
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import cli


TEXT = "Data Analyst\nBuilt SQL dashboards for the finance department. Excel."
JOB = "https://museum.example/careers/data-analyst"
HIT = {"url": JOB + "?utm_source=private", "title": "Data Analyst", "snippet": "SQL and Excel dashboards."}


class OpenSearchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.root / "resume.txt"
        self.resume.write_text(TEXT, encoding="utf-8")
        self.index = self.root / "index.json"
        self.index.write_text(json.dumps({"web": [HIT]}), encoding="utf-8")
        self.args = ["scout", str(self.resume), "--index", str(self.index)]
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS request")))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("Unexpected HTTP request")))

    def test_callback_never_reads_salary_preferences_or_receives_local_estimates(self):
        results = []
        with patch("jobhawk.pay.load", side_effect=AssertionError("Private preferences")):
            self.assertEqual(cli.main([*self.args, "--salary-profile", "salary.json"], on_report=results.append), 2)
            self.assertEqual(results, [])
            self.assertEqual(cli.main(self.args, on_report=results.append), 0)
        self.assertNotIn("salary", results[0]["jobs"][0])

    def test_review_and_ranking_keep_the_same_job_number_without_tracking(self):
        from jobhawk import review, shortlist

        expected = "https://museum.example/careers?jobId=17"
        link = expected + "&ref=private#section"
        result = review.inspect_job(link)
        ranked, = shortlist.rank(TEXT, [{"url": link, "title": HIT["title"], "company": "Museum"}])
        self.assertEqual(result["link"]["url"], expected)
        self.assertEqual(result["link"]["url"], ranked["url"])
        self.assertEqual(result["source"], "link_only")
        self.assertEqual(result["decision"]["status"], "unverified")

    def test_distinct_job_keys_survive_scout_review_and_ranking_without_cross_closure(self):
        from jobhawk import hunt, review

        page = "https://jobs.example/viewjob?jk="
        rows = [dict(HIT, url=page + "abc123&ref=private", snippet="Job closed."),
                dict(HIT, url=page + "def456&utm_medium=private#section")]
        for hits in (rows, rows[::-1]):
            report = hunt.report(TEXT, hits={"web": hits})
            statuses = {job["url"]: job["decision"]["status"] for job in report["jobs"]}
            self.assertEqual(statuses, {page + "abc123": "closed", page + "def456": "unverified"})
            self.assertNotIn("private", str(report))
        self.assertEqual(review.inspect_job(rows[1]["url"])["link"]["url"], page + "def456")

    def test_language_and_tracking_parameters_preserve_the_job_and_its_closure(self):
        from jobhawk import hunt, review

        for query in ("lang=en", "locale=en_CA", "gh_src=private", "language=fr&source=private",
                      "lever-source=private&lever-origin=private", "utm_campaign=private&hl=en"):
            with self.subTest(query=query):
                link = JOB + "?" + query
                self.assertEqual(review.inspect_job(link)["link"]["url"], JOB)
                closed = dict(HIT, url=link, snippet="Job closed.")
                for hits in ([HIT, closed], [closed, HIT]):
                    job, = hunt.report(TEXT, hits={"web": hits})["jobs"]
                    self.assertEqual((job["url"], job["decision"]["status"]), (JOB, "closed"))
                    self.assertNotIn("private", str(job))

    def test_unusable_query_links_cannot_supply_closure_evidence(self):
        from jobhawk import sources

        for suffix in ("/viewjob?jk=private", "/viewjob?jk=abcdef&jk=abcdef",
                       "/viewjob?jk=abcdef&job_id=42", "/viewjob?jk=abc123%26token%3Dprivate",
                       "/viewjob?jk=" + "a" * 64, "/job?jk=abcdef", "/posting?refcode=abc",
                       "/opportunity?id=abc&ref=private", "/viewjob?ref=private"):
            with self.subTest(suffix=suffix):
                row = dict(HIT, url="https://jobs.example" + suffix)
                self.assertEqual(sources.web_openings([row], "Data Analyst"), [])

    def test_remote_only_watch_keeps_requirements_from_both_web_copies(self):
        self.resume.write_text(TEXT + "\nRemote only", encoding="utf-8")
        optional = dict(HIT, snippet="SQL and Excel. Cover letter optional.")
        onsite = dict(HIT, url=JOB, snippet="Must work on-site.")
        for rows in ([optional, onsite], [onsite, optional], [optional]):
            report = {}
            with patch("jobhawk.scout.sleep"), patch("jobhawk.discovery.read_himalayas", return_value=[]), \
                    patch("jobhawk.webindex.lookup", side_effect=lambda role, kind: rows if kind == "web" else []):
                self.assertEqual(cli.main(["watch", str(self.resume), "--once"], on_report=report.update), 0)
            self.assertEqual([job["url"] for job in report["jobs"]], [] if len(rows) > 1 else [JOB])

    def test_saved_web_listing_and_watch_show_coverage_in_plain_text(self):
        def run(args):
            with redirect_stdout(StringIO()) as stream:
                self.assertEqual(cli.main(args), 0)
            output = stream.getvalue()
            self.assertIn(JOB, output)
            self.assertIn("Open web", output)
            self.assertNotIn("private", output)
            return output

        self.assertIn("Application | verify", run(self.args))
        self.assertFalse((self.root / ".jobhawk").exists())
        with patch("jobhawk.scout.sleep"), patch("jobhawk.discovery.read_himalayas", return_value=[]), \
                patch("jobhawk.webindex.lookup", side_effect=lambda role, kind: [HIT] if kind == "web" else []):
            run(["watch", str(self.resume), "--once"])

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "Install the mcp extra to test the server")  # check-tests: allow required in CI
    async def test_scout_cli_mcp_and_rank_agree_on_an_independent_employer(self):
        from jobhawk.mcp import make_server

        server = make_server(self.root / "absent.toml", self.resume)
        async with asyncio.timeout(10):
            result = await server.call_tool("scout_jobs", {"index_hits": {"web": [HIT]}})
            self.assertFalse(result.is_error)
            report = {}
            self.assertEqual(cli.main(self.args, on_report=report.update), 0)
            self.assertEqual(result.structured_content, report)
            self.assertEqual(report["coverage"]["web"], {"status": "ok", "accepted": 1})
            job, = report["jobs"]
            self.assertEqual((job["url"], job["application"]["mode"]), (JOB, "verify"))
            self.assertEqual(job["decision"]["status"], "unverified")
            ranked = await server.call_tool("rank_jobs", {"openings": [{
                "url": JOB, "title": HIT["title"], "company": job["company"], "description": HIT["snippet"],
            }]})
            self.assertFalse(ranked.is_error)
            self.assertEqual(ranked.structured_content["jobs"][0]["decision"], job["decision"])
        self.assertFalse((self.root / ".jobhawk").exists())
