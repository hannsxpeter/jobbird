"""Offline, synthetic resume and alert flows. No live mailbox or board calls."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobbird import alerts, boards, cli, config, discovery, resume


RESUME = "Software Engineer\nPython, SQL\nPat Example\npat@example.com\nPrivate Innovations Inc."
LINK = "https://job-boards.greenhouse.io/sun/jobs/42"
ID = "aa000000-11bb-22cc-33dd-000000000000"


def run(*args):
    with redirect_stdout(StringIO()) as out:
        status = cli.main(["discover", *map(str, args)])
    return status, json.loads(out.getvalue()) if "--json" in args else out.getvalue()


class DiscoverTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "private file.txt"
        self.path.write_text(RESUME, encoding="utf-8")
        self.alerts = self.root / "alerts.json"
        self.feed = self.enterContext(patch("jobbird.discovery.read_himalayas"))
        self.board = self.enterContext(patch("jobbird.boards.fetch"))
        self.network = self.enterContext(patch("http.client.HTTPSConnection"))
        self.enterContext(patch("jobbird.boards._fetch_json", side_effect=OSError("offline")))
        self.feed.return_value = [
            (config.Board("lever", "first", "First"),
             boards.Posting("Software Engineer", "Remote", "https://example.com/first")),
            (config.Board("lever", "second", "Second"),
             boards.Posting("Software Engineer", "Remote", "https://example.com/second", "Python SQL")),
        ]

    def test_resume_only_rank_privacy_attribution_and_history(self):
        status, doc = run(self.path, "--json", "--limit", 1)
        self.assertEqual(status, 0)
        self.assertEqual(doc["profile"]["titles"][0], "Software Engineer")
        self.assertIn("https://himalayas.app", doc["attribution"])
        self.assertEqual(doc["jobs"][0]["company"], "Second")
        self.assertEqual(doc["jobs"][0]["score"], 2)
        self.assertEqual(doc["jobs"][0]["skills"], {"matched": ["Python", "SQL"], "not_seen": []})
        self.assertEqual(doc["linkedin_searches"][0]["title"], "Software Engineer")
        self.assertTrue(self.feed.called)
        for call in self.feed.call_args_list:
            self.assertIn(call.args[0], resume.ROLE_TITLES)
        self.board.assert_not_called()
        self.network.assert_not_called()
        _, text = run(self.path, "--new")
        self.assertIn("https://himalayas.app", text)
        self.assertIn("https://example.com/first", text)
        self.assertNotIn("https://example.com/second", text)
        history = (self.root / ".jobbird/history.sqlite3").read_bytes()
        for secret in ["Pat Example", "pat@example.com", "Private Innovations", "private file.txt"]:
            self.assertNotIn(secret, text + json.dumps(doc) + repr(self.feed.call_args_list))
            self.assertNotIn(secret.encode(), history)

    def test_long_restrictions_stay_in_json_and_are_flagged_in_text(self):
        places = "Remote / " + " / ".join(f"Country {i}" for i in range(100))
        self.feed.return_value = [
            (discovery.Source("himalayas", "first", "First"),
             boards.Posting("Software Engineer", places, "https://example.com/first"))]
        self.assertIn("time zone restrictions", run(self.path)[1])
        self.assertEqual(run(self.path, "--json")[1]["jobs"][0]["location"], places)

    def test_alerts_require_public_id_and_role_match(self):
        self.path.write_text("Software Engineer\nData Analyst\nPython SQL", encoding="utf-8")
        self.alerts.write_text(json.dumps([LINK, LINK, LINK + "0", LINK + "1"]))
        self.board.return_value = {"jobs": [
            {"id": 42, "title": "Software Engineer", "absolute_url": "https://example.com/real"},
            {"id": 421, "title": "Florist", "absolute_url": "https://example.com/unrelated"},
            {"id": 777, "title": "Software Engineer", "absolute_url": "https://example.com/other"},
        ]}
        self.feed.side_effect = boards.BoardError("HTTP 429")
        status, doc = run(self.path, "--alerts", self.alerts, "--json")
        self.assertEqual(status, 0)
        self.assertEqual(doc["profile"]["titles"], ["Software Engineer", "Data Analyst"])
        self.feed.assert_called_once_with("Software Engineer")
        self.board.assert_called_once_with(config.Board("greenhouse", "sun", "sun"))
        self.assertIn("429", doc["errors"][0])
        self.assertEqual((doc["alerts_found"], doc["alert_links"]), (2, 3))
        self.assertEqual([j["url"] for j in doc["jobs"]], ["https://example.com/real"])
        self.assertIn("Alert ID found on public board", doc["jobs"][0]["reasons"])

    def test_links_accept_only_clean_public_identifiers(self):
        grouped = alerts.group([f"https://jobs.ashbyhq.com/sun/{ID}",
                                f"https://jobs.lever.co/sun/{ID}/", LINK])
        self.assertEqual({b.provider for b in grouped}, {"greenhouse", "lever", "ashby"})
        for data in [None, "email", {}, [1], [LINK + "?email=pat@example.com"], [LINK + "#key"],
                     [LINK.replace(".io/", ".io.example.org/")], ["https://example.org/job"],
                     [LINK] * 21, [LINK.replace("sun", str(i)) for i in range(6)]]:
            self.alerts.write_text(json.dumps(data))
            status, doc = run(self.path, "--alerts", self.alerts, "--json")
            self.assertEqual(status, 2, data)
            self.assertNotIn("pat@example.com", str(doc))
        self.feed.assert_not_called()
        self.board.assert_not_called()
        self.assertFalse((self.root / ".jobbird").exists())

    def test_failed_input_and_unrecognized_role_do_not_query(self):
        self.path.write_text("pat@example.com", encoding="utf-8")
        self.assertEqual(run(self.path, "--json")[0], 2)
        self.assertEqual(run(self.root / "missing.txt", "--json")[0], 2)
        fake = config.Config(("pat@example.com",), ())
        with patch("jobbird.resume.infer", return_value=fake):
            status, doc = run(self.path, "--json")
            self.assertEqual(status, 2)
            self.assertNotIn("pat@example.com", str(doc))
        self.feed.assert_not_called()
        self.board.assert_not_called()

    def test_feed_failure_and_empty_success_are_different(self):
        self.feed.side_effect = OSError("private")
        status, doc = run(self.path, "--json")
        self.assertEqual(status, 1)
        self.assertNotIn("private", str(doc))
        self.feed.side_effect = None
        self.feed.return_value = []
        status, doc = run(self.path, "--json")
        self.assertEqual((status, doc["jobs"], doc["errors"]), (0, [], []))
