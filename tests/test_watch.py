"""End-to-end watch passes with fictional postings, local history and a fake clock."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from jobhawk import boards, cli, config, discovery, scout, webindex


BIO = "Data Analyst\nBuilt dashboards in SQL. Analyzed sales with Excel.\npat@example.test"
LINK = "https://job-boards.greenhouse.io/sun/jobs/42"
JOB = {"url": "https://ca.linkedin.com/jobs/view/example-123?trk=private",
       "title": "Example hiring Data Analyst | LinkedIn", "snippet": "SQL Excel", "published": ""}
POST = {"url": "https://linkedin.com/posts/studio_hiring-activity-456-xyz/",
        "title": "We are hiring a Data Analyst", "snippet": "Excel", "published": ""}
WEB = {"url": "https://careers.example.org/jobs/data-analyst-8123", "title": "Data Analyst",
       "snippet": "Build dashboards in SQL. Analyze sales with Excel and Tableau.", "published": ""}
QUERIES = [call("Data Analyst", kind) for kind in ("job", "post", "web")]


def remote(number, description="", location="Remote"):
    return (discovery.Source("himalayas", "sample", "Sample"),
            boards.Posting("Data Analyst", location, f"https://example.test/{number}", description))


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.root / "sample file.txt"
        self.resume.write_text(BIO, encoding="utf-8")
        self.alerts = self.root / "links.json"
        self.feed = self.enterContext(patch("jobhawk.discovery.read_himalayas", return_value=[]))
        self.board = self.enterContext(patch("jobhawk.boards.read", return_value=[]))
        self.form = self.enterContext(patch("jobhawk.review.check_form", side_effect=AssertionError))
        self.lookup = self.enterContext(patch("jobhawk.webindex.lookup", return_value=[]))
        self.spacing = self.enterContext(patch("jobhawk.scout.sleep"))
        self.wait = self.enterContext(patch("time.sleep", side_effect=KeyboardInterrupt))
        for name in ("socket.create_connection", "subprocess.Popen", "os.system", "os.getenv",
                     "jobhawk.config.load"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))

    def invoke(self, *args, **kwargs):
        with redirect_stdout(StringIO()) as out:
            status = cli.main(["watch", str(self.resume), *map(str, args)], **kwargs)
        return status, out.getvalue()

    def once(self, *args):
        code, output = self.invoke("--once", "--json", *args)
        self.assertEqual(len(output.splitlines()), 1)
        self.wait.assert_not_called()
        return code, json.loads(output)

    def test_combined_ranking_primary_role_and_history_before_limit(self):
        self.resume.write_text(BIO + "\nSoftware Engineer", encoding="utf-8")
        self.feed.return_value = [remote(1, "Build dashboards and analyze sales.")]
        other = dict(JOB, url="https://linkedin.com/jobs/view/789", snippet="SQL")
        self.lookup.side_effect = [[JOB, other], [POST], [WEB]] * 5
        with patch.object(scout, "find", wraps=scout.find) as find:
            code, report = self.once("--limit", 2)
            self.assertEqual(find.call_args.kwargs["limit"], 100)
        self.assertEqual((code, report["mode"], report["new_only"]), (0, "watch", True))
        self.assertEqual(datetime.fromisoformat(report["checked_at"]).utcoffset(), timedelta(0))
        self.assertEqual((report["boards_succeeded"], report["boards_total"]), (2, 2))
        self.assertEqual(report["coverage"], {"job": {"status": "ok", "accepted": 2},
                                              "post": {"status": "ok", "accepted": 1},
                                              "web": {"status": "ok", "accepted": 1}})
        self.assertNotIn("leads", report)
        self.assertEqual(self.lookup.call_args_list, QUERIES)
        self.assertEqual(self.spacing.call_args_list, [call(7), call(7)])
        self.assertEqual(self.feed.call_args_list, [call("Data Analyst"), call("Software Engineer")])
        web, feed = report["jobs"]
        self.assertEqual((web["rank"], web["provider"], web["kind"], web["url"]), (1, "web", "web", WEB["url"]))
        self.assertEqual((web["title"], web["score"]), ("Data Analyst", 2))
        self.assertEqual(web["skills"], {"matched": ["SQL", "Excel"], "not_seen": ["Tableau"]})
        self.assertEqual((web["decision"]["fit"], web["decision"]["priority"], web["decision"]["status"]),
                         ("strong", "verify_opening", "unverified"))
        self.assertNotIn("review_url", web)
        self.assertEqual((feed["rank"], feed["url"]), (2, "https://example.test/1"))
        lead, = self.once("--limit", 1)[1]["jobs"]
        self.assertEqual({k: v for k, v in lead.items() if k not in ("decision", "reasons")}, {
            "rank": 1, "kind": "job", "provider": "linkedin", "slug": "job", "location": "",
            "company": "Employer unverified", "title": "Data Analyst at Example", "published": None,
            "url": "https://www.linkedin.com/jobs/view/123/", "score": 2,
            "skills": {"matched": ["SQL", "Excel"], "not_seen": []},
        })
        self.assertTrue(lead["reasons"])
        self.assertEqual(lead["decision"]["status"], "unverified")
        remaining = [self.once("--limit", 1)[1]["jobs"] for _ in range(3)]
        self.assertEqual([[(j["rank"], j["kind"], j["url"]) for j in jobs] for jobs in remaining], [
            [(1, "job", "https://www.linkedin.com/jobs/view/789/")],
            [(1, "post", "https://www.linkedin.com/feed/update/urn:li:activity:456/")], []])
        history = (self.root / ".jobhawk/history.sqlite3").read_bytes()
        self.assertEqual(self.lookup.call_args_list, QUERIES * 5)
        self.form.assert_not_called()
        for secret in ("pat@", "private", "sample file.txt", WEB["snippet"]):
            self.assertNotIn(secret, str(report))
            self.assertNotIn(secret, str(lead))
            self.assertNotIn(secret.encode(), history)

    def test_web_alone_can_succeed_without_reading_a_listing(self):
        self.feed.side_effect = OSError("private")
        self.lookup.side_effect = [OSError("private"), OSError("private"), [WEB, WEB]]
        code, report = self.once()
        self.assertEqual(code, 0)
        self.assertEqual(self.lookup.call_args_list, QUERIES)
        self.assertEqual(self.spacing.call_args_list, [call(7), call(7)])
        self.assertEqual(report["coverage"], {"job": {"status": "failed", "accepted": 0},
                                              "post": {"status": "failed", "accepted": 0},
                                              "web": {"status": "ok", "accepted": 1}})
        self.assertEqual([job["url"] for job in report["jobs"]], [WEB["url"]])
        self.assertNotIn("private", str(report))
        self.board.assert_not_called()
        self.form.assert_not_called()

    def test_index_cannot_shadow_board_or_reintroduce_rejected_jobs(self):
        self.alerts.write_text(json.dumps([LINK, LINK + "1"]), encoding="utf-8")
        direct = boards.Posting("Data Analyst", "Remote", WEB["url"] + "?utm_source=board", "SQL", "42")
        custom = boards.Posting("Data Analyst", "Remote", "https://example.test/421", "Excel", "421")
        self.board.return_value = [direct, custom]
        by_url = {job.url: job for job in self.board.return_value}
        self.form.side_effect = lambda job: (by_url[job["url"]], None)
        self.lookup.side_effect = [[JOB], [POST], [
            WEB, dict(WEB, url=LINK + "1"), JOB, dict(POST, snippet="Applications closed.")]]
        code, report = self.once("--alerts", self.alerts)
        self.assertEqual(code, 0)
        self.assertEqual(report["coverage"]["post"], {"status": "ok", "accepted": 0})
        self.assertCountEqual([(job["provider"], job["url"], job["score"], job["decision"]["status"])
                               for job in report["jobs"]], [
            ("greenhouse", direct.url, 1, "open"), ("greenhouse", custom.url, 1, "open"),
            ("linkedin", "https://www.linkedin.com/jobs/view/123/", 2, "unverified")])
        self.assertEqual(report["form_checks"], {"attempted": 2, "failed": 2})

    def test_board_evidence_wins_when_both_queries_find_the_same_job(self):
        self.alerts.write_text(json.dumps([LINK]), encoding="utf-8")
        url = "https://www.linkedin.com/jobs/view/123/"
        posting = boards.Posting("Data Analyst", "Remote", url, "SQL", "42")
        self.board.return_value = [posting]
        self.form.side_effect = None
        self.form.return_value = posting, None
        self.lookup.side_effect = [[JOB], [], [JOB]]
        _, report = self.once("--alerts", self.alerts)
        self.assertEqual([(job["provider"], job["url"], job["decision"]["status"]) for job in report["jobs"]],
                         [("greenhouse", url, "open")])

    def test_linkedin_and_web_copies_combine_skills_and_duties_before_ranking(self):
        cases = [(title, reverse) for title in ("Data Analyst", "Data Engineer") for reverse in (False, True)]
        for number, (title, reverse) in enumerate(cases, 1):
            with self.subTest(title=title, reverse=reverse):
                url = f"https://www.linkedin.com/jobs/view/{number}/"
                first = dict(JOB, url=f"https://ca.linkedin.com/jobs/view/example-{number}?trk=private",
                             snippet="Build dashboards with SQL.")
                second = dict(JOB, url=url, title=title,
                              snippet="Analyze sales with Excel and Tableau. private@example.test")
                primary, web = (second, first) if reverse else (first, second)
                self.lookup.side_effect = [[primary], [], [web]]
                _, report = self.once()
                job, = report["jobs"]
                self.assertEqual((job["url"], job["score"], job["decision"]["fit"]), (url, 2, "strong"))
                self.assertCountEqual(job["skills"]["matched"], ["SQL", "Excel"])
                self.assertEqual(job["skills"]["not_seen"], ["Tableau"])
                linkedin = not reverse or title == "Data Analyst"
                self.assertEqual(job["provider"], "linkedin" if linkedin else "web")
                self.assertEqual(report["coverage"], {
                    "job": {"status": "ok", "accepted": int(linkedin)},
                    "post": {"status": "ok", "accepted": 0},
                    "web": {"status": "ok", "accepted": 1},
                })
                self.assertNotIn("private", str(report))
                self.assertNotIn("Analyze sales", str(report))
        self.assertEqual(self.lookup.call_args_list, QUERIES * len(cases))

    def test_linkedin_and_web_copies_keep_conflicts_out_of_history_in_either_order(self):
        self.resume.write_text(BIO + "\nRemote only", encoding="utf-8")
        eligible = []
        for title in ("Data Analyst", "Data Engineer"):
            for reverse in (False, True):
                with self.subTest(title=title, reverse=reverse):
                    url = f"https://www.linkedin.com/jobs/view/{len(eligible) + 1}/"
                    clean = dict(JOB, url=url, snippet="SQL. Cover letter optional.")
                    eligible.append(clean)
                    conflict = dict(clean, title=title, snippet="Must work on-site.")
                    primary, web = (conflict, clean) if reverse else (clean, conflict)
                    self.lookup.side_effect = [[primary], [], [web]]
                    self.assertEqual(self.once()[1]["jobs"], [])
        self.lookup.side_effect = [eligible, [], []]
        self.assertCountEqual([job["url"] for job in self.once()[1]["jobs"]], [row["url"] for row in eligible])
        self.form.assert_not_called()

    def test_same_linkedin_query_keeps_on_site_conflict_in_either_order(self):
        self.resume.write_text(BIO + "\nRemote only", encoding="utf-8")
        cases = [(title, reverse) for title in (JOB["title"], "Job details") for reverse in (False, True)]
        for number, (title, reverse) in enumerate(cases, 1):
            with self.subTest(title=title, reverse=reverse):
                url = f"https://www.linkedin.com/jobs/view/{number}/"
                optional = dict(JOB, url=url, snippet="Cover letter optional.")
                onsite = dict(JOB, url=url, title=title, snippet="Must work on-site. Excel.")
                self.lookup.side_effect = [[onsite, optional] if reverse else [optional, onsite], [], []]
                code, report = self.once()
                self.assertEqual(report["coverage"]["job"], {"status": "ok", "accepted": 1})
                self.assertEqual((code, report["jobs"]), (0, []))

    def test_same_linkedin_query_uses_details_only_for_a_matching_listing(self):
        for number, reverse in enumerate((False, True), 1):
            with self.subTest(reverse=reverse):
                url = f"https://www.linkedin.com/jobs/view/{number}/"
                listing = dict(JOB, url=url, snippet="SQL")
                details = dict(listing, title="Job details", snippet="Excel and Tableau. Private snippet.")
                other = dict(details, url="https://www.linkedin.com/jobs/view/99/")
                rows = [listing, details, other, other]
                self.lookup.side_effect = [rows[::-1] if reverse else rows, [], []]
                _, report = self.once()
                job, = report["jobs"]
                self.assertEqual((job["url"], job["title"], job["score"]), (url, "Data Analyst at Example", 2))
                self.assertCountEqual(job["skills"]["matched"], ["SQL", "Excel"])
                self.assertEqual(job["skills"]["not_seen"], ["Tableau"])
                self.assertEqual(report["coverage"]["job"], {"status": "ok", "accepted": 1})
                self.assertNotIn("Job details", str(report))
                self.assertNotIn("Private snippet", str(report))

    def test_duplicate_evidence_ignores_skills_in_query_tokens(self):
        for number, reverse in enumerate((False, True), 1):
            with self.subTest(reverse=reverse):
                listing = dict(JOB, url=f"https://www.linkedin.com/jobs/view/{number}/", snippet="SQL")
                details = dict(listing, title="Job details ?ref=Excel", snippet="?source=Tableau")
                self.lookup.side_effect = [[details, listing] if reverse else [listing, details], [], []]
                job, = self.once()[1]["jobs"]
                self.assertEqual(job["skills"], {"matched": ["SQL"], "not_seen": []})
                self.assertEqual((job["title"], job["score"]), ("Data Analyst at Example", 1))

    def test_duplicate_evidence_keeps_late_skills_and_on_site_conflicts(self):
        snippet = "word " * 639 + "Must work on-site. Excel."
        cases = [(reverse, remote) for reverse in (False, True) for remote in (False, True)]
        for number, (reverse, remote) in enumerate(cases, 1):
            with self.subTest(reverse=reverse, remote_only=remote):
                self.resume.write_text(BIO + ("\nRemote only" if remote else ""), encoding="utf-8")
                url = f"https://www.linkedin.com/jobs/view/8{number}/"
                listing = dict(JOB, url=url, snippet="SQL")
                details = dict(listing, title="Job details", snippet=snippet)
                rows = [details, listing] if reverse else [listing, details]
                other = dict(listing, url=f"https://www.linkedin.com/jobs/view/1{number}/")
                self.lookup.side_effect = [[other, *rows], [], []]
                jobs = self.once()[1]["jobs"]
                expected = [(other["url"], 1)] if remote else [(url, 2), (other["url"], 1)]
                self.assertEqual([(j["url"], j["score"]) for j in jobs], expected)
                if not remote:
                    self.assertCountEqual(jobs[0]["skills"]["matched"], ["SQL", "Excel"])
                    self.assertEqual(jobs[0]["decision"]["constraints"], "check")

    def test_late_hiring_freeze_excludes_both_index_copies(self):
        for number, reverse in enumerate((False, True), 1):
            with self.subTest(reverse=reverse):
                listing = dict(JOB, url=f"https://www.linkedin.com/jobs/view/{number}/")
                frozen = dict(listing, snippet="word " * 640 + "Hiring freeze. Excel.")
                primary, web = (frozen, listing) if reverse else (listing, frozen)
                self.lookup.side_effect = [[primary], [], [web]]
                code, report = self.once()
                self.assertEqual((code, report["jobs"]), (0, []))
                for kind in ("job", "web"):
                    self.assertEqual(report["coverage"][kind], {"status": "ok", "accepted": 0})

    def test_web_closed_weak_and_conflicting_leads_do_not_enter_history(self):
        self.resume.write_text(BIO + "\nRemote only", encoding="utf-8")
        rows = [dict(WEB, url=WEB["url"] + str(n)) for n in range(3)]
        rejected = [dict(row, snippet=snippet) for row, snippet in zip(rows, (
            "Applications closed.", "Sell cars. Repair trucks.", "Must work on-site."), strict=True)]
        self.lookup.side_effect = [[], [], [rows[0], *rejected], [], [], rows]
        self.assertEqual(self.once()[1]["jobs"], [])
        self.assertEqual([job["url"] for job in self.once()[1]["jobs"]], [row["url"] for row in rows])
        self.form.assert_not_called()

    def test_web_cannot_revive_closed_or_stale_linkedin_jobs(self):
        stale = dict(JOB, url="https://linkedin.com/jobs/view/789", published="2000-01-01")
        self.lookup.side_effect = [[dict(JOB, snippet="Applications closed.")], [], [JOB, stale, WEB]]
        _, report = self.once()
        self.assertEqual([job["url"] for job in report["jobs"]], [WEB["url"]])
        self.assertEqual(report["coverage"]["web"], {"status": "ok", "accepted": 1})

    def test_inline_pass_defaults_to_five_and_shares_discover_history(self):
        self.feed.return_value = [remote(i) for i in range(7)]
        self.lookup.side_effect = OSError("private")
        args = dict(config_path=self.root / "unused.toml", resume_text=BIO, alert_links=[LINK])
        report = {}
        self.assertEqual(cli.run("watch", report.update, **args), 0)
        self.assertEqual(report["errors"], ["Exa job search | Search unavailable",
                                            "Exa post search | Search unavailable",
                                            "Exa web search | Search unavailable"])
        self.board.assert_called_once_with(config.Board("greenhouse", "sun", "sun"))
        self.assertEqual([j["url"] for j in report["jobs"]], [f"https://example.test/{i}" for i in range(5)])
        self.feed.return_value.append(remote(7, "Applications closed."))
        result = {}
        self.assertEqual(cli.run("discover", result.update, **args, new=True), 0)
        self.assertEqual([j["url"] for j in result["jobs"]], [f"https://example.test/{i}" for i in (5, 6, 7)])
        self.assertNotIn("coverage", result)
        self.assertEqual(self.lookup.call_args_list, QUERIES)

    def test_skips_before_history_even_after_greenhouse_refresh(self):
        self.resume.write_text(BIO + "\nRemote only", encoding="utf-8")
        self.feed.return_value = [remote(1, "Applications closed."), remote(2, "Sell cars. Repair trucks."),
                                  remote(3, "Must work on-site.", "Office")]
        self.lookup.side_effect = [[dict(JOB, snippet="Sell cars. Repair trucks.")], [], [dict(WEB, url=LINK)]] * 2
        self.alerts.write_text(json.dumps([LINK, LINK + "1"]), encoding="utf-8")
        posting = boards.Posting("Data Analyst", "Remote", "https://example.test/42", "SQL", "42")
        second = boards.Posting("Data Analyst", "Remote", "https://example.test/421", "SQL", "421")
        self.board.return_value = [posting, second]
        closed = boards.Posting(posting.title, "Remote", posting.url, "Applications closed.", "42")
        letter = [{"label": "Cover letter", "required": True, "types": ["file"], "kind": "cover_letter"}]
        self.form.side_effect = [(closed, letter), (second, letter), (posting, None), (second, None)]
        code, first = self.once("--alerts", self.alerts)
        self.assertEqual((code, first["jobs"], first["form_checks"]), (0, [], {"attempted": 2, "failed": 0}))
        self.feed.return_value = [remote(i) for i in (1, 2, 3)]
        _, second_pass = self.once("--alerts", self.alerts)
        self.assertEqual(sorted(j["url"] for j in second_pass["jobs"]),
                         [f"https://example.test/{i}" for i in (1, 2, 3, 42, 421)])

    def test_all_unavailable_then_recovers_after_default_wait_and_flushes(self):
        self.feed.side_effect = [boards.BoardError("HTTP 429"), []]
        self.lookup.side_effect = [webindex.RateLimited("private"), OSError("private"), [POST], []]
        flushed = []
        output = StringIO()

        def flush():
            flushed.append(output.getvalue().splitlines()[-1])

        with redirect_stdout(output), patch.object(output, "flush", side_effect=flush):
            self.wait.side_effect = [None, KeyboardInterrupt]
            self.assertEqual(cli.main(["watch", str(self.resume), "--json"]), 0)
        self.assertEqual(self.wait.call_args_list, [call(86400), call(86400)])
        self.assertEqual(flushed, output.getvalue().splitlines())
        first, second = map(json.loads, flushed)
        self.assertEqual(first["coverage"], {"job": {"status": "rate_limited", "accepted": 0},
                                             "post": {"status": "skipped", "accepted": 0},
                                             "web": {"status": "skipped", "accepted": 0}})
        self.assertEqual(first["jobs"], [])
        self.assertIn("HTTP 429", str(first["errors"]))
        self.assertIn("Exa rate limit", str(first["errors"]))
        self.assertNotIn("private", str(flushed))
        self.assertEqual(second["jobs"][0]["kind"], "post")
        self.assertEqual(second["coverage"]["job"]["status"], "failed")
        self.assertEqual(self.lookup.call_args_list, [call("Data Analyst", "job"), *QUERIES])
        self.assertEqual(self.spacing.call_args_list, [call(7), call(7)])

    def test_source_success_and_text_distinguish_empty_from_unavailable(self):
        self.feed.side_effect = OSError("private")
        self.lookup.side_effect = [[], webindex.RateLimited(), OSError(), OSError(), OSError(), [JOB], [], []]
        status, empty = self.invoke("--once")
        self.assertEqual(status, 0)
        for term in ("JobHawk watch", "UTC", "0/1 boards", "Himalayas", "LinkedIn", "rate_limited", "No new"):
            self.assertIn(term, empty)
        status, failed = self.invoke("--once")
        self.assertEqual(status, 1)
        self.assertIn("unavailable", failed.lower())
        self.assertNotIn("No new", failed)
        status, found = self.invoke("--once")
        self.assertEqual(status, 0)
        self.assertIn("Data Analyst at Example | Employer unverified", found)
        for term in ("#1", "Verify opening", "Unverified", "Next |", "Exa", "/jobs/view/123/"):
            self.assertIn(term, found)
        self.wait.assert_not_called()

    def test_loop_rereads_inputs_stops_on_invalid_and_does_not_repeat(self):
        self.alerts.write_text("[]", encoding="utf-8")
        self.feed.return_value = [remote(1)]
        reports = []

        def pause(seconds):
            self.assertEqual(seconds, 168 * 3600)
            if len(reports) == 1:
                self.resume.write_text(BIO + "\nSoftware Engineer", encoding="utf-8")
                self.alerts.write_text(json.dumps([LINK]), encoding="utf-8")
            elif len(reports) == 2:
                self.alerts.write_text("invalid", encoding="utf-8")
            else:
                self.fail("unexpected retry")

        self.wait.side_effect = pause
        status, _ = self.invoke("--interval-hours", 168, "--alerts", self.alerts, on_report=reports.append)
        self.assertEqual(status, 2)
        first, second, invalid = reports
        self.assertEqual(first["jobs"][0]["url"], "https://example.test/1")
        self.assertEqual(second["jobs"], [])
        self.assertEqual(second["profile"]["titles"], ["Data Analyst", "Software Engineer"])
        self.board.assert_called_once_with(config.Board("greenhouse", "sun", "sun"))
        self.assertEqual(self.feed.call_args_list,
                         [call("Data Analyst"), call("Data Analyst"), call("Software Engineer")])
        self.assertIn("JSON", str(invalid["errors"]))
        self.assertEqual(self.lookup.call_args_list, QUERIES * 2)

    def test_invalid_options_and_inputs_never_search_or_wait(self):
        for flag, invalid in (("--limit", (0, -1, 101, "many")), ("--interval-hours", (0, -1, 169, "1.5"))):
            for value in invalid:
                with self.subTest(flag=flag, value=value), redirect_stderr(StringIO()), self.assertRaises(
                        SystemExit) as ex:
                    self.invoke(flag, value)
                self.assertEqual(ex.exception.code, 2)
        for hours in (1, 24):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as ex:
                self.invoke("--once", "--interval-hours", hours)
            self.assertEqual(ex.exception.code, 2)
        for value in (0, -1, 101, True, "1", None):
            self.assertEqual(cli.run("watch", dict().update, resume_path=self.resume, limit=value), 2)
        self.assertEqual(self.invoke("--alerts", self.alerts)[0], 2)
        self.resume.write_text("pat@example.test", encoding="utf-8")
        self.assertEqual(self.invoke()[0], 2)
        self.feed.assert_not_called()
        self.lookup.assert_not_called()
        self.board.assert_not_called()
        self.wait.assert_not_called()
        self.assertFalse((self.root / ".jobhawk").exists())

    def test_broken_output_stops_and_rolls_back(self):
        self.lookup.side_effect = [[JOB], [], [WEB]] * 2
        with patch("sys.stdout.write", side_effect=BrokenPipeError) as write, redirect_stderr(StringIO()):
            self.assertEqual(cli.main(["watch", str(self.resume)]), 1)
        write.assert_called_once()
        self.assertEqual([job["url"] for job in self.once()[1]["jobs"]],
                         [WEB["url"], "https://www.linkedin.com/jobs/view/123/"])

    def test_invalid_history_directory_stops_before_discovery(self):
        (self.root / ".jobhawk").write_text("occupied", encoding="utf-8")
        status, text = self.invoke()
        self.assertEqual(status, 2)
        self.assertIn("history", text)
        self.assertNotIn("No new", text)
        self.feed.assert_not_called()
        self.lookup.assert_not_called()
        self.wait.assert_not_called()

    def test_local_history_error_does_not_claim_no_new_matches(self):
        (self.root / ".jobhawk" / "history.sqlite3").mkdir(parents=True)
        status, text = self.invoke()
        self.assertEqual(status, 1)
        self.assertIn("history", text)
        self.assertNotIn("No new", text)
        self.wait.assert_not_called()

    def test_broken_output_during_outage_does_not_retry(self):
        self.feed.side_effect = OSError()
        self.lookup.side_effect = webindex.RateLimited()
        with patch("sys.stdout.write", side_effect=BrokenPipeError) as write, redirect_stderr(StringIO()):
            self.assertEqual(cli.main(["watch", str(self.resume), "--json"]), 1)
        write.assert_called_once()
        self.wait.assert_not_called()

    def test_ctrl_c_during_lookup_stops_cleanly(self):
        self.lookup.side_effect = KeyboardInterrupt
        self.assertEqual(self.invoke("--interval-hours", 1, "--limit", 100), (0, ""))
        self.wait.assert_not_called()

    def test_interrupted_once_exits_130_without_output_or_retry(self):
        self.lookup.side_effect = KeyboardInterrupt
        self.assertEqual(self.invoke("--once", "--json"), (130, ""))
        self.lookup.assert_called_once_with("Data Analyst", "job")
        self.wait.assert_not_called()
