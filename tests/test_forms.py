import unittest

from jobbird import forms


def item(label, kind, required=None, *types):
    return {"label": label, "kind": kind, "required": required, "types": list(types)}


def question(label, *types, **extra):
    return {"label": label, "fields": [{"type": t} for t in types], **extra}


class LabelTests(unittest.TestCase):
    def test_labels_are_clean_and_missing_metadata_stays_unknown(self):
        fields = [
            {"label": "  First\nname\u202e ", "required": True, "type": "text"},
            {"label": "\x1b[31mRésumé / CV\x1b[0m", "type": "file", "required": None},
            {"label": "Cover letter", "required": False},
            {"label": "Additional information *"},
        ]
        self.assertEqual(forms.from_labels(fields), [
            item("First name", "contact", True, "text"),
            item("Résumé / CV", "resume", None, "file"),
            item("Cover letter", "cover_letter", False),
            item("Additional information *", "other"),
        ])

    def test_allowed_types_and_count_boundary(self):
        types = "text textarea file select radio checkbox email tel url number date".split()
        fields = [{"label": "Portfolio", "type": t} for t in types]
        fields += [{"label": "Portfolio"}] * (100 - len(types))
        expected = [item("Portfolio", "portfolio", None, t) for t in types]
        self.assertEqual(forms.from_labels(fields),
                         expected + [item("Portfolio", "portfolio")] * (100 - len(types)))
        with self.assertRaises(ValueError):
            forms.from_labels(fields + [{"label": "Portfolio"}])

    def test_question_topics(self):
        for label, kind in [
            ("Do you need a visa?", "work_authorization"),
            ("Will you require sponsorship in the future?", "work_authorization"),
            ("Legally authorised to work here?", "work_authorization"),
            ("Do you have authorization to work in your country?", "work_authorization"),
            ("Are you willing to relocate?", "screening"),
            ("Relocation assistance", "screening"),
            ("Why are you interested in this position?", "screening"),
            ("Personal essay", "screening"),
            ("Tell us about a project you led", "screening"),
            ("Name of your current employer", "screening"),
            ("Salary expectations", "compensation"),
            ("Expected hourly rate", "compensation"),
            ("Link to your GitHub profile", "portfolio"),
            ("Personal website", "portfolio"),
            ("Upload a writing sample", "portfolio"),
            ("Curriculum vitae", "resume"),
            ("Upload supporting documents", "document"),
            ("Veteran status", "demographic"),
            ("Voluntary self-identification of disability", "demographic"),
            ("I agree to the privacy policy", "consent"),
            ("Consent to process demographic data", "consent"),
            ("Email address", "contact"),
            ("When can you resume work?", "screening"),
        ]:
            with self.subTest(label=label):
                self.assertEqual(forms.from_labels([{"label": label}]), [item(label, kind)])

    def test_strict_schema_no_answers_markup_or_hidden_controls(self):
        bad = [None, {}, "private", [None], [{}], [{"type": "text"}]]
        for key, values in {
            "label": [False, 5, {}, None, " \n\x00", "a" * 4097, '<input value="private">'],
            "required": [0, 1, "true", [], {}],
            "type": [None, 1, [], {}, "hidden", "input_hidden", "input_text", "Text", "text "],
            "value": ["private"], "prefilled": [None], "name": ["private"], "hidden": [False],
        }.items():
            bad.extend([{"label": "Email", key: value}] for value in values)
        for fields in bad:
            with self.subTest(fields=fields), self.assertRaises(ValueError) as raised:
                forms.from_labels(fields)
            self.assertNotIn("private", str(raised.exception))


class GreenhouseTests(unittest.TestCase):
    def test_alternatives_stay_together_without_values_names_or_hidden_data(self):
        data = {
            "questions": [
                {"label": "Attach your document", "required": True, "description": "private",
                 "fields": [{"type": "input_file", "name": "resume", "value": "private"},
                            {"type": "textarea", "name": "resume_text", "default": "private"}]},
                question("Cover Letter", "input_file", "textarea", required=False),
                {"label": "Why us?", "fields": [
                    {"type": "input_hidden", "name": "resume", "value": "private"},
                    {"type": "textarea", "name": "question_123", "values": ["private"]}]},
                question("private", "hidden", "input_hidden", required=True),
                question("private", "input_text", hidden=True),
            ],
            "location_questions": [
                question("private", "input_hidden"),
                question("Location (City)", "input_text"),
            ],
            "demographic_questions": None,
        }
        self.assertEqual(forms.from_greenhouse(data), [
            item("Attach your document", "resume", True, "file", "textarea"),
            item("Cover Letter", "cover_letter", False, "file", "textarea"),
            item("Why us?", "screening", None, "textarea"),
            item("Location (City)", "contact", None, "text"),
        ])

    def test_public_question_sections(self):
        data = {
            "questions": [
                question("Visa sponsorship", "multi_value_single_select", required=True),
                question("Skills", "multi_value_multi_select", required=None),
            ],
            "compliance": [
                {"type": "eeoc", "description": "private", "questions": [
                    question("Self identification", "multi_value_single_select", required=False),
                    question("private", "input_hidden")]},
                question("Privacy consent", "input_checkbox"),
            ],
            "demographic_questions": {"questions": [
                {"label": "Which groups?", "type": "multi_value_multi_select",
                 "answer_options": [{"label": "private", "value": "private"}]},
                {"label": "private", "type": "input_hidden"},
            ]},
            "data_compliance": [{"type": "gdpr", "requires_consent": True,
                                 "requires_processing_consent": True,
                                 "requires_retention_consent": False,
                                 "demographic_data_consent_applies": True}],
        }
        self.assertEqual(forms.from_greenhouse(data), [
            item("Visa sponsorship", "work_authorization", True, "select"),
            item("Skills", "screening", None, "select"),
            item("Self identification", "demographic", False, "select"),
            item("Privacy consent", "consent", None, "checkbox"),
            item("Which groups?", "demographic", None, "select"),
            item("Data processing consent", "consent", True),
            item("Demographic data consent", "consent"),
        ])

    def test_hidden_groups_and_controls_contribute_nothing(self):
        data = {
            "questions": [{"label": "First &amp; last name\n", "fields": [
                {"type": "input_file", "name": "resume", "hidden": True},
                {"type": "input_text", "name": "first_name"},
            ]}],
            "compliance": [{"hidden": True, "questions": [question("private", "input_text")]}],
            "demographic_questions": {"hidden": True, "questions": [question("private", "select")]},
            "data_compliance": [{"hidden": True, "requires_consent": True}],
        }
        self.assertEqual(forms.from_greenhouse(data), [item("First & last name", "contact", None, "text")])

    def test_only_explicit_consent_flags_create_items(self):
        data = {"questions": [question("Email", "input_text")]}
        for flags, extra in [
            ({"requires_consent": False}, []),
            ({"requires_consent": True}, [item("Data consent", "consent", True)]),
            ({"requires_retention_consent": True}, [item("Data retention consent", "consent", True)]),
        ]:
            with self.subTest(flags=flags):
                data["data_compliance"] = [flags]
                self.assertEqual(forms.from_greenhouse(data), [item("Email", "contact", None, "text")] + extra)

    def test_missing_invalid_or_invisible_metadata_is_not_an_empty_form(self):
        valid = question("Email", "input_text")
        bad = [None, [], {}, {"questions": None}, {"questions": {}}, {"questions": []},
               {"questions": [question("private", "input_hidden")]}]
        for row in [None, {}, {"label": "private"}, question("", "input_text"),
                    question("a" * 4097, "input_text"), question("private"),
                    question("private", "input_text", required=1),
                    question("private", "unknown"), question("private", []),
                    {"label": "private", "fields": [None]}]:
            bad.append({"questions": [valid, row]})
        for key, value in [
            ("location_questions", "private"), ("compliance", [{}]),
            ("compliance", [{"questions": {}}]), ("demographic_questions", []),
            ("demographic_questions", {"questions": [None]}), ("data_compliance", [None]),
            ("data_compliance", [{"requires_consent": "false"}]),
        ]:
            bad.append({"questions": [valid], key: value})
        for data in bad:
            with self.subTest(data=data), self.assertRaises(ValueError) as raised:
                forms.from_greenhouse(data)
            self.assertNotIn("private", str(raised.exception))

    def test_counts_are_bounded_across_sections_and_hidden_fields(self):
        row = question("First name", "input_text")
        hidden = question("private", "input_hidden")
        for data in [
            {"questions": [row] * 201},
            {"questions": [row], "location_questions": [hidden] * 200},
            {"questions": [row], "compliance": [{"questions": [hidden] * 100}] * 2},
            {"questions": [row, question("private", *(["input_hidden"] * 101))]},
        ]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                forms.from_greenhouse(data)
