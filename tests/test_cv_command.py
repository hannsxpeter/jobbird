"""Resume review and optional local saves with stand-ins for the core and exporter."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import jobhawk
from jobhawk import cli


RESUME = "Sample Reader\nExperience\n- Analyzed private_ledger records."
POSTING = "Use SQL for private_reports.\n"
DOCUMENT = {"version": 1, "header": ["Sample Reader"],
            "sections": [{"heading": "Experience", "lines": ["- Analyzed private_ledger records."]}]}
REPORT = {"mode": "resume", "errors": [], "style": "classic", "source_ats": {}, "ats": {}}
EXPORT = {"format": "pdf", "pages": 2, "version": "c001abc456", "verified": True}


class ResumeCommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(self.root))
        self.source = Path("private_cv.md")
        self.source.write_bytes(RESUME.encode())
        self.posting = Path("private_job.txt")
        self.posting.write_bytes(POSTING.encode())
        self.editable = Path("private_edit.json")
        self.core = self.enterContext(patch.object(jobhawk, "cv", create=True))
        self.export = self.enterContext(patch.object(jobhawk, "cv_export", create=True)).export
        self.core.build.return_value = DOCUMENT, REPORT
        self.core.describe.return_value = ["Resume review", "Check the section order."]
        for target in ("jobhawk.config.load", "pathlib.Path.home", "sqlite3.connect",
                       "socket.getaddrinfo", "socket.socket.connect", "builtins.input"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def run_cli(self, *args, code=0, on_report=None):
        def snapshot():
            return {p: p.read_bytes() if p.is_file() else None for p in self.root.rglob("*")}

        before = snapshot()
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            actual = cli.main(["resume", *map(str, args)], on_report=on_report)
        self.assertEqual(actual, code)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(snapshot(), before)
        return out.getvalue()

    def error(self, *args):
        self.assertEqual(json.loads(self.run_cli(*args, "--json", code=2)), cli.guidance_error("resume"))

    def test_read_exact_source_and_posting_and_return_only_report(self):
        args = [self.source, "--text", self.posting, "--tailor", "--first", "skills", "--style", "compact"]
        report = dict(REPORT, style="compact")
        self.core.build.return_value = DOCUMENT, report
        self.assertEqual(json.loads(self.run_cli(*args, "--json")), report)
        self.core.build.assert_called_once_with(
            RESUME, POSTING, tailor=True, first="skills", style="compact",
            attachment={"name": self.source.name, "buffer": self.source.read_bytes()})
        self.assertEqual(self.run_cli(*args), "Resume review\nCheck the section order.\n")
        self.core.describe.assert_called_once_with(report)
        reports = []
        self.assertEqual(self.run_cli(*args, on_report=reports.append), "")
        self.assertEqual(reports, [report])
        self.export.assert_not_called()

    def test_explicit_save_passes_the_built_document_and_only_adds_verified_metadata(self):
        report = dict(REPORT, style="compact")
        self.core.build.return_value = DOCUMENT, report
        for fmt in ("docx", "pdf", "json", "md", "txt"):
            with self.subTest(fmt=fmt):
                target = Path("private copy." + fmt)
                saved = dict(EXPORT, format=fmt, pages=2 if fmt == "pdf" else None)
                self.export.reset_mock()
                self.export.return_value = saved
                result = self.run_cli(self.source, "--style", "compact", "--out", target, "--json")
                self.export.assert_called_once_with(DOCUMENT, "compact", target)
                self.assertEqual(json.loads(result), dict(report, export=saved))
                self.assertNotIn("export", report)

    def test_demo_save_summary_includes_version_and_available_pages_without_path(self):
        for fmt, pages in (("pdf", 2), ("txt", None)):
            target = Path("private_copy." + fmt)
            self.export.reset_mock()
            self.export.return_value = dict(EXPORT, format=fmt, pages=pages)
            summary = self.run_cli("--demo", "--out", target)
            self.export.assert_called_once_with(DOCUMENT, "classic", target)
            self.assertIn("Check the section order.", summary)
            self.assertIn(fmt.upper(), summary)
            self.assertIn(EXPORT["version"], summary)
            self.assertIn("review the", summary.lower())
            self.assertIn("before using", summary.lower())
            self.assertNotIn("private", summary)
            if pages:
                self.assertIn("2 pages", summary)
            else:
                self.assertNotIn("page", summary)

    def test_callback_conflicts_and_failed_validation_never_save(self):
        out = ["--out", "private_copy.pdf"]
        self.assertEqual(self.run_cli("--demo", *out, code=2, on_report=self.fail), "")
        for args in ([], [self.source, "--demo"], [self.source, "--tailor"], ["--demo", "--text", self.posting]):
            self.error(*args, *out)
        self.core.build.assert_not_called()
        self.core.build.return_value = DOCUMENT, dict(REPORT, errors=["private_message"])
        self.error(self.source, *out)
        self.core.build.side_effect = ValueError("private_message")
        self.error("--demo", *out)
        self.export.assert_not_called()

    def test_unusable_destinations_never_reach_exporter(self):
        for path in ("private.zip", "", "https://example.test/private.pdf", "//example/private.pdf",
                     "private.pdf/", self.source, self.posting):
            failure = self.run_cli(self.source, "--text", self.posting, "--out", path, "--json", code=2)
            self.assertTrue(json.loads(failure)["errors"])
            self.assertNotIn("private", failure)
        self.export.assert_not_called()

    def test_repeated_and_malformed_options_stop_before_build_and_save(self):
        args = ["resume", str(self.source), "--out=private_copy.md", "--json"]
        for options in (["--out", "private_second.txt"], ["--out"], ["--ou", "private_second.txt"],
                        ["--style", "classic", "--style=compact"], ["--first=skills", "--first=projects"],
                        ["--text", str(self.posting), "--text", str(self.posting)]):
            with self.subTest(options=options), redirect_stdout(StringIO()) as out, \
                    redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit) as stopped:
                cli.main(args + options)
            self.assertEqual(stopped.exception.code, 2)
            self.assertEqual(err.getvalue(), "")
            self.assertEqual(json.loads(out.getvalue()), cli.guidance_error("resume"))
        self.core.build.assert_not_called()
        self.export.assert_not_called()

    def test_export_errors_are_actionable_and_private(self):
        args = ["--demo", "--out", "private_copy.pdf"]
        for failure, hint in ((ImportError, "pip install '.[builder]'"), (FileExistsError, "exists"),
                              (OSError, "filename"), (ValueError, "characters")):
            self.export.side_effect = failure("private_exception")
            message = self.run_cli(*args, code=2).strip()
            self.assertIn(hint, message)
            self.assertNotIn("private", message)
            self.assertEqual(json.loads(self.run_cli(*args, "--json", code=2)),
                             {"mode": "resume", "errors": [message]})

    def test_unverified_or_unexpected_export_data_is_not_reported(self):
        for change in ({"verified": 1}, {"pages": True}, {"format": "txt"}, {"version": "private_id"},
                       {"path": "private_file.pdf"}):
            self.export.return_value = dict(EXPORT, **change)
            result = self.run_cli("--demo", "--out", "private_copy.pdf", "--json", code=2)
            self.assertEqual(set(json.loads(result)), {"mode", "errors"})
            self.assertIn("verify", result)
            self.assertNotIn("private", result)

    def test_document_reader_supplies_original_bytes_for_each_format(self):
        for suffix in (".txt", ".MD", ".pdf", ".docx"):
            source = self.source.with_suffix(suffix)
            with self.subTest(suffix=suffix), patch("jobhawk.resume.read_document",
                                                   return_value=(b"original", RESUME)) as read:
                self.assertEqual(json.loads(self.run_cli(source, "--json")), REPORT)
                read.assert_called_once_with(source)
                self.core.build.assert_called_with(
                    RESUME, "", tailor=False, first=None, style="classic",
                    attachment={"name": source.name, "buffer": b"original"})

    def test_demo_has_its_own_inputs_and_tailoring_is_opt_in(self):
        with patch("jobhawk.resume.read_document", side_effect=AssertionError), \
                patch("builtins.open", side_effect=AssertionError):
            for flags in ([], ["--tailor"]):
                self.assertEqual(json.loads(self.run_cli("--demo", *flags, "--json")), REPORT)
                source, job = self.core.build.call_args.args
                for term in ("Morgan Chen", "Data Analyst", "Experience", "Skills", "Education", "Projects"):
                    self.assertIn(term, source)
                self.assertRegex(source, r"(?m)^- [^\n]+\n- [^\n]*SQL")
                self.assertNotIn("Tableau", source)
                self.assertIn("SQL", job)
                self.assertIn("Tableau", job)
                self.assertEqual(self.core.build.call_args.kwargs, {
                    "style": "classic", "first": None, "tailor": bool(flags), "attachment": None})

    def test_editable_object_and_exact_posting_limit(self):
        self.editable.write_text(json.dumps(DOCUMENT), encoding="utf-8")
        job = "é" * 100000
        self.posting.write_text(job, encoding="utf-8")
        with patch("jobhawk.resume.read_document", side_effect=AssertionError):
            for first in ("education", "projects", "experience"):
                self.assertEqual(json.loads(self.run_cli(self.editable, "--text", self.posting,
                                                        "--first", first, "--json")), REPORT)
                self.core.build.assert_called_with(DOCUMENT, job, tailor=False, first=first,
                                                   style="classic", attachment=None)

    def test_reject_malformed_or_ambiguous_editable_files_before_build(self):
        section = DOCUMENT["sections"][0]
        bad = [[], RESUME, dict(DOCUMENT, version=True), dict(DOCUMENT, version=2),
               dict(DOCUMENT, private_extra=True), dict(DOCUMENT, sections=[dict(section, extra=1)])]
        for raw in (b"\xff", b"[", b"[" * 1200, b" " * (512 * 1024) + json.dumps(DOCUMENT).encode(),
                    json.dumps(DOCUMENT).replace('"heading":', '"heading": "private_value", "heading":').encode(),
                    *(json.dumps(obj).encode() for obj in bad)):
            self.editable.write_bytes(raw)
            self.error(self.editable)
        self.core.build.assert_not_called()

    def test_bad_files_and_core_failures_never_echo_private_data(self):
        for raw in (b"\xff", b"x" * 100001, b" ", b"private_\x00text"):
            self.posting.write_bytes(raw)
            self.error(self.source, "--text", self.posting)
        self.error("private_missing.txt")
        with patch("jobhawk.cli.stat.S_ISREG", return_value=False):
            self.editable.write_text(json.dumps(DOCUMENT), encoding="utf-8")
            self.error(self.editable)
        self.core.build.assert_not_called()
        self.core.build.side_effect = ValueError("private_value")
        self.error(self.source)
        self.assertEqual(self.run_cli(self.source, code=2), cli.guidance_error("resume")["errors"][0] + "\n")
        self.core.describe.assert_not_called()

    def test_reject_invalid_combinations_and_locations_before_reading(self):
        with patch("jobhawk.resume.read_document", side_effect=AssertionError), \
                patch("builtins.open", side_effect=AssertionError):
            for args in ([], ["--text", self.posting], [self.source, "--tailor"], [self.source, "--demo"],
                         ["--demo", "--text", self.posting], ["https://example.test/private_cv.txt"],
                         [self.source, "--text", "https://example.test/private_posting.md"],
                         [self.source, "--text", "private_job.pdf"], ["private_cv.html"]):
                self.error(*args)
        self.core.build.assert_not_called()

    def test_parser_errors_use_the_same_private_diagnostic(self):
        for option in ("--style", "--first", "--sty", "--private_option"):
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err, \
                    self.assertRaises(SystemExit) as stopped:
                cli.main(["resume", "--demo", option, "private_value", "--json"])
            self.assertEqual(stopped.exception.code, 2)
            self.assertEqual(err.getvalue(), "")
            self.assertEqual(json.loads(out.getvalue()), cli.guidance_error("resume"))
        self.core.build.assert_not_called()
