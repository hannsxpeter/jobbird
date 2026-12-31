"""Offline report integration using only fictional, explicitly supplied inputs."""

import asyncio
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import importlib.util
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import cli, hunt, shortlist


TITLE = "Systems Analyst"
RESUME = "Systems Analyst\nBuilt SQL reports for fictional_cv. reader@example.test"
POSTING = "Build SQL reports and dashboards with Tableau for fictional_posting."
ROW = {"id": "A1", "stage": "interview", "date": "2024-01-03", "next_date": "2024-01-08", "channel": "form"}
AS_OF = "2024-01-09"


class GuidanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cv = self.root / "private_resume.md"
        self.cv.write_text(RESUME, encoding="utf-8")
        self.posting = self.root / "private_posting.txt"
        self.posting.write_text(POSTING, encoding="utf-8")
        self.data = self.root / "private_records.json"
        self.practice = ["practice", self.cv, "--title", TITLE, "--text", self.posting]
        self.pipeline = ["pipeline", self.data, "--as-of", AS_OF]
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        for name in ("socket.getaddrinfo", "socket.socket.connect", "sqlite3.connect",
                     "jobhawk.webindex.lookup", "jobhawk.webindex.lookup_provider"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))

    def snapshot(self):
        return {p.name: p.read_bytes() if p.is_file() else None for p in self.root.iterdir()}

    def assert_private(self, text):
        for token in ("fictional_cv", "fictional_posting", "reader@example.test",
                      "private_", str(self.root), "Traceback"):
            self.assertNotIn(token, text)

    def run_cli(self, *args, code=0):
        before = self.snapshot()
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            actual = cli.main(list(map(str, args)))
        self.assert_private(out.getvalue() + err.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(actual, code)
        self.assertEqual(self.snapshot(), before)
        return out.getvalue()

    def check_report(self, args, expected, rendered):
        self.assertEqual(json.loads(self.run_cli(*args, "--json")), expected)
        self.assertEqual(self.run_cli(*args), rendered + "\n")
        reports = []
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(list(map(str, args)), on_report=reports.append), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(reports, [expected])

    def test_demos_use_only_fictional_reports(self):
        from jobhawk import coach, pipeline

        for mode, module in (("practice", coach), ("pipeline", pipeline)):
            with self.subTest(mode=mode), patch("jobhawk.resume.read_resume", side_effect=AssertionError):
                demo = module.demo()
                self.assertEqual(demo["mode"], mode)
                self.check_report([mode, "--demo"], demo, module.render(demo))

    def test_practice_uses_supplied_files_and_exact_minutes(self):
        from jobhawk import coach

        for flags, minutes in (([], 20), (["--minutes", "10"], 10), (["--minutes", "45"], 45)):
            args = self.practice + flags
            expected = coach.practice(RESUME, TITLE, POSTING, minutes=minutes)
            self.assertEqual(expected["mode"], "practice")
            self.check_report(args, expected, coach.render(expected))

    def test_pipeline_accepts_snapshots_and_cli_only_autopilot_reports(self):
        from jobhawk import pipeline

        demo = json.loads(self.run_cli("autopilot", "demo", "--json"))
        report = dict(demo, mode="automatic", run_id="a" * 24, checked_at="2024-01-03T12:00:00+00:00")
        report["jobs"] = [demo["jobs"][0], dict(demo["jobs"][1], status="submitted", cv="private_cv.pdf")]
        for payload, as_of in (([], None), ([ROW], AS_OF), (demo, None), (report, AS_OF)):
            self.data.write_text(json.dumps(payload), encoding="utf-8")
            args = self.pipeline if as_of else self.pipeline[:2]
            expected = pipeline.analyze(payload, as_of=as_of)
            self.assertEqual(expected["mode"], "pipeline")
            self.check_report(args, expected, pipeline.render(expected))
            if payload is demo:
                self.assertEqual(expected["due"], [])
                self.assertEqual(expected["skipped_by_status"], {
                    "recommended": 1, "manual": 1, "held": 0, "deferred": 0, "skipped": 0,
                })
            elif payload is report:
                self.assertEqual(expected["skipped"], 1)
                action, = expected["due"]
                self.assertEqual((action["id"], action["stage"], action["channel"], action["date"]),
                                 ("A2", "submitted", "form", "2024-01-03"))
            for token in ("North Studio", "Paper Museum", "example.org", "Analyst CV", "budget question"):
                self.assertNotIn(token, json.dumps(expected) + pipeline.render(expected))

    def test_rank_and_limited_scout_summarize_only_displayed_jobs(self):
        rows = [{"url": f"https://museum.example/jobs/{i}", "title": TITLE,
                 "company": "Museum", "description": text} for i, text in enumerate((POSTING, "SQL and Excel"))]
        hits = {"web": [dict(url=r["url"], title=TITLE, snippet=r["description"]) for r in rows]}
        for args, payload, jobs in (
            (["rank", self.cv, self.data], rows, shortlist.rank(RESUME, rows)),
            (["scout", self.cv, "--index", self.data, "--limit", "1"], hits,
             hunt.report(RESUME, hits=hits, limit=1)["jobs"]),
            (["scout", self.cv, "--index", self.data], {"web": []}, []),
        ):
            self.data.write_text(json.dumps(payload), encoding="utf-8")
            result = json.loads(self.run_cli(*args, "--json"))
            expected = jobs
            if args[0] == "scout":
                # Local pay metadata must leave the selected jobs, ranking and trends intact.
                unknown = dict(expected=None, currency=None, minimum=None, range=None, range_currency=None,
                               basis="none", market=None, source="No matching annual reference",
                               method="No estimate", warnings=[])
                expected = [dict(job, salary=unknown) for job in jobs]
            self.assertEqual(result["jobs"], expected)
            self.assertIn("trends", result)
            from jobhawk import coach
            self.assertEqual(result["trends"], coach.trends(jobs))
            self.assertIn(coach.render_trends(result["trends"]), self.run_cli(*args))
        self.assertNotIn("trends", json.loads(self.run_cli("demo", "--json")))

    def check_error(self, args):
        report = json.loads(self.run_cli(*args, "--json", code=2))
        self.assertEqual(set(report), {"mode", "errors"})
        self.assertEqual(report["mode"], args[0])
        message, = report["errors"]
        self.assertTrue(message)
        self.assertIn(message, self.run_cli(*args, code=2))
        return report

    def test_missing_or_mixed_inputs_fail_before_any_read(self):
        with patch("jobhawk.resume.read_resume", side_effect=AssertionError), \
                patch("builtins.open", side_effect=AssertionError):
            for args in (["practice"], ["practice", self.cv], self.practice[:-2],
                         ["practice", "--demo", "--minutes", "20"], ["practice", "--demo", "--title", TITLE],
                         ["practice", "--demo", "--text", self.posting], self.practice + ["--demo"],
                         ["pipeline"], ["pipeline", "--demo", "--as-of", AS_OF], self.pipeline + ["--demo"]):
                self.check_error(args)

    def test_bad_arguments_never_quote_input(self):
        with patch("jobhawk.resume.read_resume", side_effect=AssertionError):
            for args in (["practice", "--title"], ["pipeline", "--private_option", "reader@example.test"],
                         ["practice", "--demo", "--min", "10"],
                         *(self.practice + ["--minutes", n] for n in ("0", "-1", "30", "10.0", "private_value"))):
                with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit) as stopped:
                    cli.main(list(map(str, args)))
                self.assertEqual(stopped.exception.code, 2)
                self.assert_private(err.getvalue())
                with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err, \
                        self.assertRaises(SystemExit) as stopped:
                    cli.main([*map(str, args), "--json"])
                self.assertEqual(stopped.exception.code, 2)
                self.assertEqual(err.getvalue(), "")
                self.assert_private(out.getvalue())
                self.assertEqual(json.loads(out.getvalue()), cli.guidance_error(args[0]))

    def test_misplaced_flags_and_nested_errors_never_echo_rejected_arguments(self):
        cases = [
            ("practice", ["--json", *self.practice, self.posting]),
            ("pipeline", ["--json", "pipeline", self.data, self.cv]),
            ("pipeline", ["--private_flag", "private_value", "pipeline", self.data]),
            ("feeds", ["--json", "feeds", self.cv, "--source", "private_source"]),
            ("feeds", ["feeds", self.cv, "--source", "arbeitnow", "--limit", "private_number"]),
            ("timeline", ["--json", "timeline", "import", self.data, self.cv]),
            ("timeline", ["timeline", "--json", "record", "A1", "private_stage", "--date", AS_OF]),
            ("timeline", ["timeline", "record", "A1", "sent", "--date", AS_OF, "--channel", "private_channel"]),
            ("timeline", ["timeline", "private_action"]),
        ]
        with patch("jobhawk.resume.read_resume", side_effect=AssertionError), \
                patch("jobhawk.timeline.command", side_effect=AssertionError):
            for mode, args in cases:
                with self.subTest(mode=mode), redirect_stderr(StringIO()) as err, \
                        redirect_stdout(StringIO()) as out, self.assertRaises(SystemExit) as stopped:
                    cli.main(list(map(str, args)))
                self.assertEqual(stopped.exception.code, 2)
                self.assert_private(err.getvalue() + out.getvalue())
                if "--json" in args:
                    self.assertEqual(err.getvalue(), "")
                    self.assertEqual(json.loads(out.getvalue()), cli.guidance_error(mode))
                else:
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn(cli.guidance_error(mode)["errors"][0], err.getvalue())

    def test_feeds_and_timeline_only_run_from_explicit_cli_requests(self):
        feeds = ["feeds", self.cv, "--source", "arbeitnow", "--limit", "1"]
        with patch("jobhawk.feeds.command", side_effect=AssertionError), \
                patch("jobhawk.timeline.command", side_effect=AssertionError):
            for args in (feeds, ["timeline", "show"], ["timeline", "import", self.data],
                         ["timeline", "record", "A1", "sent", "--date", AS_OF]):
                self.assertEqual(cli.main(list(map(str, args)), on_report=self.fail), 2)

        url = "https://www.arbeitnow.com/jobs/fictional-analyst-1"
        page = {"data": [{"url": url, "title": TITLE, "company_name": "Paper Museum"}]}
        with patch("jobhawk.resume.read_resume", return_value=RESUME) as read, \
                patch("jobhawk.boards._fetch_json", return_value=page) as fetch:
            result = json.loads(self.run_cli(*feeds, "--json"))
            read.assert_called_once_with(self.cv)
            fetch.assert_called_once_with("www.arbeitnow.com", "/api/job-board-api")
            job, = result["jobs"]
            self.assertEqual((result["mode"], job["url"], job["verified"]), ("feeds", url, False))
            self.assertEqual(job["decision"]["status"], "unverified")
        with patch("jobhawk.timeline._storage", return_value=nullcontext(None)) as storage:
            result = json.loads(self.run_cli("timeline", "show", "--json"))
            storage.assert_called_once_with(False)
            self.assertEqual((result["mode"], result["action"], result["current"]), ("timeline", "show", []))

    def test_inspect_and_prepare_render_supplied_checklist_only_when_actionable(self):
        url = "https://job-boards.greenhouse.io/example/jobs/123"
        fields = [dict(label="Employer", required=True, section="employment", page=2, repeat=1,
                       answered=False, changed=True)]
        self.data.write_text(json.dumps(fields), encoding="utf-8")
        with patch("jobhawk.review._public_job", side_effect=AssertionError):
            for command in (["inspect"], ["prepare", self.cv]):
                args = [*command, url, "--fields", self.data, "--text", self.posting]
                self.posting.write_text(POSTING, encoding="utf-8")
                result = json.loads(self.run_cli(*args, "--json"))
                self.assertEqual(result["form"]["guide"]["missing_required"], [1])
                guide = cli.review.render_guide(result)
                self.assertIn("Page 2 | 0 answered, 1 missing, 0 unknown", guide)
                self.assertIn("Employment 1", guide)
                self.assertIn("\n".join(guide), self.run_cli(*args))
                self.posting.write_text("Position closed.", encoding="utf-8")
                self.assertNotIn("Form checklist", self.run_cli(*args))

    def test_record_budget_and_invalid_dates_stop_before_analysis(self):
        self.data.write_text(json.dumps([dict(ROW, id=f"A{i}") for i in range(501)]), encoding="utf-8")
        with patch("jobhawk.pipeline.analyze", side_effect=AssertionError):
            self.check_error(self.pipeline)
            with patch("builtins.open", side_effect=AssertionError):
                for date in ("20240101", "2024-02-30", "2024-W04-3", "private_date"):
                    self.check_error([*self.pipeline[:-1], date])

    def test_bad_files_and_inputs_return_fixed_errors(self):
        practice_error = self.check_error(["practice", self.root / "private_missing.txt", *self.practice[2:]])
        with patch("jobhawk.resume.read_resume", side_effect=ValueError("private_resume.md")):
            self.assertEqual(self.check_error(self.practice), practice_error)
        for raw in (b"\xffprivate_value", b"x" * 100001, b" "):
            self.posting.write_bytes(raw)
            self.assertEqual(self.check_error(self.practice), practice_error)
        pipeline_error = self.check_error(self.pipeline)
        for raw in (b"\xffprivate_value", b"[" * 1200, b" " * (512 * 1024) + b"[]",
                    b'[{"id":"private_id","id":"A1","stage":"sent","date":"2024-01-01"}]',
                    b'{"private_name":1}', b'"private_path"', b'null'):
            self.data.write_bytes(raw)
            self.assertEqual(self.check_error(self.pipeline), pipeline_error)
        for payload in ([dict(ROW, id="reader@example.test")], [dict(ROW, notes="private_detail")],
                        [dict(ROW, stage="private_stage")], [dict(ROW, date="2024-02-30")],
                        [dict(ROW, channel="private_channel")]):
            self.data.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(self.check_error(self.pipeline), pipeline_error)

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "Requires optional MCP SDK")  # check-tests: allow required in CI
    async def test_stdio_parity_and_rejection_without_file_fallback(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self.data.write_text(json.dumps([ROW]), encoding="utf-8")
        startup = self.root / "private_startup.txt"
        startup.write_text("Software Engineer\nPython and Java", encoding="utf-8")
        before = self.snapshot()
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "jobhawk.mcp", "--resume", str(startup)],
            cwd=str(self.root), env={"HOME": str(self.root), "USERPROFILE": str(self.root),
                                     "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        )
        practice = dict(resume_text=RESUME, title=TITLE, job_text=POSTING)
        pipeline = dict(records=[ROW], as_of=AS_OF)
        async with asyncio.timeout(30), stdio_client(server) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                for tool in ("inspect_job", "prepare_application"):
                    for key in ("label", "type", "required", "page", "section", "repeat", "answered", "changed"):
                        self.assertIn(key, tools[tool].description)
                self.assertNotIn("in inspect_job", tools["rank_jobs"].description)
                self.assertIn("label", tools["rank_jobs"].description)
                for name, inputs, args in (
                    ("practice_interview", practice, self.practice),
                    ("practice_interview", dict(practice, minutes=10), self.practice + ["--minutes", "10"]),
                    ("review_pipeline", pipeline, self.pipeline),
                ):
                    reply = await client.call_tool(name, inputs)
                    self.assertFalse(reply.is_error)
                    self.assert_private(reply.content[0].text)
                    self.assertEqual(reply.structured_content, json.loads(self.run_cli(*args, "--json")))
                    self.assertEqual(json.loads(reply.content[0].text), reply.structured_content)

                for name, mode, cases in (
                    ("practice_interview", "practice", [
                        {"title": TITLE, "job_text": POSTING}, dict(practice, resume_text=None),
                        dict(practice, resume_path=str(self.cv)), dict(practice, job_text=["private_text"]),
                        dict(practice, title=" "), dict(practice, resume_text="x" * 100001),
                        *(dict(practice, minutes=n) for n in (True, 0, -1, 11, 20.0, "20", "private_value")),
                    ]),
                    ("review_pipeline", "pipeline", [
                        {}, {"records": str(self.data)}, {"records": json.dumps([ROW])},
                        {"records": [{"id": "A1", "stage": "sent", "date": "2024-01-03"}]},
                        {"records": {"mode": "automatic", "jobs": []}}, dict(pipeline, path=str(self.data)),
                        dict(pipeline, compare_cv=str(self.cv)),
                        dict(pipeline, as_of="private_date"), dict(pipeline, records=[dict(ROW, extra="private_text")]),
                        dict(pipeline, records=[dict(ROW, id="reader@example.test")]),
                        dict(pipeline, records=[dict(ROW, id=f"A{i}") for i in range(501)]),
                    ]),
                ):
                    expected = self.check_error([mode])
                    for inputs in cases:
                        failed = await client.call_tool(name, inputs)
                        self.assertTrue(failed.is_error)
                        self.assert_private(failed.content[0].text)
                        self.assertEqual(json.loads(failed.content[0].text), expected)
                        self.assertEqual(failed.structured_content, expected)
        self.assertEqual(self.snapshot(), before)
