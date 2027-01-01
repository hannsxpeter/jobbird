"""Offline resume selection approvals with fictional documents and intercepted mail."""

from argparse import Namespace
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import jobhawk
from jobhawk import apply, delivery, engine, ledger, mailapply, pay, plans, resume
from test_auto_profile_setup import ANCHOR, GRANT, SALARY
from test_mailapply import MAIL, NOTE, RULE, TITLE, URL, document, opening, posting


CONTACTS = dict(name="Faye Example", email="faye@example.test", phone="555 010 9999")


def source(example, compression=ZIP_STORED):
    data = BytesIO()
    part = "word/document.xml"
    with ZipFile(BytesIO(document())) as original, ZipFile(data, "w", compression=compression) as result:
        result.writestr(part, original.read(part).replace(b"store managers", example))
    return data.getvalue()


class ResumeEnrollment(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for name in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError("Unexpected external call")))
        self.enterContext(patch("time.time", return_value=1_800_000_000))
        self.enterContext(patch.object(apply, "_terminal", return_value=True))
        self.enterContext(patch.object(apply, "available", return_value=True))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.contacts = self.enterContext(patch.object(apply, "contacts", return_value=CONTACTS.copy()))
        self.enterContext(patch.object(apply, "_contact_field", return_value=""))
        self.refresh = self.enterContext(patch("jobhawk.profiles.refresh"))
        self.offer = self.enterContext(patch.object(plans, "_offer", return_value=True))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.review = {}
        self.ask = self.enterContext(patch.object(plans, "confirm", side_effect=self.approve))
        self.profiles = Mock(return_value=SimpleNamespace(grant=deepcopy(GRANT)))
        self.enterContext(patch.object(jobhawk, "profile_library", SimpleNamespace(load=self.profiles), create=True))

        self.root = self.home / "private sources"
        self.root.mkdir()
        entries = []
        for key, filename, example in (("R001", "A team.docx", b"retail managers"),
                                       ("R002", "B 'team'.docx", b"sales managers")):
            path = self.root / filename
            path.write_bytes(source(example))
            pin, text = plans._file(path)
            attachment = dict(name=filename, mimeType=apply._TYPES[".docx"], buffer=path.read_bytes())
            entries.append(SimpleNamespace(key=key, pin=pin, text=text, attachment=attachment))
        self.grant = dict(version="resumes-v1", root=str(self.root), files=[e.pin for e in entries])
        self.pool = SimpleNamespace(grant=deepcopy(self.grant), entries=tuple(entries), skipped=3)
        self.library = SimpleNamespace(scan=Mock(return_value=self.pool), load=Mock(return_value=self.pool),
                                       check=Mock(return_value=None), validate=Mock(side_effect=self.validate),
                                       validate_contacts=Mock(return_value=None))
        self.enterContext(patch.object(jobhawk, "resume_library", self.library, create=True))
        self.raw = dict(resume_library=self.root.name, location="Remote")
        self.path = self.home / "settings.json"

    def validate(self, grant):
        if grant != self.grant:
            raise ValueError("private validation detail")

    def approve(self, action):
        self.review[action] = self.out.getvalue()

    def setup(self, **options):
        args = dict(resume_library=self.root, cv=None, cv_path=None, plan=None, auto_profile=False,
                    title=None, location="Remote", provider=None, apply=False, platform=None, tailor=False,
                    research=False, research_provider=None, prospect_board=[], cooldown_days=None)
        return plans.setup(Namespace(**(args | options)))

    def enroll(self, **options):
        self.path.write_text(json.dumps(dict(tracks=[self.raw]) | options), encoding="utf-8")
        return self.setup(plan=self.path, resume_library=None, location=None)

    def test_review_discloses_exact_sources_then_pins_only_the_approved_grants(self):
        self.assertEqual(self.setup(), 0)
        self.assertCountEqual(self.review, ["PROFILES", "RESUMES", "ENABLE"])
        self.assertEqual(self.ask.call_args, call("ENABLE"))
        disclosure = self.review["RESUMES"]
        for entry in self.pool.entries:
            self.assertTrue(any(entry.key in line and entry.attachment["name"] in line
                                for line in disclosure.splitlines()))
        for phrase in ("2 eligible", "3 skipped", "verified opening", "Resume.docx"):
            self.assertIn(phrase, disclosure)
        self.assertNotIn(str(self.home), self.out.getvalue())
        self.assertNotIn("master CV", self.out.getvalue())
        self.library.scan.assert_called_once_with(self.root)
        self.library.load.assert_called_once_with(self.grant)
        self.contacts.assert_not_called()
        self.offer.assert_not_called()
        self.refresh.assert_not_called()
        token, plan, slot, due = plans.claim()
        self.assertEqual(slot, 0)
        self.assertEqual(plan["tracks"], [dict(cv=self.grant["files"][0], resume_library=self.grant,
                                               auto_profile=GRANT, title=ANCHOR, search=ANCHOR, location="Remote",
                                               queries=[], letter=None)])
        self.assertIs(plan["research"], False)
        self.assertIsNone(plan["prospects"])
        for entry in self.pool.entries:
            self.assertNotIn(entry.text, self.out.getvalue() + json.dumps(plan))
        self.library.check.reset_mock()
        self.assertEqual(plans.claim(), (token, plan, None, due))
        self.library.check.assert_not_called()
        self.assertEqual(plans.stop(), 0)
        self.assertFalse(plans.allowed(token, plan))
        with self.assertRaises(ValueError):
            plans.claim()

    def test_directory_forms_and_implicit_tailoring_use_shared_contacts(self):
        providers = ["directory", "himalayas", "boards"]
        self.assertEqual(self.setup(auto_profile=True, apply=True, provider=providers), 0)
        self.assertCountEqual(self.review, ["PROFILES", "RESUMES", "SEARCH", "APPLY", "TAILOR", "ENABLE"])
        self.contacts.assert_called_once_with(self.pool.entries[0].text)
        self.library.validate_contacts.assert_any_call(self.pool, CONTACTS)
        _, plan, *_ = plans.claim()
        self.assertEqual(plan["search_providers"], providers)
        self.assertEqual(plan["tracks"][0]["contacts"], CONTACTS)
        self.assertEqual(plan["tracks"][0]["tailor"], plans.TAILOR)
        self.assertNotIn("master CV", self.review["TAILOR"])
        self.assertIn("Resume.docx", self.review["TAILOR"])
        self.refresh.assert_not_called()
        self.offer.assert_not_called()

    def test_mail_only_discloses_the_final_attachment_name_at_each_approval(self):
        self.assertEqual(self.enroll(mail=MAIL, email_applications=[RULE]), 0)
        self.assertNotIn("APPLY", self.review)
        email = self.review["EMAIL APPLICATION"].removeprefix(self.review["PROFILES"])
        tailoring = self.review["TAILOR"].removeprefix(self.review["EMAIL APPLICATION"])
        for prompt in (self.review["RESUMES"], email, tailoring):
            self.assertIn("Resume.docx", prompt)
            self.assertIn("Email attachments use CV.docx.", prompt)
            self.assertNotIn("Form uploads", prompt)
            self.assertNotIn("guest forms may also receive", prompt)

    def test_combined_approvals_distinguish_form_uploads_from_email_attachments(self):
        self.assertEqual(self.enroll(apply=True, mail=MAIL, email_applications=[dict(RULE, kind="cold")]), 0)
        forms = self.review["APPLY"].removeprefix(self.review["PROFILES"])
        email = self.review["COLD EMAIL"].removeprefix(self.review["APPLY"])
        tailoring = self.review["TAILOR"].removeprefix(self.review["COLD EMAIL"])
        self.assertIn("Resume.docx", forms)
        self.assertNotIn("CV.docx", forms)
        self.assertIn("Email attachments use CV.docx.", email)
        for prompt in (self.review["RESUMES"], tailoring):
            self.assertIn("Form uploads use Resume.docx.", prompt)
            self.assertIn("Email attachments use CV.docx.", prompt)

    def test_conflicting_inputs_fail_before_reading_either_library(self):
        ordinary = dict(title=TITLE, cv="sample.docx")
        for change in (dict(title=None), dict(search=TITLE), dict(cv=None), dict(letter="saved.docx"),
                       dict(auto_profile=False), dict(auto_profile=1), dict(resume_library={})):
            with self.assertRaises(ValueError):
                self.enroll(tracks=[self.raw | change])
        for change in (dict(tracks=[self.raw, ordinary]), dict(tracks=[ordinary, self.raw]),
                       dict(tracks=[self.raw, self.raw]), dict(outreach=[NOTE], mail=MAIL),
                       dict(research=True), dict(research_providers=["wikipedia"]),
                       dict(prospect_boards=["museum"]), dict(resume_library="other")):
            with self.assertRaises(ValueError):
                self.enroll(**change)
        for change in (dict(cv=self.path), dict(cv_path=self.path), dict(plan=self.path, location=None),
                       dict(title=""), dict(research=True), dict(research_provider=["wikipedia"]),
                       dict(prospect_board=["museum"])):
            with self.assertRaises(ValueError):
                self.setup(**change)
        self.library.scan.assert_not_called()
        self.profiles.assert_not_called()
        self.ask.assert_not_called()

    def test_declines_contact_mismatch_and_late_file_changes_preserve_prior_plan(self):
        self.assertEqual(self.setup(resume_library=None, cv=Path(self.grant["files"][0]["path"]),
                                    auto_profile=True), 0)
        before = plans.current()
        for decision in ("PROFILES", "RESUMES", "APPLY", "TAILOR", "ENABLE"):
            def decline(action):
                if action == decision:
                    raise ValueError

            self.ask.side_effect = decline
            with self.assertRaises(ValueError):
                self.setup(apply=True)
            self.assertEqual(self.ask.call_args, call(decision))
            self.assertEqual(plans.current(), before)
        self.ask.reset_mock()
        self.library.validate_contacts.side_effect = ValueError("private contact")
        for route in (dict(apply=True), dict(mail=MAIL, email_applications=[RULE])):
            with self.assertRaises(ValueError) as error:
                self.enroll(**route)
            self.assertNotIn("private contact", str(error.exception))
            self.ask.assert_not_called()
        self.library.validate_contacts.side_effect = None

        def revoke(action):
            if action == "ENABLE":
                self.library.check.side_effect = ValueError("private change")
                self.library.load.side_effect = ValueError("private change")

        self.ask.side_effect = revoke
        with self.assertRaises(ValueError) as error:
            self.setup()
        self.assertNotIn("private change", str(error.exception))
        self.assertEqual(self.ask.call_args, call("ENABLE"))
        self.assertEqual(plans.current(), before)

    def test_due_claim_checks_all_pins_before_consuming_the_slot(self):
        self.assertEqual(self.enroll(tracks=[dict(self.raw, auto_profile=True)]), 0)
        before = plans.current()
        self.library.check.reset_mock()
        self.library.check.side_effect = ValueError("private file")
        with self.assertRaises(ValueError) as error:
            plans.claim()
        self.assertNotIn("private file", str(error.exception))
        self.library.check.assert_called_once_with(self.grant)
        self.assertEqual(plans.current(), before)
        self.library.check.side_effect = None
        self.assertEqual(plans.claim()[2], 0)
        self.library.scan.assert_called_once_with(self.root)
        self.offer.assert_not_called()

    def test_first_file_changed_at_enable_never_reaches_the_generic_decoder(self):
        first = Path(self.grant["files"][0]["path"])

        def replace_first(action):
            if action == "ENABLE":
                first.write_bytes(source(b"other managers"))

        def load(grant):
            if sha256(first.read_bytes()).hexdigest() != grant["files"][0]["sha256"]:
                raise ValueError("private file changed")
            return self.pool

        self.library.load.side_effect = load
        with patch.object(plans, "read_cv", wraps=plans.read_cv) as read_cv, \
                patch.object(resume, "read_document", wraps=resume.read_document) as decode:
            self.assertEqual(self.setup(), 0)
            before = plans.current()
            self.ask.side_effect = replace_first
            with self.assertRaises(ValueError) as error:
                self.setup(apply=True)
        self.assertFalse(read_cv.called)
        self.assertFalse(decode.called)
        self.assertEqual(self.library.load.call_args_list, [call(self.grant), call(self.grant)])
        self.assertEqual(self.profiles.call_args_list, [call(), call(GRANT), call(), call(GRANT)])
        self.assertNotIn("private file changed", str(error.exception))
        self.assertEqual(plans.current(), before)

    def test_invalid_stored_scopes_fail_before_library_io_even_with_matching_checksum(self):
        self.assertEqual(self.enroll(apply=True), 0)
        plan = json.loads(plans.current()[1])
        track, = plan["tracks"]
        self.library.check.reset_mock()
        self.library.load.reset_mock()
        self.profiles.reset_mock()
        no_profile = {k: v for k, v in track.items() if k != "auto_profile"}
        changes = [dict(research=True), dict(research_providers=["wikipedia"]), dict(prospects={}),
                   dict(outreach=[NOTE]), dict(resume_library=self.grant), dict(tracks=[track, track]),
                   dict(tracks=[no_profile])]
        for change in (dict(cv=self.grant["files"][1]), dict(letter=track["cv"]), dict(tailor=True),
                       dict(queries=["private"]), dict(research_grant={}), dict(resume_library=None),
                       dict(resume_library=dict(self.grant, extra=True))):
            changes.append(dict(tracks=[track | change]))
        for change in changes:
            data = json.dumps(plan | change)
            nonce = "1" * 32
            token = nonce + "." + sha256((nonce + data).encode()).hexdigest()
            with plans._state() as db:
                db.execute("UPDATE plan SET token=?, settings=?", (token, data))
            before = plans.current()
            with self.assertRaises(ValueError) as error:
                plans.claim()
            self.assertNotIn("private validation detail", str(error.exception))
            self.assertEqual(plans.current(), before)
        self.library.check.assert_not_called()
        self.library.load.assert_not_called()
        self.profiles.assert_not_called()

    def mail_plan(self):
        self.assertEqual(self.enroll(tracks=[dict(self.raw, salary=SALARY)], mail=MAIL,
                                     email_applications=[RULE]), 0)
        self.assertCountEqual(self.review, ["PROFILES", "RESUMES", "EMAIL APPLICATION", "TAILOR", "ENABLE"])
        self.assertNotIn("send the pinned CV", self.review["EMAIL APPLICATION"])
        self.contacts.assert_called_once_with(self.pool.entries[0].text)
        token, plan, _, due = plans.claim()
        track = dict(pay.without_salary(plan["tracks"][0]), title=TITLE, cv=deepcopy(self.grant["files"][1]))
        return token, plan, track, due

    def test_exact_mail_rule_accepts_only_an_enrolled_pin_and_unchanged_scope(self):
        _, plan, track, _ = self.mail_plan()
        original = deepcopy(plan)
        for pin in self.grant["files"]:
            self.assertEqual(mailapply.for_track(plan, dict(track, cv=pin)), {("lever", "museum"): RULE})
        pins = self.grant["files"]
        for change in (dict(cv=dict(pins[1], path=pins[0]["path"])), dict(cv=dict(pins[1], extra=True)),
                       dict(cv=dict(pins[1], path=str(self.home / "other.docx"))),
                       dict(title=TITLE.lower()), dict(location="Other"), dict(search=TITLE),
                       dict(auto_profile=dict(GRANT, digest="b" * 64)), dict(salary=SALARY), dict(extra=True),
                       dict(resume_library=dict(self.grant, root=str(self.home))),
                       dict(resume_library=dict(self.grant, files=pins[::-1])),
                       dict(resume_library=dict(self.grant, files=pins[1:]))):
            self.assertEqual(mailapply.for_track(plan, track | change), {})
        for field in ("resume_library", "auto_profile"):
            self.assertEqual(mailapply.for_track(plan, {k: v for k, v in track.items() if k != field}), {})
        self.assertEqual(plan, original)
        display = mailapply.report_track(track)
        self.assertNotIn("resume_library", display)
        self.assertNotIn("auto_profile", display)
        self.assertNotIn(str(self.home), json.dumps(display))
        self.assertEqual(display["cv"], dict(pins[1], path="CV"))

    def prepare_mail(self):
        token, plan, track, due = self.mail_plan()
        entry = self.pool.entries[1]
        row = opening()
        data = source(b"sales managers", ZIP_DEFLATED)
        attachment = dict(entry.attachment, name="Resume.docx", buffer=data)
        package = SimpleNamespace(description=row["description"], variant="tailored", attachment=attachment,
                                  text=resume._docx(data).strip(), ats={"status": "ready"}, suitability={"ready": True})
        folder = plans.root() / "pacing"
        ticket = engine.reserve(folder, "email_application", URL, "museum", recipient=RULE["to"], platforms=["lever"])
        self.enterContext(patch.object(apply, "_verified", return_value=posting(row)))
        self.enterContext(patch("jobhawk.delivery.shutil.which", return_value=str(self.home / "composio")))
        receipt = json.dumps(dict(successful=True, data=dict(id="fictional", labelIds=["SENT"])))
        self.exchange = self.enterContext(patch.object(delivery, "_exchange", return_value=receipt))
        self.reentry = Mock(side_effect=AssertionError("Settings lock already held"))

        @contextmanager
        def guard():
            with plans.dispatch(token, plan, due) as enabled, patch.object(plans, "_state", self.reentry):
                yield enabled

        def send(packet=package, action=RULE, candidate=track, selected=entry):
            return mailapply.send(row, apply._target(URL, False), action, plan, candidate, selected.text,
                                  selected.attachment, active=lambda: plans.allowed(token, plan), guard=guard,
                                  folder=folder, ticket=ticket, due=due, package=packet)[0]

        self.library.check.reset_mock()
        return send, package

    def test_only_neutral_regenerated_bytes_can_reach_mail_for_the_selected_pin(self):
        send, packet = self.prepare_mail()
        deliver = self.enterContext(patch.object(delivery, "email_application", wraps=delivery.email_application))
        self.assertEqual(send(packet=None), "held")
        for change in (dict(variant="original", text=self.pool.entries[1].text,
                            attachment=self.pool.entries[1].attachment),
                       dict(attachment=dict(packet.attachment, name="personal.docx")),
                       dict(attachment=dict(packet.attachment, mimeType="application/pdf")),
                       *(dict(attachment=dict(entry.attachment, name="Resume.docx"), text=entry.text)
                         for entry in self.pool.entries)):
            self.assertEqual(send(packet=SimpleNamespace(**(vars(packet) | change))), "held")
        self.assertEqual(send(action=dict(RULE, to="other@museum.test")), "held")
        deliver.assert_not_called()
        self.assertEqual(send(selected=self.pool.entries[0]), "held")
        self.assertEqual(ledger.recent(apply._folder()), [])
        self.exchange.assert_not_called()
        self.assertEqual(send(), "sent")
        self.assertEqual(deliver.call_args.args, (MAIL["account"], MAIL["service"], RULE["to"],
                                                   RULE["subject"], RULE["body"], packet.attachment))
        self.exchange.assert_called_once()
        self.reentry.assert_not_called()

    def test_library_change_inside_guard_stops_before_reservation(self):
        send, _ = self.prepare_mail()
        self.library.check.side_effect = ValueError("private change")
        self.assertEqual(send(), "held")
        self.library.check.assert_any_call(self.grant)
        self.assertEqual(ledger.recent(apply._folder()), [])
        self.exchange.assert_not_called()
        self.reentry.assert_not_called()

    def test_other_source_revoked_after_staging_blocks_exchange_under_the_same_lock(self):
        send, packet = self.prepare_mail()
        staging = TemporaryDirectory(dir=self.home)
        self.addCleanup(staging.cleanup)
        self.enterContext(patch.object(delivery, "TemporaryDirectory", return_value=staging))
        staged = Path(staging.name) / "CV.docx"
        observations = []

        def check(grant):
            observations.append((grant, staged.read_bytes() if staged.exists() else None))
            if staged.exists():
                raise ValueError("private source no longer approved")

        self.library.check.side_effect = check
        self.assertEqual(send(), "held")
        self.assertIn((self.grant, None), observations)
        self.assertEqual(observations[-1], (self.grant, packet.attachment["buffer"]))
        self.assertFalse(staged.parent.exists())
        self.exchange.assert_not_called()
        self.reentry.assert_not_called()
        with self.assertRaises(ledger.Blocked):
            ledger.check(apply._folder(), URL)
