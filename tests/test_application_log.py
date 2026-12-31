"""Offline Markdown imports, employer guards and fictional browser handoffs."""

from contextlib import closing, nullcontext, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

from jobhawk import application_log, apply, approval, cli, ledger
from test_approval import CONTACTS, FILE, FILL, STATE, SUBMIT, Terminal, URL
from test_ledger import ASHBY, DAY, GREENHOUSE, LEVER, OTHER, UUID


HEADER = """# Application log

Local notes.

| Date | Company and role | Route | Package confidence | Interview odds | Result | Likely reason | Change next time |
| :--- | --- | --- | --- | --- | --- | --- | --- |
"""
WEB = "https://www.fictional.example/careers/engineer"
MAIL = "https://mail.google.com/mail/u/0/#sent/private"
TODAY = "2030-01-01"
NOW = datetime(2030, 1, 1, 12).timestamp()
BOUND = datetime(2030, 1, 2).timestamp()
GUEST = "https://job-boards.greenhouse.io/sun/jobs/42"


def row(url=GREENHOUSE, result="Submitted once.", *, name="Fictional Labs, Sample Role, Team", day=TODAY):
    route = f"Text [Direct application]({url})" if url else "By email"
    return f"| {day} | {name} | {route} | 97% | 32% | {result} | private notes | private |\n"


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).replace(tzinfo=None).isoformat(" ") + " UTC"


class ApplicationLog(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.clock = self.enterContext(patch("time.time", return_value=NOW))
        self.folder = apply._folder()
        self.db = self.folder / "ledger.sqlite3"
        self.source = self.root / "notes" / "private log.md"
        self.source.parent.mkdir()
        self.source.parent.chmod(0o755)
        self.write()

    def write(self, *rows):
        self.source.write_text(HEADER + "".join(rows), encoding="utf-8")
        self.source.chmod(0o644)

    def command(self, *args, code=0, answers=""):
        output = Terminal()
        with redirect_stdout(output), redirect_stderr(StringIO()), patch("sys.stdin", Terminal(answers)):
            actual = cli.main(["applications", *map(str, args)])
        self.assertEqual(actual, code, output.getvalue())
        return output.getvalue()

    def sync(self, *args, code=0, path=None):
        data = self.command("--sync-log", path or self.source, "--json", *args, code=code)
        for private in ("private", "fictional", "http", "sample role", "email", str(self.root)):
            self.assertNotIn(private, data.lower())
        return json.loads(data)

    def test_explicit_non_submission_clauses_skip_without_clearing_contradictions(self):
        negatives = ["No submission. Previous contact was separate.", "Screened, not submitted. Closed.",
                     "RFP and addenda read, not submitted. Deadline next week.",
                     "Company route under assessment, no submission"]
        self.write(*(row(result=text) for text in negatives))
        self.assertEqual(self.sync()["rows"]["skipped"], [7, 8, 9, 10])
        self.assertEqual(ledger.recent(self.folder), [])

    def test_conflicting_or_uncertain_attempts_still_block(self):
        for result in ("Submitted once, no submission", "No submission. Applied later.",
                       "No submission. Rejected at screening.", "No submission. Not sure.",
                       "Screened, not submitted. Sent once.", "Not submitted. Submitted once later.",
                       "Applied, uncertain", "Sent once. Application not sent.", "Sent once. Delivery failed.",
                       "Sent once. Reply drafted, not sent. Original send failed."):
            with self.subTest(result=result):
                self.write(row(result=result))
                self.assertEqual(self.sync("--dry-run", code=2)["rows"], [7])

    def test_negative_aggregate_still_rejects_individual_attempts(self):
        summary = ("12 distinct postings reviewed, including the existing senior submission. "
                   "No additional application or outreach sent.")
        self.write(row(result=summary), row(result="27 postings reviewed. No applications sent."))
        self.assertEqual(self.sync()["rows"]["skipped"], [7, 8])
        self.assertEqual(ledger.recent(self.folder), [])
        for outcome in ("Submitted once.", "Sent once."):
            with self.subTest(outcome=outcome):
                self.write(row(result=f"{summary} {outcome}"))
                self.assertEqual(self.sync("--dry-run", code=2)["rows"], [7])

    def test_aggregate_cannot_hide_contradictory_confirmation(self):
        self.sync()
        for suffix in ("No submission. Submission confirmed.", "No submission. Confirmed.",
                       "Not submitted. Application confirmed."):
            with self.subTest(suffix=suffix):
                self.write(row(result="12 distinct postings reviewed. " + suffix))
                self.assertEqual(self.sync("--dry-run", code=2)["rows"], [7])
                with self.assertRaises(ledger.Blocked):
                    ledger.check(self.folder, GREENHOUSE)

    def test_confirmed_aggregate_cannot_deny_submission(self):
        for result in ("Four confirmed submissions. Not submitted.",
                       "18 additional submissions confirmed. No submission.",
                       "Two confirmed submissions. No application sent."):
            with self.subTest(result=result):
                self.write(row(result=result))
                self.assertEqual(self.sync("--dry-run", code=2)["rows"], [7])

    def test_confirmed_aggregate_can_exclude_only_additional_activity(self):
        summary = "Four confirmed submissions. No additional applications sent."
        self.write(row(result=summary),
                   row(result="18 additional submissions confirmed. No additional application or outreach sent."))
        self.assertEqual(self.sync()["rows"], dict(imported=[], reconciled=[], unchanged=[], skipped=[7, 8]))
        self.assertEqual(ledger.recent(self.folder), [])
        for denial in ("No applications sent.", "Not submitted.", "No submission."):
            with self.subTest(denial=denial):
                self.write(row(result=f"{summary} {denial}"))
                self.assertEqual(self.sync("--dry-run", code=2)["rows"], [7])

    def test_one_row_cannot_assign_two_board_slugs_to_one_job(self):
        for title, route in ((GUEST, GREENHOUSE), (GREENHOUSE, GUEST)):
            with self.subTest(title=title):
                self.write(row(route, name=f"[Fictional Labs, Sample Role](<{title}>)"))
                self.assertEqual(self.sync(code=2)["rows"], [7])

    def test_tooltip_is_never_a_posting_destination(self):
        self.command("--reserve-browser", LEVER, "--company", "fictional-labs")
        self.write(row(None, name=f'[Fictional Labs, Sample Role](notes.md "See <{LEVER}>")'))
        self.sync()
        self.assertEqual(sorted((r["provider"], r["status"]) for r in ledger.recent(self.folder)),
                         [("lever", "unconfirmed"), ("role", "confirmed")])
        for text in (GREENHOUSE, f"<{GREENHOUSE}>", f"[Role]({GREENHOUSE})",
                     f'[Role](<{GREENHOUSE}> "See <{LEVER}>")'):
            with self.subTest(text=text):
                entries, _ = application_log.parse(HEADER + row(None).replace("By email", text))
                self.assertEqual(entries[0].urls, (GREENHOUSE,))

    def test_ambiguous_parentheses_cannot_confirm_a_shorter_url(self):
        self.command("--reserve-browser", WEB, "--company", "fictional-labs")
        before = ledger.recent(self.folder)
        for link in (f"[Sample Role](<{WEB}(lead)>)", f"[Sample Role]({WEB}(lead))", WEB + "(lead)"):
            with self.subTest(link=link):
                self.write(row(None, name=f"Fictional Labs, {link}"))
                self.assertEqual(self.sync(code=2)["rows"], [7])
                self.assertEqual(ledger.recent(self.folder), before)

    def test_new_alias_is_reconciled_once_even_on_stale_observation(self):
        self.write(row(LEVER, "Sent once.", name="North Studio, Role"))
        self.sync()
        for day, slug in ((TODAY, "newlabs"), ("2029-01-01", "oldlabs")):
            with self.subTest(day=day):
                ledger.check(self.folder, OTHER, company=slug)
                self.write(row(LEVER, "Sent once.", name=f"{slug}, Role", day=day))
                change = dict(imported=[], reconciled=[7], unchanged=[], skipped=[])
                self.assertEqual(self.sync("--dry-run")["rows"], change)
                self.assertEqual(self.sync()["rows"], change)
                with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                    ledger.check(self.folder, OTHER, company=slug)
                self.assertEqual(self.sync()["rows"], dict(change, reconciled=[], unchanged=[7]))

    def test_later_browser_receipt_and_email_keep_the_same_wait_in_either_order(self):
        receipt = row(None, name=f"[Fictional Labs, Sample Role](<{LEVER}>)")
        email = row(LEVER, "Sent once.")
        for index, items in enumerate(((receipt, email), (email, receipt))):
            with self.subTest(order=index):
                folder = self.root / str(index)
                self.clock.return_value = NOW - 10 * DAY
                ledger.reserve(folder, LEVER, mode="browser", company="fictional-labs", days=1)
                self.clock.return_value = NOW
                self.write(*items)
                ledger.sync_log(folder, self.source, days=7)
                self.write(*reversed(items))
                ledger.sync_log(folder, self.source, days=365)
                record, = ledger.recent(folder)
                self.assertEqual((record["status"], record["time"], record["next_allowed"]),
                                 ("confirmed", TODAY, utc(BOUND + 7 * DAY)))
                self.clock.return_value = BOUND + 7 * DAY - 1
                with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                    ledger.check(folder, ASHBY)
                self.clock.return_value += 1
                ledger.check(folder, ASHBY)

    def test_later_browser_receipt_alone_keeps_the_reserved_duration(self):
        self.clock.return_value = NOW - 10 * DAY
        ledger.reserve(self.folder, LEVER, mode="browser", company="fictional-labs", days=1)
        self.clock.return_value = NOW
        self.write(row(LEVER))
        self.sync("--cooldown-days", 7)
        self.assertEqual(self.sync("--cooldown-days", 365)["rows"]["unchanged"], [7])
        record, = ledger.recent(self.folder)
        self.assertEqual((record["status"], record["time"], record["next_allowed"]),
                         ("confirmed", TODAY, utc(BOUND + DAY)))
        self.clock.return_value = BOUND + DAY
        ledger.check(self.folder, ASHBY)

    def test_email_wait_is_independent_across_separate_receipt_and_email_syncs(self):
        receipt, email = (row(LEVER), 3), (row(LEVER, "Sent once."), 7)
        for index, order in enumerate(((receipt, email), (email, receipt))):
            with self.subTest(order=index):
                folder = self.root / str(index)
                self.clock.return_value = NOW - 10 * DAY
                ledger.reserve(folder, LEVER, mode="browser", company="fictional-labs", days=1)
                self.clock.return_value = NOW
                for item, days in order:
                    self.write(item)
                    ledger.sync_log(folder, self.source, days=days)
                self.write(email[0], receipt[0])
                replay = ledger.sync_log(folder, self.source, days=365)
                self.assertEqual(replay["rows"]["unchanged"], [7, 8])
                record, = ledger.recent(folder)
                self.assertEqual((record["status"], record["next_allowed"]), ("confirmed", utc(BOUND + 7 * DAY)))

    def test_same_day_browser_email_does_not_retime_the_reservation_on_replay(self):
        ledger.reserve(self.folder, LEVER, mode="browser", company="fictional-labs", days=1)
        exact = ledger.recent(self.folder)
        email = row(LEVER, "Sent once.")
        self.write(email)
        self.sync("--cooldown-days", 7)
        self.assertEqual(ledger.recent(self.folder), exact)
        self.write(row(LEVER), email)
        self.sync("--cooldown-days", 7)
        self.assertEqual(ledger.recent(self.folder)[0]["next_allowed"], utc(BOUND + DAY))

    def test_title_link_does_not_turn_uncertain_evidence_into_a_browser_receipt(self):
        self.sync()
        self.command("--reserve-browser", LEVER, "--company", "fictional-labs")
        before = ledger.recent(self.folder)
        title = f"[Fictional Labs, Sample Role]({LEVER})"
        for qualifier in ("not yet confirmed", "confirmation not yet received", "without a receipt",
                          "receipt pending", "waiting on a response"):
            with self.subTest(qualifier=qualifier):
                self.write(row(None, f"Submitted once, {qualifier}.", name=title))
                self.assertEqual(ledger.recent(self.folder), before)
        self.write(row(None, "Submitted once. Confirmation received.", name=title))
        self.assertEqual(ledger.recent(self.folder)[0]["status"], "confirmed")

    def test_all_public_markdown_destinations_participate_in_identity_checks(self):
        self.sync()
        self.command("--reserve-browser", LEVER, "--company", "fictional-labs")
        before = ledger.recent(self.folder)
        for link in (f"<{GREENHOUSE}>", f"  <{GREENHOUSE}>  ", f" {GREENHOUSE} ",
                     f"<{GREENHOUSE}> \"Other job\"", "<https://jobs.lever.co/bad>"):
            with self.subTest(link=link):
                self.write(row(None, name=f"[Fictional Labs]({link}), [Sample Role]({LEVER})"))
                self.assertEqual(self.sync(code=2)["rows"], [7])
                with self.assertRaises(ledger.Blocked):
                    ledger.check(self.folder, OTHER)
        self.write(row(None, name=f"[Other Labs, Sample Role](<{OTHER}>)"))
        with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
            ledger.check(self.folder, OTHER)
        self.assertIn(before[0], ledger.recent(self.folder))

    def test_new_public_job_outcome_is_local_to_the_newest_date(self):
        old = row(None, day="2029-01-01", name=f"[Fictional Labs, Sample Role]({GREENHOUSE})")
        for status, result in (("sent", "Sent once."), ("unconfirmed", "Submitted once, no receipt.")):
            new = row(GREENHOUSE, result)
            for index, items in enumerate(((old, new), (new, old))):
                with self.subTest(status=status, order=index):
                    folder = self.root / f"{status}{index}"
                    self.write(*items)
                    ledger.sync_log(folder, self.source)
                    self.write(*reversed(items))
                    self.assertEqual(ledger.recent(folder), [
                        dict(provider="greenhouse", job="42", company="northstudio", mode="log",
                             status=status, time=TODAY, precision="date", next_allowed=utc(BOUND + 7 * DAY))])

    def test_new_day_uses_new_policy_and_preserves_only_actual_prior_deadlines(self):
        new = row(None, "Sent once.", name=f"[Fictional Labs, Sample Role]({LEVER})")
        for index, (date, first, second, expected) in enumerate((
                ("2029-01-01", 1, 7, BOUND + 7 * DAY),
                ("2029-01-01", 30, 1, BOUND + DAY),
                ("2029-12-31", 30, 1, datetime(2030, 1, 1).timestamp() + 30 * DAY))):
            with self.subTest(date=date, first=first, second=second):
                folder = self.root / str(index)
                self.clock.return_value = NOW
                old = row(LEVER, day=date)
                self.write(old)
                ledger.sync_log(folder, self.source, days=first)
                self.write(old, new)
                ledger.sync_log(folder, self.source, days=second)
                self.write(new, old)
                ledger.sync_log(folder, self.source, days=365)
                record, = ledger.recent(folder)
                self.assertEqual((record["time"], record["next_allowed"]), (TODAY, utc(expected)))
                self.clock.return_value = expected - 1
                with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                    ledger.check(folder, OTHER, company="fictional-labs")
                self.clock.return_value = expected
                ledger.check(folder, OTHER, company="fictional-labs")

    def test_all_names_on_one_public_job_survive_reordering_and_log_edits(self):
        rows = [row(LEVER, day="2029-01-01", name="North Studio, Sample Role"),
                row(LEVER, day="2029-01-02", name="West Studio, Sample Role"),
                row(None, name=f"[Fictional Labs, Sample Role]({LEVER})"),
                row(LEVER, name="South Studio, Sample Role")]
        for index, items in enumerate((rows, rows[::-1])):
            folder = self.root / str(index)
            self.write(*items)
            ledger.sync_log(folder, self.source)
            self.write()
            for slug in ("fictionallabs", "northstudio", "weststudio", "southstudio"):
                url = f"https://boards.greenhouse.io/{slug}/jobs/991"
                with self.subTest(order=index, slug=slug), self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                    ledger.check(folder, url)
            ledger.check(folder, OTHER)

    def test_skip_prefix_cannot_hide_a_later_attempt(self):
        self.write(row(result="18 additional submissions confirmed. 0 recruiter forms pending."),
                   row(result="Four confirmed submissions from the remaining 24. Some team joined others."),
                   row(result="19 distinct postings reviewed, including the existing senior submission."),
                   row(result="Sign-in required. No account created. No application sent."))
        self.assertEqual(self.sync()["rows"]["skipped"], [7, 8, 9, 10])
        for text in ("Held. Submitted once.", "Skipped, then sent once.", "Draft. Applied.",
                     "Sign-in required. Submission confirmed.", "Not submitted once. Sent once."):
            with self.subTest(result=text):
                self.write(row(result=text))
                self.assertEqual(self.sync("--dry-run", code=2)["rows"], [7])
                with self.assertRaises(ledger.Blocked):
                    ledger.check(self.folder, GREENHOUSE)

    def test_absent_receipt_cannot_confirm_browser(self):
        self.sync()
        self.command("--reserve-browser", LEVER, "--company", "fictional-labs")
        before = ledger.recent(self.folder)
        for phrase in ("confirmation not received", "not confirmed", "receipt not received"):
            with self.subTest(phrase=phrase):
                self.write(row(LEVER, f"Submitted once, {phrase}."))
                self.assertEqual(ledger.recent(self.folder), before)
        self.write(row(LEVER))
        self.assertEqual(ledger.recent(self.folder)[0]["status"], "confirmed")

    def test_title_posting_is_checked_but_relative_document_is_not(self):
        title = f"[Fictional Labs, Sample Role]({GREENHOUSE})"
        self.write(row(None, name=title), row(None, name="[Other Labs, Role](folder/REVIEW.md)"))
        self.sync()
        self.assertEqual([(r["company"], r["provider"]) for r in ledger.recent(self.folder)],
                         [("otherlabs", "role"), ("northstudio", "greenhouse")])
        with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
            ledger.check(self.folder, GREENHOUSE)
        self.write(row(OTHER, name=title))
        self.assertEqual(self.sync("--dry-run", code=2)["rows"], [7])

    def test_linkless_role_preserves_each_day_and_outcome_in_either_order(self):
        rows = [row(None, day="2029-01-01"), row(None, "Sent once.")]
        records = []
        for index, items in enumerate((rows, rows[::-1])):
            folder = self.root / str(index)
            self.write(*items)
            ledger.sync_log(folder, self.source)
            self.write(*reversed(items))
            current = ledger.recent(folder)
            records.append(current)
            self.assertEqual([(r["time"], r["status"]) for r in current],
                             [(TODAY, "sent"), ("2029-01-01", "confirmed")])
            self.assertNotEqual(current[0]["job"], current[1]["job"])
        self.assertEqual(*records)

    def test_later_log_wait_preserves_exact_reservation_and_survives_edits(self):
        for mode in ("auto", "browser", "manual"):
            with self.subTest(mode=mode):
                folder = self.root / mode
                self.clock.return_value = NOW - 10 * DAY
                ledger.reserve(folder, LEVER, company="fictional-labs", mode=mode, days=1)
                original, = ledger.recent(folder)
                self.clock.return_value = NOW
                self.write(row(LEVER, "Sent once.", day="2029-12-22"))
                ledger.sync_log(folder, self.source, days=3)
                ledger.check(folder, ASHBY)
                self.write(row(LEVER, "Submitted once, no confirmation received."))
                with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                    ledger.check(folder, ASHBY)
                self.assertEqual(ledger.recent(folder), [dict(original, next_allowed=utc(BOUND + 3 * DAY))])
                ledger.sync_log(folder, self.source, days=365)
                self.write()
                self.clock.return_value = BOUND + 3 * DAY - 1
                with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                    ledger.reserve(folder, ASHBY, mode="auto")
                self.clock.return_value += 1
                ledger.check(folder, ASHBY)

    def test_expired_alias_chain_protects_native_and_offline_routes(self):
        links = [row(LEVER, day="2029-01-01")]
        for i in range(12):
            slug = "fictionallabs" if not i else f"lab{i}"
            links.append(row(f"https://boards.greenhouse.io/{slug}/jobs/{100 + i}",
                             name=f"Lab {i + 1}, Role", day="2029-01-01"))
        links.append(row("https://boards.greenhouse.io/lab12/jobs/200", name="Lab 4, Role", day="2029-01-01"))
        self.write(*links, row(None, "Sent once."))
        self.sync()
        with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.check(self.folder, GREENHOUSE)
        self.clock.return_value = BOUND + 7 * DAY
        today = datetime.fromtimestamp(self.clock.return_value).date().isoformat()
        self.write(row(WEB, name="Lab 12, Role", day=today))
        queries = []
        connect = sqlite3.connect

        def counted(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_trace_callback(queries.append)
            return db

        with patch("sqlite3.connect", counted), self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.reserve(self.folder, ASHBY, mode="auto")
        lookups = [q for q in queries if q.startswith("SELECT a.provider,a.job")]
        self.assertGreater(len(lookups), 0)
        self.assertLessEqual(len(lookups), 4 * 14)  # Two initial names and twelve linked employers.
        ledger.check(self.folder, OTHER)

    def test_missing_enrolled_database_never_reinitializes_even_after_stop(self):
        self.write(row(LEVER))
        self.sync("--dry-run")
        self.assertFalse(self.folder.exists())
        self.sync()
        before = ledger.recent(self.folder)
        saved = self.root / "saved.sqlite3"
        for stopped in (False, True):
            if stopped:
                ledger.stop_log_sync(self.folder)
            self.db.rename(saved)
            for action in (lambda: ledger.check(self.folder, OTHER), lambda: ledger.recent(self.folder),
                           lambda: ledger.stop_log_sync(self.folder), lambda: ledger.sync_log(self.folder, self.source),
                           lambda: ledger.reserve(self.folder, OTHER, mode="auto")):
                with self.assertRaises(ledger.Blocked):
                    action()
                self.assertFalse(self.db.exists())
            saved.rename(self.db)
            self.assertEqual(ledger.recent(self.folder), before)
        marker = self.folder / "log-sync.enrolled"
        self.assertEqual(marker.read_bytes(), b"")
        if os.name == "posix":
            self.assertEqual(marker.stat().st_mode & 0o077, 0)
        marker.unlink()
        with self.assertRaises(ledger.Blocked):
            ledger.check(self.folder, OTHER)

    def test_original_send_survives_distinct_unsent_reply(self):
        self.write(row(LEVER, "Sent to Example on 2026-01-02 with both files attached. Example replied the next day. "
                       "Reply drafted, not sent. Open tasks remain.", day="2026-01-02"))
        self.assertEqual(self.sync()["rows"]["imported"], [7])
        self.assertEqual([(r["job"], r["status"], r["time"]) for r in ledger.recent(self.folder)],
                         [(UUID, "sent", "2026-01-02")])

    def test_whole_applied_and_submitted_results(self):
        self.write(*(row(GREENHOUSE + str(i), text) for i, text in enumerate(
            ("Submitted", "Submitted.", "Applied", "Applied."))))
        self.assertEqual(self.sync()["rows"]["imported"], [7, 8, 9, 10])
        self.assertEqual([(r["job"], r["status"]) for r in ledger.recent(self.folder)],
                         [(str(job), "confirmed") for job in (423, 422, 421, 420)])

    @unittest.skipUnless(os.name == "posix", "Unix mount ownership and permissions")  # check-tests: allow POSIX owner and mount mode bits
    def test_darwin_root_group_mount_only_above_the_protected_directories(self):
        self.folder.parent.mkdir(mode=0o700)
        self.folder.mkdir(mode=0o700)
        original = Path.lstat
        info = Mock(st_uid=0, st_gid=0, st_mode=stat.S_IFDIR | 0o775, st_file_attributes=0)

        def check(path, private=False, *, platform="darwin", mounted=True):
            with patch("sys.platform", platform), patch("os.path.ismount", side_effect=lambda p: mounted and p == path), \
                    patch.object(Path, "lstat", lambda p: info if p == path else original(p)):
                application_log._parent(self.folder if private else self.source.parent, private=private)

        check(self.root)
        check(self.root, private=True)
        for kwargs in (dict(path=self.source.parent), dict(path=self.folder, private=True),
                       dict(path=self.root, platform="linux"), dict(path=self.root, mounted=False)):
            with self.subTest(kwargs=kwargs), self.assertRaises(application_log.Invalid):
                check(**kwargs)
        for uid, gid, mode in ((0, 12, 0o775), (501, 0, 0o775), (0, 0, 0o777)):
            info.st_uid, info.st_gid, info.st_mode = uid, gid, stat.S_IFDIR | mode
            with self.subTest(uid=uid, gid=gid, mode=mode), self.assertRaises(application_log.Invalid):
                check(self.root)
        info.st_uid, info.st_gid, info.st_mode, info.st_size, info.st_nlink = 0, 0, stat.S_IFREG | 0o664, 100, 1
        with self.assertRaises(application_log.Invalid):
            application_log._snapshot(info)

    def test_dry_run_batch_aliases_and_date_precision(self):
        self.write(row(LEVER + "/apply", f"[Submitted once through Lever]({LEVER}/thanks) at noon",
                       name="[Fictional Labs, Sample Role](folder/REVIEW.md)"),
                   row(ASHBY + "/application", "Submitted once at noon."),
                   row(GREENHOUSE + "/confirmation", "Submitted once through a form."))
        report = self.sync("--dry-run")
        self.assertEqual(report["rows"]["imported"], [7, 8, 9])
        self.assertTrue(report["dry_run"])
        self.assertFalse(self.folder.parent.exists())
        report["dry_run"] = False
        self.assertEqual(self.sync(), report)
        self.assertEqual(report["imported"], 3)
        before = ledger.recent(self.folder)
        self.assertEqual(before, [
            dict(provider=p, job=j, company="northstudio", mode="log", status="confirmed",
                 time=TODAY, precision="date", next_allowed=utc(BOUND + 7 * DAY))
            for p, j in (("greenhouse", "42"), ("ashby", UUID), ("lever", UUID))
        ])
        for url in (LEVER + "/thanks", ASHBY, "https://boards.greenhouse.io/embed/job_app?for=north&token=042"):
            self.assertIn("already recorded", self.command("--check", url, code=2))
        with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.check(self.folder, OTHER, company="fictional-labs")
        self.clock.return_value += DAY
        self.assertEqual(self.sync("--cooldown-days", 365)["rows"]["unchanged"], [7, 8, 9])
        self.assertEqual(ledger.recent(self.folder), before)
        self.clock.return_value = BOUND + 7 * DAY
        ledger.check(self.folder, OTHER, company="FictionalLabs")
        with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
            ledger.check(self.folder, GREENHOUSE)

    def test_sent_rejected_private_and_absent_links(self):
        self.write(row(None, f"[Sent once]({MAIL}) at noon for [this job]({WEB})"),
                   row(None, "Sent to Example on 2029-12-23 with both files attached, details.",
                       name="Blue Studio, Internal Role", day="2029-12-23"),
                   row(None, "Rejected at screening the same day, no feedback", name="Blue Studio, Second Role"),
                   row(None, f"[Submitted once through Lever]({LEVER}/thanks) at noon"))
        self.sync()
        records = ledger.recent(self.folder)
        self.assertEqual([(r["provider"], r["company"], r["status"]) for r in records], [
            ("lever", "northstudio", "confirmed"), ("role", "bluestudio", "confirmed"),
            ("web", "fictionallabs", "sent"), ("role", "bluestudio", "sent")])
        self.assertRegex(records[1]["job"], "^[a-f0-9]{64}$")
        self.assertNotEqual(records[1]["job"], records[3]["job"])
        self.assertIn("already recorded", self.command("--check", WEB, "--company", "other", code=2))
        for secret in (b"mail.google", b"engineer", b"sample role", b"example on", b"notes |", b"internal role",
                       b"www.fictional", b"submitted once", b"https:", b"review.md"):
            self.assertNotIn(secret, self.db.read_bytes().lower())
        if os.name == "posix":
            self.assertEqual(self.db.stat().st_mode & 0o077, 0)

    def test_skips_non_actions_and_aggregates_but_stops_on_ambiguous_or_damaged_input(self):
        ignored = ["18 additional submissions confirmed", "Four confirmed submissions from the remaining 24",
                   "19 distinct postings reviewed", "Held", "Skipped", "Unsubmitted", "Sign-in required",
                   "Draft only", "In preparation", "Not submitted once", "No application sent", "Never sent"]
        self.write(*(row(result=r, name="Group") for r in ignored))
        self.assertEqual(self.sync()["rows"]["skipped"], list(range(7, 7 + len(ignored))))
        self.assertEqual(ledger.recent(self.folder), [])
        for bad in (row(result="Maybe submitted once"), row(result="Submitted once?"), row(day="2030-02-30"),
                    row(day="2030-01-02"), row("https://jobs.lever.co/x/bad"), "| truncated |\n",
                    "anything\n", row(name="person@private.example, Role"), "x" * 20000):
            with self.subTest(sample=bad[:40]):
                self.write(row(OTHER), bad)
                self.assertEqual(self.sync("--dry-run", code=2)["rows"], [8])
                with self.assertRaises(ledger.Blocked):
                    ledger.reserve(self.folder, OTHER, mode="auto")
        for data in (b"", b"# Wrong file", b"\xff", b"x" * (4 * 1024 * 1024 + 1)):
            self.source.write_bytes(data)
            self.sync(code=2)
            with self.assertRaises(ledger.Blocked):
                ledger.check(self.folder, OTHER)
        self.write()
        self.assertEqual(ledger.recent(self.folder), [])

    def test_auto_refresh_commits_even_on_block_and_stop_keeps_history(self):
        self.sync("--cooldown-days", 1)
        replacement = self.source.with_name("edit")
        replacement.write_text(HEADER + row(), encoding="utf-8")
        replacement.chmod(0o644)
        os.utime(replacement, (42, 42))
        replacement.replace(self.source)
        with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.reserve(self.folder, ASHBY, mode="auto", days=365)
        self.write(row(OTHER, day="2020-01-01"))
        self.command("--check", OTHER, code=2)
        self.source.unlink()
        for action in (lambda: ledger.recent(self.folder), lambda: ledger.check(self.folder, LEVER),
                       lambda: ledger.reserve(self.folder, LEVER, mode="review")):
            with self.assertRaises(ledger.Blocked):
                action()
        self.command("--stop-log-sync")
        self.assertEqual([(r["job"], r["next_allowed"]) for r in ledger.recent(self.folder)],
                         [("42", utc(BOUND + DAY)), ("43", utc(datetime(2020, 1, 3).timestamp()))])
        self.write(row(LEVER))
        self.clock.return_value = BOUND + DAY
        ledger.check(self.folder, LEVER)
        with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
            ledger.check(self.folder, OTHER)

    def test_dry_run_never_changes_binding_or_existing_promises(self):
        ledger.reserve(self.folder, LEVER, mode="auto", days=365)
        before = ledger.recent(self.folder)
        self.sync()
        other = self.root / "other.md"
        other.write_text(HEADER + row(OTHER), encoding="utf-8")
        other.chmod(0o644)
        self.sync("--dry-run", path=other)
        ledger.check(self.folder, OTHER)
        self.write(row(LEVER, day="2029-01-01"))
        self.assertEqual(ledger.recent(self.folder), before)
        self.clock.return_value += 120 * DAY
        with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.reserve(self.folder, ASHBY, mode="auto", days=1)

    def test_refuses_relative_paths_replaced_parent_and_tampered_registration(self):
        for path in ("private.md", self.root / ".." / self.root.name / "notes" / self.source.name):
            self.sync(path=path, code=2)
        self.sync()
        self.source.parent.rename(self.root / "saved")
        self.source.parent.mkdir(mode=0o700)
        self.write()
        with self.assertRaises(ledger.Blocked):
            ledger.check(self.folder, OTHER)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM log_sync")
        with self.assertRaises(ledger.Blocked):
            ledger.reserve(self.folder, LEVER, mode="auto")

    @unittest.skipUnless(os.name == "posix", "Unix permissions and links")  # check-tests: allow POSIX group write and link checks
    def test_unsafe_files_directories_and_registry_permissions(self):
        self.sync()
        for path, mode in ((self.source, 0o664), (self.source.parent, 0o775), (self.db, 0o644),
                           (self.folder, 0o775)):
            with self.subTest(path=path.name):
                original = path.stat().st_mode
                path.chmod(mode)
                with self.assertRaises(ledger.Blocked):
                    ledger.check(self.folder, OTHER)
                self.assertEqual(path.stat().st_mode & 0o777, mode)
                path.chmod(original)
        saved = self.root / "saved"
        self.source.rename(saved)
        for link in (os.link, os.symlink):
            link(saved, self.source)
            self.sync(code=2)
            self.source.unlink()
        saved.rename(self.source)
        self.source.parent.rename(self.root / "moved")
        self.source.parent.symlink_to(self.root / "moved", target_is_directory=True)
        self.sync(code=2)

    def test_external_paths_canonicalization_and_manual_commands(self):
        for i, (path, variant) in enumerate([
            (WEB, WEB + "/application/?source=private"),
            ("https://sample.catsone.com/careers/123/jobs/54321-Software/apply",
             "https://sample.catsone.com/careers/456/jobs/54321-Other/"),
            ("https://sample.bamboohr.com/careers/42", "https://sample.bamboohr.com/careers/42/application"),
            ("https://careers.fictional.example/jobs/5432-Product/applications/new",
             "https://careers.fictional.example/jobs/5432-other/apply"),
        ]):
            with self.subTest(url=path):
                company = f"studio{i}"
                self.command("--record", path, "--company", company, "--cooldown-days", 1, answers="RECORD\n")
                self.assertIn("already recorded", self.command("--check", variant, "--company", "other", code=2))
                with self.assertRaises(ValueError):
                    apply._target(path, False)
        for url in ("https://jobs.lever.co/x/bad", "https://jobs.ashbyhq.com/bad", MAIL,
                    "https://job-boards.greenhouse.io/a/jobs/bad", "https://internal.local/job/123",
                    "https://x.bamboohr.com/careers/x", "https://example.test/jobs/?id=123",
                    "https://sample.catsone.com/careers/123/jobs/bad", "https://example.test/a/%2fsecret",
                    "https://apply.workable.com/other/j/oops", "https://example.test/jobs/42/confirmation"):
            self.command("--check", url, "--company", "unused", code=2)
        self.command("--check", WEB, code=2)

    def test_browser_confirmation_is_exact_once_and_cannot_confirm_native_attempts(self):
        self.command("--reserve-browser", WEB, code=2)
        self.command("--reserve-browser", WEB, "--company", "example", "--cooldown-days", 1)
        self.command("--reserve-browser", OTHER, "--company", "example", code=2)
        self.command("--confirm-browser", WEB, "--company", "mistake", code=2)
        self.clock.return_value += 60
        self.command("--confirm-browser", WEB + "/apply", "--company", "example")
        self.clock.return_value += 60
        self.command("--confirm-browser", WEB, "--company", "example")
        record, = ledger.recent(self.folder)
        self.assertEqual((record["mode"], record["status"], record["next_allowed"]),
                         ("browser", "confirmed", utc(NOW + 60 + DAY)))
        ledger.reserve(self.folder, LEVER, mode="review")
        self.command("--confirm-browser", LEVER, "--company", "northstudio", code=2)
        self.assertEqual(ledger.recent(self.folder)[0]["status"], "unconfirmed")

    def test_logged_receipt_reconciles_only_matching_browser_and_preserves_duration(self):
        self.sync("--cooldown-days", 1)
        self.command("--reserve-browser", LEVER, "--company", "fictional-labs", "--cooldown-days", 30)
        for item in (row(LEVER, day="2020-01-01"), row(LEVER, "Sent once.")):
            self.write(item)
            self.assertEqual(ledger.recent(self.folder)[0]["status"], "unconfirmed")
        self.write(row(LEVER))
        self.assertEqual(self.sync()["rows"]["reconciled"], [7])
        record, = ledger.recent(self.folder)
        self.assertEqual((record["status"], record["time"], record["next_allowed"]),
                         ("confirmed", TODAY, utc(BOUND + 30 * DAY)))
        self.clock.return_value += 365 * DAY
        self.command("--reserve-browser", LEVER, "--company", "different", code=2)
        self.assertEqual(ledger.recent(self.folder), [record])

    def test_interleaved_browser_claims_are_atomic(self):
        self.sync()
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
                        raise AssertionError("Waiting for second reservation")
                return cursor

        results = {}

        def claim(url):
            try:
                results[url] = ledger.reserve(self.folder, url, company="sample", mode="browser")
            except Exception as exc:
                results[url] = exc

        with patch("sqlite3.connect", lambda *a, **kw: connect(*a, factory=Gate, **kw)):
            writer = Thread(target=claim, args=(LEVER,))
            writer.start()
            try:
                self.assertTrue(inserted.wait(5), "Waiting for browser claim")
                claim(OTHER)
            finally:
                competing.set()
                writer.join(10)
            self.assertFalse(writer.is_alive(), "Waiting for first reservation to exit")
        self.assertEqual(results[LEVER], "lever:" + UUID)
        self.assertIsInstance(results[OTHER], ledger.Blocked)
        self.assertIn("cooldown", str(results[OTHER]))
        self.clock.return_value += 365 * DAY
        self.command("--reserve-browser", LEVER, "--company", "sample", code=2)

    def test_browser_checks_during_fill_and_immediately_before_dispatch(self):
        for index, (target, phase, conflict) in enumerate([
            (URL, "before", GUEST), (URL, "after", GUEST), (GUEST, "after", URL),
            (GUEST, "after", GUEST), (GUEST, "dispatch", URL), (GUEST, "dispatch", None),
            (URL, "dispatch", GUEST), (URL, "dispatch", None),
        ]):
            with self.subTest(target=target, phase=phase, conflict=conflict):
                folder = self.root / str(index)
                self.write()
                with patch.object(apply, "_folder", return_value=folder):
                    self.sync()
                form = Mock()
                form.snapshot.return_value = STATE
                contacts = dict(CONTACTS)
                if target == GUEST:
                    contacts.update(first_name="Pat", last_name="Example")

                def update(*args):
                    if conflict:
                        self.write(row(conflict))
                    return True

                def submit(snapshot, *, still_authorized):
                    update()
                    return still_authorized()

                if phase == "after":
                    form.fill.side_effect = update
                form.submit.side_effect = submit
                with patch("sys.stdin", Terminal(FILL + "\n\n" + SUBMIT + "\n")), redirect_stdout(Terminal()), \
                        patch("secrets.token_hex", return_value="abc12345"):
                    code = approval.run(slug="sun", title="Analyst", url=target, contacts=contacts,
                                        attachment=FILE, open_form=lambda *a: nullcontext(form),
                                        recheck=update if phase == "before" else lambda: True, history_dir=folder)
                self.assertEqual(code, 0 if conflict is None else 1 if target == GUEST or phase == "dispatch" else 2)
                self.assertEqual(form.fill.called, phase != "before")
                self.assertEqual(form.submit.called, phase == "dispatch")
                if phase == "dispatch":
                    self.assertTrue(callable(form.submit.call_args.kwargs.get("still_authorized")))
                    if conflict:
                        with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
                            ledger.check(folder, conflict)

    def test_unknown_or_incomplete_outcomes_cannot_grant_a_clear_or_a_receipt(self):
        for text in ("Not sure if submitted", "Submitted once but submission failed", "Sent once?"):
            self.write(row(result=text))
            self.assertEqual(self.sync(code=2)["rows"], [7])
        self.write(row("https://jobs.lever.co/private/bad"))
        self.assertEqual(self.sync(code=2)["rows"], [7])
        self.assertFalse(self.folder.exists())
        self.write(row(result="Submitted once, no confirmation received."))
        self.sync()
        record, = ledger.recent(self.folder)
        self.assertEqual((record["mode"], record["status"]), ("log", "unconfirmed"))

    def test_no_partial_claim_if_source_replaced_at_commit(self):
        self.sync()
        connect = sqlite3.connect
        source = self.source
        replacement = self.root / "update.md"
        replacement.write_text(HEADER + row(), encoding="utf-8")
        replacement.chmod(0o644)

        class Change(sqlite3.Connection):
            def execute(self, sql, *args):
                cursor = super().execute(sql, *args)
                if sql.startswith("INSERT INTO applications"):
                    replacement.replace(source)
                return cursor

        with patch("sqlite3.connect", lambda *a, **kw: connect(*a, factory=Change, **kw)):
            with self.assertRaises(ledger.Blocked):
                ledger.reserve(self.folder, LEVER, mode="auto")
        self.assertEqual([(r["job"], r["mode"]) for r in ledger.recent(self.folder)], [("42", "log")])

    def test_log_refresh_precedes_legacy_marker_block(self):
        self.sync()
        marker = self.folder / ledger._posting(LEVER, None).marker
        marker.touch(mode=0o600)
        self.write(row(OTHER))
        with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
            ledger.check(self.folder, LEVER)
        self.write()
        with self.assertRaisesRegex(ledger.Blocked, "already recorded"):
            ledger.check(self.folder, OTHER)

    def test_bound_read_and_cli_limits_before_processing(self):
        for action in (["--sync-log", str(self.source)], ["--record", LEVER],
                       ["--reserve-browser", WEB, "--company", "sample"]):
            for days in ("0", "-1", "abc", "366"):
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                    cli.main(["applications", *action, "--cooldown-days", days])
                self.assertEqual(error.exception.code, 2)
        self.assertFalse(self.folder.exists())
        self.write(*(row(GREENHOUSE + str(i)) for i in range(100)))
        with patch.object(ledger, "_historical", wraps=ledger._historical) as parse:
            self.assertEqual(self.sync("--dry-run")["rows"]["imported"], list(range(7, 107)))
            self.assertEqual(parse.call_count, 100)
        with patch.object(application_log, "parse", side_effect=AssertionError("Decoded oversized input")):
            self.source.write_bytes(b" " * (4 * 1024 * 1024 + 1))
            self.sync("--dry-run", code=2)

    def test_automatic_email_reservation_sees_late_log_change(self):
        import test_mailapply as mail
        case = mail.MailApply()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.assertEqual(case.enroll(mail.RULE), 0)
        self.sync()

        def changed(_):
            self.write(row(mail.URL, day=datetime.fromtimestamp(case.start).date().isoformat()))
            return case.exe

        case.which.side_effect = changed
        self.assertEqual(mail.pilot.once()["jobs"][0]["status"], "held")
        case.which.assert_called()
        case.exchange.assert_not_called()
        record, = ledger.recent(apply._folder())
        self.assertEqual((record["mode"], record["provider"], record["job"]), ("log", "lever", UUID))

    def test_email_final_recheck_blocks_log_duplicate_after_reservation(self):
        import test_mailapply as mail
        case = mail.MailApply()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.assertEqual(case.enroll(mail.RULE), 0)
        self.sync()
        observed = []

        def deliver(*args, guard, recheck):
            with guard() as ready:
                observed.append(ready)
                self.write(row(mail.URL, day=datetime.fromtimestamp(case.start).date().isoformat()))
                observed.append(recheck())
                return observed[-1]

        with patch.object(mail.delivery, "email_application", side_effect=deliver):
            report = mail.pilot.once()
        self.assertEqual(observed, [True, False])
        self.assertEqual(report["jobs"][0]["status"], "held")
        record, = ledger.recent(apply._folder())
        self.assertEqual((record["mode"], record["status"]), ("auto", "unconfirmed"))
        case.exchange.assert_not_called()

    def test_auto_grant_mutation_during_last_pre_fill_check_stops_disclosure(self):
        self.sync()
        form = Mock()
        grant = approval._Run([(URL, "Analyst")], CONTACTS, FILE, 7, None)
        previous = grant.check

        def change():
            if grant.check.call_count == 2:
                self.write(row(GUEST))
            return previous()

        with patch.object(grant, "check", side_effect=change), patch("sys.stdin", Terminal()), redirect_stdout(Terminal()):
            code = approval.run(slug="sun", title="Analyst", url=URL, contacts=CONTACTS, attachment=FILE,
                                open_form=lambda *a: nullcontext(form), recheck=lambda: True,
                                history_dir=self.folder, grant=grant)
        self.assertEqual(code, 2)
        form.fill_auto.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "Unix directory permissions")  # check-tests: allow POSIX group write permissions
    def test_registration_refuses_unsafe_history_parent_before_creation(self):
        self.folder.parent.mkdir()
        self.folder.parent.chmod(0o775)
        self.sync(code=2)
        self.assertFalse(self.folder.exists())

    def test_unrelated_or_absent_reservation_cannot_clear_browser_dispatch(self):
        ledger.reserve(self.folder, LEVER, mode="manual")
        self.assertFalse(ledger.reserved(self.folder, OTHER, None, None))
        _, claim = ledger.reserve(self.folder, OTHER, mode="browser", company="east", with_row=True)
        self.assertFalse(ledger.reserved(self.folder, OTHER, "east", claim))

    def test_external_import_and_aliases_cannot_be_used_as_live_routes(self):
        self.write(row("https://fictional.bamboohr.com/careers/42/detail"),
                   row("https://fictional.teamtailor.com/jobs/5432-Product/applications"),
                   row("https://fictional.catsone.com/careers/10/jobs/1234-Analyst/apply"))
        self.sync()
        for url in ("https://fictional.bamboohr.com/careers/42",
                    "https://fictional.teamtailor.com/jobs/5432-Product/applications/new",
                    "https://fictional.catsone.com/careers/10/jobs/1234-Analyst/"):
            self.assertIn("already recorded", self.command("--check", url, "--company", "fictional", code=2))
            for mode in ("auto", "review"):
                with self.assertRaises(ValueError):
                    ledger.reserve(self.folder, url, mode=mode, company="fictional")

    def test_read_only_rehearsal_observes_log_edits_without_writing_history(self):
        self.sync()
        before = self.db.read_bytes()
        url = "https://www.linkedin.com/jobs/view/42/"
        self.write(row(url))
        data = self.root / "lab.json"
        data.write_text(json.dumps(dict(url=url, company="fictional", fields=[{"label": "Resume"}])))
        results = []
        self.assertEqual(cli.main(["linkedin-lab", "apply", "--input", str(data)], on_report=results.append), 1)
        self.assertEqual(results[0]["status"], "blocked")
        self.assertTrue(self.db.read_bytes() == before, "Rehearsal changed the ledger")

    def test_same_day_duplicate_does_not_retime_existing_exact_attempt(self):
        ledger.reserve(self.folder, LEVER, mode="manual", days=1)
        exact = ledger.recent(self.folder)
        self.write(row(LEVER))
        self.sync("--cooldown-days", 365)
        self.assertEqual(ledger.recent(self.folder), exact)
        self.clock.return_value += DAY
        ledger.check(self.folder, ASHBY)

    def test_nonpublic_links_and_receipts_are_not_posting_ids(self):
        self.write(row("https://portal.internal/private", "Sent once."),
                   row(None, "Submitted once. [Receipt](https://receipt.example/confirmation/private)",
                       name="Studio, Other Role"))
        self.sync()
        self.assertEqual([(r["provider"], r["company"], r["status"]) for r in ledger.recent(self.folder)],
                         [("role", "studio", "confirmed"), ("role", "fictionallabs", "sent")])
