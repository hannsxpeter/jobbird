"""Only fictional histories under an isolated home and a separate search folder."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jobhawk import apply, cli, ledger, plans, profiles
from test_cli import CONFIG, opening


URL = "https://job-boards.greenhouse.io/north/jobs/42"


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = root / "home"
        self.work = root / "work"
        self.home.mkdir(mode=0o700)
        self.work.mkdir(mode=0o700)
        self.old = self.home / ".jobbird"
        self.new = self.home / ".jobhawk"
        self.cv = self.work / "sample.txt"
        self.cv.write_text("Data Analyst\nSQL Excel", encoding="utf-8")
        self.config = self.work / "jobhawk.toml"
        self.config.write_text(CONFIG, encoding="utf-8")
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for target in ("socket.getaddrinfo", "socket.socket", "builtins.input", "jobhawk.approval.run",
                       "jobhawk.approval._ask", "jobhawk.pilot.once", "jobhawk.reports.email"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))
        self.fetch = self.enterContext(patch("jobhawk.boards.fetch", return_value={"jobs": [opening(1)]}))
        self.enterContext(patch("jobhawk.boards._fetch_json", side_effect=OSError("offline")))

    def invoke(self, *args, code=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            status = cli.main(list(map(str, args)))
        output = out.getvalue() + err.getvalue()
        self.assertEqual(status, code, output)
        return output

    def refused(self, *args):
        text = self.invoke(*args, code=2)
        for word in (".jobbird", ".jobhawk", "rename", "stop"):
            self.assertIn(word, text.lower())
        self.assertNotIn(str(self.home.parent), text)

    def test_home_guard_refuses_old_and_both_before_read_write_or_prompt(self):
        self.old.mkdir(mode=0o700)
        (self.old / "prior").write_bytes(b"old")
        with (patch.object(apply, "_terminal", return_value=True),
              patch("sqlite3.connect", side_effect=AssertionError("unexpected history access")) as db):
            for both in (False, True):
                if both:
                    self.new.mkdir(mode=0o700)
                    (self.new / "current").write_bytes(b"new")
                for args in (("applications", "--json"), ("applications", "--check", URL),
                             ("applications", "--record", URL), ("apply", self.cv, URL),
                             ("autopilot", "setup", self.cv), ("autopilot", "status"),
                             ("profile", self.cv, "--save"), ("timeline", "show", "--json"),
                             ("timeline", "record", "A1", "offer", "--date", "2024-01-01", "--json")):
                    with self.subTest(both=both, args=args):
                        self.refused(*args)
                db.assert_not_called()
                self.assertEqual(self.new.exists(), both)
                self.assertEqual(list(self.old.iterdir()), [self.old / "prior"])
                self.assertEqual((self.old / "prior").read_bytes(), b"old")
                if both:
                    self.assertEqual(list(self.new.iterdir()), [self.new / "current"])
                    self.assertEqual((self.new / "current").read_bytes(), b"new")

    def test_dangling_legacy_link_blocks_home_and_local_history(self):
        try:
            self.old.symlink_to(self.home / "missing", target_is_directory=True)
        except OSError:
            if os.name == "nt":
                self.skipTest("Symlink creation unavailable")  # check-tests: allow Windows without symlinks
            raise
        (self.work / ".jobbird").symlink_to(self.work / "missing", target_is_directory=True)
        self.refused("applications")
        self.refused("timeline", "show")
        self.refused("search", "--config", self.config, "--json")
        self.fetch.assert_not_called()
        for parent in (self.home, self.work):
            self.assertTrue((parent / ".jobbird").is_symlink())
            self.assertFalse((parent / ".jobhawk").exists())

    def test_cached_ledger_path_refuses_a_later_conflict(self):
        folder = apply._folder()
        self.old.mkdir(mode=0o700)
        with self.assertRaisesRegex(ledger.Blocked, r"\.jobbird"):
            ledger.reserve(folder, URL, mode="manual")
        self.assertEqual(list(self.old.iterdir()), [])
        self.assertFalse(self.new.exists())

    def assert_unsafe_storage_refused(self):
        for args in (("applications", "--check", URL), ("timeline", "show", "--json"),
                     ("search", "--config", self.config, "--json")):
            with self.subTest(args=args):
                message = self.invoke(*args, code=2)
                self.assertIn(".jobhawk", message)
                self.assertIn("history", message)
                self.assertNotIn(str(self.home.parent), message)
        self.fetch.assert_not_called()

    def test_new_history_links_do_not_redirect_applications_or_search(self):
        target = self.home.parent / "other"
        target.mkdir(mode=0o700)
        (target / "prior").write_bytes(b"unchanged")
        try:
            self.new.symlink_to(target, target_is_directory=True)
        except OSError:
            if os.name == "nt":
                self.skipTest("Symlink creation unavailable")  # check-tests: allow Windows without symlinks
            raise
        (self.work / ".jobhawk").symlink_to(target, target_is_directory=True)
        self.assert_unsafe_storage_refused()
        self.assertEqual(list(target.iterdir()), [target / "prior"])
        self.assertEqual((target / "prior").read_bytes(), b"unchanged")

    def test_new_history_files_are_refused_before_any_lookup(self):
        for parent in (self.home, self.work):
            (parent / ".jobhawk").write_bytes(b"occupied")
        self.assert_unsafe_storage_refused()
        for parent in (self.home, self.work):
            self.assertEqual((parent / ".jobhawk").read_bytes(), b"occupied")

    def test_new_history_directory_requires_read_access_even_when_stat_succeeds(self):
        for parent in (self.home, self.work):
            (parent / ".jobhawk").mkdir(mode=0o700)
        denied = (patch.object(os, "scandir", side_effect=PermissionError(str(self.home))) if os.name == "nt"
                  else patch.object(os, "access", return_value=False))
        with denied:
            self.assert_unsafe_storage_refused()

    def test_new_history_reparse_points_and_inspection_errors_are_refused(self):
        original = os.stat
        paths = (self.new, self.work / ".jobhawk")
        for path in paths:
            path.mkdir(mode=0o700)

        def inspect(path, *args, **kwargs):
            if path in paths or path == ".jobhawk":
                self.assertIs(kwargs.get("follow_symlinks"), False)
                if path == ".jobhawk":
                    self.assertTrue(os.path.samestat(os.fstat(kwargs["dir_fd"]), original(self.home)))
                if denied:
                    raise PermissionError(str(self.home))
                return SimpleNamespace(st_mode=stat.S_IFDIR | 0o700,
                                       st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path, *args, **kwargs)

        for denied in (False, True):
            with self.subTest(denied=denied), patch.object(os, "stat", inspect):
                self.assert_unsafe_storage_refused()
        for path in paths:
            self.assertEqual(list(path.iterdir()), [])

    def test_unreadable_legacy_entry_fails_closed_without_disclosing_paths(self):
        stat = os.stat

        def deny(path, *args, **kwargs):
            if path == self.old or path == ".jobbird":
                raise PermissionError(str(self.home))
            return stat(path, *args, **kwargs)

        with patch.object(os, "stat", deny):
            for args in (("applications",), ("timeline", "show", "--json"), ("autopilot", "status")):
                message = self.invoke(*args, code=2)
                self.assertIn(".jobbird", message)
                self.assertNotIn(str(self.home), message)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_timeline_refuses_conflict_before_publishing_and_cleans_up(self):
        self.invoke("timeline", "record", "A1", "offer", "--date", "2024-01-01")
        folder = self.new / "autopilot"
        target = folder / "timeline.json"
        original = target.read_bytes()
        sync = os.fsync

        def conflict(fd):
            sync(fd)
            self.old.mkdir(mode=0o700, exist_ok=True)

        with patch.object(os, "fsync", conflict):
            self.refused("timeline", "record", "B2", "interview", "--date", "2024-01-02")
        self.assertEqual(list(folder.iterdir()), [target])
        self.assertEqual(target.read_bytes(), original)

    def test_manual_home_rename_preserves_duplicate_cooldown_and_private_records(self):
        self.assertEqual(json.loads(self.invoke("applications", "--json")), [])
        self.assertEqual(json.loads(self.invoke("timeline", "show", "--json"))["current"], [])
        self.assertFalse(self.new.exists())
        ledger.reserve(apply._folder(), URL, mode="manual")
        self.new.chmod(0o700)
        before = ledger.recent(apply._folder())
        self.invoke("timeline", "record", "A1", "offer", "--date", "2024-01-01")
        profile = profiles._folder("a" * 64)
        (profile / "sample").write_bytes(b"fictional profile")
        with plans._state(create=True) as db:
            db.execute("INSERT INTO plan VALUES(1,NULL,NULL,3,4,'sample')")
        self.new.rename(self.old)
        self.refused("applications", "--check", URL)
        self.assertFalse(self.new.exists())
        self.old.rename(self.new)
        self.assertEqual(plans.current(), (None, None, 3, 4, "sample"))
        self.assertEqual((profiles._folder("a" * 64) / "sample").read_bytes(), b"fictional profile")
        self.assertEqual(json.loads(self.invoke("timeline", "show", "--json"))["current"],
                         [dict(id="A1", stage="offer", channel="manual", date="2024-01-01")])
        self.assertIn("already recorded", self.invoke("applications", "--check", URL, code=2))
        self.assertIn("cooldown", self.invoke("applications", "--check", URL.replace("42", "43"), code=2))
        self.assertEqual(json.loads(self.invoke("applications", "--json")), before)
        self.assertFalse(self.old.exists())

    def test_local_history_conflicts_stop_discovery_and_manual_rename_preserves_seen(self):
        args = ("search", "--config", self.config, "--new", "--json")
        self.assertEqual([job["url"] for job in json.loads(self.invoke(*args))["jobs"]],
                         ["https://example.com/jobs/1"])
        old, new = self.work / ".jobbird", self.work / ".jobhawk"
        new.rename(old)
        prior = (old / "history.sqlite3").read_bytes()
        self.fetch.reset_mock()
        with patch("jobhawk.cli._find", side_effect=AssertionError("unexpected discovery")):
            self.refused(*args)
            self.refused("discover", self.cv, "--json")
            self.refused("watch", self.cv, "--once", "--json")
            self.assertFalse(new.exists())
            new.mkdir(mode=0o700)
            self.refused(*args)
            self.assertEqual(list(new.iterdir()), [])
            new.rmdir()
        self.fetch.assert_not_called()
        self.assertEqual((old / "history.sqlite3").read_bytes(), prior)
        old.rename(new)
        self.assertEqual(json.loads(self.invoke(*args))["jobs"], [])
        self.assertFalse(old.exists())

    def test_history_guard_rechecks_after_discovery_before_creating_state(self):
        def conflict(*args):
            (self.work / ".jobbird").mkdir()
            return {"jobs": [opening(1)]}

        self.fetch.side_effect = conflict
        self.refused("search", "--config", self.config, "--json")
        self.assertFalse((self.work / ".jobhawk").exists())
