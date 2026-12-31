"""Fictional work examples and requirements, entirely offline."""

import unittest
from unittest.mock import patch

from jobhawk import fit, forms


EXPERIENCE = ("Senior Data Analyst\nBuilt sales dashboards in SQL. "
              "Automated monthly revenue reports with Excel.")
DUTIES = "Build SQL dashboards for sales managers. Automate weekly reports using Excel."
SKILLS = ("SQL", "Excel")


class FitTests(unittest.TestCase):
    def test_no_profile_or_search_preferences(self):
        self.assertEqual(fit.assess(None, "Data Analyst", DUTIES, matches=SKILLS), {
            "fit": "unknown", "fit_reason": "No resume or matching search title to compare.",
            "constraints": "clear", "constraint_reason": "", "closed": False,
        })

    def test_watchlist_compares_only_search_preferences(self):
        row = fit.assess(None, "Private Title", "Private details", title_match=True,
                         matches=("arbitrary keyword", "private@example.test"))
        self.assertEqual(row["fit"], "moderate")
        self.assertIn("search", row["fit_reason"].lower())
        self.assertIn("keyword", row["fit_reason"].lower())
        self.assertNotIn("private", str(row).lower())
        self.assertNotIn("arbitrary", str(row))
        self.assertEqual(fit.assess(None, "Analyst", "", title_match=True)["fit"], "unknown")

    def test_same_terms_different_work_and_seniority(self):
        person = fit.profile(EXPERIENCE)
        for title, duties, expected in [
            ("Senior BI Analyst", DUTIES, "strong"),
            ("Junior Data Analyst", DUTIES, "moderate"),
            ("Senior Data Analyst", "Build SQL dashboards. Manage contracts in Excel.", "moderate"),
            ("Senior Data Analyst", "SQL and Excel", "moderate"),
            ("Senior Data Analyst", "Prepare tax returns in Excel. Audit SQL ledgers.", "weak"),
            ("Accountant", "Prepare tax returns in Excel. Audit SQL ledgers.", "weak"),
        ]:
            with self.subTest(title=title, duties=duties):
                row = fit.assess(person, title, duties, matches=SKILLS)
                self.assertEqual(row["fit"], expected)
                if title.startswith("Junior"):
                    self.assertIn("level", row["fit_reason"].lower())

    def test_offline_text_and_preconfirmed_titles(self):
        person = fit.profile("Teacher\nDesigned lessons for students. Assessed student progress.")
        duties = "Design lessons for children and assess their progress."
        for title, text, known in [("", "Classroom Teacher. " + duties, False),
                                   ("Educator", duties, True)]:
            with self.subTest(title=title):
                self.assertEqual(fit.assess(person, title, text, title_match=known)["fit"], "strong")

    def test_sparse_examples_and_missing_words(self):
        person = fit.profile("Data Analyst\nSQL Excel")
        for title, text, matches, expected in [
            ("Data Analyst", "", (), "unknown"),
            ("BI Analyst", "SQL", ("SQL",), "moderate"),
            ("", "SQL", ("SQL",), "unknown"),
            ("", "SQL Excel", SKILLS, "moderate"),
            ("Data Analyst", DUTIES, SKILLS, "moderate"),
        ]:
            with self.subTest(title=title, text=text):
                row = fit.assess(person, title, text, matches=matches, missing=("CPA", "Tableau"))
                self.assertEqual((row["fit"], row["constraints"]), (expected, "clear"))
        result = fit.assess(fit.profile(EXPERIENCE), "Senior Data Analyst", DUTIES,
                            matches=SKILLS, missing=("Tableau",))
        self.assertEqual((result["fit"], result["constraints"]), ("strong", "clear"))

    def test_repetition_and_shared_verbs_alone_cannot_prove_the_work(self):
        person = fit.profile(EXPERIENCE)
        for text in ["Build dashboards. " * 12, "Build roads. Automate traffic lights.",
                     "Build SQL dashboards.", "SQL SQL SQL"]:
            with self.subTest(text=text):
                self.assertNotEqual(fit.assess(person, "Senior Data Analyst", text)["fit"], "strong")

    def test_tools_do_not_substitute_for_duties_or_future_plans_for_experience(self):
        for text in ("Built SQL indexes. Automated Excel imports.",
                     "I want to build SQL dashboards and automate Excel reports.",
                     "I have never built SQL dashboards or automated Excel reports."):
            with self.subTest(text=text):
                person = fit.profile("Data Analyst\n" + text)
                self.assertNotEqual(fit.assess(person, "Data Analyst", DUTIES, matches=SKILLS)["fit"],
                                    "strong")

    def test_reason_never_repeats_resume_or_posting_text(self):
        person = fit.profile("Pat Example pat@example.test\n" + EXPERIENCE)
        result = fit.assess(person, "Senior Data Analyst", DUTIES + " Call Pat Example at 555-0123.",
                            matches=SKILLS)
        for private in ("Pat", "Example", "555", "@", "sales", "revenue", "interview", "%"):
            self.assertNotIn(private.casefold(), str(result).casefold())

    def test_extract_resume_work_once_and_bound_each_posting(self):
        with patch.object(fit, "_duties", wraps=fit._duties) as extract:
            person = fit.profile(EXPERIENCE + " Unrelated material." * 8000)
            self.assertEqual(extract.call_count, 1)
            for _ in range(3):
                row = fit.assess(person, "Senior Data Analyst", DUTIES + " other" * 50000,
                                 matches=SKILLS)
                self.assertLessEqual(len(extract.call_args.args[0]), 100000)
                self.assertEqual(row["constraints"], "check")
            self.assertEqual(extract.call_count, 4)


class ConstraintTests(unittest.TestCase):
    def test_required_consent_checks_authorization_without_repeating_the_label(self):
        questions = forms.from_labels([{
            "label": "I certify that I am legally authorized to work in Canada",
            "type": "checkbox", "required": True,
        }])
        self.assertEqual(questions[0]["kind"], "consent")
        person = fit.profile("Toronto, Canada\n" + EXPERIENCE)
        baseline = fit.assess(person, "Senior Data Analyst", DUTIES)
        self.assertEqual(fit.assess(person, "Senior Data Analyst", DUTIES, questions=questions), {
            **baseline, "constraints": "check", "constraint_reason": "Check work authorization.",
        })

    def test_required_screening_questions_check_only_explicit_terms(self):
        for label, reason in [
            ("Will you now or in the future require sponsorship?", "work authorization"),
            ("Will you need to be sponsored?", "work authorization"),
            ("I confirm I do not need a visa.", "work authorization"),
            ("Do you have authorisation to work here?", "work authorization"),
            ("Employment eligibility", "work authorization"),
            ("Are you currently based in Riverton?", "work location"),
            ("Are you willing to relocate to Riverton?", "work location"),
            ("Can you work in Riverton?", "work location"),
            ("Do you hold a valid driver's licence?", "required credentials"),
            ("Valid driver's license", "required credentials"),
            ("Security clearance", "required credentials"),
            ("I certify that I have an active CPA.", "required credentials"),
            ("Bachelor's degree required.", "required credentials"),
            ("I agree the salary is capped at $70,000.", "pay terms"),
        ]:
            with self.subTest(label=label):
                questions = forms.from_labels([{"label": label, "required": True}])
                row = fit.assess(None, "Analyst", "", questions=questions)
                self.assertEqual((row["constraints"], row["constraint_reason"]),
                                 ("check", f"Check {reason}."))

    def test_optional_unknown_and_unrelated_fields_leave_results_alone(self):
        questions = forms.from_labels([
            {"label": "Do you need visa sponsorship?", "required": False},
            {"label": "You must live in Riverton.", "required": False},
            {"label": "CPA required."},
            {"label": "I agree to the privacy policy.", "required": True},
            {"label": "Veteran status", "required": True},
            {"label": "City of residence", "required": True},
            {"label": "Can you work in a team?", "required": True},
            {"label": "CPA preferred. No degree required.", "required": True},
            {"label": "Salary expectations", "required": True},
        ])
        baseline = fit.assess(None, "Analyst", "")
        for fields in (None, [], questions):
            with self.subTest(fields=fields):
                self.assertEqual(fit.assess(None, "Analyst", "", questions=fields), baseline)

    def test_required_labels_do_not_establish_fit_closure_or_conflict(self):
        person = fit.profile(EXPERIENCE + "\nRemote only")
        questions = forms.from_labels([
            {"label": "Applications are closed. " + DUTIES, "required": True},
            {"label": "Can you work on-site only?", "required": True},
            {"label": "Do you require sponsorship?", "required": True},
        ])
        baseline = fit.assess(person, "Senior Data Analyst", "CPA required.")
        self.assertEqual(fit.assess(person, "Senior Data Analyst", "CPA required.",
                                    questions=questions), {
            **baseline, "constraints": "check",
            "constraint_reason": "Check work authorization, work location, required credentials.",
        })

    def test_full_form_checks_the_last_label_without_combining_neighbors(self):
        padding = {"label": "x" * 1000, "type": "text", "required": True}
        questions = forms.from_greenhouse({"questions": [padding] * 197 + [
            {**padding, "label": "Right to"}, {**padding, "label": "work"},
            {**padding, "label": "You must reside in Riverton."},
        ]})
        row = fit.assess(None, "", "", questions=questions)
        self.assertEqual((row["constraints"], row["constraint_reason"]),
                         ("check", "Check work location."))

    def test_specific_checks_even_without_a_resume(self):
        for text, reason in [
            ("Applicants must be authorized to work in Canada.", "work"),
            ("No visa sponsorship available.", "work"),
            ("We are unable to sponsor visas.", "work"),
            ("Must have the right to work in the UK.", "work"),
            ("US citizens only.", "work"),
            ("Applicants must be US citizens.", "work"),
            ("Candidates must reside in Ontario.", "location"),
            ("Remote within Canada.", "location"),
            ("In-person attendance required.", "location"),
            ("Must be based in Boston.", "location"),
            ("On-site only.", "location"),
            ("A valid driver's license is required.", "credential"),
            ("Must hold an active CPA.", "credential"),
            ("Bachelor's degree required.", "credential"),
            ("Security clearance required.", "credential"),
            ("Salary capped at $70,000.", "pay"),
        ]:
            with self.subTest(text=text):
                result = fit.assess(None, "Analyst", text)
                self.assertEqual(result["constraints"], "check")
                self.assertIn(reason, result["constraint_reason"].lower())

    def test_no_assumptions_from_contacts_employers_or_skills(self):
        person = fit.profile("Toronto, Canada\nCPA\nData Analyst at Canadian Company")
        result = fit.assess(person, "Data Analyst", "CPA required. No sponsorship.",
                            matches=("CPA",), location="Remote / Canada / UTC-5")
        self.assertEqual(result["constraints"], "check")
        for check in ("location", "credential", "work"):
            self.assertIn(check, result["constraint_reason"].lower())
        self.assertNotIn("Canada", str(result))
        self.assertEqual(fit.assess(person, "", "", location="Toronto, ON")["constraints"], "check")

    def test_minimum_pay_needs_comparable_terms(self):
        for minimum in ("Minimum annual salary $90,000.", "Minimum salary $90,000 annually."):
            person = fit.profile(minimum + " Data Analyst")
            for text in ("", "Pay $65 per hour.", "Competitive pay."):
                with self.subTest(text=text, minimum=minimum):
                    row = fit.assess(person, "Analyst", text)
                    self.assertEqual(row["constraints"], "check")
                    self.assertIn("pay", row["constraint_reason"].lower())
                    self.assertNotIn("90", str(row))

    def test_conflict_needs_two_explicit_incompatible_requirements(self):
        for preference in ("Remote only", "Seeking remote-only roles.", "I can only work remotely."):
            person = fit.profile("Data Analyst\n" + preference)
            for location, text in [("Onsite only", ""), ("Toronto", "Must work on-site."),
                                   ("", "This position is fully on site. No sponsorship.")]:
                with self.subTest(preference=preference, location=location, text=text):
                    row = fit.assess(person, "Analyst", text, location=location)
                    self.assertEqual(row["constraints"], "conflict")
                    self.assertIn("remote", row["constraint_reason"].lower())
                    self.assertFalse(row["closed"])
            self.assertEqual(fit.assess(person, "", "", location="Remote / Worldwide")["constraints"],
                             "clear")
            for text in ("Hybrid", "On-site or remote", "Not onsite only.", "Onsite preferred.", "",
                         "No on-site required.", "Onsite only if you prefer.", "It isn't onsite only.",
                         "This is not an onsite-only role.", "We do not require onsite only.",
                         "This was an onsite-only role."):
                with self.subTest(text=text):
                    self.assertNotEqual(fit.assess(person, "", text)["constraints"], "conflict")
        for text in ("Remote preferred", "Led a remote-only team.", "Not remote only.", "Toronto"):
            with self.subTest(text=text):
                result = fit.assess(fit.profile(text), "", "On-site only.")
                self.assertEqual(result["constraints"], "check")

    def test_optional_terms_do_not_create_requirements(self):
        for text in ("CPA preferred. No degree required.", "Certification is not required.",
                     "Visa sponsorship available.", "Competitive salary and benefits.",
                     "Work authorization is not required.", "On-site gym and free meals.",
                     "Work with a remote team.", "Equal opportunity regardless of citizenship."):
            with self.subTest(text=text):
                result = fit.assess(None, "", text, location="Remote")
                self.assertEqual((result["constraints"], result["constraint_reason"]), ("clear", ""))

    def test_only_explicit_closure(self):
        for text in ("Applications are closed.", "This job has expired.", "Role has been filled.",
                     "No longer accepting applications.", "Application deadline has passed.",
                     "This posting is no longer available.", "Position filled."):
            with self.subTest(text=text):
                self.assertIs(fit.assess(None, "Analyst", text)["closed"], True)
        for title in ("Analyst (Closed)", "[Expired] Analyst", "Closed - Analyst"):
            with self.subTest(title=title):
                self.assertIs(fit.assess(None, title, "")["closed"], True)
        for text in ("", "Open until filled.", "Manage closed accounts and expired contracts.",
                     "Applications are not closed.", "The office is closed on weekends.",
                     "No longer accepting applications by email. Use the online form.",
                     "If a position is filled, we will remove it.",
                     "Payroll application closed accounts.", "The previous position closed in March.",
                     "Posted in 2020.", "Apply before the position is filled."):
            with self.subTest(text=text):
                self.assertIs(fit.assess(None, "Analyst", text)["closed"], False)

    def test_text_limit_does_not_create_a_status_by_cutting_a_word(self):
        text = " " * (100000 - len("Job closed")) + "Job closedown procedures."
        self.assertIs(fit.assess(None, "Analyst", text)["closed"], False)
