"""Fictional Agent Reach responses only. Never start the executable."""

from datetime import datetime, timezone
from io import BytesIO
import json
import os
import subprocess
from threading import Event
import unittest
from unittest.mock import Mock, call, patch

from jobbird import boards, reach, resume, scout, webindex


ROLE = "Data Analyst"
BIO = "Data Analyst\nSQL | Excel\nPrivate Candidate\ncandidate@example.test"
EXE = os.path.abspath("fictional tools/agent-reach")
JOB = {"url": "https://ca.linkedin.com/jobs/view/sample-45?trk=private",
       "title": "Sample Works hiring Data Analyst in Ottawa | LinkedIn",
       "text": "sql and POWER bi. Contact office@example.test",
       "published_at": "2025-02-01T17:30:00Z", "author": "Private Author",
       "raw": {"text": "Applications closed. Tableau.", "author": "Private Person"}}
POST = {"url": "https://linkedin.com/posts/hidden_hiring-activity-76-xyz/",
        "title": "Private Author on LinkedIn: Hiring a Data Analyst",
        "text": "Excel. Call 555-0100", "published_at": None}


def reply(*items, post=False, **changes):
    channel, action, backend = ("web", "search", "exa") if post else ("linkedin", "jobs", "public-web")
    result = {"schema_version": 1, "ok": True, "channel": channel, "action": action,
              "backend": backend, "items": items, "meta": {}, "error": None}
    return json.dumps({**result, **changes}).encode()


def failure(code, post=False):
    return reply(post=post, ok=False, backend=None,
                 error={"code": code, "message": "private error", "hint": "private hint"})


class MockReach(unittest.TestCase):
    def setUp(self):
        self.which = self.enterContext(patch("shutil.which", return_value=EXE))
        self.popen = self.enterContext(patch("subprocess.Popen"))
        self.processes = []
        self.wait = self.enterContext(patch.object(scout, "sleep"))
        self.index = self.enterContext(patch.object(webindex, "lookup", return_value=[]))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected request")))
        clock = self.enterContext(patch.object(scout, "datetime"))
        clock.now.return_value = datetime(2025, 2, 4, tzinfo=timezone.utc)

    def responses(self, *responses):
        queue = iter(responses)

        def launch(argv, **kwargs):
            response = next(queue)
            if isinstance(response, Exception):
                raise response
            status, data = response if isinstance(response, tuple) else (0, response)
            process = Mock(stdout=BytesIO(data))
            process.wait.return_value = status
            self.processes.append(process)
            return process

        self.popen.side_effect = launch


class ReachLookupTests(MockReach):
    def test_invalid_inputs_rejected_before_resolving_executable(self):
        class FakeRole(str):
            def __format__(self, spec):
                return "private"

        for role, kind in [(None, "job"), ([], "post"), (ROLE.lower(), "job"), (ROLE + "\n", "post"),
                           (FakeRole(ROLE), "post"), (ROLE, FakeRole("job")), (ROLE, []),
                           (ROLE, "read"), (ROLE, "jobs"), (ROLE, "POST"),
                           (FakeRole(ROLE), "web"), (ROLE, FakeRole("web")), (ROLE, "WEB")]:
            with self.subTest(role=role, kind=kind), self.assertRaises(boards.BoardError):
                reach.lookup(role, kind)
        self.which.assert_not_called()
        self.popen.assert_not_called()

    def test_web_search_sends_only_the_fixed_role_query_to_exa(self):
        item = {"url": "https://careers.example.org/jobs/123", "title": ROLE, "text": "SQL"}
        self.responses(reply(item, post=True), reply(item, post=True, backend="other"))
        self.assertEqual(reach.lookup(ROLE, "web"), [
            {"url": item["url"], "title": ROLE, "snippet": "SQL", "published": ""}])
        self.assertEqual(self.popen.call_args.args[0], [
            EXE, "web", "search", '"Data Analyst" job opening', "--backend", "exa", "--limit", "10"])
        with self.assertRaises(reach.Stopped):
            reach.lookup(ROLE, "web")
        self.index.assert_not_called()

    def test_only_index_fields_preserving_original_heading_and_bounding_text(self):
        self.which.return_value = EXE + ".exe"
        heading = "Example Works\x1b[31m hiring Data Analyst in Ottawa | LinkedIn"
        item = dict(JOB, title=heading, text="a" * 5000)
        missing = dict(JOB, url=None, title=None, text=None, published_at=None)
        self.responses(reply(item, missing))
        self.assertEqual(reach.lookup(ROLE, "job"), [
            {"url": JOB["url"], "title": heading, "snippet": "a" * 4096, "published": JOB["published_at"]},
            {"url": "", "title": "", "snippet": "", "published": ""},
        ])
        self.assertEqual(self.popen.call_args.args[0][0], EXE + ".exe")

    def test_bounded_json_even_for_valid_padded_input(self):
        self.assertLessEqual(reach.MAX_BYTES, 5 * 1024 * 1024)
        data = reply()
        with patch.object(reach, "MAX_BYTES", len(data)):
            self.responses(data, data + b" ")
            self.assertEqual(reach.lookup(ROLE, "job"), [])
            with self.assertRaises(boards.BoardError):
                reach.lookup(ROLE, "job")

    def test_first_excess_byte_kills_and_reaps_without_waiting_for_eof(self):
        process = self.popen.return_value
        data = reply()
        process.stdout.read.side_effect = [data, b" ", b"never read"]
        with patch.object(reach, "MAX_BYTES", len(data)):
            with self.assertRaisesRegex(reach.Stopped, "^Invalid response$"):
                reach.lookup(ROLE, "job")
        self.assertEqual(process.method_calls, [
            call.stdout.read(len(data) + 1), call.stdout.read(1),
            call.kill(), call.wait(), call.stdout.close(),
        ])

    def test_timeout_during_blocked_read_kills_and_reaps(self):
        process = self.popen.return_value
        reading, killed, finished = Event(), Event(), Event()

        def blocked_read(size):
            reading.set()
            if killed.wait(5):
                finished.set()
            return b""

        times = iter((0, 30, 30))

        def clock():
            now = next(times)
            if now:
                self.assertTrue(reading.wait(5), "reader did not start")
            return now

        process.stdout.read.side_effect = blocked_read
        process.kill.side_effect = killed.set
        self.addCleanup(killed.set)
        with patch.object(reach, "monotonic", side_effect=clock):
            with self.assertRaisesRegex(reach.Stopped, "^Search timed out$"):
                reach.lookup(ROLE, "job")
        self.assertTrue(finished.wait(5), "reader did not finish after kill")
        process.kill.assert_called_once_with()
        process.wait.assert_called_once_with()
        process.stdout.close.assert_called_once_with()

    def test_eof_does_not_reset_deadline_for_child_exit(self):
        process = self.popen.return_value
        process.stdout = BytesIO(reply())
        process.wait.side_effect = [subprocess.TimeoutExpired("private", 1), -1]
        with patch.object(reach, "monotonic", side_effect=[0, 7, 29]):
            with self.assertRaisesRegex(reach.Stopped, "^Search timed out$"):
                reach.lookup(ROLE, "job")
        self.assertEqual(process.method_calls, [call.wait(timeout=1), call.kill(), call.wait()])
        self.assertTrue(process.stdout.closed)

    def test_pipe_error_discards_valid_prefix_and_reaps(self):
        process = self.popen.return_value
        process.stdout.read.side_effect = [reply(), OSError("private")]
        with self.assertRaisesRegex(reach.Stopped, "^Tool unavailable$"):
            reach.lookup(ROLE, "job")
        process.kill.assert_called_once_with()
        process.wait.assert_called_once_with()
        process.stdout.close.assert_called_once_with()

    def test_reader_start_failure_reaps_child(self):
        process = self.popen.return_value
        with patch.object(reach.Thread, "start", side_effect=RuntimeError("private")):
            with self.assertRaisesRegex(reach.Stopped, "^Tool unavailable$"):
                reach.lookup(ROLE, "job")
        process.kill.assert_called_once_with()
        process.wait.assert_called_once_with()
        process.stdout.close.assert_called_once_with()

    def test_untrusted_output_and_process_errors_are_never_diagnostics(self):
        for data in (
            b"private", b"\xff", b"[" * 2000 + b"]" * 2000, b"[]", b"{}", (1, reply(JOB)),
            reply(schema_version=True), reply(schema_version=2), reply(ok=1), reply(channel="web"),
            reply(action="read"), reply(backend="exa"), reply(meta=[]), reply(error={"message": "private"}),
            reply(ok=False, backend=None, error={"code": "UPSTREAM_BROKEN", "message": [], "hint": 1}),
            reply(ok=False, error=None), reply(items="private"), reply(None), reply(*([JOB] * 11)),
            reply(dict(JOB, title=["private"])), reply(dict(JOB, text=False)),
            reply(dict(JOB, published_at=23)), reply(dict(JOB, url="x" * 2049)),
            reply(dict(JOB, title="x" * 501)), reply(dict(JOB, published_at="x" * 65)),
            subprocess.TimeoutExpired("private", 1, output=b"private"), OSError("private"),
        ):
            with self.subTest(data=str(data)[:80]):
                self.popen.reset_mock()
                self.responses(data)
                with self.assertRaises(reach.Stopped) as caught:
                    reach.lookup(ROLE, "job")
                self.assertIn(str(caught.exception), ("Invalid response", "Search timed out", "Tool unavailable"))
                self.popen.assert_called_once()


class ReachScoutTests(MockReach):
    def find(self, **options):
        return scout.find(resume.infer(BIO), resume.resume_skills(BIO), **options)

    def test_default_and_supplied_search_do_not_require_reach(self):
        report = self.find()
        self.assertEqual(report, self.find(use_reach=False))
        self.assertEqual(report["source"], "exa")
        self.assertEqual(self.index.call_args_list, [call(ROLE, "job"), call(ROLE, "post")] * 2)
        self.assertEqual(self.find(index_hits=[], use_reach=False)["source"], "assistant_index")
        self.which.assert_not_called()
        self.popen.assert_not_called()

    def test_reject_mixed_or_implicit_opt_in_before_any_work(self):
        for options in ({"use_reach": True, "index_hits": []}, {"use_reach": "false"},
                        {"use_reach": 1}, {"use_reach": None}, {"use_reach": True, "limit": 0},
                        {"include_web": "false"}, {"include_web": 1}, {"include_web": True, "index_hits": []}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.find(**options)
        self.wait.assert_not_called()
        self.which.assert_not_called()
        self.popen.assert_not_called()
        self.index.assert_not_called()

    def test_watch_skips_web_after_terminal_post_failure(self):
        for response, status in [((1, failure("RATE_LIMITED", post=True)), "rate_limited"),
                                 (reply(post=True, backend="private"), "failed")]:
            with self.subTest(status=status):
                self.wait.reset_mock()
                self.popen.reset_mock()
                self.responses(reply(JOB), response)
                report = self.find(use_reach=True, include_web=True)
                self.assertEqual(report["coverage"], {"job": {"status": "ok", "accepted": 1},
                                                      "post": {"status": status, "accepted": 0},
                                                      "web": {"status": "skipped", "accepted": 0}})
                self.assertEqual([lead["headline"] for lead in report["leads"]],
                                 ["Data Analyst at Sample Works in Ottawa"])
                self.assertEqual([c.args[0][3] for c in self.popen.call_args_list],
                                 [ROLE, 'site:linkedin.com/posts "Data Analyst" "hiring"'])
                self.wait.assert_called_once_with(7)
                self.index.assert_not_called()

    def test_only_two_public_queries_and_existing_local_filters(self):
        duplicate = dict(JOB, url="https://linkedin.com/jobs/view/45/", text="SQL eXcel")
        closed = dict(JOB, url="https://linkedin.com/jobs/view/46/")
        stale = dict(JOB, url="https://linkedin.com/jobs/view/47/", published_at="2020-01-01")
        unsafe = dict(JOB, url="https://linkedin.com.example.test/jobs/view/48/")
        advice = dict(POST, url="https://linkedin.com/posts/tips-activity-77/", text="How to find work")
        self.responses(reply(JOB, duplicate, closed, stale, unsafe),
                       reply(POST, POST, advice, dict(closed, text="Applications closed"), post=True))
        report = self.find(use_reach=True)
        self.assertEqual(self.which.call_args_list, [call("agent-reach"), call("agent-reach")])
        self.assertEqual([c.args[0] for c in self.popen.call_args_list], [
            [EXE, "linkedin", "jobs", ROLE, "--backend", "public-web", "--limit", "10"],
            [EXE, "web", "search", 'site:linkedin.com/posts "Data Analyst" "hiring"',
             "--backend", "exa", "--limit", "10"],
        ])
        for invocation, process in zip(self.popen.call_args_list, self.processes, strict=True):
            options = invocation.kwargs
            self.assertIs(options["shell"], False)
            self.assertEqual(options["stdin"], subprocess.DEVNULL)
            self.assertEqual(options["stderr"], subprocess.DEVNULL)
            self.assertEqual(options["stdout"], subprocess.PIPE)
            self.assertTrue(process.stdout.closed)
            process.kill.assert_not_called()
            process.wait.assert_called_once()
            self.assertTrue(0 < process.wait.call_args.kwargs["timeout"] <= 30)
        self.wait.assert_called_once_with(7)
        self.index.assert_not_called()
        self.assertEqual(report["source"], "agent_reach")
        self.assertFalse(report["verified"])
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["coverage"], {"job": {"status": "ok", "accepted": 1},
                                              "post": {"status": "ok", "accepted": 1}})
        job, post = report["leads"]
        self.assertEqual(job["url"], "https://www.linkedin.com/jobs/view/45/")
        self.assertEqual(job["headline"], "Data Analyst at Sample Works in Ottawa")
        self.assertEqual(job["published"], "2025-02-01")
        self.assertEqual(job["skills"], {"matched": ["SQL", "Excel"], "not_seen": ["Power BI"]})
        self.assertEqual(post["url"], "https://www.linkedin.com/feed/update/urn:li:activity:76/")
        self.assertEqual(post["headline"], "Hiring Data Analyst")
        self.assertEqual(post["skills"], {"matched": ["Excel"], "not_seen": []})
        for detail in ("private", "hidden", "@", "555-0100", "tableau"):
            self.assertNotIn(detail, json.dumps(report).lower())

    def test_empty_success_is_distinct_from_failure(self):
        self.responses(reply(), reply(post=True))
        report = self.find(use_reach=True)
        self.assertEqual(report["coverage"], {"job": {"status": "ok", "accepted": 0},
                                              "post": {"status": "ok", "accepted": 0}})
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["leads"], [])

    def test_independent_post_search_after_upstream_failure(self):
        for code, reason in [("UPSTREAM_BROKEN", "Search failed"), ("NOT_FOUND", "Search failed"),
                             ("TIMEOUT", "Search timed out")]:
            with self.subTest(code=code):
                self.wait.reset_mock()
                self.responses((1, failure(code)), reply(POST, post=True))
                report = self.find(use_reach=True)
                self.assertEqual(report["coverage"], {"job": {"status": "failed", "accepted": 0},
                                                      "post": {"status": "ok", "accepted": 1}})
                self.assertEqual([lead["headline"] for lead in report["leads"]], ["Hiring Data Analyst"])
                self.assertEqual(report["errors"], [f"Agent Reach job search | {reason}"])
                self.wait.assert_called_once_with(7)
        self.index.assert_not_called()

    def test_failure_on_second_search_keeps_first_results(self):
        for data, status in [(failure("RATE_LIMITED", post=True), "rate_limited"),
                             (reply(POST, post=True, backend="private"), "failed")]:
            with self.subTest(status=status):
                self.responses(reply(JOB), (1, data) if status == "rate_limited" else data)
                report = self.find(use_reach=True)
                self.assertEqual(report["coverage"], {"job": {"status": "ok", "accepted": 1},
                                                      "post": {"status": status, "accepted": 0}})
                self.assertEqual([lead["headline"] for lead in report["leads"]],
                                 ["Data Analyst at Sample Works in Ottawa"])
                self.assertIn("Agent Reach", report["errors"][0])
                self.assertNotIn("private", str(report))
        self.index.assert_not_called()

    def test_terminal_failure_stops_without_retry_sleep_or_fallback(self):
        for item in [(1, failure("RATE_LIMITED")), failure("PLATFORM_BLOCKED"),
                     failure("NEED_SETUP"), failure("NEED_LOGIN"), failure("private"),
                     b"private", reply(backend="private"), OSError("private")]:
            with self.subTest(item=item):
                self.popen.reset_mock()
                self.responses(item)
                report = self.find(use_reach=True)
                status = "rate_limited" if isinstance(item, tuple) else "failed"
                self.assertEqual(report["coverage"], {"job": {"status": status, "accepted": 0},
                                                      "post": {"status": "skipped", "accepted": 0}})
                self.assertEqual(report["leads"], [])
                self.assertIn("Agent Reach", report["errors"][0])
                self.assertNotIn("private", str(report))
                self.popen.assert_called_once()
        self.wait.assert_not_called()
        self.index.assert_not_called()

    def test_missing_tool_and_command_scripts_are_unavailable(self):
        for path in (None, EXE + ".cMd", EXE + ".BAT"):
            with self.subTest(path=path):
                self.which.reset_mock()
                self.which.return_value = path
                report = self.find(use_reach=True)
                self.assertEqual(report["coverage"], {"job": {"status": "failed", "accepted": 0},
                                                      "post": {"status": "skipped", "accepted": 0}})
                self.assertEqual(report["errors"], ["Agent Reach job search | Tool unavailable"])
                self.which.assert_called_once_with("agent-reach")
        self.popen.assert_not_called()
        self.wait.assert_not_called()
        self.index.assert_not_called()
