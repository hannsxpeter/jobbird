"""Fictional CV email rules and an intercepted, guarded delivery."""

from contextlib import contextmanager, redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jobhawk import apply, ats, delivery, engine, ledger, mailapply, plans, priority, shortlist, suitability
from test_ats import word
from test_mailapply import DUTIES, INVITE, MAIL, RULE, TITLE, URL, document, opening, posting


TOKEN = "{{cover_letter}}"
LETTER = "Dear hiring team,\n\nI built SQL dashboards for store managers.\nFaye Example"
REQUEST = " Email your CV and a cover letter in the email body to jobs@museum.test."


class TailoredEmail(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch("time.time", return_value=1_800_000_000))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("Unexpected HTTP")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")))
        self.cv = self.home / "source.docx"
        self.cv.write_bytes(document())
        self.track = dict(title=TITLE, location="Remote", cv=plans._file(self.cv)[0], letter=None, tailor="dna-v1")
        self.text, self.master = plans.read_cv(self.track)
        selected = self.text.replace(" for store managers", "")
        self.assertNotEqual(selected, self.text)
        self.rule = dict(RULE, body=TOKEN)
        self.plan = dict(mail=MAIL.copy(), tracks=[self.track], email_applications=[self.rule], days=7, outreach=[])
        self.row = opening()
        self.job = posting(self.row)
        self.verify = self.enterContext(patch.object(apply, "_verified", side_effect=lambda _: self.job))
        self.packet = SimpleNamespace(description=self.job.description, text=selected,
                                      attachment=dict(self.master, name="CV.docx", buffer=word(text=selected)),
                                      letter=dict(self.master, name="Letter.docx", buffer=word(text=LETTER)),
                                      body=LETTER, variant="tailored", ats={"status": "ready"},
                                      suitability={"ready": True})
        self.folder = self.home / "pacing"
        engine.initialize(self.folder)
        self.ticket = engine.reserve(self.folder, "email_application", URL, "museum",
                                     recipient=RULE["to"], platforms=["lever"])
        self.enabled = True
        self.locked = False
        self.exe = str(self.home / "composio")
        self.which = self.enterContext(patch("jobhawk.delivery.shutil.which", return_value=self.exe))
        self.exchange = self.enterContext(patch.object(delivery, "_exchange", side_effect=self.capture))
        self.sent = []

    @contextmanager
    def guard(self):
        self.locked = True
        try:
            yield self.enabled
        finally:
            self.locked = False

    def capture(self, argv, payload, env):
        fields = json.loads(payload)
        path = Path(fields.pop("attachment"))
        self.sent.append((self.locked, argv, fields, path.name, path.read_bytes()))
        receipt = {"id": "fictional", "labelIds": ["SENT"]} if argv[2] == "GMAIL_SEND_EMAIL" else {
            "message": "Email sent successfully."}
        return json.dumps(dict(successful=True, data=receipt))

    def send(self, *, action=None, track=None, **options):
        result = mailapply.send(self.row, apply._target(URL, False), action or self.rule, self.plan,
                                track or self.track, self.text, self.master, active=lambda: self.enabled,
                                guard=self.guard, folder=self.folder, ticket=self.ticket, due=1_800_003_600,
                                **options)
        for private in (LETTER, self.job.description, RULE["to"], RULE["subject"], str(self.home), "Faye"):
            self.assertNotIn(private, result[1])
        return result[0]

    def assert_sent(self, body, attachment):
        service = self.plan["mail"]["service"]
        argv = [self.exe, "execute", service.upper() + "_SEND_EMAIL", "--account", MAIL["account"], "-d", "-"]
        fields = dict(subject=self.rule["subject"], body=body, is_html=False, user_id="me")
        if service == "gmail":
            fields.update(recipient_email=RULE["to"], include_signature=False)
        else:
            fields.update(to=RULE["to"], save_to_sent_items=True)
        self.assertEqual(self.sent, [(True, argv, fields, "CV.docx", attachment["buffer"])])
        self.assertEqual(plans.read_cv(self.track), (self.text, self.master))
        self.assertFalse(self.locked)
        with self.assertRaises(ledger.Blocked):
            ledger.check(apply._folder(), URL)

    def assert_no_attempt(self):
        self.exchange.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def prepare(self):
        job, = shortlist.rank(self.text, [opening(description=self.job.description)])
        row = dict(status="manual", ats=job["ats"])
        approved = mailapply.prepare(mailapply.for_track(self.plan, self.track), self.track, [job], [row],
                                     [(self.job.description, URL)])
        return row["status"], approved

    def test_enroll_and_disclose_proposed_and_stored_grants_for_both_kinds(self):
        for grant in (True, "dna-v1"):
            self.track["tailor"] = grant
            for kind, prompt in (("application", "EMAIL APPLICATION"), ("cold", "COLD EMAIL")):
                self.rule["kind"] = kind
                mailapply.enroll([self.rule], self.plan)
                asked = []
                with redirect_stdout(StringIO()) as out:
                    mailapply.confirm(self.plan, asked.append)
                self.assertEqual(asked, [prompt])
                disclosure = out.getvalue().lower()
                self.assertIn("tailor", disclosure)
                self.assertIn("cover letter", disclosure)
                self.assertIn("body", disclosure)
                self.assertNotIn("no letter", disclosure)
                self.assertNotIn(RULE["to"], disclosure)
                self.assertNotIn(LETTER, out.getvalue())

    def test_enroll_refuses_unapproved_and_misplaced_templates(self):
        for grant in (None, False, 1, "true", "dna-v2"):
            self.track.pop("tailor", None)
            if grant is not None:
                self.track["tailor"] = grant
            with self.subTest(grant=grant), self.assertRaises(ValueError):
                mailapply.enroll([self.rule], self.plan)
        self.track["tailor"] = True
        for field, value in (("body", "Hi\n" + TOKEN), ("body", TOKEN + TOKEN), ("subject", TOKEN),
                             ("subject", "Re " + TOKEN), ("body", "{{other}}"), ("body", "{{ COVER_LETTER }}")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                mailapply.enroll([dict(RULE, **{field: value})], self.plan)

    def test_gmail_explicit_body_request_uses_one_selected_cv_and_plain_text_letter(self):
        self.job = replace(self.job, description=DUTIES + REQUEST)
        self.packet.description = self.job.description
        self.assertEqual(self.prepare(), ("recommended", {URL: self.rule}))
        self.assertEqual(self.send(package=self.packet), "sent")
        self.verify.assert_called_once_with(apply._target(URL, False))
        self.assert_sent(LETTER, self.packet.attachment)

    def test_outlook_keeps_exact_approved_text_and_subject(self):
        self.plan["mail"]["service"] = "outlook"
        self.rule.update(subject="Données SQL", body="Hello,\n\n  Please find my CV attached.\nFaye")
        self.assertEqual(self.send(package=self.packet), "sent")
        self.assert_sent(self.rule["body"], self.packet.attachment)

    def test_cold_token_still_requires_clear_form_route(self):
        self.rule["kind"] = "cold"
        for extra in (INVITE, REQUEST, " No cold messages.", " Do not contact us."):
            self.job = replace(self.job, description=DUTIES + extra)
            self.packet.description = self.job.description
            self.assertEqual(self.send(package=self.packet), "held")
        self.assert_no_attempt()
        self.job = replace(self.job, description=DUTIES)
        self.packet.description = self.job.description
        self.assertEqual(self.send(package=self.packet), "sent")
        self.assert_sent(LETTER, self.packet.attachment)

    def test_legacy_literal_is_unchanged_and_never_expands(self):
        del self.track["tailor"]
        self.assertEqual(self.send(), "sent")
        self.assert_sent(TOKEN, self.master)

    def test_no_packet_without_stored_grant_and_no_master_fallback(self):
        self.assertEqual(self.send(), "held")
        for grant in (True, 1, "dna-v2", None):
            self.track.pop("tailor", None)
            if grant is not None:
                self.track["tailor"] = grant
            self.assertEqual(self.send(package=self.packet), "held")
        self.assert_no_attempt()

    def test_missing_or_invalid_letter_body_never_falls_back(self):
        for body in (None, "", "  \n", 1, "private\x00text", TOKEN):
            self.packet.body = body
            self.assertEqual(self.send(package=self.packet), "held")
        self.assert_no_attempt()

    def test_fresh_description_title_and_location_must_match_exactly(self):
        original = self.job
        for change in (dict(description=original.description + " "), dict(title=TITLE.upper()),
                       dict(location="Other"), dict(url=URL.replace("museum", "paper"))):
            self.job = replace(original, **change)
            self.row.update(title=self.job.title, location=self.job.location)
            self.assertEqual(self.send(package=self.packet), "held")
        self.assert_no_attempt()

    def test_unapproved_message_or_track_never_receives_a_package(self):
        for action in (dict(self.rule, subject="Other"), dict(self.rule, body="Other")):
            self.assertEqual(self.send(action=action, package=self.packet), "held")
        enrolled = self.track.copy()
        self.track.pop("tailor")
        self.assertEqual(self.send(track=enrolled, package=self.packet), "held")
        self.assert_no_attempt()

    def test_letter_invitation_is_narrow_and_needs_an_enrolled_body_token(self):
        for request in (REQUEST.replace(" in the email body", ""), REQUEST.replace("jobs@", "other@"),
                        REQUEST + " Attach a letter.", REQUEST + " Apply online.", REQUEST + INVITE,
                        INVITE.replace("CV to", "CV only to"), INVITE + " No cover letter.",
                        INVITE + " Only your CV.", INVITE + " Include references."):
            self.job = replace(self.job, description=DUTIES + request)
            self.packet.description = self.job.description
            self.assertEqual(self.prepare(), ("held", {}))
            self.assertEqual(self.send(package=self.packet), "held")
        self.job = replace(self.job, description=DUTIES + REQUEST)
        self.packet.description = self.job.description
        self.rule["body"] = RULE["body"]
        self.assertEqual(self.prepare(), ("held", {}))
        self.assertEqual(self.send(package=self.packet), "held")
        self.rule["body"] = TOKEN
        del self.track["tailor"]
        self.assertEqual(self.prepare(), ("held", {}))
        self.assertEqual(self.send(), "held")
        self.assert_no_attempt()

    def test_mismatched_selected_text_bytes_or_packet_checks_hold_before_staging(self):
        file = self.packet.attachment
        for changes in (dict(text=self.text), dict(attachment=self.master), dict(attachment=None),
                        dict(attachment=dict(file, buffer=b"invalid")), dict(attachment=dict(file, mimeType="other")),
                        dict(attachment=dict(file, name="../cv.docx")), dict(variant="unknown"),
                        dict(variant="original"),
                        dict(ats={"status": "review"}), dict(suitability={"ready": 1}),
                        dict(suitability={"ready": False})):
            with self.subTest(field=next(iter(changes))):
                packet = SimpleNamespace(**{**vars(self.packet), **changes})
                self.assertEqual(self.send(package=packet), "held")
        self.which.assert_not_called()
        self.assert_no_attempt()

    def test_ready_file_losing_a_core_duty_fails_the_actual_screen(self):
        self.packet.text = self.text.replace(" Analyzed sales trends.", "")
        self.packet.attachment["buffer"] = word(text=self.packet.text)
        self.assertEqual(ats.assess(self.packet.text, self.job.description,
                                    attachment=self.packet.attachment)["status"], "ready")
        self.assertEqual(self.send(package=self.packet), "held")
        self.assert_no_attempt()

    def test_reassess_master_and_selected_against_posting_even_with_ready_packet(self):
        for module, name, failure in ((priority, "evaluate", {"fit": "weak"}),
                                      (suitability, "assess", {"ready": False}),
                                      (ats, "assess", {"status": "blocked"})):
            original = getattr(module, name)
            for index in (0, 1):
                calls = []

                def check(*args, **kwargs):
                    result = original(*args, **kwargs)
                    calls.append((args, kwargs))
                    return {**result, **failure} if len(calls) == index + 1 else result

                with self.subTest(check=module.__name__, index=index), patch.object(module, name, side_effect=check):
                    self.assertEqual(self.send(package=self.packet), "held")
                    if module is ats and index:
                        self.assertEqual(calls, [((self.text, self.job.description), {"attachment": self.master}),
                                                 ((self.packet.text, self.job.description),
                                                  {"attachment": self.packet.attachment})])
        self.assert_no_attempt()

    def test_original_variant_is_allowed_when_it_passes_selected_checks(self):
        self.packet.variant = "original"
        self.packet.text, self.packet.attachment = self.text, self.master
        self.assertEqual(self.send(package=self.packet), "sent")
        self.assert_sent(LETTER, self.master)

    def test_revocation_or_changed_master_during_resolution_holds_before_claim(self):
        def revoke(_):
            self.enabled = False
            return self.exe

        self.which.side_effect = revoke
        self.assertEqual(self.send(package=self.packet), "held")
        self.assertFalse(self.enabled)
        self.enabled = True
        self.which.side_effect = None
        self.cv.write_bytes(b"changed")
        self.assertEqual(self.send(package=self.packet), "held")
        self.assert_no_attempt()

    def test_master_changed_after_staging_blocks_under_guard_and_keeps_claim(self):
        folder = TemporaryDirectory(dir=self.home)
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "CV.docx"
        read = plans.read_cv
        checks = []

        def change_after_staging(track):
            checks.append((self.locked, path.read_bytes() if path.exists() else None))
            if path.exists():
                self.cv.write_bytes(b"changed")
            return read(track)

        with patch.object(delivery, "TemporaryDirectory", return_value=folder), \
                patch.object(plans, "read_cv", side_effect=change_after_staging):
            self.assertEqual(self.send(package=self.packet), "held")
        self.assertEqual(checks, [(True, None), (True, self.packet.attachment["buffer"])])
        self.assertFalse(path.parent.exists())
        self.exchange.assert_not_called()
        with self.assertRaises(ledger.Blocked):
            ledger.check(apply._folder(), URL)

    def test_uncertain_exchange_remains_private_and_never_replays(self):
        self.exchange.side_effect = OSError(LETTER)
        self.assertEqual(self.send(package=self.packet), "uncertain")
        self.assertEqual(self.send(package=self.packet), "held")
        self.exchange.assert_called_once()
        record, = ledger.recent(apply._folder())
        self.assertEqual((record["mode"], record["status"]), ("auto", "unconfirmed"))
