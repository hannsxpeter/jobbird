"""Cross-check the saved CV, public requirements and later applicant corrections."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import apply, cli, pilot, resume, review, shortlist
from test_submissions import BIO, BODY, TITLE, URL, document, listing

REQUIRES = BODY + " Kubernetes is required."
CV = TITLE + "\n" + BIO


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("pathlib.Path.home", return_value=self.home))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("No external requests")))
        self.enterContext(redirect_stdout(StringIO()))
        self.cv = self.home / "original.docx"
        self.cv.write_bytes(document())
        self.posting = self.home / "job.txt"
        self.posting.write_text(REQUIRES, encoding="utf-8")

    def test_employer_contact_restrictions_with_otherwise_eligible_posting(self):
        rule = dict(company="fictional", title=TITLE, to="team@example.test", subject="Analyst role",
                    body="Who handles the store data review?")
        mail = dict(service="gmail", account="paper")

        def guard():
            return nullcontext(True)

        row = dict(url=URL, title=TITLE, location="Remote")
        with patch("jobhawk.reports.email", return_value=True) as send, \
                patch("jobhawk.boards._fetch_json") as fetch:
            for limit in ("No calls or emails.", "Please apply through the website only.",
                          "Applications via careers.example.org only.", "Please apply at jobs.example.org only.",
                          "Applications via https://jobs.example.org/role?id=100 only.",
                          "Applications are only accepted via the portal.",
                          "Unsolicited emails will be ignored.", "We accept online applications only.",
                          "Contacting the hiring manager will disqualify you.",
                          "Unsolicited applications will not be accepted.", "Please avoid direct contact.",
                          "Only shortlisted candidates will be contacted.", "No direct enquiries.",
                          "Please don’t message the hiring manager.", "Emails are not welcome."):
                with self.subTest(limit=limit):
                    fetch.return_value = [dict(listing(URL), descriptionPlain=BODY + " " + limit)]
                    status, _ = pilot._outreach(row, apply._target(URL, False), rule, mail, CV, lambda: True, guard)
                    self.assertEqual(status, "held")
            send.assert_not_called()
            welcome = " We encourage you to apply. This job is remote only. Questions welcome by email."
            fetch.return_value = [dict(listing(URL), descriptionPlain=BODY + welcome)]
            self.assertEqual(pilot._outreach(row, apply._target(URL, False), rule, mail, CV,
                                             lambda: False, guard)[0], "held")
            send.assert_not_called()
            self.assertEqual(pilot._outreach(row, apply._target(URL, False), rule, mail, CV,
                                             lambda: True, guard)[0], "sent")
            send.assert_called_once()

    def test_interactive_review_explains_outlook_ats_and_gap_before_contact_prompt(self):
        for automatic in (False, True):
            with self.subTest(automatic=automatic), redirect_stdout(StringIO()) as out, \
                    patch("jobhawk.apply._terminal", return_value=True), \
                    patch("jobhawk.apply.available", return_value=True), \
                    patch("jobhawk.apply.contacts", side_effect=EOFError) as contacts, \
                    patch("jobhawk.boards._fetch_json", return_value=[dict(listing(URL), descriptionPlain=REQUIRES)]):
                self.assertEqual(apply.command(self.cv, [URL], auto=automatic), 2)
                self.assertEqual(contacts.called, not automatic)
                self.assertIn("Screening outlook", out.getvalue())
                self.assertIn("Kubernetes", out.getvalue())
                self.assertIn("ATS", out.getvalue())

    def test_missing_required_skill_is_a_hold_even_with_strong_fit(self):
        raw = dict(company="fictional", title=TITLE, description=REQUIRES, status="open", location="Remote", url=URL)
        job, = shortlist.rank(CV, [raw])
        self.assertEqual(job["decision"]["fit"], "strong")
        self.assertFalse(job["suitability"]["ready"])
        self.assertIn("Kubernetes", str(job["suitability"]["gaps"]))
        job["application"] = dict(mode="assisted", instructions="Use form.")
        track = dict(title=TITLE, location="Remote", cv=dict(path="cv.docx", sha256="1"*64), letter=None)
        row = pilot._row(job, track)
        self.assertEqual(row["status"], "held")
        self.assertIn("Kubernetes", row["next_step"])
        self.assertIn("ATS", row["reason"])
        with patch("jobhawk.boards._fetch_json", return_value=[dict(listing(URL), descriptionPlain=REQUIRES)]):
            self.assertIsNone(apply._eligible(apply._target(URL, False), CV, True, True))

    def test_inspection_compares_only_supplied_posting_without_contact_data(self):
        report = review.inspect_job(URL, resume_text=resume.read_resume(self.cv), job_text=REQUIRES, prepare=True)
        self.assertIn("Kubernetes", report["ats"]["missing"])
        self.assertFalse(report["suitability"]["ready"])
        self.assertNotIn("alex@example.test", json.dumps(report))
        self.assertIn("Screening outlook", cli._render(report))

    def test_factual_draft_and_rescore_without_touching_original_or_arming(self):
        draft = self.home / "analyst-v2.docx"
        original = self.cv.read_bytes()
        argv = ["profile", str(self.cv), "--role", TITLE, "--job", str(self.posting),
                "--review", "--draft", str(draft)]
        detail = "I deployed our internal reporting service on Kubernetes."
        with patch("jobhawk.apply._terminal", return_value=True), \
                patch("builtins.input", side_effect=lambda prompt: "yes" if "Include" in prompt else detail):
            self.assertEqual(cli.main(argv), 0)
            self.assertNotEqual(cli.main(argv), 0)
        self.assertEqual(self.cv.read_bytes(), original)
        revised = resume.read_resume(draft)
        self.assertIn(BIO, revised)
        self.assertIn(detail, revised)
        self.assertNotIn("is required", revised)
        self.assertFalse(any(self.home.rglob("settings.sqlite3")))
        with redirect_stdout(StringIO()) as captured:
            self.assertEqual(cli.main(["profile", str(draft), "--role", TITLE, "--job", str(self.posting),
                                       "--json"]), 0)
        profile = json.loads(captured.getvalue())
        self.assertIn("Kubernetes", profile["ats"]["matched"])
        self.assertFalse(any(gap["blocking"] and "Kubernetes" in gap["requirement"]
                             for gap in profile["suitability"]["gaps"]))
