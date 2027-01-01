"""Exercise title-free enrollment and delivery with a private fictional library."""

from contextlib import redirect_stdout
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from jobhawk import apply, approval, cli, cv, cv_render, delivery, dna, ledger, pilot, plans, reports, resume
import test_engine
import test_guestflow as flow
import test_hosted as pages
import test_mailapply as mail
from test_provider import greenhouse
from test_tailored_journey import CONTACT, MASTER, upload


PRIVATE = "Private template 9057"
WEAK = """Experience
Data Analyst | Example Supply | 2019 to 2022
- Kept receipts organized for store managers.
- Reviewed monthly cash invoices with the store lead.
Skills
Excel"""


class ProfileJourney(unittest.TestCase):
    def library(self):
        site = flow.GuestFlow()
        self.addCleanup(site.doCleanups)
        site.setUp()
        self.master = cv_render.render(cv.build(MASTER)[0], "classic", "docx")[0]
        site.cv.write_bytes(self.master)
        self.root = site.home / "private"
        self.root.mkdir(mode=0o700)
        for index in range(1, 34):
            title = "Accountant" if index == 1 else flow.TITLE
            text = WEAK.replace(flow.TITLE, title) if index < 33 else MASTER
            profile = dna.build(text, roles=[title])
            profile["confirmed"] = [dict(answer=PRIVATE)]
            profile["context"] = [dict(summary=PRIVATE)]
            folder = self.root / f"item{index:02}"
            folder.mkdir(mode=0o700)
            dna.save(folder, profile)
        site.command("profile", "--refresh-saved", str(self.root), "--auto-refresh", "on", expected=0)
        self.files = self.snapshot()
        self.assertEqual(len(self.files), 33)
        self.ask = self.enterContext(patch.object(approval, "_ask", return_value=True))
        self.lookup = self.enterContext(patch("jobhawk.webindex.lookup", return_value=[
            dict(url=flow.GH, title=flow.TITLE, snippet="Unverified SQL claim")]))
        self.enterContext(patch("jobhawk.webindex.lookup_provider", return_value=[]))
        return site

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob("dna.json")}

    def test_review_plan_example_requires_no_job_title_and_grants_no_applications(self):
        site = self.library()
        example = Path(__file__).resolve().parents[1] / "autopilot.profiles.example.json"
        config = site.home / "plan.json"
        config.write_bytes(example.read_bytes())
        (site.home / "master.docx").write_bytes(self.master)
        site.command("autopilot", "setup", "--plan", str(config), expected=0)
        settings = json.loads(plans.current()[1])
        self.assertFalse(settings["apply"])
        track, = settings["tracks"]
        self.assertEqual(track["auto_profile"]["count"], 33)
        self.assertNotIn("tailor", track)
        self.assertEqual(self.snapshot(), self.files)
        self.lookup.assert_not_called()

    @unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow CI includes Crawlee
    def test_documented_setup_rotates_without_exa_or_a_typed_target(self):
        site = self.library()
        sites = ("lever", "greenhouse", "ashby", "workable", "workday")
        options = [flag for name in sites for flag in ("--platform", name)]
        site.command("autopilot", "setup", "--cv", str(site.cv), "--auto-profile", "--discover-companies",
                     "--location", "Remote", "--apply", *options, answers=CONTACT + flow.NAMES + "City\n",
                     expected=0)
        _, settings, slot, due = plans.claim()
        self.assertEqual(slot, 0)
        self.assertEqual(settings["search_providers"], ["directory", "himalayas", "boards"])
        self.assertEqual(set(settings["platforms"]), set(sites))
        track, = settings["tracks"]
        self.assertEqual(track["tailor"], plans.TAILOR)
        self.assertEqual(track["auto_profile"]["families"], ["Accountant", flow.TITLE])
        with patch("time.time", return_value=due + 1):
            self.assertEqual(plans.claim()[2], 1)
        self.assertEqual(self.snapshot(), self.files)
        self.lookup.assert_not_called()
        site.open.assert_not_called()

    def test_transferable_evidence_beyond_eight_role_excerpts_cannot_count_twice(self):
        from jobhawk import profile_library, profile_match

        site = flow.GuestFlow()
        self.addCleanup(site.doCleanups)
        site.setUp()
        root = site.home / "saved"
        root.mkdir(mode=0o700)
        history = """Experience
Project Manager | Example Supply | 2022 to present
- Managed vendor contracts.
- Managed invoices.
- Managed customers.
Project Manager | Acme Supply | 2020 to 2022
- Managed vendor agreements.
- Managed renewals.
- Managed partnerships.
Skills
Excel"""
        role = "Project Manager"
        posting = "Manage vendor contracts. Track costs. Project planning and Agile delivery."
        for number, summary in enumerate(("Managed rollouts.", "Project planning and Agile delivery."), 1):
            folder = root / f"item{number}"
            folder.mkdir(mode=0o700)
            data = dna.build(f"Summary\n{summary}\n{history}", roles=[role])
            self.assertEqual(set(data["transferable"]), {"project coordination", "delivery"})
            excerpts = data["roles"][0]["evidence"]
            self.assertEqual(len(excerpts), 8)
            self.assertNotIn(summary, excerpts)
            dna.save(folder, data)
            site.command("profile", "--refresh-saved", str(root), "--auto-refresh", "on", expected=0)
            library = profile_library.load()
            choice = profile_match.choose(library, role, posting)
            if number == 1:
                self.assertIsNone(choice)
            else:
                self.assertEqual(choice.key, "P002")

    def test_inventory_does_not_authorize_or_refresh(self):
        self.library()
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(["autopilot", "profiles", "--json"]), 0)
        info = json.loads(out.getvalue())
        self.assertEqual(info["count"], 33)
        self.assertEqual(len(info["profiles"]), 33)
        self.assertEqual(info["profiles"][-1], dict(key="P033", families=[flow.TITLE]))
        self.assertEqual(set(info["families"]), {"Accountant", flow.TITLE})
        for value in (PRIVATE, str(self.root), "item33", "Alex Example", "Example Supply"):
            self.assertNotIn(value, out.getvalue())
        self.assertEqual(self.files, self.snapshot())
        self.ask.assert_not_called()
        self.lookup.assert_not_called()
        self.assertFalse((plans.root() / "settings.sqlite3").exists())

    @unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow CI includes Crawlee
    def test_decline_or_change_cannot_select_an_unapproved_profile(self):
        site = self.library()
        options = ("autopilot", "setup", "--cv", str(site.cv), "--auto-profile", "--apply", "--location", "Remote")
        self.ask.side_effect = lambda prompt, code: not code.startswith("PROFILES ")
        site.command(*options, answers=CONTACT + "City\n", expected=2)
        self.assertFalse((plans.root() / "settings.sqlite3").exists())
        self.ask.side_effect = None
        site.command(*options, answers=CONTACT + "City\n", expected=0)
        self.assertEqual(self.files, self.snapshot())
        target = self.root / "item33" / "dna.json"
        previous = json.loads(target.read_text(encoding="utf-8"))
        previous["roles"][0]["title"] = "Software Engineer"
        target.write_text(json.dumps(previous), encoding="utf-8")
        with patch("jobhawk.engine.reserve", side_effect=AssertionError("Unexpected reservation")):
            site.command("autopilot", "run", "--json", expected=2)
        self.lookup.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def check_result(self, site, report, document, letter):
        row, = report["jobs"]
        self.assertEqual(report["errors"], [])
        self.assertEqual(row["ats"]["status"], "ready")
        choice = row["profile_match"]
        self.assertEqual((choice["key"], choice["family"]), ("P033", flow.TITLE))
        self.assertGreater(choice["duties"], 0)
        self.assertIn("P033", reports.render(report))
        self.assertNotIn("P033", reports.render(report, local=False))
        self.assertNotIn("Accountant", reports.render(report, local=False))
        self.assertNotIn("Accountant", str(reports.rows(report)))
        self.assertNotIn("P033", str(reports.rows(report)))
        self.assertIn(sha256(document).hexdigest()[:10], row["cv"])
        text = resume._docx(document)
        self.assertLess(text.index("Built SQL"), text.index("Trained 12"))
        self.assertIn("SQL dashboards", letter)
        self.assertIn("Data Analyst", letter)
        self.assertNotIn("Accountant", letter)
        for value in (PRIVATE, str(self.root), "item33", "Unverified SQL claim"):
            self.assertNotIn(value, text + letter + json.dumps(report))
        self.assertEqual(site.cv.read_bytes(), self.master)
        self.assertEqual(self.snapshot(), self.files)
        self.assertEqual(len(ledger.recent(apply._folder())), 1)
        self.assertIn("PROFILES", [c.args[1].split()[0] for c in self.ask.call_args_list])
        self.assertIn("TAILOR", [c.args[1].split()[0] for c in self.ask.call_args_list])

    @unittest.skipUnless(find_spec("crawlee") and find_spec("playwright"), "Install both extras")  # check-tests: allow CI runs Chromium
    def test_last_profile_wins_while_another_family_is_searched_and_form_submits_once(self):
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
        site.command("autopilot", "setup", "--cv", str(site.cv), "--auto-profile", "--apply",
                     "--location", "Remote", "--platform", "greenhouse",
                     answers=CONTACT + flow.NAMES + "City\n", expected=0)
        self.lookup.assert_not_called()
        report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "submitted", row)
        self.assertEqual(self.lookup.call_args.args[0], "Accountant")
        data = browser.requests[-1][2]
        self.check_result(site, report, upload(data, "resume"), resume._docx(upload(data, "cover_letter")))
        with patch("time.time", return_value=report["next_check"] + 1):
            again, = pilot.once()["jobs"]
        self.assertEqual(self.lookup.call_args.args[0], flow.TITLE)
        self.assertEqual(again["status"], "held")
        self.assertEqual([r[:2] for r in browser.requests], [("GET", flow.GH), ("POST", flow.GH)])

    def mail_setup(self):
        site = self.library()
        site.green["content"] = flow.BODY + mail.INVITE
        rule = dict(mail.RULE, provider="greenhouse", company="fictional", body="{{cover_letter}}")
        plan = dict(mail=mail.MAIL, tracks=[dict(cv=site.cv.name, location="Remote", auto_profile=True)],
                    email_applications=[rule])
        config = site.home / "plan.json"
        config.write_text(json.dumps(plan), encoding="utf-8")
        site.command("autopilot", "setup", "--plan", str(config), expected=0)
        self.enterContext(patch.object(delivery.shutil, "which", return_value=str(site.home / "composio")))
        return site, rule

    @unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow CI includes Crawlee
    def test_library_change_during_attachment_staging_blocks_the_connector(self):
        self.mail_setup()
        exchange = self.enterContext(patch.object(delivery, "_exchange", return_value="{}"))
        staged = []

        def change_during_staging(fields, *args, **kwargs):
            if type(fields) is dict and "attachment" in fields:
                staged.append(Path(fields["attachment"]))
                self.assertTrue(staged[-1].read_bytes())
                selected = self.root / "item33" / "dna.json"
                selected.write_bytes(selected.read_bytes() + b" ")
            return json.dumps(fields, *args, **kwargs)

        proxy = self.enterContext(patch.object(delivery, "json", wraps=json))
        proxy.dumps.side_effect = change_during_staging
        row, = pilot.once()["jobs"]
        self.assertEqual(len(staged), 1)
        self.assertFalse(staged[0].exists())
        self.assertEqual(exchange.call_count, 0)
        self.assertEqual(row["status"], "held")

    @unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow CI includes Crawlee
    def test_email_keeps_its_separately_approved_destination_and_title(self):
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
        self.check_result(site, report, attachment, fields["body"])
        site.open.assert_not_called()
