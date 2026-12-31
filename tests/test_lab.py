"""Fictional inputs only. A rehearsal never opens a site or records an attempt."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import ledger, linkedin_lab as lab


BASE = "https://www.linkedin.com"
JOB = BASE + "/jobs/view/42/"
PROFILE = BASE + "/in/fictional-jo/"
APPLY = {
    "url": JOB, "company": "Mock_Lantern",
    "fields": [
        {"label": "Resume", "type": "file", "required": True},
        {"label": "Private label"},
        {"label": "Portfolio", "type": "url", "required": False},
        {"label": "Salary expectations", "type": "number", "required": False},
    ],
}
MESSAGE = {
    "url": PROFILE, "name": "Jo", "role": "Fleet Planner",
    "team_fact": "Your team is testing night pickups at two depots.",
    "evidence": "I built a report that flags pickups outside the planned window.",
    "question": "How do dispatchers handle exceptions overnight?",
}


class LinkedInLabTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.getaddrinfo", "socket.socket.connect", "webbrowser.open", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))

    def assert_report(self, report, action, status, url):
        self.assertEqual(report["mode"], "linkedin-lab")
        self.assertEqual(report["action"], action)
        self.assertEqual(report["status"], status)
        self.assertEqual(report["url"], url)
        self.assertIs(report["sent"], False)
        self.assertIs(report["submitted"], False)
        self.assertEqual(report["warning"], lab.WARNING)
        self.assertTrue(report["next_step"])
        if status == "blocked":
            self.assertTrue(report["errors"])
        else:
            self.assertEqual(report["errors"], [])
        self.assertEqual(json.loads(json.dumps(report)), report)
        output = lab.render(report)
        self.assertTrue(output.startswith(lab.WARNING))
        for value in (status, url, report["next_step"], *report["errors"]):
            self.assertIn(value, output)
        self.assertNotIn("private", json.dumps(report).lower())
        self.assertNotIn("private", output.lower())
        return output

    def test_warning_and_demos_are_offline_and_repeatable(self):
        for phrase in ("experimental", "education only", "unauthorized automated activity",
                       "automated messaging", "account restriction", "repeated restrictions",
                       "permanent", "responsible", "no warranty", "liability", "law permits",
                       "sends nothing", "submits nothing", BASE + "/help/linkedin/answer/a1341387"):
            self.assertIn(phrase, lab.WARNING.lower())
        originals = deepcopy(lab.DEMO)
        self.assertEqual(lab.DEMO.keys(), {"apply", "message"})
        with (patch.object(ledger, "check", side_effect=AssertionError("Unexpected ledger access")),
              patch("builtins.open", side_effect=AssertionError("Unexpected file")),
              patch("pathlib.Path.open", side_effect=AssertionError("Unexpected path")),
              patch("sqlite3.connect", side_effect=AssertionError("Unexpected database"))):
            for action, data in lab.DEMO.items():
                result = lab.rehearse(action, data)
                self.assertEqual(result, lab.rehearse(action, data))
                self.assert_report(result, action, "needs_review" if action == "apply" else "draft",
                                   result["url"])
        self.assertEqual(lab.DEMO, originals)

    def test_steps_are_ordered_and_hold_required_unknown_and_sensitive_fields(self):
        data = dict(APPLY, url="https://linkedin.com/jobs/search/?currentJobId=42&trk=private#private")
        report = lab.rehearse("apply", data)
        output = self.assert_report(report, "apply", "needs_review", JOB)
        self.assertEqual((report["company"], report["job_id"]), ("mocklantern", "42"))
        self.assertEqual(report["held"], [1, 2, 4])
        self.assertEqual(report["steps"], [
            {"index": 1, "kind": "resume", "type": "file", "required": True, "reviewed": False, "held": True},
            {"index": 2, "kind": "other", "type": None, "required": None, "reviewed": False, "held": True},
            {"index": 3, "kind": "portfolio", "type": "url", "required": False, "reviewed": False, "held": False},
            {"index": 4, "kind": "compensation", "type": "number", "required": False,
             "reviewed": False, "held": True},
        ])
        for text in ("Easy Apply", "file", "required", "unknown", "optional", "compensation", "held", "sensitive",
                     "eligibility", "evidence", *report["warnings"]):
            self.assertIn(text, output)
        self.assertIn("not checked", output)

    def test_review_is_personal_per_index_and_is_only_a_simulation(self):
        fields = [{"label": label, "required": False} for label in (
            "Consent", "Consent", "Work authorization", "Veteran status", "Pay", "Portfolio")]
        report = lab.rehearse("apply", dict(APPLY, fields=fields, reviewed=[5, 1]))
        self.assertEqual(report["held"], [2, 3, 4])
        self.assertEqual([step["reviewed"] for step in report["steps"]], [True, False, False, False, True, False])
        result = lab.rehearse("apply", dict(APPLY, fields=fields, reviewed=[3, 1, 2, 4, 5]))
        self.assert_report(result, "apply", "rehearsed", JOB)
        self.assertEqual(result["held"], [])
        self.assertIn("yourself", result["next_step"])

    def test_ledger_has_final_say_and_rehearsal_leaves_no_files_or_changes(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "private"
        complete = dict(APPLY, reviewed=[1, 2, 4])
        report = lab.rehearse("apply", complete, folder=folder)
        self.assert_report(report, "apply", "rehearsed", JOB)
        self.assertFalse(folder.exists())
        with patch("time.time", return_value=1893456000) as clock:
            ledger.reserve(folder, JOB, company="Mock-Lantern", mode="manual")
            self.enterContext(patch.object(ledger, "reserve", side_effect=AssertionError))
            self.enterContext(patch.object(ledger, "confirm", side_effect=AssertionError))
            before = {path.name: path.read_bytes() for path in folder.iterdir()}
            for data, url, error in (
                (dict(complete, url=BASE + "/jobs/view/private-0042?trk=private", company="Other"),
                 JOB, "already recorded"),
                (dict(APPLY, url=BASE + "/jobs/view/43/"), BASE + "/jobs/view/43/", "cooldown"),
            ):
                report = lab.rehearse("apply", data, folder=folder)
                self.assert_report(report, "apply", "blocked", url)
                self.assertIn(error, report["errors"][0])
                self.assertIn("Stop", report["next_step"])
            clock.return_value += 7 * 86400
            other = BASE + "/jobs/view/43/"
            result = lab.rehearse("apply", dict(complete, url=other), folder=folder)
            self.assert_report(result, "apply", "rehearsed", other)
            self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, before)

    def test_legacy_markers_block_both_padded_and_normalized_job_urls(self):
        padded = BASE + "/jobs/view/0042/"
        for url in (JOB, padded):
            with self.subTest(url=url), tempfile.TemporaryDirectory() as folder:
                marker = sha256(url.encode()).hexdigest() + ".attempt"
                (Path(folder) / marker).write_bytes(b"private")
                result = lab.rehearse("apply", dict(APPLY, url=padded), folder=folder)
                self.assert_report(result, "apply", "blocked", JOB)
                self.assertIn("already recorded", result["errors"][0])
                self.assertEqual({p.name: p.read_bytes() for p in Path(folder).iterdir()}, {marker: b"private"})

    def test_bad_journal_blocks_without_disclosing_paths_or_claiming_success(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "private"
        folder.mkdir()
        (folder / "ledger.sqlite3").write_bytes(b"private")
        report = lab.rehearse("apply", dict(APPLY, reviewed=[1, 2, 4]), folder=folder)
        self.assert_report(report, "apply", "blocked", JOB)
        self.assertIn("journal", report["errors"][0])
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, {"ledger.sqlite3": b"private"})
        with patch.object(ledger, "check", side_effect=OSError("private")):
            self.assert_report(lab.rehearse("apply", APPLY, folder=folder), "apply", "blocked", JOB)

    def test_invalid_folder_does_not_fall_back_to_an_unchecked_rehearsal(self):
        for folder in ("", False, [], "private\n", "a" * 4097):
            with patch.object(ledger, "check", side_effect=AssertionError("Invalid folder")):
                with self.assertRaises(ValueError) as exc:
                    lab.rehearse("apply", APPLY, folder=folder)
                self.assertNotIn("private", str(exc.exception))

    def test_message_preserves_only_supplied_claims_and_correct_manual_destination(self):
        activity = BASE + "/feed/update/urn:li:activity:456/"
        for source, clean, kind in (
            ("https://linkedin.com/in/fictional-jo?trk=private#private", PROFILE, "profile"),
            (BASE + "/posts/private_hiring-activity-456-abc?ref=private", activity, "post"),
            (activity + "?trk=private", activity, "post"),
            (BASE + "/posts/fictional-hiring#private", BASE + "/posts/fictional-hiring", "post"),
        ):
            with self.subTest(kind=kind), patch.object(ledger, "check", side_effect=AssertionError):
                result = lab.rehearse("message", dict(MESSAGE, url=source), folder=Path("unused"))
                output = self.assert_report(result, "message", "draft", clean)
                draft = ("Hi Jo,\n\nI'm writing about the Fleet Planner role. "
                         "Your team is testing night pickups at two depots. "
                         "I built a report that flags pickups outside the planned window.\n\n"
                         "How do dispatchers handle exceptions overnight?")
                self.assertEqual(result["draft"], draft)
                self.assertEqual(result["characters"], len(draft))
                self.assertIn(draft, output)
                self.assertIn(f"{len(draft)} characters", output)
                self.assertIn(kind, result["next_step"])
                self.assertIn("manually", result["next_step"])
                self.assertIn("permission", result["next_step"])

    def test_unicode_name_and_first_person_evidence_keep_their_wording(self):
        data = dict(MESSAGE, name="Zoë-Li", role="Analytics Lead", team_fact="Your fleet grew by 3.5%",
                    evidence="My model forecasts fuel use by route")
        result = lab.rehearse("message", data)
        self.assertEqual(result["draft"], "Hi Zoë-Li,\n\nI'm writing about the Analytics Lead role. "
                         "Your fleet grew by 3.5%. My model forecasts fuel use by route.\n\n"
                         "How do dispatchers handle exceptions overnight?")
        self.assertEqual(result["characters"], len(result["draft"]))

    def invalid(self, action, data):
        with patch.object(ledger, "check", side_effect=AssertionError("Validated too late")):
            with self.assertRaises(ValueError) as exc:
                lab.rehearse(action, data, folder=Path("unused"))
        self.assertNotIn("private", str(exc.exception).lower())
        self.assertTrue(str(exc.exception).isprintable())

    def test_actions_and_input_shapes_are_closed(self):
        for action in (None, [], "send", "apply ", "private"):
            self.invalid(action, APPLY)
        for action, data in (("apply", APPLY), ("message", MESSAGE)):
            for bad in (None, [], "private", {}, dict(data, private=True), dict(data, answers={})):
                self.invalid(action, bad)
            for key in data:
                self.invalid(action, {k: v for k, v in data.items() if k != key})
                for value in (None, True, {}, " ", "private" * 500):
                    self.invalid(action, dict(data, **{key: value}))

    def test_only_exact_https_linkedin_hosts_and_matching_destinations(self):
        for action, data, path in (("apply", APPLY, "/jobs/view/42"), ("message", MESSAGE, "/in/example")):
            for prefix in ("http://linkedin.com", "//linkedin.com", "https://linkedin.com.private.test",
                           "https://private@linkedin.com", "https://linkedin.com@private.test",
                           "https://private.linkedin.com", "https://linkedin.com:443",
                           "https://www.linkedin.com.", "https://[private", "https://linKedin.com"):
                self.invalid(action, dict(data, url=prefix + path))
            for suffix in ("?x=%1b", "#%0a", "#%250d", "?x=%E2%80%AE", "?x=%ff", "?x=%xy", "/../private"):
                self.invalid(action, dict(data, url=BASE + path + suffix))
        for url in (PROFILE, BASE + "/posts/private", BASE + "/jobs/search?currentJobId=1&currentJobId=2",
                    "https://boards.greenhouse.io/private/jobs/42"):
            self.invalid("apply", dict(APPLY, url=url))
        for path in ("/jobs/view/42", "/messaging/thread/private", "/in/", "/in/a/b", "/in/-abc",
                     "/in/abc-", "/in/a.b", "/in/a_b", "/in/a%2Fb", "/in/%61bc", "/in/" + "a" * 101,
                     "/in/abc//", "/feed/update/urn:li:person:42", "/redir/redirect?url=private"):
            self.invalid("message", dict(MESSAGE, url=BASE + path))

    def test_no_answers_unbounded_fields_or_false_review_indices(self):
        for company in ("123", "_private", "a" * 101, "private@example.test"):
            self.invalid("apply", dict(APPLY, company=company))
        field = {"label": "Name"}
        for fields in ([], [None], [field] * 101, [dict(field, type="hidden")], [dict(field, required=1)],
                       [dict(field, answer="private")], [dict(field, value="private")], [{"label": "a" * 1001}]):
            self.invalid("apply", dict(APPLY, fields=fields))
        for reviewed in (None, True, {}, "1", [0], [-1], [5], [True], [1.0], [[]], ["1"], [1, 1], [1] * 101):
            self.invalid("apply", dict(APPLY, reviewed=reviewed))
        at_limit = dict(APPLY, fields=[field] * 100, reviewed=list(range(1, 101)))
        result = lab.rehearse("apply", at_limit)
        self.assertEqual([step["index"] for step in result["steps"]], at_limit["reviewed"])
        self.assertEqual(result["held"], [])

    def test_reject_controls_and_bidi_before_normalizing_or_rendering(self):
        for control in ("\x00", "\r", "\n", "\t", "\x1b[2J", "\x9b", "\u202e", "\u2066", "\ud800"):
            for key, value in MESSAGE.items():
                self.invalid("message", dict(MESSAGE, **{key: value + control}))
            self.invalid("apply", dict(APPLY, fields=[{"label": "Name" + control}]))
            self.invalid("apply", dict(APPLY, url=JOB + control))

    def test_message_needs_a_first_name_one_fact_personal_evidence_and_one_short_question(self):
        for key, value in (
            ("name", "Jo Example"), ("name", "Jo2"), ("name", "a" * 41),
            ("role", "private@example.test"), ("role", "a" * 81),
            ("team_fact", "What team?"), ("team_fact", "First fact. Second fact."),
            ("team_fact", "Your site is https://private.test."), ("team_fact", "a" * 161),
            ("evidence", "They built a report."), ("evidence", "I did it. I did it again."),
            ("evidence", "I " + "a" * 159), ("question", "One? Two?"), ("question", "No question."),
            ("question", "?"), ("question", "a" * 120 + "?"),
        ):
            self.invalid("message", dict(MESSAGE, **{key: value}))
