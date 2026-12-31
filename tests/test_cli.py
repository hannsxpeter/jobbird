import contextlib
import io
import json
from pathlib import Path
import runpy
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from jobhawk.cli import main


CONFIG = """titles = ["Engineer", "Product Manager"]
locations = ["US", "Canada"]
exclude = ["Intern"]
keywords = ["Python", "C++", "python", "Go"]
[[boards]]
provider = "greenhouse"
slug = "north"
company = "North"
"""
SECOND = """
[[boards]]
provider = "lever"
slug = "south"
company = "South"
"""


def opening(number, title="Engineer", where="Remote, US", content=""):
    return {
        "id": number, "title": title, "location": {"name": where},
        "content": content, "absolute_url": f"https://example.com/jobs/{number}",
        "updated_at": "2025-01-01",
    }


def run(*args):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        status = main(list(args))
    output = out.getvalue()
    return status, json.loads(output) if "--json" in args else output


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "my jobs.toml"
        self.path.write_text(CONFIG, encoding="utf-8")
        fetch = patch("jobhawk.boards.fetch")
        self.fetch = fetch.start()
        self.details = self.enterContext(patch("jobhawk.boards._fetch_json", side_effect=OSError("offline")))
        self.addCleanup(fetch.stop)

    def search(self, *args):
        return run("search", "--config", str(self.path), *args)

    def test_demo_is_labeled_offline_and_does_not_write(self):
        with contextlib.chdir(self.root), patch("sqlite3.connect") as connect:
            status, doc = run("demo", "--json")
            self.assertEqual(status, 0)
            self.assertTrue(doc["sample"])
            self.assertTrue(doc["jobs"])
            status, report = run("demo")
            self.assertEqual(status, 0)
            self.assertTrue(report.startswith("JobHawk demo | "))
            self.assertIn("sample", report.lower())
            for job in doc["jobs"]:
                self.assertIn(job["url"], report)
                self.assertIn(job["reasons"][0], report)
            self.fetch.assert_not_called()
            connect.assert_not_called()
            self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_module_demo_leaves_private_state_untouched(self):
        from jobhawk import apply, pilot, plans

        home = self.root.resolve()
        state = home / ".jobhawk"
        state.mkdir(mode=0o700)
        files = {
            state / "autopilot" / "settings.sqlite3": b"fictional plan",
            state / "applications" / "ledger.sqlite3": b"fictional ledger",
        }
        for path, content in files.items():
            path.parent.mkdir(mode=0o700)
            path.write_bytes(content)
        with (contextlib.chdir(home), patch.object(Path, "home", return_value=home),
              patch.object(apply, "command") as submit, patch.object(pilot, "command") as automate,
              patch("sqlite3.connect") as connect):
            self.assertEqual(plans.root(), state / "autopilot")
            self.assertEqual(apply._folder(), state / "applications")
            expected = run("demo", "--json")
            with (patch.object(sys, "argv", ["jobhawk", "demo", "--json"]),
                  contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as result):
                runpy.run_module("jobhawk", run_name="__main__")
            self.assertEqual((result.exception.code, json.loads(out.getvalue())), expected)
            self.fetch.assert_not_called()
            submit.assert_not_called()
            automate.assert_not_called()
            connect.assert_not_called()
        self.assertFalse((home / ".jobbird").exists())
        self.assertEqual({p: p.read_bytes() for p in state.rglob("*") if p.is_file()}, files)

    def test_rank_exact_phrases_dedup_and_exclusions(self):
        rows = [
            opening(1, "Engineer", "Austin"),
            opening(2, "Engineer Intern"),
            opening(3, "Engineering"),
            opening(4, "Product Management"),
            opening(5, "Product Manager", "Canada", "Golang pythonic C++17"),
            opening(6, "Python Engineer", content="&lt;p&gt;python C++&lt;/p&gt;"),
            opening(7, "International Engineer", content="go GO"),
        ]
        self.fetch.return_value = {"jobs": rows + [rows[-1]]}
        status, doc = self.search("--json")
        self.assertEqual(status, 0)
        self.assertEqual(doc["errors"], [])
        first = doc["jobs"][0]
        self.assertEqual(first["decision"]["fit"], "moderate")
        self.assertEqual(first["decision"]["route"], "form")
        self.assertEqual(first["rank"], 1)
        self.assertEqual({k: v for k, v in first.items() if k not in ("decision", "rank")}, {
            "title": "Python Engineer", "location": "Remote, US",
            "company": "North", "provider": "greenhouse", "slug": "north",
            "url": "https://example.com/jobs/6", "score": 2,
            "review_url": "https://job-boards.greenhouse.io/north/jobs/6",
            "reasons": ["Title matches Engineer", "Location matches US", "Keywords match Python, C++"],
        })
        self.assertEqual([(j["title"], j["score"]) for j in doc["jobs"][1:]],
                         [("International Engineer", 1), ("Product Manager", 0)])
        self.fetch.return_value = {"jobs": rows[::-1]}
        self.assertEqual(self.search("--json"), (0, doc))

    def test_text_includes_source_for_each_result(self):
        self.path.write_text(CONFIG + SECOND, encoding="utf-8")
        self.fetch.side_effect = [{"jobs": [opening(1)]}, [
            {"text": "Product Manager", "hostedUrl": "https://example.com/two",
             "categories": {"location": "Canada"}}]]
        status, text = self.search()
        self.assertEqual(status, 0)
        self.assertIn("Engineer at North | greenhouse/north", text)
        self.assertIn("Product Manager at South | lever/south", text)

    def test_history_tracks_only_displayed_jobs_and_survives_a_url_change(self):
        self.fetch.return_value = {"jobs": [opening(3), opening(2), opening(1)]}
        status, text = self.search("--limit", "1")
        self.assertEqual(status, 0)
        self.assertIn("https://example.com/jobs/1", text)
        self.assertNotIn("jobs/2", text)
        self.assertTrue((self.root / ".jobhawk" / "history.sqlite3").is_file())
        self.fetch.return_value["jobs"][-1]["absolute_url"] += "?ref=new"
        for expected in [["2"], ["3"], []]:
            status, doc = self.search("--new", "--limit", "1", "--json")
            self.assertEqual(status, 0)
            self.assertEqual([j["url"] for j in doc["jobs"]],
                             ["https://example.com/jobs/" + n for n in expected])
        self.assertEqual(self.search("--json")[1]["jobs"][0]["url"],
                         "https://example.com/jobs/1?ref=new")

    def test_partial_and_total_failure(self):
        self.path.write_text(CONFIG + SECOND, encoding="utf-8")
        for fmt in [("--json",), ()]:
            self.fetch.side_effect = [TimeoutError(), [
                {"text": "Engineer", "hostedUrl": "https://example.com/two",
                 "categories": {"location": "Canada"}}]]
            status, result = self.search(*fmt)
            self.assertEqual(status, 0)
            if fmt:
                self.assertEqual(result["boards_succeeded"], 1)
                self.assertIn("greenhouse/north", result["errors"][0])
                self.assertEqual(result["jobs"][0]["company"], "South")
            else:
                self.assertIn("greenhouse/north", result)
                self.assertIn("https://example.com/two", result)
        self.fetch.side_effect = [OSError(), {"message": "wrong shape"}]
        status, result = self.search("--json")
        self.assertNotEqual(status, 0)
        self.assertEqual(result["jobs"], [])
        self.assertEqual(result["boards_succeeded"], 0)
        self.assertIn("lever/south", result["errors"][1])

    def test_invalid_config_does_no_work(self):
        for bad in ["[", "", CONFIG.replace('["Engineer", "Product Manager"]', '[]'),
                    CONFIG.replace('"US"', "4"), CONFIG.replace("greenhouse", "other"),
                    CONFIG.replace("north", "https://example.com"),
                    CONFIG.replace("north", "../evil"), CONFIG.replace("North", " "),
                    CONFIG.replace("keywords", "keywrods"), CONFIG + SECOND * 30]:
            with self.subTest(bad=bad[:50]):
                self.path.write_text(bad, encoding="utf-8")
                status, result = self.search("--json")
                self.assertNotEqual(status, 0)
                self.assertTrue(result["errors"])
                self.assertEqual(result["jobs"], [])
        self.fetch.assert_not_called()
        self.assertFalse((self.root / ".jobhawk").exists())

    def test_invalid_limits_before_work(self):
        for value in ["0", "-1", "many", "101"]:
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    self.search("--limit", value)
                self.assertEqual(error.exception.code, 2)
        self.fetch.assert_not_called()

    def test_default_path_and_empty_success(self):
        self.path.rename(self.root / "jobhawk.toml")
        self.fetch.return_value = {"jobs": []}
        with contextlib.chdir(self.root):
            status, doc = run("search", "--json", "--new")
        self.assertEqual((status, doc["boards_succeeded"], doc["jobs"], doc["errors"]),
                         (0, 1, [], []))

    def test_old_config_is_only_used_when_explicit(self):
        self.fetch.return_value = {"jobs": [opening(1)]}
        with contextlib.chdir(self.root):
            Path("jobbird.toml").write_text(CONFIG, encoding="utf-8")
            self.assertEqual(run("search", "--json")[0], 2)
            self.fetch.assert_not_called()
            self.assertFalse(Path(".jobhawk").exists())
            status, old = run("search", "--config", "jobbird.toml", "--json")
            self.assertEqual((status, old["jobs"][0]["company"]), (0, "North"))
            Path("jobhawk.toml").write_text(CONFIG.replace("North", "New North"), encoding="utf-8")
            unseen = dict(old, jobs=[], new_only=True, form_checks={"attempted": 0, "failed": 0})
            self.assertEqual(run("search", "--new", "--json"), (0, unseen))
            status, new = run("search", "--json")
            self.assertEqual((status, new["jobs"][0]["company"]), (0, "New North"))
            self.assertEqual(run("search", "--config", "jobbird.toml", "--json"), (0, old))
            Path("jobhawk.toml").write_text("[", encoding="utf-8")
            self.fetch.reset_mock()
            self.assertEqual(run("search", "--json")[0], 2)
            self.fetch.assert_not_called()
        self.assertTrue((self.root / ".jobhawk" / "history.sqlite3").is_file())
        self.assertFalse((self.root / ".jobbird").exists())

    def test_minimal_config_shared_link_and_no_provider_id(self):
        self.path.write_text('titles = ["Engineer"]\n[[boards]]\nprovider = "greenhouse"\n'
                             'slug = "north"\ncompany = "North"\n' + SECOND, encoding="utf-8")
        url = "https://example.com/role"
        feeds = [{"jobs": [{"title": "Engineer", "absolute_url": url}]},
                 [{"text": "Engineer", "hostedUrl": url}]]
        self.fetch.side_effect = feeds * 2
        status, doc = self.search("--new", "--json")
        self.assertEqual(status, 0)
        self.assertEqual(doc["jobs"][0]["decision"]["fit"], "unknown")
        self.assertEqual(doc["jobs"][0]["rank"], 1)
        self.assertEqual([{k: v for k, v in j.items() if k not in ("decision", "rank")} for j in doc["jobs"]], [{
            "company": "North", "provider": "greenhouse", "slug": "north", "url": url,
            "title": "Engineer", "location": "", "score": 0, "reasons": ["Title matches Engineer"],
        }])
        self.assertEqual(self.search("--new", "--json"), (0, dict(doc, jobs=[])))

    def test_incompatible_history_schema_is_refused(self):
        self.fetch.return_value = {"jobs": [opening(1)]}
        history = self.root / ".jobhawk"
        history.mkdir()
        with contextlib.closing(sqlite3.connect(history / "history.sqlite3")) as db:
            db.execute("CREATE TABLE seen (something_else TEXT)")
            status, doc = self.search("--json")
            self.assertNotEqual(status, 0)
            self.assertIn("history", doc["errors"][0].lower())
            self.assertEqual(db.execute("SELECT * FROM seen").fetchall(), [])

    def test_bad_history_never_silently_resets(self):
        self.fetch.return_value = {"jobs": [opening(1)]}
        history = self.root / ".jobhawk"
        history.mkdir()
        db = history / "history.sqlite3"
        db.write_bytes(b"invalid database")
        status, doc = self.search("--json", "--new")
        self.assertNotEqual(status, 0)
        self.assertIn("history", doc["errors"][0].lower())
        self.assertEqual(db.read_bytes(), b"invalid database")

    def test_missing_seen_in_existing_history_is_refused_unchanged(self):
        self.fetch.return_value = {"jobs": [opening(1)]}
        history = self.root / ".jobhawk"
        history.mkdir()
        with contextlib.closing(sqlite3.connect(history / "history.sqlite3")) as db:
            db.execute("CREATE TABLE old_seen (key TEXT PRIMARY KEY NOT NULL)")
            db.execute("INSERT INTO old_seen VALUES (?)", (opening(1)["absolute_url"],))
            db.commit()
            before = list(db.iterdump())
            status, doc = self.search("--json", "--new")
            self.assertEqual(list(db.iterdump()), before)
            self.assertEqual((status, doc["jobs"]), (1, []))
            self.assertIn("history", doc["errors"][0].lower())

    def test_failed_output_rolls_back_under_lock(self):
        self.fetch.return_value = {"jobs": [opening(1)]}
        db = self.root / ".jobhawk" / "history.sqlite3"

        def fail_output(*args, **kwargs):
            with contextlib.closing(sqlite3.connect(db, timeout=0)) as second:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    second.execute("BEGIN IMMEDIATE")
            raise BrokenPipeError

        with patch("sys.stdout.write", side_effect=fail_output) as write:
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["search", "--config", str(self.path)]), 1)
            write.assert_called_once()
        self.assertEqual(self.search("--new", "--json")[1]["jobs"][0]["url"],
                         "https://example.com/jobs/1")
