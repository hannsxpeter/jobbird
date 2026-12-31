"""Fictional inspection reports only. No job board or application is opened."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from jobhawk import boards, links, preparation, resume, review


PAGE = "https://job-boards.greenhouse.io/example/jobs/123"
UUID = "7a62354f-ad21-44c3-a813-ec48839f87ec"
BIO = "Data Analyst\nBuilt dashboards with SQL.\nPat Fiction\npat@example.test"
QUESTION = {"label": "Resume", "required": True, "fields": [{"type": "input_file"}]}


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.fetch = self.enterContext(patch("jobhawk.boards._fetch_json"))
        self.fetch.side_effect = AssertionError("Unexpected request")

    def board(self, text="Build dashboards with SQL.", *, bio=BIO, questions=None, location="Remote"):
        self.fetch.side_effect = [{
            "id": 123, "absolute_url": "https://example.test/jobs?token=secret",
            "title": "Data Analyst", "location": {"name": location}, "contentPlain": text,
            "questions": [QUESTION] if questions is None else questions,
        }]
        return review.inspect_job(PAGE + "?ref=private", resume_text=bio)

    def offline(self, text=None, fields=None, letter=None, bio=BIO):
        report = review.inspect_job("https://example.test", resume_text=bio,
                                    job_text=text, fields=fields)
        return preparation.prepare(report, bio, letter_text=letter, job_text=text)

    def test_review_uses_only_the_canonical_link_and_preserves_decision(self):
        report = self.board()
        before = deepcopy(report)
        data = preparation.prepare(report, BIO)
        self.assertEqual(report, before)
        self.assertEqual(set(data), {"state", "priority", "effort", "minutes", "application_page",
                                     "mentions", "gaps", "more_terms", "form", "letter", "checks"})
        self.assertEqual((data["state"], data["application_page"]), ("review", PAGE))
        for key in ("priority", "effort", "minutes"):
            self.assertEqual(data[key], report["decision"][key])
        lines = preparation.describe(data)
        self.assertIn("Application page | " + PAGE, lines)
        self.assertIn("Review", lines[0])
        self.assertNotIn("secret", json.dumps(data) + str(lines))
        self.assertNotIn("private", json.dumps(data) + str(lines))
        self.fetch.assert_called_once()

    def test_other_public_boards_have_no_form_evidence(self):
        for url, payload in [
            (f"https://jobs.lever.co/example/{UUID}",
             [{"id": UUID, "text": "Analyst", "hostedUrl": PAGE}]),
            (f"https://jobs.ashbyhq.com/example/{UUID}",
             {"jobs": [{"id": UUID, "title": "Analyst", "jobUrl": PAGE}]}),
        ]:
            self.fetch.side_effect = [payload]
            report = review.inspect_job(url, resume_text=BIO)
            data = preparation.prepare(report, BIO)
            self.assertEqual(data["application_page"], url)
            self.assertEqual(data["form"], {"available": False, "required": {},
                                            "uploads": [], "unspecified": []})
            self.assertEqual(data["letter"]["requirement"], "unknown")

    def test_stop_overrides_verification_and_priority_does_not_control_state(self):
        remote = BIO + "\nRemote only"
        for data in [self.offline("This position is closed."),
                     preparation.prepare(self.board("Position filled."), BIO),
                     preparation.prepare(self.board("Must work on-site.", bio=remote, location=""), remote),
                     self.offline("Must work on-site.", bio=remote)]:
            self.assertEqual(data["state"], "stop")
            self.assertNotIn("application_page", data)
            self.assertIn("Stop", preparation.describe(data)[0])
        ambiguous = self.board("Must work on-site.", bio=remote, location="Remote")
        self.assertEqual(preparation.prepare(ambiguous, remote)["state"], "verify")
        closed = self.offline("Position closed. Cover letter required.")
        self.assertEqual(closed["checks"], ["This opening is closed."])
        report = self.board("Maintain servers and test backups.", bio=BIO + "\nManaged budgets.")
        data = preparation.prepare(report, BIO + "\nManaged budgets.")
        self.assertEqual((data["priority"], data["state"]), ("skip", "review"))

    def test_verify_on_unconfirmed_links_errors_and_unresolved_constraints(self):
        supplied = review.inspect_job(PAGE, resume_text=BIO, job_text="SQL")
        self.fetch.side_effect = boards.BoardError("Fictional outage")
        failed = review.inspect_job(PAGE, resume_text=BIO)
        for report in [supplied, failed, self.board(questions=[]), self.board("No sponsorship."),
                       review.inspect_job("https://example.test", resume_text=BIO)]:
            data = preparation.prepare(report, BIO)
            self.assertEqual(data["state"], "verify")
            self.assertNotIn("application_page", data)
            self.assertNotIn("https://", str(preparation.describe(data)))
        report = self.board()
        for link in [dict(report["link"], url="https://example.test/apply"),
                     dict(report["link"], url=PAGE + "?token=secret"),
                     dict(report["link"], id="456"),
                     dict(report["link"], url="http://example.test"), {},
                     links.identify("https://www.linkedin.com/jobs/view/123/")]:
            data = preparation.prepare(dict(report, link=link), BIO)
            self.assertEqual(data["state"], "verify")
            self.assertNotIn("application_page", data)
        for change in ({"status": "unverified"}, {"constraints": "unknown"}):
            data = preparation.prepare(dict(report, decision=dict(report["decision"], **change)), BIO)
            self.assertEqual(data["state"], "verify")
            self.assertNotIn("application_page", data)

    def test_mentions_are_clean_nonempty_line_pointers_not_claims(self):
        bio = ("\nData Analyst\r\n   \nSQL@example.test\nhttps://example.test/Java\n"
               "No experience with JavaScript or C++.\n\nPower   BI, SQL and SQL\nSQL\nSQL\nSQL")
        data = self.offline("Java, JavaScript SQL C++ Power BI NoSQL Excel", bio=bio)
        self.assertEqual(data["mentions"], {"JavaScript": [4], "SQL": [5, 6, 7],
                                            "C++": [4], "Power BI": [5]})
        self.assertEqual(data["gaps"], ["Java", "Excel"])
        self.assertFalse(data["more_terms"])
        text = "\n".join(preparation.describe(data))
        self.assertIn("SQL", text)
        self.assertIn("5, 6, 7", text)
        self.assertIn("nonempty", text)
        self.assertIn("mention", text.lower())
        self.assertIn("Excel", text)
        self.assertNotIn("No experience", text)

    def test_bound_work_and_output_at_resume_limit_including_late_terms(self):
        known = "SQL Git Kotlin Linux AWS Swift Scrum Docker Terraform C#"
        missing = "Java Python C++ Ruby JavaScript React Excel Tableau Django"
        prefix = "xx\n" * ((resume._MAX_TEXT - len(known)) // 3)
        bio = (prefix + known).ljust(resume._MAX_TEXT)
        report = review.inspect_job(PAGE, resume_text=bio, job_text=known + " " + missing)
        scanned = 0
        original = resume.skill_terms

        def count_chars(text):
            nonlocal scanned
            scanned += len(text)
            return original(text)

        with patch.object(resume, "skill_terms", count_chars):
            data = preparation.prepare(report, bio, letter_text="Django")
        self.assertGreater(scanned, 0)
        self.assertLessEqual(scanned, resume._MAX_TEXT + len("Django"))
        last = len(bio.splitlines())
        self.assertEqual(data["mentions"], {term: [last] for term in known.split()[:8]})
        self.assertTrue(data["more_terms"])
        self.assertEqual(data["gaps"], missing.split()[:8])
        self.assertEqual(data["letter"]["verify_terms"], ["Django"])
        self.assertIn("eight", " ".join(preparation.describe(data)))
        with self.assertRaises(ValueError):
            preparation.prepare(report, bio + "x")

    def test_questions_by_kind_only_with_screening_consent_and_uploads(self):
        report = self.board(questions=[
            {**QUESTION, "fields": [{"type": "input_file"}, {"type": "textarea"}]},
            {"label": "Describe TopSecret", "required": True, "type": "textarea"},
            {"label": "Available to start?", "required": True, "type": "text"},
            {"label": "I agree to private terms", "required": True, "type": "checkbox"},
            {"label": "Portfolio", "type": "url"},
            {"label": "Transcript", "type": "input_file", "required": False},
            {"label": "Additional file", "required": True,
             "fields": [{"type": "input_file", "name": "cover_letter"}]},
        ])
        data = preparation.prepare(report, BIO)
        self.assertEqual(data["form"], {
            "available": True, "required": {"resume": 1, "screening": 2, "consent": 1,
                                            "cover_letter": 1},
            "uploads": ["resume", "cover_letter"], "unspecified": ["portfolio"]})
        self.assertEqual(data["letter"]["requirement"], "required")
        text = "\n".join(preparation.describe(data)).lower()
        for word in ("screening", "consent", "upload", "portfolio", "cover letter"):
            self.assertIn(word, text)
        for phrase in ("topsecret", "private terms", "additional file", "transcript"):
            self.assertNotIn(phrase, json.dumps(data).lower() + text)

    def test_required_answers_and_alternative_uploads_do_not_require_letters(self):
        for label, control, kind in [
            ("Did you include a cover letter?", "radio", "screening"),
            ("Cover letter", "select", "screening"),
            ("Have you uploaded your cover letter", "textarea", "screening"),
            ("Why did you omit a cover letter?", None, "screening"),
            ("Resume or cover letter", "file", "document"),
            ("Cover letter / CV", "file", "document"),
            ("Cover letter (or resume)", "file", "document"),
            ("Cover letter (required)", "radio", "screening"),
            ("Upload a cover letter if applicable", "file", "document"),
        ]:
            with self.subTest(label=label, control=control):
                field = {"label": label, "required": True}
                if control:
                    field["type"] = control
                report = review.inspect_job("https://example.test", resume_text=BIO, fields=[field])
                data = preparation.prepare(report, BIO)
                self.assertEqual(report["form"]["questions"][0]["kind"], kind)
                self.assertNotIn("cover letter", report["decision"]["effort_reason"])
                self.assertEqual(data["form"], {
                    "available": True, "required": {kind: 1}, "unspecified": [],
                    "uploads": ["document"] if control == "file" else []})
                self.assertEqual(data["letter"]["requirement"], "unknown")
                lines = preparation.describe(data)
                self.assertIn("Required fields | " + kind + " (1)", lines)
                self.assertNotIn("required cover letter", " ".join(lines).lower())

    def test_form_kind_drives_effort_and_priority_before_preparation(self):
        for label, control, kind, expected in [
            ("Did you include a cover letter?", "radio", "screening", (7, "low", "opportunistic")),
            ("Resume or cover letter", "input_file", "document", (7, "low", "opportunistic")),
            ("Cover letter", "input_file", "cover_letter", (25, "high", "skip_for_now")),
        ]:
            with self.subTest(label=label):
                report = self.board(questions=[{"label": label, "required": True,
                                                "fields": [{"type": control}]}])
                decision = report["decision"]
                data = preparation.prepare(report, BIO)
                for result in (decision, data):
                    self.assertEqual((result["minutes"], result["effort"], result["priority"]),
                                     expected)
                self.assertEqual("plus cover letter" in decision["effort_reason"],
                                 kind == "cover_letter")
                self.assertEqual(report["form"]["questions"][0]["kind"], kind)
                self.assertEqual(data["form"]["required"], {kind: 1})

    def test_annotated_uploads_keep_letter_obligation_and_conflict(self):
        for label in ("Cover letter (required)", "Cover letter (PDF)",
                      "Upload your cover letter (PDF or DOCX) *"):
            with self.subTest(label=label):
                field = {"label": label, "type": "file", "required": True}
                data = self.offline(fields=[field])
                self.assertEqual(data["form"]["uploads"], ["cover_letter"])
                self.assertEqual(data["form"]["required"], {"cover_letter": 1})
                self.assertEqual(data["letter"]["requirement"], "required")
                self.assertEqual(data["minutes"], 25)
                conflict = self.offline("A cover letter is optional.", [field])
                self.assertTrue(conflict["letter"]["conflict"])
                self.assertEqual(conflict["letter"]["requirement"], "unknown")

    def test_only_letter_fields_contribute_form_signals(self):
        answer = {"label": "Did you attach a cover letter?", "type": "radio", "required": False}
        for field in [{"label": "Cover letter"}, {"label": "Cover letter", "type": "textarea"},
                      {"label": "Upload your cover letter", "type": "file"}]:
            with self.subTest(field=field):
                data = self.offline(fields=[answer, dict(field, required=True)])
                self.assertEqual(data["form"]["required"], {"cover_letter": 1})
                self.assertEqual(data["letter"]["requirement"], "required")
                self.assertFalse(data["letter"]["conflict"])
        report = self.board(questions=[{
            "label": "Additional file", "required": True,
            "fields": [{"name": "cover_letter", "type": "input_file"},
                       {"name": "cover_letter_text", "type": "textarea"}],
        }])
        data = preparation.prepare(report, BIO)
        self.assertEqual(data["form"]["required"], {"cover_letter": 1})
        self.assertEqual(data["letter"]["requirement"], "required")

    def test_wrapped_negations_do_not_turn_into_required_letters(self):
        for text in ("No\ncover letter required.", "NO\r\n  Cover Letter Required.",
                     "No resume or\ncover letter\nis required.",
                     "You do not need to\nsubmit a cover letter.",
                     "YOU DO NOT\nNEED TO\nSUBMIT A COVER LETTER.",
                     "You don't have to\nattach a cover letter."):
            with self.subTest(text=text):
                data = self.offline(text)
                self.assertIn(data["letter"]["requirement"], ("optional", "unknown"))
                self.assertFalse(data["letter"]["do_not_include"])
                self.assertNotIn("required cover letter", " ".join(data["checks"]).lower())

    def test_wrapped_directions_agree_with_form_effort(self):
        for text, omit, minutes in [
            ("No resume or\ncover letter\nis required.", False, 5),
            ("No\ncover letter required.", False, 5),
            ("You do not need to\nsubmit a cover letter.", False, 5),
            ("Do not\ninclude a cover letter.", True, 5),
            ("What to submit\nDo not include a cover letter.", True, 5),
            ("What to submit\nCover letter required.", False, 25),
            ("Cover letter\nis required.", False, 25),
        ]:
            with self.subTest(text=text):
                report = review.inspect_job(PAGE, resume_text=BIO, job_text=text,
                                            fields=[{"label": "Resume", "type": "file",
                                                     "required": True}])
                data = preparation.prepare(report, BIO, job_text=text)
                self.assertEqual(data["letter"]["do_not_include"], omit)
                self.assertEqual(data["letter"]["requirement"] == "required", minutes == 25)
                self.assertEqual(report["decision"]["minutes"], minutes)
                self.assertEqual(data["minutes"], minutes)
                self.assertEqual("plus cover letter" in report["decision"]["effort_reason"],
                                 minutes == 25)

    def test_posting_directions_and_form_signals(self):
        for text, result in [
            ("Cover letter required.", "required"),
            ("Data Analyst\nSQL\nCover letter required", "required"),
            ("Cover letter\nis required.", "required"),
            ("Please submit a cover\nletter.", "required"),
            ("Please include a\ncover letter.", "required"),
            ("You must attach\na brief cover letter.", "required"),
            ("Please include a cover letter with your resume.", "required"),
            ("You must attach a brief cover letter.", "required"),
            ("Must submit a cover letter.", "required"),
            ("Please submit your resume and a cover letter.", "required"),
            ("A cover letter is optional.", "optional"),
            ("Cover letter (optional)", "optional"),
            ("Cover letter not required.", "optional"),
            ("No cover letter is required.", "optional"),
            ("You may include a cover letter.", "optional"),
            ("Cover letter writing experience required.", "unknown"),
            ("Cover letter required?", "unknown"),
            ("Include a cover letter if requested.", "unknown"),
            ("Cover letter required for some positions.", "unknown"),
            ("SQL required.", "unknown"),
            (None, "unknown"),
        ]:
            with self.subTest(text=text):
                letter = self.offline(text)["letter"]
                self.assertEqual(letter["requirement"], result)
                self.assertFalse(letter["do_not_include"])
        field = {"label": "Cover letter", "required": False}
        self.assertEqual(self.offline(fields=[field])["letter"]["requirement"], "optional")
        self.assertEqual(self.offline(fields=[{"label": "Cover letter"}])["letter"]["requirement"],
                         "unknown")
        for text, fields in [
            ("Cover letter required.", [field]),
            ("Cover letter required. A cover letter is optional.", None),
            ("Cover letter required\nCover letter optional", None),
            ("Do not include a cover letter.", [dict(field, required=True)]),
            (None, [field, dict(field, required=True)]),
        ]:
            data = self.offline(text, fields)
            self.assertEqual(data["letter"]["requirement"], "unknown")
            self.assertTrue(data["letter"]["conflict"])
            self.assertIn("conflict", " ".join(data["checks"]).lower())

    def test_explicit_exclusion_is_never_an_invitation_to_add_a_letter(self):
        for text in ("Please do not include a cover letter.", "Don't submit a cover letter.",
                     "Analyst\nPlease do not include a cover letter.",
                     "Do not\ninclude a cover letter.",
                     "Cover letters are not accepted."):
            data = preparation.prepare(self.board(text), BIO, letter_text="Dear team", job_text=text)
            self.assertEqual(data["letter"]["requirement"], "unknown")
            self.assertTrue(data["letter"]["do_not_include"])
            self.assertIn("Do not include a cover letter", " ".join(preparation.describe(data)))
            self.assertNotIn("Cover letter | unknown", preparation.describe(data))

    def test_letter_checks_stay_local_and_do_not_score_or_echo_inputs(self):
        text = "ConfidentialProject needs SQL, Java and Power BI. Cover letter required."
        for marker in ("[Company Name]", "{{role}}", "TODO", "<Hiring Manager>"):
            letter = f"Dear {marker}, LetterSecret SQL Power  BI Java Java Python git@example.test"
            data = self.offline(text, letter=letter)
            self.assertEqual(data["letter"], {
                "requirement": "required", "do_not_include": False, "conflict": False,
                "supplied": True, "verify_terms": ["Java", "Power BI"],
                "placeholders": True, "duplicates_resume": False})
            rendered = "\n".join(preparation.describe(data))
            self.assertIn("placeholder", rendered.lower())
            self.assertIn("independently", rendered.lower())
            self.assertIn("Java", rendered)
            for phrase in ("Pat Fiction", "example.test", "ConfidentialProject", marker, "LetterSecret",
                           "Python", "Git", "ready", "odds", "%", "Built dashboards"):
                self.assertNotIn(phrase, json.dumps(data) + rendered)
        copy = self.offline(text, letter="  " + BIO.lower().replace("\n", "  ") + "  ")
        self.assertTrue(copy["letter"]["duplicates_resume"])
        self.assertIn("repeat", " ".join(copy["checks"]).lower())
        self.assertFalse(self.offline(text)["letter"]["supplied"])

    def test_letter_limits_and_no_raw_report_values(self):
        for value in ("", "\t ", 1, [], "x" * 100001):
            with self.subTest(size=len(str(value))), self.assertRaises(ValueError):
                self.offline(letter=value)
        for value in ("x", "[" * 100000):
            self.assertTrue(self.offline(letter=value)["letter"]["supplied"])
        report = self.board()
        report["skills"]["not_seen"].append("Bogus private body")
        report["form"]["questions"][0]["kind"] = "Bogus private kind"
        data = preparation.prepare(report, BIO)
        self.assertNotIn("Bogus", json.dumps(data) + str(preparation.describe(data)))
