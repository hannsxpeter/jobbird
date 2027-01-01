"""Only explicit vacancy refusals before a claim or disclosure can free a turn."""

from contextlib import closing, nullcontext
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from jobhawk import apply, approval, boards, delivery, engine, hosted, ledger, lever, mailapply, plans, tailor
from test_mailapply import DUTIES, MAIL, OTHER, RULE, TITLE, URL, URLS, document, opening, posting


class LocalCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.clock = self.enterContext(patch("time.time", return_value=1_800_000_000))
        self.folder = self.home / "pacing"

    def check_result(self, result, status="held", *, release=False):
        self.assertIs(type(result), engine.PreflightHold if release else tuple)
        state, reason = result
        self.assertEqual(state, status)
        self.assertTrue(reason.strip())
        for private in ("private", str(self.home), TITLE, URL, RULE["to"]):
            self.assertNotIn(private, reason)


class ReleaseTests(LocalCase):
    def setUp(self):
        super().setUp()
        engine.initialize(self.folder)
        self.path = self.folder / "pacing.sqlite3"

    def snapshot(self):
        with closing(sqlite3.connect(self.path, timeout=0)) as db:
            return (db.execute("SELECT * FROM state").fetchall(),
                    db.execute("SELECT * FROM actions ORDER BY seq").fetchall())

    @unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full CI installs Chromium
    def test_unavailable_lever_page_allows_the_next_offline_chromium_job(self):
        import test_engine

        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()

        def submit(url, ticket):
            browser.fetch.return_value = [test_engine.listing(url)]
            return engine.submit(url, test_engine.TEXT, test_engine.RESUME, test_engine.DETAILS,
                                 role=TITLE, location="Remote", allowed=lambda: engine.pending(self.folder, ticket))

        browser.html = "<p>Unavailable</p>"
        first = engine.reserve(self.folder, "application", test_engine.URL, "fictional")
        result = submit(test_engine.URL, first)
        self.check_result(result, release=True)
        self.assertEqual(browser.requests, [("GET", test_engine.TARGET, None)])
        self.assertEqual(ledger.recent(apply._folder()), [])
        engine.release_preflight(self.folder, first, result)
        browser.html = test_engine.HTML
        second = engine.reserve(self.folder, "application", URL, "museum")
        result = submit(URL, second)
        self.check_result(result, "submitted")
        engine.finish(self.folder, second, result[0])
        self.assertEqual([req[:2] for req in browser.requests],
                         [("GET", test_engine.TARGET), ("GET", URL + "/apply"), ("POST", URL + "/apply")])
        row, = ledger.recent(apply._folder())
        self.assertEqual((row["company"], row["status"]), ("museum", "confirmed"))

    def test_release_restores_only_previous_history_and_keeps_limits(self):
        previous = engine.reserve(self.folder, "application", URL, "museum", days=10)
        engine.finish(self.folder, previous, "submitted")
        self.clock.return_value += 3600
        before = self.snapshot()
        ticket = engine.reserve(self.folder, "outreach", OTHER, "paper", recipient=RULE["to"])
        result = engine.PreflightHold("Posting unavailable.")
        self.assertIsInstance(result, tuple)
        self.assertEqual(result, ("held", "Posting unavailable."))
        self.assertIsNone(engine.release_preflight(self.folder, ticket, result))
        self.assertEqual(self.snapshot(), before)
        with self.assertRaisesRegex(engine.Blocked, "already"):
            engine.reserve(self.folder, "application", URL, "museum")
        with self.assertRaisesRegex(engine.Blocked, "cooldown"):
            engine.reserve(self.folder, "application", URL[:-1] + "1", "museum")
        with self.assertRaisesRegex(engine.Blocked, "waiting period"):
            engine.reserve(self.folder, "application", OTHER, "paper", hours=2)
        replacement = engine.reserve(self.folder, "outreach", OTHER, "paper", recipient=RULE["to"])
        with self.assertRaises(engine.Blocked):
            engine.release_preflight(self.folder, ticket, result)
        self.assertTrue(engine.pending(self.folder, replacement, recipient=RULE["to"]))
        engine.finish(self.folder, replacement, "sent")
        self.clock.return_value += 3600
        with self.assertRaisesRegex(engine.Blocked, "already"):
            engine.reserve(self.folder, "outreach", URL[:-1] + "2", "museum", recipient=RULE["to"].upper())

    def test_wrong_finalized_or_malformed_release_never_changes_pending(self):
        class Derived(engine.PreflightHold):
            pass

        old = engine.reserve(self.folder, "application", URL, "museum")
        engine.finish(self.folder, old, "held")
        self.clock.return_value += 3600
        ticket = engine.reserve(self.folder, "application", OTHER, "paper")
        before = self.snapshot()
        hold = engine.PreflightHold("Check the posting.")
        for key, result in ((old, hold), ("0" * 48, hold), ("private", hold), (None, hold),
                            (ticket, tuple(hold)), (ticket, Derived(hold[1])), (ticket, None),
                            (ticket, tuple.__new__(engine.PreflightHold, ("sent", "private"))),
                            (ticket, tuple.__new__(engine.PreflightHold, ("held", None)))):
            with self.subTest(), self.assertRaises(engine.Blocked) as error:
                engine.release_preflight(self.folder, key, result)
            self.assertNotIn("private", str(error.exception))
            self.assertEqual(self.snapshot(), before)

    def test_release_holds_writer_lock_and_rolls_back_on_checksum_failure(self):
        ticket = engine.reserve(self.folder, "application", URL, "museum")
        before = self.snapshot()
        checksum = engine._checksum
        observed = []

        def fail_commit(db, salt, created):
            if not db.total_changes:
                return checksum(db, salt, created)
            with closing(sqlite3.connect(self.path, timeout=0)) as contender:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    contender.execute("BEGIN IMMEDIATE")
                observed.append(contender.execute("SELECT * FROM actions").fetchall())
            raise OSError("private")

        with patch.object(engine, "_checksum", side_effect=fail_commit), self.assertRaises(engine.Blocked):
            engine.release_preflight(self.folder, ticket, engine.PreflightHold("Unavailable."))
        self.assertEqual(observed, [before[1]])
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(engine.pending(self.folder, ticket))


class GuestEvaluationTests(unittest.TestCase):
    def setUp(self):
        url = URLS["greenhouse"]
        self.gate = hosted._Gate(Mock(url=url), url)
        self.gate.world_id = 1
        self.evaluate = self.gate.session.send

    def test_only_explicit_guest_refusals_are_releasable_before_fill(self):
        for method in ("init", "apply", "preflight"):
            value = ["name", "email", "resume"] if method == "init" else True
            for reply, expected in (
                ({"exceptionDetails": {"exception": {"className": "TypeError", "description": "private"}},
                  "result": {"value": ["unsupported"]}}, approval._BrowserFailure),
                ({"result": {"value": ["unsupported", "private"]}}, approval._BrowserFailure),
                ({"result": {"value": ["ok", 1]}}, approval._BrowserFailure),
                ({"result": {"value": ["unsupported"]}}, ValueError),
            ):
                with self.subTest(method=method, expected=expected):
                    self.evaluate.return_value = reply
                    with self.assertRaises(ValueError) as error:
                        self.gate.run(method)
                    self.assertIs(type(error.exception), expected)
                    self.assertNotIn("private", str(error.exception))
            with self.subTest(method=method, expected="success"):
                self.evaluate.return_value = {"result": {"value": ["ok", value]}}
                self.assertEqual(self.gate.run(method), value)

    def test_guest_postfill_protocol_is_unchanged(self):
        for method in ("fill", "check", "snapshot", "click", "receipt"):
            with self.subTest(method=method):
                self.evaluate.return_value = {"exceptionDetails": {"text": "private"}}
                with self.assertRaises(ValueError) as error:
                    self.gate.run(method)
                self.assertIs(type(error.exception), ValueError)
                self.assertNotIn("private", str(error.exception))
                value = {"fields": []} if method == "snapshot" else True
                self.evaluate.return_value = {"result": {"value": value}}
                self.assertEqual(self.gate.run(method), value)


class VacancyTests(LocalCase):
    def setUp(self):
        super().setUp()
        self.cv = self.home / "fictional.docx"
        self.cv.write_bytes(document())
        self.track = dict(title=TITLE, location="Remote", cv=plans._file(self.cv)[0], letter=None)
        self.text, self.file = plans.read_cv(self.track)
        self.allowed = Mock(return_value=True)
        self.verify = self.enterContext(patch.object(apply, "_verified"))
        self.form = Mock()
        self.form.snapshot.return_value = dict(missing=[], fields=["sample"])
        self.adapters = {"lever": (lever, lever.open_form), "greenhouse": (hosted, apply._guest_form)}
        self.open = self.enterContext(patch.object(lever, "open_form", return_value=nullcontext(self.form)))
        self.enterContext(patch.object(apply, "_guest_form", self.open))
        self.deliver = self.enterContext(patch.object(delivery, "email_application"))

    def submit(self, provider="lever"):
        url = URLS[provider]
        contacts = dict(name="Faye Example", email="faye@example.test")
        if provider != "lever":
            contacts.update(first_name="Faye", last_name="Example")
        self.verify.return_value = posting(opening(url, DUTIES))
        return engine.submit(url, self.text, self.file, contacts, role=TITLE, location="Remote",
                             allowed=self.allowed, platforms=[provider], dispatch=lambda check: nullcontext(False))

    def test_public_refusal_and_expected_board_errors_only(self):
        for error in (boards.BoardError("private"), ValueError("private"), OSError("private"),
                      posting(opening(description="This job is closed."))):
            with self.subTest():
                self.verify.side_effect = [error]
                self.check_result(self.submit(), release=True)
        self.verify.side_effect = RuntimeError("private")
        self.check_result(self.submit())
        self.open.assert_not_called()

    def test_open_and_first_public_recheck_are_before_guest_or_lever_fill(self):
        for provider in ("lever", "greenhouse"):
            with self.subTest(provider=provider):
                job = posting(opening(URLS[provider], DUTIES))
                self.open.side_effect = ValueError("private")
                self.check_result(self.submit(provider), release=True)
                self.open.side_effect = None
                for changed in (replace(job, location="Other"), boards.BoardError("private")):
                    self.verify.side_effect = [job, changed]
                    self.check_result(self.submit(provider), release=True)
                self.verify.side_effect = None
        self.form.fill_auto.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_browser_startup_setup_and_cleanup_failures_keep_the_turn(self):
        for provider, (adapter, open_form) in self.adapters.items():
            with self.subTest(provider=provider, stage="adapter"):
                self.open.side_effect = FileNotFoundError("private")
                self.check_result(self.submit(provider))
            self.open.side_effect = open_form
            for stage in ("launch", "page", "cleanup"):
                with self.subTest(provider=provider, stage=stage), patch.object(adapter, "_browser") as browser:
                    manager = browser.return_value
                    context = manager.__enter__.return_value
                    if stage == "launch":
                        manager.__enter__.side_effect = FileNotFoundError("private")
                    elif stage == "page":
                        context.new_page.side_effect = RuntimeError("private")
                    else:
                        context.new_page.return_value.goto.return_value = Mock(status=404)
                        manager.__exit__.side_effect = RuntimeError("private")
                    self.check_result(self.submit(provider))
                    manager.__enter__.assert_called_once()
                    with self.assertRaises(ValueError) as error:
                        with adapter.open_form(URLS[provider], TITLE):
                            self.fail("Unexpected form")
                    self.assertNotIn("private", str(error.exception))
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_bad_public_response_timeout_or_incompatible_form_can_release(self):
        timeouts = {"timeout": TimeoutError}
        if find_spec("playwright"):
            from playwright.sync_api import TimeoutError as BrowserTimeout

            timeouts["browser_timeout"] = BrowserTimeout

        for provider, (adapter, open_form) in self.adapters.items():
            self.open.side_effect = open_form
            for stage in ("response", *timeouts, "incompatible"):
                with self.subTest(provider=provider, stage=stage), patch.object(adapter, "_browser") as browser:
                    page = browser.return_value.__enter__.return_value.new_page.return_value
                    page.locator.return_value.count.return_value = 1
                    page.goto.return_value = Mock(status=404 if stage == "response" else 200, url=URLS[provider])
                    if stage in timeouts:
                        page.goto.side_effect = timeouts[stage]("private")
                    with patch.object(adapter, "_Gate") as gate:
                        gate.return_value.initial = gate.return_value.invalid = False
                        gate.return_value.run.side_effect = ValueError("private")
                        page.evaluate_handle.return_value.evaluate.side_effect = ValueError("private")
                        self.check_result(self.submit(provider), release=True)
                        page.goto.assert_called_once()
                        if stage == "incompatible":
                            check = (page.evaluate_handle.return_value.evaluate if provider == "lever"
                                     else gate.return_value.run)
                            check.assert_called_once()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_navigation_and_inspection_crashes_keep_the_turn(self):
        for provider, (adapter, open_form) in self.adapters.items():
            self.open.side_effect = open_form
            for stage in ("navigation", "inspection", "init"):
                with (self.subTest(provider=provider, stage=stage), patch.object(adapter, "_browser") as browser,
                      patch.object(adapter, "_Gate") as gate):
                    page = browser.return_value.__enter__.return_value.new_page.return_value
                    page.locator.return_value.count.return_value = 1
                    page.goto.return_value = Mock(status=200, url=URLS[provider])
                    gate.return_value.initial = gate.return_value.invalid = False
                    if stage == "navigation":
                        operation = page.goto
                    elif stage == "inspection":
                        operation = page.evaluate_handle if provider == "lever" else gate.return_value.guard_shadows
                    else:
                        operation = (page.evaluate_handle.return_value.evaluate if provider == "lever"
                                     else gate.return_value.run)
                    operation.side_effect = RuntimeError("private")
                    self.check_result(self.submit(provider))
                    operation.assert_called_once()
                    with self.assertRaises(approval._BrowserFailure) as error:
                        with adapter.open_form(URLS[provider], TITLE):
                            self.fail("Unexpected form")
                    self.assertNotIn("private", str(error.exception))
                    manager = browser.return_value
                    self.assertEqual(manager.__exit__.call_count, 2)
                    for invocation in manager.__exit__.call_args_list:
                        self.assertEqual(invocation.kwargs, {})
                        self.assertIn(len(invocation.args), (3, 4))
                        if len(invocation.args) == 4:
                            self.assertIs(invocation.args[0], manager)
                        self.assertEqual(invocation.args[-3:], (None, None, None))
        self.assertEqual(ledger.recent(apply._folder()), [])

    @unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow driver error type
    def test_driver_error_only_releases_for_a_blocked_document_status(self):
        from playwright.sync_api import Error as BrowserError

        for provider, (adapter, open_form) in self.adapters.items():
            self.open.side_effect = open_form
            for status in (None, 302):
                with self.subTest(provider=provider, status=status), patch.object(adapter, "_browser") as browser:
                    context = browser.return_value.__enter__.return_value
                    page = context.new_page.return_value
                    page.context = context
                    session = context.new_cdp_session.return_value

                    def navigate(*args, **kwargs):
                        if status:
                            callback = session.on.call_args.args[1]
                            callback(dict(requestId="sample", responseStatusCode=status, resourceType="Document"))
                        raise BrowserError("private")

                    page.goto.side_effect = navigate
                    self.check_result(self.submit(provider), release=status is not None)
                    page.goto.assert_called_once()
                    if status:
                        session.send.assert_called_with("Fetch.failRequest", {"requestId": "sample",
                                                                             "errorReason": "BlockedByClient"})

    def test_hosted_field_incompatibility_and_inspection_crash_are_distinct(self):
        for error, expected in ((ValueError, ValueError), (RuntimeError, approval._BrowserFailure)):
            with (self.subTest(error=error), patch.object(hosted, "_browser"),
                  patch.object(hosted, "_open"), patch.object(hosted, "_field_map", side_effect=error("private")),
                  self.assertRaises(ValueError) as caught):
                with hosted.open_form(URLS["greenhouse"], TITLE, required_fields={"resume"}):
                    self.fail("Unexpected form")
            self.assertIs(type(caught.exception), expected)
            self.assertNotIn("private", str(caught.exception))

    def offline_guest(self):
        import test_engine

        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        self.open.side_effect = self.adapters["greenhouse"][1]
        return browser

    @unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full CI installs Chromium
    def test_isolated_guest_guard_distinguishes_rejection_from_javascript_crash(self):
        import test_hosted

        browser = self.offline_guest()
        browser.html = test_hosted.rendered(test_hosted.GREENHOUSE)
        engine.initialize(self.folder)
        run = hosted._Gate.run
        for crash in (False, True):
            with self.subTest(crash=crash):
                browser.requests.clear()
                ticket = engine.reserve(self.folder, "application", URLS["greenhouse"], "museum",
                                        platforms=["greenhouse"])
                self.allowed.side_effect = lambda: engine.pending(self.folder, ticket)
                observed = []

                def inspect(gate, method, args):
                    # The fixture has a mismatched heading. A null title instead causes a real JS TypeError.
                    if crash:
                        args = dict(args, title=None)
                    try:
                        return run(gate, method, args)
                    except ValueError as error:
                        observed.append((method, type(error)))
                        raise

                with patch.object(hosted._Gate, "run", inspect):
                    result = self.submit("greenhouse")
                self.assertEqual(observed, [("init", approval._BrowserFailure if crash else ValueError)])
                self.check_result(result, release=not crash)
                if not crash:
                    engine.release_preflight(self.folder, ticket, result)
                self.assertIs(engine.pending(self.folder, ticket), crash)
                self.assertEqual(browser.requests, [("GET", URLS["greenhouse"], None)])
                self.assertEqual(ledger.recent(apply._folder()), [])

    @unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full CI installs Chromium
    def test_ambiguous_guest_controls_are_refused_before_any_apply_or_fill(self):
        import test_hosted

        browser = self.offline_guest()
        form = test_hosted.FORM % (test_hosted.SPLIT + test_hosted.FIELDS)
        button = '<button type="button" data-automation-id="applyNowButton">Apply</button>'
        for provider, controls in (("greenhouse", form * 2), ("workday", button * 2)):
            with self.subTest(provider=provider), patch.object(hosted._Gate, "run") as run:
                browser.requests.clear()
                browser.html = f"<h1>{TITLE}</h1><main>{controls}</main>"
                self.check_result(self.submit(provider), release=True)
                run.assert_not_called()
                self.assertEqual(browser.requests, [("GET", URLS[provider], None)])
                self.assertEqual(ledger.recent(apply._folder()), [])

    @unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full CI installs Chromium
    def test_guest_guard_accepts_one_workday_button_and_client_rendered_form(self):
        import test_hosted

        browser = self.offline_guest()
        browser.html = test_hosted.rendered(test_hosted.WORKDAY)
        with hosted.open_form(test_hosted.WORKDAY, test_hosted.TITLE, headless=True) as form:
            fields = hosted._field_map("workday", form._names)
            files = {"resume": hosted._file_format(test_hosted.FILE)}
            self.assertIs(form._gate.run("preflight", dict(fields=fields, files=files, optional=False)), True)
            form.fill_auto(test_hosted.DETAILS, test_hosted.FILE)
            self.assertEqual(form.snapshot()["missing"], [])
        self.assertEqual(browser.requests, [("GET", test_hosted.WORKDAY, None)])

    def test_approval_history_and_interrupts_do_not_prove_a_vacancy_refusal(self):
        self.allowed.side_effect = [True, True, ValueError("private")]
        self.check_result(self.submit())
        self.allowed.side_effect = None
        with patch.object(ledger, "check", side_effect=[None, None, ledger.Blocked("private")]):
            self.check_result(self.submit())
        self.open.side_effect = ValueError("private")
        self.allowed.side_effect = [True, True, True, False]
        self.check_result(self.submit())
        self.allowed.side_effect = None
        self.open.side_effect.__cause__ = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.submit()
        self.form.fill_auto.assert_not_called()

    def test_recurring_marks_risk_before_call_even_when_it_raises(self):
        for provider in ("lever", "greenhouse"):
            with self.subTest(provider=provider):
                job = posting(opening(URLS[provider], DUTIES))
                contacts = dict(name="Faye Example", email="faye@example.test")
                if provider != "lever":
                    contacts.update(first_name="Faye", last_name="Example")
                grant = approval._Recurring(apply._target(job.url, False), job, contacts, self.file, 7,
                                            self.allowed, guest=provider != "lever")
                self.verify.return_value = job
                observed = []

                def fail(*args, **kwargs):
                    observed.append((grant.action_started, grant.attempted))
                    raise ValueError("private")

                with patch.object(ledger, "reserve", side_effect=fail):
                    self.form.fill_auto.side_effect = fail
                    grant.submit()
                self.assertEqual(observed, [(True, False)])
                self.assertFalse(grant.attempted)

    def test_fill_and_later_recheck_cannot_free_the_slot(self):
        self.form.fill_auto.side_effect = ValueError("private")
        self.check_result(self.submit())
        self.form.fill_auto.side_effect = None
        job = posting(opening(description=DUTIES))
        self.verify.side_effect = [job, job, replace(job, location="Other")]
        self.check_result(self.submit())
        self.verify.side_effect = None
        self.assertEqual(ledger.recent(apply._folder()), [])
        with patch.object(ledger, "reserve", side_effect=ValueError("private")):
            self.check_result(self.submit("greenhouse"))
        self.form.fill_auto.side_effect = ValueError("private")
        self.check_result(self.submit("greenhouse"), "uncertain")
        row, = ledger.recent(apply._folder())
        self.assertEqual((row["provider"], row["status"]), ("greenhouse", "unconfirmed"))
        self.form.submit.assert_not_called()

    def send(self, *, due=1_800_003_600, package=None):
        plan = dict(tracks=[self.track], email_applications=[RULE], mail=MAIL, days=7)
        return mailapply.send(opening(), apply._target(URL, False), RULE, plan, self.track, self.text, self.file,
                              active=self.allowed, guard=lambda: nullcontext(True), folder=self.folder,
                              ticket=self.ticket, due=due, package=package)

    def reserve_mail(self):
        engine.initialize(self.folder)
        self.ticket = engine.reserve(self.folder, "email_application", URL, "museum",
                                     recipient=RULE["to"], platforms=["lever"])

    def test_mail_public_refusal_before_delivery_can_release_job_and_recipient(self):
        for refusal in (posting(opening(description=DUTIES)), boards.BoardError("private"), ValueError("private"),
                        posting(opening(title="Other"))):
            with self.subTest():
                self.reserve_mail()
                self.verify.side_effect = [refusal]
                result = self.send()
                self.check_result(result, release=True)
                engine.release_preflight(self.folder, self.ticket, result)
        self.deliver.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def changed_description(self):
        self.reserve_mail()
        self.track["tailor"] = plans.TAILOR
        job = posting(opening())
        fresh = replace(job, description=job.description + " Our team works remotely.")
        self.assertTrue(mailapply._instructions(fresh.description, RULE, self.track))
        self.assertTrue(mailapply._eligible(RULE, fresh, self.text, self.file, selected=True))
        self.verify.return_value = fresh
        return tailor.Packet(job.description, self.text, self.file, None, None, "original",
                             {"status": "ready"}, {"ready": True}, False)

    def test_changed_description_alone_allows_guarded_mail_release(self):
        package = self.changed_description()
        result = self.send(package=package)
        self.check_result(result, release=True)
        engine.release_preflight(self.folder, self.ticket, result)
        self.assertFalse(engine.pending(self.folder, self.ticket, recipient=RULE["to"]))
        self.deliver.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_description_change_cannot_override_bad_package_pins_or_claims(self):
        package = self.changed_description()
        for changes in (dict(description=None), dict(description=" "), dict(variant="unknown"),
                        dict(ats={"status": "review"}), dict(suitability={"ready": False}),
                        dict(text="private"), dict(attachment=dict(self.file, buffer=b"changed")),
                        dict(attachment=dict(self.file, mimeType="other"))):
            with self.subTest(field=next(iter(changes))):
                self.check_result(self.send(package=replace(package, **changes)))
        self.check_result(self.send(package=package, due=self.clock.return_value))
        with patch.object(plans, "read_cv", side_effect=ValueError("private")):
            self.check_result(self.send(package=package))
        with patch.object(engine, "pending", side_effect=[True, False]):
            self.check_result(self.send(package=package))
        ledger.reserve(apply._folder(), URL, mode="manual")
        self.check_result(self.send(package=package))
        self.deliver.assert_not_called()
        self.assertTrue(engine.pending(self.folder, self.ticket, recipient=RULE["to"]))

    def test_mail_global_failures_veto_release_even_with_public_failure(self):
        self.reserve_mail()
        self.verify.side_effect = RuntimeError("private")
        self.check_result(self.send())
        self.verify.side_effect = boards.BoardError("private")
        self.check_result(self.send(due=self.clock.return_value))
        self.allowed.side_effect = [True, False]
        self.check_result(self.send())
        self.allowed.side_effect = None
        with patch.object(engine, "pending", side_effect=[True, False]):
            self.check_result(self.send())
        self.cv.write_bytes(b"changed")
        self.check_result(self.send())
        self.deliver.assert_not_called()

    def test_mail_delivery_errors_and_uncertain_exchange_consume_turn(self):
        self.reserve_mail()
        self.verify.return_value = posting(opening())
        self.deliver.side_effect = ValueError("private")
        self.check_result(self.send())
        self.deliver.assert_called_once()

        def lost(*args, guard, recheck):
            with guard() as enabled:
                if enabled and recheck():
                    raise OSError("private")
                return False

        self.deliver.side_effect = lost
        self.check_result(self.send(), "uncertain")
        row, = ledger.recent(apply._folder())
        self.assertEqual((row["provider"], row["status"]), ("lever", "unconfirmed"))
