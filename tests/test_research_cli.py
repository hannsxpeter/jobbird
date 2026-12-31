"""Synthetic preference tests. No network or personal history required."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from jobhawk import boards, cli, discovery


EXAMPLES = Path(__file__).resolve().parents[1] / "jobhawk" / "examples"
BIO = "Data Analyst\nSQL, Excel, Tableau"


class ResearchCliTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.root / "example.txt"
        self.resume.write_text(BIO, encoding="utf-8")
        self.feedback = self.root / "preferences.json"
        self.spec = json.loads((EXAMPLES / "ranking.json").read_text(encoding="utf-8"))
        self.spec["train"][0]["id"] = "opaque_label"
        self.save()
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("network")))

    def save(self):
        self.feedback.write_text(json.dumps(self.spec), encoding="utf-8")

    def run_json(self, *args, expected=0):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main([str(a) for a in args] + ["--json"]), expected, out.getvalue())
        self.assertNotIn("opaque_label", out.getvalue())
        return json.loads(out.getvalue())

    def test_two_demo_tracks_real_trials_and_holdout_veto(self):
        with patch("sqlite3.connect", side_effect=AssertionError("history")):
            report = self.run_json("autoresearch", "--demo")
            self.assertTrue(report["sample"])
            ranking, email = report["results"]
            self.assertEqual(ranking["selected"], 3)
            self.assertEqual(ranking["holdout"], {"total": 2, "candidate": 2, "baseline": 1})
            self.assertTrue(ranking["promoted"])
            self.assertEqual(len(ranking["trials"]), 7)
            self.assertFalse(email["promoted"])
            self.assertNotEqual(email["baseline"], email["candidate"])
            self.assertEqual(email["baseline"], email["selected"])
            self.assertEqual(self.run_json("autoresearch", self.feedback)["results"], [ranking])
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["autoresearch", "--demo"]), 0)
        for token in ("Fictional", "Holdout", "ranking", "email", "discard", "keep"):
            self.assertIn(token, out.getvalue())

    def test_replay_changes_only_the_order_and_explains_it(self):
        rows = [{"company": "Example", "title": "Data Analyst", "description": text,
                 "status": "open", "routes": [{"kind": "form", "minutes": minutes}],
                 "url": f"https://example.org/jobs/{minutes}"} for minutes, text in
                [(5, "SQL"), (9, "SQL, Excel, Tableau")]]
        postings = self.root / "jobs.json"
        postings.write_text(json.dumps(rows), encoding="utf-8")
        before = self.run_json("rank", self.resume, postings)
        after = self.run_json("rank", self.resume, postings, "--feedback", self.feedback)
        self.assertNotIn("experiment", before)
        self.assertEqual([j["url"] for j in before["jobs"]], [r["url"] for r in rows])
        self.assertEqual([j["url"] for j in after["jobs"]], [r["url"] for r in rows[::-1]])
        self.assertEqual([j["decision"] for j in before["jobs"]],
                         [j["decision"] for j in reversed(after["jobs"])])
        self.assertEqual(after["experiment"]["selected"], 3)
        self.assertIn("3", after["ranking"])
        self.assertFalse((self.root / ".jobhawk").exists())

    def test_watch_reloads_labels_without_losing_history(self):
        source = discovery.Source("himalayas", "sample", "Example")
        pairs = [(source, boards.Posting("Data Analyst", "Remote", f"https://example.org/{i}",
                  f"{text}. You must complete a {i}-minute form.")) for i, text in
                 [(5, "SQL"), (9, "SQL, Excel, Tableau"), (8, "SQL, Excel")]]
        self.enterContext(patch("jobhawk.discovery.read_himalayas", return_value=pairs))
        lookup = self.enterContext(patch("jobhawk.webindex.lookup", return_value=[]))
        self.enterContext(patch("jobhawk.scout.sleep"))
        reports = []

        def pause(_seconds):
            if len(reports) == 2:
                raise KeyboardInterrupt
            for pair in self.spec["holdout"]:
                pair["preferred"], pair["other"] = pair["other"], pair["preferred"]
            self.save()

        with patch("jobhawk.watch.time.sleep", side_effect=pause):
            code = cli.main(["watch", str(self.resume), "--limit", "1", "--feedback", str(self.feedback)],
                            on_report=reports.append)
        self.assertEqual(code, 0)
        self.assertEqual(lookup.call_args_list, [call("Data Analyst", k) for k in ("job", "post", "web")] * 2)
        self.assertEqual([r["experiment"]["selected"] for r in reports], [3, 0])
        self.assertEqual([r["jobs"][0]["url"] for r in reports],
                         ["https://example.org/9", "https://example.org/5"])
        self.assertNotIn(b"opaque_label", (self.root / ".jobhawk/history.sqlite3").read_bytes())

    def test_bad_feedback_fails_before_search_without_echoing_input(self):
        feed = self.enterContext(patch("jobhawk.discovery.read_himalayas"))
        lookup = self.enterContext(patch("jobhawk.webindex.lookup"))
        for raw in ('{', 'null', '{"track": "opaque_label"}', '["opaque_label"]',
                    '{"track":"ranking","track":"email"}', "x" * (512 * 1024 + 1)):
            self.feedback.write_text(raw, encoding="utf-8")
            self.assertTrue(self.run_json("autoresearch", self.feedback, expected=2)["errors"])
            self.assertTrue(self.run_json("watch", self.resume, "--feedback", self.feedback,
                                          "--once", expected=2)["errors"])
        self.run_json("discover", self.resume, "--feedback", EXAMPLES / "email.json", expected=2)
        self.run_json("autoresearch", self.root / "missing", expected=2)
        feed.assert_not_called()
        lookup.assert_not_called()
        self.assertFalse((self.root / ".jobhawk").exists())
