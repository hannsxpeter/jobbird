"""Fictional Autopilot passes with in-memory history, discovery and action boundaries."""

from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import jobhawk
from jobhawk import boards, cli, engine, pilot, plans


PRIVATE = "fictional-private-value"
FIRST = "https://jobs.lever.co/museum/aa000000-11bb-22cc-33dd-000000000000"
SECOND = FIRST.replace("museum", "archive").replace("aa000000", "bb000000")
THIRD = FIRST.replace("museum", "paper").replace("aa000000", "cc000000")
TITLE = "Systems Analyst"
MAIL = dict(account="fiction", service="gmail")
NOTE = dict(company="museum", title=TITLE, to="team@museum.test", subject="Role", body=PRIVATE)


class PreflightHold(tuple):
    def __new__(cls, reason):
        return super().__new__(cls, ("held", reason))


def job(url):
    return dict(url=url, provider="lever", company=url.split("/")[3], title=TITLE, location="Remote",
                suitability=dict(ready=True, outlook="promising", explanation="Related duties.", gaps=[]),
                ats=dict(status="ready", fixes=[]), application=dict(mode="assisted", instructions="Review."),
                decision=dict(status="open", fit="strong", route="form", constraints="clear", effort="low",
                              next_step="Check.", fit_reason="Shared duties."))


def outcomes(report):
    return [(r["status"], r.get("hold_kind")) for r in report["jobs"]]


class PilotContinuity(unittest.TestCase):
    def setUp(self):
        for name in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError("Unexpected external access")))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        self.track = dict(title=TITLE, search=TITLE, location="Remote", contacts={},
                          cv=dict(path="sample.docx", sha256="a" * 64), letter=None)
        self.plan = dict(tracks=[self.track], apply=True, outreach=[], mail=MAIL, hours=1, days=7)
        self.clock = self.mock("time.time", return_value=100)
        self.sleep = self.mock("time.sleep", side_effect=AssertionError("Unexpected sleep"))
        self.current = self.mock("jobhawk.plans.current", return_value=("fiction",))
        self.claim = self.mock("jobhawk.plans.claim", return_value=("fiction", self.plan, 0, 3701))
        self.allowed = self.mock("jobhawk.plans.allowed", return_value=True)
        self.guard = self.mock("jobhawk.plans.dispatch", side_effect=lambda *a: nullcontext(True))
        self.read = self.mock("jobhawk.plans.read_cv", return_value=(PRIVATE, dict(buffer=b"fiction")))
        self.root = Path("fiction")
        self.mock("jobhawk.plans.root", return_value=self.root)
        self.mock("jobhawk.apply._folder", return_value=self.root)
        self.mock("jobhawk.hunt.find_spec", return_value=True)
        self.mock("jobhawk.profiles.confirmed", return_value=[])
        self.mock("jobhawk.profiles.refresh", return_value=dict(
            past=dict(status="local-only"), prospective=dict(status="local-only"),
            focus=[], questions=[], confirmed=[]))
        self.mock("jobhawk.ats.assess", return_value=dict(status="ready", fixes=[]))
        self.mock("jobhawk.pay.annotate", side_effect=lambda rows, *args: rows)
        self.discovered = dict(jobs=[job(FIRST), job(SECOND)], errors=[], source="exa",
                               coverage={"web": {"status": "ok"}})
        self.search = self.mock("jobhawk.hunt.report", return_value=self.discovered)
        self.deliver = self.mock("jobhawk.pilot._deliver")
        self.check = self.mock("jobhawk.ledger.check")
        self.reserve = self.mock("jobhawk.engine.reserve", side_effect=["one", "two", "three"])
        self.form = self.mock("jobhawk.engine.submit", return_value=("submitted", "Receipt."))
        self.send = self.mock("jobhawk.mailapply.send")
        self.email = self.mock("jobhawk.reports.email")
        self.finish = self.mock("jobhawk.engine.finish", return_value=None)
        self.enterContext(patch.object(engine, "PreflightHold", PreflightHold, create=True))
        self.release = self.mock("jobhawk.engine.release_preflight", create=True, return_value=None)
        self.holds = SimpleNamespace(previous=Mock(return_value=[]), defer=Mock(), show=Mock(return_value=0),
                                     update=Mock(side_effect=lambda report, prior, now: report.update(holds=[])))
        self.enterContext(patch.object(jobhawk, "holds", self.holds, create=True))

    def mock(self, name, **kwargs):
        return self.enterContext(patch(name, **kwargs))

    def test_only_released_ticket_allows_next_ranked_job_once_even_with_aliases(self):
        alias = FIRST.replace("museum", "other")
        self.discovered["jobs"] = list(map(job, (FIRST, FIRST, alias, SECOND, THIRD)))
        proof = PreflightHold("Form unavailable.")
        self.form.side_effect = [proof, ("submitted", "Receipt.")]
        events = []

        @contextmanager
        def guard(*args):
            events.append("locked")
            yield True
            events.append("unlocked")

        self.guard.side_effect = guard
        self.release.side_effect = lambda *args: events.append("released")
        self.reserve.side_effect = lambda folder, kind, url, *a, **kw: events.append(url) or url
        report = pilot.once()
        self.assertEqual(events, [FIRST, "locked", "released", "unlocked", SECOND])
        self.assertEqual(outcomes(report), [("held", "recheck"), ("held", None), ("held", None),
                                            ("submitted", None), ("deferred", None)])
        self.assertEqual([c.args[0] for c in self.form.call_args_list], [FIRST, SECOND])
        self.release.assert_called_once_with(self.root / "pacing", FIRST, proof)
        self.assertIs(self.release.call_args.args[-1], proof)
        self.finish.assert_called_once_with(self.root / "pacing", SECOND, "submitted")
        self.assertNotIn("will not repeat", report["jobs"][0]["next_step"])

    def test_waiting_row_stays_visible_and_is_never_reserved(self):
        prior = [dict(key="fictional")]
        self.holds.previous.return_value = prior

        def defer(report, old, now):
            self.assertIs(old, prior)
            self.assertEqual(now, 100)
            self.assertEqual([r["url"] for r in report["jobs"]], [FIRST, SECOND])
            self.reserve.assert_not_called()
            report["jobs"][0].update(status="held", hold_kind="waiting", next_step="Wait.")

        self.holds.defer.side_effect = defer
        report = pilot.once()
        self.holds.previous.assert_called_once_with("fiction")
        self.holds.update.assert_called_once_with(report, prior, 100)
        self.assertEqual(report["holds"], [])
        self.assertEqual(outcomes(report), [("held", "waiting"), ("submitted", None)])
        self.assertEqual([c.args[2] for c in self.reserve.call_args_list], [SECOND])

    def test_email_preflight_can_yield_to_a_distinct_form_but_sent_consumes_turn(self):
        rule = dict(NOTE, provider="lever", kind="cold")
        self.mock("jobhawk.mailapply.prepare", return_value={FIRST: rule})
        proof = PreflightHold("Listing changed.")
        self.send.side_effect = [proof, ("sent", "Sent.")]
        self.assertEqual(outcomes(pilot.once()), [("held", "recheck"), ("submitted", None)])
        self.release.assert_called_once_with(self.root / "pacing", "one", proof)
        self.assertEqual(outcomes(pilot.once()), [("sent", None), ("deferred", None)])
        self.assertEqual([(c.args[1], c.kwargs["recipient"]) for c in self.reserve.call_args_list],
                         [("email_application", NOTE["to"]), ("application", ""), ("email_application", NOTE["to"])])
        self.assertEqual([c.args[0] for c in self.form.call_args_list], [SECOND])
        self.assertEqual([c.args[1:] for c in self.finish.call_args_list], [("two", "submitted"), ("three", "sent")])

    def test_outreach_blocked_by_posting_before_send_yields_to_next_form(self):
        self.plan["outreach"] = [NOTE]
        self.mock("jobhawk.apply._verified", return_value=boards.Posting(TITLE, "Remote", FIRST, "No emails.", "1"))
        self.mock("jobhawk.priority.evaluate", return_value=job(FIRST)["decision"])
        report = pilot.once()
        self.email.assert_not_called()
        self.assertIs(type(self.release.call_args.args[-1]), PreflightHold)
        self.assertEqual(outcomes(report), [("held", "recheck"), ("submitted", None)])
        self.assertNotIn(PRIVATE, json.dumps(report))

    def test_public_outreach_lookup_failure_is_local_but_history_failure_is_not(self):
        self.plan["outreach"] = [NOTE]
        self.mock("jobhawk.apply._verified", side_effect=[
            boards.BoardError(PRIVATE), boards.Posting(TITLE, "Remote", FIRST, "Build SQL.", "1")])
        self.mock("jobhawk.priority.evaluate", return_value=job(FIRST)["decision"])
        self.mock("jobhawk.suitability.assess", return_value={"ready": True})
        self.assertEqual(outcomes(pilot.once()), [("held", "recheck"), ("submitted", None)])
        self.check.side_effect = [None, pilot.ledger.Blocked(PRIVATE), None]
        report = pilot.once()
        self.assertEqual(outcomes(report), [("held", "review"), ("deferred", None)])
        self.release.assert_called_once()
        self.assertEqual([c.args[0] for c in self.form.call_args_list], [SECOND])
        self.email.assert_not_called()
        self.assertNotIn(PRIVATE, json.dumps(report))

    def test_outreach_after_exchange_failure_cannot_replay_recipient_or_fall_back(self):
        self.plan["outreach"] = [NOTE]
        self.discovered["jobs"].insert(1, job(FIRST[:-1] + "1"))
        self.mock("jobhawk.apply._verified", return_value=boards.Posting(TITLE, "Remote", FIRST, "Build SQL.", "1"))
        self.mock("jobhawk.priority.evaluate", return_value=job(FIRST)["decision"])
        self.mock("jobhawk.suitability.assess", return_value={"ready": True})
        self.email.side_effect = TimeoutError(PRIVATE)
        report = pilot.once()
        self.assertEqual(outcomes(report), [("uncertain", "review"), ("deferred", None), ("deferred", None)])
        self.email.assert_called_once()
        self.reserve.assert_called_once()
        self.form.assert_not_called()
        self.release.assert_not_called()
        self.finish.assert_called_once_with(self.root / "pacing", "one", "uncertain")
        self.assertNotIn(PRIVATE, json.dumps(report))

    def test_a_result_contradicting_browser_dispatch_cannot_release(self):
        self.plan["platforms"] = ["greenhouse", "lever"]
        self.discovered["jobs"][0] = dict(job(FIRST), provider="greenhouse",
                                          url="https://job-boards.greenhouse.io/museum/jobs/123")
        self.mock("jobhawk.engine.pending", return_value=True)
        observed = []

        def submit(*args, dispatch, **kwargs):
            with dispatch(lambda: True) as enabled:
                observed.append(enabled)
            return PreflightHold("Stopped.")

        self.form.side_effect = submit
        report = pilot.once()
        self.assertEqual(observed, [True])
        self.assertEqual(outcomes(report), [("uncertain", "review"), ("deferred", None)])
        self.release.assert_not_called()
        self.finish.assert_called_once_with(self.root / "pacing", "one", "uncertain")

    def test_plain_hold_post_fill_error_and_unknown_result_consume_the_turn(self):
        class Lookalike(PreflightHold):
            pass

        for result, expected in [(("held", "Form unavailable."), "held"), (Lookalike("Stopped."), "held"),
                                 (("uncertain", "Check."), "uncertain"), (RuntimeError(PRIVATE), "uncertain"),
                                 (("unexpected", PRIVATE), "uncertain"), (("held", None), "uncertain"),
                                 (("sent", PRIVATE), "uncertain"), (None, "uncertain")]:
            with self.subTest(expected=expected):
                self.reserve.side_effect = ["ticket"]
                self.form.side_effect = [result]
                report = pilot.once()
                self.assertEqual(outcomes(report), [(expected, "review"), ("deferred", None)])
                self.finish.assert_called_once_with(self.root / "pacing", "ticket", expected)
                self.finish.reset_mock()
                self.assertNotIn(PRIVATE, json.dumps(report))
                self.release.assert_not_called()

    def test_stop_expiry_and_pin_change_at_release_consume_turn(self):
        self.form.return_value = PreflightHold("Form unavailable.")
        for change in ("stop", "expired", "pin"):
            with self.subTest(change=change):
                self.clock.return_value = 100
                self.read.return_value = (PRIVATE, dict(buffer=b"fiction"))

                @contextmanager
                def guard(*args):
                    if change == "expired":
                        self.clock.return_value = 3701
                    if change == "pin":
                        self.read.return_value = ("changed", {})
                    yield change != "stop"

                self.guard.side_effect = guard
                self.assertEqual(outcomes(pilot.once()), [("held", "review"), ("deferred", None)])
                self.release.assert_not_called()
                self.assertEqual(self.finish.call_args.args[-1], "held")
        self.assertEqual([c.args[0] for c in self.form.call_args_list], [FIRST] * 3)

    def test_unresolved_release_or_finish_stops_loop_and_saves_local_evidence(self):
        for operation, result, status in [(self.release, PreflightHold("Form unavailable."), ("held", "review")),
                                           (self.finish, ("submitted", "Receipt."), ("submitted", None))]:
            with self.subTest(status=status):
                operation.side_effect = engine.Blocked(PRIVATE)
                self.form.return_value = result
                self.assertEqual(cli.main(["autopilot", "run", "--loop"]), 2)
                report = self.deliver.call_args.args[0]
                self.assertEqual(outcomes(report)[0], status)
                self.assertTrue(report["errors"])
                self.assertTrue(self.deliver.call_args.kwargs["local_only"])
                self.assertNotIn(PRIVATE, json.dumps(report) + self.err.getvalue())
                self.form.assert_called_once()
                self.form.reset_mock()
                self.sleep.assert_not_called()
                operation.side_effect = None
        self.finish.assert_called_once_with(self.root / "pacing", "two", "submitted")

    def test_interrupt_records_review_before_exit_and_does_not_release(self):
        self.form.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            pilot.once()
        report = self.deliver.call_args.args[0]
        self.assertTrue(self.deliver.call_args.kwargs["local_only"])
        self.assertEqual(outcomes(report)[0], ("uncertain", "review"))
        self.holds.update.assert_called_once_with(report, [], 100)
        self.finish.assert_called_once_with(self.root / "pacing", "one", "uncertain")
        self.reserve.assert_called_once()
        self.release.assert_not_called()

    def test_interrupted_release_never_tries_another_ticket(self):
        self.form.return_value = PreflightHold("Form unavailable.")
        self.release.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            pilot.once()
        report = self.deliver.call_args.args[0]
        self.assertEqual(outcomes(report)[0], ("held", "review"))
        self.assertTrue(self.deliver.call_args.kwargs["local_only"])
        self.reserve.assert_called_once()
        self.finish.assert_not_called()

    def test_masked_interrupt_still_stops_after_recording_uncertainty(self):
        def interrupted(*args, **kwargs):
            try:
                raise KeyboardInterrupt
            finally:
                raise RuntimeError(PRIVATE) from None

        self.form.side_effect = interrupted
        with self.assertRaises(KeyboardInterrupt):
            pilot.once()
        self.finish.assert_called_once_with(self.root / "pacing", "one", "uncertain")
        self.assertEqual(outcomes(self.deliver.call_args.args[0])[0], ("uncertain", "review"))
        self.reserve.assert_called_once()
        self.release.assert_not_called()

    def test_malformed_and_unsupported_listings_do_not_hide_later_job(self):
        self.discovered["jobs"] = [None, dict(job(FIRST), decision={}, title=PRIVATE),
                                   dict(job(FIRST), url=[]), dict(job(FIRST), url="https://example.org/jobs/1"),
                                   job(SECOND)]
        report = pilot.once()
        self.assertEqual(outcomes(report), [("held", None)] * 4 + [("submitted", None)])
        self.assertEqual([c.args[0] for c in self.form.call_args_list], [SECOND])
        self.assertNotIn(PRIVATE, json.dumps(report))
        self.assertIn(TITLE, pilot.reports.render(report))

    def test_rejecting_a_malformed_duplicate_cannot_make_its_evidence_unique(self):
        self.track["tailor"] = plans.TAILOR
        self.discovered["jobs"].insert(0, dict(job(FIRST), decision={}))

        def discover(*args, evidence, **kwargs):
            evidence.extend([("Ambiguous.", FIRST), ("Verified.", SECOND)])
            return self.discovered

        self.search.side_effect = discover
        select = Mock(side_effect=ValueError(PRIVATE))
        self.enterContext(patch.object(jobhawk, "tailor", SimpleNamespace(select=select), create=True))
        report = pilot.once()
        self.assertEqual([c.args[-1] for c in select.call_args_list], ["Verified."])
        self.assertEqual(outcomes(report), [("held", None)] * 3)
        self.reserve.assert_not_called()

    def test_unavailable_journal_or_pacing_storage_stops_the_pass(self):
        for check, failure in [(self.check, pilot.ledger.Blocked(pilot.ledger._UNAVAILABLE)),
                               (self.reserve, engine.Blocked(engine._UNAVAILABLE))]:
            with self.subTest(check=check):
                check.side_effect = [failure, "next"]
                self.assertEqual(cli.main(["autopilot", "run", "--loop"]), 2)
                check.assert_called_once()
                self.form.assert_not_called()
                self.sleep.assert_not_called()
                check.side_effect = None

    def test_loop_waits_for_next_claim_after_transient_failures_and_exits_on_replacement(self):
        self.search.side_effect = [boards.BoardError(PRIVATE), TypeError(PRIVATE), self.discovered]
        self.claim.side_effect = [("fiction", self.plan, i, 135 + 35 * i) for i in range(3)]
        observed = []

        def sleep(seconds):
            self.assertLess(len(observed), 7, "Loop did not stop after replacement")
            observed.append((self.clock.return_value, seconds))
            self.clock.return_value += seconds
            if self.form.called:
                self.current.return_value = ("replacement",)

        self.sleep.side_effect = sleep
        self.assertEqual(cli.main(["autopilot", "run", "--loop", "--json"]), 0)
        self.assertEqual(observed, [(100, 30), (130, 5), (135, 30), (165, 5), (170, 30)])
        self.assertEqual(self.claim.call_args_list, [call("fiction")] * 3)
        reports = [json.loads(line) for line in self.out.getvalue().splitlines()]
        self.assertEqual([r["next_check"] for r in reports], [135, 170, 205])
        self.assertTrue(all(r["errors"] and not r["jobs"] for r in reports[:2]))
        self.assertEqual(outcomes(reports[-1]), [("submitted", None), ("deferred", None)])
        self.form.assert_called_once()
        self.assertNotIn(PRIVATE, self.out.getvalue() + self.err.getvalue())

    def test_storage_error_is_not_a_transient_board_outage(self):
        self.mock("jobhawk.profiles.confirmed", side_effect=OSError(PRIVATE))
        self.assertEqual(cli.main(["autopilot", "run", "--loop"]), 2)
        self.sleep.assert_not_called()
        self.search.assert_not_called()
        self.reserve.assert_not_called()
        self.assertNotIn(PRIVATE, self.out.getvalue() + self.err.getvalue())

    def test_holds_command_is_local_and_read_only(self):
        for options in ([], ["--json"]):
            self.assertEqual(cli.main(["autopilot", "holds", *options]), 0)
        self.assertEqual(self.holds.show.call_args_list, [call(False), call(True)])
        self.claim.assert_not_called()
        self.search.assert_not_called()
        self.deliver.assert_not_called()

    def test_holds_summary_requests_counts_in_text_and_json(self):
        for options in ([], ["--json"]):
            with self.subTest(options=options):
                self.holds.show.reset_mock()
                self.assertEqual(cli.main(["autopilot", "holds", "--summary", *options]), 0)
                self.holds.show.assert_called_once_with(bool(options), summary=True)
        self.claim.assert_not_called()
        self.search.assert_not_called()
        self.deliver.assert_not_called()

    def test_other_autopilot_commands_reject_summary(self):
        for args in (["run"], ["demo"], ["report"], ["status"], ["stop"], ["setup"], ["profiles"],
                     ["resumes", "fiction"], ["inbox", "--plan", "gmail", "--json"]):
            with self.subTest(command=args[0]):
                with self.assertRaises(SystemExit) as refused:
                    cli._arguments(["autopilot", *args, "--summary"])
                self.assertEqual(refused.exception.code, 2)
