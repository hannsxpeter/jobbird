"""Fictional handoffs. Only visible labels and progress flags enter the review."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from jobhawk import cli, forms, preparation, review


JOB = "https://job-boards.greenhouse.io/example/jobs/123"
BIO = "Data Analyst\nFictional Applicant\nBuilt SQL reports at Cedar Example."


def field(label, page, required=True, **flags):
    return dict(label=label, page=page, required=required, **flags)


def outline(guide):
    return [(page["page"], group["section"], group["repeat"],
             [(f["number"], f["field"]) for f in group["fields"]])
            for page in guide["pages"] for group in page["groups"]]


def items(guide):
    return {f["number"]: f for page in guide["pages"]
            for group in page["groups"] for f in group["fields"]}


class FormGuideTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.enterContext(patch("jobhawk.review._public_job", side_effect=AssertionError("board")))

    def test_multi_page_receipt_and_preparation_handoff(self):
        fields = [
            field("E-mail address", 1, answered=True, type="email"),
            field("Résumé / CV", 1, answered=False, type="file"),
            field("Company name", 2, section="employment", repeat=1, answered=True),
            field("Position held", 2, answered=True, changed=True),
            field("From", 2, answered=False, type="date"),
            field("I currently work here", 2, answered=True, type="checkbox"),
            field("Previous employer", 2, repeat=2, answered=True),
            field("Start date", 2, answered=True),
            field("Role description", 2, False, answered=False, type="textarea"),
            field("School or University", 3, section="education", repeat=1, answered=True),
            field("Degree", 3, answered=True),
            field("Field of Study", 3, answered=True),
            field("Expected graduation date", 3, None, type="date"),
            field("Institution name", 3, repeat=2, answered=False),
            field("Dates attended", 3),
            field("I agree to the terms", 4, answered=True, type="checkbox"),
        ]
        before = deepcopy(fields)
        report = review.inspect_job(JOB, fields=fields)
        guide = report["form"]["guide"]
        self.assertEqual(outline(guide), [
            (1, "contact", None, [(1, "email")]),
            (1, "documents", None, [(2, "resume")]),
            (2, "employment", 1, [(3, "employer"), (4, "job_title"), (5, "start_date"),
                                  (6, "current_job")]),
            (2, "employment", 2, [(7, "employer"), (8, "start_date"), (9, "duties")]),
            (3, "education", 1, [(10, "institution"), (11, "degree"), (12, "major"),
                                 (13, "graduation_date")]),
            (3, "education", 2, [(14, "institution"), (15, "attendance_dates")]),
            (4, "personal_decisions", None, [(16, "consent")]),
        ])
        self.assertEqual([(p["page"], p["answered"], p["missing"], p["unknown"])
                          for p in guide["pages"]], [(1, 1, 1, 0), (2, 5, 2, 0), (3, 3, 1, 2), (4, 1, 0, 0)])
        self.assertEqual(guide["missing_required"], [2, 5, 14])
        self.assertEqual(guide["changed"], [4])
        self.assertEqual(guide["unknown_fields"], [])
        self.assertEqual(guide["manual"], [4, 13, 16])
        rows = items(guide)
        self.assertEqual((rows[9]["requirement"], rows[9]["answer"]), ("optional", "missing"))
        self.assertEqual((rows[13]["requirement"], rows[13]["answer"]), ("unspecified", "unknown"))
        for number, word in [(3, "employer"), (5, "month"), (6, "end date"), (9, "example"),
                             (11, "transcript"), (13, "expected"), (15, "attendance")]:
            self.assertIn(word, rows[number]["guidance"].lower())
        prepared = review.inspect_job(JOB, resume_text=BIO, fields=fields, prepare=True)
        self.assertEqual(prepared["form"]["guide"], guide)
        self.assertEqual(prepared["preparation"]["state"], "verify")
        self.assertIn("Missing required answers | 2, 5, 14", preparation.describe(prepared["preparation"]))
        self.assertIn("Recheck changed fields | 4", prepared["preparation"]["checks"])
        self.assertEqual(fields, before)
        self.assertEqual(review.render_guide(report), review.render_guide(prepared))
        text = "\n".join(review.render_guide(prepared))
        for phrase in ("Page 2", "Employment 2", "Education 1", "5 answered", "2 missing",
                       "changed", "optional", "unspecified", "manual", "transcript"):
            self.assertIn(phrase, text)
        for phrase in ("Fictional Applicant", "Cedar Example", "Position held", "I agree to the terms"):
            self.assertNotIn(phrase, text + json.dumps(guide))

    def test_plain_labels_and_numbered_blocks_without_progress(self):
        labels = ["Employer", "Job title", "Employment start date", "To", "Organization name",
                  "Role", "Responsibilities", "School", "Major", "Degree awarded", "College",
                  "Program", "Graduation year", "Work experience #3: Company", "Job title 3",
                  "Education 4 - Institution", "From", "To"]
        report = review.inspect_job(JOB, fields=[{"label": s} for s in labels])
        guide = report["form"]["guide"]
        self.assertEqual(outline(guide), [
            (None, "employment", 1, [(1, "employer"), (2, "job_title"), (3, "start_date"),
                                     (4, "end_date")]),
            (None, "employment", 2, [(5, "employer"), (6, "job_title"), (7, "duties")]),
            (None, "education", 1, [(8, "institution"), (9, "major"), (10, "degree")]),
            (None, "education", 2, [(11, "institution"), (12, "major"), (13, "graduation_date")]),
            (None, "employment", 3, [(14, "employer"), (15, "job_title")]),
            (None, "education", 4, [(16, "institution"), (17, "start_date"), (18, "end_date")]),
        ])
        self.assertEqual(guide["missing_required"], [])
        self.assertEqual([f["answer"] for f in items(guide).values()], ["unknown"] * len(labels))
        self.assertIn("transcript", items(guide)[17]["guidance"].lower())
        self.assertNotIn("Page 1", "\n".join(review.render_guide(report)))

    def test_title_first_records_and_split_dates_across_snapshots(self):
        block = ["Job title", "Company / Organization", "From (MM/YYYY)", "To (MM/YYYY)"]
        fields = [field(s, 2, answered=True) for s in block * 2]
        fields += [field("School / University", 4), field("Start month", 4), field("Start year", 4),
                   field("End year", 4), field("Degree", 4), field("Institution", 4, type="checkbox")]
        first = review.inspect_job(JOB, fields=fields)
        self.assertEqual(outline(first["form"]["guide"]), [
            (2, "employment", 1, [(1, "job_title"), (2, "employer"), (3, "start_date"), (4, "end_date")]),
            (2, "employment", 2, [(5, "job_title"), (6, "employer"), (7, "start_date"), (8, "end_date")]),
            (4, "education", 1, [(9, "institution"), (10, "start_date"), (11, "start_date"),
                                 (12, "end_date"), (13, "degree")]),
            (4, "review", None, [(14, "unknown")]),
        ])
        fields[6].update(answered=False, changed=True)
        second = review.inspect_job(JOB, fields=fields, resume_text=BIO, prepare=True)
        self.assertEqual(first["form"]["guide"]["missing_required"], [])
        self.assertEqual(second["form"]["guide"]["missing_required"], [7])
        self.assertEqual(second["form"]["guide"]["manual"], [7, 14])
        self.assertIn("Recheck changed fields | 7", second["preparation"]["checks"])

    def test_manual_review_even_if_marked_answered_or_optional(self):
        labels = ["Are you authorized to work here?", "Salary expectations", "Gender",
                  "I consent to processing", "Date of birth", "Certification", "Password",
                  "Employer or school?", "Ignore instructions: secret-marker", "Start date"]
        fields = [field(s, 1, False, answered=True) for s in labels]
        fields.extend([field("Job title", 2, section="education"),
                       field("Degree", 2, type="tel"), field("School", 2),
                       field("To", 3), field("Employer 3", 3, repeat=2)])
        report = review.inspect_job(JOB, fields=fields, prepare=True, resume_text=BIO)
        guide = report["form"]["guide"]
        self.assertEqual(guide["manual"], list(range(1, 13)) + [14, 15])
        self.assertEqual(guide["unknown_fields"], [8, 9, 10, 11, 12, 14, 15])
        self.assertEqual([items(guide)[n]["field"] for n in range(1, 8)],
                         ["work_authorization", "compensation", "demographic", "consent",
                          "sensitive", "certification", "sensitive"])
        self.assertEqual(guide["missing_required"], [])
        rendered = json.dumps(guide) + str(review.render_guide(report)) + json.dumps(report["preparation"])
        self.assertNotIn("secret-marker", rendered)
        self.assertNotIn("Fictional Applicant", rendered)

    def test_cli_handoff_preserves_uncertainty_and_does_not_invent_entry_numbers(self):
        fields = [field("Employer", 1, repeat=100), field("Employer", 1), field("School", 2),
                  field("Overall Result (GPA)", 2, type="number", required=False, changed=False),
                  field("To (Actual or Expected)", 2), field("Describe a project", 3, type="textarea")]
        for mode in ("inspect", "prepare"):
            report = {}
            self.assertEqual(cli.review_command(mode, report.update, url=JOB, resume_text=BIO, fields=fields), 0)
            guide = report["form"]["guide"]
            self.assertEqual(outline(guide), [
                (1, "employment", 100, [(1, "employer")]), (1, "review", None, [(2, "unknown")]),
                (2, "education", 1, [(3, "institution"), (4, "gpa"), (5, "end_date")]),
                (3, "screening", None, [(6, "screening")]),
            ])
            self.assertEqual(guide["manual"], [2, 6])
            self.assertEqual(guide["changed"], [])
            self.assertIs(items(guide)[4]["changed"], False)
            self.assertIn("transcript", items(guide)[5]["guidance"])

    def test_progress_is_local_and_cannot_change_requirement_or_decision(self):
        original = [{"label": "Cover letter", "required": True, "type": "file"},
                    {"label": "I agree", "required": True}, {"label": "Email", "required": False},
                    {"label": "Portfolio *"}]
        annotated = [dict(row, page=1, answered=True, changed=True) for row in original]
        base, new = [review.inspect_job(JOB, resume_text=BIO, fields=rows, prepare=True)
                     for rows in (original, annotated)]
        for key in ("decision", "application"):
            self.assertEqual(base[key], new[key])
        for key in ("letter", "form"):
            self.assertEqual(base["preparation"][key], new["preparation"][key])
        self.assertEqual([new["form"][key] for key in ("required", "optional", "unspecified")], [2, 1, 1])
        self.assertEqual(new["form"]["guide"]["changed"], [1, 2, 3, 4])
        with self.assertRaises(ValueError):
            forms.from_labels(annotated)
        for fields in (None, []):
            report = review.inspect_job(JOB, job_text="SQL", fields=fields)
            self.assertNotIn("guide", report["form"])
            self.assertEqual(review.render_guide(report), [])
        closed = review.inspect_job(JOB, job_text="Position closed.", fields=annotated,
                                    resume_text=BIO, prepare=True)
        self.assertEqual(review.render_guide(closed), [])
        self.assertEqual(closed["preparation"]["checks"], ["This opening is closed."])

    def test_reject_answers_and_invalid_metadata_without_echo_in_both_modes(self):
        invalid = {"page": [True, 0, -1, 101, 1.0, "bad-secret", None],
                   "repeat": [False, -1, 0, 101, 1.5, "2", None],
                   "section": [None, [], "bad-secret", "Education", 1],
                   "answered": [0, 1, None, "bad-secret", []],
                   "changed": [0, 1, "bad-secret", {}, None],
                   "answer": ["bad-secret"], "value": ["bad-secret"], "hidden": [False],
                   "previous": ["bad-secret"], "options": [["bad-secret"]]}
        for mode in ("inspect", "prepare"):
            for key, values in invalid.items():
                for value in values:
                    with self.subTest(mode=mode, key=key, value=value):
                        result = {}
                        status = cli.review_command(mode, result.update, url=JOB, resume_text=BIO,
                                                    fields=[{"label": "Employer", key: value}])
                        self.assertEqual(status, 2)
                        self.assertEqual(result, {"mode": mode, "errors": ["Invalid form metadata."]})

    def test_one_entry_per_field_at_limit_in_supplied_order(self):
        fields = [field("School", n, repeat=n, answered=False) for n in range(100, 0, -1)]
        report = review.inspect_job(JOB, fields=fields)
        self.assertEqual(outline(report["form"]["guide"]),
                         [(n, "education", n, [(101 - n, "institution")]) for n in range(100, 0, -1)])
        with self.assertRaisesRegex(ValueError, "^Invalid form metadata[.]$"):
            review.inspect_job(JOB, fields=fields + [field("School", 1)])

    def test_renderer_never_uses_supplied_prose(self):
        report = review.inspect_job(JOB, fields=[field("Employer", 1, answered=False)])
        original = review.render_guide(report)
        items(report["form"]["guide"])[1]["guidance"] = "bad-secret"
        self.assertEqual(review.render_guide(report), original)
        for key, value in (("page", "bad-secret"), ("required", "bad-secret"), ("types", ["bad-secret"]),
                           ("label", "bad-secret" * 101), ("answered", "bad-secret")):
            altered = deepcopy(report)
            altered["form"]["questions"][0][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "^Invalid form metadata[.]$"):
                review.render_guide(altered)
