"""Exercise both consent prompts and the submission boundary with a fictional form."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import ANY, Mock, call, patch

from jobhawk import approval


URL = "https://jobs.lever.co/sun/12345678-abcd-4321-9000-123456789abc"
FILL = "FILL sun"
SUBMIT = "SUBMIT sun abc12345"
CONTACTS = {"name": "Pat Example", "email": "pat@example.test", "phone": "555-0100"}
FILE = {"name": "pat.pdf", "mimeType": "application/pdf", "buffer": b"file-secrets"}
STATE = {"missing": [], "fields": {"question": "answer-secrets"}, "step": 1}


class Terminal(StringIO):
    def isatty(self):
        return True


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.history = Path(self.enterContext(tempfile.TemporaryDirectory())) / "attempts"
        self.nonce = self.enterContext(patch("secrets.token_hex", return_value="abc12345"))
        self.form = Mock()
        self.form.snapshot.return_value = STATE
        self.form.submit.return_value = True
        self.recheck = Mock(return_value=True)
        self.open_form = Mock(side_effect=self.browser)

    @contextmanager
    def browser(self, url, title):
        yield self.form

    def invoke(self, *answers, code=2, stdin=True, stdout=True, **changes):
        source, output = Terminal(), Terminal()
        source.isatty = lambda: stdin
        output.isatty = lambda: stdout
        source.readline = Mock(side_effect=[a + "\n" if isinstance(a, str) else a
                                           for a in answers] + [""])
        args = dict(slug="sun", title="Analyst", url=URL, contacts=CONTACTS.copy(),
                    attachment=FILE.copy(), open_form=self.open_form, recheck=self.recheck,
                    history_dir=self.history)
        with patch("sys.stdin", source), redirect_stdout(output), redirect_stderr(StringIO()) as err:
            result = approval.run(**(args | changes))
        text = output.getvalue()
        self.assertEqual(result, code, text)
        self.assertEqual(err.getvalue(), "")
        for secret in ("file-secrets", "answer-secrets", "error-secrets", "label-secrets"):
            self.assertNotIn(secret, text)
        return text

    def test_preview_and_exact_order_through_confirmation(self):
        events = Mock()
        for name, mock in [("browser", self.open_form), ("form", self.form),
                           ("nonce", self.nonce), ("recheck", self.recheck)]:
            events.attach_mock(mock, name)
        markers = []

        def submit(snapshot, *, still_authorized):
            self.assertTrue(callable(still_authorized))
            self.assertIs(still_authorized(), True)
            markers.extend(self.history.glob("*.attempt"))
            return True

        self.form.submit.side_effect = submit
        text = self.invoke(FILL, "REVIEW", SUBMIT, code=0)
        self.assertEqual(events.mock_calls, [
            call.browser(URL, "Analyst"), call.recheck(), call.form.fill(CONTACTS, FILE),
            call.form.snapshot(), call.nonce(ANY), call.recheck(), call.form.snapshot(),
            call.form.submit(STATE, still_authorized=ANY),
        ])
        preview, after = text.split(FILL)
        for value in (URL, "Analyst", *CONTACTS.values(), FILE["name"], "12 bytes", "may receive"):
            self.assertIn(value, preview)
        self.assertIn("browser", after.split(SUBMIT)[0])
        self.assertIn("confirmed", after.split(SUBMIT)[1].lower())
        marker, = markers
        self.assertCountEqual(self.history.iterdir(), [marker, self.history / "ledger.sqlite3"])
        self.assertEqual(marker.read_bytes(), b"")
        self.assertEqual(marker.name, sha256(URL.encode()).hexdigest() + ".attempt")
        self.invoke(FILL, "", SUBMIT, title="Renamed role")
        self.open_form.assert_called_once()
        self.form.submit.assert_called_once()

    def test_preview_escapes_controls_and_preserves_approved_values(self):
        contacts = {"name": "Pat\x1b[2J\nTest", "email": "pat@example.test"}
        attachment = dict(FILE, name="pat\r.pdf")
        title = "Analyst\u202e\t"
        text = self.invoke(FILL, "", SUBMIT, code=0, title=title,
                           contacts=contacts, attachment=attachment)
        for value in (contacts["name"], attachment["name"], title):
            self.assertIn(ascii(value), text)
            self.assertNotIn(value, text)
        self.form.fill.assert_called_once_with(contacts, attachment)
        self.open_form.assert_called_once_with(URL, title)

    def test_noninteractive_and_ambiguous_inputs_stop_before_preview(self):
        for changes in ({"stdin": False}, {"stdout": False}, {"slug": "other"}, {"title": " "},
                        {"url": URL + "/apply"}, {"url": URL + "?private"}, {"url": URL.upper()},
                        {"url": URL.replace("lever.co", "example.test")}, {"slug": "sun\n"},
                        {"contacts": dict(CONTACTS, extra="hidden")}, {"attachment": dict(FILE, buffer=b"")},
                        {"attachment": dict(FILE, buffer="wrong type")}):
            with self.subTest(changes=changes):
                text = self.invoke(FILL, "", SUBMIT, **changes)
                self.assertNotIn(CONTACTS["email"], text)
        self.open_form.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_no_defaults_or_retries_at_any_prompt(self):
        for answer in ("", "yes", "fill sun", "FILL sun ", "FILL other", SUBMIT, EOFError, KeyboardInterrupt):
            self.invoke(answer, FILL, "", SUBMIT)
        self.invoke()
        self.open_form.assert_not_called()
        self.recheck.assert_not_called()
        for answer in ("review", " ", SUBMIT, EOFError, KeyboardInterrupt):
            self.recheck.reset_mock()
            self.invoke(FILL, answer, "", SUBMIT)
            self.recheck.assert_called_once_with()
        self.form.snapshot.assert_not_called()
        self.nonce.assert_not_called()
        for answer in ("", "yes", "SUBMIT sun", SUBMIT.lower(), SUBMIT + " ", "SUBMIT sun ABC12345",
                       "SUBMIT other abc12345", EOFError, KeyboardInterrupt):
            self.recheck.reset_mock()
            self.invoke(FILL, "", answer, SUBMIT)
            self.recheck.assert_called_once_with()
        self.form.submit.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_nonce_is_new_for_each_review(self):
        self.nonce.side_effect = ["abc12345", "def67890"]
        self.assertIn(SUBMIT, self.invoke(FILL, "", ""))
        self.assertIn("SUBMIT sun def67890", self.invoke(FILL, "", SUBMIT))
        self.form.submit.assert_not_called()

    def test_incomplete_or_unreadable_state_never_offers_submit(self):
        for state in (dict(STATE, missing=["label-secrets"]), dict(STATE, missing=None),
                      {"fields": {}}, {"missing": []}, None):
            self.form.snapshot.return_value = state
            self.assertNotIn(SUBMIT, self.invoke(FILL, "", SUBMIT))
        self.nonce.assert_not_called()
        self.form.submit.assert_not_called()

    def test_listing_changed_during_fill_prompt_blocks_disclosure(self):
        listing = dict(title="Analyst", url=URL, location="Remote")
        preview = listing.copy()
        self.recheck.side_effect = lambda: listing == preview
        ask = approval._ask

        def answer(prompt, *choices):
            if FILL in choices:
                listing["location"] = "On site"
            return ask(prompt, *choices)

        with patch.object(approval, "_ask", side_effect=answer):
            self.invoke(FILL, "", SUBMIT)
        self.open_form.assert_called_once_with(URL, "Analyst")
        self.recheck.assert_called_once_with()
        self.form.fill.assert_not_called()
        self.form.submit.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_fill_requires_explicit_recheck_success(self):
        for value in (False, None, 1):
            self.recheck.return_value = value
            self.invoke(FILL, "", SUBMIT)
        self.form.fill.assert_not_called()
        self.form.submit.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_recheck_must_confirm_same_role_and_identical_state(self):
        for value in (False, None, 1):
            self.recheck.side_effect = [True, value]
            self.assertIn(SUBMIT, self.invoke(FILL, "", SUBMIT))
        self.recheck.side_effect = None
        for changed in (dict(STATE, fields={"question": "edited"}), dict(STATE, step=2),
                        dict(STATE, missing=["label-secrets"])):
            self.form.snapshot.side_effect = [STATE, changed]
            self.invoke(FILL, "", SUBMIT)
        self.form.snapshot.side_effect = None
        state = dict(STATE, fields=STATE["fields"].copy())
        self.form.snapshot.return_value = state

        def edit_in_place():
            if self.recheck.call_count == 2:
                state["fields"]["question"] = "edited"
            return True

        self.recheck.reset_mock()
        self.recheck.side_effect = edit_in_place
        self.invoke(FILL, "", SUBMIT)
        self.assertEqual(state["fields"]["question"], "edited")
        self.form.submit.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_competing_run_after_preflight_only_one_can_submit(self):
        def compete():
            if self.recheck.call_count == 2:
                self.invoke(FILL, "", SUBMIT, code=0, recheck=lambda: True)
            return True

        self.recheck.side_effect = compete
        self.invoke(FILL, "", SUBMIT)
        self.assertEqual(self.form.fill.call_count, 2)
        self.form.submit.assert_called_once_with(STATE, still_authorized=ANY)
        self.assertTrue(callable(self.form.submit.call_args.kwargs["still_authorized"]))

    def test_attempt_while_browser_opens_blocks_fill(self):
        @contextmanager
        def slow_open(url, title):
            self.invoke(FILL, "", SUBMIT, code=0)
            yield self.form

        self.invoke(FILL, "", SUBMIT, open_form=slow_open)
        self.form.fill.assert_called_once_with(CONTACTS, FILE)
        self.form.submit.assert_called_once_with(STATE, still_authorized=ANY)
        self.assertTrue(callable(self.form.submit.call_args.kwargs["still_authorized"]))

    def test_attempt_during_pre_fill_recheck_blocks_fill_and_submission(self):
        marker = self.history / (sha256(URL.encode()).hexdigest() + ".attempt")

        def compete():
            if self.recheck.call_count == 1:
                self.assertTrue(approval._claim(marker))
            return True

        self.recheck.side_effect = compete
        text = self.invoke(FILL, "", SUBMIT)
        self.form.fill.assert_not_called()
        self.form.submit.assert_not_called()
        self.recheck.assert_called_once_with()
        self.assertIn("already recorded", text)

    def test_history_allows_a_different_job_but_blocks_slug_case_aliases(self):
        self.invoke(FILL, "", SUBMIT, code=0)
        self.invoke("FILL Sun", slug="Sun", url=URL.replace("sun", "Sun"))
        self.open_form.assert_called_once()
        cooldown = self.invoke(FILL, "", SUBMIT, url=URL[:-1] + "d")
        self.assertIn("cooldown", cooldown)
        self.form.submit.assert_called_once()
        self.invoke("FILL west", "", "SUBMIT west abc12345", slug="west",
                    url=URL[:-1].replace("/sun/", "/west/") + "d", code=0)
        self.assertEqual(self.form.submit.call_count, 2)

    def test_pre_submit_failures_never_expose_details_or_click(self):
        self.recheck.side_effect = [True, RuntimeError("error-secrets")]
        self.assertIn(SUBMIT, self.invoke(FILL, "", SUBMIT, code=1))
        self.recheck.side_effect = None
        for operation in (self.form.fill, self.form.snapshot, self.recheck, self.open_form):
            operation.side_effect = RuntimeError("error-secrets")
            self.invoke(FILL, "", SUBMIT, code=1)
            operation.side_effect = None
        self.form.submit.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_uncertain_attempt_blocks_reentry_even_on_interrupt(self):
        for index, value in enumerate((False, None, 1, TimeoutError("error-secrets"), KeyboardInterrupt)):
            with self.subTest(value=value):
                history = self.history / str(index)
                self.form.submit.side_effect = [value]
                text = self.invoke(FILL, "", SUBMIT, code=1, history_dir=history)
                self.assertIn("unconfirmed", text.lower())
                self.invoke(FILL, "", SUBMIT, history_dir=history)
                self.assertEqual(self.open_form.call_count, index + 1)
                self.assertEqual(self.form.submit.call_count, index + 1)

    def test_marker_failure_prevents_click(self):
        sync = os.fsync
        failures = []

        def fail_file_sync(fd):
            # The application log may need a directory sync before the marker is created.
            if stat.S_ISREG(os.fstat(fd).st_mode):
                failures.append(fd)
                raise OSError("error-secrets")
            sync(fd)

        with patch("os.fsync", side_effect=fail_file_sync):
            self.invoke(FILL, "", SUBMIT, code=1)
        self.assertEqual(len(failures), 1)
        self.form.submit.assert_not_called()
        self.assertIn("already recorded", self.invoke(FILL, "", SUBMIT))
        self.form.submit.assert_not_called()

    def test_unreadable_log_blocks_before_browser_or_preview(self):
        self.history.mkdir()
        (self.history / "ledger.sqlite3").write_bytes(b"broken journal")
        text = self.invoke(FILL, "", SUBMIT)
        self.assertIn("journal", text)
        self.assertNotIn(CONTACTS["email"], text)
        self.open_form.assert_not_called()
        self.form.submit.assert_not_called()

    def test_cleanup_interruption_keeps_confirmation_and_marker(self):
        @contextmanager
        def interrupted_close(url, title):
            yield self.form
            raise KeyboardInterrupt

        text = self.invoke(FILL, "", SUBMIT, code=1, open_form=interrupted_close)
        self.assertIn("Submission confirmed", text)
        self.invoke(FILL, "", SUBMIT)
        self.form.submit.assert_called_once()
