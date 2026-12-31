import unittest

from jobhawk import forms, routes


def required(label, control="text"):
    return {"label": label, "type": control, "required": True}


def option(kind, minutes, preference="accepted"):
    return {"kind": kind, "minutes": minutes, "preference": preference}


class RouteTests(unittest.TestCase):
    def check(self, text, route, minutes, *, provider="unknown", **kwargs):
        result = routes.recommend(text, provider=provider, **kwargs)
        self.assertEqual(result, {
            "route": route, "minutes": minutes, "effort": routes.level(minutes),
            "approach": result["approach"], "effort_reason": result["effort_reason"],
        })
        for key in ("approach", "effort_reason"):
            self.assertTrue(result[key].strip())
            self.assertLess(len(result[key]), 240)
            self.assertNotIn("@", result[key])
            self.assertNotIn("private", result[key].lower())
        return result["effort_reason"].lower()

    def test_level_boundaries(self):
        for minutes, expected in [
            (None, "unknown"), (1, "very_low"), (5, "very_low"), (6, "low"), (10, "low"),
            (11, "medium"), (20, "medium"), (21, "high"), (44, "high"),
            (45, "very_high"), (100, "very_high"),
        ]:
            with self.subTest(minutes=minutes):
                self.assertEqual(routes.level(minutes), expected)

    def test_only_supported_boards_imply_a_form_and_none_imply_time(self):
        for provider in ("greenhouse", "lever", "ashby"):
            self.check("SQL and Python.", "form", None, provider=provider)
        for provider in ("linkedin", "himalayas", "unknown", "other"):
            self.check("SQL and Python.", "unknown", None, provider=provider)

    def test_email_must_be_an_application_channel(self):
        for text in [
            "Email private@example.test with questions about how to apply.",
            "For additional questions about the form email private@example.test.",
            "Email application questions to private@example.test.",
            "Email your resume to private@example.test if you have questions.",
            "For accommodations, email private@example.test with your application number.",
            "Contact the hiring manager at private@example.test.",
            "Do not email your resume to private@example.test.",
            "Applications by email are not accepted.",
            "No Easy Apply. Applications by email are closed.",
        ]:
            with self.subTest(text=text):
                self.check(text, "unknown", None)
        text = ("You must complete a 25-minute form. "
                "Email private@example.test for questions about the application.")
        self.check(text, "form", 25)
        self.check("Apply online. Do not apply by email.", "form", None)
        self.check("You must apply online, but email your resume if you have questions.",
                   "form", None)

    def test_email_route_distinguishes_a_ready_resume_from_writing(self):
        for text in [
            "To apply, email your résumé to private@example.test.",
            "Apply by email with your CV only.",
            "Send your resume to private@example.test to apply.",
            "We accept a resume by email as the full application.",
            "To apply, send your CV by email. No other steps are required.",
            "Apply by emailing your resume to private@example.test.",
            "Applications must be submitted by email with a resume only.",
        ]:
            with self.subTest(text=text):
                reason = self.check(text, "email", 5, provider="lever")
                self.assertIn("resume", reason)
        self.check("Apply by email.", "email", None)
        self.check("To apply, email private@example.test.", "email", None)
        self.check("To apply, send a brief email to private@example.test.", "email", 8)
        self.check("A short email is accepted as the full application.", "email", 8)
        self.check("Email your resume and cover letter to private@example.test.", "email", 25)
        self.check("Send your CV and a cover letter to private@example.test.", "email", 25)

    def test_explicit_route_priority_and_comparison(self):
        self.check("You must complete a 25-minute form. You may also email your resume.",
                   "form", 25)
        self.check("You must complete a 25-minute form and may also email your resume.",
                   "form", 25)
        self.check("The 25-minute application form is preferred. We also accept a resume by email.",
                   "form", 25)
        self.check("Apply online or email your resume.", "email", 5)
        self.check("You must apply online or email your resume.", "email", 5)
        self.check("Use the 25-minute application form or email your resume.", "email", 5)
        self.check("Use the application form with a cover letter or email your resume only.",
                   "email", 5)

    def test_route_requirements_with_other_options(self):
        for text, route, minutes in [
            ("We require all applicants to complete the 25-minute application form. "
             "You may also email your resume.", "form", 25),
            ("The 5-minute application form is preferred. "
             "Email applications must be submitted with a cover letter.", "form", 5),
            ("You must apply online or send your resume by email.", "email", 5),
        ]:
            with self.subTest(text=text):
                result = routes.recommend(text, provider="unknown")
                self.assertEqual((result["route"], result["minutes"]), (route, minutes))

    def test_required_methods_are_steps_of_one_application(self):
        for text in [
            "You must apply online and email your resume.",
            "You must complete a 25-minute application form. You must also email your resume.",
        ]:
            with self.subTest(text=text):
                reason = self.check(text, "unknown", None)
                self.assertIn("both", reason)
                self.assertIn("form", reason)
                self.assertIn("email", reason)
        self.check("You must apply online and email your resume. The application takes 30 minutes.",
                   "unknown", 30)

    def test_route_requirements_are_not_route_preferences(self):
        for text in [
            "Email applications require a cover letter.",
            "Email applications must include a cover letter.",
            "Applications by email require a cover letter.",
            "Apply by email with a required cover letter.",
            "If you apply by email, you must submit a cover letter.",
        ]:
            with self.subTest(text=text):
                self.check("The 5-minute application form is preferred. " + text, "form", 5)
                self.check(text, "email", 25)
        self.check("The application form requires 25 minutes. Email your resume.", "email", 5)
        self.check("The 25-minute application form is required. Email your resume.", "form", 25)

    def test_visible_form_competes_with_an_accepted_email_alternative(self):
        questions = forms.from_labels([required("Resume", "file")])
        self.check("You may also email your resume and a cover letter.",
                   "form", 5, questions=questions)
        self.check("You must email your resume and a cover letter.",
                   "email", 25, questions=questions)
        self.check("Apply by email only with a resume and cover letter.",
                   "email", 25, questions=questions)

    def test_easy_apply_alone_does_not_verify_a_short_form(self):
        self.check("Use LinkedIn Easy Apply.", "easy_apply", None, provider="linkedin")
        self.check("Easy Apply requires only a resume and contact details.", "easy_apply", 5)
        self.check("Apply online with your resume only.", "form", 5)
        self.check("Apply online with a resume and a cover letter.", "form", 25)
        self.check("Use Easy Apply.", "easy_apply", 5,
                   questions=forms.from_labels([required("Resume", "file")]))

    def test_guidance_and_reason_come_from_known_evidence(self):
        self.assertEqual(routes.recommend("Send your CV to private@example.test.", provider="other"), {
            "route": "email",
            "approach": "Follow the employer's email instructions for applications.",
            "effort": "very_low", "minutes": 5,
            "effort_reason": "Email application accepted. Allow 5 min for resume and contact details.",
        })
        self.assertEqual(routes.recommend("", provider="linkedin"), {
            "route": "unknown",
            "approach": "Check the employer's application instructions.",
            "effort": "unknown", "minutes": None,
            "effort_reason": "No accepted application route identified.",
        })

    def test_only_time_for_applying_counts_and_uncertain_cutoffs_stay_unknown(self):
        for text, minutes in [
            ("The application takes about 10 minutes.", 10),
            ("Apply in 6 minutes.", 6),
            ("It takes 15 minutes to apply.", 15),
            ("Complete our 20 minute application form.", 20),
            ("Application time: 8 to 12 minutes.", None),
            ("The application takes 5-15 minutes.", None),
            ("The application takes 8\u201312 minutes.", None),
            ("The application takes 15-20 minutes.", 20),
            ("The application takes 5 minutes. The application takes 30 minutes.", None),
            ("You will have a 5-minute phone interview after applying.", None),
            ("We review applications in 10 minutes.", None),
            ("The application does not take 5 minutes.", None),
            ("Work 8 hours per day. Build application software.", None),
        ]:
            with self.subTest(text=text):
                self.check(text, "form", minutes, provider="ashby")

    def test_required_work_and_its_duration(self):
        for text, minutes, evidence in [
            ("A tailored cover letter is required.", 25, "letter"),
            ("Please include a link to your existing portfolio.", 7, "portfolio"),
            ("You must create a new portfolio sample.", 50, "sample"),
            ("Applicants must complete an assessment.", 50, "assessment"),
            ("A 30-minute coding assessment is required.", 35, "assessment"),
            ("Complete a 1 hour assessment to apply.", 65, "assessment"),
            ("The required assessment takes 12 minutes.", 17, "assessment"),
            ("The required assessment will take approximately 25 minutes.", 30, "assessment"),
            ("Submit three written answers.", 29, "written"),
            ("Detailed work history is required.", 25, "history"),
        ]:
            with self.subTest(text=text):
                reason = self.check(text, "form", minutes, provider="greenhouse")
                self.assertIn(evidence, reason)

    def test_distinct_steps_and_repeated_evidence(self):
        self.check("Submit a cover letter and a portfolio link.", "form", 27, provider="lever")
        questions = forms.from_labels([required("Complete the assessment")])
        reason = self.check("A 30-minute assessment and a cover letter are required.",
                            "form", 55, questions=questions)
        self.assertIn("30", reason)
        self.assertIn("letter", reason)
        self.check("Complete a 5-minute form and a 30-minute assessment.", "form", 35)
        self.check("The application takes 35 minutes including a required 30-minute assessment.",
                   "form", 35, questions=questions)
        self.check("A 4-8 minute assessment is required.", "form", None, provider="ashby")

    def test_timed_form_excludes_required_preparation(self):
        reason = self.check("The application form takes 5 minutes. "
                            "Before applying, you must create a new portfolio sample.", "form", 50)
        self.assertIn("sample", reason)
        self.check("The application form takes 5 minutes. A tailored cover letter is required.",
                   "form", 25)

    def test_count_timed_assessments_per_question_not_per_mention(self):
        questions = forms.from_labels([
            required("Complete a 20-minute coding assessment"),
            required("Complete a 20-minute writing assessment"),
            required("Complete a 10-minute skills assessment"),
        ])
        self.check("A 20-minute coding assessment is required.", "form", 55, questions=questions)

    def test_optional_steps_and_role_duties_do_not_add_work(self):
        for text in [
            "Cover letter optional. No assessment required.",
            "A cover letter is not required. An assessment is voluntary.",
            "You may include a portfolio link. A writing sample is not necessary.",
            "Experience with risk assessment required. Review cover letters for our clients.",
            "You must prepare monthly portfolio reports.",
            "Managing a client portfolio is required.",
            "No need to complete a 45-minute assessment.",
            "No additional questions or hidden steps.",
            "For additional questions, email private@example.test.",
            "A portfolio link is encouraged. You may submit a cover letter.",
        ]:
            with self.subTest(text=text):
                self.check(text, "form", 5, questions=forms.from_labels([required("Resume")]))
        self.check("Email your resume and an optional cover letter.", "email", 5)
        self.check("Apply by email with only your resume (no letter required).", "email", 5)
        self.check("A letter is optional, but you must complete a 20-minute assessment.",
                   "form", 25, provider="lever")

    def test_questions_are_not_controls_and_text_can_repeat_steps(self):
        questions = forms.from_greenhouse({"questions": [
            {"label": label, "required": flag, "fields": [{"type": t} for t in types]}
            for label, flag, types in [
                ("Private email", True, ["input_email"]),
                ("Resume", True, ["input_file", "textarea"]),
                ("Cover letter", True, ["input_file", "textarea"]),
                ("Create a new writing sample", False, ["textarea"]),
            ]
        ]})
        self.assertIn("letter", self.check("Cover letter required.", "form", 25,
                                           questions=questions))
        self.check("The application takes 25 minutes.", "form", 25, questions=questions)

    def test_questions_infer_the_work_once_per_required_row(self):
        for fields, minutes in [
            ([required("Are you eligible to work here?", "radio")], 7),
            ([required("Previous employer"), required("Years of experience", "number"),
              required("Availability")], 11),
            ([required("Describe a project", "textarea"), required("Explain your role", "textarea"),
              required("Why this company?", "textarea")], 29),
            ([required("Portfolio URL", "url")], 7),
            ([required("Prepare a new writing sample", "file")], 50),
            ([required("Complete a 60-minute assessment")], 65),
        ]:
            with self.subTest(fields=fields):
                self.check("", "form", minutes, questions=forms.from_labels(fields))

    def test_hidden_or_unspecified_steps_override_a_short_estimate(self):
        self.check("The application form takes 5 minutes. "
                   "Additional required application questions appear after login.", "form", None)
        self.check("The application takes 5 minutes.", "form", None, questions=forms.from_labels(
            [required("Resume"), {"label": "Private question"}]))
        for text in [
            "Additional required questions appear after login.",
            "Additional questions appear after login.",
            "The remaining required steps are hidden.",
            "More fields will be shown after you sign in.",
        ]:
            self.check(text, "form", None, questions=forms.from_labels([required("Resume")]))
        self.check("", "form", None, provider="greenhouse", questions=[])
        self.check("", "form", None, questions=forms.from_labels(
            [required("Resume"), required("Additional steps are hidden")]))

    def test_options_replace_text_and_use_priority_then_known_time(self):
        text = "Email your resume. The application takes 2 minutes. Cover letter required."
        for options, route, minutes in [
            ([option("email", 5, "preferred"), option("form", 30, "required")], "form", 30),
            ([option("email", 5), option("form", None, "preferred")], "form", None),
            ([option("form", None), option("easy_apply", 9), option("email", 7)], "email", 7),
            ([option("form", None), option("easy_apply", 45)], "easy_apply", 45),
            ([option("email", None)], "email", None),
            ([], "unknown", None),
        ]:
            with self.subTest(options=options):
                self.check(text, route, minutes, options=options, provider="lever")

    def test_bound_description_before_parsing_and_do_not_trust_a_cut_prefix(self):
        lead = "Apply online in 5 minutes. "
        full = lead.ljust(100000)
        self.check(full, "form", 5)
        self.check(full + "Additional steps are hidden.", "unknown", None)
        self.check(full + "Private", "form", 15, options=[option("form", 15)])
