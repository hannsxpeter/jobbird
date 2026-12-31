"""Use only fictional data, mocked pipes and an isolated fake CLI."""

from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock
import unittest
from unittest.mock import Mock, patch

from jobhawk import delivery, reports


ACCOUNT = "kite_1"
TO = "team+reports@paper.test"
SUBJECT = "Private title"
BODY = "One private line.\nDeuxième ligne."
DOC = "doc_-" + "x" * 39
TAB = "Kite's jobs"
REPORT = dict(run_id="demo", checked_at="2030-01-01T00:00:00Z", mode="review",
              jobs=[dict(status="manual", title="=1+2", company="@Paper", attachment="private")],
              errors=[], recommendations=[], coverage={})
GMAIL = {"id": "abc123", "threadId": "def456", "labelIds": ["SENT"]}
OUTLOOK = {"message": "Email sent successfully."}
UPDATES = {"spreadsheetId": DOC, "updatedRange": "'Kite''s jobs'!A5:O6",
           "updatedRows": 2, "updatedColumns": 15, "updatedCells": 30}
SHEET = {"spreadsheetId": DOC, "updates": UPDATES}
DELIVERIES = (
    (reports.email, (ACCOUNT, "gmail", TO, SUBJECT, BODY), GMAIL),
    (reports.email, (ACCOUNT, "outlook", TO, SUBJECT, BODY), OUTLOOK),
    (reports.sheet, (ACCOUNT, DOC, TAB, REPORT), SHEET),
)


def reply(data, **fields):
    return json.dumps(dict({"successful": True, "error": None, "logId": "test", "data": data}, **fields)).encode()


def mail(service="gmail"):
    return reports.email(ACCOUNT, service, TO, SUBJECT, BODY)


def append():
    return reports.sheet(ACCOUNT, DOC, TAB, REPORT)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.exe = str(self.home / ("composio.exe" if os.name == "nt" else "composio"))
        self.which = self.enterContext(patch("shutil.which", return_value=self.exe))
        self.popen = subprocess.Popen
        self.launch = self.enterContext(patch("subprocess.Popen"))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))

    def tearDown(self):
        self.assertEqual(self.out.getvalue() + self.err.getvalue(), "")

    def prepare(self, response, code=0):
        self.launch.reset_mock()
        self.child = Mock(stdout=BytesIO(response))
        self.child.stdin.write.side_effect = len
        self.child.wait.return_value = code
        self.launch.return_value = self.child

    def test_guard_sees_revocation_during_executable_resolution(self):
        def resolve(name):
            nonlocal approved
            self.assertEqual(name, "composio")
            approved = False
            return self.exe

        self.which.side_effect = resolve
        for action, args, receipt in DELIVERIES:
            with self.subTest(destination=args[1]):
                approved = True
                guard = Mock(side_effect=lambda: nullcontext(approved))
                self.prepare(reply(receipt))
                self.assertIs(action(*args, guard=guard), False)
                self.assertFalse(approved)
                guard.assert_called_once_with()
                self.launch.assert_not_called()

    def test_guard_requires_literal_true_before_exchange(self):
        with patch("jobhawk.delivery._exchange") as exchange:
            for action, args, _ in DELIVERIES:
                for decision in (False, None, 1, "yes"):
                    with self.subTest(destination=args[1], decision=decision):
                        self.assertIs(action(*args, guard=lambda: nullcontext(decision)), False)
            exchange.assert_not_called()
        self.launch.assert_not_called()

    def test_guard_holds_lock_from_launch_through_exchange_cleanup(self):
        lock = Lock()

        @contextmanager
        def guard():
            environment.assert_called_once()
            self.assertTrue(lock.acquire(blocking=False))
            try:
                yield True
                self.assertTrue(self.child.stdout.closed)
            finally:
                lock.release()

        def launch(*args, **kwargs):
            self.assertTrue(lock.locked())
            return self.child

        self.launch.side_effect = launch
        for action, args, receipt in DELIVERIES:
            with self.subTest(destination=args[1]), patch(
                    "jobhawk.delivery._environment", wraps=delivery._environment) as environment:
                self.prepare(reply(receipt))
                self.assertIs(action(*args, guard=guard), True)
                self.launch.assert_called_once()
                self.assertFalse(lock.locked())

    def test_no_guard_keeps_original_helper_calls(self):
        with patch("jobhawk.delivery._request", return_value=GMAIL) as request:
            self.assertIs(mail(), True)
            self.assertEqual(request.call_args.kwargs, {})
        with patch("jobhawk.reports._append", wraps=delivery._append) as write, \
                patch("jobhawk.delivery._request", return_value=SHEET) as request:
            self.assertIs(append(), True)
            write.assert_called_once_with(ACCOUNT, DOC, TAB, reports.rows(REPORT))
            self.assertEqual(request.call_args.kwargs, {})

    def test_one_exact_request_through_isolated_fake_cli(self):
        # Run a Python fixture even on Windows. Never resolve or start an installed CLI.
        program = self.home / "fixture.py"
        program.write_text("""
import json, os, pathlib, sys
home = pathlib.Path(os.environ['HOME'])
history = pathlib.Path(os.environ['COMPOSIO_SESSION_DIR'])
assert history.is_file()
assert os.environ['COMPOSIO_CLI_TELEMETRY_DISABLED'] == '1'
assert os.environ.get('COMPOSIO_TOOL_DEBUG') != '1'
payload = json.loads(sys.stdin.buffer.read(1048577))
(home / 'payload').write_text(json.dumps(payload), encoding='ascii')
sys.stderr.write('private diagnostics')
sys.stdout.buffer.write((home / 'response').read_bytes())
""", encoding="utf-8")
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "COMPOSIO_TOOL_DEBUG": "1"}
        if os.name == "nt":
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

        def fake(argv, **options):
            self.assertIs(options["shell"], False)
            self.assertEqual(options["stderr"], subprocess.DEVNULL)
            self.assertEqual(options["stdin"], subprocess.PIPE)
            self.assertEqual(options["stdout"], subprocess.PIPE)
            return self.popen([sys.executable, "-I", "-S", str(program)], **options)

        self.launch.side_effect = fake
        base = dict(user_id="me", subject=SUBJECT, body=BODY, is_html=False)
        cases = [
            (mail, "GMAIL_SEND_EMAIL", GMAIL, dict(base, recipient_email=TO, include_signature=False)),
            (lambda: mail("outlook"), "OUTLOOK_SEND_EMAIL", OUTLOOK,
             dict(base, to=TO, save_to_sent_items=True)),
            (append, "GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND", SHEET,
             dict(spreadsheetId=DOC, range="'Kite''s jobs'!A:O", majorDimension="ROWS",
                  insertDataOption="INSERT_ROWS", valueInputOption="RAW",
                  includeValuesInResponse=False, values=reports.rows(REPORT))),
        ]
        with patch.dict(os.environ, env, clear=True):
            for operation, slug, receipt, expected in cases:
                with self.subTest(slug=slug):
                    (self.home / "response").write_bytes(reply(receipt))
                    self.launch.reset_mock()
                    self.assertIs(operation(), True)
                    self.launch.assert_called_once()
                    self.assertEqual(self.launch.call_args.args, (
                        [self.exe, "execute", slug, "--account", ACCOUNT, "-d", "-"],))
                    self.assertFalse(Path(self.launch.call_args.kwargs["env"]["COMPOSIO_SESSION_DIR"]).exists())
                    sent = json.loads((self.home / "payload").read_bytes())
                    self.assertEqual(sent, expected)
                    if operation is append:
                        self.assertEqual(sent["values"][1][:3], ["manual", "@Paper", "=1+2"])
                        self.assertNotIn("private", json.dumps(sent))

    def test_validate_offline_and_refuse_all_bad_configurations_before_cli_lookup(self):
        for service in ("gmail", "outlook"):
            self.assertIsNone(reports.validate_email(ACCOUNT, service, TO))
        self.assertIsNone(reports.validate_sheet(ACCOUNT, DOC, TAB))
        self.assertIsNone(reports.validate_sheet(ACCOUNT, "x" * 30, "Équipe 23"))
        bad_accounts = (None, [], "", "-a", "instant_account", "INSTANT_ACCOUNT", "a.b", "a@b.test",
                        "a/b", " a", "a\n", "a b", "a" * 65)
        bad_mail = [(a, "gmail", TO) for a in bad_accounts]
        bad_mail.extend((ACCOUNT, s, TO) for s in (None, [], "Gmail", "smtp", "gmail\n"))
        bad_mail.extend((ACCOUNT, "outlook", to) for to in (
            None, [], "", "me", "Team <a@b.test>", "a@b.test,b@c.test", "a@b.test;b@c.test",
            "a@b.test\nBcc: c@d.test", "a@b.test ", "a@b.test\n", "ü@a.test", "a@b", "a@-b.test",
            "a@b-.test", "a..b@c.test", "a.@b.test", "a@b.c.test/path", "a@b.123", "a" * 65 + "@x.test"))
        for config in bad_mail:
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    reports.validate_email(*config)
                self.assertIs(reports.email(*config, SUBJECT, BODY), False)
        bad_sheets = [(a, DOC, TAB) for a in bad_accounts]
        bad_sheets.extend((ACCOUNT, doc, TAB) for doc in ([], None, "x" * 29, DOC + "\n", DOC + "/", "x" * 129))
        bad_sheets.extend((ACCOUNT, DOC, tab) for tab in (
            [], None, "", " ", " jobs", "jobs ", "Jobs\n", "a!A1", "'tab'", "[]", "x:y", "a/b",
            "a\\b", "*", "?", "a\u202eb", "a" * 101))
        for config in bad_sheets:
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    reports.validate_sheet(*config)
                self.assertIs(reports.sheet(*config, REPORT), False)
        self.which.assert_not_called()
        self.launch.assert_not_called()

    def test_content_and_request_limits_before_disclosure(self):
        for subject in ("", " ", ["private"], None, "a\rBcc", "a\nBcc", "\x00", "\u2028", "a" * 256):
            self.assertIs(reports.email(ACCOUNT, "gmail", TO, subject, BODY), False)
        for body in ("", " ", {}, None, "a\x00", "\ud800", "a" * 65537):
            self.assertIs(reports.email(ACCOUNT, "outlook", TO, SUBJECT, body), False)
        for report in (None, {}, dict(REPORT, jobs=[dict(status="unknown")]),
                       dict(REPORT, jobs=[dict(status="held", reason="a" * 30000)] * 36)):
            self.assertIs(reports.sheet(ACCOUNT, DOC, TAB, report), False)
        self.which.assert_not_called()
        self.launch.assert_not_called()

    def test_unsafe_or_missing_cli_never_launches(self):
        for name in (None, "composio", "./composio", self.exe + ".CmD", self.exe + ".bat"):
            self.which.return_value = name
            self.assertIs(mail(), False)
            self.assertIs(append(), False)
        self.which.side_effect = FileNotFoundError("private")
        self.assertIs(mail(), False)
        self.launch.assert_not_called()

    def test_no_ambiguous_receipt_or_retry(self):
        for output in (
            b"", b"private", b"\xff", b"[]", b"[" * 2000 + b"]" * 2000,
            b'{"successful":false,"successful":true,"data":{"id":"abc"}}',
            b'{"successful":true,"data":{"id":"abc","extra":NaN}}', b'{"data":{"id":"abc"}}',
            reply({}), reply(None), reply([]), reply(GMAIL, successful=1), reply(GMAIL, successful="true"),
            reply(GMAIL, successful=False), reply(GMAIL, success=False), reply(GMAIL, status_code=400),
            reply(GMAIL, error="private"), reply(GMAIL, retry="check-first"), reply(GMAIL, dryRun=True),
            reply(GMAIL, account="unknown"), reply(GMAIL, slug="OTHER"), reply(GMAIL, storedInFile=True),
            reply(GMAIL, logId={"error": "private"}), reply(dict(GMAIL, threadId={"error": "private"})),
            reply(dict(GMAIL, labelIds=["SENT", None])), reply(dict(GMAIL, labelIds=["SENT", "TRASH"])),
            reply(dict(GMAIL, errors=["private"])), reply(dict(GMAIL, successful=False)),
            reply(dict(GMAIL, status="failed")), reply(dict(GMAIL, recipient_email="else@kite.test")),
            reply(dict(GMAIL, labelIds=["DRAFT"])), reply(dict(GMAIL, id="")), reply(dict(GMAIL, id=True)),
            reply(dict(GMAIL, data={"error": "private"})), reply(dict(GMAIL, error="private")),
            reply(OUTLOOK), reply(SHEET), reply(GMAIL) + b" private",
        ):
            with self.subTest(output=output[:80]):
                self.prepare(output)
                self.assertIs(mail(), False)
                self.launch.assert_called_once()
        for receipt in ({}, GMAIL, {"message": "Email not sent successfully."}, {"message": "queued"},
                        dict(OUTLOOK, status="failed"), dict(OUTLOOK, sent=False), dict(OUTLOOK, to="x@kite.test")):
            self.prepare(reply(receipt))
            self.assertIs(mail("outlook"), False)
            self.launch.assert_called_once()
        for code in (1, 75, -1):
            self.prepare(reply(GMAIL), code)
            self.assertIs(mail(), False)
            self.launch.assert_called_once()
        self.prepare(b"")
        self.launch.side_effect = OSError("private")
        self.assertIs(append(), False)
        self.launch.assert_called_once()

    def test_only_unambiguous_provider_receipts_inside_a_single_wrapper(self):
        for operation, data in ((mail, GMAIL), (lambda: mail("outlook"), OUTLOOK), (append, SHEET)):
            for key in ("response_data", "data"):
                self.prepare(reply({key: data}))
                self.assertIs(operation(), True)
                for extra in ({"status": "failed"}, {"successful": False}, {"error": "private"},
                              {"id": "conflict"}, {"updates": UPDATES}):
                    self.prepare(reply({key: data, **extra}))
                    self.assertIs(operation(), False)

    def test_append_checks_document_range_and_write_counts(self):
        bad = [None, {}, {"updates": UPDATES}, dict(SHEET, spreadsheetId=DOC + "a"), dict(SHEET, updates={}),
               dict(SHEET, tableRange="Other!A1:O4"), dict(SHEET, tableRange={"error": "private"})]
        for key, value in (("spreadsheetId", DOC + "a"), ("updatedColumns", 14), ("updatedCells", 29),
                           ("updatedRows", 1), ("updatedRows", 2.0), ("error", "private"),
                           ("updatedRange", "Other!A5:O6"), ("updatedRange", "'Kite''s jobs'!B5:P6"),
                           ("updatedRange", "'Kite''s jobs'!A1:O6"), ("updatedRange", "'Kite''s jobs'!A5:N6")):
            bad.append(dict(SHEET, updates={**UPDATES, key: value}))
        for receipt in bad:
            self.prepare(reply(receipt))
            self.assertIs(append(), False)
            self.launch.assert_called_once()
        self.prepare(reply(dict(SHEET, updates=dict(UPDATES, updatedRange="Jobs!A10:O11"))))
        self.assertIs(reports.sheet(ACCOUNT, DOC, "Jobs", REPORT), True)

    def test_short_write_transfers_the_remainder_only_and_io_timeout_stops_once(self):
        self.prepare(reply(GMAIL))
        self.child.stdin.write.side_effect = lambda buf: min(len(buf), 12)
        self.assertIs(mail(), True)
        sent = b"".join(call.args[0][:12] for call in self.child.stdin.write.call_args_list)
        self.assertEqual(json.loads(sent), dict(subject=SUBJECT, body=BODY, is_html=False, user_id="me",
                                              recipient_email=TO, include_signature=False))
        self.launch.assert_called_once()
        self.prepare(reply(GMAIL))
        with patch("jobhawk.delivery.monotonic", side_effect=[0, 0, 31]):
            self.assertIs(mail(), False)
        self.launch.assert_called_once()
        self.child.kill.assert_called_once()
        self.child.wait.assert_called_once_with(timeout=2)

    def test_response_budget_timeout_and_pipe_failures_are_bounded(self):
        self.prepare(reply(GMAIL).ljust(65537, b" "))
        self.assertIs(mail(), False)
        self.child.kill.assert_called_once()
        self.child.wait.assert_called_once()
        self.assertTrue(self.child.stdout.closed)
        self.prepare(reply(GMAIL))
        self.child.wait.side_effect = [subprocess.TimeoutExpired("fake", 30), -1]
        self.assertIs(mail(), False)
        self.launch.assert_called_once()
        self.child.kill.assert_called_once()
        self.assertEqual(len(self.child.wait.call_args_list), 2)
        for call in self.child.wait.call_args_list:
            self.assertTrue(0 < call.kwargs["timeout"] <= 30)
        for failure in (BrokenPipeError("private"), 0):
            self.prepare(reply(GMAIL))
            self.child.stdin.write.side_effect = [failure]
            self.assertIs(mail(), False)
            self.launch.assert_called_once()
            self.child.kill.assert_called_once()
            self.assertTrue(self.child.stdout.closed)

    def test_interrupt_during_wait_survives_reap_timeout_without_retry(self):
        for action, args, receipt in DELIVERIES:
            with self.subTest(destination=args[1]):
                self.prepare(reply(receipt))
                stop = KeyboardInterrupt()
                self.child.wait.side_effect = [stop, subprocess.TimeoutExpired("fictional", 2)]
                with self.assertRaises(KeyboardInterrupt) as raised:
                    action(*args)
                self.assertIs(raised.exception, stop)
                self.launch.assert_called_once()
                self.child.kill.assert_called_once_with()
                self.assertEqual(self.child.wait.call_count, 2)
                self.child.wait.assert_called_with(timeout=2)
                self.child.stdin.close.assert_called()
                self.assertTrue(self.child.stdout.closed)

    def test_interrupt_during_join_attempts_all_cleanup_despite_failures(self):
        self.prepare(reply(GMAIL))
        stop = KeyboardInterrupt()
        self.child.kill.side_effect = OSError("fictional kill failure")
        self.child.stdin.close.side_effect = OSError("fictional close failure")
        with patch("jobhawk.delivery.Thread") as thread:
            worker = thread.return_value
            worker.is_alive.return_value = True
            worker.join.side_effect = [stop, RuntimeError("fictional join failure")]
            with self.assertRaises(KeyboardInterrupt) as raised:
                mail()
        self.assertIs(raised.exception, stop)
        self.launch.assert_called_once()
        self.child.kill.assert_called_once_with()
        self.child.wait.assert_called_once_with(timeout=2)
        self.assertEqual(worker.join.call_count, 2)
        worker.join.assert_called_with(timeout=1)
        self.child.stdin.close.assert_called_once_with()
        self.assertTrue(self.child.stdout.closed)

    def test_interrupt_in_cleanup_overrides_send_failure_and_close_error(self):
        self.prepare(reply(GMAIL))
        stop = KeyboardInterrupt()
        self.child.wait.side_effect = [subprocess.TimeoutExpired("fictional", 30), stop]
        self.child.stdin.close.side_effect = [None, OSError("fictional close failure")]
        with self.assertRaises(KeyboardInterrupt) as raised:
            mail()
        self.assertIs(raised.exception, stop)
        self.launch.assert_called_once()
        self.assertTrue(self.child.stdout.closed)

    def test_interrupt_survives_guard_cleanup_failure(self):
        @contextmanager
        def guard():
            try:
                yield True
            finally:
                raise RuntimeError("fictional release failure")

        self.prepare(reply(GMAIL))
        stop = KeyboardInterrupt()
        self.child.wait.side_effect = [stop, -1]
        with self.assertRaises(KeyboardInterrupt) as raised:
            reports.email(ACCOUNT, "gmail", TO, SUBJECT, BODY, guard=guard)
        self.assertIs(raised.exception, stop)
        self.launch.assert_called_once()
        self.assertTrue(self.child.stdout.closed)

    def test_interrupt_survives_directory_cleanup_failure(self):
        @contextmanager
        def directory():
            with TemporaryDirectory() as folder:
                try:
                    yield folder
                finally:
                    raise OSError("fictional directory cleanup failure")

        self.prepare(reply(SHEET))
        stop = KeyboardInterrupt()
        self.child.wait.side_effect = [stop, -1]
        with patch("jobhawk.delivery.TemporaryDirectory", directory), self.assertRaises(KeyboardInterrupt) as raised:
            append()
        self.assertIs(raised.exception, stop)
        self.launch.assert_called_once()

    def test_close_failure_still_closes_other_stream_and_fails_delivery(self):
        self.prepare(reply(GMAIL))
        self.child.stdin.close.side_effect = [None, OSError("fictional close failure")]
        self.assertIs(mail(), False)
        self.launch.assert_called_once()
        self.assertTrue(self.child.stdout.closed)
