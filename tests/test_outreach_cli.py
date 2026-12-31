"""Exercise only fictional rehearsals and mock the external lookup boundary."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobbird import cli


class PortableSkillTests(unittest.TestCase):
    def test_easy_apply_rehearsal_requires_a_real_log_check_or_an_unchecked_warning(self):
        path = Path(__file__).resolve().parents[1] / "skills" / "jobbird" / "SKILL.md"
        section = path.read_text(encoding="utf-8").split("### Experimental LinkedIn rehearsal", 1)[1]
        easy_apply = section.split("**Easy Apply.**", 1)[1].split("**Message.**", 1)[0]
        instructions = " ".join(easy_apply.split())
        for rule in ("with permission", "applicant's own local log",
                     "jobbird applications --check URL --company SLUG",
                     "Stop on a block or error", "Duplicate and employer cooldown unchecked"):
            self.assertIn(rule, instructions)
        self.assertNotIn("--record", instructions)


class OutreachTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.source = self.home / "sample.json"
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def report(self, *args, code=0):
        stream = StringIO()
        with redirect_stdout(stream):
            self.assertEqual(cli.main([*args, "--json"]), code)
        return json.loads(stream.getvalue())

    def test_lab_demos_are_labeled_and_offline(self):
        for action in ("apply", "message"):
            result = self.report("linkedin-lab", action, "--demo")
            self.assertEqual(result["action"], action)
            self.assertIn("LinkedIn", result["warning"])
            self.assertFalse(result["submitted"])
            self.assertFalse(result["sent"])
            stream = StringIO()
            with redirect_stdout(stream):
                self.assertEqual(cli.main(["linkedin-lab", action, "--demo"]), 0)
            self.assertIn(result["warning"], stream.getvalue())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_rehearsal_observes_the_real_log_location_without_writing(self):
        from jobbird import ledger

        url = "https://www.linkedin.com/jobs/view/500/"
        self.source.write_text(json.dumps({"url": url, "company": "sample",
                                           "fields": [{"label": "Resume", "required": True}]}))
        args = ("linkedin-lab", "apply", "--input", str(self.source))
        self.assertEqual(self.report(*args)["status"], "needs_review")
        folder = self.home / ".jobbird" / "applications"
        self.assertFalse(folder.exists())
        ledger.reserve(folder, url, mode="manual", company="sample")
        before = ledger.recent(folder)
        self.assertEqual(self.report(*args, code=1)["status"], "blocked")
        self.assertEqual(ledger.recent(folder), before)

    def test_hunter_only_calls_for_explicit_interactive_workflow(self):
        with patch("jobbird.hunter.lookup") as call:
            for action in ("find", "pattern", "verify", "count"):
                self.assertEqual(self.report("hunter", action, "--demo")["action"], action)
            data = {"domain": "sample.example"}
            self.source.write_text(json.dumps(data))
            preview = ("hunter", "pattern", "--input", str(self.source))
            self.assertEqual(self.report(*preview)["status"], "preview")
            live = (*preview, "--composio-account", "work")
            self.assertEqual(cli.main(list(live), on_report=lambda r: None), 2)
            self.report("hunter", "pattern", "--demo", "--composio-account", "work", code=2)
            call.assert_not_called()
            call.return_value = {"status": "unknown"}
            self.assertEqual(self.report(*live), call.return_value)
            call.assert_called_once_with("pattern", data, account="work")

    def test_invalid_or_duplicate_json_never_reaches_provider(self):
        with patch("jobbird.hunter.lookup") as call:
            for raw in (b"[]", b"null", b"secret", b"\xff", b'{"domain":"secret","domain":"other.example"}',
                        b"[" * 1200, b" " * (512 * 1024 + 1)):
                self.source.write_bytes(raw)
                report = self.report("hunter", "count", "--input", str(self.source),
                                     "--composio-account", "work", code=2)
                self.assertTrue(report["errors"])
                self.assertNotIn("secret", str(report))
            call.assert_not_called()
        self.source.unlink()
        report = self.report("linkedin-lab", "message", "--input", str(self.source), code=2)
        self.assertIn("LinkedIn", report["warning"])
        self.assertNotIn(str(self.source), str(report))

    def test_no_send_switch_or_partial_opt_in(self):
        for flags in (["hunter", "count", "--demo", "--composio", "work"],
                      ["linkedin-lab", "message", "--demo", "--send"],
                      ["linkedin-lab", "apply", "--demo", "--auto-submit"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                cli.main(flags)
            self.assertEqual(exc.exception.code, 2)
