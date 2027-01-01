"""Fictional applications exercise the real Autopilot gates, pacing store and reports."""

from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
import unittest
from unittest.mock import patch

from jobhawk import apply, cli, engine, ledger, pilot, plans
import test_engine
import test_mailapply as mail
from test_autopilot import HIT
from test_submissions import OTHER, TITLE, URL, document, listing


class HoldJourney(unittest.TestCase):
    def test_plan_replacement_starts_fresh_but_preserves_pacing_and_old_files(self):
        from jobhawk import holds
        from test_autopilot import PilotTests
        case = PilotTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.assertEqual(case.setup_plan(apply=True), 0)
        case.submit.return_value = engine.PreflightHold("Unavailable.")
        report = pilot.once()
        prior = plans.current()
        self.assertTrue(holds.previous(prior[0]))
        path = plans.root() / "reports" / (report["run_id"] + ".json")
        original = path.read_bytes()
        self.assertEqual(case.setup_plan(apply=True), 0)
        current = plans.current()
        self.assertNotEqual(current[0], prior[0])
        self.assertEqual(current[3], prior[3])
        self.assertEqual(holds.previous(current[0]), [])
        self.assertIsNone(current[-1])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(pilot.once()["mode"], "waiting")
        case.submit.assert_called_once()

    def test_email_rule_changed_then_next_job_then_same_recipient_reverified(self):
        case = mail.MailApply()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.rows.append(mail.opening(mail.OTHER, mail.DUTIES, company="paper"))
        self.assertEqual(case.enroll(mail.RULE, apply=True), 0)
        case.verify.side_effect = lambda info: mail.posting(mail.opening(description=mail.DUTIES))
        report = pilot.once()
        a, b = report["jobs"]
        self.assertEqual((a["url"], a["status"], b["url"], b["status"]),
                         (mail.URL, "held", mail.OTHER, "submitted"))
        case.exchange.assert_not_called()
        self.assertEqual(case.form.call_count, 1)
        self.assertEqual(case.form.call_args.args[0], mail.OTHER)
        self.assertEqual(ledger.recent(apply._folder()), [])
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(["autopilot", "holds", "--summary", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), dict(total=1, recheck=1, review=0, screen=0))
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(["autopilot", "holds", "--json"]), 0)
        item, = json.loads(out.getvalue())["holds"]
        self.assertEqual((item["url"], item["kind"]), (mail.URL, "recheck"))
        self.assertNotIn(mail.RULE["to"], out.getvalue())
        case.rows = []
        with patch("time.time", return_value=report["next_check"] + 1):
            empty = pilot.once()
        self.assertEqual(empty["holds"], [item])
        self.assertEqual(empty["jobs"], [])
        case.exchange.assert_not_called()
        case.verify.side_effect = case.fresh
        case.rows = [mail.opening()]
        with patch("time.time", return_value=empty["next_check"] + 1):
            next_report = pilot.once()
        self.assertEqual(next_report["jobs"][0]["status"], "sent")
        self.assertEqual(next_report["holds"], [])
        case.exchange.assert_called_once()
        with patch("time.time", return_value=next_report["next_check"] + 900000):
            self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        case.exchange.assert_called_once()

    @unittest.skipUnless(find_spec("playwright") and find_spec("crawlee"), "Install apply and crawl extras")  # check-tests: allow full CI installs Chromium
    def test_blocked_form_yields_to_second_employer_and_rechecks_on_another_pass(self):
        # Pacing starts at completion. Browser startup time must not shorten the simulated wait.
        clock = self.enterContext(patch("time.time", return_value=1800000000))
        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        browser.ask.side_effect = None
        browser.ask.return_value = True
        cv = browser.root / "test.docx"
        cv.write_bytes(document())
        coverage = {key: {"status": "ok"} for key in ("exa", "himalayas", "boards")}
        search = dict(source="fallback", errors=[], coverage=coverage,
                      jobs=[dict(HIT, title=TITLE, company=name, url=url)
                            for name, url in (("fictional", URL), ("second", OTHER))])
        self.enterContext(patch("jobhawk.hunt.report", return_value=search))
        self.enterContext(patch("jobhawk.plans._offer", return_value=False))
        self.enterContext(redirect_stdout(StringIO()))
        with patch("jobhawk.apply._terminal", return_value=True), \
                patch("builtins.input", side_effect=["", "", "-", "Example City"]):
            self.assertEqual(cli.main(["autopilot", "setup", str(cv), "--location", "Remote", "--apply"]), 0)

        blocked = True

        def board(host, path):
            first = "/fictional?" in path
            browser.html = "<p>Unavailable</p>" if first and blocked else test_engine.HTML
            return [listing(URL if first else OTHER)]

        browser.fetch.side_effect = board
        with patch.object(engine, "release_preflight", wraps=engine.release_preflight) as release:
            report = pilot.once()
        self.assertEqual([r["status"] for r in report["jobs"]], ["held", "submitted"])
        release.assert_called_once()
        self.assertEqual([r[:2] for r in browser.requests], [("GET", URL + "/apply"), ("GET", OTHER + "/apply"),
                                                             ("POST", OTHER + "/apply")])
        self.assertIn(cv.read_bytes(), browser.requests[-1][2])
        self.assertEqual([row["company"] for row in ledger.recent(apply._folder())], ["second"])
        self.assertEqual(pilot._latest()["holds"][0]["url"], URL)
        self.assertEqual(pilot.once()["mode"], "waiting")
        self.assertEqual(len(browser.requests), 3)
        blocked = False
        self.assertEqual(report["holds"][0]["recheck_after"], clock.return_value + 3600)
        clock.return_value = report["next_check"] + 1
        later = pilot.once()
        self.assertEqual(later["jobs"][0]["status"], "submitted")
        self.assertNotIn(URL, [r["url"] for r in later["holds"]])
        self.assertEqual([r[:2] for r in browser.requests[3:]], [("GET", URL + "/apply"), ("POST", URL + "/apply")])
        self.assertEqual([row["status"] for row in ledger.recent(apply._folder())], ["confirmed"] * 2)
        self.assertEqual(plans.current()[-1], later["run_id"])
