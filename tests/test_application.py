"""Exercise the opt-in search source and application handoff without a live account."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from jobbird import cli


JOB = "https://job-boards.greenhouse.io/example/jobs/123"
BIO = "Data Analyst\nPat Example pat@example.test\nBuilt SQL reports in Excel."
LETTER = "I used Tableau in private_project."
HITS = [
    [{"url": "https://www.linkedin.com/jobs/view/123?trk=hidden", "title": "Data Analyst",
      "snippet": "SQL", "published": ""}],
    [{"url": "https://linkedin.com/posts/example_hiring-activity-456-xyz/",
      "title": "We are hiring a Data Analyst", "snippet": "Excel", "published": ""}],
]


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.write("candidate.txt", BIO)
        self.letter = self.write("letter.md", LETTER)
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected tool")))
        self.enterContext(patch("jobbird.scout.sleep"))
        self.enterContext(patch("jobbird.webindex.lookup", side_effect=AssertionError("unexpected query")))

    def write(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def invoke(self, *args, code=0, raw=False):
        with redirect_stdout(StringIO()) as out:
            result = cli.main([str(arg) for arg in args] + ([] if raw else ["--json"]))
        text = out.getvalue()
        self.assertEqual(result, code, text)
        for private in ("pat@example.test", "private_project", "Pat Example", "trk=hidden"):
            self.assertNotIn(private, text)
        return text if raw else json.loads(text)

    def test_reach_for_scout_and_recurring_searches(self):
        web = {"url": "https://careers.example.org/jobs/data-analyst-123", "title": "Data Analyst",
               "snippet": "SQL", "published": ""}
        with patch("jobbird.reach.lookup", side_effect=HITS + (HITS + [[web]]) * 2) as lookup, \
                patch("jobbird.discovery.read_himalayas", return_value=[]):
            report = self.invoke("linkedin", self.resume, "--agent-reach")
            self.assertEqual(report["source"], "agent_reach")
            self.assertEqual([lead["kind"] for lead in report["leads"]], ["job", "post"])
            self.assertFalse(report["verified"])
            first = self.invoke("watch", self.resume, "--once", "--agent-reach")
            self.assertEqual(first["linkedin_source"], "agent_reach")
            self.assertCountEqual([row["url"] for row in first["jobs"]],
                                  [row["url"] for row in report["leads"]] + [web["url"]])
            again = self.invoke("watch", self.resume, "--once", "--agent-reach", raw=True)
            self.assertIn("Agent Reach", again)
            self.assertIn("No new matches", again)
            kinds = ("job", "post") + ("job", "post", "web") * 2
            self.assertEqual(lookup.call_args_list, [call("Data Analyst", k) for k in kinds])

    def test_explicit_offline_modes_do_not_launch_reach(self):
        saved = self.write("leads.json", "[]")
        with patch("jobbird.reach.lookup") as lookup:
            for flags in (["--offline"], ["--saved", saved]):
                self.invoke("linkedin", self.resume, "--agent-reach", *flags, code=2)
            lookup.assert_not_called()

    def test_prepare_offline_points_to_evidence_without_sending_or_saving(self):
        posting = self.write("posting.txt", "Data Analyst\nSQL, Excel and Tableau. Cover letter required.")
        fields = self.write("fields.json", '[{"label":"Cover letter","type":"file","required":true}]')
        args = ["prepare", self.resume, JOB, "--text", posting, "--fields", fields, "--letter", self.letter]
        with patch("jobbird.boards._fetch_json", side_effect=AssertionError("offline")):
            report = self.invoke(*args)
            self.assertEqual(report["mode"], "prepare")
            self.assertEqual(report["source"], "supplied")
            self.assertEqual(report["decision"]["status"], "unverified")
            self.assertEqual(report["skills"]["not_seen"], ["Tableau"])
            self.assertIn("Tableau", json.dumps(report["preparation"]))
            self.assertIn("Application", self.invoke(*args, raw=True))
            self.assertFalse((self.folder / ".jobbird").exists())
            self.invoke("prepare", self.resume, JOB, "--letter", self.folder / "missing.txt", code=2)
            self.invoke("prepare", self.resume, JOB, "--letter", self.write("empty.md", " "), code=2)
            self.invoke("prepare", self.resume, JOB, "--letter", self.write("large.md", "x"*100001), code=2)

    def test_public_questions_and_posting_are_read_once(self):
        row = {"id": 123, "absolute_url": "https://example.org/role?trk=hidden", "title": "Data Analyst", "location": {"name": "Remote"},
               "content": "Maintain SQL reports. A cover letter is required.",
               "questions": [{"label": "Resume", "required": True, "fields": [{"type": "input_file"}]}]}
        with patch("jobbird.boards._fetch_json", return_value=row) as fetch:
            report = self.invoke("prepare", self.resume, JOB)
            fetch.assert_called_once_with("boards-api.greenhouse.io", "/v1/boards/example/jobs/123?questions=true")
            self.assertEqual(report["source"], "public_board")
            self.assertEqual(report["form"]["required"], 1)
            self.assertEqual(report["preparation"]["letter"]["requirement"], "required")
            self.assertEqual(report["preparation"]["application_page"], JOB)
            self.assertNotIn("posting_url", report)
            self.assertEqual(report["skills"]["matched"], ["SQL"])
            output = self.invoke("prepare", self.resume, JOB, raw=True)
            self.assertEqual(output.count(JOB), 1)
            self.assertEqual(output.count("Priority |"), 1)
            self.assertIn("Fit |", output)
            row["absolute_url"] = JOB
            self.assertNotIn("preparation", self.invoke("inspect", JOB, "--resume", self.resume))

    def test_letter_guidance_agrees_with_form_effort_and_priority(self):
        cases = [
            ("Did you include a cover letter?", "radio", "screening", 7, "opportunistic"),
            ("Resume or cover letter", "file", "document", 7, "opportunistic"),
            ("Cover letter (PDF)", "file", "cover_letter", 25, "skip_for_now"),
            ("Cover letter (required)", "file", "cover_letter", 25, "skip_for_now"),
        ]
        for label, control, kind, minutes, priority in cases:
            with self.subTest(label=label):
                fields = self.write("questions.json", json.dumps([
                    {"label": label, "type": control, "required": True}]))
                posting = self.write("details.txt", "Cover letter optional.")
                args = ["prepare", self.resume, JOB, "--text", posting, "--fields", fields]
                result = self.invoke(*args)
                plan = result["preparation"]
                self.assertEqual(result["form"]["questions"][0]["kind"], kind)
                self.assertEqual(plan["form"]["required"], {kind: 1})
                self.assertEqual(plan["minutes"], minutes)
                self.assertEqual(result["decision"]["minutes"], minutes)
                self.assertEqual("plus cover letter" in result["decision"]["effort_reason"], minutes == 25)
                self.assertEqual(plan["letter"]["conflict"], minutes == 25)
                openings = self.write("jobs.json", json.dumps([{
                    "title": "Data Analyst", "company": "Sample", "status": "open", "url": JOB,
                    "description": "SQL", "fields": json.loads(fields.read_text(encoding="utf-8"))}]))
                ranked = self.invoke("rank", self.resume, openings)["jobs"][0]["decision"]
                self.assertEqual((ranked["minutes"], ranked["priority"]), (minutes, priority))

    def test_closed_listing_stops_before_document_advice(self):
        posting = self.write("closed.txt", "Position closed. Cover letter required.")
        fields = self.write("questions.json", '[{"label":"Cover letter","required":true}]')
        output = self.invoke("prepare", self.resume, JOB, "--text", posting, "--fields", fields, raw=True)
        self.assertIn("Stop", output)
        self.assertNotIn(JOB, output)
        self.assertNotIn("Cover letter", output)
