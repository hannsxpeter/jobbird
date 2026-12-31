"""Fictional public identifiers and isolated application journals only."""

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier, Event, Thread
import unittest
from unittest.mock import patch

from jobbird import ledger


UUID = "aa000000-11bb-22cc-33dd-000000000000"
LEVER = f"https://jobs.lever.co/North_Studio/{UUID}"
GREENHOUSE = "https://job-boards.greenhouse.io/NORTH-studio/jobs/42"
ASHBY = f"https://jobs.ashbyhq.com/NorthStudio/{UUID}"
WORKABLE = "https://apply.workable.com/northstudio/j/07ABC/"
WORKDAY = "https://north-studio.wd5.myworkdayjobs.com/en-US/External/job/City/Private-Title_R-42"
LINKEDIN = "https://www.linkedin.com/jobs/view/42/"
OTHER = "https://boards.greenhouse.io/East/jobs/43"
START = 1893456000  # 2030-01-01 UTC
DAY = 86400


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "private #1" / "applications"
        self.db = self.folder / "ledger.sqlite3"
        self.clock = self.enterContext(patch("time.time", return_value=START))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))

    def blocked(self, url, reason, company=None):
        with self.assertRaisesRegex(ledger.Blocked, reason):
            ledger.check(self.folder, url, company=company)
        for mode in ("auto", "review", "manual"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ledger.Blocked, reason):
                ledger.reserve(self.folder, url, mode=mode, days=1, company=company)

    def test_preflight_and_empty_history_do_not_create_storage(self):
        self.assertIsNone(ledger.check(self.folder, LEVER))
        self.assertEqual(ledger.recent(self.folder), [])
        with self.assertRaises(ledger.Blocked):
            ledger.confirm(self.folder, f"lever:{UUID}")
        self.assertEqual(list(self.root.iterdir()), [])
        self.folder.mkdir(parents=True)
        self.assertIsNone(ledger.check(self.folder, GREENHOUSE))
        self.assertEqual(ledger.recent(self.folder), [])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_preflight_never_recreates_database_that_disappears_before_open(self):
        ledger.reserve(self.folder, LEVER, mode="review")
        saved = self.folder / "saved.sqlite3"
        connect = sqlite3.connect

        def move_then_open(*args, **kwargs):
            self.db.rename(saved)
            return connect(*args, **kwargs)

        with patch("sqlite3.connect", side_effect=move_then_open):
            with self.assertRaisesRegex(ledger.Blocked, "journal"):
                ledger.check(self.folder, OTHER)
        self.assertEqual(list(self.folder.iterdir()), [saved])

    def test_first_read_recovers_interrupted_sqlite_write(self):
        # Spill dirty pages to disk, then exit without closing or committing.
        interrupt = """
import os, sqlite3
db = sqlite3.connect("file:ledger.sqlite3?mode=rw", uri=True)
db.execute("PRAGMA journal_mode=DELETE")
db.execute("PRAGMA synchronous=FULL")
db.execute("PRAGMA cache_size=1")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE applications SET job=zeroblob(262144)")
os._exit(0)
"""
        for first in ("check", "recent", "duplicate"):
            with self.subTest(first=first):
                folder = self.folder / first
                ledger.reserve(folder, LEVER, mode="auto")
                before = ledger.recent(folder)
                path = folder / "ledger.sqlite3"
                size = path.stat().st_size
                subprocess.run([sys.executable, "-I", "-S", "-c", interrupt], cwd=folder,
                               env={"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" else {},
                               check=True, timeout=10)
                self.assertTrue((folder / "ledger.sqlite3-journal").is_file())
                self.assertGreater(path.stat().st_size, size)
                if first == "check":
                    self.assertIsNone(ledger.check(folder, OTHER))
                elif first == "duplicate":
                    with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
                        ledger.check(folder, LEVER)
                self.assertEqual(ledger.recent(folder), before)
                with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                    ledger.check(folder, GREENHOUSE)

    def test_identity_and_permanent_duplicate_across_aliases_and_company_changes(self):
        for provider, job, url, alias in [
            ("lever", UUID, LEVER, f"https://JOBS.LEVER.CO:443/north_studio/{UUID.upper()}/apply/?ref=private"),
            ("greenhouse", "42", GREENHOUSE, "https://boards.greenhouse.io/embed/job_app?for=NorthStudio&token=042"),
            ("ashby", UUID, ASHBY, ASHBY.replace(UUID, UUID.upper()) + "/application#private"),
            ("workable", "07abc", WORKABLE, "https://apply.workable.com/North_Studio/j/07abc"),
            ("workday", "r-42", WORKDAY, "https://NORTH-studio.myworkdayjobs.com/jobs/job/Changed_r-42/"),
            ("linkedin", "42", LINKEDIN, "https://ca.linkedin.com/jobs/view/changed-042/?tracking=private"),
        ]:
            with self.subTest(provider=provider):
                company = "North-Studio" if provider == "linkedin" else "another-name"
                self.assertEqual(ledger.identity(url, company), (provider, job, "northstudio"))
                self.assertEqual(ledger.identity(alias, company), (provider, job, "northstudio"))
                ledger.reserve(self.folder, url, mode="manual", company=company)
                self.clock.return_value += 366 * DAY
                self.blocked(alias, "already recorded", "different")
                row, = ledger.recent(self.folder, limit=1)
                self.assertEqual((row["provider"], row["job"], row["company"], row["status"]),
                                 (provider, job, "northstudio", "confirmed"))

    def test_workday_requisition_is_tenant_scoped_and_title_independent(self):
        ledger.reserve(self.folder, WORKDAY, mode="manual")
        self.blocked("https://northstudio.wd2.myworkdayjobs.com/job/R-42", "already recorded")
        self.assertIsNone(ledger.check(self.folder, WORKDAY.replace("north-studio", "east")))
        for suffix, job in [("Private-Title_JR123", "jr123"), ("123", "123"), ("Name_R42", "r42")]:
            self.assertEqual(ledger.identity("https://east.myworkdayjobs.com/job/" + suffix), ("workday", job, "east"))

    def test_no_titles_tracking_or_private_input_written_or_returned(self):
        url = WORKDAY + "?token=private-key&contact=person@example.test#private-fragment"
        ledger.reserve(self.folder, url, mode="manual", company="West")
        self.assertEqual(json.loads(json.dumps(ledger.recent(self.folder))), [{
            "time": "2030-01-01 00:00:00 UTC", "next_allowed": "2030-01-08 00:00:00 UTC",
            "provider": "workday", "company": "northstudio", "job": "r-42",
            "mode": "manual", "status": "confirmed",
        }])
        self.assertEqual(list(self.folder.iterdir()), [self.db])
        data = self.db.read_bytes().lower()
        for secret in (b"https", b"myworkdayjobs", b"private", b"person", b"example.test", b"city"):
            self.assertNotIn(secret, data)
        if os.name == "posix":
            self.assertEqual(self.folder.stat().st_mode & 0o077, 0)
            self.assertEqual(self.db.stat().st_mode & 0o077, 0)

    def test_interrupted_send_reopens_unconfirmed_and_only_receipt_changes_status(self):
        identifier = ledger.reserve(self.folder, LEVER, mode="review")
        self.assertEqual(identifier, f"lever:{UUID}")
        second = ledger.reserve(self.folder, OTHER, mode="auto", days=365)
        rows = [
            {"time": "2030-01-01 00:00:00 UTC", "next_allowed": "2031-01-01 00:00:00 UTC",
             "provider": "greenhouse", "company": "east", "job": "43", "mode": "auto", "status": "unconfirmed"},
            {"time": "2030-01-01 00:00:00 UTC", "next_allowed": "2030-01-08 00:00:00 UTC",
             "provider": "lever", "company": "northstudio", "job": UUID, "mode": "review", "status": "unconfirmed"},
        ]
        self.assertEqual(ledger.recent(self.folder), rows)
        self.assertEqual(ledger.recent(self.folder, 1), rows[:1])
        self.blocked(LEVER, "already recorded")
        self.blocked(GREENHOUSE, "cooldown")
        with self.assertRaises(ledger.Blocked):
            ledger.confirm(self.folder, "greenhouse:99")
        self.assertEqual(ledger.recent(self.folder), rows)
        self.clock.return_value += DAY
        self.assertIsNone(ledger.confirm(self.folder, second))
        rows[0].update(status="confirmed", time="2030-01-02 00:00:00 UTC",
                       next_allowed="2031-01-02 00:00:00 UTC")
        self.assertEqual(ledger.recent(self.folder), rows)
        self.blocked(OTHER, "already recorded")
        self.blocked(OTHER.replace("43", "44"), "cooldown")

    def test_full_cooldown_from_first_confirmation_until_exact_boundary(self):
        identifier = ledger.reserve(self.folder, LEVER, mode="auto", days=1)
        self.clock.return_value += 90.25
        ledger.confirm(self.folder, identifier)
        expected = [{
            "time": "2030-01-01 00:01:30.250000 UTC", "next_allowed": "2030-01-02 00:01:30.250000 UTC",
            "provider": "lever", "company": "northstudio", "job": UUID, "mode": "auto", "status": "confirmed",
        }]
        self.assertEqual(ledger.recent(self.folder), expected)
        self.clock.return_value = START + DAY
        self.blocked(GREENHOUSE, "cooldown")
        self.assertIsNone(ledger.confirm(self.folder, identifier))
        self.assertEqual(ledger.recent(self.folder), expected)
        self.clock.return_value += 90
        self.blocked(GREENHOUSE, "cooldown")
        self.clock.return_value += 0.25
        self.assertIsNone(ledger.check(self.folder, GREENHOUSE))
        self.blocked(LEVER, "already recorded")

    def test_clock_reversal_at_confirmation_never_shortens_cooldown(self):
        identifier = ledger.reserve(self.folder, LEVER, mode="review", days=3)
        before = ledger.recent(self.folder)
        self.clock.return_value -= DAY
        ledger.confirm(self.folder, identifier)
        before[0]["status"] = "confirmed"
        self.assertEqual(ledger.recent(self.folder), before)

    def test_original_deadline_persists_until_boundary_and_duplicate_never_expires(self):
        ledger.reserve(self.folder, LEVER, mode="auto", days=14, company="west")
        self.clock.return_value += 14 * DAY - 1
        self.blocked(LEVER, "already recorded", "another")
        for url in (GREENHOUSE, ASHBY, WORKABLE, WORKDAY):
            self.blocked(url, "cooldown.*2030-01-15 00:00:00 UTC", "different")
        self.blocked(OTHER, "cooldown", "WEST")
        self.blocked(OTHER.replace("East", "West"), "cooldown")
        self.clock.return_value += 1
        self.assertIsNone(ledger.check(self.folder, GREENHOUSE))
        self.assertIsNone(ledger.check(self.folder, OTHER, company="west"))
        ledger.reserve(self.folder, GREENHOUSE, mode="manual", days=1)
        self.blocked(LEVER, "already recorded")
        self.blocked(WORKDAY, "cooldown.*2030-01-16 00:00:00 UTC")
        self.clock.return_value += DAY
        self.assertIsNone(ledger.check(self.folder, WORKDAY))
        self.blocked(GREENHOUSE, "already recorded")

    def test_both_directions_of_alias_use_and_latest_applicable_deadline(self):
        ledger.reserve(self.folder, LEVER, mode="manual", company="West-Labs")
        ledger.reserve(self.folder, OTHER, mode="manual", days=10)
        self.blocked(LINKEDIN, "cooldown", "west_labs")
        self.blocked(LINKEDIN, "cooldown", "NORTH-STUDIO")
        self.blocked(WORKABLE, "cooldown.*2030-01-11 00:00:00 UTC", "east")
        self.blocked(OTHER.replace("43", "44"), "cooldown.*2030-01-11 00:00:00 UTC", "WESTLABS")

    def test_legacy_marker_blocks_even_manual_and_is_never_replaced(self):
        self.folder.mkdir(parents=True)
        marker = self.folder / (sha256(LEVER.lower().encode("ascii")).hexdigest() + ".attempt")
        marker.write_bytes(b"")
        self.blocked(LEVER.replace(UUID, UUID.upper()) + "/apply?ref=private", "already recorded", "different")
        self.assertEqual(list(self.folder.iterdir()), [marker])
        self.assertIsNone(ledger.check(self.folder, OTHER))
        ledger.reserve(self.folder, OTHER, mode="manual")
        self.blocked(LEVER, "already recorded")
        self.assertEqual(marker.read_bytes(), b"")

    def test_legacy_marker_appearing_during_insert_aborts_even_manual(self):
        ledger.reserve(self.folder, OTHER, mode="review")
        before = ledger.recent(self.folder)
        marker = self.folder / (sha256(LEVER.lower().encode("ascii")).hexdigest() + ".attempt")
        connect = sqlite3.connect

        class LegacyRace(sqlite3.Connection):
            def execute(self, sql, *args):
                cursor = super().execute(sql, *args)
                if sql.startswith("INSERT INTO applications"):
                    marker.touch(exist_ok=False)
                return cursor

        with patch("sqlite3.connect", lambda *a, **kw: connect(*a, factory=LegacyRace, **kw)):
            with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
                ledger.reserve(self.folder, LEVER, mode="manual")
        self.assertEqual(marker.read_bytes(), b"")
        self.assertEqual(ledger.recent(self.folder), before)

    def test_failed_commit_cannot_authorize_send_or_erase_unconfirmed_state(self):
        identifier = ledger.reserve(self.folder, LEVER, mode="auto")
        before = ledger.recent(self.folder)
        connect = sqlite3.connect

        class FailedCommit(sqlite3.Connection):
            def __exit__(self, *args):
                raise sqlite3.OperationalError("private")

        with patch("sqlite3.connect", lambda *a, **kw: connect(*a, factory=FailedCommit, **kw)):
            with self.assertRaisesRegex(ledger.Blocked, "journal"):
                ledger.reserve(self.folder, OTHER, mode="review")
            with self.assertRaisesRegex(ledger.Blocked, "journal"):
                ledger.confirm(self.folder, identifier)
        self.assertEqual(ledger.recent(self.folder), before)
        self.assertIsNone(ledger.check(self.folder, OTHER))
        self.blocked(LEVER, "already recorded")

    def test_unrepresentable_deadline_does_not_poison_the_journal(self):
        identifier = ledger.reserve(self.folder, LEVER, mode="review")
        before = ledger.recent(self.folder)
        self.clock.return_value = 253402300799  # Last UTC second in year 9999.
        with self.assertRaisesRegex(ledger.Blocked, "journal"):
            ledger.reserve(self.folder, OTHER, mode="manual")
        self.assertEqual(ledger.recent(self.folder), before)
        with self.assertRaisesRegex(ledger.Blocked, "journal"):
            ledger.confirm(self.folder, identifier)
        self.assertEqual(ledger.recent(self.folder), before)

    def test_invalid_inputs_are_refused_before_any_write(self):
        for url in (
            "http://example.test/private", "https://example.test/jobs/123",
            "https://www.linkedin.com/posts/private", LINKEDIN,
            "https://apply.workable.com/j/ABC123", "https://other.workable.com/sun/j/ABC123",
            "https://apply.workable.com/sun/j/private", "https://myworkdayjobs.com/job/R42",
            "https://sun.extra.myworkdayjobs.com/job/R42", "https://sun.myworkdayjobs.com/job/Private",
            "https://sun.myworkdayjobs.com/job/Private2", WORKDAY + "/apply",
            "https://jobs.eu.lever.co/north/" + UUID, "https://jobs.smartrecruiters.com/north/42",
        ):
            with self.subTest(url=url):
                self.invalid(url, None)
        for company in ("", "a" * 101, "private@example.test", "private\n", "555-1234", "~", True, 1):
            self.invalid(LEVER, company)
            self.invalid(LINKEDIN, company)
        for days in (False, True, 0, -1, 366, 1.5, "7", None):
            with self.subTest(days=days), self.assertRaises(ValueError):
                ledger.reserve(self.folder, LEVER, mode="auto", days=days)
        for mode in ("", "AUTO", "send", None, [], 1):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                ledger.reserve(self.folder, LEVER, mode=mode)
        for limit in (False, True, 0, -1, 101, 1.5, "20", None):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                ledger.recent(self.folder, limit)
        self.assertEqual(list(self.root.iterdir()), [])

    def invalid(self, url, company):
        for function, args, kwargs in [
            (ledger.identity, (url,), {}), (ledger.check, (self.folder, url), {}),
            (ledger.reserve, (self.folder, url), {"mode": "manual"}),
        ]:
            with self.subTest(function=function.__name__, company=company):
                with self.assertRaises(ValueError) as exc:
                    function(*args, company=company, **kwargs)
                self.assertNotIn("private", str(exc.exception).lower())

    def assert_unavailable(self):
        for function, args, kwargs in [
            (ledger.recent, (), {}), (ledger.check, (OTHER,), {}),
            (ledger.reserve, (OTHER,), {"mode": "manual"}), (ledger.confirm, (f"lever:{UUID}",), {}),
        ]:
            with self.subTest(function=function.__name__):
                with self.assertRaises(ledger.Blocked) as exc:
                    function(self.folder, *args, **kwargs)
                self.assertNotIn("private", str(exc.exception).lower())

    def test_corrupt_or_empty_file_never_reinitialized(self):
        self.folder.mkdir(parents=True)
        for data in (b"", b"private corrupt data"):
            self.db.write_bytes(data)
            self.assert_unavailable()
            self.assertEqual(self.db.read_bytes(), data)

    def test_orphaned_journal_and_oversized_database_stop_before_open(self):
        self.folder.mkdir(parents=True)
        orphan = self.folder / "ledger.sqlite3-journal"
        orphan.write_bytes(b"private")
        with patch("sqlite3.connect", side_effect=AssertionError("Opened stale storage")):
            self.assert_unavailable()
            self.assertEqual(list(self.folder.iterdir()), [orphan])
            self.folder = self.root / "oversized"
            self.folder.mkdir()
            with (self.folder / "ledger.sqlite3").open("xb") as stream:
                stream.truncate(32 * 1024 * 1024 + 1)
            self.assert_unavailable()

    def test_a_full_journal_never_accepts_an_attempt_that_would_make_it_unreadable(self):
        ledger.reserve(self.folder, LEVER, mode="review")
        size = self.db.stat().st_size
        with patch.object(ledger, "_MAX_BYTES", size):
            # Force the first page split under a small quota.
            for index in range(1 + size // 180):
                slug = "a" * 90 + str(index)
                url = f"https://boards.greenhouse.io/{slug}/jobs/{index}"
                before = ledger.recent(self.folder)
                try:
                    ledger.reserve(self.folder, url, mode="manual", company="b" * 90 + str(index))
                except ledger.Blocked:
                    self.assertEqual(ledger.recent(self.folder), before)
                    self.assertIsNone(ledger.check(self.folder, url))
                    self.blocked(LEVER, "already recorded")
                    break
                self.assertLessEqual(self.db.stat().st_size, size)
            else:
                self.fail("Expected page growth to hit the journal quota")

    def test_incompatible_schema_and_invalid_records_are_never_read_or_repaired(self):
        for index, statement in enumerate((
            "PRAGMA user_version = 2",
            "DROP TABLE applications",
            "CREATE TRIGGER stale AFTER INSERT ON applications BEGIN DELETE FROM applications; END",
            "UPDATE applications SET company='private@example.test'",
            "UPDATE applications SET next_allowed=0",
            "UPDATE applications SET status='private'",
            "UPDATE applications SET job='private'",
            "UPDATE applications SET alias='west' || char(0) || 'private'",
            "UPDATE applications SET company=X'ABCDEF'",
        )):
            with self.subTest(statement=statement):
                self.folder = self.root / str(index)
                self.db = self.folder / "ledger.sqlite3"
                ledger.reserve(self.folder, LEVER, mode="auto")
                with closing(sqlite3.connect(self.db)) as db, db:
                    db.execute("PRAGMA ignore_check_constraints=ON")
                    db.execute(statement)
                before = self.db.read_bytes()
                self.assert_unavailable()
                self.assertEqual(self.db.read_bytes(), before)

    def test_unreadable_storage_and_marker_errors_block_safely(self):
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        self.folder.write_bytes(b"private")
        self.assert_unavailable()
        self.assertEqual(self.folder.read_bytes(), b"private")
        with patch.object(Path, "lstat", side_effect=PermissionError("private")):
            self.blocked(LEVER, "journal")

    @unittest.skipUnless(os.name == "posix", "Directory fsync requires POSIX")  # check-tests: allow POSIX-only fsync branch runs on Linux and macOS
    def test_failed_directory_sync_stops_before_first_reservation(self):
        with patch("os.fsync", side_effect=OSError("private")):
            with self.assertRaisesRegex(ledger.Blocked, "journal"):
                ledger.reserve(self.folder, LEVER, mode="auto")
        self.assertEqual(ledger.recent(self.folder), [])
        self.assertIsNone(ledger.check(self.folder, LEVER))

    def test_simultaneous_first_use_never_replaces_another_commit(self):
        ready = Barrier(2, timeout=5)
        link = os.link
        results = {}

        def publish(source, destination):
            ready.wait()
            link(source, destination)

        def write(url):
            try:
                results[url] = ledger.reserve(self.folder, url, mode="manual")
            except Exception as exc:
                results[url] = exc

        with patch("os.link", side_effect=publish):
            writer = Thread(target=write, args=(LEVER,))
            writer.start()
            try:
                write(OTHER)
            finally:
                writer.join(10)
            self.assertFalse(writer.is_alive(), "Concurrent journal initializer did not exit")
        self.assertEqual(results, {LEVER: f"lever:{UUID}", OTHER: "greenhouse:43"})
        self.assertEqual(list(self.folder.iterdir()), [self.db])
        self.blocked(LEVER, "already recorded")
        self.blocked(OTHER, "already recorded")

    def test_concurrent_reservations_recheck_after_writer_commits(self):
        # Hold the first writer after INSERT while a second tries to acquire the lock.
        for contender, reason in [(LEVER, "already recorded"), (GREENHOUSE, "cooldown")]:
            with self.subTest(contender=contender):
                folder = self.folder / reason
                inserted, competing = Event(), Event()
                connect = sqlite3.connect

                class Gate(sqlite3.Connection):
                    def execute(self, sql, *args):
                        if sql.startswith("BEGIN IMMEDIATE") and inserted.is_set():
                            competing.set()
                        cursor = super().execute(sql, *args)
                        if sql.startswith("INSERT INTO applications") and not inserted.is_set():
                            inserted.set()
                            if not competing.wait(5):
                                raise AssertionError("Second writer did not try to acquire the lock")
                        return cursor

                results = {}

                def reserve(url, mode):
                    try:
                        results[mode] = ledger.reserve(folder, url, mode=mode)
                    except Exception as exc:
                        results[mode] = exc

                with patch("sqlite3.connect", lambda *a, **kw: connect(*a, factory=Gate, **kw)):
                    writer = Thread(target=reserve, args=(LEVER, "auto"))
                    writer.start()
                    try:
                        self.assertTrue(inserted.wait(5), "First writer did not insert")
                        self.assertIsNone(ledger.check(folder, contender))
                        reserve(contender, "manual")
                    finally:
                        competing.set()
                        writer.join(10)
                    self.assertFalse(writer.is_alive(), "First writer did not exit")
                self.assertEqual(results["auto"], f"lever:{UUID}")
                self.assertIsInstance(results["manual"], ledger.Blocked)
                self.assertRegex(str(results["manual"]), reason)
                self.assertEqual(ledger.recent(folder), [{
                    "time": "2030-01-01 00:00:00 UTC", "next_allowed": "2030-01-08 00:00:00 UTC",
                    "provider": "lever", "company": "northstudio", "job": UUID,
                    "mode": "auto", "status": "unconfirmed",
                }])
