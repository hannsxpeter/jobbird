"""Exercise the scheduled host's CLI contract across actual matcher and log writes."""

from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import cli
from test_application_log import HEADER, NOW
from test_receipts import attempt


class InboxWorkflow(unittest.TestCase):
    def command(self, *args, data=None):
        with patch("sys.stdin", BytesIO(json.dumps(data).encode())), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main([*args, "--json"]), 0)
        self.assertNotIn("fictional_mail", output.getvalue())
        return json.loads(output.getvalue())

    def test_repeated_two_mailbox_passes_preserve_submission_and_wait(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch("time.time", return_value=NOW))
        for name in ("socket.socket", "socket.getaddrinfo", "subprocess.Popen", "jobhawk.pilot.once"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        log = home / "LOG.md"
        log.write_text(HEADER + attempt(day="2029-12-30"), encoding="utf-8")
        self.command("applications", "--sync-log", str(log), "--cooldown-days", "11")
        original, = self.command("applications")
        inbox = ("autopilot", "inbox")
        stages = (("gmail", "application_received"), ("outlook", "interview_requested"),
                  ("gmail", "interview_requested"), ("outlook", "rejected"))
        for i, (provider, kind) in enumerate(stages):
            at = int(NOW) - 100 + i
            event = dict(id=f"fictional_mail_{i}", company="North Studio", role="Analyst", kind=kind,
                         received_at=datetime.fromtimestamp(at, timezone.utc).isoformat())
            plan = self.command(*inbox, "--plan", provider)
            data = dict(snapshot=plan["snapshot"], events=[event])
            sync = (*inbox, "--sync", provider)
            expected = [dict(line=7, kind=kind, at=at)]
            self.assertEqual(self.command(*sync, "--dry-run", data=data)["changes"], expected)
            if os.name != "posix":
                self.assertEqual(self.command("applications"), [original])
                self.assertEqual(log.read_text(encoding="utf-8"), HEADER + attempt(day="2029-12-30"))
                continue
            self.assertEqual(self.command(*sync, data=data)["changes"], expected)
            data["snapshot"] = self.command(*inbox, "--plan", provider)["snapshot"]
            self.assertEqual(self.command(*sync, data=data)["changes"], [])
            self.assertEqual(self.command("applications"),
                             [dict(original, status="confirmed", outcome=kind, outcome_at=at)])
        if os.name == "posix":
            self.assertEqual(log.read_text(encoding="utf-8").count("Interview requested"), 2)
            for text in ("Confirmed by Gmail.", "Rejected", "private notes"):
                self.assertEqual(log.read_text(encoding="utf-8").count(text), 1)
