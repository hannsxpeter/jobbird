"""Offline checks on fictional resumes and in-memory attachments."""

from io import BytesIO
import json
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from jobbird import ats, resume
from test_submissions import document


HEADER = "Alex Example\nalex@example.test | +1 (202) 555-0100\nData Analyst"
BODY = ("Professional Experience\nBuilt SQL dashboards for Fictional Orchard.\n"
        "Technical Skills: SQL, Power BI\nEducation\nExample Academy")
CV = HEADER + "\n" + BODY
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"


def attachment(data, suffix="docx"):
    return {"name": "PrivateFile." + suffix, "buffer": data, "mimeType": None}


def word(layout="", *, text=CV, namespace=WORD, parts=None):
    paragraphs = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.splitlines())
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", f'<w:document xmlns:w="{namespace}"><w:body>'
                         f'{paragraphs}{layout}</w:body></w:document>')
        for name, xml in (parts or {}).items():
            archive.writestr(name, xml)
    return stream.getvalue()


class ChecklistTests(unittest.TestCase):
    def report(self, status, text=CV, posting="", file=None):
        result = ats.assess(text, posting, attachment=file)
        self.assertEqual(set(result), {"status", "checks", "fixes", "matched", "missing"})
        self.assertEqual(result["status"], status, result)
        for key in ("checks", "fixes", "matched", "missing"):
            self.assertIsInstance(result[key], list)
            self.assertLessEqual(len(result[key]), 12)
            self.assertTrue(all(isinstance(item, str) and 0 < len(item) <= 160 for item in result[key]))
        self.assertTrue(result["checks"])
        self.assertEqual(bool(result["fixes"]), status != "ready")
        self.assertNotRegex(json.dumps(result), r"Alex|example\.test|555|Orchard|Private|Secret|%")
        return result

    def test_readable_text_unknown_layout_and_ordered_terms(self):
        report = self.report("ready", posting="Power BI and sql, SQL. SecretEmployer")
        self.assertEqual(report["matched"], ["Power BI", "SQL"])
        self.assertEqual(report["missing"], [])
        self.assertIn("unknown", " ".join(report["checks"]).lower())
        self.assertEqual(self.report("ready")["matched"], [])

    def test_contacts_and_headings_must_be_visible_near_the_top_or_on_their_own(self):
        text = ("Data Analyst\nUsed skills from my education and work experience.\n"
                + "Built reports.\n" * 8 + HEADER)
        fixes = " ".join(self.report("review", text)["fixes"]).lower()
        for issue in ("name", "email", "phone", "experience", "education", "skills"):
            self.assertIn(issue, fixes)
        text = CV.replace("Professional Experience", "## WORK HISTORY").replace("Education", "**Education**")
        self.report("ready", text)
        fixes = self.report("review", text.split("**Education")[0])["fixes"]
        self.assertIn("education", " ".join(fixes).lower())

    def test_only_canonical_terms_and_no_inferred_requirements(self):
        text = CV.replace("alex@", "python@") + "\n[Site](https://example.test/react)"
        posting = "SecretEmployer PYTHON, sql, React, NoSQL, Python. https://example.test/git"
        report = self.report("review", text, posting)
        self.assertEqual(report["matched"], ["SQL"])
        self.assertEqual(report["missing"], ["Python", "React"])
        self.assertIn("only", " ".join(report["fixes"]).lower())
        self.report("ready", posting="SecretEmployer requires a degree and relocation.")

    def test_sparse_or_partly_damaged_text_is_reviewable(self):
        self.assertIn("text", " ".join(self.report("review", "SQL")["fixes"]).lower())
        self.assertIn("character", " ".join(self.report("review", CV + "\ufffd")["fixes"]).lower())
        self.report("review", CV + "\n" + "S Q L A N A L Y S T " * 10)

    def test_unreadable_or_severely_damaged_text_stops_comparison(self):
        for text in ("", "  ", "!!!", "Secret\x00File", "\ufffd" * 200 + "Page 1"):
            with self.subTest(length=len(text)):
                report = self.report("blocked", text, "SQL")
                self.assertEqual((report["matched"], report["missing"]), ([], []))
                self.assertIn("text", " ".join(report["fixes"]).lower())

    def test_text_and_posting_budgets_and_vocabulary_cap(self):
        with patch.object(resume, "resume_skills", wraps=resume.resume_skills) as skills:
            self.report("blocked", "x" * (resume._MAX_TEXT + 1))
            skills.assert_not_called()
            report = self.report("review", posting="SQL " + "x" * 100000 + " React")
            self.assertEqual((report["matched"], report["missing"]), (["SQL"], []))
            self.assertTrue(all(len(call.args[0]) <= 100000 for call in skills.call_args_list))
        terms = list(resume._SKILL.values())[:32]
        posting = ", ".join(terms)
        report = self.report("review", posting=posting)
        self.assertEqual(report["missing"], terms[:10])
        report = self.report("ready", CV + "\n" + posting, posting)
        self.assertEqual(report["matched"], terms[:10])

    def test_posting_cut_does_not_invent_a_keyword_or_require_a_word(self):
        for posting in (" " * 100000 + "SQL", " " * 99997 + "SQLite", " " * 99994 + "Pythonic"):
            with self.subTest(end=posting[-8:]):
                report = self.report("review", posting=posting)
                self.assertEqual((report["matched"], report["missing"]), ([], []))

    def test_mismatched_file_uses_its_own_text_and_keeps_independent_checks(self):
        report = self.report("review", CV + " React", "SQL and React", attachment(word()))
        self.assertEqual((report["matched"], report["missing"]), (["SQL"], ["React"]))
        self.assertIn("file", " ".join(report["fixes"]).lower())
        self.assertIn("email", " ".join(report["checks"]).lower())

    def test_plain_text_and_markdown_attachments_remain_reviewable(self):
        for suffix in ("TXT", "md"):
            report = self.report("review", file=attachment(CV.encode("utf-8-sig"), suffix))
            self.assertIn("format", " ".join(report["fixes"]).lower())

    def test_pdf_uses_supplied_extraction_and_reports_uncertainty_or_scan(self):
        with patch.object(resume, "_pdf", side_effect=AssertionError) as worker:
            pdf = attachment(b"%PDF-1.7\n/Type /Page /Subtype /Image\n%%EOF", "pdf")
            report = self.report("ready", file=pdf)
            check = " ".join(report["checks"]).lower()
            self.assertIn("pdf", check)
            self.assertIn("unknown", check)
            report = self.report("blocked", "", file=pdf)
            self.assertIn("OCR", " ".join(report["fixes"]))
            worker.assert_not_called()

    def test_invalid_attachments_are_refused_before_archive_work(self):
        with patch.object(ZipFile, "__init__", side_effect=AssertionError) as opened:
            for file in (attachment(b""), attachment(b"Secret"), attachment(b"Secret", "pdf"),
                         {"name": "txt", "buffer": CV.encode()}, attachment(b"%PDF-", "pdf"),
                         attachment(b"PK\x03\x04Secret", "zip"), attachment(b"\xff", "md"),
                         attachment(b"\x00Secret", "txt"), attachment(b"   ", "txt"),
                         attachment(b"PK\x03\x04" + bytes(resume._MAX_FILE))):
                self.report("blocked", file=file)
            opened.assert_not_called()

    def test_plain_docx_and_minimal_submission_fixture(self):
        self.report("ready", file=attachment(word('<w:cols w:num="1"/>'), "DOCX"))
        minimal = document()
        report = self.report("review", resume._docx(minimal).strip(), "SQL", attachment(minimal))
        self.assertEqual(report["matched"], ["SQL"])

    def test_docx_layout_risks_in_both_word_namespaces(self):
        for namespace in (WORD, STRICT):
            for xml, risk in (("<w:tbl/>", "table"), ("<w:txbxContent/>", "text box"),
                              ('<w:cols w:num="2"/>', "column"),
                              ("<w:cols><w:col/><w:col/></w:cols>", "column")):
                with self.subTest(namespace=namespace, risk=risk):
                    fixes = self.report("review", file=attachment(word(xml, namespace=namespace)))["fixes"]
                    self.assertIn(risk, " ".join(fixes).lower())

    def test_docx_header_and_footer_text_does_not_supply_body_evidence(self):
        for part, tag in (("header", "hdr"), ("footer", "ftr")):
            xml = f'<w:{tag} xmlns:w="{WORD}"><w:p><w:t>Secret Python</w:t></w:p></w:{tag}>'
            data = word(parts={f"word/{part}1.xml": xml})
            report = self.report("review", CV, "Python", attachment(data))
            self.assertEqual(report["missing"], ["Python"])
            self.assertIn(part, " ".join(report["fixes"]).lower())

    def test_header_page_number_or_repeated_name_is_harmless(self):
        xml = f'<w:hdr xmlns:w="{WORD}"><w:t>Alex Example</w:t><w:t>Page 1 of 2</w:t></w:hdr>'
        self.report("ready", file=attachment(word(parts={"word/header1.xml": xml})))

    def test_numeric_contact_unique_to_a_header_is_flagged(self):
        xml = f'<w:hdr xmlns:w="{WORD}"><w:t>+1 202 555 0177</w:t></w:hdr>'
        report = self.report("review", file=attachment(word(parts={"word/header1.xml": xml})))
        self.assertIn("header", " ".join(report["fixes"]).lower())

    def test_header_parts_share_one_budget(self):
        xml = f'<w:hdr xmlns:w="{WORD}"><w:t>Alex Example</w:t>{" " * 1000}</w:hdr>'
        parts = {f"word/header{n}.xml": xml for n in range(2)}
        with patch.object(resume, "_MAX_XML", 2048):
            report = self.report("review", file=attachment(word(parts=parts)))
        self.assertIn("header", " ".join(report["fixes"]).lower())

    def test_docx_ignores_unrelated_parts_and_limits_decompression(self):
        with patch.object(resume, "_MAX_XML", 2048):
            unrelated = {"word/media/Secret.xml": "x" * 10000}
            data = word(parts=unrelated)
            large = word(" " * 2049)
            header = word(parts={"word/header1.xml": "x" * 2049})
            opened = []
            original = ZipFile.open

            def tracked(archive, member, *args, **kwargs):
                opened.append(getattr(member, "filename", member))
                return original(archive, member, *args, **kwargs)

            with patch.object(ZipFile, "open", tracked):
                self.report("ready", file=attachment(data))
                self.report("review", file=attachment(header))
                self.assertEqual(set(opened), {"word/document.xml"})
                opened.clear()
                self.report("blocked", file=attachment(large))
                self.assertEqual(opened, [])

    def test_docx_missing_text_corrupt_or_invalid_xml_is_blocked(self):
        for data in (word(text=""), word("<w:t>Secret"), word(namespace="urn:Secret"),
                     word("<w:r/>" * 50001), b"PK\x03\x04Secret"):
            with self.subTest(length=len(data)):
                self.report("blocked", file=attachment(data))
