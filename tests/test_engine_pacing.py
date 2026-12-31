"""Exercise the shared recurring limits with a controlled clock and fictional targets."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import patch

from jobhawk import engine
from test_apply import URL


START = 1_800_000_000
HOUR = 3600
DAY = HOUR * 24
SECOND = URL[:-1] + "0"
OTHER = SECOND.replace("fictional", "elsewhere")
EMAIL = "Recruiting+North@example.test"


class PacingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "shared"
        self.clock = self.enterContext(patch("time.time", return_value=START))

    def reserve(self, url=URL, *, folder=None, **kwargs):
        args = dict(kind="application", url=url, company=url.split("/")[3]) | kwargs
        return engine.reserve(folder or self.folder, **args)

    def outreach(self, url=URL, **kwargs):
        return self.reserve(url, kind="outreach", recipient=EMAIL, **kwargs)

    def test_only_enrollment_can_create_and_never_resets_lost_state(self):
        with self.assertRaises(engine.Blocked):
            self.reserve()
        with self.assertRaises(engine.Blocked):
            engine.finish(self.folder, "missing", "submitted")
        self.assertFalse(self.folder.exists())
        engine.initialize(self.folder)
        ticket = self.reserve()
        engine.finish(self.folder, ticket, "submitted")
        self.clock.return_value += 100 * DAY
        engine.initialize(self.folder)
        with self.assertRaises(engine.Blocked):
            self.reserve()
        path, = self.folder.glob("*.sqlite3")
        path.unlink()
        for operation in (self.reserve, lambda: engine.initialize(self.folder),
                          lambda: engine.finish(self.folder, ticket, "held")):
            with self.assertRaises(engine.Blocked):
                operation()
            self.assertFalse(path.exists())

    def test_missing_enrollment_marker_or_disappearing_database_never_gets_recreated(self):
        engine.initialize(self.folder)
        path, = self.folder.glob("*.sqlite3")
        marker = self.folder / "pacing.id"
        saved = marker.rename(self.root / "saved")
        for operation in (self.reserve, lambda: engine.initialize(self.folder)):
            with self.assertRaises(engine.Blocked):
                operation()
            self.assertFalse(marker.exists())
        saved.rename(marker)
        connect = sqlite3.connect

        def remove_then_open(*args, **kwargs):
            path.rename(self.root / "moved")
            return connect(*args, **kwargs)

        with patch("sqlite3.connect", side_effect=remove_then_open), self.assertRaises(engine.Blocked):
            self.reserve()
        self.assertFalse(path.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX file permissions")  # check-tests: allow POSIX chmod semantics
    def test_permission_change_after_open_prevents_ticket_and_rolls_back(self):
        engine.initialize(self.folder)
        path = self.folder / "pacing.id"

        def changed():
            path.chmod(0o644)
            return START

        self.clock.side_effect = changed
        with self.assertRaises(engine.Blocked):
            self.reserve()
        self.clock.side_effect = None
        path.chmod(0o600)
        engine.finish(self.folder, self.reserve(), "held")

    def test_cross_kind_limits_run_from_finish_and_respect_both_plans(self):
        engine.initialize(self.folder)
        ticket = self.reserve(hours=2, days=10)
        self.clock.return_value += 3 * HOUR
        with self.assertRaises(engine.Blocked):
            self.outreach(OTHER)
        engine.finish(self.folder, ticket, "submitted")
        self.clock.return_value += 2 * HOUR - 0.25
        with self.assertRaises(engine.Blocked):
            self.outreach(OTHER)
        self.clock.return_value += 0.25
        with self.assertRaises(engine.Blocked):
            self.outreach(OTHER, hours=3)
        ticket = self.outreach(OTHER)
        engine.finish(self.folder, ticket, "sent")
        self.clock.return_value += HOUR - 0.25
        with self.assertRaises(engine.Blocked):
            self.reserve(SECOND.replace("fictional", "third").replace("-89ab", "-89ac"))
        self.clock.return_value = START + 3 * HOUR + 10 * DAY - 0.25
        alias = SECOND.replace("fictional", "Fiction_al").replace("-89ab", "-89ad")
        with self.assertRaises(engine.Blocked):
            self.reserve(alias, kind="outreach", recipient="different@example.test")
        self.clock.return_value += 0.25
        with self.assertRaises(engine.Blocked):
            self.reserve(alias, days=11)
        engine.finish(self.folder, self.reserve(alias), "submitted")

    def test_pending_survives_restart_and_terminal_outcomes_never_free_keys(self):
        for status in ("sent", "uncertain", "held"):
            with self.subTest(status=status):
                self.folder = self.root / status
                engine.initialize(self.folder)
                ticket = self.outreach()
                self.clock.return_value += 400 * DAY
                engine.initialize(self.folder)
                with self.assertRaises(engine.Blocked):
                    self.reserve(OTHER)
                engine.finish(self.folder, ticket, status)
                with self.assertRaises(engine.Blocked):
                    engine.finish(self.folder, ticket, "sent")
                self.clock.return_value += HOUR - 0.25
                with self.assertRaises(engine.Blocked):
                    self.reserve(OTHER)
                self.clock.return_value += 400 * DAY
                with self.assertRaises(engine.Blocked):
                    self.reserve(URL.replace("fictional", "other"))
                with self.assertRaises(engine.Blocked):
                    self.reserve(OTHER, kind="outreach", recipient=EMAIL.swapcase())
                engine.finish(self.folder, self.reserve(OTHER), "submitted")
                data = b"".join(file.read_bytes().lower() for file in self.folder.iterdir())
                for private in (b"fictional", b"elsewhere", b"lever.co", b"example.test", b"recruiting"):
                    self.assertNotIn(private, data)

    def test_seven_days_from_outreach_and_one_hour_exactly(self):
        engine.initialize(self.folder)
        engine.finish(self.folder, self.outreach(), "sent")
        self.clock.return_value += HOUR
        engine.finish(self.folder, self.reserve(OTHER.replace("-89ab", "-89ac")), "submitted")
        self.clock.return_value = START + 7 * DAY - 0.25
        with self.assertRaises(engine.Blocked):
            self.reserve(SECOND)
        self.clock.return_value += 0.25
        engine.finish(self.folder, self.reserve(SECOND), "submitted")

    def test_one_day_keeps_the_shared_hour_and_permanent_duplicate_checks(self):
        engine.initialize(self.folder)
        engine.finish(self.folder, self.outreach(days=1), "sent")
        self.clock.return_value += HOUR - 1
        with self.assertRaisesRegex(engine.Blocked, "waiting period"):
            self.reserve(OTHER, days=1)
        self.clock.return_value = START + DAY - 1
        with self.assertRaisesRegex(engine.Blocked, "cooldown"):
            self.reserve(SECOND, days=1)
        self.clock.return_value += 1
        with self.assertRaisesRegex(engine.Blocked, "cooldown"):
            self.reserve(SECOND)
        with self.assertRaisesRegex(engine.Blocked, "already"):
            self.reserve(days=1)
        with self.assertRaisesRegex(engine.Blocked, "already"):
            self.outreach(OTHER, days=1)
        engine.finish(self.folder, self.reserve(SECOND, days=1), "submitted")

    def test_rollback_and_invalid_finish_leave_pending_action_intact(self):
        engine.initialize(self.folder)
        self.clock.return_value -= 1
        with self.assertRaises(engine.Blocked):
            self.reserve()
        self.clock.return_value = START + DAY
        ticket = self.reserve()
        for invalid, status in ((ticket, "sent"), (ticket, "unknown"), (ticket, None),
                                ("private", "submitted"), (None, "held")):
            with self.subTest(status=status), self.assertRaises(engine.Blocked):
                engine.finish(self.folder, invalid, status)
        self.clock.return_value -= 0.25
        with self.assertRaises(engine.Blocked):
            engine.finish(self.folder, ticket, "submitted")
        self.clock.return_value += DAY
        with self.assertRaises(engine.Blocked):
            self.reserve(OTHER)
        engine.finish(self.folder, ticket, "uncertain")
        self.clock.return_value -= DAY
        with self.assertRaises(engine.Blocked):
            self.reserve(OTHER)
        self.clock.return_value += 100 * DAY
        with self.assertRaises(engine.Blocked):
            self.outreach()
        ticket = self.outreach(OTHER)
        with self.assertRaises(engine.Blocked):
            engine.finish(self.folder, ticket, "submitted")
        engine.finish(self.folder, ticket, "sent")

    def test_wrong_targets_recipient_lists_and_unsafe_limits(self):
        engine.initialize(self.folder)
        for opts in ({"kind": "mail"}, {"company": "other"}, {"recipient": EMAIL},
                     {"kind": "outreach"}, {"url": URL + "/apply"}, {"url": URL + "?private"},
                     {"url": URL.replace("jobs.lever.co", "jobs.ashbyhq.com")},
                     *({"kind": "outreach", "recipient": bad} for bad in
                       ("bad", "a,b@example.test", EMAIL + "," + EMAIL, EMAIL + "\n", None, "a@" + "a" * 256)),
                     *({"hours": n} for n in (False, True, 0, -1, 1.5, "2", 10**12)),
                     *({"days": n} for n in (True, False, 0, -1, 1.0, 7.5, "7", 366, None))):
            with self.subTest(opts=opts), self.assertRaises(engine.Blocked) as stopped:
                self.reserve(**opts)
            self.assertNotIn("private", str(stopped.exception))
        engine.finish(self.folder, self.reserve(), "held")

    def test_refuse_corruption_truncation_replacement_and_missing_records(self):
        for damage in ("empty", "garbage", "oversize", "swapped", "schema", "deleted", "altered"):
            with self.subTest(damage=damage):
                self.folder = self.root / damage
                engine.initialize(self.folder)
                ticket = self.reserve()
                engine.finish(self.folder, ticket, "submitted")
                self.clock.return_value += DAY
                path, = self.folder.glob("*.sqlite3")
                if damage in ("empty", "garbage"):
                    path.write_bytes(b"" if damage == "empty" else b"private")
                elif damage == "oversize":
                    with path.open("r+b") as stream:
                        stream.truncate(32 * 1024 * 1024 + 1)
                elif damage == "swapped":
                    other = self.root / "fresh"
                    engine.initialize(other)
                    path.write_bytes((other / path.name).read_bytes())
                else:
                    with closing(sqlite3.connect(path)) as db, db:
                        db.execute({"schema": "PRAGMA user_version=999",
                                    "deleted": "DELETE FROM actions",
                                    "altered": "UPDATE actions SET hours=3"}[damage])
                for action in (lambda: self.reserve(OTHER), lambda: engine.initialize(self.folder),
                               lambda: engine.finish(self.folder, ticket, "held")):
                    with self.assertRaises(engine.Blocked) as stopped:
                        action()
                    self.assertNotIn("private", str(stopped.exception))

    @unittest.skipUnless(os.name == "posix", "POSIX links and modes")  # check-tests: allow POSIX link permissions only
    def test_refuse_symlinks_hardlinks_and_public_files(self):
        engine.initialize(self.folder)
        path, = self.folder.glob("*.sqlite3")
        self.assertEqual(self.folder.stat().st_mode & 0o077, 0)
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        alias = self.root / "alias"
        alias.symlink_to(self.folder, target_is_directory=True)
        with self.assertRaises(engine.Blocked):
            engine.initialize(alias)
        with self.assertRaises(engine.Blocked):
            self.reserve(folder=alias)
        private = self.root / "private"
        private.write_bytes(b"unchanged")
        for suffix in ("-journal", "-wal", "-shm"):
            linked = path.with_name(path.name + suffix)
            linked.symlink_to(private)
            with self.assertRaises(engine.Blocked):
                self.reserve()
            linked.unlink()
        self.assertEqual(private.read_bytes(), b"unchanged")
        path.chmod(0o644)
        with self.assertRaises(engine.Blocked):
            self.reserve()
        path.chmod(0o600)
        old = path.rename(self.root / "original")
        path.symlink_to(old)
        with self.assertRaises(engine.Blocked):
            self.reserve()
        path.unlink()
        path.hardlink_to(old)
        with self.assertRaises(engine.Blocked):
            self.reserve()

    def test_contender_waits_for_the_checked_write_and_observes_pending_ticket(self):
        engine.initialize(self.folder)
        locked, release, competing = Event(), Event(), Event()
        results = {}
        connect = sqlite3.connect

        def traced(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_trace_callback(lambda sql: competing.set() if sql.upper() == "BEGIN IMMEDIATE" else None)
            return db

        def hold_clock():
            locked.set()
            if not release.wait(10):
                raise TimeoutError("Writer was never released")
            return START

        def attempt(key, action):
            try:
                results[key] = action()
            except Exception as exc:
                results[key] = exc

        self.clock.side_effect = hold_clock
        writer = Thread(target=attempt, args=("writer", self.reserve), daemon=True)
        contender = Thread(target=attempt, args=("contender", lambda: self.outreach(OTHER)), daemon=True)
        writer.start()
        try:
            self.assertTrue(locked.wait(10), "Writer never sampled the clock under lock")
            with patch("sqlite3.connect", side_effect=traced):
                contender.start()
                self.assertTrue(competing.wait(10), "Contender never attempted BEGIN IMMEDIATE")
        finally:
            release.set()
            for thread in (writer, contender):
                if thread.ident is not None:
                    thread.join(10)
                    self.assertFalse(thread.is_alive(), "Reservation did not finish")
        self.assertIsInstance(results["writer"], str)
        self.assertIsInstance(results["contender"], engine.Blocked)
        self.clock.side_effect = None
        engine.finish(self.folder, results["writer"], "submitted")
