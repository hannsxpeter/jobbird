"""Fictional digests and private, spreadsheet-safe exports."""

import codecs
import csv
from io import StringIO
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from jobhawk import reports


HEADERS = ["Status", "Company", "Title", "Location", "Fit", "Effort", "Approach", "Reason",
           "Next step", "Job URL", "CV", "Cover letter", "Run ID", "Checked at (UTC)", "Mode"]
JOB = dict(title="Workshop lead", company="Paper Kite", url="https://paper.test/jobs/1",
           location="Montréal", status="recommended", fit="strong", effort="low",
           approach="Employer form", reason="Matches the tools.", next_step="Review the questions.",
           cv="kite.pdf", letter="kite.txt")
REPORT = dict(run_id="run-7", checked_at="2030-01-01T09:00:00Z", mode="preview", jobs=[JOB],
              errors=[], recommendations=[], coverage={})
RECORD = ["recommended", "Paper Kite", "Workshop lead", "Montréal", "strong", "low",
          "Employer form", "Matches the tools.", "Review the questions.", "https://paper.test/jobs/1",
          "kite.pdf", "kite.txt", "run-7", "2030-01-01T09:00:00Z", "preview"]
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class ReportTests(unittest.TestCase):
    def test_snapshot_is_plain_text_and_selects_only_report_fields(self):
        report = dict(REPORT, jobs=[dict(JOB, attachment=b"private")], profile="private")
        self.assertEqual(reports.rows(report), [HEADERS, RECORD])
        self.assertNotIn("private", reports.render(report))
        self.assertEqual(reports.rows(dict(REPORT, jobs=[])), [HEADERS])
        self.assertEqual(reports.rows(REPORT), [HEADERS, RECORD])

    def test_library_source_is_visible_only_in_local_details(self):
        match = dict(key="R037", duties=4, skills=2, signals=1, notes="private")
        report = dict(REPORT, jobs=[dict(JOB, resume_match=match)])
        digest = reports.render(report)
        self.assertIn("Resume | R037 | 4 shared duties | 2 shared skills", digest)
        self.assertNotIn("private", digest)
        self.assertEqual(reports.render(report, local=False), reports.render(REPORT, local=False))
        self.assertEqual(reports.rows(report), reports.rows(REPORT))
        for change in (dict(key="Private.docx"), dict(key="R000"), dict(key="R129"),
                       dict(duties=False), dict(signals=-1), dict(skills="private")):
            bad = dict(REPORT, jobs=[dict(JOB, resume_match=match | change)])
            self.assertEqual(reports.render(bad), reports.render(REPORT))

    def test_selected_profile_is_local_and_displays_only_controlled_fields(self):
        match = dict(key="P033", family="Data Analyst", duties=2, skills=3, signals=1)
        def report(**changes):
            return dict(REPORT, jobs=[dict(JOB, profile_match=match | changes)])

        digest = reports.render(report(notes="private"))
        self.assertIn("Profile DNA | P033 | Data Analyst | 2 shared duties | 3 shared skills", digest)
        self.assertNotIn("private", digest)
        self.assertEqual(reports.rows(report()), [HEADERS, RECORD])
        self.assertEqual(reports.render(report(), local=False), reports.render(REPORT, local=False))
        for changes in (dict(key="private"), dict(family="private"), dict(duties=True),
                        dict(skills=-1), dict(signals="private"), dict(key="P033\\private")):
            self.assertEqual(reports.render(report(**changes)), reports.render(REPORT))

    def test_every_outcome_counted_once_and_actionable_jobs_surface_first(self):
        statuses = ["skipped", "sent", "submitted", "held", "deferred", "manual", "recommended", "uncertain"]
        jobs = [dict(JOB, status=s, company=s.title() + " Kite") for s in statuses]
        report = dict(REPORT, jobs=jobs, errors=["A board timed out."],
                      recommendations=["Verify the hours."],
                      coverage={"boards": {"status": "rate_limited", "accepted": 0}})
        digest = reports.render(report)
        for text in ("run-7", "2030-01-01T09:00:00Z", "preview", "8 jobs", "Next eligible",
                     "Recommended Kite", "Manual Kite", "Uncertain Kite", "Do not retry",
                     "strong", "low", "Employer form", "Matches the tools.", "Review the questions.",
                     JOB["url"], "A board timed out.", "Verify the hours.", "boards", "rate limited"):
            self.assertIn(text, digest)
        for status in statuses:
            self.assertIn("1 " + status, digest)
        self.assertLess(digest.index("Manual Kite"), digest.index("Skipped Kite"))
        self.assertNotIn("kite.pdf", digest)

    def test_no_inference_or_hidden_truncation(self):
        empty = reports.render(dict(REPORT, jobs=[]))
        self.assertIn("0 jobs", empty)
        self.assertIn("0 submitted", empty)
        self.assertIn("0 sent", empty)
        jobs = [dict(JOB, status="sent", title="Sent\n\x1b[31mRole", reason="a" * 3000)] * 30
        digest = reports.render(dict(REPORT, jobs=jobs + [JOB, dict(JOB, status="manual")]))
        self.assertIn("0 submitted", digest)
        self.assertIn("30 sent", digest)
        self.assertIn("Next eligible", digest)
        self.assertIn("Manual", digest)
        self.assertIn("more jobs", digest)
        self.assertIn("...", digest)
        self.assertNotIn("\x1b", digest)
        self.assertNotIn("Sent\n", digest)
        self.assertLess(len(digest), 6000)

    def test_chat_limit_preserves_complete_actions_and_omission_count(self):
        long_url = "https://paper.test/" + "k" * 200
        job = dict.fromkeys(JOB, "k" * 400)
        jobs = [dict(job, status=status, url=long_url) for status in
                (["skipped"] * 17 + ["recommended", "manual", "uncertain"])]
        digest = reports.render(dict(REPORT, jobs=jobs, errors=["x" * 250] * 5,
                                     coverage={"source " + str(i): "failed" for i in range(20)},
                                     recommendations=["y" * 250] * 6))
        self.assertLessEqual(len(digest), 4000)
        for phrase in ("Uncertain |", "Next eligible", "Manual review", "2 more errors", "3 more recommendations"):
            self.assertIn(phrase, digest)
        self.assertGreaterEqual(digest.count(long_url), 3)
        self.assertIn(f"{20 - digest.count(long_url)} more jobs in the full report.", digest)

    def test_invalid_or_unbounded_reports_fail_before_output(self):
        for report in (None, {}, dict(REPORT, jobs=""), dict(REPORT, jobs=[None]),
                       dict(REPORT, jobs=[dict(JOB, status="applied")]),
                       dict(REPORT, jobs=[dict(JOB, status="")]),
                       dict(REPORT, jobs=[dict(JOB, url=["private"])]),
                       dict(REPORT, jobs=[dict(JOB, reason="a" * 32768)]),
                       dict(REPORT, jobs=[dict(JOB, reason="\U00020000" * 16384)]),
                       dict(REPORT, jobs=[JOB] * 1001),
                       dict(REPORT, jobs=[dict(JOB, reason="a" * 30000)] * 100)):
            for operation in (reports.rows, reports.render):
                with self.subTest(operation=operation), self.assertRaises(ValueError):
                    operation(report)
        for report in (dict(REPORT, errors=[""] * 1001), dict(REPORT, recommendations=[{}]),
                       dict(REPORT, coverage="bad")):
            with self.assertRaises(ValueError):
                reports.render(report)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_csv_bom_quotes_and_formula_defences_round_trip(self):
        dangerous = ['=HYPERLINK("https://kite.test")', '+2', '-2', '@test', '\tword', '\rword',
                     '\nword', '  =1', '\ufeff\u200b +1', '\u00a0@one', '\x00=2', '＝3', '＋3', '－3', '＠3']
        regular = ['1, "quoted"\nsecond line', "Montréal", "R&D", "'=already text", "C++"]
        jobs = [dict(JOB, title=value) for value in dangerous + regular]
        path = self.root / "Results.CSV"
        reports.export(dict(REPORT, jobs=jobs), path)
        content = path.read_bytes()
        self.assertTrue(content.startswith(codecs.BOM_UTF8 + b'"Status","Company"'))
        parsed = list(csv.reader(StringIO(content.decode("utf-8-sig"), newline="")))
        safe = ["'" + value.replace("\x00", "") for value in dangerous] + regular
        self.assertEqual(parsed, [HEADERS] + [RECORD[:2] + [v] + RECORD[3:] for v in safe])

    def test_xlsx_is_a_linked_package_with_formatted_inline_text_only(self):
        path = self.root / "results.xlsx"
        title = '  =1+2 <tag> & "text"\nnext\rline'
        jobs = [dict(JOB, title=title, reason="_x000A_"), dict(JOB, title="+1\x00")]
        reports.export(dict(REPORT, jobs=jobs), path)
        with ZipFile(path) as package:
            self.assertIsNone(package.testzip())
            xml = {name: ET.fromstring(package.read(name)) for name in package.namelist()}
        self.assertEqual(set(xml), {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
                                    "xl/_rels/workbook.xml.rels", "xl/worksheets/sheet1.xml", "xl/styles.xml"})
        self.assertEqual({part.get("PartName") for part in xml["[Content_Types].xml"] if part.get("PartName")},
                         {"/xl/workbook.xml", "/xl/worksheets/sheet1.xml", "/xl/styles.xml"})
        self.assertEqual(xml["_rels/.rels"][0].get("Target"), "xl/workbook.xml")
        links = {rel.get("Id"): rel.get("Target") for rel in xml["xl/_rels/workbook.xml.rels"]}
        sheet = xml["xl/workbook.xml"].find(f"{NS}sheets/{NS}sheet")
        self.assertEqual(links[sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")],
                         "worksheets/sheet1.xml")
        self.assertIn("styles.xml", links.values())
        cells = xml["xl/worksheets/sheet1.xml"]
        self.assertEqual(cells.find(f".//{NS}pane").get("state"), "frozen")
        self.assertEqual(cells.find(f"{NS}autoFilter").get("ref"), "A1:O3")
        self.assertEqual(len(cells.find(f"{NS}cols")), 15)
        self.assertFalse(cells.findall(f".//{NS}f"))
        formats = xml["xl/styles.xml"].find(f"{NS}cellXfs")
        read = []
        for number, row in enumerate(cells.find(f"{NS}sheetData"), 1):
            values = []
            for column, cell in enumerate(row):
                self.assertEqual(cell.get("t"), "inlineStr")
                self.assertEqual(cell.get("r"), chr(65 + column) + str(number))
                self.assertLess(int(cell.get("s")), len(formats))
                values.append(cell.findtext(f"{NS}is/{NS}t"))
            read.append(values)
        self.assertEqual(read, [HEADERS, RECORD[:2] + [title] + RECORD[3:7] + ["_x005F_x000A_"] + RECORD[8:],
                                RECORD[:2] + ["+1"] + RECORD[3:]])

    def test_private_new_files_only_even_when_another_writer_wins(self):
        link = os.link
        for extension in ("csv", "xlsx"):
            path = self.root / ("report." + extension)

            def race(source, target):
                Path(target).write_bytes(b"winner")
                link(source, target)

            with patch("os.link", side_effect=race), self.assertRaises(FileExistsError):
                reports.export(REPORT, path)
            self.assertEqual(path.read_bytes(), b"winner")
            with self.assertRaises(FileExistsError):
                reports.export(REPORT, path)
            self.assertEqual(path.read_bytes(), b"winner")
            own = self.root / ("new." + extension)
            reports.export(REPORT, own)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(own.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ["new.csv", "new.xlsx", "report.csv", "report.xlsx"])

    def test_symlinks_are_never_followed(self):
        other = self.root / "other"
        for extension in ("csv", "xlsx"):
            path = self.root / ("report." + extension)
            try:
                path.symlink_to(other)
            except OSError as error:
                if os.name == "nt" and error.winerror == 1314:
                    self.skipTest("Symlinks need Windows developer mode.")  # check-tests: allow Windows privilege required for symlinks
                raise
            with self.assertRaises(FileExistsError):
                reports.export(REPORT, path)
            self.assertTrue(path.is_symlink())
            self.assertFalse(other.exists())
            other.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                reports.export(REPORT, path)
            self.assertTrue(path.is_symlink())
            self.assertEqual(other.read_bytes(), b"original")
            other.unlink()

    def test_bad_formats_and_failed_writes_leave_no_files(self):
        for name in ("report", "report.xls", "report.xlsm", "report.csv.exe"):
            with self.assertRaises(ValueError):
                reports.export(REPORT, self.root / name)
        with patch("os.fsync", side_effect=OSError), self.assertRaises(OSError):
            reports.export(REPORT, self.root / "report.xlsx")
        with self.assertRaises(ValueError):
            reports.export(dict(REPORT, jobs=[{}]), self.root / "report.csv")
        self.assertEqual(list(self.root.iterdir()), [])
