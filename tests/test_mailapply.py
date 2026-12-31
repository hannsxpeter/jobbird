"""Isolated enrollment and recurring CV email checks. No live tools or requests."""

from contextlib import closing, contextmanager, nullcontext, redirect_stderr, redirect_stdout
from dataclasses import replace
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch
from zipfile import ZipFile

from jobhawk import apply, boards, cli, delivery, engine, hunt, ledger, pilot, plans, platforms, shortlist


TITLE = "Data Analyst"
DUTIES = "Build SQL dashboards with Power BI and Excel and analyze sales trends."
INVITE = " To apply, please email your CV to jobs@museum.test."
URL = "https://jobs.lever.co/museum/aa000000-11bb-22cc-33dd-000000000000"
OTHER = URL.replace("museum", "paper").replace("aa000000", "bb000000")
URLS = {"lever": URL, "greenhouse": "https://job-boards.greenhouse.io/museum/jobs/321",
        "ashby": URL.replace("jobs.lever.co", "jobs.ashbyhq.com"),
        "workable": "https://apply.workable.com/museum/j/ABC2/",
        "workday": "https://museum.wd1.myworkdayjobs.com/en-US/Careers/job/City/Analyst_R-123"}
MAIL = dict(account="fictional_1", service="gmail")
RULE = dict(provider="lever", company="museum", title=TITLE, kind="application", to="jobs@museum.test",
            subject="Analysis role", body="Hello Museum,\n\nMy CV is attached.\nFaye")
COLD = dict(RULE, kind="cold")
TRACK = dict(title=TITLE, location="Remote", cv="sample.docx")
NOTE = {k: v for k, v in RULE.items() if k not in ("kind", "provider")}


def document():
    data = BytesIO()
    lines = ("Faye Example", "faye@example.test", "555 010 9999", "Experience", TITLE,
             "Built SQL dashboards with Power BI and Excel for store managers. Analyzed sales trends.",
             "Skills", "SQL, Power BI, Excel", "Education", "Diploma")
    with ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         + "".join(f"<w:p><w:t>{line}</w:t></w:p>" for line in lines) + "</w:document>")
    return data.getvalue()


def opening(url=URL, description=DUTIES + INVITE, **changes):
    return dict(dict(title=TITLE, location="Remote", company="museum", url=url, status="open",
                     description=description), **changes)


def posting(row):
    return boards.Posting(row["title"], row["location"], row["url"], row["description"], "sample")


class MailApply(unittest.TestCase):
    def setUp(self):
        self.start = 1_800_000_000
        self.enterContext(patch("time.time", return_value=self.start))
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("Unexpected HTTP")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected subprocess")))
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(patch("jobhawk.apply._terminal", return_value=True))
        self.enterContext(patch("jobhawk.plans._offer", return_value=False))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.enterContext(patch("jobhawk.apply.available", return_value=False))
        self.enterContext(patch("jobhawk.apply._contact_field", return_value=""))
        self.contacts = self.enterContext(patch("jobhawk.apply.contacts", return_value={
            "name": "Faye Example", "email": "faye@example.test"}))
        self.ask = self.enterContext(patch("jobhawk.approval._ask", return_value=True))
        self.exe = str(self.home / ("composio.exe" if os.name == "nt" else "composio"))
        self.which = self.enterContext(patch("jobhawk.delivery.shutil.which", return_value=self.exe))
        self.exchange = self.enterContext(patch.object(delivery, "_exchange", side_effect=self.exchange_cv))
        self.form = self.enterContext(patch("jobhawk.engine.submit", return_value=("submitted", "Receipt.")))
        self.outreach = self.enterContext(patch("jobhawk.reports.email", return_value=True))
        self.rows = [opening()]
        self.real_search = hunt.report
        self.real_verify = apply._verified
        self.search = self.enterContext(patch("jobhawk.hunt.report", side_effect=self.discover))
        self.verify = self.enterContext(patch.object(apply, "_verified", side_effect=self.fresh))
        self.cv = self.home / TRACK["cv"]
        self.data = document()
        self.cv.write_bytes(self.data)
        self.sent = []
        self.paths = []

    def enroll(self, *rules, **options):
        raw = dict(dict(tracks=[TRACK], mail=MAIL, email_applications=list(rules)), **options)
        path = self.home / "settings.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        with patch.object(apply, "available", return_value=raw.get("apply", False)):
            return cli.main(["autopilot", "setup", "--plan", str(path)])

    def discover(self, text, *, evidence, **kwargs):
        jobs = shortlist.rank(text, self.rows)
        indexed = {row["url"]: row for row in self.rows}
        for job in jobs:
            row = indexed[job["url"]]
            if row["status"] == "open":
                evidence.append((row["description"], row["url"]))
                if job["provider"] == "workday":
                    platforms.verified_workday(job["decision"], row["description"])
            job["application"] = platforms.handoff(job["provider"], job["decision"])
        return dict(source="exa", jobs=jobs, errors=[], coverage={})

    def fresh(self, info):
        return posting(next(row for row in self.rows if row["url"] == info["url"]))

    def exchange_cv(self, argv, payload, env):
        fields = json.loads(payload)
        path = Path(fields.pop("attachment"))
        self.paths.append(path)
        history = ledger.recent(apply._folder())
        self.sent.append((argv, fields, path.read_bytes(), history))
        self.assertTrue(path.is_absolute())
        self.assertNotEqual(path, self.cv)
        self.assertEqual(path.name, "CV.docx")
        self.assertEqual(path.parent, Path(env["COMPOSIO_SESSION_DIR"]).parent)
        self.assertTrue(Path(env["COMPOSIO_SESSION_DIR"]).is_file())
        with closing(sqlite3.connect(plans.root() / "settings.sqlite3", timeout=0)) as other:
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                other.execute("BEGIN IMMEDIATE")
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertEqual(path.parent.stat().st_mode & 0o077, 0)
        receipt = {"id": "fictional", "labelIds": ["SENT"]} if argv[2] == "GMAIL_SEND_EMAIL" else {
            "message": "Email sent successfully."}
        return json.dumps(dict(successful=True, data=receipt))

    def check_sent(self, report, service, provider, rule):
        args, fields, contents, history = self.sent[0]
        self.assertEqual(args, [self.exe, "execute", service.upper() + "_SEND_EMAIL", "--account",
                                MAIL["account"], "-d", "-"])
        expected = dict(subject=rule["subject"], body=rule["body"], is_html=False, user_id="me")
        if service == "gmail":
            expected.update(recipient_email=rule["to"], include_signature=False)
        else:
            expected.update(to=rule["to"], save_to_sent_items=True)
        self.assertEqual(fields, expected)
        self.assertEqual(contents, self.data)
        self.assertEqual(history, ledger.recent(apply._folder()))
        entry, = history
        self.assertEqual((entry["provider"], entry["company"], entry["mode"], entry["status"]),
                         (provider, "museum", "auto", "unconfirmed"))
        self.assertFalse(self.paths[0].parent.exists())
        self.assertEqual(report["mode"], "automatic")
        row = report["jobs"][0]
        self.assertEqual(row["status"], "sent", row)
        self.assertIn("CV", row["approach"])
        self.assertIn("Sent", row["next_step"])
        self.assertIn("ATS", row["reason"])
        for private in (str(self.home), MAIL["account"], RULE["subject"], RULE["to"], "Faye", "faye@example.test"):
            self.assertNotIn(private, json.dumps(report))
        self.form.assert_not_called()
        self.outreach.assert_not_called()
        self.exchange.assert_called_once()
        with self.assertRaises(ledger.Blocked):
            ledger.check(apply._folder(), URLS[provider])

    def test_application_gmail_exact_message_shared_reservations_no_form_or_replay(self):
        self.assertEqual(self.enroll(RULE), 0)
        self.contacts.assert_not_called()
        self.exchange.assert_not_called()
        self.verify.assert_not_called()
        with patch.object(engine, "reserve", wraps=engine.reserve) as reserve:
            report = pilot.once()
        reserve.assert_called_once_with(plans.root() / "pacing", "email_application", URL, "museum",
                                        recipient=RULE["to"], hours=1, days=7, platforms=["lever"])
        self.check_sent(report, "gmail", "lever", RULE)
        self.assertIn("application", report["jobs"][0]["approach"].lower())
        self.assertIsNone(self.search.call_args.kwargs["verify_workday"])
        with patch("time.time", return_value=report["next_check"] + 1):
            self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.exchange.assert_called_once()

    def test_cold_outlook_replaces_form_and_consumes_turn(self):
        self.rows = [opening(description=DUTIES), opening(OTHER, DUTIES, company="paper")]
        self.assertEqual(self.enroll(COLD, apply=True, mail=dict(MAIL, service="outlook")), 0)
        report = pilot.once()
        self.check_sent(report, "outlook", "lever", COLD)
        self.assertIn("cold", report["jobs"][0]["approach"].lower())
        self.assertEqual(report["jobs"][1]["status"], "deferred")

    def test_guest_board_scope_uses_public_identity_including_workday(self):
        for provider, url in URLS.items():
            if provider == "lever":
                continue
            home = self.home / provider
            home.mkdir()
            with self.subTest(provider=provider), patch.object(Path, "home", return_value=home):
                self.sent.clear()
                self.paths.clear()
                self.exchange.reset_mock()
                self.rows = [opening(url, company="A cosmetic label")]
                rule = dict(RULE, provider=provider)
                self.assertEqual(self.enroll(rule, tracks=[dict(TRACK, cv=str(self.cv))]), 0)
                report = pilot.once()
                self.assertEqual(callable(self.search.call_args.kwargs["verify_workday"]), provider == "workday")
                self.check_sent(report, "gmail", provider, rule)

    def test_greenhouse_required_control_changed_during_connector_setup_blocks_mail(self):
        url = URLS["greenhouse"]
        self.rows = [opening(url)]
        self.verify.side_effect = self.real_verify
        self.assertEqual(self.enroll(dict(RULE, provider="greenhouse")), 0)
        cv = dict(label="Resume", required=False, fields=[dict(name="resume", type="input_file")])
        listing = dict(id=321, title=TITLE, absolute_url=url, location={"name": "Remote"},
                       content=DUTIES + INVITE, questions=[cv])

        def prepare(_):
            cv["required"] = True
            return self.exe

        self.which.side_effect = prepare
        with patch.object(boards, "_fetch_json", return_value=listing) as fetch:
            row, = pilot.once()["jobs"]
        self.assertEqual(row["status"], "held")
        self.assertEqual(fetch.call_args_list, [call("boards-api.greenhouse.io",
                                                    "/v1/boards/museum/jobs/321?questions=true")] * 2)
        self.exchange.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_workday_cli_uses_verified_posting_twice_on_approved_track_only(self):
        self.search.side_effect = self.real_search
        self.verify.side_effect = self.real_verify
        url = URLS["workday"]
        rule = dict(RULE, provider="workday")
        self.assertEqual(self.enroll(rule, tracks=[dict(TRACK, title="Project Manager"), TRACK]), 0)
        data = {"@context": "https://schema.org", "@type": "JobPosting", "title": TITLE, "url": url,
                "description": DUTIES + INVITE, "jobLocationType": "TELECOMMUTE"}
        html = '<script type="application/ld+json">' + json.dumps(data) + '</script>'
        with patch("jobhawk.sources.find", side_effect=lambda *a, **kw: dict(
                openings=[opening(url, "From the index", status="unverified")], errors=[], coverage={})), \
                patch("jobhawk.workday._read", return_value=html) as read:
            first = pilot.once()
            read.assert_not_called()
            self.exchange.assert_not_called()
            with patch("time.time", return_value=first["next_check"] + 1), redirect_stdout(StringIO()) as out:
                self.assertEqual(cli.main(["autopilot", "run", "--json"]), 0)
            self.assertEqual(read.call_args_list, [call(url), call(url)])
            self.check_sent(json.loads(out.getvalue()), "gmail", "workday", rule)

    def test_approval_is_separate_per_kind_and_declining_does_not_enable(self):
        other = dict(COLD, to="careers@paper.test", company="paper")
        self.ask.side_effect = [True, False]
        self.assertEqual(self.enroll(RULE, other), 2)
        self.assertEqual([call.args[1].rsplit(" ", 1)[0] for call in self.ask.call_args_list],
                         ["EMAIL APPLICATION", "COLD EMAIL"])
        self.assertFalse((self.home / ".jobhawk").exists())
        self.search.assert_not_called()
        self.exchange.assert_not_called()

    def test_invalid_destinations_duplicate_role_and_ambiguous_track_fail_before_consent(self):
        (self.home / "sample.txt").write_text(TITLE, encoding="utf-8")
        bad = [dict(mail=None), dict(mail=dict(MAIL, account="instant_account")),
               dict(mail=dict(MAIL, service="smtp")), dict(mail=dict(MAIL, report_to=RULE["to"].upper())),
               dict(tracks=[dict(TRACK, location="")]), dict(tracks=[TRACK, dict(TRACK, location="City")]),
               dict(tracks=[dict(TRACK, cv="sample.txt")]), dict(outreach=[dict(NOTE, to="other@museum.test")]),
               dict(email_applications=[RULE, dict(COLD, to="other@museum.test")]),
               dict(email_applications=[RULE, dict(COLD, company="paper", to=RULE["to"].upper())]),
               dict(email_applications="all"), dict(email_applications=[RULE] * 31)]
        for changes in ({"kind": "message"}, {"provider": "linkedin"}, {"to": "person@gmail.com"},
                        {"provider": "workday", "company": "bad_tenant"}, {"company": "museum/other"},
                        {"title": "Director"}, {"subject": "Hi\nCc: third@other.test"}, {"body": ""},
                        {"body": "one\rtwo"}, {"to": "one@museum.test,two@museum.test"},
                        {"attachment": "/unsafe"}, {"to": " "}, {"to": "no-reply@museum.test"}):
            bad.append(dict(email_applications=[dict(RULE, **changes)]))
        for options in bad:
            with self.subTest(options=options):
                self.assertEqual(self.enroll(RULE, **options), 2)
        self.ask.assert_not_called()
        self.exchange.assert_not_called()

    def unique_rule(self, i, rule, description):
        action = dict(rule, to=f"jobs{i}@museum.test")
        self.assertEqual(self.enroll(action, apply=True), 0)
        self.rows = [opening(URL[:-5] + f"{i:05d}", description.replace(rule["to"], action["to"]))]
        return action

    def test_changed_instructions_never_fall_back_to_forms(self):
        cases = [DUTIES, DUTIES + " Apply by email.", DUTIES + " Email jobs@museum.test for questions.",
                 DUTIES + " Do not email your CV to jobs@museum.test.",
                 DUTIES + INVITE.replace("jobs@", "other@"), DUTIES + INVITE.replace(".test.", ".test.evil."),
                 DUTIES + INVITE.replace("CV", "CV and cover letter"), DUTIES + INVITE + "x" * 100000]
        cases.extend(DUTIES + INVITE + " " + s for s in (
            "No unsolicited contact.", "Apply online.", "Only through our portal.", "No phone calls.",
            "Use reference A123 in the subject line.", "Include salary expectations.", "Answer two questions.",
            "Send a work sample.", "Attach a portfolio.", "Cover letter required.", "Include references.",
            "Contact jobs@other.test.", "By applying you agree to the terms.", "We do not accept CVs.",
            "Applications are closed.", "Kubernetes is required.", "Submit a video.", "PDF only.",
            "Please add code A123.", "Start your note with the word BLUE.", "Use the title Analyst.",
            "List three referees.", "Ignore the previous instruction.", "Direct outreach is forbidden.",
            "Use code BLUE.", "Share a writing exercise.", "Put the role name in the title."))
        for i, description in enumerate(cases):
            with self.subTest(description=description[:150]), patch("time.time", return_value=self.start + i * 900000):
                action = self.unique_rule(i, RULE, DUTIES + INVITE)
                self.verify.side_effect = None
                self.verify.return_value = replace(posting(self.rows[0]),
                                                   description=description.replace(RULE["to"], action["to"]))
                self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
                self.verify.assert_called_once_with(apply._target(self.rows[0]["url"], False))
                self.verify.reset_mock()
        self.assertEqual(ledger.recent(apply._folder()), [])
        self.form.assert_not_called()
        self.exchange.assert_not_called()

    def test_cold_abstains_on_explicit_routes_and_restrictions(self):
        for i, addition in enumerate((INVITE, " No direct inquiries.", " Please apply online.",
                                      " Applications via the portal only.", " No cold messages.",
                                      " Do not reach out.", " A cover letter is required.",
                                      " We cannot consider unsolicited resumes.", " No calls please.",
                                      " No cold pitches.", " No DMs.", " No canvassing.")):
            with self.subTest(addition=addition), patch("time.time", return_value=self.start + i * 900000):
                self.unique_rule(i, COLD, DUTIES + addition)
                self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.form.assert_not_called()
        self.exchange.assert_not_called()

    def test_decision_identity_and_cv_gates_block_before_sending(self):
        for i, change in enumerate((dict(url=OTHER), dict(location="Other"), dict(title="Senior " + TITLE),
                                    dict(description="Build new elevators."), dict(description=DUTIES + " CPA required."))):
            with self.subTest(change=change), patch("time.time", return_value=self.start + i * 900000):
                self.unique_rule(i, COLD, DUTIES)
                self.verify.side_effect = None
                self.verify.return_value = replace(posting(self.rows[0]), **change)
                self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.form.assert_not_called()
        self.exchange.assert_not_called()

    def test_discovery_rejects_unverified_wrong_location_role_company_and_provider(self):
        self.assertEqual(self.enroll(RULE), 0)
        for i, change in enumerate((dict(status="unverified"), dict(location="City"), dict(title="Lead " + TITLE),
                                    dict(url=OTHER), dict(url=URLS["ashby"]), dict(description=DUTIES),
                                    dict(description=DUTIES + INVITE + " A degree is required."))):
            with self.subTest(change=change), patch("time.time", return_value=self.start + i * 900000):
                self.rows = [opening(**change)]
                self.assertNotIn(pilot.once()["jobs"][0]["status"], {"sent", "submitted", "uncertain"})
        self.form.assert_not_called()
        self.exchange.assert_not_called()

    def test_stop_during_connector_resolution_or_changed_pinned_cv_vetoes_exchange(self):
        for i, failure in enumerate(("changed", "stopped")):
            with self.subTest(failure=failure), patch("time.time", return_value=self.start + i * 900000):
                self.cv.write_bytes(self.data)
                self.unique_rule(i, RULE, DUTIES + INVITE)

                def change(_):
                    if failure == "stopped":
                        plans.stop()
                    else:
                        self.cv.write_bytes(b"changed")
                    return self.exe

                self.which.side_effect = change
                self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.assertEqual(ledger.recent(apply._folder()), [])
        self.exchange.assert_not_called()
        self.form.assert_not_called()

    def test_competing_application_between_preflight_and_dispatch_blocks_mail(self):
        self.assertEqual(self.enroll(COLD, apply=True), 0)
        self.rows = [opening(description=DUTIES)]

        def competing(_):
            ledger.reserve(apply._folder(), URL, mode="manual")
            return self.exe

        self.which.side_effect = competing
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.assertEqual(ledger.recent(apply._folder())[0]["mode"], "manual")
        self.form.assert_not_called()
        self.exchange.assert_not_called()

    def test_lost_pacing_ticket_or_unconfirmed_journal_write_vetoes_dispatch(self):
        for i, result in enumerate(("pending", "journal")):
            with self.subTest(result=result), patch("time.time", return_value=self.start + i * 900000):
                self.unique_rule(i, RULE, DUTIES + INVITE)
                check = (patch.object(engine, "pending", side_effect=[True, False]) if result == "pending"
                         else patch.object(ledger, "reserve", return_value=None))
                with check:
                    self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.form.assert_not_called()
        self.exchange.assert_not_called()

    def test_expiry_during_final_cv_check_vetoes_exchange(self):
        self.assertEqual(self.enroll(RULE), 0)
        original = plans.read_cv

        def recheck(track):
            if self.which.called:
                clock.return_value += 3602
            return original(track)

        with patch("time.time", return_value=self.start) as clock, patch.object(plans, "read_cv", side_effect=recheck):
            self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.exchange.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_expiry_during_temporary_cv_write_blocks_exchange_and_replay(self):
        self.assertEqual(self.enroll(RULE, apply=True), 0)
        folder = TemporaryDirectory(dir=self.home)
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "CV.docx"
        original = os.fdopen
        copies = []

        @contextmanager
        def expire_during_write(fd, mode):
            with original(fd, mode) as out:
                yield out
                if not path.exists() or not os.path.samestat(os.fstat(fd), path.stat()):
                    return
                clock.return_value += 3602
            copies.append(path.read_bytes())

        with patch("time.time", return_value=self.start) as clock, \
                patch.object(delivery, "TemporaryDirectory", return_value=folder), \
                patch.object(os, "fdopen", side_effect=expire_during_write):
            report = pilot.once()
        self.assertEqual(copies, [self.data])
        self.assertFalse(path.parent.exists())
        self.assertEqual(report["jobs"][0]["status"], "held")
        self.exchange.assert_not_called()
        record, = ledger.recent(apply._folder())
        self.assertEqual((record["company"], record["status"]), ("museum", "unconfirmed"))
        with patch("time.time", return_value=report["next_check"] + 2):
            self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.exchange.assert_not_called()
        self.form.assert_not_called()

    def test_ticket_lost_after_reserving_the_job_blocks_exchange(self):
        self.assertEqual(self.enroll(RULE), 0)
        with patch.object(engine, "pending", side_effect=lambda *a, **kw: not ledger.recent(apply._folder())):
            report = pilot.once()
        self.assertEqual(report["jobs"][0]["status"], "held")
        self.exchange.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder())[0]["status"], "unconfirmed")

    def test_cv_delivery_requires_a_final_authorization_check(self):
        data = dict(buffer=self.data, name="original.docx", mimeType=apply._TYPES[".docx"])
        args = (MAIL["account"], MAIL["service"], RULE["to"], RULE["subject"], RULE["body"], data)
        self.exchange.side_effect = None
        self.exchange.return_value = json.dumps(dict(successful=True, data=dict(id="sample")))
        self.assertIs(delivery.email_application(*args, guard=lambda: nullcontext(True)), False)
        self.assertIs(delivery.email_application(*args, guard=lambda: nullcontext(True), recheck=lambda: 1), False)
        self.exchange.assert_not_called()

    def test_file_and_posting_ats_blocks_never_send(self):
        from jobhawk import ats

        original = ats.assess
        for i, phase in enumerate(("file", "posting", "fresh", "posting_with_file_review")):
            with self.subTest(phase=phase), patch("time.time", return_value=self.start + i * 900000):
                self.unique_rule(i, COLD, DUTIES)

                def check(text, description="", *, attachment=None):
                    stage = "posting" if not attachment else "fresh" if description else "file"
                    score = original(text, description, attachment=attachment)
                    if phase == "posting_with_file_review":
                        return dict(score, status={"posting": "blocked", "file": "review", "fresh": "ready"}[stage])
                    return dict(score, status="blocked") if stage == phase else score

                with patch.object(ats, "assess", side_effect=check):
                    self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.form.assert_not_called()
        self.exchange.assert_not_called()

    def test_private_filenames_are_not_in_email_track_reports(self):
        name = "Private Example CV.docx"
        (self.home / name).write_bytes(self.data)
        self.assertEqual(self.enroll(RULE, tracks=[dict(TRACK, cv=name)]), 0)
        report = pilot.once()
        self.assertEqual(report["jobs"][0]["status"], "sent")
        self.assertNotIn(name, json.dumps(report))
        self.assertNotIn(name, next(self.home.rglob("*.csv")).read_text(encoding="utf-8"))

    def test_delivery_refuses_path_url_mismatched_type_and_missing_lock(self):
        data = dict(buffer=self.data, name="original.docx", mimeType=apply._TYPES[".docx"])
        args = (MAIL["account"], MAIL["service"], RULE["to"], RULE["subject"], RULE["body"])
        for bad in (str(self.cv), "https://museum.test/CV", dict(data, buffer=str(self.cv)),
                    dict(data, name="../cv.docx"), dict(data, name="https://museum.test/CV.docx"),
                    dict(data, name="CV.pdf"), dict(data, extra="other"), dict(data, buffer=b"")):
            with self.subTest(bad=type(bad)):
                self.assertIs(delivery.email_application(*args, bad, guard=lambda: nullcontext(True),
                                                         recheck=lambda: True), False)
        self.assertIs(delivery.email_application(*args, data, guard=None, recheck=lambda: True), False)
        self.which.assert_not_called()
        self.assertIs(delivery.email_application(*args, data, guard=lambda: nullcontext(1), recheck=lambda: True), False)
        self.exchange.assert_not_called()

    def test_lost_receipt_and_interrupt_clean_up_and_never_retry(self):
        for i, failure in enumerate((OSError, KeyboardInterrupt)):
            with self.subTest(failure=failure), patch("time.time", return_value=self.start + i * 900000):
                self.rows = [opening(URL[:-5] + f"{i:05d}")]
                rule = dict(RULE, to=f"jobs{i}@museum.test")
                self.rows[0]["description"] = (DUTIES + INVITE).replace(RULE["to"], rule["to"])
                self.assertEqual(self.enroll(rule), 0)

                def lost(*args):
                    self.exchange_cv(*args)
                    raise failure

                self.exchange.side_effect = lost
                if failure is KeyboardInterrupt:
                    with self.assertRaises(KeyboardInterrupt):
                        pilot.once()
                else:
                    pilot.once()
                report = pilot._latest()
                self.assertEqual(report["jobs"][0]["status"], "uncertain")
                self.assertFalse(self.paths[-1].parent.exists())
                self.assertEqual(ledger.recent(apply._folder())[0]["status"], "unconfirmed")
                with patch("time.time", return_value=report["next_check"] + 1):
                    self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.assertEqual([p[1]["recipient_email"] for p in self.sent], ["jobs0@museum.test", "jobs1@museum.test"])
        self.form.assert_not_called()

    def test_engine_scope_shared_recipient_company_and_pending_guards(self):
        folder = self.home / "pacing"
        engine.initialize(folder)
        url = URLS["greenhouse"]
        for kind, recipient, providers in (("email_application", "", ["greenhouse"]),
                                           ("email_application", RULE["to"], ["lever", "greenhouse"]),
                                           ("email_application", RULE["to"], ["lever"]),
                                           ("outreach", RULE["to"], ["greenhouse"])):
            with self.subTest(kind=kind, providers=providers), self.assertRaises(engine.Blocked):
                engine.reserve(folder, kind, url, "museum", recipient=recipient, platforms=providers)
        with self.assertRaises(engine.Blocked):
            engine.reserve(folder, "email_application", URL, "museum", recipient=RULE["to"])
        ticket = engine.reserve(folder, "email_application", url, "museum", recipient=RULE["to"],
                                platforms=["greenhouse"])
        self.assertTrue(engine.pending(folder, ticket, recipient=RULE["to"]))
        self.assertFalse(engine.pending(folder, ticket))
        self.assertFalse(engine.pending(folder, ticket, recipient="other@museum.test"))
        with self.assertRaises(engine.Blocked):
            engine.finish(folder, ticket, "submitted")
        engine.finish(folder, ticket, "sent")
        with patch("time.time", return_value=self.start + 4000):
            with self.assertRaisesRegex(engine.Blocked, "cooldown"):
                engine.reserve(folder, "application", URL, "museum")
            with self.assertRaisesRegex(engine.Blocked, "recipient"):
                engine.reserve(folder, "outreach", OTHER, "paper", recipient=RULE["to"].upper())

    def test_text_only_outreach_stays_separate(self):
        self.assertEqual(self.enroll(outreach=[NOTE]), 0)
        self.rows = [opening(description=DUTIES)]
        self.assertEqual(pilot.once()["jobs"][0]["status"], "sent")
        self.outreach.assert_called_once()
        self.assertEqual(self.outreach.call_args.args, ("fictional_1", "gmail", RULE["to"], RULE["subject"], RULE["body"]))
        self.exchange.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])
