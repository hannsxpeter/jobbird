"""Recurring submissions stay on one fictional posting, with no terminal or live I/O."""

from contextlib import contextmanager, nullcontext, redirect_stdout
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from jobhawk import apply, approval, boards, engine, ledger, lever
from test_browser import DETAILS, RESUME, STYLED
from test_submissions import BIO, BODY, TITLE, URL, listing


TEXT = TITLE + "\n" + BIO
ROW = listing(URL)
TARGET = URL + "/apply"
HTML = STYLED.replace("Fictional Designer", TITLE)
RECEIPT = "<h2>Application submitted!</h2>"


class RecurringCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.fetch = self.enterContext(patch.object(boards, "_fetch_json", return_value=[ROW]))
        self.allowed = Mock(return_value=True)
        self.ask = self.enterContext(patch.object(approval, "_ask", side_effect=AssertionError))

    def submit(self, expected="held", **changes):
        options = dict(url=URL, text=TEXT, contacts=DETAILS, attachment=RESUME,
                       role=TITLE.lower(), location="Remote", allowed=self.allowed)
        with redirect_stdout(StringIO()) as out:
            status, reason = engine.submit(**(options | changes))
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(status, expected, reason)
        self.assertIsInstance(reason, str)
        self.assertTrue(reason.strip())
        for secret in ("private", "example@", "Fictional", URL, "example.pdf", str(self.root)):
            self.assertNotIn(secret, reason)
        self.ask.assert_not_called()
        return reason


class AdapterTests(RecurringCase):
    def setUp(self):
        super().setUp()
        self.form = Mock()
        self.form.snapshot.return_value = {"missing": [], "fields": ["fictional"]}
        self.form.submit.return_value = True
        self.open = self.enterContext(patch.object(lever, "open_form", return_value=nullcontext(self.form)))

    def test_literal_authorization_and_valid_single_scope_required_before_board_access(self):
        for value in (False, 1, None, "approved", RuntimeError("private")):
            with self.subTest(value=value):
                self.submit(allowed=Mock(side_effect=[value]))
        for changes in (dict(allowed=None), dict(role=""), dict(location=" "),
                        *(dict(days=n) for n in (0, -1, 366, True, 1.0, "1", None)),
                        dict(url=TARGET), dict(url=URL + "?private"),
                        dict(url=URL.replace("jobs.lever.co", "jobs.ashbyhq.com")),
                        dict(contacts=DETAILS | {"answers": "private"}), dict(contacts={}),
                        dict(contacts=DETAILS | {"email": "invalid"}), dict(text=""),
                        *(dict(attachment=RESUME | bad) for bad in
                          ({"buffer": b""}, {"name": "../private.pdf"}, {"name": "resume.docx"},
                           {"mimeType": "text/html"}, {"buffer": b"x" * (5 * 1024 * 1024 + 1)}))):
            with self.subTest(keys=list(changes)):
                self.submit(**changes)
        self.fetch.assert_not_called()
        self.open.assert_not_called()
        self.assertFalse(apply._folder().exists())

    def test_one_day_grant_reaches_the_application_history(self):
        with patch.object(ledger, "reserve", wraps=ledger.reserve) as reserve:
            self.submit("submitted", days=1)
        reserve.assert_called_once_with(apply._folder(), URL, mode="auto", days=1, company=None, with_row=True)
        self.submit(days=1)
        self.form.submit.assert_called_once()

    def test_exact_fresh_role_location_and_public_identity_required(self):
        for changes in (dict(role="Analyst"), dict(role="Senior Data Analyst"),
                        dict(location="Remote / Example City"), dict(text=BIO)):
            with self.subTest(changes=changes):
                self.submit(**changes)
        for change in (dict(hostedUrl=URL + "?private"), dict(hostedUrl=TARGET),
                       dict(hostedUrl=URL.replace("fictional", "other")), dict(id="different"),
                       dict(categories={}), dict(categories={"location": "Remote / Example City"}),
                       dict(text="Senior " + TITLE)):
            with self.subTest(change=change):
                self.fetch.return_value = [ROW | change]
                self.submit()
        self.open.assert_not_called()

    def test_posting_holds_and_board_errors_are_silent(self):
        with patch.object(apply, "_eligible", wraps=apply._eligible) as eligible:
            for phrase in ("Degree required.", "By applying you agree to our terms.",
                           "Cover letter required.", "Apply by email.", "This job is closed."):
                with self.subTest(phrase=phrase):
                    self.fetch.return_value = [ROW | {"descriptionPlain": BODY + " " + phrase}]
                    self.submit()
            self.fetch.side_effect = boards.BoardError("private")
            self.submit()
            self.assertEqual(eligible.call_args.kwargs, dict(auto=True, discovered=True))
        self.open.assert_not_called()

    def test_changes_on_either_recheck_stop_before_disclosure_or_claim(self):
        self.fetch.side_effect = [[ROW], [ROW | {"text": "Senior " + TITLE}]]
        self.submit()
        self.open.assert_called_once_with(URL, TITLE, headless=True)
        self.form.fill_auto.assert_not_called()
        self.fetch.side_effect = [[ROW], [ROW], [ROW | {"categories": {"location": "Other"}}]]
        self.submit()
        self.form.fill_auto.assert_called_once_with(DETAILS, RESUME)
        self.fetch.side_effect = None
        self.form.snapshot.side_effect = [self.form.snapshot.return_value, {"fields": [], "missing": []}]
        self.submit()
        self.form.submit.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_revocations_on_each_board_read_block_the_next_sensitive_step(self):
        for index in range(3):
            with self.subTest(read=index):
                def revoke(*args):
                    self.allowed.return_value = 1
                    return [ROW]

                self.allowed.return_value = True
                replies = iter([lambda: [ROW]] * index + [revoke])
                self.fetch.side_effect = lambda *_: next(replies)()
                self.submit()
                if index == 0:
                    self.open.assert_not_called()
                if index <= 1:
                    self.form.fill_auto.assert_not_called()
                self.form.submit.assert_not_called()
                self.assertEqual(ledger.recent(apply._folder()), [])

    def test_revocation_after_claim_stops_before_click_and_keeps_attempt(self):
        claim = approval._claim

        def revoke(marker):
            self.allowed.side_effect = RuntimeError("private")
            return claim(marker)

        with patch.object(approval, "_claim", side_effect=revoke):
            self.submit()
        self.form.submit.assert_not_called()
        row, = ledger.recent(apply._folder())
        self.assertEqual((row["status"], row["mode"]), ("unconfirmed", "auto"))

    def test_existing_manual_company_attempt_prevents_fill(self):
        ledger.reserve(apply._folder(), URL[:-1] + "0", mode="manual")
        self.submit()
        self.fetch.assert_not_called()
        self.open.assert_not_called()

    def test_form_errors_before_dispatch_are_held_and_do_not_leak(self):
        for step in (self.open, self.form.fill_auto, self.form.snapshot):
            with self.subTest(step=step):
                step.side_effect = RuntimeError("private")
                self.submit()
                step.side_effect = None
        self.form.submit.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_only_a_verified_receipt_and_a_successful_history_update_count(self):
        for index, result in enumerate((None, 1, False, OSError("private"), True)):
            history = self.root / str(index)
            with self.subTest(receipt=result), patch.object(apply, "_folder", return_value=history):
                self.form.submit.side_effect = [result]
                with patch.object(ledger, "confirm", side_effect=ledger.Blocked("private")) as confirm:
                    self.submit("uncertain")
                    if result is True:
                        confirm.assert_called_once()
                    else:
                        confirm.assert_not_called()
                self.submit()
                row, = ledger.recent(history)
                self.assertEqual(row["status"], "unconfirmed")
                self.assertEqual(self.form.submit.call_count, index + 1)

    def assert_interrupted(self):
        with redirect_stdout(StringIO()) as out, self.assertRaises(KeyboardInterrupt) as caught:
            engine.submit(URL, TEXT, RESUME, DETAILS, allowed=self.allowed, role=TITLE, location="Remote")
        self.assertEqual(out.getvalue(), "")
        self.ask.assert_not_called()
        return caught.exception

    def test_interrupt_survives_browser_cleanup_failure_before_and_after_dispatch(self):
        @contextmanager
        def browser(*args, **kwargs):
            try:
                yield self.form
            finally:
                raise cleanup("fictional browser cleanup failed") from None

        self.open.side_effect = browser
        for stage, cleanup in (("fill", ledger.Blocked), ("dispatch", RuntimeError),
                               ("confirmation", ValueError)):
            history = self.root / stage
            with self.subTest(stage=stage), patch.object(apply, "_folder", return_value=history):
                interrupt = KeyboardInterrupt()
                self.open.reset_mock()
                self.form.reset_mock()
                self.form.fill_auto.side_effect = interrupt if stage == "fill" else None
                self.form.submit.side_effect = interrupt if stage == "dispatch" else None
                with patch.object(ledger, "confirm", side_effect=interrupt) as confirm:
                    self.assertIs(self.assert_interrupted(), interrupt)
                    if stage == "confirmation":
                        confirm.assert_called_once()
                    else:
                        confirm.assert_not_called()
                if stage == "fill":
                    self.form.submit.assert_not_called()
                    self.assertEqual(ledger.recent(history), [])
                else:
                    row, = ledger.recent(history)
                    self.assertEqual((row["job"], row["status"]), (ROW["id"], "unconfirmed"))
                    self.submit()
                    self.form.submit.assert_called_once()
                self.open.assert_called_once_with(URL, TITLE, headless=True)

    def test_interrupt_survives_nested_preflight_cleanup_and_history_block(self):
        def interrupted(*args):
            try:
                try:
                    raise interrupt
                finally:
                    raise RuntimeError("fictional cleanup failed")
            except RuntimeError:
                raise ledger.Blocked("private") from None

        for source in ("authorization", "history"):
            with self.subTest(source=source), patch.object(ledger, "check") as check:
                interrupt = KeyboardInterrupt()
                self.allowed.side_effect = interrupted if source == "authorization" else None
                check.side_effect = interrupted
                self.assertIs(self.assert_interrupted(), interrupt)
                if source == "authorization":
                    check.assert_not_called()
                else:
                    check.assert_called_once()
        self.fetch.assert_not_called()
        self.open.assert_not_called()

    def test_interrupt_survives_explicit_cause_with_cyclic_cleanup_context(self):
        interrupt = KeyboardInterrupt()
        failure = RuntimeError("private")
        failure.__context__ = failure
        failure.__cause__ = interrupt
        self.allowed.side_effect = failure
        self.assertIs(self.assert_interrupted(), interrupt)
        self.open.assert_not_called()

    def test_interrupt_before_dispatch_propagates_without_retry_or_claim(self):
        self.form.fill_auto.side_effect = KeyboardInterrupt
        self.assert_interrupted()
        self.open.assert_called_once_with(URL, TITLE, headless=True)
        self.form.fill_auto.assert_called_once_with(DETAILS, RESUME)
        self.form.submit.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_interrupt_during_dispatch_or_confirmation_propagates_and_pins_attempt(self):
        for stage in ("dispatch", "confirmation"):
            history = self.root / stage
            with self.subTest(stage=stage), patch.object(apply, "_folder", return_value=history):
                self.open.reset_mock()
                self.form.submit.reset_mock()
                self.form.submit.side_effect = KeyboardInterrupt if stage == "dispatch" else None
                with patch.object(ledger, "confirm", side_effect=KeyboardInterrupt) as confirm:
                    self.assert_interrupted()
                    if stage == "dispatch":
                        confirm.assert_not_called()
                    else:
                        confirm.assert_called_once()
                row, = ledger.recent(history)
                self.assertEqual((row["job"], row["mode"], row["status"]), (ROW["id"], "auto", "unconfirmed"))
                self.submit()
                self.open.assert_called_once_with(URL, TITLE, headless=True)
                self.form.submit.assert_called_once()

    def test_normal_auto_grants_never_open_noninteractive_route(self):
        grant = approval._Run([(URL, TITLE)], DETAILS, RESUME, 7, None)
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(approval.run(slug="fictional", title=TITLE, url=URL, contacts=DETAILS,
                                          attachment=RESUME, open_form=self.open, recheck=lambda: True,
                                          history_dir=self.root, grant=grant), 2)
        self.assertIn("interactive terminal", out.getvalue())
        self.open.assert_not_called()

    def test_recurring_grant_cannot_be_repurposed_or_replayed_through_terminal_entry(self):
        observed = []

        def remember(*args):
            return True

        original = approval._Recurring.take

        def capture(grant, *args):
            observed.append(grant)
            return original(grant, *args)

        with patch.object(approval._Recurring, "take", capture):
            self.form.fill_auto.side_effect = ValueError
            self.submit()
        grant, = observed
        with self.assertRaises(ledger.Blocked):
            grant.take((URL, TITLE), DETAILS, RESUME, 7, None)
        with redirect_stdout(StringIO()) as out:
            code = approval.run(slug="fictional", title=TITLE, url=URL, contacts=DETAILS,
                                attachment=RESUME, open_form=lever.open_form, recheck=remember,
                                history_dir=apply._folder(), grant=grant)
        self.assertEqual(code, 2)
        self.assertIn("interactive terminal", out.getvalue())
        self.open.assert_called_once()


@unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full CI installs Chromium
class BrowserTests(RecurringCase):
    def setUp(self):
        super().setUp()
        from playwright.sync_api import Browser, BrowserType

        self.requests = []
        self.headless = []
        self.html, self.receipt = HTML, RECEIPT
        launch, new_context = BrowserType.launch, Browser.new_context

        def offline_launch(driver, **kwargs):
            self.headless.append(kwargs.get("headless"))
            kwargs["headless"] = True
            kwargs["args"].append("--host-resolver-rules=MAP * ~NOTFOUND")
            if sys.platform == "darwin":
                kwargs["args"].append("--single-process")
            return launch(driver, **kwargs)

        def respond(route):
            req = route.request
            self.requests.append((req.method, req.url, req.post_data_buffer))
            route.fulfill(content_type="text/html", body=self.html if req.method == "GET" else self.receipt)

        def offline_context(browser, **kwargs):
            context = new_context(browser, offline=True, **kwargs)
            context.route("**/*", respond)
            return context

        self.enterContext(patch.object(BrowserType, "launch", offline_launch))
        self.enterContext(patch.object(Browser, "new_context", offline_context))

    def test_headless_one_post_exact_multipart_and_confirmed_history(self):
        self.submit("submitted", days=14)
        self.submit()
        self.assertEqual(self.headless, [True])
        self.assertEqual(self.fetch.call_args_list,
                         [call("api.lever.co", "/v0/postings/fictional?mode=json")] * 3)
        get, post = self.requests
        self.assertEqual(get, ("GET", TARGET, None))
        self.assertEqual(post[:2], ("POST", TARGET))
        boundary, body = post[2].split(b"\r\n", 1)
        parts = [f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}'.encode()
                 for k, v in DETAILS.items()]
        parts.append(b'Content-Disposition: form-data; name="resume"; filename="example.pdf"\r\n'
                     b'Content-Type: application/pdf\r\n\r\n' + RESUME["buffer"])
        for hidden in ("resumeStorageId", "h-captcha-response"):
            parts.append(f'Content-Disposition: form-data; name="{hidden}"\r\n\r\n'.encode())
        self.assertEqual(body, (b"\r\n" + boundary + b"\r\n").join(parts) + b"\r\n" + boundary + b"--\r\n")
        row, = ledger.recent(apply._folder())
        self.assertEqual((row["job"], row["mode"], row["status"]), (ROW["id"], "auto", "confirmed"))
        self.assertTrue(list(apply._folder().glob("*.attempt")))

    def test_unknown_question_stops_the_real_fill(self):
        self.html = HTML.replace("</form>", '<input type="checkbox" name="consent"></form>')
        self.submit()
        self.assertEqual(self.requests, [("GET", TARGET, None)])
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_ambiguous_response_is_never_success_or_retried(self):
        self.receipt = "<h2>Thank you</h2>"
        self.submit("uncertain")
        self.submit()
        self.assertEqual([r[:2] for r in self.requests], [("GET", TARGET), ("POST", TARGET)])
        row, = ledger.recent(apply._folder())
        self.assertEqual(row["status"], "unconfirmed")

    def test_revoked_at_actual_post_never_reaches_employer(self):
        original = lever._Gate.__call__
        intercepted = []

        def revoke(gate, route):
            if route.request.method == "POST":
                intercepted.append(route.request.url)
                self.allowed.return_value = 1
            return original(gate, route)

        with patch.object(lever._Gate, "__call__", revoke):
            self.submit("uncertain")
        self.assertEqual(intercepted, [TARGET])
        self.assertEqual(self.requests, [("GET", TARGET, None)])
        row, = ledger.recent(apply._folder())
        self.assertEqual(row["status"], "unconfirmed")
