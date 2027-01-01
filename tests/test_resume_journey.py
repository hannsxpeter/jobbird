"""Real local resume selection with a fictional board, browser and email connector."""

from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from jobhawk import apply, cli, cv, cv_render, delivery, ledger, pilot, plans, reports, resume
import test_auto_profile_journey as profiles
import test_engine
import test_guestflow as flow
import test_hosted as pages
import test_mailapply as mail
from test_provider import greenhouse
from test_tailored_journey import CONTACT, MASTER, upload


class ResumeJourney(unittest.TestCase):
    def library(self):
        self.case = profiles.ProfileJourney()
        self.addCleanup(self.case.doCleanups)
        site = self.case.library()
        self.root = site.home / "resumes"
        self.root.mkdir(mode=0o700)
        # The first file performs poorly against the verified opening.
        # The correct answer must replace the initial discovery assessment.
        wrong = MASTER.replace("Data Analyst", "Accountant").replace(
            "Built SQL dashboards with Power BI and Excel for store managers.",
            "Reviewed weekly purchase orders for the accounting team.").replace(
            "Analyzed sales trends to improve weekly orders.", "Managed vendor contracts.")
        folder = self.root / "a"
        folder.mkdir(mode=0o700)
        self.seed = folder / "FormerAccount-Resume.docx"
        self.seed.write_bytes(cv_render.render(cv.build(wrong)[0], "classic", "docx")[0])
        self.source = self.root / "z-OldClient-CV.docx"
        self.source.write_bytes(self.case.master)
        self.assertNotEqual(self.seed.read_bytes(), self.source.read_bytes())
        self.seed.chmod(0o600)
        self.source.chmod(0o600)
        (self.root / "Cover Letter.docx").write_bytes(self.case.master)
        # A private expectation must never reach a form or the mail connector.
        requests = ("Pay preference: $95,000", "Salary request: $97,000", "Desired hourly wage: $42")
        for number, line in enumerate(requests):
            private = self.root / f"Resume-Pay-{number}.docx"
            content = MASTER.replace("Skills\n", line + "\nSkills\n")
            self.assertNotEqual(content, MASTER)
            private.write_bytes(cv_render.render(cv.build(content)[0], "classic", "docx")[0])
            private.chmod(0o600)
        self.before = {path: path.read_bytes() for path in self.root.rglob("*.docx")}
        return site

    def test_preview_and_review_plan_use_no_title_or_master_and_request_no_action(self):
        site = self.library()
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(["autopilot", "resumes", str(self.root), "--json"]), 0)
        preview = json.loads(out.getvalue())
        self.assertEqual(preview["count"], 2)
        self.assertEqual(preview["skipped"], 3)
        self.assertEqual([item["key"] for item in preview["resumes"]], ["R001", "R002"])
        for value in ("OldClient", "FormerAccount", str(site.home), "Alex Example"):
            self.assertNotIn(value, out.getvalue())
        self.case.ask.assert_not_called()
        self.assertFalse((plans.root() / "settings.sqlite3").exists())
        example = Path(__file__).resolve().parents[1] / "autopilot.resumes.example.json"
        config = site.home / "plan.json"
        config.write_bytes(example.read_bytes())
        site.command("autopilot", "setup", "--plan", str(config), expected=0)
        _, plan, slot, _ = plans.claim()
        self.assertFalse(plan["apply"])
        self.assertEqual(slot, 0)
        self.assertEqual(plan["tracks"][0]["auto_profile"]["count"], 33)
        self.assertEqual(len(plan["tracks"][0]["resume_library"]["files"]), 2)
        self.assertFalse(plan["research"])
        self.case.lookup.assert_not_called()
        site.open.assert_not_called()

    @unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow CI includes Crawlee
    def test_decline_or_change_stops_before_discovery(self):
        site = self.library()
        options = ("autopilot", "setup", "--resume-library", str(self.root),
                   "--location", "Remote", "--apply", "--discover-companies")
        self.case.ask.side_effect = lambda prompt, code: not code.startswith("RESUMES ")
        site.command(*options, answers=CONTACT + "City\n", expected=2)
        self.assertFalse((plans.root() / "settings.sqlite3").exists())
        self.case.ask.side_effect = None
        site.command(*options, answers=CONTACT + "City\n", expected=0)
        self.source.write_bytes(self.seed.read_bytes())
        with patch("jobhawk.engine.reserve", side_effect=AssertionError("Unexpected reservation")):
            site.command("autopilot", "run", "--json", expected=2)
        self.case.lookup.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def verify_delivery(self, site, report, attachment, letter):
        self.case.check_result(site, report, attachment, letter)
        row, = report["jobs"]
        self.assertEqual(row["resume_match"]["key"], "R002")
        self.assertIn("Resume | R002", reports.render(report))
        self.assertNotIn("R002", reports.render(report, local=False))
        self.assertNotIn("R002", str(reports.rows(report)))
        for value in ("FormerAccount", "OldClient", "vendor contracts", "accounting team",
                      "$95,000", "$97,000", "$42"):
            self.assertNotIn(value, resume._docx(attachment) + letter + json.dumps(report))
        for path, data in self.before.items():
            self.assertEqual(path.read_bytes(), data)
        self.assertIn("RESUMES", [c.args[1].split()[0] for c in self.case.ask.call_args_list])

    @unittest.skipUnless(find_spec("crawlee") and find_spec("playwright"), "Install both extras")  # check-tests: allow CI runs Chromium
    def test_form_dispatch_replaces_the_weak_seed_and_uses_only_one_document(self):
        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        site = self.library()
        self.enterContext(patch.dict(sys.modules, {"jobhawk.hosted": pages.hosted}))
        site.green["questions"] = greenhouse()["questions"] + [flow.LETTER]
        site.green["content"] = flow.BODY + " Cover letter required."
        posting = f'<section class="job__description"><p>{site.green["content"]}</p></section>'
        extra = '<label>Cover Letter *<input name="cover_letter" type="file" accept=".docx" required></label>'
        browser.html = (pages.rendered(pages.GREENHOUSE, extra=extra).replace(pages.TITLE, flow.TITLE)
                        .replace("<main>", posting + "<main>"))
        site.command("autopilot", "setup", "--resume-library", str(self.root), "--apply",
                     "--location", "Remote", "--platform", "greenhouse",
                     answers=CONTACT + flow.NAMES + "City\n", expected=0)
        report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "submitted", row)
        payload = browser.requests[-1][2]
        self.assertIn(b'filename="Resume.docx"', payload)
        self.verify_delivery(site, report, upload(payload, "resume"), resume._docx(upload(payload, "cover_letter")))
        with patch("time.time", return_value=report["next_check"] + 1):
            repeat, = pilot.once()["jobs"]
        self.assertEqual(repeat["status"], "held")
        self.assertEqual([r[:2] for r in browser.requests], [("GET", flow.GH), ("POST", flow.GH)])

    def mail_setup(self):
        site = self.library()
        site.green["content"] = flow.BODY + mail.INVITE
        rule = dict(mail.RULE, provider="greenhouse", company="fictional", body="{{cover_letter}}")
        track = dict(resume_library="resumes", location="Remote")
        config = site.home / "plan.json"
        config.write_text(json.dumps(dict(mail=mail.MAIL, tracks=[track], email_applications=[rule])),
                          encoding="utf-8")
        site.command("autopilot", "setup", "--plan", str(config), answers=CONTACT, expected=0)
        self.enterContext(patch.object(delivery.shutil, "which", return_value=str(site.home / "composio")))
        return site, rule

    @unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow CI includes Crawlee
    def test_email_selects_non_seed_resume_with_the_same_pinned_recipient(self):
        site, rule = self.mail_setup()
        sent = []

        def exchange(argv, payload, env):
            fields = json.loads(payload)
            sent.append((fields, Path(fields["attachment"]).read_bytes()))
            return json.dumps(dict(successful=True, data=dict(id="message", labelIds=["SENT"])))

        self.enterContext(patch.object(delivery, "_exchange", side_effect=exchange))
        report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "sent", row)
        (fields, attachment), = sent
        self.assertEqual((fields["recipient_email"], fields["subject"]), (rule["to"], rule["subject"]))
        self.assertEqual(Path(fields["attachment"]).name, "CV.docx")
        self.verify_delivery(site, report, attachment, fields["body"])
        site.open.assert_not_called()

    @unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow CI includes Crawlee
    def test_changed_unselected_file_during_attachment_staging_stops_delivery(self):
        self.mail_setup()
        exchange = self.enterContext(patch.object(delivery, "_exchange", return_value="{}"))
        staged = []

        def change(fields, *args, **kwargs):
            if type(fields) is dict and "attachment" in fields:
                staged.append(Path(fields["attachment"]))
                self.seed.write_bytes(self.source.read_bytes())
            return json.dumps(fields, *args, **kwargs)

        proxy = self.enterContext(patch.object(delivery, "json", wraps=json))
        proxy.dumps.side_effect = change
        row, = pilot.once()["jobs"]
        self.assertEqual(len(staged), 1)
        self.assertFalse(staged[0].exists())
        self.assertEqual(exchange.call_count, 0)
        self.assertEqual(row["status"], "held")
