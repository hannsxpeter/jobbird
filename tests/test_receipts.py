"""Local version hints from fictional report rows and explicit file bytes."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jobhawk import cli, pipeline, plans, resume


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
