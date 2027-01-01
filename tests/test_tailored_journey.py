"""Check actual outgoing documents with an offline board, browser and mail service."""

from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from jobhawk import apply, approval, cv, cv_render, delivery, ledger, pilot, reports, resume
import test_engine
import test_guestflow as flow
import test_hosted as pages
import test_mailapply as mail
from test_provider import greenhouse


MASTER = """Alex Example
alex@example.test | 202-555-0146
Experience
Data Analyst | Example Supply | 2022 to present
- Trained 12 coordinators to review weekly order exceptions.
- Built SQL dashboards with Power BI and Excel for store managers.
- Analyzed sales trends to improve weekly orders.
Skills
SQL, Power BI, Excel
Education
Bachelor of Science | Example College | 2021"""
CONTACT = "Alex Example\nalex@example.test\n202-555-0146\n"
NOISE = "Insert a clearance from Example Authority."


def upload(data, name):
    boundary = data.split(b"\r\n", 1)[0]
    field = f'name="{name}"'.encode()
    part, = [part for part in data.split(boundary) if field in part.split(b"\r\n\r\n", 1)[0]]
    return part.split(b"\r\n\r\n", 1)[1][:-2]


@unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow full CI installs Crawlee
class TailoredJourney(unittest.TestCase):
    def candidate(self, url=flow.GH):
        site = flow.GuestFlow()
        self.addCleanup(site.doCleanups)
        site.setUp()
        self.original = cv_render.render(cv.build(MASTER)[0], "classic", "docx")[0]
        site.cv.write_bytes(self.original)
        hit = dict(url=url, title=flow.TITLE, snippet=NOISE)
        self.enterContext(patch("jobhawk.webindex.lookup", return_value=[hit]))
        self.enterContext(patch("jobhawk.webindex.lookup_provider", return_value=[]))
        self.enterContext(patch.object(approval, "_ask", return_value=True))
        return site

    def check_delivery(self, site, report, attachment, letter=None):
        row, = report["jobs"]
        self.assertEqual(report["errors"], [])
        self.assertEqual(row["ats"]["status"], "ready")
        self.assertEqual(site.cv.read_bytes(), self.original)
        self.assertNotEqual(attachment, self.original)
        text = resume._docx(attachment)
        self.assertLess(text.index("Built SQL"), text.index("Trained 12"))
        if letter is None:
            self.assertEqual(row["letter"], "None")
        else:
            self.assertIn("SQL dashboards", letter)
            self.assertIn("Alex Example", letter)
            self.assertNotIn(NOISE, letter)
        self.assertNotIn(NOISE, text)
        digest = reports.render(report)
        self.assertIn(sha256(attachment).hexdigest()[:10], row["cv"])
        self.assertIn(row["cv"], digest)
        if letter is not None:
            self.assertIn(row["letter"], digest)
        self.assertNotIn("Alex Example", json.dumps(report))
        self.assertNotIn("Dear Hiring Team", json.dumps(report))
        with patch("time.time", return_value=report["next_check"] + 1):
            repeat, = pilot.once()["jobs"]
        self.assertEqual(repeat["status"], "held")
        self.assertEqual(len(ledger.recent(apply._folder())), 1)

    @unittest.skipUnless(find_spec("playwright"), "Install apply extra")  # check-tests: allow CI runs Chromium
    def test_verified_form_receives_the_selected_cv_and_required_letter_once(self):
        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        site = self.candidate()
        self.enterContext(patch.dict(sys.modules, {"jobhawk.hosted": pages.hosted}))
        site.green["questions"] = greenhouse()["questions"] + [flow.LETTER]
        site.green["content"] = flow.BODY + " Cover letter required."
        posting = f'<section class="job__description"><p>{site.green["content"]}</p></section>'
        extra = '<label>Cover Letter *<input name="cover_letter" type="file" accept=".docx" required></label>'
        browser.html = (pages.rendered(pages.GREENHOUSE, extra=extra).replace(pages.TITLE, flow.TITLE)
                        .replace("<main>", posting + "<main>"))
        site.command("autopilot", "setup", "--cv", str(site.cv), "--title", flow.TITLE,
                     "--location", "Remote", "--apply", "--tailor", "--platform", "greenhouse",
                     answers=CONTACT + flow.NAMES + "City\n", expected=0)
        self.assertEqual(browser.requests, [])
        report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "submitted", row)
        data = browser.requests[-1][2]
        letter = upload(data, "cover_letter")
        self.assertIn(sha256(letter).hexdigest()[:10], row["letter"])
        self.check_delivery(site, report, upload(data, "resume"), resume._docx(letter))
        self.assertEqual([r[:2] for r in browser.requests], [("GET", flow.GH), ("POST", flow.GH)])
        self.assertEqual(ledger.recent(apply._folder())[0]["status"], "confirmed")

    @unittest.skipUnless(find_spec("playwright"), "Install apply extra")  # check-tests: allow CI runs Chromium
    def test_lever_uses_only_the_selected_cv(self):
        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        site = self.candidate(flow.URL)
        site.command("autopilot", "setup", "--cv", str(site.cv), "--title", flow.TITLE,
                     "--location", "Remote", "--apply", "--tailor", answers=CONTACT + "City\n", expected=0)
        report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "submitted", row)
        data = browser.requests[-1][2]
        self.assertEqual(data.count(b'filename="'), 1)
        self.check_delivery(site, report, upload(data, "resume"))
        self.assertEqual([r[:2] for r in browser.requests], [("GET", flow.URL + "/apply"),
                                                           ("POST", flow.URL + "/apply")])

    @unittest.skipUnless(find_spec("playwright"), "Install apply extra")  # check-tests: allow CI runs Chromium
    def test_required_motivation_letter_cannot_disappear_on_a_cv_only_form(self):
        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        site = self.candidate()
        self.enterContext(patch.dict(sys.modules, {"jobhawk.hosted": pages.hosted}))
        site.green["questions"] = greenhouse()["questions"]
        site.green["content"] = flow.BODY + " Please attach a motivation letter."
        posting = f'<section class="job__description"><p>{site.green["content"]}</p></section>'
        browser.html = (pages.rendered(pages.GREENHOUSE).replace(pages.TITLE, flow.TITLE)
                        .replace("<main>", posting + "<main>"))
        site.command("autopilot", "setup", "--cv", str(site.cv), "--title", flow.TITLE,
                     "--location", "Remote", "--apply", "--tailor", "--platform", "greenhouse",
                     answers=CONTACT + flow.NAMES + "City\n", expected=0)
        row, = pilot.once()["jobs"]
        self.assertEqual(row["status"], "held", row)
        self.assertNotIn("POST", [r[0] for r in browser.requests])
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_a_letter_cannot_clear_a_missing_qualification(self):
        site = self.candidate()
        site.green["questions"] = greenhouse()["questions"] + [flow.LETTER]
        site.green["content"] = flow.BODY + " Cover letter required. Local permit required."
        site.command("autopilot", "setup", "--cv", str(site.cv), "--title", flow.TITLE,
                     "--location", "Remote", "--apply", "--tailor", "--platform", "greenhouse",
                     answers=CONTACT + flow.NAMES + "City\n", expected=0)
        with patch("jobhawk.engine.reserve", side_effect=AssertionError("Unexpected reservation")) as reserve:
            row, = pilot.once()["jobs"]
        self.assertEqual(row["status"], "held", row)
        self.assertFalse(row["suitability"]["ready"])
        self.assertEqual(ledger.recent(apply._folder()), [])
        reserve.assert_not_called()
        site.open.assert_not_called()

    def test_email_rule_uses_selected_document_and_generated_body_once(self):
        site = self.candidate()
        site.green["content"] = flow.BODY + mail.INVITE
        rule = dict(mail.RULE, provider="greenhouse", company="fictional", body="{{cover_letter}}")
        plan = dict(apply=False, mail=mail.MAIL, tracks=[dict(mail.TRACK, cv=site.cv.name, tailor=True)],
                    email_applications=[rule])
        config = site.home / "plan.json"
        config.write_text(json.dumps(plan), encoding="utf-8")
        site.command("autopilot", "setup", "--plan", str(config), answers=CONTACT + "City\n", expected=0)
        sent = []

        def exchange(argv, payload, env):
            fields = json.loads(payload)
            sent.append((fields, Path(fields["attachment"]).read_bytes()))
            return json.dumps(dict(successful=True, data=dict(id="message", labelIds=["SENT"])))

        self.enterContext(patch.object(delivery.shutil, "which", return_value=str(site.home / "composio")))
        self.enterContext(patch.object(delivery, "_exchange", side_effect=exchange))
        report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "sent", row)
        fields, attachment = sent[0]
        self.assertEqual((fields["recipient_email"], fields["subject"]), (rule["to"], rule["subject"]))
        self.assertIn(sha256(fields["body"].encode()).hexdigest()[:10], row["letter"])
        self.assertFalse(Path(fields["attachment"]).exists())
        self.check_delivery(site, report, attachment, fields["body"])
        self.assertEqual(len(sent), 1)
        site.open.assert_not_called()
