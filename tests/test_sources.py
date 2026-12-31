"""Fictional indexed openings. Only the mocked public search transport may run."""

from contextlib import chdir
from importlib.util import find_spec
import json
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch
from urllib.parse import urlsplit

from jobbird import boards, fit, hunt, shortlist, sources, webindex


ROLE = "Data Analyst"
SITES = {
    "greenhouse": "job-boards.greenhouse.io",
    "ashby": "jobs.ashbyhq.com",
    "lever": "jobs.lever.co",
    "workable": "apply.workable.com",
    "workday": "myworkdayjobs.com",
    "linkedin": "linkedin.com/jobs/view",
}
SOURCES = ("web", *SITES)
URLS = {
    "web": "https://sun.example.invalid/careers/role-{}",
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
    if provider == "web":
        company = "sun.example.invalid"
    return {"url": URLS[provider].format(n), "title": ROLE, "company": company,
            "description": "", "status": "unverified"}


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected request")))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.wait = self.enterContext(patch("jobbird.sources.sleep"))

    def test_fixed_exa_queries_and_no_result_fetches(self):
        self.assertEqual(sources.PROVIDERS, SOURCES)
        self.assertEqual(webindex.PROVIDER_SITES, SITES)
        connection = self.https.return_value
        replies = []
        for provider in SOURCES:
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
            "openings": [dict(opening(p), description="SQL") for p in SOURCES],
            "coverage": {p: {"status": "ok", "accepted": 1} for p in SOURCES}, "errors": [],
        })
        self.assertEqual(self.https.call_args_list, [call("mcp.exa.ai", timeout=8)] * 7)
        self.assertEqual(self.wait.call_args_list, [call(7)] * 6)
        for request, provider in zip(connection.request.call_args_list, SOURCES, strict=True):
            self.assertEqual(request.args, ("POST", "/mcp?tools=web_search_exa"))
            params = json.loads(request.kwargs["body"])["params"]
            self.assertEqual(params["name"], "web_search_exa")
            prefix = "" if provider == "web" else f"site:{SITES[provider]} "
            self.assertEqual(params["arguments"]["query"], f'{prefix}"{ROLE}" job opening')
            self.assertEqual(params["arguments"]["numResults"], 10)
            self.assertNotIn("private", str(request))

    def test_only_exact_roles_and_providers_before_any_request(self):
        class Forged(str):
            def __format__(self, spec):
                return "private"

        for role in (None, [], "data analyst", ROLE + "\nprivate", Forged(ROLE)):
            with self.subTest(role=role), self.assertRaises(boards.BoardError):
                webindex.lookup_provider(role, "lever")
            with self.assertRaises(ValueError):
                sources.web_openings([], role)
            for hits in (None, {}):
                with self.assertRaises(ValueError):
                    sources.find(role, hits=hits)
        for provider in (None, [], "Lever", "job", "post", "web", "lever site:example.invalid", Forged("lever")):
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
                                  "coverage": {"web": {"status": "skipped", "accepted": 0},
                                               **{p: {"status": "ok", "accepted": 8} for p in SITES}},
                                  "errors": []})
        ranked = shortlist.rank("Data Analyst\nSQL", report["openings"])
        self.assertCountEqual([(job["url"], job["decision"]["status"]) for job in ranked],
                              [(row["url"], "unverified") for row in expected])
        self.https.assert_not_called()
        self.wait.assert_not_called()

    def test_full_search_distributes_the_rank_budget_after_deduplication(self):
        hits = {p: [hit(p, n) for n in range(10)] for p in reversed(SOURCES)}
        report = sources.find(ROLE, hits=hits)
        counts = {p: 8 if p == "web" else 7 for p in SOURCES}
        expected = [opening(p, n) for p, count in counts.items() for n in range(count)]
        self.assertEqual(report, {"openings": expected, "errors": [],
                                  "coverage": {p: {"status": "ok", "accepted": n} for p, n in counts.items()}})
        ranked = shortlist.rank(ROLE, report["openings"])
        self.assertCountEqual([(job["url"], job["decision"]["status"]) for job in ranked],
                              [(row["url"], "unverified") for row in expected])
        self.https.assert_not_called()
        self.wait.assert_not_called()

    def test_web_openings_accept_independent_domains_and_preserve_numeric_job_ids(self):
        rows = [
            {"url": "https://Sun.example.invalid/careers/one?token=private#hidden",
             "title": "Data Analyst pat@example.invalid ?ref=private", "published": "2026-01-01",
             "snippet": "SQL <b>Excel</b> https://example.invalid/secret me@example.invalid access_token=private"},
            {"url": "https://board.invalid/listing?jobId=42&ref=private", "title": "Senior BI Analyst"},
            {"url": "https://board.invalid/listing?jobId=43#hidden", "title": ROLE},
            {"url": "https://institute.example/financial-office/abc", "title": "Reporting Analyst"},
            {"url": "https://local.example/jobs?requisition_id=007&source=private", "title": ROLE},
            {"url": "https://independent.invalid/abc", "title": "Data Analyst +1 (613) 555-0100"},
            {"url": "https://town.invalid/record/123", "title": "Vacancy 123",
             "snippet": "We are hiring a Data Analyst."},
            {"url": "https://city.invalid/careers/one", "title": "Analytics Specialist"},
        ]
        expected = [
            dict(opening("web"), url="https://sun.example.invalid/careers/one", description="SQL Excel"),
            dict(opening("web"), url="https://board.invalid/listing?jobId=42", company="board.invalid",
                 title="Senior BI Analyst"),
            dict(opening("web"), url="https://board.invalid/listing?jobId=43", company="board.invalid"),
            dict(opening("web"), url=rows[3]["url"], company="institute.example", title="Reporting Analyst"),
            dict(opening("web"), url="https://local.example/jobs?requisition_id=007", company="local.example"),
            dict(opening("web"), url=rows[5]["url"], company="independent.invalid"),
            dict(opening("web"), url=rows[6]["url"], company="town.invalid", title="Vacancy 123",
                 description=rows[6]["snippet"]),
            dict(opening("web"), url=rows[7]["url"], company="city.invalid", title="Analytics Specialist"),
        ]
        self.assertEqual(sources.web_openings(rows, ROLE), expected)
        report = sources.find(ROLE, hits={"web": rows})
        self.assertEqual(report["openings"], expected)
        self.assertEqual(report["coverage"]["web"], {"status": "ok", "accepted": len(expected)})
        self.assertCountEqual([(job["url"], job["company"]) for job in shortlist.rank(ROLE, expected)],
                              [(row["url"], row["company"]) for row in expected])
        self.https.assert_not_called()
        self.wait.assert_not_called()

    def test_web_rejects_unsafe_links_searches_lists_advice_and_unrelated_pages(self):
        for url in ("http://sun.invalid/careers/one", "https://sun.internal/jobs/1",
                    "https://me@sun.invalid/jobs/2", "https://sun.invalid/%2e%2e/jobs/3",
                    "https://sun.invalid/jobs/1?job_id=private", "https://sun.invalid/jobs/1?jobId=1&jobId=2"):
            with self.subTest(url=url):
                self.assertEqual(sources.web_openings([dict(title=ROLE, url=url)], ROLE), [])
        for path, title in (
            ("/", ROLE), ("/careers/", ROLE), ("/openings", ROLE), ("/jobs?keywords=analyst", ROLE),
            ("/jobs/search/data-analyst", ROLE), ("/search?jobid=1", ROLE), ("/jobs/list", ROLE),
            ("/current-openings", ROLE), ("/data-analyst-jobs", ROLE), ("/find?q=analyst", ROLE),
            ("/jobs/view?keywords=analyst", ROLE), ("/jobs/searchjobs", ROLE),
            ("/jobs/all", ROLE), ("/jobs/all/data-analyst", ROLE), ("/jobs/all-jobs", ROLE),
            ("/all-jobs/ottawa", ROLE), ("/jobs/all-positions/ottawa", ROLE),
            ("/jobs/one", "Data Analyst Jobs"), ("/jobs/one", "Data Analyst Jobs | Example Jobs"),
            ("/jobs/one", "Data Analyst | All Jobs"), ("/jobs/one", "Data Analyst | Jobs in Ottawa"),
            ("/jobs/one", "Data Analyst | Salary Guide"), ("/search/analyst", "Data Analyst | Example Jobs"),
            ("/vacancies/all", ROLE), ("/blog/data-analyst", ROLE), ("/career-advice/data-analyst", ROLE),
            ("/jobs/role", "Data Analyst jobs in Ottawa"), ("/jobs/role", "Data Analyst interview tips"),
            ("/help/data-analyst", "Data Analyst salary guide"), ("/jobs/1", "Data Analyst resume examples"),
            ("/about", "Our team"), ("/program/one", "History of accounting"),
            ("/careers/role", "How to become a Data Analyst"), ("/abc", "Data Analyst search results"),
        ):
            with self.subTest(path=path, title=title):
                row = dict(title=title, url="https://sun.invalid" + path)
                self.assertEqual(sources.web_openings([row], ROLE), [])
        self.https.assert_not_called()

    def test_individual_web_listing_can_have_all_in_its_slug_or_jobs_in_the_site_name(self):
        base = "https://sun.example.invalid/jobs/"
        rows = [
            {"url": base + "data-analyst-all-genders-123", "title": ROLE},
            {"url": base + "456", "title": "Data Analyst | Example Jobs"},
            {"url": base + "all-levels-789", "title": "Senior Data Analyst - Example Jobs"},
        ]
        self.assertEqual(sources.web_openings(rows, ROLE), [dict(opening("web"), **row) for row in rows])
        self.https.assert_not_called()

    def test_duplicates_merge_sanitized_evidence_in_either_order_even_past_the_source_cap(self):
        summary = dict(hit("lever"), snippet="SQL no sponsorship ?ref=private")
        detail = {"url": URLS["lever"].format(0) + "/apply?token=private", "title": ROLE,
                  "snippet": "Must work on-site. <b>Excel</b> pat@example.invalid https://example.invalid/private"}
        others = [hit("lever", n) for n in range(1, 9)]
        for first, last in ((summary, detail), (detail, summary)):
            with self.subTest(first=first):
                report = sources.find(ROLE, hits={"web": [first], "lever": [*others, last, last]})
                row, *rest = report["openings"]
                self.assertEqual(rest, [opening("lever", n) for n in range(1, 9)])
                self.assertEqual(report["coverage"]["web"], {"status": "ok", "accepted": 1})
                self.assertEqual(report["coverage"]["lever"], {"status": "ok", "accepted": 8})
                self.assertEqual(row, dict(opening("lever"), description=row["description"]))
                self.assertIn("SQL no sponsorship", row["description"])
                self.assertIn("Must work on-site. Excel", row["description"])
                self.assertEqual(row["description"].count("Excel"), 1)
                self.assertNotIn("private", str(row))
                self.assertNotIn("@", str(row))
                job, = shortlist.rank("Data Analyst\nSQL and Excel\nRemote only", [row])
                self.assertCountEqual(job["skills"]["matched"], ["SQL", "Excel"])
                self.assertEqual(job["decision"]["constraints"], "conflict")
                local, = shortlist.rank(ROLE, [row])
                self.assertEqual(local["decision"]["constraint_reason"], "Check work authorization, work location.")
        self.https.assert_not_called()

    def test_duplicates_keep_an_explicit_requirement_when_another_hit_says_remote(self):
        summary = dict(hit("lever"), title="Data Analyst - Remote",
                       snippet="Optional remote work. SQL. CPA required. Salary capped at $35. No sponsorship.")
        detail = dict(hit("lever"), title="Data Analyst - On-site only", snippet="Excel.")
        local = "Data Analyst\nSQL and Excel"
        remote = local + "\nRemote only"
        for first, last in ((summary, detail), (detail, summary)):
            with self.subTest(first=first):
                hits = {"web": [first], "lever": [last]}
                plain, = sources.find(ROLE, hits=hits)["openings"]
                self.assertNotIn("constraints", plain)
                self.assertEqual(plain["title"], first["title"])
                self.assertEqual(plain["description"], ". ".join([first["snippet"], last["title"], last["snippet"]]))
                rows = sources.web_openings([first, last, first], ROLE, person=fit.profile(remote))
                parts = [text for row in (first, last) for text in (row["title"], row["snippet"])
                         if text != detail["title"]]
                self.assertEqual(rows, [dict(opening("lever"), title=detail["title"], description=". ".join(parts),
                                             constraints="conflict")])
                ranked, = shortlist.rank(remote, rows)
                job, = hunt.report(remote, hits=hits)["jobs"]
                self.assertEqual(job["title"], detail["title"])
                self.assertCountEqual(job["skills"]["matched"], ["Excel", "SQL"])
                self.assertEqual(job["decision"]["constraints"], "conflict")
                self.assertEqual(ranked["decision"]["constraints"], "conflict")
                self.assertEqual(job["application"]["mode"], "stop")
                other, = hunt.report(local, hits=hits)["jobs"]
                self.assertEqual(other["title"], first["title"])
                self.assertEqual(other["decision"]["constraints"], "check")
                self.assertEqual(other["decision"]["constraint_reason"],
                                 "Check work authorization, work location, required credentials, pay terms.")
                self.assertEqual(other["application"]["mode"], "verify")
        self.https.assert_not_called()

    def test_titleless_evidence_only_enriches_an_independently_accepted_listing(self):
        missing = dict(hit("lever"), title="", snippet="SQL. Must work on-site. pat@example.invalid")
        self.assertEqual(sources.web_openings([missing], ROLE), [])
        for first, last in ((missing, hit("lever")), (hit("lever"), missing)):
            with self.subTest(first=first):
                rows = sources.find(ROLE, hits={"web": [first], "lever": [last]})["openings"]
                self.assertEqual(rows, [dict(opening("lever"), description="SQL. Must work on-site.")])
                job, = shortlist.rank("Data Analyst\nSQL\nRemote only", rows)
                self.assertEqual(job["skills"]["matched"], ["SQL"])
                self.assertEqual(job["decision"]["constraints"], "conflict")
        self.https.assert_not_called()

    def test_linkedin_duplicates_keep_requirements_and_skills_without_disclosing_rejected_headings(self):
        bio = "Data Analyst\nSQL and Excel\nRemote only"
        job = dict(title=ROLE, url=URLS["linkedin"].format(1), snippet="SQL.", published="")
        restricted = dict(job, title="Data Analyst - On-site only", snippet="Excel.")
        rejected = dict(job, title="Example hiring Data Analyst (Contract) in Ottawa | LinkedIn",
                        snippet="Must work on-site. Excel.")
        for provider in ("web", "linkedin"):
            self.assertEqual(hunt.report(bio, hits={provider: [rejected]})["jobs"], [])
        for alternate in (restricted, rejected):
            for first, last in ((job, alternate), (alternate, job)):
                with self.subTest(first=first, last=last):
                    hits = {"web": [first], "linkedin": [last]}
                    result, = hunt.report(bio, hits=hits)["jobs"]
                    self.assertEqual((result["url"], result["title"]), (job["url"], ROLE))
                    self.assertEqual(result["decision"]["constraints"], "conflict")
                    self.assertEqual(result["application"]["mode"], "stop")
                    self.assertCountEqual(result["skills"]["matched"], ["SQL", "Excel"])
                    row, = sources.find(ROLE, hits=hits, person=fit.profile(bio))["openings"]
                    self.assertEqual(row["description"], ". ".join([first["snippet"], last["snippet"]]))
                    self.assertNotIn(alternate["title"], str(row))
                    self.assertNotIn(alternate["title"], str(result))
        self.https.assert_not_called()

    def test_linkedin_title_only_skills_and_checks_survive_without_disclosing_the_heading(self):
        bio = "Data Analyst\nSQL and Excel"
        job = dict(hit("linkedin"), snippet="SQL")
        normalized = dict(job, title="Data Analyst - Excel - CPA required")
        rejected = dict(job, title="Jane Doe hiring Data Analyst (Contract) - Excel - CPA required "
                                   "Python@example.invalid ?ref=Java | LinkedIn")
        for provider in ("web", "linkedin"):
            self.assertEqual(hunt.report(bio, hits={provider: [rejected]})["jobs"], [])
        for alternate in (normalized, rejected):
            for first, last in ((job, alternate), (alternate, job)):
                with self.subTest(first=first, last=last):
                    hits = {"web": [first], "linkedin": [last]}
                    result, = hunt.report(bio, hits=hits)["jobs"]
                    self.assertEqual(result["title"], ROLE)
                    self.assertEqual(result["decision"]["constraints"], "check")
                    self.assertEqual(result["decision"]["constraint_reason"], "Check required credentials.")
                    self.assertCountEqual(result["skills"]["matched"], ["SQL", "Excel"])
                    self.assertEqual(result["skills"]["not_seen"], ["CPA"])
                    row, = sources.find(ROLE, hits=hits, person=fit.profile(bio))["openings"]
                    self.assertEqual(row["constraints"], "check")
                    self.assertCountEqual(row["description"].split(". "), ["SQL", "Excel", "CPA"])
                    for private in ("Jane Doe", "Contract", "example.invalid", "ref=Java", alternate["title"]):
                        self.assertNotIn(private, str((row, result)))
        self.https.assert_not_called()

    def test_hidden_title_check_preserves_specific_reasons_and_conflicts(self):
        checks = "Check work authorization, required credentials."
        conflict = "Remote-only work conflicts with the required on-site schedule."
        for title, snippet, expected, reason, skills in (
            ("Data Analyst - Degree required", "No sponsorship.", "check", checks, []),
            ("Data Analyst - Excel - CPA required", "No sponsorship.", "check", checks, ["Excel"]),
            ("Jane Doe hiring Data Analyst (Contract) - Degree required", "No sponsorship.", "check", checks, []),
            ("Data Analyst - Excel - CPA required", "Must work on-site.", "conflict", conflict, ["Excel"]),
        ):
            hidden = dict(hit("linkedin"), title=title)
            bio = "Data Analyst\nExcel" + ("\nRemote only" if expected == "conflict" else "")
            other = dict(hit("linkedin"), snippet=snippet)
            for first, last in ((hidden, other), (other, hidden)):
                with self.subTest(first=first, last=last):
                    hits = {"web": [first], "linkedin": [last]}
                    result, = hunt.report(bio, hits=hits)["jobs"]
                    self.assertEqual(result["decision"]["constraints"], expected)
                    self.assertEqual(result["decision"]["constraint_reason"], reason)
                    self.assertEqual(result["skills"]["matched"], skills)
                    row, = sources.find(ROLE, hits=hits, person=fit.profile(bio))["openings"]
                    self.assertNotEqual(row.get("constraints"), "check")
                    self.assertEqual(result["title"], ROLE)
                    for private in ("Jane Doe", "Contract", title):
                        self.assertNotIn(private, str((row, result)))
        self.https.assert_not_called()

    @unittest.skipUnless(find_spec("crawlee"), "Optional Crawlee")  # check-tests: allow crawl installed in full suite
    def test_verified_board_replaces_hidden_index_checks(self):
        url = URLS["lever"].format(0)
        hidden = dict(hit("lever"), title="Jane Doe hiring Data Analyst (Contract) - Degree required")
        hits = {"web": [hidden], "lever": [dict(hit("lever"), snippet="No sponsorship.")]}
        indexed, = hunt.report(ROLE, hits=hits)["jobs"]
        self.assertEqual(indexed["decision"]["constraint_reason"], "Check work authorization, required credentials.")
        posting = boards.Posting(ROLE, "Remote", url, "Salary capped at $35.", url.rsplit("/", 1)[1])
        with tempfile.TemporaryDirectory() as folder, chdir(folder), patch.object(boards, "read", return_value=[posting]):
            verified, = hunt.report(ROLE, hits=hits, crawl=True)["jobs"]
        self.assertEqual(verified["decision"]["status"], "open")
        self.assertEqual(verified["decision"]["constraint_reason"], "Check pay terms.")
        self.https.assert_not_called()

    def test_linkedin_requirement_survives_identical_display_titles_and_snippets(self):
        bio = "Data Analyst\nRemote only"
        job = dict(hit("linkedin"), snippet="SQL")
        restricted = dict(job, title="Data Analyst - On-site only")
        for rows in ([restricted], [job, restricted], [restricted, job]):
            with self.subTest(rows=rows):
                job_row, = hunt.report(bio, hits={"linkedin": rows})["jobs"]
                self.assertEqual((job_row["title"], job_row["decision"]["constraints"]), (ROLE, "conflict"))
                local, = hunt.report(ROLE, hits={"linkedin": rows})["jobs"]
                self.assertNotEqual(local["decision"]["constraints"], "conflict")
        self.https.assert_not_called()

    def test_merge_uses_safe_headings_and_does_not_create_a_conflict_from_fragments(self):
        first = dict(hit("linkedin"), snippet="Must work")
        other = dict(hit("linkedin"), title="Jane Doe | Senior Data Analyst", snippet="on-site. <b>Excel</b>")
        rows = sources.find(ROLE, hits={"web": [first], "linkedin": [other]})["openings"]
        self.assertNotIn("Jane Doe", str(rows))
        job, = shortlist.rank("Data Analyst\nExcel\nRemote only", rows)
        self.assertEqual(job["title"], ROLE)
        self.assertEqual(job["skills"]["matched"], ["Excel"])
        self.assertEqual(job["decision"]["constraints"], "check")
        self.https.assert_not_called()

    def test_evidence_beyond_web_cap_joins_a_later_targeted_result(self):
        others = [hit("web", n) for n in range(8)]
        hits = {"web": [*others, dict(hit("ashby"), snippet="Excel. Must work on-site.")],
                "ashby": [dict(hit("ashby"), snippet="SQL")]}
        report = sources.find(ROLE, hits=hits)
        self.assertEqual(report["openings"][:8], [opening("web", n) for n in range(8)])
        self.assertEqual(report["coverage"]["web"], {"status": "ok", "accepted": 8})
        self.assertEqual(report["coverage"]["ashby"], {"status": "ok", "accepted": 1})
        job, = shortlist.rank("Data Analyst\nSQL and Excel\nRemote only", report["openings"][8:])
        self.assertCountEqual(job["skills"]["matched"], ["SQL", "Excel"])
        self.assertEqual(job["decision"]["constraints"], "conflict")
        self.https.assert_not_called()

    def test_web_handles_query_id_duplicates_and_tracks_closure_after_the_cap(self):
        url = "https://college.example/jobs?job_id=45"
        duplicate = {"url": url + "&token=private", "title": "Data Analyst", "snippet": "SQL"}
        rows = [duplicate, *(hit("web", n) for n in range(8)), dict(duplicate, url=url, snippet="Job closed.")]
        self.assertEqual(sources.web_openings(rows, ROLE), [
            dict(opening("web"), url=url, company="college.example", description="SQL. Job closed.", status="closed"),
            *(opening("web", n) for n in range(7)),
        ])
        self.https.assert_not_called()

    def test_web_checks_the_original_ats_route_and_preserves_safe_headlines(self):
        rows = [
            dict(hit("linkedin"), title="Jane Doe | Senior Data Analyst"),
            dict(hit("lever"), url=URLS["lever"].format(0) + "/apply?ref=private"),
            dict(hit("greenhouse"), url="https://boards.greenhouse.io/embed/job_app?for=Sun_1&token=400"),
            {"title": ROLE, "url": "https://linkedin.com/jobs/search/?currentJobId=401"},
            {"title": ROLE, "url": "https://other.workable.com/sun/j/ABC123"},
            {"title": ROLE, "url": "https://sun.myworkdayjobs.com/External/job/search"},
            {"title": ROLE, "url": "https://jobs.ashbyhq.com/sun/123"},
            {"title": ROLE, "url": "https://jobs.lever.co/sun/abc"},
            {"title": ROLE, "url": "https://job-boards.greenhouse.io/sun/jobs/search"},
            {"title": ROLE, "url": "https://careers.example.icims.com/jobs/123/analyst/job"},
        ]
        self.assertEqual(sources.web_openings(rows, ROLE), [
            dict(opening("linkedin"), company="www.linkedin.com", title="Senior Data Analyst"),
            opening("lever"), opening("greenhouse"),
            dict(opening("web"), url=rows[-1]["url"], company="careers.example.icims.com"),
        ])
        self.https.assert_not_called()

    def test_cross_query_closure_wins_even_without_a_heading_or_beyond_the_source_cap(self):
        closed = {"title": "", "url": URLS["lever"].format(0) + "/apply", "snippet": "Position filled."}
        expected = dict(opening("lever"), status="closed", description=closed["snippet"])
        for web, lever in (([closed], [hit("lever")]), ([hit("lever")], [closed]),
                           ([hit("lever")], [hit("lever"), closed])):
            with self.subTest(web=web, lever=lever):
                report = sources.find(ROLE, hits={"lever": lever, "web": web})
                self.assertEqual(report["openings"], [expected])
                self.assertEqual(report["coverage"]["web"]["accepted"], int(web != [closed]))
                self.assertEqual(report["coverage"]["lever"]["accepted"], int(web == [closed]))
        hits = {"web": [hit("lever")],
                "lever": [hit("lever"), *(hit("lever", n) for n in range(1, 9)), closed]}
        report = sources.find(ROLE, hits=hits)
        self.assertEqual(report["openings"], [expected, *(opening("lever", n) for n in range(1, 9))])
        self.assertEqual(report["coverage"]["lever"], {"status": "ok", "accepted": 8})
        self.https.assert_not_called()

    def test_web_helper_caps_results_trims_labels_and_rejects_malformed_rows_offline(self):
        host = "sub." * 34 + "sun.invalid"
        rows = [dict(hit("web", n), url=f"https://{host}/careers/{n}") for n in range(10)]
        accepted = sources.web_openings(rows, ROLE)
        label = "sub." * 27 + "sun.invalid"
        self.assertEqual(accepted, [dict(opening("web"), company=label, url=row["url"]) for row in rows[:8]])
        self.assertCountEqual([job["url"] for job in shortlist.rank(ROLE, accepted)], [r["url"] for r in rows[:8]])
        for malformed in (None, {}, [None], rows * 2, [{"url": "private"}], [dict(rows[0], status="open")],
                          [dict(rows[0], snippet="x" * 4097)], [dict(rows[0], published=False)]):
            with self.subTest(rows=malformed):
                with self.assertRaises(ValueError) as error:
                    sources.web_openings(malformed, ROLE)
                self.assertNotIn("private", str(error.exception))
                with self.assertRaises(ValueError):
                    sources.find(ROLE, hits={"web": malformed})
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
        skipped = {p: {"status": "skipped", "accepted": 0} for p in SOURCES}
        self.assertEqual(sources.find(ROLE, hits={}), {"coverage": skipped, "openings": [], "errors": []})
        self.assertEqual(sources.find(ROLE, hits=hits), {
            "coverage": skipped | {p: {"status": "ok", "accepted": int(bool(rows))} for p, rows in hits.items()},
            "openings": [opening("ashby"), opening("workable"), dict(opening("linkedin"), description="SQL Excel")],
            "errors": [],
        })
        self.https.assert_not_called()
        self.wait.assert_not_called()

    def test_duplicate_closure_wins_in_either_order_before_the_cap(self):
        for provider in ("web", "lever", "linkedin"):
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
        web = self.enterContext(patch.object(webindex, "lookup", return_value=[hit("web")]))
        with patch.object(webindex, "lookup_provider", side_effect=[
            boards.BoardError(detail), [hit("ashby")], OSError(detail), [], webindex.RateLimited(detail),
        ]) as lookup:
            report = sources.find(ROLE)
        web.assert_called_once_with(ROLE, "web")
        self.assertEqual(lookup.call_args_list, [call(ROLE, p) for p in list(SITES)[:5]])
        self.assertEqual(self.wait.call_args_list, [call(7)] * 5)
        self.assertEqual(report["openings"], [opening("web"), opening("ashby")])
        self.assertEqual(report["coverage"], {
            "web": {"status": "ok", "accepted": 1},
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

    def test_web_failure_continues_but_web_rate_limit_skips_all_targeted_queries(self):
        with patch.object(webindex, "lookup", side_effect=webindex.RateLimited("private")), \
                patch.object(webindex, "lookup_provider") as lookup:
            report = sources.find(ROLE)
        self.assertEqual(report, {
            "openings": [], "errors": ["Exa rate limit during web search. Stopped public index requests."],
            "coverage": {"web": {"status": "rate_limited", "accepted": 0},
                         **{p: {"status": "skipped", "accepted": 0} for p in SITES}},
        })
        lookup.assert_not_called()
        self.wait.assert_not_called()
        with patch.object(webindex, "lookup", side_effect=boards.BoardError("private")), \
                patch.object(webindex, "lookup_provider", side_effect=lambda role, p: [hit(p)]) as lookup:
            report = sources.find(ROLE)
        self.assertEqual(report, {
            "openings": [opening(p) for p in SITES], "errors": ["Exa web search failed."],
            "coverage": {"web": {"status": "failed", "accepted": 0},
                         **{p: {"status": "ok", "accepted": 1} for p in SITES}},
        })
        self.assertEqual(lookup.call_args_list, [call(ROLE, p) for p in SITES])
        self.assertEqual(self.wait.call_args_list, [call(7)] * 6)
        self.https.assert_not_called()
