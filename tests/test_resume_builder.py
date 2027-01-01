"""Exercise the real command, builder, writer and reader together, offline."""

from contextlib import redirect_stdout
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jobhawk import cli, resume


_SOURCE = """Casey Sample
analyst@example.test
Experience
Analyst | First Supply | 2022 to present
- Trained 12 coordinators to review weekly order exceptions.
- Wrote SQL queries that cut weekly reconciliation from six hours to 45 minutes.
- Built an Excel tracker that reduced late invoices by 18 percent.
Assistant | Second Supply | 2020 to 2022
- Processed 300 invoices each month and flagged duplicate charges.
- Reconciled shipments against the packing list.
Education
Example College"""


class ResumeWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("offline")))
        self.enterContext(patch("socket.socket", side_effect=AssertionError("offline")))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.source = self.root / "source.txt"
        self.source.write_text(_SOURCE, encoding="utf-8")

    def run_resume(self, *args, code=0):
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(["resume", *map(str, args), "--json"]), code)
        for private in ("Casey", "analyst@example.test", "First Supply", str(self.root)):
            self.assertNotIn(private, output.getvalue())
        return json.loads(output.getvalue())

    def test_two_applications_reuse_one_master_and_keep_the_right_employer(self):
        master = self.root / "master.json"
        self.run_resume(self.source, "--out", master)
        saved = master.read_bytes()
        posting = self.root / "job.txt"
        for term, position in [("SQL", 5), ("Excel", 6)]:
            posting.write_text(f"{term} and Tableau are required.", encoding="utf-8")
            path = self.root / f"{term}.docx"
            report = self.run_resume(master, "--text", posting, "--tailor", "--out", path)
            data, text = resume.read_document(path)
            expected = _SOURCE.splitlines()
            expected.insert(4, expected.pop(position))
            self.assertEqual(text.strip().splitlines(), expected)
            self.assertEqual(report["moves"][0]["source_line"], position + 1)
            self.assertTrue(any(item["term"] == "Tableau" for item in report["questions"]))
            self.assertEqual(report["export"]["version"], sha256(data).hexdigest()[:10])
            self.assertEqual(master.read_bytes(), saved)
        self.assertEqual(self.source.read_text(encoding="utf-8"), _SOURCE)

    @unittest.skipUnless(find_spec("reportlab") and find_spec("pypdf"), "PDF extras")  # check-tests: allow full suite installs builder
    def test_compact_pdf_matches_plain_text_and_preserves_an_explicit_section_choice(self):
        args = [self.source, "--first", "education", "--style", "compact"]
        plain, pdf = self.root / "copy.txt", self.root / "copy.pdf"
        self.run_resume(*args, "--out", plain)
        report = self.run_resume(*args, "--out", pdf)
        self.assertEqual(report["export"]["pages"], 1)
        text = resume.read_resume(plain)
        self.assertLess(text.index("Education"), text.index("Experience"))
        self.assertEqual(resume.read_resume(pdf).split(), text.split())
        self.assertEqual(self.run_resume(pdf)["section_order"], ["Education", "Experience"])

    @unittest.skipUnless(find_spec("reportlab") and find_spec("pypdf"), "PDF extras")  # check-tests: allow full suite installs builder
    def test_markdown_continuation_survives_review_export_and_reopening(self):
        text = ("Alex Example\nExperience\nAnalyst | Example Supply\n"
                "+ Filed invoices.\n+ Built SQL dashboards for\n  North America in 2024.")
        source, master = self.root / "source.md", self.root / "master.json"
        source.write_text(text, encoding="utf-8")
        posting = self.root / "job.txt"
        posting.write_text("SQL required", encoding="utf-8")
        self.run_resume(source, "--out", master)
        for path in (source, master):
            for fmt in ("docx", "pdf"):
                with self.subTest(source=path.suffix, export=fmt):
                    out = self.root / f"{path.name}.{fmt}"
                    report = self.run_resume(path, "--text", posting, "--tailor", "--out", out)
                    self.assertFalse(report["moves"])
                    self.assertEqual(resume.read_resume(out).split(), text.split())

    def test_preview_saves_nothing_and_existing_files_stay_intact(self):
        before = self.source.read_bytes()
        self.run_resume(self.source)
        self.assertEqual(list(self.root.iterdir()), [self.source])
        self.run_resume("--demo", "--out", self.source, code=2)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.source])
