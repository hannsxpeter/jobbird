"""One fully offline pass through enrollment, search, verification, Chromium and reports."""
from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
import unittest
from unittest.mock import patch

from jobhawk import cli, ledger, plans
import test_engine
from test_submissions import BODY, TITLE, URL, document


@unittest.skipUnless(find_spec("playwright") and find_spec("crawlee"), "Install apply and crawl extras")  # check-tests: allow full CI installs both extras
class Workflow(unittest.TestCase):
    def test_local_run_from_cv_to_receipt(self):
        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        browser.ask.side_effect = None
        browser.ask.return_value = True
        cv = browser.root / "applicant.docx"
        cv.write_bytes(document())
        self.enterContext(patch("jobhawk.sources.sleep"))
        self.enterContext(patch("jobhawk.plans._offer", return_value=False))
        self.enterContext(patch("jobhawk.webindex.lookup", return_value=[]))
        hit = {"url": URL, "title": TITLE, "snippet": BODY}
        self.enterContext(patch("jobhawk.webindex.lookup_provider",
                                side_effect=lambda _, p: [hit] if p == "lever" else []))
        self.enterContext(patch("jobhawk.webindex._search", side_effect=AssertionError("Unexpected search")))
        with redirect_stdout(StringIO()), patch("jobhawk.apply._terminal", return_value=True), \
                patch("builtins.input", side_effect=["", "", "-", "Example City"]):
            self.assertEqual(cli.main(["autopilot", "setup", str(cv), "--location", "Remote", "--apply"]), 0)
        self.assertEqual(browser.requests, [])
        self.assertEqual([c.args[1].split()[0] for c in browser.ask.call_args_list], ["APPLY", "ENABLE"])
        with redirect_stdout(StringIO()) as out, patch("jobhawk.apply._terminal", return_value=False):
            self.assertEqual(cli.main(["autopilot", "run", "--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["errors"], [])
        self.assertEqual([(j["url"], j["status"]) for j in report["jobs"]], [(URL, "submitted")])
        self.assertEqual([r[:2] for r in browser.requests], [("GET", URL + "/apply"), ("POST", URL + "/apply")])
        self.assertIn(cv.read_bytes(), browser.requests[1][2])
        self.assertEqual(ledger.recent(browser.root / ".jobhawk" / "applications")[0]["status"], "confirmed")
        self.assertEqual(plans.current()[-1], report["run_id"])
        self.assertNotIn("alex@example.test", out.getvalue())
        self.assertEqual(browser.ask.call_count, 2)
