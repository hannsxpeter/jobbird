"""No provider or mailbox is contacted by these end-to-end checks."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobbird import boards, cli, review


GH = "https://job-boards.greenhouse.io/example/jobs/123"
LI = "https://www.linkedin.com/jobs/view/123"
UUID = "7a62354f-ad21-44c3-a813-ec48839f87ec"
BIO = "Data Analyst\nSQL | Excel\nPat Example\npat@example.test"


def run(*args, as_json=True):
    argv = [str(item) for item in args]
    if as_json:
        argv.append("--json")
    with redirect_stdout(StringIO()) as output:
        status = cli.main(argv)
    text = output.getvalue()
    return status, json.loads(text) if as_json else text


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.root / "resume.txt"
        self.resume.write_text(BIO, encoding="utf-8")
        self.fields = self.root / "fields.json"
        self.fetch = self.enterContext(patch("jobbird.boards._fetch_json"))
        self.fetch.side_effect = AssertionError("Unexpected network request")

    def test_live_greenhouse_uses_public_ids_and_reports_questions_once(self):
        self.fetch.side_effect = None
        self.fetch.return_value = {
            "id": 123, "absolute_url": "https://example.com/jobs?gh_jid=123",
            "title": "Data Analyst", "location": {"name": "Toronto"},
            "content": "&lt;p&gt;SQL, SQL, Tableau&lt;/p&gt;",
            "questions": [
                {"label": "Resume/CV", "required": True, "fields": [
                    {"type": "input_file"}, {"type": "textarea"}]},
                {"label": "Do you need sponsorship?", "required": True,
                 "fields": [{"type": "multi_value_single_select"}]},
            ],
        }
        code, doc = run("inspect", GH + "?ref=private", "--resume", self.resume)
        self.assertEqual(code, 0)
        self.fetch.assert_called_once_with("boards-api.greenhouse.io",
                                            "/v1/boards/example/jobs/123?questions=true")
        self.assertEqual(doc["skills"], {"matched": ["SQL"], "not_seen": ["Tableau"]})
        self.assertEqual(doc["source"], "public_board")
        self.assertEqual(doc["form"]["required"], 2)
        self.assertEqual([q["kind"] for q in doc["form"]["questions"]], ["resume", "work_authorization"])
        self.assertEqual(doc["form"]["source"], "greenhouse")
        self.assertNotIn("private", str(doc))
        self.assertNotIn("pat@example.test", str(doc))
        self.assertFalse((self.root / ".jobbird").exists())

    def test_wrong_id_or_missing_listing_never_counts_as_verified(self):
        self.fetch.side_effect = [{"id": 124}, boards.BoardError("HTTP 404"), {"jobs": []}]
        for url in (GH, GH, f"https://jobs.ashbyhq.com/acme/{UUID}"):
            code, doc = run("inspect", url)
            self.assertEqual(code, 1)
            self.assertTrue(doc["errors"])
            self.assertEqual(doc["source"], "link_only")
            self.assertIsNone(doc["form"]["required"])

    def test_ashby_and_lever_recheck_the_exact_opening_without_claiming_form_knowledge(self):
        for provider, url, payload in [
            ("lever", f"https://jobs.lever.co/acme/{UUID}",
             [{"id": UUID, "text": "Analyst", "hostedUrl": LI, "descriptionPlain": "SQL"}]),
            ("ashby", f"https://jobs.ashbyhq.com/acme/{UUID}",
             {"jobs": [{"id": UUID, "title": "Analyst", "jobUrl": LI, "descriptionPlain": "SQL"}]}),
        ]:
            self.fetch.side_effect = [payload]
            doc = review.inspect_job(url)
            self.assertEqual(doc["source"], "public_board")
            self.assertEqual(doc["link"]["provider"], provider)
            self.assertEqual(doc["skills"], {"terms": ["SQL"]})
            self.assertEqual(doc["form"]["source"], "unknown")
            self.assertIsNone(doc["form"]["required"])

    def test_offline_form_labels_never_send_answers_or_load_urls(self):
        self.fields.write_text(json.dumps([
            {"label": "Portfolio URL", "required": False, "type": "url"},
            {"label": "Resume/CV", "type": "file"}]))
        text = self.root / "job.txt"
        text.write_text("SQL Excel Power BI", encoding="utf-8")
        code, doc = run("inspect", GH, "--text", text, "--fields", self.fields, "--resume", self.resume)
        self.assertEqual((code, doc["source"]), (0, "supplied"))
        self.assertEqual(doc["skills"], {"matched": ["SQL", "Excel"], "not_seen": ["Power BI"]})
        self.assertEqual((doc["form"]["optional"], doc["form"]["unspecified"]), (1, 1))
        _, output = run("inspect", GH, "--fields", self.fields, as_json=False)
        self.assertIn("Optional | portfolio | Portfolio URL", output)
        for bad in ('[{"label":"Email","value":"pat@example.test"}]', "null", "oops", "[]" * 300000):
            self.fields.write_text(bad)
            code, doc = run("inspect", GH, "--fields", self.fields)
            self.assertEqual(code, 2)
            self.assertNotIn("pat@example.test", str(doc))
        self.fetch.assert_not_called()

    def test_link_only_is_never_proof_of_a_live_job(self):
        for link in [LI, "https://example.com/careers", "https://company.myworkdayjobs.com/en-US/job/123"]:
            code, doc = run("inspect", link)
            self.assertEqual((code, doc["source"]), (0, "link_only"))
            self.assertIsNone(doc["skills"])
            self.assertIsNone(doc["form"]["required"])
        self.assertEqual(run("inspect", "http://example.com")[0], 2)
        self.fetch.assert_not_called()

    def test_linkedin_search_and_shared_lead_comparison_are_local(self):
        self.fields.write_text(json.dumps([
            {"url": LI + "?trackingId=private"},
            {"url": "https://www.linkedin.com/feed/update/urn:li:activity:123/", "text": "SQL"},
            {"url": "https://www.linkedin.com/jobs/search/?currentJobId=123",
             "text": "Data Analyst SQL Excel Tableau"},
        ]))
        code, doc = run("linkedin", self.resume, "--saved", self.fields)
        self.assertEqual(code, 0)
        self.assertFalse(doc["verified"])
        self.assertEqual([x["kind"] for x in doc["leads"]], ["job", "post"])
        self.assertEqual([x["matches"] for x in doc["leads"]], [2, 1])
        self.assertEqual(doc["leads"][0]["skills"]["not_seen"], ["Tableau"])
        self.assertEqual(doc["searches"][0]["title"], "Data Analyst")
        _, rendered = run("linkedin", self.resume, "--saved", self.fields, as_json=False)
        for term in ("Pat Example", "pat@example.test", "private", "Data Analyst SQL Excel Tableau"):
            self.assertNotIn(term, str(doc) + rendered)
        for key in ("jobs", "posts", "people"):
            self.assertIn(doc["searches"][0][key], rendered)
        self.fetch.assert_not_called()
        self.assertFalse((self.root / ".jobbird").exists())

    def test_no_messages_or_profile_objects(self):
        for saved in [[{"url": GH}], [{"url": LI, "sender": "private"}], [{"url": LI}] * 26,
                      [{"url": "https://www.linkedin.com/messaging/thread/1234/"}],
                      [{"url": LI, "text": {"private": True}}]]:
            self.fields.write_text(json.dumps(saved))
            code, doc = run("linkedin", self.resume, "--saved", self.fields)
            self.assertEqual(code, 2)
            self.assertNotIn("private", str(doc))
        self.fetch.assert_not_called()

    def test_saved_leads_match_even_without_an_inferred_role(self):
        self.resume.write_text("Actuary\nSQL", encoding="utf-8")
        self.fields.write_text(json.dumps([{"url": LI, "text": "SQL"}]))
        code, doc = run("linkedin", self.resume, "--saved", self.fields)
        self.assertEqual(code, 0)
        self.assertEqual(doc["searches"], [])
        self.assertEqual(doc["leads"][0]["skills"], {"matched": ["SQL"], "not_seen": []})
        self.assertEqual(run("linkedin", self.resume)[0], 2)
        self.fetch.assert_not_called()

    def test_duplicate_leads_combine_distinct_terms_before_ranking(self):
        leads = review.linkedin(BIO, [
            {"url": LI + "4", "text": "SQL"},
            {"url": LI + "?ref=x", "text": "SQL and Power  BI"},
            {"url": LI, "text": "Excel, Tableau"},
            {"url": LI}, {"url": LI + "4?alt=1", "text": "SQL"},
        ])["leads"]
        self.assertEqual([job["matches"] for job in leads], [2, 1])
        self.assertEqual(leads[0]["skills"], {"matched": ["SQL", "Excel"],
                                              "not_seen": ["Power BI", "Tableau"]})

    def test_post_slug_years_do_not_merge_different_activities(self):
        prefix = "https://www.linkedin.com/posts/example_hiring-activity-2026-activity-"
        leads = review.linkedin(BIO, [{"url": prefix + i + "-XyZ1"} for i in ("12345", "67890")])["leads"]
        self.assertEqual([lead["url"] for lead in leads], [
            "https://www.linkedin.com/feed/update/urn:li:activity:12345/",
            "https://www.linkedin.com/feed/update/urn:li:activity:67890/",
        ])
