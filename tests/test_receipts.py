"""Local version hints from fictional report rows and explicit file bytes."""

from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import jobhawk
from jobhawk import application_log, apply, cli, ledger, mail_receipts, pipeline, plans, resume
from test_application_log import HEADER, NOW, TODAY, row
from test_ledger import GREENHOUSE, OTHER as EAST


DAY = "2026-01-10"
CV = b"fictional_candidate@example.test\r\n\x00\xff"
OTHER = b"fictional_changed"
FORM = "Automatic Lever application"
EMAIL = "Email application with CV"
TEXT = "Approved email only"
GUIDANCE = "Short CV version comparison only. A match cannot prove file identity, submission or employer receipt."


def version(data):
    return plans.version({"path": "fictional_resume.pdf", "sha256": sha256(data).hexdigest()})


def report(jobs):
    return dict(mode="automatic", checked_at=DAY + "T00:00:00Z", jobs=jobs, target="fictional_target",
                run_id="b" * 24, recommendations=["fictional_advice"], errors=["fictional_error"])


def metadata(info, **changes):
    fields = ("st_dev", "st_ino", "st_mode", "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns")
    return SimpleNamespace(**{key: changes.get(key, getattr(info, key)) for key in fields})


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.cv = self.root / "renamed_copy.docx"
        self.cv.write_bytes(CV)
        self.source = self.root / "private_report.json"
        self.args = ["pipeline", self.source, "--compare-cv", self.cv, "--as-of", DAY]
        self.row = dict(status="submitted", approach=FORM, cv=version(CV))
        self.save(report([self.row]))
        for name in ("socket.getaddrinfo", "socket.socket", "subprocess.Popen", "sqlite3.connect",
                     "pathlib.Path.home", "jobhawk.resume.read_document", "jobhawk.plans.current",
                     "jobhawk.pilot._latest", "jobhawk.pilot.once", "jobhawk.timeline._storage"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))

    def save(self, data):
        self.source.write_text(json.dumps(data), encoding="utf-8")

    def invoke(self, args, *, plain=False, code=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            result = cli.main([*map(str, args), *([] if plain else ["--json"])])
        self.assertEqual(result, code)
        self.assertEqual(err.getvalue(), "")
        text = out.getvalue()
        for secret in ("fictional_", str(self.root), self.source.name, self.cv.name, "Traceback",
                       "b" * 24, sha256(CV).hexdigest()[:10], sha256(OTHER).hexdigest()[:10]):
            self.assertNotIn(secret, text)
        return text if plain else json.loads(text)

    def refuse(self, args):
        result = self.invoke(args, code=2)
        self.assertEqual(set(result), {"mode", "errors"})
        self.assertEqual(result["mode"], "pipeline")
        message, = result["errors"]
        self.assertTrue(message)
        self.assertIn(message, self.invoke(args, code=2, plain=True))

    def test_compare_versions_by_original_row_without_promoting_any_stage(self):
        raw = report([
            dict(self.row, status="recommended"),
            self.row,
            dict(status="sent", approach=EMAIL, cv=version(OTHER)),
            dict(status="sent", approach=TEXT, cv=version(CV)),
            dict(status="uncertain", approach="Cold email with CV", cv=version(CV)),
            dict(status="uncertain", approach=TEXT, cv=version(OTHER)),
            dict(status="held"),
            dict(status="submitted", approach="Automatic Workday application"),
            dict(status="sent", cv=version(CV)),
            dict(status="uncertain", approach=FORM, cv=version(OTHER)),
        ])
        self.save(raw)
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        attempts = [
            dict(id="A2", stage="submitted", version="matching"),
            dict(id="A3", stage="sent", version="changed"),
            dict(id="A4", stage="sent", version="no_attachment"),
            dict(id="A5", stage="uncertain", version="matching"),
            dict(id="A6", stage="uncertain", version="no_attachment"),
            dict(id="A8", stage="submitted", version="missing"),
            dict(id="A9", stage="sent", version="unknown"),
            dict(id="A10", stage="uncertain", version="changed"),
        ]
        base = pipeline.analyze(raw, as_of=DAY)
        self.assertEqual(self.invoke(self.args), dict(base, cv_comparison=dict(guidance=GUIDANCE, attempts=attempts)))
        self.assertEqual(self.invoke(self.args, plain=True), "\n".join([
            pipeline.render(base), "", GUIDANCE,
            "A2 | submitted | Matching version", "A3 | sent | Changed version",
            "A4 | sent | No attachment", "A5 | uncertain | Matching version",
            "A6 | uncertain | No attachment", "A8 | submitted | Missing version",
            "A9 | sent | Unknown method", "A10 | uncertain | Changed version", "",
        ]))
        self.assertEqual(self.invoke(["pipeline", self.source, "--as-of", DAY]), base)
        self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, before)
        self.cv.write_bytes(OTHER)
        changed = self.invoke(self.args)["cv_comparison"]["attempts"]
        self.assertEqual([item["version"] for item in changed],
                         ["changed", "matching", "no_attachment", "changed", "no_attachment",
                          "missing", "unknown", "matching"])

    def test_only_exact_compatible_methods_and_complete_suffixes_count(self):
        rows = [dict(self.row, status="uncertain", approach=value)
                for value in (None, [], True, {}, "", FORM + " ", "Automatic fictional_board application",
                              "fictional_" + EMAIL, TEXT + "\n")]
        rows.extend([dict(self.row, approach=EMAIL), dict(self.row, status="sent")])
        bad = [None, True, [], "", "fictional_resume.pdf", version(CV) + "\n",
               version(CV) + " trailing", "CV [123456789]", "CV [123456789ab]", "CV [zzzzzzzzzz]"]
        self.save(report(rows + [dict(self.row, cv=value) for value in bad]))
        result = self.invoke(self.args)
        self.assertEqual(result["cv_comparison"]["attempts"], [
            dict(id=f"A{i}", version="unknown", stage=row["status"]) for i, row in enumerate(rows, 1)
        ] + [dict(id=f"A{i}", version="missing", stage="submitted")
             for i in range(len(rows) + 1, len(rows) + len(bad) + 1)])

    def test_one_read_per_file_at_limits_and_no_report_directed_reads(self):
        trap = self.root / "fictional_embedded.docx"
        trap.write_bytes(OTHER)
        data = b"x" * resume._MAX_FILE
        self.cv.write_bytes(data)
        raw = report([dict(self.row, cv=version(data), letter=str(trap), path=str(trap))] * 500)
        self.source.write_bytes(json.dumps(raw).encode().ljust(512 * 1024))
        original = os.open
        opened = []

        def observe(path, flags, *args, **kwargs):
            if not flags & getattr(os, "O_DIRECTORY", 0):
                opened.append(Path(path).name)
            return original(path, flags, *args, **kwargs)

        with patch("os.open", side_effect=observe):
            result = self.invoke(self.args)
        self.assertEqual(opened, [self.source.name, self.cv.name])
        self.assertEqual(result["cv_comparison"]["attempts"], [
            dict(id=f"A{i}", stage="submitted", version="matching") for i in range(1, 501)
        ])

    def test_require_two_explicit_cli_files_and_a_valid_report_before_cv_read(self):
        with patch("os.open", side_effect=AssertionError):
            self.refuse(["pipeline", "--compare-cv", self.cv])
            self.refuse([*self.args, "--demo"])
            self.refuse([*self.args, "--compare-cv", self.cv])
            self.refuse([*self.args[:-1], "fictional_bad_date"])
            self.assertEqual(cli.main(list(map(str, self.args)), on_report=self.fail), 2)
        raw = report([self.row])
        valid = json.dumps(raw).encode()
        original = os.open

        def without_cv(path, *args, **kwargs):
            self.assertNotEqual(Path(path).name, self.cv.name)
            return original(path, *args, **kwargs)

        with patch("os.open", side_effect=without_cv):
            for value in ([], [dict(id="A1", date=DAY, channel="form", stage="sent")],
                          dict(raw, mode="fictional preview", jobs=[]), report([self.row] * 501),
                          dict(raw, checked_at="fictional_bad_date"), report([{"status": "fictional_stage"}])):
                self.save(value)
                self.refuse(self.args)
            for data in (b"", b"\xff", b"[" * 1200, b'{"mode":"automatic",' + valid[1:],
                         b'{"unused":NaN,' + valid[1:], valid.ljust(512 * 1024 + 1)):
                self.source.write_bytes(data)
                self.refuse(self.args)

    def test_windows_paths_checked_before_directory_access(self):
        from jobhawk import receipts

        report = PureWindowsPath("C:/fictional/report.json")
        with patch.object(receipts.dna, "_directory", side_effect=FileNotFoundError) as directory, \
                patch.object(os, "name", "nt"):
            # A normal path must pass validation even without Path.is_reserved on Python 3.15.
            with self.assertRaises(FileNotFoundError):
                receipts._read(report, 512 * 1024)
            for path in ("C:/fictional/CON.pdf", "C:/NUL/report.json", "C:/fictional/cv.docx:stream",
                         "C:relative.pdf", "//server/share/report.json"):
                with self.assertRaises(ValueError):
                    receipts._read(PureWindowsPath(path), 512 * 1024)
        directory.assert_called_once_with(report.parent)

    def test_windows_distinct_stable_path_and_handle_ctimes(self):
        fstat = os.fstat
        files = (self.source.stat(), self.cv.stat())

        def handle_info(fd):
            info = fstat(fd)
            for file in files:
                if os.path.samestat(info, file):
                    return metadata(info, st_ctime_ns=file.st_ctime_ns + 1)
            return info

        with patch("os.fstat", side_effect=handle_info):
            result = self.invoke(self.args)
        base = pipeline.analyze(report([self.row]), as_of=DAY)
        attempts = [dict(id="A1", stage="submitted", version="matching")]
        self.assertEqual(result, dict(base, cv_comparison=dict(guidance=GUIDANCE, attempts=attempts)))

    def test_reject_ctime_change_within_either_source(self):
        from jobhawk import receipts

        target = self.source.stat()
        for name in ("stat", "fstat"):
            original = getattr(os, name)
            seen = False

            def changing_info(*args, **kwargs):
                nonlocal seen
                info = original(*args, **kwargs)
                if os.path.samestat(info, target):
                    if seen:
                        return metadata(info, st_ctime_ns=info.st_ctime_ns + 1)
                    seen = True
                return info

            with self.subTest(source=name), patch.object(os, name, side_effect=changing_info):
                with self.assertRaises(ValueError):
                    receipts._read(self.source, 512 * 1024)

    def test_mismatched_handle_rejected_before_read(self):
        from jobhawk import receipts

        target = self.source.stat()
        fdopen, fstat = os.fdopen, os.fstat

        @contextmanager
        def unreadable(*args, **kwargs):
            with fdopen(*args, **kwargs) as stream:
                yield SimpleNamespace(fileno=stream.fileno, read=self.fail)

        for field in ("st_ino", "st_size", "st_mtime_ns"):
            def mismatched(fd):
                info = fstat(fd)
                if os.path.samestat(info, target):
                    return metadata(target, **{field: getattr(target, field) + 1})
                return info

            with self.subTest(field=field), patch("os.fdopen", unreadable), patch("os.fstat", mismatched):
                with self.assertRaises(ValueError):
                    receipts._read(self.source, 512 * 1024)

    def test_refuse_unsafe_inputs_and_replacement_after_stat(self):
        for candidate in (self.root, self.root / "fictional_missing", self.source):
            self.refuse(["pipeline", self.source, "--compare-cv", candidate])
        for data in (b"", b"x" * (resume._MAX_FILE + 1)):
            self.cv.write_bytes(data)
            self.refuse(self.args)
        self.cv.write_bytes(CV)
        for index, target in enumerate((self.cv, self.source)):
            link = self.root / f"hard{index}"
            os.link(target, link)
            self.refuse(self.args)
            link.unlink()
        original = os.open

        def swap(path, *args, **kwargs):
            if Path(path).name == self.cv.name:
                self.cv.rename(self.root / "old")
                self.cv.write_bytes(CV)
            return original(path, *args, **kwargs)

        with patch("os.open", side_effect=swap):
            self.refuse(self.args)
        self.assertEqual((self.root / "old").read_bytes(), CV)

    def test_refuse_file_and_parent_symlinks(self):
        link = self.root / "fictional_link"
        try:
            link.symlink_to(self.cv)
        except OSError:
            if os.name == "nt":
                self.skipTest("Windows symlinks unavailable")  # check-tests: allow only if Windows denies symlink creation
            raise
        self.refuse(["pipeline", self.source, "--compare-cv", link])
        link.unlink()
        link.symlink_to(self.source)
        self.refuse(["pipeline", link, "--compare-cv", self.cv])
        link.unlink()
        link.symlink_to(self.root, target_is_directory=True)
        self.refuse(["pipeline", link / self.source.name, "--compare-cv", self.cv])
        self.refuse(["pipeline", self.source, "--compare-cv", link / self.cv.name])


NOTE = "Submitted once, no confirmation received."
ASSERTION = dict(id="fictional_individual", day=TODAY, company="North Studio", role="Analyst",
                 kind="application_received")
DIGEST = sha256(b"fictional_individual").hexdigest()


def attempt(url=GREENHOUSE, result=NOTE, title="North Studio, Analyst", day=TODAY):
    return row(url, result, name=title, day=day)


def marked_attempt(url=GREENHOUSE, day=TODAY):
    text = attempt(url, day=day)
    fields = [part.strip() for part in text.split("|")]
    marker = application_log.receipt_marker("gmail", DIGEST, day, fields[2], fields[3], NOTE)
    return text.replace(NOTE, NOTE + marker)


class MailReceiptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch("time.time", return_value=NOW))
        for name in ("socket.getaddrinfo", "socket.socket", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.folder = apply._folder()
        self.db = self.folder / "ledger.sqlite3"
        self.log = self.root / "LOG.md"
        self.mail = Mock(spec=["plan", "match"])
        self.enterContext(patch.object(jobhawk, "mail_receipts", self.mail, create=True))
        self.mail.plan.return_value = {"queries": ["fictional bounded query"]}
        self.mail.match.return_value = {7: DIGEST}

    def write(self, *entries):
        raw = ("\ufeff" + HEADER.replace("\n", "\r\n") + "".join(entries).rstrip("\n")).encode()
        self.log.write_bytes(raw)
        self.log.chmod(0o644)
        return raw

    def enroll(self, *entries):
        original = self.write(*(entries or [attempt()]))
        ledger.sync_log(self.folder, self.log, days=13)
        return original

    def snapshot(self):
        with closing(sqlite3.connect(self.db)) as db:
            version, = db.execute("PRAGMA user_version").fetchone()
            names = ["applications", "logged", "log_employers", "log_sync"]
            if version == 3:
                names.append("log_receipts")
            return {"version": version, **{name: db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                                           for name in names}}

    def invoke(self, *options, data=None, code=0, plain=False):
        if data is None:
            data = json.dumps([ASSERTION]).encode()
        stream = BytesIO(data) if type(data) is bytes else data
        args = ["applications", *options] + ([] if plain else ["--json"])
        with patch("sys.stdin", stream), redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            try:
                actual = cli.main(args)
            except SystemExit as exc:
                actual = exc.code
        self.assertEqual(actual, code, out.getvalue())
        for private in (str(self.root), "fictional_individual", "private", "http", DIGEST, "Traceback"):
            self.assertNotIn(private, out.getvalue() + err.getvalue())
        if not plain:
            self.assertEqual(err.getvalue(), "")
            result = json.loads(out.getvalue())
            if code:
                self.assertEqual(set(result), {"error", "rows"})
            return result

    def test_plan_includes_every_attempt_and_only_explicit_safe_alternate_titles(self):
        self.enroll(attempt(result=NOTE + " It displayed Application received for Data & Risk on CATS requisition 31.",
                            title="[North Studio, Analyst, Team](notes.md)"),
                    attempt(EAST, "Sent once. Mail at 2:17 p.m. Eastern uses Analyst II. This is the same submission.",
                            "East, Analyst"),
                    attempt(None, "Applied.", "West, Analyst"),
                    attempt(None, NOTE + " It displayed Application received for bad@example.test on CATS requisition 1."
                            " Mail at 8:41 a.m. Eastern uses /private/notes. This is the same submission.",
                            "South, Analyst"),
                    attempt(None, "Held."))
        before = self.db.read_bytes(), self.log.read_bytes()
        self.assertEqual(self.invoke("--receipt-plan", "outlook", data=Mock(read=self.fail)),
                         self.mail.plan.return_value)
        self.mail.plan.assert_called_once_with([
            dict(line=7, company="North Studio", role="Analyst, Team", day=TODAY, aliases=["Data & Risk"],
                 status="unconfirmed", used=""),
            dict(line=8, company="East", role="Analyst", day=TODAY, aliases=["Analyst II"], status="sent", used=""),
            dict(line=9, company="West", role="Analyst", day=TODAY, aliases=[], status="confirmed", used=""),
            dict(line=10, company="South", role="Analyst", day=TODAY, aliases=[], status="unconfirmed", used="")
        ], "outlook")
        self.assertEqual((self.db.read_bytes(), self.log.read_bytes()), before)

    def test_explicit_receipt_titles_without_a_time_zone_and_no_guessed_aliases(self):
        self.enroll(attempt(result=NOTE + " Receipt title: [Risk & Data, Lead]."),
                    attempt(EAST, NOTE + " Receipt title: [Product Analyst II]."),
                    attempt(None, NOTE + " The team uses Lead. This is the same submission. Description: Analyst.",
                            "West, Analyst"),
                    attempt(None, NOTE + " Mail at 9:13 a.m. Pacific uses Analyst III. This is the same submission.",
                            "South, Analyst"))
        self.invoke("--receipt-plan", "gmail")
        rows, _ = self.mail.plan.call_args.args
        self.assertEqual([r["aliases"] for r in rows], [["Risk & Data, Lead"], ["Product Analyst II"], [],
                                                       ["Analyst III"]])

    def test_plain_confirmation_prose_does_not_require_a_machine_marker(self):
        first = attempt(result=NOTE + " Confirmed by Gmail.").replace("private notes", "Confirmed by Outlook.")
        second = attempt(EAST, NOTE + " Confirmed by Outlook.", "East, Analyst")
        raw = self.write(first, second).replace(b"Local notes.", b"Confirmed by Gmail.")
        self.log.write_bytes(raw)
        ledger.sync_log(self.folder, self.log)
        self.assertEqual([(r["job"], r["status"]) for r in ledger.recent(self.folder)],
                         [("43", "unconfirmed"), ("42", "unconfirmed")])
        self.assertEqual(self.snapshot()["version"], 2)
        self.assertEqual(self.log.read_bytes(), raw)

    def test_real_matcher_keeps_competing_titles_before_followup_sentences(self):
        self.enroll(attempt(title="North Studio, Research Analyst"),
                    attempt(GREENHOUSE + "1", NOTE + " Receipt title: [Research Analyst]. Follow up next week."
                            " Receipt title: [Analyst]. Keep the original notes.", "North Studio, Associate"))
        before = self.db.read_bytes(), self.log.read_bytes()
        with patch.object(jobhawk, "mail_receipts", mail_receipts):
            data = json.dumps([dict(ASSERTION, role="Research Analyst")]).encode()
            self.assertEqual(self.invoke("--sync-receipts", "gmail", "--dry-run", data=data),
                             dict(provider="gmail", dry_run=True, matched=0, rows=[]))
            pending = self.invoke("--receipt-plan", "gmail")["pending"]
            self.assertEqual([r["aliases"] for r in pending], [[], ["Research Analyst", "Analyst"]])
        self.assertEqual((self.db.read_bytes(), self.log.read_bytes()), before)

    def test_real_matcher_never_shortens_an_abbreviated_receipt_title(self):
        with patch.object(jobhawk, "mail_receipts", mail_receipts):
            for short in ("Sales Rep", "Software Eng"):
                with self.subTest(short=short):
                    title = short + ". II"
                    data = json.dumps([dict(ASSERTION, role=short)]).encode()
                    self.enroll(attempt(result=f"{NOTE} Receipt title: {title}."))
                    self.invoke("--sync-receipts", "gmail", "--dry-run", data=data, code=2)
                    self.enroll(attempt(result=f"{NOTE} Receipt title: [{title}]. Follow up next week."))
                    self.assertEqual(self.invoke("--receipt-plan", "gmail")["pending"][0]["aliases"], [title])
                    self.assertEqual(self.invoke("--sync-receipts", "gmail", "--dry-run", data=data)["rows"], [])
                    exact = json.dumps([dict(ASSERTION, role=title)]).encode()
                    self.assertEqual(self.invoke("--sync-receipts", "gmail", "--dry-run", data=exact)["rows"], [7])

    def test_real_matcher_refuses_a_competing_unbracketed_alias(self):
        self.enroll(attempt(title="North Studio, Software Eng. II"),
                    attempt(GREENHOUSE + "1", NOTE + " Receipt title: Software Eng. II. Follow up next week.",
                            "North Studio, Associate"))
        before = self.snapshot(), self.log.read_bytes()
        with patch.object(jobhawk, "mail_receipts", mail_receipts):
            data = json.dumps([dict(ASSERTION, role="Software Eng. II")]).encode()
            self.invoke("--sync-receipts", "outlook", "--dry-run", data=data, code=2)
            self.invoke("--sync-receipts", "outlook", data=data, code=2)
        self.assertEqual((self.snapshot(), self.log.read_bytes()), before)

    def test_malformed_or_unsafe_receipt_titles_block_only_receipt_processing(self):
        from jobhawk import receipts

        for field in ("Analyst.", "[] .", "[Analyst]", "[[Analyst]].", "[Analyst] II.", "[Missing.",
                      "[bad@example.test].", "[/private/notes].", "[Analyst 1234567].", "[Application received].",
                      "[" + "Lead " * 33 + "Analyst].", "[Valid]. Receipt title: Unbracketed."):
            with self.subTest(field=field):
                result = NOTE + " Receipt title: " + field
                self.enroll(attempt(result=result))
                self.assertEqual(ledger.recent(self.folder)[0]["status"], "unconfirmed")
                with self.assertRaises(ValueError):
                    receipts._aliases(result)
                self.invoke("--receipt-plan", "gmail", code=2)
                self.invoke("--sync-receipts", "gmail", "--dry-run", code=2)
        self.mail.plan.assert_not_called()
        self.mail.match.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow real matcher with anchored log writes
    def test_real_matcher_rejects_reuse_after_removal_and_log_switch(self):
        opts = ("--sync-receipts", "gmail")
        self.enroll()
        with patch.object(jobhawk, "mail_receipts", mail_receipts):
            self.assertEqual(self.invoke(*opts, "--dry-run")["rows"], [7])
            self.assertEqual(self.snapshot()["version"], 2)
            self.assertEqual(self.invoke(*opts)["rows"], [7])
            self.enroll(attempt(GREENHOUSE + "1"))
            original = self.snapshot(), self.log.read_bytes()
            self.assertEqual(self.invoke(*opts), dict(provider="gmail", dry_run=False, matched=0, rows=[]))
            self.assertEqual((self.snapshot(), self.log.read_bytes()), original)
            ledger.stop_log_sync(self.folder)
            self.assertEqual(self.snapshot()["log_sync"], [("", "", 13)])
            self.log = self.root / "replacement.md"
            self.enroll(attempt(GREENHOUSE + "2"))
            original = self.snapshot(), self.log.read_bytes()
            for extra in (["--dry-run"], []):
                self.assertEqual(self.invoke(*opts, *extra)["rows"], [])
            self.assertEqual((self.snapshot(), self.log.read_bytes()), original)
            self.assertEqual(original[0]["log_receipts"],
                             [(sha256(b"gmail\nfictional_individual").hexdigest(), "greenhouse", "42", TODAY)])
            with self.assertRaisesRegex(ledger.Blocked, "cooldown"):
                ledger.check(self.folder, GREENHOUSE + "3")
            fresh = json.dumps([dict(ASSERTION, id="another_individual")]).encode()
            self.assertEqual(self.invoke(*opts, data=fresh)["rows"], [7])
            self.assertEqual([(r["job"], r["status"], r["time"]) for r in ledger.recent(self.folder)],
                             [("422", "confirmed", TODAY), ("421", "unconfirmed", TODAY), ("42", "confirmed", TODAY)])

    def test_marked_import_binds_original_posting_and_day_across_later_attempts(self):
        earlier = "2029-12-30"
        self.enroll(attempt(day=earlier))
        self.write(marked_attempt(day=earlier))
        before = self.snapshot()
        ledger.sync_log(self.folder, self.log, dry_run=True)
        self.assertEqual(self.snapshot(), before)
        ledger.recent(self.folder)
        self.assertEqual(self.snapshot()["version"], 3)
        self.enroll(attempt())
        before = self.snapshot()
        self.assertEqual(before["log_receipts"], [(DIGEST, "greenhouse", "42", earlier)])
        self.assertEqual(ledger.recent(self.folder)[0]["status"], "unconfirmed")
        for entry in (marked_attempt(), marked_attempt(GREENHOUSE + "1", day=earlier)):
            self.write(entry)
            for dry_run in (True, False):
                with self.assertRaises(application_log.Invalid):
                    ledger.sync_log(self.folder, self.log, dry_run=dry_run)
                self.assertEqual(self.snapshot(), before)

    def test_v3_rejects_invalid_schema_or_receipt_records(self):
        self.write(marked_attempt())
        for i, statement in enumerate(("DROP TABLE log_receipts", "UPDATE log_receipts SET job='99'",
                                      "UPDATE log_receipts SET digest='invalid'", "UPDATE log_receipts SET day='bad'",
                                      "UPDATE log_receipts SET day='2030-02-30'",
                                      "UPDATE applications SET status='unconfirmed'")):
            folder = self.root / str(i)
            ledger.sync_log(folder, self.log)
            path = folder / "ledger.sqlite3"
            with closing(sqlite3.connect(path)) as db, db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
                db.execute(statement)
            before = path.read_bytes()
            with self.subTest(statement=statement), self.assertRaises(ledger.Blocked):
                ledger.recent(folder)
            self.assertEqual(path.read_bytes(), before)

    def test_non_posix_refuses_writes_before_reading_evidence(self):
        original = self.enroll()
        before = self.snapshot()
        with patch("jobhawk.receipts.os", wraps=os) as platform, patch(
                "jobhawk.receipts._evidence", side_effect=AssertionError):
            platform.name = "nt"
            self.invoke("--sync-receipts", "gmail", code=2)
        self.mail.match.assert_not_called()
        self.assertEqual((self.snapshot(), self.log.read_bytes()), (before, original))

    def test_dry_run_strict_evidence_and_no_implicit_refresh(self):
        self.enroll()
        self.write(attempt(), attempt(EAST))
        before = self.db.read_bytes(), self.log.read_bytes()
        with patch("os.replace", side_effect=AssertionError), patch("sqlite3.connect", wraps=sqlite3.connect) as opened:
            self.assertEqual(self.invoke("--sync-receipts", "gmail", "--dry-run"),
                             dict(provider="gmail", dry_run=True, matched=1, rows=[7]))
            self.invoke("--receipt-plan", "outlook")
        for call in opened.call_args_list:
            self.assertTrue(call.args[0].endswith("?mode=ro"), call.args)
        expected = dict(company="North Studio", role="Analyst", day=TODAY, aliases=[], used="")
        self.mail.match.assert_called_once_with([dict(expected, line=7, status="unconfirmed"),
                                                dict(expected, line=8, status="ineligible")], "gmail", [ASSERTION])
        self.assertEqual((self.db.read_bytes(), self.log.read_bytes()), before)

    def test_no_enrollment_no_read_or_creation_and_stopped_binding_refused(self):
        self.write(attempt())
        for flag in ("--receipt-plan", "--sync-receipts"):
            self.invoke(flag, "gmail", data=Mock(read=self.fail), code=2)
        self.assertFalse(self.folder.exists())
        ledger.reserve(self.folder, EAST, mode="manual")
        self.invoke("--receipt-plan", "outlook", code=2)
        self.enroll()
        ledger.stop_log_sync(self.folder)
        self.invoke("--sync-receipts", "outlook", data=Mock(read=self.fail), code=2)
        self.mail.plan.assert_not_called()
        self.mail.match.assert_not_called()

    def test_revalidate_enrollment_and_source_after_bounded_read(self):
        for change in ("stop", "replace"):
            original = self.enroll()
            stream = BytesIO(json.dumps([ASSERTION]).encode())

            def edit(limit):
                self.assertEqual(limit, 512 * 1024 + 1)
                if change == "stop":
                    ledger.stop_log_sync(self.folder)
                else:
                    self.log.rename(self.root / "old")
                    self.write(attempt())
                return stream.getvalue()

            with patch.object(stream, "read", side_effect=edit) as read:
                self.invoke("--sync-receipts", "gmail", "--dry-run", data=stream, code=2)
                read.assert_called_once()
            self.mail.match.assert_not_called()
            self.assertEqual(self.log.read_bytes(), original)

    def test_bounded_match_pass_and_refuse_oversized_marked_line(self):
        self.enroll(*(attempt(GREENHOUSE + str(i)) for i in range(100)))
        self.mail.match.return_value = {}
        self.assertEqual(self.invoke("--sync-receipts", "gmail", "--dry-run"),
                         dict(provider="gmail", dry_run=True, matched=0, rows=[]))
        self.mail.match.assert_called_once()
        self.assertEqual([r["line"] for r in self.mail.match.call_args.args[0]], list(range(7, 107)))
        text = attempt().rstrip("\n")
        original = self.enroll(text.replace(NOTE, NOTE + "x" * (16384 - len(text))))
        self.mail.match.return_value = {7: DIGEST}
        self.invoke("--sync-receipts", "gmail", "--dry-run", code=2)
        self.assertEqual(self.log.read_bytes(), original)

    def test_refuse_cli_conflicts_and_nonlocal_use(self):
        for options in (("--receipt-plan", "fictional_individual"), ("--sync-receipts", "other"),
                        ("--receipt-plan", "gmail", "--sync-receipts", "gmail"),
                        ("--sync-receipts", "gmail", "--sync-receipts", "outlook"),
                        ("--sync-receipts", "gmail", "--company", "fictional_individual"),
                        ("--receipt-plan", "outlook", "--dry-run"), ("--sync-receipts", "gmail", "--limit", "20"),
                        ("--sync-receipts", "gmail", "--cooldown-days", "7")):
            self.invoke(*options, code=2)
        for flag in ("--receipt-plan", "--sync-receipts"):
            self.invoke(flag, "gmail", code=2, plain=True)
            self.assertEqual(cli.main(["applications", flag, "gmail", "--json"], on_report=self.fail), 2)
        self.assertFalse(self.folder.exists())

    def test_strict_bounded_json_redacts_and_refuses_bad_match_output(self):
        self.enroll()
        before = self.snapshot(), self.log.read_bytes()
        opts = ("--sync-receipts", "outlook", "--dry-run")
        for bad in (b"", b"{}", b'[{"id":"fictional_individual","id":"other"}]', b"[NaN]", b"[Infinity]",
                    b"[" * 2000, b"\xff", b"[] extra", b"[]".ljust(512 * 1024 + 1)):
            self.invoke(*opts, data=bad, code=2)
        self.mail.match.assert_not_called()
        self.mail.match.side_effect = ValueError("fictional_individual")
        self.invoke(*opts, code=2)
        self.mail.match.side_effect = None
        for bad in ({True: DIGEST}, {"7": DIGEST}, {99: DIGEST}, {7: "A" * 64}, {7: "x"}, []):
            self.mail.match.return_value = bad
            self.invoke(*opts, code=2)
        self.assertEqual((self.snapshot(), self.log.read_bytes()), before)

    def test_duplicate_stale_wrong_employer_unsynced_and_native_are_never_eligible(self):
        ledger.reserve(self.folder, EAST, mode="browser", company="east")
        self.enroll(attempt(), attempt(EAST), attempt(GREENHOUSE + "1"), attempt(GREENHOUSE + "2"),
                    attempt(GREENHOUSE + "3", "Sent once."), attempt(GREENHOUSE + "4", "Submitted once."))
        self.write(attempt(), attempt(EAST), attempt(GREENHOUSE + "1", day="2029-12-31"),
                   attempt(GREENHOUSE + "2", title="North Group, Analyst"), attempt(GREENHOUSE + "3"),
                   attempt(GREENHOUSE + "4"), attempt(GREENHOUSE + "5"), attempt(title="North Studio, Associate"))
        before = self.snapshot(), self.log.read_bytes()
        self.invoke("--receipt-plan", "gmail")
        rows, _ = self.mail.plan.call_args.args
        self.assertEqual([(r["line"], r["status"]) for r in rows], [(i, "ineligible") for i in range(7, 15)])
        for line in range(7, 15):
            self.mail.match.return_value = {line: DIGEST}
            self.invoke("--sync-receipts", "gmail", "--dry-run", code=2)
        self.assertEqual((self.snapshot(), self.log.read_bytes()), before)

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow dir_fd replacement and mode bits
    def test_atomic_batch_preserves_bytes_and_waits_replays_and_refuses_reuse(self):
        first = attempt().replace(" | private notes", "\t  | private notes").replace("\n", "\r\n")
        original = self.enroll(first, attempt(EAST, title="East, Lead"), attempt(None, title="West, Analyst"))
        before = self.snapshot()
        opts = ("--sync-receipts", "outlook")
        batch = json.dumps([ASSERTION, dict(ASSERTION, id="fictional_other", company="East", role="Lead")]).encode()
        self.mail.match.return_value = {7: DIGEST, 8: DIGEST}
        self.invoke(*opts, data=batch, code=2)
        self.assertEqual((self.snapshot(), self.log.read_bytes()), (before, original))
        self.mail.match.return_value = {8: "c" * 64, 7: DIGEST}
        self.invoke(*opts, code=2)
        self.assertEqual((self.snapshot(), self.log.read_bytes()), (before, original))
        self.assertEqual(self.invoke(*opts, data=batch), dict(provider="outlook", dry_run=False, matched=2, rows=[7, 8]))
        after = self.log.read_bytes()
        expected = original.split(b"\n")
        for i, digest in enumerate((DIGEST, "c" * 64), 6):
            marker = re.search(rb" Confirmed by Outlook\. <!-- jobhawk-receipt:outlook:" + digest.encode()
                               + rb":[0-9a-f]{32} -->", after.split(b"\n")[i])
            self.assertIsNotNone(marker)
            expected[i] = expected[i].replace(NOTE.encode(), NOTE.encode() + marker[0])
        self.assertEqual(after, b"\n".join(expected))
        self.assertEqual(stat.S_IMODE(self.log.stat().st_mode), 0o600)
        for i in (0, 1):
            before["applications"][i] = (*before["applications"][i][:-1], "confirmed")
        before.update(version=3, log_receipts=[(DIGEST, "greenhouse", "42", TODAY),
                                               ("c" * 64, "greenhouse", "43", TODAY)])
        self.assertEqual(self.snapshot(), before)
        with patch("os.replace", side_effect=AssertionError):
            self.assertEqual(self.invoke(*opts, data=batch), dict(provider="outlook", dry_run=False, matched=0, rows=[]))
        rows = self.mail.match.call_args.args[0]
        self.assertEqual([(r["used"], r["status"]) for r in rows],
                         [(DIGEST, "confirmed"), ("c" * 64, "confirmed"), ("", "unconfirmed")])
        self.mail.match.return_value = {9: DIGEST}
        self.invoke(*opts, code=2)
        ledger.sync_log(self.folder, self.log, days=13)
        self.assertEqual((self.snapshot(), self.log.read_bytes()), (before, after))

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow reimport after anchored rename
    def test_marker_reimport_cannot_confirm_a_browser_or_move_to_another_row(self):
        self.enroll()
        self.invoke("--sync-receipts", "gmail")
        saved = self.log.read_bytes()
        marker = re.search(rb" Confirmed by Gmail\. <!-- jobhawk-receipt:gmail:" + DIGEST.encode()
                           + rb":[0-9a-f]{32} -->", saved)
        self.assertIsNotNone(marker)
        self.assertIn(NOTE.encode() + marker[0], saved)
        other = self.root / "other"
        ledger.reserve(other, GREENHOUSE, mode="browser", company="northstudio")
        before = ledger.recent(other)
        ledger.sync_log(other, self.log)
        self.assertEqual(ledger.recent(other), before)
        for old, new in ((b"Analyst", b"Lead"), (TODAY.encode(), b"2029-12-31"), (b"jobs/42", b"jobs/43"),
                         (b"Confirmed by Gmail.", b"Confirmed by Outlook."), (b" Confirmed by Gmail.", b""),
                         (b"<!--", b"<!-"), (b" -->", b" --"), (marker[0], marker[0] * 2),
                         (marker[0] + b" | private notes", b" | private notes" + marker[0]),
                         (b"gmail", b"outlook"), (DIGEST.encode(), b"0" * 64), (NOTE.encode(), b"Sent once.")):
            changed = saved.replace(old, new)
            self.assertNotEqual(saved, changed)
            self.log.write_bytes(changed)
            with self.assertRaises(application_log.Invalid):
                ledger.sync_log(self.folder, self.log)
        moved = saved.replace(marker[0], b"").replace(b"Local notes.", b"Local notes." + marker[0])
        self.log.write_bytes(moved)
        with self.assertRaises(application_log.Invalid):
            ledger.sync_log(self.folder, self.log)

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow dir_fd staging and cleanup
    def test_stage_setup_failure_closes_descriptor_and_cleans_only_its_file(self):
        from jobhawk import receipts

        before = set(self.root.iterdir())
        with receipts.dna._directory(self.root) as (_, directory, _):
            for operation in ("fdopen", "fstat"):
                original = getattr(os, operation)
                failed = []

                def fail_once(fd, *args, **kwargs):
                    if not failed:
                        failed.append(fd)
                        raise OSError("staging error")
                    return original(fd, *args, **kwargs)

                with self.subTest(operation=operation), patch.object(os, operation, fail_once):
                    with self.assertRaisesRegex(OSError, "staging error"):
                        receipts._publish(None, directory, b"fictional", self.fail)
                try:
                    os.fstat(failed[0])
                except OSError:
                    pass
                else:
                    os.close(failed[0])
                    self.fail("Staging descriptor left open")
                self.assertEqual(set(self.root.iterdir()), before)

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow POSIX fsync and rename faults
    def test_forced_source_swap_and_rename_failure_roll_back_without_temp_leaks(self):
        original = self.enroll()
        before = self.snapshot()
        with patch("os.replace", side_effect=OSError("fictional_individual")):
            self.invoke("--sync-receipts", "gmail", code=2)
        self.mail.match.assert_called_once()
        self.assertEqual((self.snapshot(), self.log.read_bytes()), (before, original))
        sync = os.fsync

        def replace_at_flush(fd):
            sync(fd)
            self.log.rename(self.root / "preserved")
            self.write(attempt(EAST))

        with patch("os.fsync", side_effect=replace_at_flush):
            self.invoke("--sync-receipts", "gmail", code=2)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.root / "preserved").read_bytes(), original)
        self.assertIn(EAST.encode(), self.log.read_bytes())
        self.assertEqual(set(self.root.iterdir()), {self.log, self.folder.parent, self.root / "preserved"})

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow dir_fd staging inode swap
    def test_foreign_staged_file_cannot_replace_log_or_be_cleaned_up(self):
        original = self.enroll()
        before = self.snapshot()
        temp = self.root / (".jobhawk-" + "1" * 32 + ".tmp")
        verify = application_log.Source.verify

        def swap(source):
            verify(source)
            if temp.exists():
                temp.rename(self.root / "moved")
                temp.write_bytes(b"foreign")

        with patch("jobhawk.receipts.secrets.token_hex", return_value="1" * 32), \
                patch.object(application_log.Source, "verify", swap):
            self.invoke("--sync-receipts", "gmail", code=2)
        self.assertEqual((self.snapshot(), self.log.read_bytes()), (before, original))
        self.assertEqual(temp.read_bytes(), b"foreign")

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow swap at POSIX staging fsync
    def test_replaced_enrollment_blocks_publication_while_sql_writer_is_held(self):
        original = self.enroll()
        before = self.snapshot()
        sync = os.fsync
        enrollment = self.folder / "log-sync.enrolled"

        def swap(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                with closing(sqlite3.connect(self.db, timeout=0)) as contender, self.assertRaises(sqlite3.OperationalError):
                    contender.execute("BEGIN IMMEDIATE")
                enrollment.rename(self.folder / "prior")
                enrollment.touch(mode=0o600)

        with patch("os.fsync", side_effect=swap):
            self.invoke("--sync-receipts", "gmail", code=2)
        self.assertTrue((self.folder / "prior").exists())
        self.assertEqual((self.snapshot(), self.log.read_bytes()), (before, original))

    @unittest.skipUnless(os.name == "posix", "POSIX writes")  # check-tests: allow directory fsync interruption
    def test_interruption_after_publish_rolls_sql_back_and_normal_refresh_repairs_it(self):
        self.enroll()
        before = self.snapshot()
        sync = os.fsync

        def fail_directory_sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError("fictional_individual")
            sync(fd)

        with patch("os.fsync", side_effect=fail_directory_sync):
            self.invoke("--sync-receipts", "gmail", code=2)
        self.assertIn(DIGEST.encode(), self.log.read_bytes())
        self.assertEqual(self.snapshot(), before)
        self.invoke("--receipt-plan", "outlook", code=2)
        ledger.recent(self.folder)
        before["applications"][0] = (*before["applications"][0][:-1], "confirmed")
        before.update(version=3, log_receipts=[(DIGEST, "greenhouse", "42", TODAY)])
        self.assertEqual(self.snapshot(), before)
        self.enroll(attempt(GREENHOUSE + "1"))
        repaired = self.snapshot(), self.log.read_bytes()
        self.assertEqual(self.invoke("--sync-receipts", "gmail")["rows"], [])
        self.assertEqual((self.snapshot(), self.log.read_bytes()), repaired)
