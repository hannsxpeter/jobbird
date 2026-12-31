"""Offline timeline CLI in a fresh fictional home for each test."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from jobbird import pipeline, timeline


TODAY = "2030-04-12"
START = "2030-04-01"
PRIVATE = "private@example.test"
RUN = "ba" * 12


def report(*statuses, **changes):
    jobs = [dict(status=s, company=PRIVATE, url="https://example.test/private", cv="private.pdf")
            for s in statuses]
    data = dict(mode="automatic", run_id=RUN, checked_at=START + "T09:00:00Z", jobs=jobs, errors=[PRIVATE])
    return {**data, **changes}


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.home / (PRIVATE + ".json")
        self.base = self.home / ".jobbird"
        self.folder = self.base / "autopilot"
        self.file = self.folder / "timeline.json"
        self.enterContext(patch("pathlib.Path.home", return_value=self.home))
        clock = self.enterContext(patch("jobbird.timeline.datetime", wraps=datetime))
        clock.now.return_value = datetime(2030, 4, 12, 10, tzinfo=timezone.utc)
        for name in ("socket.getaddrinfo", "socket.socket", "subprocess.Popen", "builtins.input",
                     "jobbird.pilot.once", "jobbird.pilot._latest", "jobbird.plans.current",
                     "jobbird.plans.setup", "jobbird.ledger.reserve", "jobbird.reports.email"):
            self.enterContext(patch(name, side_effect=AssertionError("Unexpected external access")))
        self.parser = argparse.ArgumentParser(prog="jobbird", allow_abbrev=False)
        timeline.arguments(self.parser.add_subparsers(dest="mode", required=True))

    def cli(self, *argv, code=0, plain=False):
        args = self.parser.parse_args(["timeline", *map(str, argv), *([] if plain else ["--json"])])
        self.assertEqual(args.mode, "timeline")
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            self.assertEqual(timeline.command(args), code)
        for token in (PRIVATE, str(self.home), RUN, "private.pdf", "example.test/private", "Traceback"):
            self.assertNotIn(token, out.getvalue() + err.getvalue())
        if plain:
            return out.getvalue() + err.getvalue()
        self.assertEqual(err.getvalue(), "")
        data = json.loads(out.getvalue())
        self.assertEqual(data["mode"], "timeline")
        if code:
            self.assertEqual(set(data), {"mode", "errors"})
            self.assertTrue(data["errors"][0])
        return data

    def load(self, data, **options):
        self.source.write_text(json.dumps(data), encoding="utf-8")
        return self.cli("import", self.source, **options)

    def record(self, label, stage, day=TODAY, *extra, **options):
        return self.cli("record", label, stage, "--date", day, *extra, **options)

    def test_empty_show_and_ignored_reports_create_nothing(self):
        empty = self.cli("show")
        self.assertEqual((empty["current"], empty["receipts"], empty["due"], empty["total"]), ([], [], [], 0))
        self.assertIn("~/.jobbird/autopilot/timeline.json", self.cli("show", plain=True))
        for data in (report("manual", "held", "recommended", "skipped", "deferred"),
                     report(mode="waiting"), report("recommended", mode="review"),
                     report("manual", mode="fictional preview", run_id="demo")):
            result = self.load(data)
            self.assertEqual((result["added"], result["receipts"], result["skipped"]), (0, [], len(data["jobs"])))
        self.assertFalse(self.base.exists())

    def test_windows_paths_are_checked_before_open_even_without_path_is_reserved(self):
        # PureWindowsPath exercises the Windows spelling on every CI host.
        with (patch.object(os, "name", "nt"),
              patch.object(timeline.dna, "_directory", side_effect=AssertionError("Unexpected open"))):
            for name in (r"C:run.json", r"C:\CON\run.json", r"logs\NUL.json", r"logs:ads\run.json",
                         r"logs\run.json:stream", r"\\host\share\run.json"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    timeline._project(PureWindowsPath(name), TODAY)

    def test_local_file_path_rules(self):
        from jobbird.localfiles import safe_path

        for name in ("", "/", "..", "//server/file"):
            self.assertFalse(safe_path(PurePosixPath(name)))
        for name in ("", "C:/", "C:run.json", "//server/share/run.json", r"\\?\C:\run.json",
                     "C:/log:stream/run.json", "file.json:stream", "con.txt", "NUL/run.json",
                     "C:/logs/LpT1.csv/run.json", "logs/COM¹.txt", "AUX .json", "dir./data",
                     'logs/a"b.json', "dir /data", "logs/?/file"):
            with self.subTest(name=name):
                self.assertFalse(safe_path(PureWindowsPath(name)))
        for name in ("run.json", "logs/console/run.json", "C:/reports/day 1/run.json", "auxiliary/CV.pdf"):
            self.assertTrue(safe_path(PureWindowsPath(name)))

    def test_original_ordinals_and_anonymous_projection(self):
        data = report("held", "sent", "deferred", "submitted", "uncertain", "manual", "uncertain")
        data["jobs"][4]["approach"] = "Automatic Lever application"
        data["jobs"][6]["approach"] = PRIVATE
        receipts = [dict(id=f"T{i}", row=row, date=START) for i, row in enumerate([2, 4, 5, 7], 1)]
        result = self.load(data)
        self.assertEqual((result["added"], result["receipts"], result["skipped"]), (4, receipts, 3))
        current = [
            dict(id="T1", date=START, channel="email", stage="sent"),
            dict(id="T2", date=START, channel="form", stage="submitted"),
            dict(id="T3", date=START, channel="form", stage="uncertain"),
            dict(id="T4", date=START, channel="manual", stage="uncertain"),
        ]
        show = self.cli("show")
        self.assertEqual(show["current"], current)
        self.assertEqual(show["receipts"], receipts)
        expected = pipeline.analyze(current, as_of=TODAY)
        for key in ("due", "attention_today", "missing_confirmations", "stage_counts", "channel_counts", "total"):
            self.assertEqual(show[key], expected[key])
        self.assertIn("Overdue", self.cli("show", plain=True))
        self.assertIn("T1 | row 2", self.cli("import", self.source, plain=True))
        for token in (PRIVATE, RUN, "example.test", "private.pdf", "Lever", "checked_at", "09:00", "jobs"):
            self.assertNotIn(token, self.file.read_text(encoding="utf-8"))
        self.assertEqual(list(self.folder.iterdir()), [self.file])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)

    def test_progress_counts_each_id_once_and_reimport_cannot_roll_back(self):
        data = report("sent", "submitted")
        receipts = self.load(data)["receipts"]
        self.record("T1", "interview", "2030-04-02")
        self.record("T1", "interview", "2030-04-03")
        self.record("T1", "offer", "2030-04-04")
        self.record("T1", "rejected")
        self.record("T2", "interview", "2030-04-05", "--next-date", "2030-04-10")
        self.record("A12", "offer", TODAY, "--channel", "email")
        self.record("M1", "withdrawn")
        before = self.file.read_bytes()
        self.assertEqual(self.record("T1", "rejected")["added"], 0)
        again = self.load(dict(data, checked_at="2030-04-07T06:01:00Z", target="changed"))
        self.assertEqual((again["added"], again["receipts"]), (0, receipts))
        self.assertEqual(self.file.read_bytes(), before)
        show = self.cli("show")
        rows = [
            dict(id="T1", stage="rejected", channel="email", date=TODAY),
            dict(id="T2", stage="interview", channel="form", date="2030-04-05", next_date="2030-04-10"),
            dict(id="A12", stage="offer", channel="email", date=TODAY),
            dict(id="M1", stage="withdrawn", channel="manual", date=TODAY),
        ]
        self.assertEqual(show["current"], rows)
        self.assertEqual(show["receipts"], receipts)
        self.assertEqual(show["due"], pipeline.analyze(rows, as_of=TODAY)["due"])
        zero = pipeline.analyze([], as_of=TODAY)["stage_counts"]
        self.assertEqual(show["by_channel"], {
            "form": dict(total=1, ever_interviewed=1, ever_offered=0, stage_counts=dict(zero, interview=1)),
            "email": dict(total=2, ever_interviewed=1, ever_offered=2, stage_counts=dict(zero, rejected=1, offer=1)),
            "manual": dict(total=1, ever_interviewed=0, ever_offered=0, stage_counts=dict(zero, withdrawn=1)),
        })
        text = self.cli("show", plain=True)
        self.assertIn("T1 | row 1", text)
        self.assertIn("T1 | rejected", text)
        self.assertIn("2 ever offered", text)

    def test_distinct_runs_fallback_and_manual_id_collision(self):
        self.assertIn("T1", self.record("T1", "interview", plain=True))
        first = report("submitted")
        first.pop("run_id")
        self.assertEqual(self.load(first)["receipts"], [dict(id="T2", row=1, date=START)])
        same = dict(first, checked_at=START + "T09:00:00.000000+00:00")
        self.assertEqual(self.load(same)["added"], 0)
        later = dict(first, checked_at=START + "T09:00:01Z")
        self.assertEqual(self.load(later)["receipts"], [dict(id="T3", row=1, date=START)])
        for n, key in enumerate([RUN, "c" * 24], 4):
            other = dict(first, run_id=key, checked_at=START + "T10:00:00Z")
            self.assertEqual(self.load(other)["receipts"], [dict(id=f"T{n}", row=1, date=START)])
        self.assertEqual(self.cli("show")["channel_counts"], dict(manual=1, form=4, email=0))

    def test_invalid_inputs_are_private_and_do_not_touch_state(self):
        bad = report("submitted")
        for data in ([], {}, None, report("interview"), report("sent", mode="review"), report("held", mode="waiting"),
                     report("sent", checked_at="2030-04-13T00:00:00Z"), report("sent", checked_at=PRIVATE),
                     report("submitted", run_id=PRIVATE), report("sent", run_id=None), report(*(["held"] * 501))):
            self.load(data, code=2)
        valid = json.dumps(bad).encode()
        for raw in (b"", valid + valid, b"\xff", b"[" * 10000, b'{"mode":"review",' + valid[1:],
                    valid.replace(b'"submitted"', b'"sent","status":"submitted"'),
                    *(b'{"unused":' + number + b"," + valid[1:] for number in (b"NaN", b"Infinity", b"1e900")),
                    valid.ljust(512 * 1024 + 1)):
            self.source.write_bytes(raw)
            self.cli("import", self.source, code=2)
        self.cli("import", self.home, code=2)
        err = self.cli("import", self.home / PRIVATE, code=2)
        self.assertIn(err["errors"][0], self.cli("import", self.home / PRIVATE, code=2, plain=True))
        for label in ("A", "a1", "A١", "A123456", PRIVATE):
            self.record(label, "interview", code=2)
        for day in ("2030-04-13", "2030-02-29", "20300401", "", PRIVATE):
            self.record("N1", "offer", day, code=2)
        for day in (START, "2030-04-31", PRIVATE):
            self.record("N1", "interview", TODAY, "--next-date", day, code=2)
        for argv in (["record", "A1", "held", "--date", TODAY], ["record", "A1", "offer", "--date", TODAY,
                     "--channel", "mail"], ["record", "A1", "offer"], ["show", "--js"], ["save"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                self.parser.parse_args(["timeline", *argv])
            self.assertEqual(failure.exception.code, 2)
        self.assertFalse(self.base.exists())
        self.source.write_bytes(valid.ljust(512 * 1024))
        self.assertEqual(self.cli("import", self.source)["receipts"], [dict(id="T1", row=1, date=START)])

    def test_chronology_and_channel_are_fixed_per_id(self):
        self.record("M42", "sent", START, "--channel", "email")
        self.record("M42", "interview", TODAY)
        before = self.file.read_bytes()
        self.record("M42", "offer", START, code=2)
        self.record("M42", "offer", TODAY, "--channel", "form", code=2)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(json.loads(before), dict(version=1, items={
            "M42": dict(channel="email", events=[dict(stage="sent", date=START), dict(stage="interview", date=TODAY)])
        }))

    def test_record_receipt_confirms_next_date_and_explains_removal(self):
        output = self.record("X1", "offer", TODAY, "--next-date", "2030-04-15", plain=True)
        self.assertIn("X1 | offer | manual | 2030-04-12 | next 2030-04-15", output)
        self.assertIn("delete only ~/.jobbird/autopilot/timeline.json", output)

    def test_all_reads_refuse_damaged_history_including_older_events(self):
        self.load(report("sent"))
        self.record("T1", "offer")
        state = json.loads(self.file.read_bytes())
        item = state["items"]["T1"]
        first, last = item["events"]
        invalid = [dict(state, version=True), dict(state, version=2), dict(state, note=PRIVATE),
                   dict(state, items=[]), dict(state, items={"T1": item, "T2": item}),
                   dict(state, items={PRIVATE: item})]
        for entry in ([], dict(item, row=True), dict(item, row=501), dict(item, source=PRIVATE),
                      dict(item, channel="form"), dict(item, name=PRIVATE), dict(item, events=[]),
                      dict(item, events=[dict(first, stage=PRIVATE), last]),
                      dict(item, events=[dict(first, next_date=TODAY), last]),
                      dict(item, events=[first, dict(last, date="2030-03-31")]),
                      dict(item, events=[first, dict(last, date="2030-04-13")]), dict(item, events=[first, first])):
            invalid.append(dict(state, items={"T1": entry}))
        for raw in (b"", b"{", b"[" * 10000, b'{"version":2,"version":1,"items":{}}',
                    json.dumps(state).encode().ljust(512 * 1024 + 1), *(json.dumps(v).encode() for v in invalid)):
            self.file.write_bytes(raw)
            self.cli("show", code=2)
            self.record("M3", "offer", code=2)
            self.cli("import", self.source, code=2)
            self.assertEqual(self.file.read_bytes(), raw)

    def test_500_ids_and_5000_events_are_hard_limits_without_partial_writes(self):
        data = report(*(["sent"] * 500))
        expected = [dict(id=f"T{i}", row=i, date=START) for i in range(1, 501)]
        self.assertEqual(self.load(data)["receipts"], expected)
        self.assertEqual(self.load(data)["receipts"], expected)
        before = self.file.read_bytes()
        self.record("A1", "interview", code=2)
        self.load(report("sent", run_id="a" * 24), code=2)
        self.assertEqual(self.file.read_bytes(), before)
        state = json.loads(before)
        for item in state["items"].values():
            item["events"].extend(dict(stage="interview", date=f"2030-04-{day:02d}") for day in range(2, 11))
        raw = json.dumps(state).encode()
        self.file.write_bytes(raw)
        show = self.cli("show")
        rows = [dict(id=f"T{i}", date="2030-04-10", stage="interview", channel="email") for i in range(1, 501)]
        self.assertEqual(show["current"], rows)
        self.assertEqual(show["due"], pipeline.analyze(rows, as_of=TODAY)["due"])
        self.record("T1", "offer", code=2)
        self.assertEqual(self.file.read_bytes(), raw)

    def test_writers_are_exclusive_from_read_until_commit(self):
        self.record("A1", "interview", START)
        read, publish = timeline._read, os.replace
        seen = []

        def at_read(*args, **kwargs):
            seen.append("read")
            self.record("B1", "rejected", code=2)
            return read(*args, **kwargs)

        def at_commit(*args, **kwargs):
            seen.append("commit")
            self.record("B2", "offer", code=2)
            return publish(*args, **kwargs)

        with patch.object(timeline, "_read", at_read), patch.object(os, "replace", at_commit):
            self.record("A1", "offer")
        self.assertEqual(seen, ["read", "commit"])
        self.record("B2", "offer")
        self.assertEqual(self.cli("show")["current"], [
            dict(id="A1", stage="offer", date=TODAY, channel="manual"),
            dict(id="B2", stage="offer", date=TODAY, channel="manual"),
        ])

    def test_fsync_and_publish_failures_leave_original_intact(self):
        self.record("A1", "interview", START)
        before = self.file.read_bytes()
        for name in ("fsync", "replace"):
            with patch.object(os, name, side_effect=OSError(PRIVATE)):
                self.record("A1", "offer", code=2)
            self.assertEqual(self.file.read_bytes(), before)
            self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_initial_publish_never_clobbers_a_new_destination(self):
        publish = timeline._publish_new

        def create_first(*args, **kwargs):
            self.file.write_bytes(b"untouched")
            return publish(*args, **kwargs)

        with patch.object(timeline, "_publish_new", create_first):
            self.record("A1", "offer", code=2)
        self.assertEqual(self.file.read_bytes(), b"untouched")
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_first_publication_needs_no_unlink_and_deletion_leaves_no_copy(self):
        with patch.object(os, "unlink", side_effect=PermissionError(PRIVATE)):
            self.record("A1", "interview", START)
        self.assertEqual(list(self.folder.iterdir()), [self.file])
        self.assertEqual(self.file.stat().st_nlink, 1)
        self.assertEqual(self.cli("show")["current"], [
            dict(id="A1", stage="interview", date=START, channel="manual")])
        self.record("A1", "offer")
        self.assertEqual(self.cli("show")["current"], [
            dict(id="A1", stage="offer", date=TODAY, channel="manual")])
        self.file.unlink()
        self.assertEqual(self.cli("show")["current"], [])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_windows_owners_and_grants(self):
        from jobbird.windows_acl import _validate

        user = "S-1-5-21-1-2-3-1000"
        other = "S-1-5-21-1-2-3-1001"
        system, admins, owner, creator = "S-1-5-18", "S-1-5-32-544", "S-1-3-4", "S-1-3-0"
        full, read = 0x1F01FF, 0x120089
        file = [(owner, full), (system, full)]
        folder = file + [(user, full), (admins, full), (creator, full)]
        _validate(user, user, file, directory=False, private=True)
        for holder in (user, system, admins):
            _validate(user, holder, folder, directory=True, private=True)
        _validate(user, user, folder + [(other, read)], directory=True, private=False)
        for holder, grants, directory, private in (
            (other, file, False, True), (system, file, False, True), (other, folder, True, False),
            (user, file + [("S-1-1-0", read)], False, True), (user, file + [(other, 1)], False, True),
            (user, folder + [(other, read)], True, True),
        ):
            with self.assertRaises(ValueError):
                _validate(user, holder, grants, directory=directory, private=private)
        for right in (2, 4, 0x40, 0x10000, 0x40000, 0x80000, 0x10000000, 0x40000000):
            with self.subTest(right=right), self.assertRaises(ValueError):
                _validate(user, user, folder + [("S-1-5-11", right | read)], directory=True, private=False)

    def test_windows_acl_refusal_before_history_read_or_replacement(self):
        self.record("A1", "interview", START)
        original = self.file.read_bytes()
        acl = Mock()
        acl.check_file.side_effect = PermissionError(PRIVATE)
        fdopen = os.fdopen

        def guarded(fd, mode):
            stream = fdopen(fd, mode)
            if os.path.samestat(os.fstat(fd), self.file.stat()):
                stream.read = Mock(side_effect=AssertionError("History read before permission check"))
            return stream

        with patch.object(timeline, "windows_acl", acl), patch.object(os, "fdopen", guarded):
            self.cli("show", code=2)
            self.record("A1", "offer", code=2)
            self.load(report("submitted"), code=2)
        self.assertEqual(acl.check_file.call_count, 3)
        self.assertEqual(self.file.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_windows_acl_change_during_update_stops_commit(self):
        self.record("A1", "interview", START)
        original = self.file.read_bytes()
        history = self.file.stat()
        sync = os.fsync
        checks = []
        changed = False

        def change_acl(fd):
            nonlocal changed
            sync(fd)
            changed = True

        def check_file(fd):
            if os.path.samestat(history, os.fstat(fd)):
                checks.append(changed)
                if changed:
                    raise PermissionError(PRIVATE)

        acl = Mock(check_file=check_file)
        with (patch.object(timeline, "windows_acl", acl),
              patch.object(os, "fsync", change_acl)):
            self.record("A1", "offer", code=2)
        self.assertEqual((checks[0], checks[-1]), (False, True))
        self.assertEqual(self.file.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_windows_unsafe_parents_stop_before_the_lock_or_history(self):
        self.record("A1", "interview", START)
        original = self.file.read_bytes()
        open_file = os.open

        def guard(name, *args, **kwargs):
            if Path(name).name == ".timeline.lock":
                raise AssertionError("Unexpected lock creation")
            return open_file(name, *args, **kwargs)

        for unsafe in (self.home, self.base, self.folder):
            def check_directory(path, info, *, private):
                self.assertTrue(os.path.samestat(info, path.lstat()))
                if path == unsafe:
                    raise PermissionError(PRIVATE)

            acl = Mock(check_directory=check_directory)
            with (patch.object(timeline, "windows_acl", acl), patch.object(os, "open", guard),
                  patch.object(timeline, "_existing", side_effect=AssertionError("Unexpected history access"))):
                self.cli("show", code=2)
                self.record("A1", "offer", code=2)
            self.assertEqual(list(self.folder.iterdir()), [self.file])
            self.assertEqual(self.file.read_bytes(), original)

    @unittest.skipUnless(os.name == "nt", "Requires Windows security descriptors")  # check-tests: allow native DACL creation only on Windows
    def test_windows_native_shared_history_is_refused(self):
        import ctypes as ct
        from ctypes import wintypes as win

        self.record("A1", "interview", START)
        original = self.file.read_bytes()
        self.file.unlink()

        # Create a new fictional file with Everyone read access. Change no existing ACL.
        class Attributes(ct.Structure):
            _fields_ = [("length", win.DWORD), ("security", win.LPVOID), ("inherit", win.BOOL)]

        kernel = ct.WinDLL("kernel32")
        kernel.CreateFileW.restype = win.HANDLE
        convert = ct.WinDLL("advapi32").ConvertStringSecurityDescriptorToSecurityDescriptorW
        descriptor = win.LPVOID()
        self.assertTrue(convert("D:P(A;;FA;;;OW)(A;;FA;;;SY)(A;;FR;;;WD)", 1, ct.byref(descriptor), None))
        try:
            attrs = Attributes(ct.sizeof(Attributes), descriptor, False)
            handle = kernel.CreateFileW(str(self.file), 0x40000000, 0, ct.byref(attrs), 1, 0x80, None)
            self.assertNotEqual(handle, win.HANDLE(-1).value)
            self.assertTrue(kernel.CloseHandle(win.HANDLE(handle)))
        finally:
            self.assertFalse(kernel.LocalFree(descriptor))
        self.file.write_bytes(original)
        self.cli("show", code=2)
        self.record("A1", "offer", code=2)
        self.assertEqual(self.file.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    @unittest.skipUnless(os.name == "posix", "POSIX directory descriptors and positioned writes")  # check-tests: allow POSIX descriptor test runs on Linux and macOS
    def test_modified_temporary_content_cannot_replace_good_history(self):
        self.record("A1", "interview", START)
        before = self.file.read_bytes()
        sync = os.fsync

        def change_bytes(fd):
            if stat.S_ISREG(os.fstat(fd).st_mode):
                os.pwrite(fd, b"!", 0)
            sync(fd)

        with patch.object(os, "fsync", change_bytes):
            self.record("A1", "offer", code=2)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    @unittest.skipUnless(os.name == "posix", "POSIX directory descriptors")  # check-tests: allow POSIX descriptor test runs on Linux and macOS
    def test_pinned_folder_refuses_a_swap_during_commit(self):
        self.record("A1", "interview", START)
        before = self.file.read_bytes()
        saved = self.home / "original"
        sync = os.fsync

        def change_folder(fd):
            self.folder.rename(saved)
            self.folder.mkdir(mode=0o700)
            sync(fd)

        with patch.object(os, "fsync", change_folder):
            self.record("A1", "offer", code=2)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(list(saved.iterdir()), [saved / self.file.name])
        self.assertEqual((saved / self.file.name).read_bytes(), before)

    def test_refuse_hard_links_and_intervening_replacement(self):
        self.record("A1", "interview", START)
        copy = self.home / "copy"
        os.link(self.file, copy)
        self.cli("show", code=2)
        self.record("A1", "offer", code=2)
        self.assertTrue(self.file.samefile(copy))
        copy.unlink()
        sync = os.fsync

        def intervene(fd):
            self.file.rename(copy)
            self.file.write_bytes(b"untouched")
            self.file.chmod(0o600)
            sync(fd)

        with patch.object(os, "fsync", intervene):
            self.record("A1", "offer", code=2)
        self.assertEqual(self.file.read_bytes(), b"untouched")
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    @unittest.skipUnless(os.name == "posix", "POSIX modes and FIFOs")  # check-tests: allow POSIX permissions and FIFO tests run on Linux and macOS
    def test_refuse_unsafe_permissions_and_special_files(self):
        self.record("A1", "interview")
        original = self.file.read_bytes()
        for path, mode in ((self.base, 0o770), (self.folder, 0o755), (self.file, 0o644), (self.file, 0o400)):
            allowed = stat.S_IMODE(path.stat().st_mode)
            path.chmod(mode)
            self.cli("show", code=2)
            self.record("A1", "offer", code=2)
            self.assertEqual(self.file.read_bytes(), original)
            path.chmod(allowed)
        os.mkfifo(self.source)
        self.cli("import", self.source, code=2)
        self.file.unlink()
        os.mkfifo(self.file)
        self.cli("show", code=2)
        self.record("M1", "sent", code=2)
        self.assertTrue(self.file.is_fifo())

    def test_refuse_file_and_directory_links(self):
        target = self.home / "target.json"
        target.write_text(json.dumps(report("sent")), encoding="utf-8")
        try:
            self.source.symlink_to(target)
        except OSError:
            if os.name == "nt":
                self.skipTest("Symlink creation unavailable on this Windows host")  # check-tests: allow only if Windows denies symlink creation
            raise
        self.cli("import", self.source, code=2)
        self.assertFalse(self.base.exists())
        self.folder.mkdir(parents=True, mode=0o700)
        self.base.chmod(0o700)
        self.file.symlink_to(target)
        self.cli("show", code=2)
        self.record("A1", "sent", code=2)
        self.assertEqual(json.loads(target.read_bytes()), report("sent"))
        self.file.unlink()
        saved = self.home / "actual"
        self.folder.rename(saved)
        self.folder.symlink_to(saved, target_is_directory=True)
        self.cli("show", code=2)
        self.record("A1", "sent", code=2)
        self.assertEqual(list(saved.iterdir()), [])
        self.folder.unlink()
        self.base.rmdir()
        self.base.symlink_to(saved, target_is_directory=True)
        self.record("A1", "sent", code=2)
        self.assertEqual(list(saved.iterdir()), [])
