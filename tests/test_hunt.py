"""Local, synthetic searches. No application pages or external service calls."""

from contextlib import chdir
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import boards, cli, hunt

ID = "abcdef01-0000-1234-abcd-123456789012"
ATS = {
    "greenhouse": "https://job-boards.greenhouse.io/sample/jobs/123",
    "ashby": f"https://jobs.ashbyhq.com/sample/{ID}",
    "lever": f"https://jobs.lever.co/sample/{ID}",
    "workable": "https://apply.workable.com/sample/j/07C888087D/",
    "workday": "https://sample.wd1.myworkdayjobs.com/en-US/Careers/job/Example/Analyst_R123",
    "linkedin": "https://www.linkedin.com/jobs/view/123/",
}
HITS = {name: [dict(url=url, title="Data Analyst", snippet="SQL reporting", published="")]
        for name, url in ATS.items()}
RESUME = "Alex Example\nalex@example.test\nData Analyst\nBuilt dashboards with SQL."


class ScoutTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "test.txt"
        self.path.write_text(RESUME, encoding="utf-8")
        self.index = self.folder / "hits.json"
        self.index.write_text(json.dumps(HITS), encoding="utf-8")
        self.report = {}
        self.read = self.enterContext(patch.object(boards, "read", side_effect=AssertionError))
        self.enterContext(patch("jobhawk.sources.sleep"))
        self.feed = self.enterContext(patch("jobhawk.boards._fetch_json", side_effect=AssertionError))
        self.index_search = self.enterContext(patch("jobhawk.webindex.lookup_provider", side_effect=AssertionError))
        self.web_search = self.enterContext(patch("jobhawk.webindex.lookup", side_effect=AssertionError))

    def invoke(self, *extra):
        return cli.main(["scout", str(self.path), "--index", str(self.index), *extra], on_report=self.report.update)

    def test_six_routes_and_no_network_or_history_from_index(self):
        self.assertEqual(self.invoke(), 0, self.report)
        jobs = {item["provider"]: item for item in self.report["jobs"]}
        self.assertEqual(jobs.keys(), ATS.keys())
        self.assertEqual(self.report["role"], "Data Analyst")
        for name, record in jobs.items():
            self.assertEqual(record["decision"]["status"], "unverified")
            self.assertTrue(record["application"]["instructions"])
            self.assertEqual(record["application"]["mode"], "verify")
        self.assertIn("LinkedIn", jobs["linkedin"]["application"]["instructions"])
        self.assertNotIn("alex@", json.dumps(self.report))
        self.assertIn("unverified", cli._render(self.report).lower())
        self.assertEqual(set(self.folder.iterdir()), {self.path, self.index})
        self.read.assert_not_called()
        self.index_search.assert_not_called()
        self.web_search.assert_not_called()

    def test_web_index_ranks_unknown_employers_and_deduplicates_known_boards_offline(self):
        url = "https://institute.example/careers/role?job_id=42"
        rows = [
            {"url": url + "&token=private", "title": "Data Analyst", "snippet": "SQL"},
            {"url": ATS["lever"] + "/apply", "title": "Data Analyst"},
            {"url": ATS["linkedin"], "title": "Data Analyst"},
        ]
        hits = {"web": rows, "lever": [dict(HITS["lever"][0], snippet="Job is closed.")],
                "linkedin": HITS["linkedin"]}
        self.index.write_text(json.dumps(hits), encoding="utf-8")
        self.assertEqual(self.invoke(), 0, self.report)
        jobs = self.report["jobs"]
        self.assertCountEqual([(j["url"], j["provider"], j["decision"]["status"], j["application"]["mode"])
                               for j in jobs], [
            (url, "unknown", "unverified", "verify"),
            (ATS["linkedin"], "linkedin", "unverified", "verify"),
            (ATS["lever"], "lever", "closed", "stop"),
        ])
        self.assertEqual(next(j["company"] for j in jobs if j["url"] == url), "institute.example")
        self.assertNotIn("private", json.dumps(self.report))
        self.assertEqual(set(self.folder.iterdir()), {self.path, self.index})
        self.read.assert_not_called()
        self.feed.assert_not_called()
        self.index_search.assert_not_called()
        self.web_search.assert_not_called()

    def test_web_listings_only_queue_supported_boards_and_skip_closed_duplicates(self):
        from jobhawk import sources

        web = [rows[0] for rows in HITS.values()] + [
            {"url": "https://another.example/careers/one", "title": "Data Analyst"},
            {"url": "https://jobs.example.icims.com/jobs/321/analyst/job", "title": "Data Analyst"},
        ]
        hits = {"web": web, "lever": [dict(HITS["lever"][0], snippet="Position filled.")]}
        targets = hunt._targets(sources.find("Data Analyst", hits=hits)["openings"])
        self.assertEqual({url: (p, slug, list(wanted)) for url, (p, slug, wanted) in targets.items()}, {
            "https://boards-api.greenhouse.io/v1/boards/sample/jobs?content=true":
                ("greenhouse", "sample", [ATS["greenhouse"]]),
            "https://api.ashbyhq.com/posting-api/job-board/sample":
                ("ashby", "sample", [ATS["ashby"]]),
            "https://apply.workable.com/api/v1/widget/accounts/sample?details=true":
                ("workable", "sample", [ATS["workable"]]),
        })
        self.read.assert_not_called()
        self.feed.assert_not_called()

    def test_platform_specific_review_for_all_six(self):
        from jobhawk import review

        for provider, url in ATS.items():
            with self.subTest(provider=provider):
                result = review.inspect_job(url, resume_text=RESUME, job_text="SQL and Excel", prepare=True)
                self.assertEqual(result["application"]["mode"], "verify")
                self.assertIn(result["application"]["instructions"], cli._render(result))
                self.assertEqual(result["link"]["provider"], provider)
        self.read.assert_not_called()
        self.index_search.assert_not_called()

    def test_closed_index_leads_cannot_be_reopened_by_verification(self):
        row = dict(title="Analyst", url=ATS["lever"], status="closed")
        self.assertEqual(hunt._targets([row]), {})

    def test_workable_preparation_uses_the_public_job_and_canonical_link(self):
        from jobhawk import review

        self.feed.side_effect = None
        self.feed.return_value = {"jobs": [{"title": "Data Analyst", "shortcode": "07C888087D",
            "description": "<p>SQL and Excel. Cover letter required.</p>", "url": "https://apply.workable.com/j/07C888087D"}]}
        url = ATS["workable"]
        report = review.inspect_job(url + "?source=private", resume_text=RESUME, prepare=True)
        self.assertEqual(report["source"], "public_board")
        self.assertEqual(report["skills"]["matched"], ["SQL"])
        self.assertEqual(report["preparation"]["letter"]["requirement"], "required")
        self.assertEqual(report["preparation"]["application_page"], url)
        self.assertEqual(report["application"]["mode"], "assisted")
        self.assertNotIn("private", json.dumps(report))
        self.feed.return_value = {"jobs": []}
        self.assertEqual(review.inspect_job(url)["source"], "link_only")
        self.feed.reset_mock()
        for bad in ("https://apply.workable.com/j/07C888087D/", url.replace("sample", "sample/body"),
                    url.replace("apply.", "other."), url + "apply/"):
            self.assertEqual(review.inspect_job(bad)["source"], "link_only")
        self.feed.assert_not_called()

    def test_workable_separate_requirements_change_decision_and_letter(self):
        from jobhawk import review

        url = ATS["workable"]
        job = dict(title="Data Analyst", shortcode="07C888087D", url=url, description="SQL",
                   requirements="<p>Degree required. Cover letter required.</p>")
        self.feed.side_effect = None
        self.feed.return_value = {"jobs": [job]}
        result = review.inspect_job(url, resume_text=RESUME, prepare=True)
        self.assertEqual(result["decision"]["constraints"], "check")
        self.assertEqual(result["preparation"]["letter"]["requirement"], "required")
        job["requirements"] = "x" * 100001
        self.assertEqual(review.inspect_job(url)["source"], "link_only")

    def test_workable_benefits_are_included_in_preparation_evidence(self):
        from jobhawk import review, workable

        url = ATS["workable"]
        self.feed.side_effect = None
        self.feed.return_value = {"jobs": [dict(title="Analyst", shortcode="07C888087D", url=url,
            description="Reporting.", benefits="<p>Training with SQL and Excel.</p>")]}
        row = workable.matches("sample", {url: {}})[url]
        self.assertEqual(row["description"], "Reporting. Training with SQL and Excel.")
        result = review.inspect_job(url, resume_text=RESUME, prepare=True)
        self.assertEqual(result["preparation"]["mentions"], {"SQL": [4]})
        self.assertEqual(result["preparation"]["gaps"], ["Excel"])

    def test_unverified_conflict_stops_for_the_actual_constraint(self):
        result = hunt.report(RESUME + "\nRemote only", hits={"workday": [
            dict(HITS["workday"][0], snippet="Must work on-site.")]})
        job, = result["jobs"]
        self.assertEqual(job["decision"]["status"], "unverified")
        self.assertEqual(job["application"]["mode"], "stop")
        self.assertIn("conflict", job["application"]["instructions"])
        self.assertNotIn("Verify the opening", job["application"]["instructions"])
        self.assertEqual(job["decision"]["next_step"], job["application"]["instructions"])
        self.assertNotIn("Next | Verify the opening", cli._render(result))
        self.assertEqual(job["decision"]["priority"], "skip")
        mixed = hunt.report(RESUME + "\nRemote only", hits={"workday": [
            dict(HITS["workday"][0], snippet="Must work on-site.")], "linkedin": HITS["linkedin"]}, limit=1)
        self.assertEqual([(r["provider"], r["rank"]) for r in mixed["jobs"]], [("linkedin", 1)])

    def test_stopped_postings_break_priority_ties_by_fit_before_limiting(self):
        hits = {
            "workday": [dict(HITS["workday"][0], title="Data Engineer", snippet="Must work on-site.")],
            "linkedin": [dict(HITS["linkedin"][0], snippet="Job is closed. SQL reporting.")],
        }
        text = RESUME + "\nRemote only"
        jobs = hunt.report(text, hits=hits)["jobs"]
        self.assertEqual([(j["rank"], j["decision"]["priority"], j["decision"]["fit"]) for j in jobs],
                         [(1, "skip", "moderate"), (2, "skip", "weak")])
        self.assertEqual(hunt.report(text, hits=hits, limit=1)["jobs"], jobs[:1])

    def test_workable_merges_distinct_locations_only_for_one_consistent_posting(self):
        from jobhawk import workable

        url = ATS["workable"]
        job = dict(title="Analyst", shortcode="07C888087D", url=url, description="SQL", city="Testville")
        other = dict(job, city="Test City")
        self.feed.side_effect = None
        self.feed.return_value = {"jobs": [job, other, dict(job, city="Town")]}
        self.assertEqual(workable.matches("sample", {url: {}}), {
            url: dict(title="Analyst", company="sample", description="SQL",
                      location="Testville / Test City / Town")})
        for conflict in (dict(other, title="Different"), dict(other, description="Other"),
                         dict(other, city="x" * 500), dict(other, city="")):
            self.feed.return_value = {"jobs": [job, conflict, other]}
            self.assertEqual(workable.matches("sample", {url: {}}), {})

    def test_workable_checks_short_code_and_host_and_rejects_duplicates(self):
        from jobhawk import workable

        url = ATS["workable"]
        job = {"title": "Data Analyst", "shortcode": "07C888087D", "url": "https://apply.workable.com/j/07C888087D"}
        self.feed.side_effect = None
        for rows in ([dict(job, shortcode="BAD")], [dict(job, url="https://example.org/j/07C888087D")],
                     [dict(job, url="https://apply.workable.com/other/j/07C888087D/")], [job, job]):
            self.feed.return_value = {"jobs": rows}
            self.assertEqual(workable.matches("sample", {url: {}}), {})
        for slug in ("..", "a/b", "x?key=1", "", "a" * 101):
            with self.assertRaises(ValueError):
                workable.endpoint(slug)

    def test_malformed_index_and_bad_limit_never_go_online(self):
        for data in ("null", "[]", "bad value", '{"secret":[]}', "x" * 524289):
            self.index.write_text(data, encoding="utf-8")
            self.assertEqual(self.invoke(), 2)
        with self.assertRaises(ValueError):
            hunt.report(RESUME, limit=0)
        self.index_search.assert_not_called()
        self.read.assert_not_called()

    def test_live_uses_only_inferred_role(self):
        self.index_search.side_effect = lambda title, key: HITS[key]
        self.web_search.side_effect = None
        self.web_search.return_value = [dict(title="Data Analyst", url="https://example.invalid/careers/one")]
        self.assertEqual(cli.main(["scout", str(self.path), "--limit", "2"], on_report=self.report.update), 0)
        self.assertEqual(len(self.report["jobs"]), 2)
        self.web_search.assert_called_once_with("Data Analyst", "web")
        self.assertEqual(self.report["coverage"]["web"], {"status": "ok", "accepted": 1})
        self.assertEqual({call.args for call in self.index_search.call_args_list},
                         {("Data Analyst", name) for name in ATS})

    def test_missing_optional_extra_stops_before_search(self):
        with patch("jobhawk.hunt.find_spec", return_value=None):
            self.assertEqual(cli.main(["scout", str(self.path), "--crawlee"], on_report=self.report.update), 2)
        self.index_search.assert_not_called()
        self.assertIn("crawl", self.report["errors"][0])

    @unittest.skipUnless(find_spec("crawlee"), "Optional Crawlee")  # check-tests: allow crawl installed in full suite
    def test_verified_board_replaces_only_the_matched_index_conflict(self):
        ids = (ID, ID[:-1] + "3")
        urls = [f"https://jobs.lever.co/sample/{number}" for number in ids]
        hits = {
            "web": [dict(title="Data Analyst", url=url, snippet="Optional remote work. CPA required.") for url in urls],
            "lever": [dict(title="Data Analyst", url=url, snippet="On-site only.") for url in urls],
        }
        self.read.side_effect = lambda board: [boards.Posting("Senior Data Analyst", "Remote", urls[0], "SQL", ID)]
        with chdir(self.folder):
            report = hunt.report(RESUME + "\nRemote only", hits=hits, crawl=True)
        self.assertEqual(report["boards"], {"checked": 1, "verified": 1, "failed": 0})
        self.assertEqual({job["url"]: (job["title"], job["decision"]["status"], job["decision"]["constraints"])
                          for job in report["jobs"]}, {
            urls[0]: ("Senior Data Analyst", "open", "clear"),
            urls[1]: ("Data Analyst", "unverified", "conflict"),
        })
        self.read.assert_called_once()
        self.web_search.assert_not_called()
        self.index_search.assert_not_called()

    @unittest.skipUnless(find_spec("crawlee"), "Optional Crawlee")  # check-tests: allow crawl installed in full suite
    def test_crawl_only_fixed_boards_matches_exact_ids_and_degrades_per_source(self):
        def read(board):
            if board.provider == "ashby":
                raise boards.BoardError("private example")
            if board.provider == "greenhouse":
                return [boards.Posting("Other", "", ATS["greenhouse"] + "4", "", "1234")]
            return [boards.Posting("Senior Data Analyst", "Remote", ATS["lever"], "SQL", ID)]
        self.feed.side_effect = None
        self.feed.return_value = {"name": "Fictional", "jobs": [
            {"title": "Reporting Analyst", "shortcode": "07C888087D",
             "url": "https://apply.workable.com/j/07C888087D", "description": "<p>SQL</p>",
             "city": "Testville", "country": "Example", "telecommuting": False}]}
        self.read.side_effect = read
        with chdir(self.folder):
            for _ in range(2):
                self.read.reset_mock()
                self.feed.reset_mock()
                self.assertEqual(self.invoke("--crawlee"), 0, self.report)
                self.assertEqual({(c.args[0].provider, c.args[0].slug) for c in self.read.call_args_list},
                                 {(p, "sample") for p in ("lever", "ashby", "greenhouse")})
                self.assertEqual(self.read.call_count, 3)
                jobs = {row["provider"]: row for row in self.report["jobs"]}
                self.assertEqual(jobs["lever"]["title"], "Senior Data Analyst")
                self.assertEqual(jobs["lever"]["decision"]["status"], "open")
                self.feed.assert_called_once_with("apply.workable.com", "/api/v1/widget/accounts/sample?details=true")
                self.assertEqual(jobs["workable"]["decision"]["status"], "open")
                self.assertEqual(jobs["workable"]["title"], "Reporting Analyst")
                self.assertEqual(jobs["workable"]["company"], "Fictional")
                self.assertEqual(jobs["workable"]["application"]["mode"], "assisted")
                self.assertTrue(all(jobs[key]["decision"]["status"] == "unverified"
                                    for key in ATS if key not in ("lever", "workable")))
                self.assertEqual(self.report["boards"], {"checked": 4, "failed": 1, "verified": 2})
                self.assertNotIn("private example", json.dumps(self.report))
                self.assertEqual(set(self.folder.iterdir()), {self.path, self.index})
        self.index_search.assert_not_called()

    @unittest.skipUnless(find_spec("crawlee"), "Optional Crawlee")  # check-tests: allow crawl installed in full suite
    def test_crawl_caps_boards_deduplicates_and_checks_destination(self):
        links = [dict(url=f"https://job-boards.greenhouse.io/board{n}/jobs/{i}", title="Data Analyst")
                 for i, n in enumerate([1, 1, 2, 3, 4, 5, 6, 7], 1)]
        self.read.side_effect = lambda b: [boards.Posting("Data Analyst", "", ATS["greenhouse"], "SQL", "1")]
        result = hunt.report(RESUME, hits={"greenhouse": links}, crawl=True)
        calls = [c.args[0].slug for c in self.read.call_args_list]
        self.assertEqual(sorted(calls), [f"board{i}" for i in range(1, 7)])
        self.assertEqual(result["boards"]["verified"], 0)
        self.assertTrue(all(j["decision"]["status"] == "unverified" for j in result["jobs"]))
