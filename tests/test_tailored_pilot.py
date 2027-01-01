"""Fictional plans, verified postings and in-memory document selection."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import jobhawk
from jobhawk import apply, cli, engine, pilot, plans, receipts, reports, suitability
from test_autopilot import CONTACT, HIT, TEXT, URL
from test_mailapply import INVITE, MAIL, RULE, URLS
from test_suitability import CV, TITLE, WORK


DESCRIPTION = "Build SQL dashboards for the fictional collection.  "
MASTER = b"private master"
SECOND = URL.replace("museum", "second").replace("aa000000", "bb000000")
TOKEN = "{{cover_letter}}"
GUEST = URLS["greenhouse"]
REQUIRED = WORK + " Cover letter required."


def document(name, data):
    return dict(name=name, buffer=data, mimeType=apply._TYPES[".docx"])


def packet(**changes):
    values = dict(description=DESCRIPTION, text="Selected private evidence", variant="tailored",
                  attachment=document("private-selected.docx", b"selected bytes"),
                  letter=document("private-letter.docx", b"letter bytes"), body="Personal greeting",
                  ats={"status": "ready"}, suitability={"ready": True})
    return SimpleNamespace(**(values | changes))


def fingerprint(data):
    return "[" + sha256(data).hexdigest()[:10] + "]"


class TailoredPilot(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for name in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.clock = self.enterContext(patch("time.time", return_value=1_800_000_000))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(patch("jobhawk.apply._terminal", return_value=True))
        self.enterContext(patch("jobhawk.apply.available", return_value=True))
        self.enterContext(patch("jobhawk.apply.contacts", side_effect=lambda _: CONTACT.copy()))
        self.enterContext(patch("jobhawk.apply._contact_field", return_value=""))
        self.enterContext(patch("jobhawk.plans._offer", return_value=False))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.enterContext(patch("jobhawk.resume.read_document", side_effect=lambda p: (p.read_bytes(), TEXT)))
        self.file = self.enterContext(patch("jobhawk.ats.assess", return_value=HIT["ats"]))
        self.ask = self.enterContext(patch("jobhawk.approval._ask", return_value=True))
        self.jobs = [HIT]
        self.evidence = [(DESCRIPTION, URL)]
        self.search = self.enterContext(patch("jobhawk.hunt.report", side_effect=self.discover))
        self.refresh = self.enterContext(patch("jobhawk.profiles.refresh", return_value=dict(
            past=dict(status="local-only"), prospective=dict(status="local-only"), focus=[],
            confirmed=[], questions=[], roles=[dict(title=HIT["title"])])))
        self.select = Mock(return_value=packet())
        self.enterContext(patch.object(jobhawk, "tailor", SimpleNamespace(select=self.select), create=True))
        self.form = self.enterContext(patch("jobhawk.engine.submit", return_value=("submitted", "Receipt.")))
        self.send = self.enterContext(patch("jobhawk.mailapply.send", return_value=("sent", "Sent.")))
        self.reserve = self.enterContext(patch("jobhawk.engine.reserve", wraps=engine.reserve))
        self.cv = self.home / "private-master.docx"
        self.cv.write_bytes(MASTER)
        self.original = document(self.cv.name, MASTER)
        self.track = dict(title=HIT["title"], cv=self.cv.name, location="Remote", tailor=True)
        self.plan = self.home / "fiction.json"

    def discover(self, text, *, evidence, **options):
        evidence.extend(self.evidence)
        return dict(jobs=self.jobs, errors=[], source="exa", coverage={"web": {"status": "ok"}})

    def setup(self, *args):
        self.ask.reset_mock()
        return cli.main(["autopilot", "setup", *map(str, args)])

    def enroll(self, **options):
        raw = dict(tracks=[self.track], apply=True, files=[]) | options
        self.plan.write_text(json.dumps(raw), encoding="utf-8")
        return self.setup("--plan", self.plan)

    def approvals(self):
        return [c.args[1].rsplit(" ", 1)[0] for c in self.ask.call_args_list]

    def guest_source(self):
        self.track["title"] = TITLE
        self.enterContext(patch("jobhawk.resume.read_document", side_effect=lambda p: (p.read_bytes(), CV)))

    def guest_plan(self, **options):
        with patch.object(apply, "_contact_field", side_effect=["Pat", "Example", ""]):
            self.assertEqual(self.enroll(platforms=["greenhouse"], **options), 0)

    def guest_posting(self, body=REQUIRED, **changes):
        check = suitability.assess(CV, TITLE, body)
        self.jobs = [HIT | dict(provider="greenhouse", title=TITLE, url=GUEST, suitability=check) | changes]
        self.evidence = [(body, self.jobs[0]["url"])]
        self.select.return_value = packet(description=body)
        return check

    def test_each_tailor_prompt_identifies_its_role_and_location(self):
        prompts = []

        def capture(prompt, token):
            if token.startswith("TAILOR "):
                prompts.append(self.out.getvalue().splitlines()[-1])
            return True

        self.ask.side_effect = capture
        second = dict(self.track, title="Project Manager", location="Example City")
        self.assertEqual(self.enroll(tracks=[self.track, second]), 0)
        self.assertEqual(self.approvals(), ["APPLY", "TAILOR", "TAILOR", "ENABLE"])
        for line, track in zip(prompts, (self.track, second), strict=True):
            self.assertIn(track["title"], line)
            self.assertIn(track["location"], line)

    def test_tailoring_requires_docx_before_parsing_or_replacing_an_ordinary_pdf_plan(self):
        pdf = self.home / "private-source.PDF"
        pdf.write_bytes(b"fictional pdf")
        self.assertEqual(self.enroll(tracks=[dict(self.track, cv=pdf.name, tailor=False)]), 0)
        before = plans.current()
        with patch("jobhawk.resume.read_document", side_effect=AssertionError("Parsed the refused file")):
            for route in ("cli", "form", "email"):
                with self.subTest(route=route), redirect_stderr(StringIO()) as error:
                    if route == "cli":
                        code = self.setup("--cv", pdf, "--apply", "--tailor", "--location", "Remote")
                    else:
                        options = {} if route == "form" else dict(
                            apply=False, mail=MAIL, email_applications=[dict(RULE, title=HIT["title"])])
                        code = self.enroll(tracks=[dict(self.track, cv=pdf.name)], **options)
                    self.assertEqual(code, 2)
                    self.assertIn("DOCX", error.getvalue())
                    self.assertIn("resume --out", error.getvalue())
                    self.assertNotIn(pdf.name, error.getvalue())
                    self.assertNotIn(str(self.home), error.getvalue())
                    self.ask.assert_not_called()
                    self.assertEqual(plans.current(), before)
        self.assertEqual(pilot.once()["jobs"][0]["status"], "submitted")
        self.assertEqual(self.form.call_args.args[2], dict(name=pdf.name, mimeType="application/pdf",
                                                        buffer=pdf.read_bytes()))
        self.select.assert_not_called()

    def test_claim_refuses_a_tailored_pdf_without_advancing(self):
        self.assertEqual(self.enroll(), 0)
        token, data, *_ = plans.current()
        plan = json.loads(data)
        plan["tracks"][0]["cv"]["path"] = str(self.cv.with_suffix(".pdf"))
        data = json.dumps(plan)
        signed = token[:33] + sha256((token[:32] + data).encode()).hexdigest()
        with plans._state() as db:
            db.execute("UPDATE plan SET token=?, settings=?", (signed, data))
        before = plans.current()
        with self.assertRaises(ValueError):
            plans.claim()
        self.assertEqual(plans.current(), before)
        self.search.assert_not_called()

    def test_case_insensitive_exact_title_keeps_location_and_role_boundaries(self):
        self.assertEqual(self.enroll(), 0)
        for change in (dict(title=HIT["title"] + " Lead"), dict(location="REMOTE")):
            self.jobs = [dict(HIT, **change)]
            result = pilot.once()
            self.assertEqual(result["jobs"][0]["status"], "manual")
            self.clock.return_value = result["next_check"] + 1
        self.select.assert_not_called()
        self.reserve.assert_not_called()
        self.jobs = [dict(HIT, title=HIT["title"].upper())]
        self.assertEqual(pilot.once()["jobs"][0]["status"], "submitted")
        self.form.assert_called_once()
        self.assertEqual(self.form.call_args.kwargs["role"], HIT["title"])

    def test_guest_letter_only_hold_rescreens_original_and_uses_exact_posting(self):
        self.guest_source()
        self.guest_plan()
        before = self.guest_posting()
        self.assertFalse(before["ready"])
        self.assertEqual([(gap["kind"], gap["requirement"]) for gap in before["gaps"]],
                         [("review", "Other requirements")])
        remainder = apply._without_letter_request(REQUIRED)
        expected = suitability.assess(CV, TITLE, remainder)
        self.assertTrue(expected["ready"])

        def submit(*args, on_letter, **kwargs):
            on_letter()
            return "submitted", "Receipt."

        self.form.side_effect = submit
        with patch.object(suitability, "assess", wraps=suitability.assess) as assess:
            report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "submitted")
        assess.assert_called_once_with(CV, TITLE, remainder)
        self.assertEqual(row["suitability"], expected)
        self.assertFalse(self.jobs[0]["suitability"]["ready"])
        self.assertEqual(self.refresh.call_args.kwargs["postings"], [(REQUIRED, GUEST)])
        self.assertEqual(self.refresh.call_args.kwargs["gaps"], [])
        self.assertEqual(self.select.call_args.args[-1], REQUIRED)
        self.assertEqual(self.form.call_args.args[0], GUEST)
        self.assertEqual(self.form.call_args.kwargs["package"].description, REQUIRED)
        self.assertIn(fingerprint(self.select.return_value.letter["buffer"]), row["letter"])
        self.assertNotIn(REQUIRED, json.dumps(report))

    def test_required_guest_letter_and_final_gates_precede_pacing(self):
        self.guest_source()
        self.guest_plan()
        self.guest_posting()
        for change in (dict(letter=None), dict(ats={"status": "review"}), dict(suitability={"ready": False}),
                       dict(description=apply._without_letter_request(REQUIRED))):
            self.select.reset_mock()
            self.select.return_value = packet(**(dict(description=REQUIRED) | change))
            result = pilot.once()
            self.assertEqual(result["jobs"][0]["status"], "held")
            self.select.assert_called_once()
            self.clock.return_value = result["next_check"] + 1
        self.reserve.assert_not_called()
        self.form.assert_not_called()

    def test_packet_letter_requirement_skips_lever_before_reserving_a_guest_form(self):
        with patch.object(apply, "_contact_field", side_effect=["Pat", "Example", ""]):
            self.assertEqual(self.enroll(platforms=["lever", "greenhouse"]), 0)
        self.jobs.append(dict(HIT, provider="greenhouse", url=GUEST))
        self.evidence.append((DESCRIPTION, GUEST))
        self.select.return_value = packet(letter_required=True)

        def submit(*args, on_letter, **kwargs):
            on_letter()
            return "submitted", "Receipt."

        self.form.side_effect = submit
        report = pilot.once()
        self.assertEqual([(r["url"], r["status"]) for r in report["jobs"]],
                         [(URL, "held"), (GUEST, "submitted")])
        self.reserve.assert_called_once()
        self.assertEqual(self.reserve.call_args.args[1:4], ("application", GUEST, "museum"))
        self.assertEqual(self.form.call_args.args[0], GUEST)
        self.assertIs(self.form.call_args.kwargs["package"], self.select.return_value)
        self.assertIn(fingerprint(b"letter bytes"), report["jobs"][1]["letter"])
        self.send.assert_not_called()

    def test_strict_packet_flag_and_required_guest_document_before_pacing(self):
        self.guest_plan()
        changes = [dict(letter_required=value) for value in (0, 1, "false", None)]
        changes.extend([dict(letter_required=True, letter=None),
                        dict(letter_required=True, letter=document("letter.docx", b"")),
                        dict(letter_required=False, letter=None, body=None)])
        self.jobs = [dict(HIT, provider="greenhouse", url=GUEST + str(i)) for i in range(len(changes))]
        self.evidence = [(DESCRIPTION, job["url"]) for job in self.jobs]
        self.select.side_effect = [packet(**change) for change in changes]
        report = pilot.once()
        self.assertEqual([row["status"] for row in report["jobs"]], ["held"] * 6 + ["submitted"])
        self.reserve.assert_called_once()
        self.assertEqual(self.reserve.call_args.args[2], self.jobs[-1]["url"])
        self.assertEqual(self.form.call_args.args[0], self.jobs[-1]["url"])

    def test_packet_letter_requirement_needs_exact_approved_email_body_and_document(self):
        self.jobs = [dict(HIT, decision=dict(HIT["decision"], route="email"))]
        self.evidence = [(DESCRIPTION + INVITE, URL)]
        for body, letter in ((RULE["body"], document("letter.docx", b"letter")), (TOKEN, None)):
            rule = dict(RULE, title=HIT["title"], body=body)
            self.assertEqual(self.enroll(mail=MAIL, email_applications=[rule]), 0)
            self.select.return_value = packet(description=DESCRIPTION + INVITE, letter_required=True, letter=letter)
            report = pilot.once()
            self.assertEqual(report["jobs"][0]["status"], "held")
            self.clock.return_value = report["next_check"] + 1
            self.reserve.assert_not_called()
            self.send.assert_not_called()
            self.form.assert_not_called()
        self.select.return_value = chosen = packet(description=DESCRIPTION + INVITE, letter_required=True)
        report = pilot.once()
        self.assertEqual(report["jobs"][0]["status"], "sent")
        self.assertIs(self.send.call_args.kwargs["package"], chosen)
        self.assertEqual(self.send.call_args.args[2]["body"], TOKEN)
        self.assertIn("Cover letter.txt " + fingerprint(chosen.body.encode()), reports.render(report))
        self.assertNotIn(fingerprint(chosen.letter["buffer"]), reports.render(report))
        self.assertNotIn(fingerprint(chosen.body.encode()), reports.render(report, local=False))

    def test_guest_qualification_conflicts_and_ats_holds_survive_letter_request(self):
        self.guest_source()
        self.guest_plan()
        for body in (WORK + " Cover letter and work permit required.",
                     REQUIRED + " Valid work permit required.", REQUIRED + " PMP required.",
                     REQUIRED + " Cover letter optional.", REQUIRED + " Do not include a cover letter.",
                     REQUIRED + " Include a cover letter only if you hold a permit."):
            with self.subTest(case=body):
                before = self.guest_posting(body)
                result = pilot.once()
                row, = result["jobs"]
                self.assertEqual((row["status"], row["suitability"]), ("held", before))
                self.clock.return_value = result["next_check"] + 1
        for status, posting in (("blocked", "ready"), ("ready", "blocked")):
            self.file.return_value = dict(status=status, fixes=[])
            self.guest_posting(ats=dict(status=posting, fixes=[]))
            result = pilot.once()
            self.assertEqual(result["jobs"][0]["status"], "held")
            self.assertEqual(result["jobs"][0]["ats"]["status"], "blocked")
            self.clock.return_value = result["next_check"] + 1
        self.select.assert_not_called()
        self.reserve.assert_not_called()
        self.form.assert_not_called()

    def test_only_enrolled_verified_guest_forms_can_rescreen(self):
        self.guest_source()
        cold = dict(RULE, title=TITLE, provider="greenhouse", kind="cold")
        note = dict(company="museum", title=TITLE, subject="Hello", body="Hello", to="a@museum.test")
        for case in ("legacy", "lever", "outreach", "unenrolled", "email", "cold", "missing", "duplicate"):
            with self.subTest(case=case):
                if case in ("lever", "outreach", "unenrolled"):
                    options = dict(outreach=[note], mail=MAIL) if case == "outreach" else {}
                    self.assertEqual(self.enroll(**options), 0)
                elif case == "legacy":
                    self.guest_plan(tracks=[dict(self.track, tailor=False)])
                elif case in ("email", "cold"):
                    rule = dict(cold, kind="application") if case == "email" else cold
                    self.guest_plan(mail=MAIL, email_applications=[rule])
                else:
                    self.guest_plan()
                changes = dict(provider="lever", url=URL) if case in ("lever", "outreach") else {}
                before = self.guest_posting(**changes)
                if case == "missing":
                    self.evidence = []
                if case == "duplicate":
                    self.evidence *= 2
                with patch.object(suitability, "assess", wraps=suitability.assess) as assess:
                    result = pilot.once()
                row, = result["jobs"]
                self.assertEqual((row["status"], row["suitability"]), ("held", before))
                assess.assert_not_called()
                self.clock.return_value = result["next_check"] + 1
        self.select.assert_not_called()
        self.reserve.assert_not_called()
        self.form.assert_not_called()
        self.send.assert_not_called()

    def test_cli_requires_apply_terminal_and_separate_consent_before_replacement(self):
        args = ["--cv", self.cv, "--location", "Remote"]
        self.assertEqual(self.setup(*args, "--apply"), 0)
        before = plans.current()
        self.assertNotIn("tailor", json.loads(before[1])["tracks"][0])
        self.assertEqual(self.setup(*args, "--tailor"), 2)
        self.ask.assert_not_called()
        self.assertEqual(self.setup("--plan", self.plan, "--tailor"), 2)
        self.ask.assert_not_called()
        with patch("jobhawk.apply._terminal", return_value=False):
            self.assertEqual(self.setup(*args, "--apply", "--tailor"), 2)
            self.ask.assert_not_called()
        for declined in ("APPLY", "TAILOR", "ENABLE"):
            self.ask.side_effect = lambda prompt, token: not token.startswith(declined + " ")
            self.assertEqual(self.setup(*args, "--apply", "--tailor"), 2)
            self.assertEqual(self.approvals()[-1], declined)
            self.assertEqual(plans.current(), before)
        self.ask.side_effect = None
        self.assertEqual(self.setup(*args, "--apply", "--tailor"), 0)
        self.assertEqual(self.approvals(), ["APPLY", "TAILOR", "ENABLE"])
        self.assertEqual(json.loads(plans.current()[1])["tracks"][0]["tailor"], "dna-v1")
        for term in ("verified", "DOCX", "cover letter", "guest", TOKEN):
            self.assertIn(term, self.out.getvalue())
        self.search.assert_not_called()
        self.select.assert_not_called()

    def test_only_strict_per_track_requests_with_an_application_route(self):
        for value in ("dna-v1", "true", 1, 0, None, [], {}):
            with self.subTest(value=value):
                self.assertEqual(self.enroll(tracks=[dict(self.track, tailor=value)]), 2)
                self.ask.assert_not_called()
        self.assertEqual(self.enroll(tailor=True), 2)
        self.assertEqual(self.enroll(apply=False), 2)
        note = dict(company="museum", title=HIT["title"], subject="Hello", body="Hello", to="a@museum.test")
        self.assertEqual(self.enroll(apply=False, outreach=[note], mail=MAIL), 2)
        other = dict(self.track, title=RULE["title"], tailor=False)
        self.assertEqual(self.enroll(tracks=[self.track, other], apply=False, mail=MAIL,
                                     email_applications=[RULE]), 2)
        self.ask.assert_not_called()
        self.assertEqual(self.enroll(tracks=[self.track, other]), 0)
        one, two = json.loads(plans.current()[1])["tracks"]
        self.assertEqual(one["tailor"], "dna-v1")
        self.assertNotIn("tailor", two)
        self.assertEqual(self.approvals(), ["APPLY", "TAILOR", "ENABLE"])
        self.jobs = []
        self.clock.return_value = pilot.once()["next_check"] + 1
        self.jobs = [dict(HIT, title=other["title"])]
        self.assertEqual(pilot.once()["jobs"][0]["status"], "submitted")
        self.select.assert_not_called()
        self.assertEqual(self.form.call_args.args[1:3], (TEXT, self.original))
        self.assertTrue({"package", "on_letter"}.isdisjoint(self.form.call_args.kwargs))

    def test_claim_validates_scope_before_advancing_even_with_matching_checksum(self):
        self.assertEqual(self.enroll(tracks=[dict(self.track, tailor=False)]), 0)
        token, original, *_ = plans.current()
        for marker, enabled in ((True, True), (False, True), ("dna-v2", True), (None, True), ("dna-v1", False)):
            with self.subTest(marker=marker, enabled=enabled):
                plan = json.loads(original)
                plan["tracks"][0]["tailor"] = marker
                plan["apply"] = enabled
                data = json.dumps(plan)
                signed = token[:33] + sha256((token[:32] + data).encode()).hexdigest()
                with plans._state() as db:
                    db.execute("UPDATE plan SET token=?, settings=?", (signed, data))
                before = plans.current()
                with self.assertRaises(ValueError):
                    plans.claim()
                self.assertEqual(plans.current(), before)

    def test_fresh_profile_exact_evidence_order_and_private_document_receipt(self):
        saved = self.home / "private-saved.md"
        saved.write_bytes(b"manual letter")
        self.assertEqual(self.enroll(tracks=[dict(self.track, letter=saved.name)]), 0)
        self.file.return_value = dict(status="review", fixes=["Check formatting."])
        self.jobs.append(dict(HIT, company="second", url=SECOND))
        self.evidence.insert(0, ("Other posting.", SECOND))
        chosen = self.select.return_value
        events = []
        self.refresh.side_effect = lambda *a, **kw: events.append("profile") or self.refresh.return_value
        self.select.side_effect = lambda *a: events.append("select") or chosen

        def submit(*args, on_letter, **kwargs):
            events.append("submit")
            on_letter()
            return "submitted", "Receipt."

        self.form.side_effect = submit
        report = pilot.once()
        first, second = report["jobs"]
        self.assertEqual(events, ["profile", "select", "submit"])
        self.assertEqual((first["status"], second["status"]), ("submitted", "deferred"))
        track = json.loads(plans.current()[1])["tracks"][0]
        self.select.assert_called_once_with(TEXT, self.original, track, self.refresh.return_value, DESCRIPTION)
        self.assertIs(self.select.call_args.args[3], self.refresh.return_value)
        self.assertEqual(self.form.call_args.args, (URL, chosen.text, chosen.attachment, CONTACT))
        self.assertIs(self.form.call_args.kwargs["package"], chosen)
        self.assertEqual(first["ats"]["status"], "ready")
        self.assertIn("ATS ready", first["reason"])
        self.assertIn("Receipt.", first["reason"])
        self.assertIn("tailored", first["cv"].lower())
        self.assertEqual(receipts._version(first, sha256(chosen.attachment["buffer"]).hexdigest()[:10]), "matching")
        self.assertIn(fingerprint(chosen.letter["buffer"]), first["letter"])
        self.assertIn("letter", first["next_step"].lower())
        self.assertNotIn(fingerprint(chosen.letter["buffer"]), second["letter"])
        self.assertEqual(pilot._latest(), report)
        for secret in (str(self.home), "private-", TEXT, DESCRIPTION, chosen.text, chosen.body, "letter bytes"):
            self.assertNotIn(secret, json.dumps(report))
        self.assertEqual(self.cv.read_bytes(), MASTER)
        self.assertEqual(list(self.home.rglob("*.docx")), [self.cv])

    def test_original_selection_no_phantom_letter_without_callback(self):
        self.assertEqual(self.enroll(), 0)
        self.select.return_value = packet(variant="original", text=TEXT, attachment=self.original)
        row, = pilot.once()["jobs"]
        self.assertEqual(row["status"], "submitted")
        self.assertIn(fingerprint(MASTER), row["cv"])
        self.assertIn("original", row["cv"].lower())
        self.assertNotIn("[", row["letter"])
        self.assertNotIn("letter", row["next_step"].lower())

    def test_local_digest_shows_selected_fingerprints_within_the_entry_budget(self):
        self.guest_plan()
        self.jobs = [dict(HIT, provider="greenhouse", url=GUEST)]
        self.evidence = [(DESCRIPTION, GUEST)]

        def submit(*args, on_letter, **kwargs):
            on_letter()
            return "submitted", "Receipt."

        self.form.side_effect = submit
        pilot.once()
        report = pilot._latest()
        row, = report["jobs"]
        cv = "Tailored CV.docx " + fingerprint(b"selected bytes")
        letter = "Cover letter.docx " + fingerprint(b"letter bytes")
        self.assertEqual((row["cv"], row["letter"]), (cv, letter))
        local = reports.render(report)
        for label in (cv, letter):
            self.assertIn(label, local)
            self.assertNotIn(label, reports.render(report, local=False))
        for secret in ("private-", self.select.return_value.body, self.select.return_value.text):
            self.assertNotIn(secret, local)
        large = reports.render(dict(report, jobs=[dict(row, reason="x" * 400)] * 60))
        self.assertLessEqual(len(large), 4000)
        shown = large.count(GUEST)
        self.assertGreater(shown, 0)
        self.assertEqual((large.count(cv), large.count(letter)), (shown, shown))
        self.assertIn(f"{60 - shown} more jobs in the full report.", large)

    def test_local_digest_excludes_absent_letters_private_values_and_legacy_filenames(self):
        self.assertEqual(self.enroll(), 0)
        self.select.return_value = packet(variant="original", text=TEXT, attachment=self.original)
        report = pilot.once()
        row, = report["jobs"]
        local = reports.render(report)
        self.assertIn("Original CV " + fingerprint(MASTER), local)
        self.assertNotIn("None", local)
        self.assertNotIn("Cover letter", local)
        self.assertNotIn("Original CV", reports.render(report, local=False))
        bad = ("private-name.docx [abcdef1234]", "private/Original CV [abcdef1234]",
               "Tailored CV.docx [abcdef1234]\nprivate", "Original CV [ABCDEF1234]",
               "Original CV [abcde]", "Cover letter.txt [abcdef1234] private")
        baseline = reports.render(dict(report, jobs=[dict(row, cv="", letter="")]))
        for value in bad:
            dirty = dict(row, cv=value, letter=value, attachment="private", body="private")
            self.assertEqual(reports.render(dict(report, jobs=[dirty])), baseline)
            self.assertEqual(reports.render(dict(report, jobs=[dict(row, letter=value)])), local)
        # Fixed-plan filenames can coincide exactly with a generated label.
        fixed = dict(status="submitted", cv="Tailored CV.docx [abcdef1234]", letter="Cover letter.docx [0123456789]")
        self.assertEqual(reports.render(dict(jobs=[fixed])), reports.render(dict(jobs=[dict(status="submitted")])))

    def test_blocked_first_choice_does_not_leak_its_packet_to_the_next_form(self):
        self.assertEqual(self.enroll(), 0)
        self.jobs.append(dict(HIT, company="second", url=SECOND))
        self.evidence.append(("Another posting", SECOND))
        other = packet(description="Another posting", letter=None, body=None,
                       attachment=document("resume.docx", b"other bytes"), text="Other CV",
                       ats={"status": "ready", "detail": "private-check"},
                       suitability={"ready": True, "detail": "private-facts"})
        self.select.side_effect = [packet(), other]
        self.reserve.side_effect = [engine.Blocked("Company cooldown."), "fictional-ticket"]
        with patch.object(engine, "finish") as finish:
            report = pilot.once()
        first, second = report["jobs"]
        self.assertEqual((first["status"], second["status"]), ("held", "submitted"))
        self.assertEqual(first["reason"], "Company cooldown.")
        self.assertEqual([c.args[-1] for c in self.select.call_args_list], [DESCRIPTION, "Another posting"])
        self.form.assert_called_once()
        self.assertEqual(self.form.call_args.args, (SECOND, other.text, other.attachment, CONTACT))
        self.assertIs(self.form.call_args.kwargs["package"], other)
        self.assertIn(fingerprint(other.attachment["buffer"]), second["cv"])
        self.assertNotIn("[", second["letter"])
        self.assertNotIn("private-", json.dumps(report))
        finish.assert_called_once_with(plans.root() / "pacing", "fictional-ticket", "submitted")

    def test_file_review_cannot_unblock_a_posting_or_a_blocked_file(self):
        self.assertEqual(self.enroll(), 0)
        for file_status, job_status in (("review", "blocked"), ("blocked", "ready")):
            self.file.return_value = dict(status=file_status, fixes=["Check the file."])
            self.jobs = [dict(HIT, ats=dict(status=job_status, fixes=[]))]
            report = pilot.once()
            row, = report["jobs"]
            self.assertEqual((row["status"], row["ats"]["status"]), ("held", "blocked"))
            self.clock.return_value = report["next_check"] + 1
        self.select.assert_not_called()
        self.reserve.assert_not_called()

    def test_ambiguous_missing_or_mismatched_evidence_and_prior_holds_never_select(self):
        self.assertEqual(self.enroll(), 0)
        for evidence, jobs in (([], [HIT]), (self.evidence * 2, [HIT]), ([(DESCRIPTION, SECOND)], [HIT]),
                               ([("  ", URL)], [HIT]), (self.evidence, [HIT, HIT]),
                               (self.evidence, [dict(HIT, provider="greenhouse")]),
                               (self.evidence * 2, [dict(HIT, title=HIT["title"].upper())]),
                               (self.evidence, [dict(HIT, ats=dict(status="blocked", fixes=[]))]),
                               (self.evidence, [dict(HIT, suitability=dict(HIT["suitability"], ready=False))])):
            self.jobs, self.evidence = jobs, evidence
            result = pilot.once()
            self.assertEqual([r["status"] for r in result["jobs"]], ["held"] * len(jobs))
            self.clock.return_value = result["next_check"] + 1
        self.select.assert_not_called()
        self.reserve.assert_not_called()
        self.form.assert_not_called()

    def test_bad_selection_is_local_to_one_listing_and_uncertainty_consumes_the_pass(self):
        self.assertEqual(self.enroll(), 0)
        self.jobs = [dict(HIT, company=f"shop{i}", url=URL.replace("museum", f"shop{i}")[:-1] + str(i))
                     for i in range(9)]
        self.evidence = [(DESCRIPTION, job["url"]) for job in self.jobs]
        self.select.side_effect = [ValueError("private-secret"), packet(ats={"status": "review"}),
                                   packet(suitability={"ready": 1}), packet(description=DESCRIPTION.strip()),
                                   packet(variant="custom"), packet(attachment={}), packet(text=""), packet()]
        self.form.side_effect = RuntimeError("private-error")
        report = pilot.once()
        self.assertEqual([r["status"] for r in report["jobs"]], ["held"] * 7 + ["uncertain", "deferred"])
        self.reserve.assert_called_once()
        self.assertEqual(self.reserve.call_args.args[2:4], (self.jobs[7]["url"], "shop7"))
        self.form.assert_called_once()
        self.assertNotIn("private-", json.dumps(report))
        self.clock.return_value = report["next_check"] + 1
        self.jobs = self.jobs[7:8]
        self.select.side_effect = None
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.form.assert_called_once()

    def test_changed_master_during_selection_cannot_reserve(self):
        self.assertEqual(self.enroll(), 0)

        def change(*args):
            self.cv.write_bytes(b"replacement")
            return packet()

        self.select.side_effect = change
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.reserve.assert_not_called()
        self.form.assert_not_called()

    def test_live_authorization_and_serialized_dispatch_recheck_master_and_ticket(self):
        self.assertEqual(self.enroll(), 0)
        observations = []

        def submit(*args, allowed, dispatch, **kwargs):
            def observe():
                observations.append(allowed())
                with dispatch(lambda: True) as enabled:
                    observations.append(enabled)
            observe()
            with dispatch(lambda: False) as enabled:
                observations.append(enabled)
            with patch.object(engine, "pending", return_value=False):
                observe()
            self.cv.write_bytes(b"changed")
            observe()
            self.cv.write_bytes(MASTER)
            plans.stop()
            observe()
            return "held", "Stopped."

        self.form.side_effect = submit
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.assertEqual(observations, [True, True, False, False, False, False, False, False, False])

    def test_email_passes_original_pins_and_records_only_exact_generated_body(self):
        for i, body in enumerate((TOKEN, RULE["body"])):
            with self.subTest(template=body == TOKEN):
                rule = dict(RULE, title=HIT["title"], body=body)
                url = URL[:-1] + str(i)
                self.jobs = [dict(HIT, url=url, decision=dict(HIT["decision"], route="email"))]
                self.evidence = [(DESCRIPTION + INVITE, url)]
                self.select.return_value = chosen = packet(description=DESCRIPTION + INVITE)
                with patch.object(Path, "home", return_value=self.home / str(i)):
                    Path.home().mkdir()
                    self.assertEqual(self.enroll(apply=False, mail=MAIL, email_applications=[rule]), 0)
                    self.assertEqual(self.approvals(), ["EMAIL APPLICATION", "TAILOR", "ENABLE"])
                    row, = pilot.once()["jobs"]
                self.assertEqual(row["status"], "sent")
                self.assertEqual(self.send.call_args.args[2], rule)
                self.assertEqual(self.send.call_args.args[5:], (TEXT, self.original))
                self.assertIs(self.send.call_args.kwargs["package"], chosen)
                self.assertIn(fingerprint(chosen.attachment["buffer"]), row["cv"])
                self.assertEqual(fingerprint(chosen.body.encode()) in row["letter"], body == TOKEN)
                self.assertNotIn(fingerprint(chosen.letter["buffer"]), row["letter"])
                self.assertNotIn(chosen.body, str(row))
                self.form.assert_not_called()

    def test_missing_requested_email_body_holds_without_falling_back_to_form(self):
        rule = dict(RULE, title=HIT["title"], body=TOKEN)
        self.assertEqual(self.enroll(mail=MAIL, email_applications=[rule]), 0)
        self.jobs = [dict(HIT, decision=dict(HIT["decision"], route="email"))]
        self.evidence = [(DESCRIPTION + INVITE, URL)]
        self.select.return_value = packet(description=DESCRIPTION + INVITE, body=None, letter=None)
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.reserve.assert_not_called()
        self.send.assert_not_called()
        self.form.assert_not_called()

    def test_email_authorization_loses_pin_and_held_attempt_has_no_letter(self):
        rule = dict(RULE, title=HIT["title"], body=TOKEN)
        self.assertEqual(self.enroll(apply=False, mail=MAIL, email_applications=[rule]), 0)
        self.jobs = [dict(HIT, decision=dict(HIT["decision"], route="email"))]
        self.evidence = [(DESCRIPTION + INVITE, URL)]
        self.select.return_value = packet(description=DESCRIPTION + INVITE)
        observations = []

        def send(*args, active, guard, **kwargs):
            for data in (MASTER, b"changed"):
                self.cv.write_bytes(data)
                observations.append(active())
                with guard() as enabled:
                    observations.append(enabled)
            return "held", "Stopped."

        self.send.side_effect = send
        row, = pilot.once()["jobs"]
        self.assertEqual(observations, [True, True, False, False])
        self.assertEqual(row["status"], "held")
        self.assertNotIn("[", row["letter"])
        self.form.assert_not_called()

    def test_approved_text_outreach_stays_separate(self):
        action = dict(company="museum", title=HIT["title"], subject="Hello", body="Hello", to="a@museum.test")
        self.assertEqual(self.enroll(mail=MAIL, outreach=[action]), 0)
        with patch.object(pilot, "_outreach", return_value=("sent", "Outreach.")) as outreach:
            row, = pilot.once()["jobs"]
        self.assertEqual(row["approach"], "Approved email only")
        self.assertEqual(outreach.call_args.args[2:5], (action, MAIL, TEXT))
        self.select.assert_not_called()
        self.send.assert_not_called()
        self.form.assert_not_called()
