"""End-to-end watch passes with fictional postings, local history and a fake clock."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from jobbird import boards, cli, config, discovery, scout, webindex


BIO = "Data Analyst\nBuilt dashboards in SQL. Analyzed sales with Excel.\npat@example.test"
LINK = "https://job-boards.greenhouse.io/sun/jobs/42"
JOB = {"url": "https://ca.linkedin.com/jobs/view/example-123?trk=private",
       "title": "Example hiring Data Analyst | LinkedIn", "snippet": "SQL Excel", "published": ""}
POST = {"url": "https://linkedin.com/posts/studio_hiring-activity-456-xyz/",
        "title": "We are hiring a Data Analyst", "snippet": "Excel", "published": ""}


def remote(number, description="", location="Remote"):
    return (discovery.Source("himalayas", "sample", "Sample"),
            boards.Posting("Data Analyst", location, f"https://example.test/{number}", description))


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.root / "sample file.txt"
        self.resume.write_text(BIO, encoding="utf-8")
        self.alerts = self.root / "links.json"
        self.feed = self.enterContext(patch("jobbird.discovery.read_himalayas", return_value=[]))
        self.board = self.enterContext(patch("jobbird.boards.read", return_value=[]))
        self.form = self.enterContext(patch("jobbird.review.check_form", side_effect=AssertionError))
        self.lookup = self.enterContext(patch("jobbird.webindex.lookup", return_value=[]))
        self.spacing = self.enterContext(patch("jobbird.scout.sleep"))
        self.wait = self.enterContext(patch("time.sleep", side_effect=KeyboardInterrupt))
        for name in ("socket.create_connection", "subprocess.Popen", "os.system", "os.getenv",
                     "jobbird.config.load"):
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
        self.lookup.side_effect = [[JOB, other], [POST]] * 4
        with patch.object(scout, "find", wraps=scout.find) as find:
            code, report = self.once("--limit", 2)
            self.assertEqual(find.call_args.kwargs["limit"], 100)
        self.assertEqual((code, report["mode"], report["new_only"]), (0, "watch", True))
        self.assertEqual(datetime.fromisoformat(report["checked_at"]).utcoffset(), timedelta(0))
        self.assertEqual((report["boards_succeeded"], report["boards_total"]), (2, 2))
        self.assertEqual(report["coverage"], {"job": {"status": "ok", "accepted": 2},
                                              "post": {"status": "ok", "accepted": 1}})
        self.assertNotIn("leads", report)
        self.assertEqual(self.lookup.call_args_list, [call("Data Analyst", "job"), call("Data Analyst", "post")])
        self.assertEqual(self.feed.call_args_list, [call("Data Analyst"), call("Software Engineer")])
        first, lead = report["jobs"]
        self.assertEqual((first["rank"], first["url"]), (1, "https://example.test/1"))
        self.assertEqual({k: v for k, v in lead.items() if k not in ("decision", "reasons")}, {
            "rank": 2, "kind": "job", "provider": "linkedin", "slug": "job", "location": "",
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
        history = (self.root / ".jobbird/history.sqlite3").read_bytes()
        for secret in ("pat@", "private", "sample file.txt"):
            self.assertNotIn(secret, str(report))
            self.assertNotIn(secret.encode(), history)

    def test_inline_pass_defaults_to_five_and_shares_discover_history(self):
        self.feed.return_value = [remote(i) for i in range(7)]
        self.lookup.side_effect = OSError("private")
        args = dict(config_path=self.root / "unused.toml", resume_text=BIO, alert_links=[LINK])
        report = {}
        self.assertEqual(cli.run("watch", report.update, **args), 0)
        self.assertEqual(report["errors"], ["Exa job search | Search unavailable",
                                            "Exa post search | Search unavailable"])
        self.board.assert_called_once_with(config.Board("greenhouse", "sun", "sun"))
        self.assertEqual([j["url"] for j in report["jobs"]], [f"https://example.test/{i}" for i in range(5)])
        self.feed.return_value.append(remote(7, "Applications closed."))
        result = {}
        self.assertEqual(cli.run("discover", result.update, **args, new=True), 0)
        self.assertEqual([j["url"] for j in result["jobs"]], [f"https://example.test/{i}" for i in (5, 6, 7)])
        self.assertNotIn("coverage", result)
        self.assertEqual(self.lookup.call_args_list, [call("Data Analyst", "job"), call("Data Analyst", "post")])

    def test_skips_before_history_even_after_greenhouse_refresh(self):
        self.resume.write_text(BIO + "\nRemote only", encoding="utf-8")
        self.feed.return_value = [remote(1, "Applications closed."), remote(2, "Sell cars. Repair trucks."),
                                  remote(3, "Must work on-site.", "Office")]
        self.lookup.side_effect = [[dict(JOB, snippet="Sell cars. Repair trucks.")], []] * 2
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
        self.lookup.side_effect = [webindex.RateLimited("private"), OSError("private"), [POST]]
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
                                             "post": {"status": "skipped", "accepted": 0}})
        self.assertEqual(first["jobs"], [])
        self.assertIn("HTTP 429", str(first["errors"]))
        self.assertIn("Exa rate limit", str(first["errors"]))
        self.assertNotIn("private", str(flushed))
        self.assertEqual(second["jobs"][0]["kind"], "post")
        self.assertEqual(second["coverage"]["job"]["status"], "failed")
        self.assertEqual(self.lookup.call_args_list, [call("Data Analyst", k) for k in ("job", "job", "post")])
        self.spacing.assert_called_once_with(7)

    def test_source_success_and_text_distinguish_empty_from_unavailable(self):
        self.feed.side_effect = OSError("private")
        self.lookup.side_effect = [[], webindex.RateLimited(), OSError(), OSError(), [JOB], []]
        status, empty = self.invoke("--once")
        self.assertEqual(status, 0)
        for term in ("Jobbird watch", "UTC", "0/1 boards", "Himalayas", "LinkedIn", "rate_limited", "No new"):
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
        self.assertEqual(self.lookup.call_args_list, [call("Data Analyst", "job"), call("Data Analyst", "post")] * 2)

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
        self.assertFalse((self.root / ".jobbird").exists())

    def test_broken_output_stops_and_rolls_back(self):
        self.lookup.side_effect = [[JOB], [], [JOB], []]
        with patch("sys.stdout.write", side_effect=BrokenPipeError) as write, redirect_stderr(StringIO()):
            self.assertEqual(cli.main(["watch", str(self.resume)]), 1)
        write.assert_called_once()
        self.assertEqual(self.once()[1]["jobs"][0]["url"], "https://www.linkedin.com/jobs/view/123/")

    def test_local_history_error_does_not_claim_no_new_matches(self):
        (self.root / ".jobbird").write_text("occupied", encoding="utf-8")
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
