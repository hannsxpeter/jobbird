"""Fictional assertions from a stub connector, with an isolated log and journal."""

from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import jobhawk
from jobhawk import application_log, apply, cli, inbox_sync, ledger, receipts
from test_application_log import BOUND, HEADER, NOW, TODAY, utc
from test_receipts import DIGEST, EAST, GREENHOUSE, NOTE, attempt, marked_attempt


EARLIER = "2029-12-30"
RECEIVED = "application_received"
INTERVIEW = "interview_requested"
REJECTED = "rejected"
AT = int(NOW) - 100


def event(kind=INTERVIEW, line=7, at=AT, message="fictional_individual", provider="gmail"):
    digest = sha256(f"{provider}\n{message}".encode()).hexdigest()
    return dict(line=line, kind=kind, at=at, digest=digest)


def change(item):
    return {key: item[key] for key in ("line", "kind", "at")}


class InboxCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.clock = self.enterContext(patch("time.time", return_value=NOW))
        for name in ("socket.getaddrinfo", "socket.socket", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.folder = apply._folder()
        self.db = self.folder / "ledger.sqlite3"
        self.log = self.root / "log.md"
        self.matcher = Mock(spec=["plan", "match"])
        self.matcher.plan.return_value = {"queries": ["fictional"]}
        self.enterContext(patch.object(jobhawk, "inbox_match", self.matcher, create=True))

    def write(self, *entries):
        data = ("\ufeff" + HEADER.replace("\n", "\r\n") + "".join(entries).rstrip("\n")).encode()
        self.log.write_bytes(data)
        self.log.chmod(0o600)
        return data

    def enroll(self, *entries):
        original = self.write(*(entries or [attempt(day=EARLIER)]))
        ledger.sync_log(self.folder, self.log, days=13)
        return original

    def plan(self, provider="gmail"):
        return inbox_sync.run(self.folder, provider)["snapshot"]

    def reserve(self, url=GREENHOUSE, company="northstudio", when=AT - 1):
        with patch("time.time", return_value=when):
            ledger.reserve(self.folder, url, mode="browser", company=company)

    def sync(self, *matches, dry=False, provider="gmail"):
        self.matcher.match.return_value = list(matches)
        data = dict(snapshot=self.plan(provider), events=[{"id": "fictional_individual"} for _ in matches])
        return inbox_sync.run(self.folder, provider, data, dry_run=dry)

    def state(self):
        return self.db.read_bytes(), self.log.read_bytes()

    def tables(self):
        with closing(sqlite3.connect(self.db)) as db:
            return {name: db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                    for name in ("applications", "logged", "log_employers", "log_sync")}


class InboxTests(InboxCase):
    def test_preview_is_read_only_and_requires_current_binding(self):
        with self.assertRaises(ledger.Blocked):
            self.plan()
        self.assertFalse(self.folder.exists())
        self.enroll()
        before = self.state()
        with patch("os.replace", side_effect=AssertionError), patch("sqlite3.connect", wraps=sqlite3.connect) as opened:
            token = self.plan()
            self.assertRegex(token, "^[0-9a-f]{64}$")
            self.assertEqual(inbox_sync.run(self.folder, "gmail"), dict(queries=["fictional"], snapshot=token))
            self.assertNotEqual(self.plan("outlook"), token)
            self.assertEqual(self.sync(event(), dry=True), dict(provider="gmail", dry_run=True, changes=[change(event())]))
            self.assertTrue(all(c.args[0].endswith("?mode=ro") for c in opened.call_args_list))
        self.assertEqual(self.state(), before)
        data = dict(snapshot=token, events=[])
        self.matcher.match.reset_mock()
        with self.assertRaises((ledger.Blocked, ValueError)):
            inbox_sync.run(self.folder, "outlook", data, dry_run=True)
        enrollment = self.folder / "log-sync.enrolled"
        enrollment.rename(self.folder / "old")
        application_log.mark_enrolled(enrollment)
        with self.assertRaises((ledger.Blocked, ValueError)):
            inbox_sync.run(self.folder, "gmail", data, dry_run=True)
        data["snapshot"] = self.plan()
        self.write(attempt(day=EARLIER).replace("private notes", "new note"))
        with self.assertRaises((ledger.Blocked, ValueError)):
            inbox_sync.run(self.folder, "gmail", data, dry_run=True)
        ledger.stop_log_sync(self.folder)
        with self.assertRaises(ledger.Blocked):
            self.plan()
        self.matcher.match.assert_not_called()

    def test_envelope_limits_platform_and_invalid_match_fail_closed(self):
        self.enroll()
        before = self.state()
        data = dict(snapshot=self.plan(), events=[{}])
        for bad in ([], {}, dict(data, extra=1), dict(data, snapshot="A" * 64), dict(data, events={}),
                    dict(data, events=[{}] * 101)):
            with self.assertRaises((ledger.Blocked, ValueError)):
                inbox_sync.run(self.folder, "gmail", bad, dry_run=True)
        with self.assertRaises(ValueError):
            self.plan("other")
        with self.assertRaises(ValueError):
            inbox_sync.run(self.folder, "gmail", dry_run=True)
        with patch.object(inbox_sync, "os", wraps=os) as platform, self.assertRaises(ValueError):
            platform.name = "nt"
            inbox_sync.run(self.folder, "gmail", data)
        self.matcher.match.assert_not_called()
        for bad in ({}, [event(), event()], [dict(event(), extra=1)], [event(line=True)], [event(line=8)],
                    [event("other")], [event(at=True)], [event(at=int(NOW) + 1)], [dict(event(), digest="A" * 64)]):
            self.matcher.match.return_value = bad
            with self.subTest(bad=bad), self.assertRaises((ledger.Blocked, ValueError)):
                inbox_sync.run(self.folder, "gmail", data, dry_run=True)
        self.assertEqual(self.state(), before)

    def test_all_competitors_but_only_synced_exact_current_attempts_eligible(self):
        self.enroll(attempt(result=NOTE + " Receipt title: [Lead]."), attempt(EAST, "Applied.", "East, Analyst"),
                    attempt(GREENHOUSE + "1", "Sent once."), attempt(GREENHOUSE + "2", "Applied."))
        self.write(attempt(result=NOTE + " Receipt title: [Lead]."), attempt(EAST, "Applied.", "Other, Analyst"),
                   attempt(GREENHOUSE + "1", "Sent once.", day=EARLIER), attempt(GREENHOUSE + "2", "Applied."),
                   attempt(GREENHOUSE + "2", "Applied."), attempt(GREENHOUSE + "3", "Applied."))
        self.plan()
        rows, provider = self.matcher.plan.call_args.args
        self.assertEqual(provider, "gmail")
        self.assertEqual(rows[0], dict(line=7, company="North Studio", role="Analyst", aliases=["Lead"],
                                       day=TODAY, status="unconfirmed", used=""))
        self.assertEqual([(r["line"], r["status"]) for r in rows[1:]], [(i, "ineligible") for i in range(8, 13)])
        for line in range(8, 13):
            with self.assertRaises((ledger.Blocked, ValueError)):
                self.sync(event(line=line), dry=True)

    def test_bounded_batch_one_match_and_contradictory_stages_filtered(self):
        self.enroll()
        batch = [event(at=AT + i, message=str(i)) for i in range(100)]
        self.assertEqual(self.sync(*batch, dry=True)["changes"], [change(batch[-1])])
        self.matcher.match.assert_called_once()
        for offset in (0, 1):
            pair = (event(REJECTED), event(at=AT + offset, message="other"))
            self.assertEqual(self.sync(*pair, dry=True)["changes"], [])

    def test_explicit_screening_rejection_cannot_reopen(self):
        self.enroll(attempt(result="Rejected at screening."))
        self.assertEqual(self.sync(event(), dry=True)["changes"], [])

    def test_native_reservation_floor_is_inclusive_at_second_precision(self):
        self.reserve(when=AT + 0.75)
        self.enroll(attempt())
        before = self.state()
        for kind in (RECEIVED, INTERVIEW, REJECTED):
            with self.subTest(kind=kind):
                early = event(kind, at=AT - 1, message="early")
                current = event(kind)
                self.assertEqual(self.sync(early, dry=True)["changes"], [])
                self.assertEqual(self.sync(early, current, dry=True)["changes"], [change(current)])
        self.assertEqual(self.state(), before)

    def test_snapshot_rejects_clock_rollback_or_timezone_change_before_matching(self):
        self.enroll()
        data = dict(snapshot=self.plan(), events=[])
        self.matcher.match.return_value = []
        local = time.localtime(NOW)
        self.clock.return_value = NOW - 1
        with self.subTest(rollback=True), self.assertRaises((ledger.Blocked, ValueError)):
            inbox_sync.run(self.folder, "gmail", data, dry_run=True)
        self.clock.return_value = NOW
        for field, value in (("tm_gmtoff", local.tm_gmtoff + 3600), ("tm_zone", "Other")):
            changed = Mock(wraps=local, tm_year=local.tm_year, tm_yday=local.tm_yday,
                           tm_zone=local.tm_zone, tm_gmtoff=local.tm_gmtoff)
            setattr(changed, field, value)
            with self.subTest(field=field), patch("time.localtime", return_value=changed), self.assertRaises(
                    (ledger.Blocked, ValueError)):
                inbox_sync.run(self.folder, "gmail", data, dry_run=True)
        self.matcher.match.assert_not_called()

    def test_plan_cannot_mix_cutoff_and_calendar_from_different_days(self):
        self.enroll()
        ticks = iter((BOUND - 1,))
        self.clock.side_effect = lambda: next(ticks, BOUND + 1)
        with self.assertRaises((ledger.Blocked, ValueError)):
            self.plan()


@unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow anchored log replacement and fsync
class InboxWrites(InboxCase):
    def test_browser_confirmation_in_original_result_keeps_full_cooldown(self):
        self.reserve(when=NOW)
        self.enroll(attempt())
        self.write(attempt(result="Submitted once."))
        self.clock.return_value = NOW + 2
        invite = event(at=int(NOW) + 1)
        self.assertEqual(self.sync(invite)["changes"], [change(invite)])
        row, = ledger.recent(self.folder)
        self.assertEqual((row["status"], row["time"], row["next_allowed"], row["outcome"]),
                         ("confirmed", TODAY, utc(BOUND + 7 * 86400), INTERVIEW))
        self.clock.return_value = NOW + 7 * 86400
        with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.check(self.folder, GREENHOUSE + "1")

    def test_native_predating_mail_is_filtered_but_confirmation_time_is_not_a_floor(self):
        self.reserve()
        self.enroll(attempt())
        before = self.state()
        self.assertEqual(self.sync(event(REJECTED, at=AT - 3600))["changes"], [])
        self.assertEqual(self.state(), before)
        ledger.confirm_browser(self.folder, GREENHOUSE, "northstudio")
        confirmed = self.tables()
        self.assertEqual(self.sync(event())["changes"], [change(event())])
        self.assertEqual(self.tables(), confirmed)

    def test_snapshot_rejects_window_change_before_save(self):
        self.enroll()
        before = self.state()
        self.matcher.match.return_value = [event()]
        self.clock.return_value = BOUND - 1
        data = dict(snapshot=self.plan(), events=[{}])
        preview = inbox_sync.run(self.folder, "gmail", data, dry_run=True)
        self.assertEqual(preview["changes"], [change(event())])
        self.clock.return_value = BOUND + 1
        with self.assertRaises((ledger.Blocked, ValueError)):
            inbox_sync.run(self.folder, "gmail", data)
        self.assertEqual(self.state(), before)

    def test_snapshot_rechecks_window_at_publication(self):
        self.enroll()
        before = self.state()
        self.matcher.match.return_value = [event()]
        self.clock.return_value = BOUND - 1
        data = dict(snapshot=self.plan(), events=[{}])
        fsync = os.fsync

        def rollover(fd):
            fsync(fd)
            self.clock.return_value = BOUND + 1

        with patch("os.fsync", side_effect=rollover), self.assertRaises((ledger.Blocked, ValueError)):
            inbox_sync.run(self.folder, "gmail", data)
        self.assertEqual(self.clock.return_value, BOUND + 1)
        self.assertEqual(self.state(), before)

    def test_snapshot_freezes_cutoff_even_as_new_mail_becomes_eligible(self):
        self.enroll()
        data = dict(snapshot=self.plan(), events=[{}, {}])
        later = event(REJECTED, at=int(NOW) + 1, message="future")
        self.matcher.match.return_value = [event()]
        preview = inbox_sync.run(self.folder, "gmail", data, dry_run=True)
        self.clock.return_value = NOW + 2
        self.matcher.match.return_value = [event(), later]
        result = inbox_sync.run(self.folder, "gmail", data)
        self.assertEqual(result["changes"], preview["changes"])
        self.assertEqual(result["changes"], [change(event())])
        self.assertEqual(self.sync(later)["changes"], [change(later)])

    def test_latest_invitation_blocks_contradictory_second_mailbox_rejection(self):
        self.enroll()
        first, latest = event(), event(at=AT + 2, message="latest")
        self.assertEqual(self.sync(first, latest)["changes"], [change(latest)])
        saved = self.state()
        for at in (AT + 1, AT + 2):
            rejection = event(REJECTED, at=at, provider="outlook")
            self.assertEqual(self.sync(rejection, provider="outlook")["changes"], [])
        self.assertEqual(self.state(), saved)
        self.assertEqual(ledger.recent(self.folder)[0]["outcome_at"], AT + 2)

    def test_later_interview_rounds_append_once_and_replay_in_order(self):
        self.enroll()
        first, second = event(), event(at=AT + 3, provider="outlook")
        self.assertEqual(self.sync(first)["changes"], [change(first)])
        marked = self.log.read_bytes().split(b" | private notes")[0]
        self.assertEqual(self.sync(second, provider="outlook")["changes"], [change(second)])
        self.assertTrue(self.log.read_bytes().startswith(marked))
        saved = self.state()
        for item in (first, event(at=AT + 2, message="older"), event(at=AT + 3, message="reminder"),
                     event(at=AT + 4), event(REJECTED, at=AT + 2, message="stale")):
            self.assertEqual(self.sync(item)["changes"], [])
        self.assertEqual(self.state(), saved)
        copy = self.root / "rebuilt"
        ledger.sync_log(copy, self.log)
        for folder in (self.folder, copy):
            row, = ledger.recent(folder)
            self.assertEqual((row["outcome"], row["outcome_at"]), (INTERVIEW, AT + 3))
            with closing(sqlite3.connect(folder / "ledger.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT digest,kind,at FROM log_outcomes ORDER BY at").fetchall(),
                                 [(first["digest"], INTERVIEW, AT), (second["digest"], INTERVIEW, AT + 3)])
        rejection = event(REJECTED, at=AT + 5, message="final")
        self.assertEqual(self.sync(rejection)["changes"], [change(rejection)])
        self.assertEqual(self.sync(event(at=AT + 6, message="late"))["changes"], [])

    def test_outlook_visible_outcome_and_native_evidence_stays_separate(self):
        self.reserve()
        self.enroll(attempt())
        before = self.tables()
        self.matcher.match.return_value = [event(RECEIVED, provider="outlook")]
        payload = dict(snapshot=self.plan("outlook"), events=[{}])
        result = inbox_sync.run(self.folder, "outlook", payload)
        self.assertEqual(result, dict(provider="outlook", dry_run=False, changes=[change(event(RECEIVED))]))
        self.assertIn(b"Application received via Outlook", self.log.read_bytes())
        self.assertNotIn(b"jobhawk-receipt", self.log.read_bytes())
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(["applications"]), 0)
        self.assertIn("unconfirmed | Application received |", output.getvalue())
        self.assertEqual(self.tables(), before)

    def test_late_confirmation_never_reopens_rejection_and_binds_only_its_own_receipt(self):
        self.enroll()
        rejected = event(REJECTED)
        late = event(RECEIVED, at=AT + 1, message="late")
        self.assertEqual(self.sync(rejected)["changes"], [change(rejected)])
        self.assertEqual(self.sync(late)["changes"], [change(late)])
        row, = ledger.recent(self.folder)
        self.assertEqual((row["status"], row["outcome"], row["outcome_at"]), ("confirmed", REJECTED, AT))
        with closing(sqlite3.connect(self.db)) as db:
            key = ("greenhouse", "42", EARLIER)
            self.assertEqual(db.execute("SELECT * FROM log_outcomes ORDER BY at").fetchall(),
                             [(rejected["digest"], *key, REJECTED, AT), (late["digest"], *key, RECEIVED, AT + 1)])
            self.assertEqual(db.execute("SELECT * FROM log_receipts").fetchall(), [(late["digest"], *key)])

    def test_lifecycle_late_receipt_followup_and_terminal_replay(self):
        original = self.enroll()
        before = self.tables()
        first, = ledger.recent(self.folder)
        token = self.plan()
        invite = event()
        self.assertEqual(self.sync(invite), dict(provider="gmail", dry_run=False, changes=[change(invite)]))
        self.assertNotEqual(self.plan(), token)
        with self.assertRaises((ValueError, ledger.Blocked)):
            inbox_sync.run(self.folder, "gmail", dict(snapshot=token, events=[]))
        self.assertEqual(ledger.recent(self.folder), [dict(first, outcome=INTERVIEW, outcome_at=AT)])
        self.assertEqual(self.tables(), before)
        self.assertIn(NOTE.encode() + b" Interview requested", self.log.read_bytes())
        received = event(RECEIVED, at=AT - 1, message="late")
        self.assertEqual(self.sync(received)["changes"], [change(received)])
        before["applications"][0] = (*before["applications"][0][:-1], "confirmed")
        self.assertEqual(self.tables(), before)
        self.assertEqual(ledger.recent(self.folder), [dict(first, status="confirmed", outcome=INTERVIEW, outcome_at=AT)])
        self.assertEqual(self.sync(event(REJECTED, at=AT - 2, message="stale"))["changes"], [])
        reject = event(REJECTED, at=AT + 1, message="rejected")
        self.assertEqual(self.sync(reject)["changes"], [change(reject)])
        saved = self.state()
        self.assertIn(b"Rejected", saved[1])
        self.assertIn(b"Confirmed by Gmail.", saved[1])
        self.assertEqual(saved[1].split(NOTE.encode())[0], original.split(NOTE.encode())[0])
        self.assertTrue(saved[1].endswith(original.split(NOTE.encode())[1]))
        self.assertNotIn(b"fictional_individual", b"".join(saved))
        with patch("os.replace", side_effect=AssertionError):
            self.assertEqual(self.sync(received, invite, reject)["changes"], [])
            self.assertEqual(self.sync(event(at=AT + 2, message="new"))["changes"], [])
        self.assertEqual(self.state(), saved)
        self.assertEqual(ledger.recent(self.folder), [dict(first, status="confirmed", outcome=REJECTED, outcome_at=AT + 1)])
        self.assertEqual(self.tables(), before)
        with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.check(self.folder, GREENHOUSE + "1")
        self.enroll(attempt())
        latest, = ledger.recent(self.folder)
        self.assertNotIn("outcome", latest)
        self.assertEqual(latest["status"], "unconfirmed")
        self.assertEqual(self.sync(invite)["changes"], [])

    def test_existing_receipt_sent_and_native_outcomes_do_not_change_attempts(self):
        self.reserve(EAST, "east")
        self.enroll(marked_attempt(), attempt(EAST, "Sent once.", "East, Analyst"), attempt(None, "Sent once.", "West, Lead"))
        before = self.tables()
        batch = (event(), event(REJECTED, 8, AT + 1, "second"), event(INTERVIEW, 9, AT + 2, "third"))
        self.assertEqual(self.sync(*batch)["changes"], list(map(change, batch)))
        self.assertIn(DIGEST.encode(), self.log.read_bytes())
        self.assertEqual({r["company"]: (r["outcome"], r["status"]) for r in ledger.recent(self.folder)},
                         {"east": (REJECTED, "unconfirmed"), "northstudio": (INTERVIEW, "confirmed"),
                          "west": (INTERVIEW, "sent")})
        self.assertEqual(self.tables(), before)
        self.assertEqual(self.sync(dict(event(REJECTED), digest=DIGEST))["changes"], [])

    def test_old_receipt_command_after_outcome_and_cross_log_message_reuse(self):
        self.enroll(attempt())
        self.sync(event())
        assertion = dict(id="fictional_individual", day=TODAY, company="North Studio",
                         role="Analyst", kind=RECEIVED)
        with patch("sys.stdin", BytesIO(json.dumps([assertion]).encode())):
            self.assertEqual(receipts.mail(self.folder, "gmail", plan=False, dry_run=False)["rows"], [])
        with patch("sys.stdin", BytesIO(json.dumps([dict(assertion, id="other")]).encode())):
            self.assertEqual(receipts.mail(self.folder, "gmail", plan=False, dry_run=False)["rows"], [7])
        self.assertEqual(ledger.recent(self.folder)[0]["outcome"], INTERVIEW)
        ledger.stop_log_sync(self.folder)
        self.log = self.root / "replacement.md"
        self.enroll(attempt(GREENHOUSE + "1"))
        before = self.state()
        self.assertEqual(self.sync(event())["changes"], [])
        self.assertEqual(self.state(), before)

    def test_import_refuses_consumed_outcome_as_receipt_even_in_preview(self):
        self.enroll()
        self.sync(dict(event(), digest=DIGEST))
        self.write(marked_attempt(GREENHOUSE + "1"))
        before = self.state()
        for dry in (True, False):
            with self.subTest(dry=dry), self.assertRaises(application_log.Invalid):
                ledger.sync_log(self.folder, self.log, dry_run=dry)
            self.assertEqual(self.state(), before)

    def test_replay_refuses_native_attempt_for_a_different_day(self):
        self.enroll(attempt())
        self.sync(event())
        marked = self.log.read_bytes()
        self.folder = self.root / "other"
        self.db = self.folder / "ledger.sqlite3"
        with patch("time.time", return_value=NOW - 2 * 86400):
            ledger.reserve(self.folder, GREENHOUSE, mode="browser", company="northstudio")
            self.enroll(attempt(day=EARLIER))
        self.log.write_bytes(marked)
        before = self.state()
        for dry in (True, False):
            with self.subTest(dry=dry), self.assertRaises(application_log.Invalid):
                ledger.sync_log(self.folder, self.log, dry_run=dry)
        self.assertEqual(self.state(), before)

    def test_replay_refuses_event_before_native_reservation_on_same_day(self):
        self.enroll(attempt())
        self.sync(event())
        marked = self.log.read_bytes()
        self.folder = self.root / "new"
        self.db = self.folder / "ledger.sqlite3"
        self.reserve(when=NOW)
        self.enroll(attempt())
        self.log.write_bytes(marked)
        before = self.state()
        with self.assertRaises(application_log.Invalid):
            ledger.sync_log(self.folder, self.log)
        self.assertEqual(self.state(), before)

    def test_already_bound_outcome_survives_independent_native_confirmation(self):
        self.reserve()
        self.enroll(attempt())
        self.sync(event())
        with patch("time.time", return_value=NOW + 86400):
            ledger.confirm_browser(self.folder, GREENHOUSE, "northstudio")
            before = self.tables()
            row, = ledger.recent(self.folder)
            self.assertEqual((row["status"], row["outcome"], row["outcome_at"]), ("confirmed", INTERVIEW, AT))
            later = event(REJECTED, at=AT + 86400, message="followup")
            self.assertEqual(self.sync(later)["changes"], [change(later)])
            self.assertEqual(self.tables(), before)

    def test_publication_failure_recovery_and_tamper(self):
        self.enroll()
        before = self.tables()
        batch = (event(RECEIVED), event(INTERVIEW, at=AT + 1, message="followup"))
        fsync = os.fsync

        def interrupt(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError
            fsync(fd)

        with patch("os.fsync", side_effect=interrupt), self.assertRaises(ledger.Blocked):
            self.sync(*batch)
        saved = self.log.read_bytes()
        self.assertIn(b"Interview requested", saved)
        self.assertEqual(self.tables(), before)
        with self.assertRaises((ValueError, ledger.Blocked)):
            self.plan()
        row, = ledger.recent(self.folder)
        self.assertEqual((row["status"], row["outcome"], row["outcome_at"]), ("confirmed", INTERVIEW, AT + 1))
        self.assertEqual(self.sync(*batch)["changes"], [])
        for old, new in ((b"Interview requested", b"Rejected"), (b"jobs/42", b"jobs/43"),
                         (b"Analyst", b"Other"), (str(AT + 1).encode(), str(AT).encode()),
                         (batch[1]["digest"].encode(), b"0" * 64)):
            self.assertIn(old, saved)
            self.log.write_bytes(saved.replace(old, new))
            with self.assertRaises(application_log.Invalid):
                ledger.sync_log(self.folder, self.log)

    def test_locked_swap_before_publish_rolls_back(self):
        original = self.enroll()
        before = self.tables()
        fsync = os.fsync

        def swap(fd):
            fsync(fd)
            with closing(sqlite3.connect(self.db, timeout=0)) as db, self.assertRaises(sqlite3.OperationalError):
                db.execute("BEGIN IMMEDIATE")
            self.log.rename(self.root / "prior")
            self.write(attempt())

        with patch("os.fsync", side_effect=swap), self.assertRaises((ValueError, ledger.Blocked)):
            self.sync(event())
        self.assertEqual((self.root / "prior").read_bytes(), original)
        self.assertEqual(self.tables(), before)

    def test_v4_rejects_malformed_schema_and_records(self):
        for i, sql in enumerate(("DROP TABLE log_outcomes", "DELETE FROM log_outcomes",
                                 "UPDATE log_outcomes SET digest='bad'", "UPDATE log_outcomes SET job='missing'",
                                 "UPDATE log_outcomes SET day='2030-02-31'", "UPDATE log_outcomes SET at=-1",
                                 "UPDATE log_outcomes SET kind='offer'")):
            self.folder = self.root / str(i)
            self.db = self.folder / "ledger.sqlite3"
            self.enroll()
            self.sync(event())
            with closing(sqlite3.connect(self.db)) as db, db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (4,))
                db.execute(sql)
            with self.subTest(sql=sql), self.assertRaises(ledger.Blocked):
                ledger.recent(self.folder)
