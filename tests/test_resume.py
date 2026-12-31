from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import BytesIO, StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from jobhawk import context, resume, search
from jobhawk.boards import Posting
from jobhawk.config import Board, Config


class InferenceTests(unittest.TestCase):
    def test_only_known_titles_and_keywords_leave_the_resume(self):
        text = ("# Alex Example | Senior Software Developer\n"
                "teacher@example.test | https://example.test/excel | 555-0101\n"
                "Private Client Inc. | Python, SQL, python, NoSQL, Pythonic")
        expected = Config(("Software Engineer",), (), keywords=("Python", "SQL"))
        self.assertEqual(resume.infer(text), expected)
        self.assertEqual(resume.infer("Software Engineer\nPython, SQL"), expected)
        self.assertEqual(resume.infer("Data Analyst\nSQL Excel"),
                         Config(("Data Analyst",), (), keywords=("SQL", "Excel")))

    def test_contact_destinations_do_not_override_skills(self):
        expected = Config(("Data Analyst",), (), keywords=("SQL", "Excel", "Tableau"))
        for contact in ("[Portfolio](https://example.test/teacher)",
                        "[Portfolio](/python/teacher)",
                        "<https://example.test/python/teacher>",
                        "[Email](mailto:teacher.python@example.test)",
                        "[teacher@example.test](mailto:teacher@example.test)",
                        "Portfolio:www.example.test/python/teacher"):
            with self.subTest(contact=contact):
                self.assertEqual(resume.infer(contact + "\nSQL, Excel, Tableau"), expected)

    def test_relative_markdown_destinations_do_not_supply_titles_or_skills(self):
        expected = Config(("Data Analyst",), (), keywords=("SQL", "Excel", "Tableau"))
        for link in ("[Portfolio](/projects/teacher(v2))",
                     "[portfolio]: /projects/teacher",
                     "[portfolio]:\n  /projects/teacher(v2)/python",
                     "  [portfolio]: \r\n\t</projects/teacher/python>",
                     r"[Portfolio](/projects/\)/teacher(v2)/python)"):
            with self.subTest(link=link):
                self.assertEqual(resume.infer(link + "\nSQL, Excel, Tableau"), expected)
        for text in ("[SQL](/projects/teacher(v2(test)))[Excel](/python) Tableau",
                     "[SQL][portfolio] Excel Tableau\n[portfolio]: /projects/teacher",
                     r"[SQL](/projects/teacher\(v2)Excel Tableau"):
            with self.subTest(text=text):
                self.assertEqual(resume.infer(text), expected)

    def test_visible_link_labels_still_count(self):
        expected = Config(("Data Analyst",), (), keywords=("SQL",))
        for text in ("[Data Analyst](mailto:teacher@example.test)\n[SQL](https://example.test/python)",
                     "<teacher@example.test>|Data Analyst|<https://example.test/python>|SQL"):
            with self.subTest(text=text):
                self.assertEqual(resume.infer(text), expected)

    def test_repeated_link_boundaries_in_one_long_token(self):
        expected = Config(("Data Analyst",), (), keywords=("SQL", "Excel"))
        for count in (1, 60_000):
            with self.subTest(count=count):
                openings = "](" * count
                self.assertEqual(resume.infer(openings + "https://example.test/teacher\nSQL, Excel"), expected)
                self.assertEqual(resume.infer("[SQL" + openings + "/teacher" + ")" * count + "Excel"), expected)

    def test_bulleted_job_heading(self):
        self.assertEqual(resume.infer("\u2022 Senior Data Analyst").titles, ("Data Analyst",))

    def test_customer_and_it_support_match_separately(self):
        board = Board("lever", "fictional", "Example")
        customer = resume.infer("Customer Service Representative")
        self.assertEqual(customer.titles, ("Customer Support Specialist",))
        config = Config(resume.aliases(customer.titles), ())
        for title in ("Customer Support Specialist", "Customer Service Representative",
                      "Customer Support Representative", "Customer Service Agent", "Customer Service Specialist"):
            job = Posting(title, "", "https://example.test/")
            _, result = search.match(config, board, job)
            self.assertEqual(result["reasons"], [f"Title matches {title}"])
        it = Posting("IT Support Specialist", "", "https://example.test/")
        self.assertIsNone(search.match(config, board, it))
        self.assertEqual(resume.infer(it.title).titles, (it.title,))
        _, result = search.match(Config(resume.aliases((it.title,)), ()), board, it)
        self.assertEqual(result["reasons"], ["Title matches IT Support Specialist"])

    def test_expand_only_for_literal_search(self):
        profile = resume.infer("Software Engineer\nPython, SQL")
        titles = resume.aliases(profile.titles)
        self.assertEqual(titles[0], "Software Engineer")
        self.assertIn("Software Developer", titles)
        self.assertEqual(resume.aliases(profile.titles * 2), titles)
        board = Board("lever", "fictional", "Example")
        config = Config(titles, (), keywords=profile.keywords)
        job = Posting("Senior Software Developer", "", "https://example.test/", "SQL & Python")
        _, result = search.match(config, board, job)
        self.assertEqual(result["reasons"], ["Title matches Software Developer",
                                             "Keywords match Python, SQL"])
        for title in ("Civil Engineer", "Business Developer", "Software Developers"):
            self.assertIsNone(search.match(config, board, Posting(title, "", job.url)))

    def test_headline_then_history_no_duplicate_or_overlapping_titles(self):
        text = ("Senior Product Marketing Manager\nSQL, Tableau, Excel, Power BI\n"
                "Experience\nData Analyst | Example\nProject Manager\n"
                "Data Analyst\nAccount Executive\n")
        self.assertEqual(resume.infer(text).titles,
                         ("Product Marketing Manager", "Data Analyst", "Project Manager"))
        self.assertEqual(resume.infer("Accountant\nTarget job title: Product Designer\n"
                                      "Marketing Manager\n").titles[0], "Product Designer")

    def test_target_and_specialty_modifiers(self):
        for headline, expected in [
            ("Software Developer\nTarget role: Senior Data Analyst", "Data Analyst"),
            ("Project Manager\nSeeking a Senior Data Analyst role", "Data Analyst"),
            ("Senior Software Engineering Manager", "Engineering Manager"),
            ("Technical Recruiter", "Recruiter"),
            ("Construction Project Manager", "Project Manager"),
            ("B2B Account Executive", "Account Executive"),
            ("Growth Marketing Lead", "Growth Marketing Manager"),
            ("Digital Marketing Specialist", "Marketing Manager"),
            ("Customer Success Lead", "Customer Success Manager"),
            ("ICU Registered Nurse", "Registered Nurse"),
            ("High School English Teacher", "Teacher"),
            ("Journeyman Electrician", "Electrician"),
            ("Master Plumber", "Plumber"),
        ]:
            with self.subTest(headline=headline):
                self.assertEqual(resume.infer(headline).titles[0], expected)

    def test_specialist_headlines_keep_distinct_generic_roles(self):
        text = ("Senior Technical Lead | Applied AI Engineer\n"
                "ServiceNow Business Analyst\nTarget role: ITSM Analyst")
        self.assertEqual(resume.infer(text).titles,
                         ("IT Service Management Analyst", "Technology Lead", "Machine Learning Engineer"))
        for title, role in [
            ("Tech Lead", "Technology Lead"),
            ("AI Engineer", "Machine Learning Engineer"),
            ("AI Software Engineer", "Machine Learning Engineer"),
            ("Generative AI Engineer", "Machine Learning Engineer"),
            ("IT Service Management Lead", "IT Service Manager"),
            ("ServiceNow Business Analyst", "ServiceNow Analyst"),
            ("ServiceNow ITSM Analyst", "ServiceNow Analyst"),
            ("Business Analyst", "Business Analyst"),
            ("Software Engineer", "Software Engineer"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(resume.infer(title).titles, (role,))
                self.assertIn(title, resume.aliases((role,)))
        for text in ("ServiceNow, ITIL, ITSM", "Supported a technical lead", "AI and technology leadership"):
            self.assertEqual(resume.infer(text, require_title=False).titles, ())

    def test_web_and_it_headlines_map_to_search_roles_and_known_public_titles(self):
        for title, role in [
            ("Web Designer", "Web Designer"),
            ("IT Support Analyst", "IT Support Specialist"),
            ("Desktop Support Analyst", "IT Support Specialist"),
            ("IT Manager", "IT Manager"),
            ("Information Technology Manager", "IT Manager"),
            ("Systems and Network Administrator", "Network Administrator"),
            ("Network Administrator", "Network Administrator"),
            ("IT Project Lead", "IT Project Manager"),
            ("IT Project Manager", "IT Project Manager"),
            ("IT Business Analyst", "Business Analyst"),
            ("ServiceNow Business Analyst", "ServiceNow Analyst"),
            ("Solutions Architect", "Solutions Architect"),
            ("Solution Architect", "Solutions Architect"),
            ("Integration Architect", "Solutions Architect"),
            ("IT Service Request Management", "IT Service Management Analyst"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(resume.infer("Senior " + title).titles, (role,))
                self.assertIn(title, resume.aliases((role,)))
                self.assertEqual(context.public_title(title.upper()), title)
                self.assertEqual(context.public_title("Senior " + title), title)
                self.assertEqual(context.public_title(title + " extra words"), "")

    def test_it_skills_and_private_text_are_not_public_titles(self):
        for text in ("Web design, HTML, CSS", "ITIL, networking, systems integration",
                     "AWS Certified Solutions Architect", "Worked with an IT Project Lead"):
            with self.subTest(text=text):
                self.assertEqual(resume.infer(text, require_title=False).titles, ())
                self.assertEqual(context.public_title(text), "")
        private = ["IT Manager Alex Example", "Alex Example Web Designer", "Solution Architect 555-0101",
                   "IT Support Analyst alex@example.invalid", "it.manager@example.invalid",
                   "Senior Integration Architect at Example Labs", "IT Project Lead\nSend my resume"]
        for text in private:
            self.assertEqual(context.public_title(text), "")
        self.assertEqual(context.queries({"research_plan": [dict(topic="role", title=t) for t in private]}), [])

    def test_role_vocabulary_and_specialties(self):
        self.assertIsInstance(resume.ROLE_TITLES, frozenset)
        for title in sorted(resume.ROLE_TITLES):
            with self.subTest(title=title):
                phrases = resume.aliases((title,))
                self.assertIn(title, phrases)
                for phrase in phrases:
                    self.assertEqual(resume.infer(phrase).titles, (title,), phrase)
        for title in ("Data Engineer", "Product Manager", "UX Designer", "Engineering Manager",
                      "Customer Success Manager", "Sales Representative", "Growth Manager",
                      "Operations Manager", "Financial Analyst", "Recruiter", "Registered Nurse",
                      "Teacher", "Electrician", "Plumber"):
            with self.subTest(title=title):
                self.assertEqual(resume.infer("## " + title.upper()).titles, (title,))

    def test_distinct_skills_can_substitute_for_missing_title(self):
        for skills, title in [
            ("Python, JavaScript, React, Git", "Software Engineer"),
            ("Excel, SQL, Power BI, Tableau", "Data Analyst"),
            ("Figma, wireframing, user research", "UX Designer"),
            ("Google Ads, SEO, email marketing", "Marketing Manager"),
            ("patient care, medication administration, BLS", "Registered Nurse"),
        ]:
            with self.subTest(skills=skills):
                self.assertEqual(resume.infer(skills).titles[0], title)

    def test_no_guess_from_names_contacts_or_weak_signals(self):
        for text in ("", "Alex Carpenter\nteacher@example.test", "Teamwork, leadership, sales",
                     "SQL sql SQL", "Partnered with a recruiter", "bioinformatics", "NoSQL Excel"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "target job title") as caught:
                    resume.infer(text)
                self.assertNotIn("Alex", str(caught.exception))


TRANSITIONAL = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"


def docx(xml):
    data = BytesIO()
    with ZipFile(data, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
        archive.writestr("docProps/core.xml", "<author>Private</author>")
    return data.getvalue()


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def read(self, extension, data):
        path = self.root / ("Private" + extension)
        path.write_bytes(data)
        return resume.read_resume(path)

    def assert_private_error(self, extension, data, suggestion):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output), self.assertNoLogs(level="DEBUG"):
            with self.assertRaisesRegex(ValueError, suggestion) as caught:
                self.read(extension, data)
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn("Private", str(caught.exception))
        self.assertNotIn(str(self.root), str(caught.exception))

    def test_utf8_with_optional_bom(self):
        for extension in (".TXT", ".md"):
            self.assertEqual(self.read(extension, b"\xef\xbb\xbf" + "Caf\u00e9\nTeacher".encode()),
                             "Caf\u00e9\nTeacher")

    def test_invalid_or_empty_files_do_not_echo_input(self):
        with self.assertRaises(ValueError) as caught:
            resume.read_resume(self.root / "Private.txt")
        self.assertNotIn("Private", str(caught.exception))
        for extension, data, hint in [
            (".rtf", b"Private", "txt"), (".txt", b"Private\xff", "UTF-8"),
            (".md", b"Private\x00", "text"), (".txt", b" \n\t", "text"),
            (".txt", b"\x01\x02Private", "text"),
            (".docx", b"Private", "DOCX"), (".docx", docx(b"<Private"), "DOCX"),
            (".docx", docx(f'<document xmlns="{TRANSITIONAL}"/>'), "No readable text"),
            (".docx", docx(b"<unrelated><t>Private</t></unrelated>"), "DOCX"),
            (".docx", docx('<!DOCTYPE document [<!ENTITY x "Private">]>'
                           f'<document xmlns="{TRANSITIONAL}"><t>&x;</t></document>'), "DOCX"),
        ]:
            with self.subTest(extension=extension, hint=hint):
                self.assert_private_error(extension, data, hint)

    def test_docx_requires_a_wordprocessingml_document(self):
        for xml in ('<document xmlns="urn:unrelated"><t>Private</t></document>',
                    '<document><t>Private</t></document>',
                    f'<unrelated xmlns="{TRANSITIONAL}"><t>Private</t></unrelated>'):
            with self.subTest(xml=xml):
                self.assert_private_error(".docx", docx(xml), "Cannot read DOCX")

    def test_docx_preserves_runs_paragraphs_and_breaks(self):
        for namespace in (TRANSITIONAL, STRICT):
            with self.subTest(namespace=namespace):
                xml = f"""<w:document xmlns:w="{namespace}" xmlns:x="urn:unrelated">
                <w:body><t>Private</t><x:t>Private</x:t>
                <w:p><w:r><w:t>Soft</w:t></w:r><w:r><w:t>ware Engineer</w:t></w:r></w:p>
                <w:p><w:r><w:t>Python</w:t><w:tab/><w:t>SQL</w:t><w:br/><w:t>Git</w:t></w:r></w:p>
                </w:body></w:document>"""
                self.assertEqual(self.read(".DOCX", docx(xml)), "Software Engineer\nPython\tSQL\nGit")

    def test_budgets_reject_before_parsing(self):
        with patch.object(resume, "_MAX_FILE", 16):
            self.assertEqual(self.read(".txt", b"x" * 16), "x" * 16)
            self.assert_private_error(".txt", b"x" * 17, "large")
        compressed = docx(f'<document xmlns="{TRANSITIONAL}"><t>' + "x" * 100000 + "</t></document>")
        with patch.object(resume, "_MAX_XML", 1024), patch.object(ZipFile, "open") as read:
            self.assert_private_error(".docx", compressed, "DOCX")
            read.assert_not_called()
        crowded = f'<document xmlns="{TRANSITIONAL}"><t>Private</t>' + "<r/>" * 50001 + "</document>"
        self.assert_private_error(".docx", docx(crowded), "DOCX")
        with patch.object(resume, "_MAX_TEXT", 8):
            self.assert_private_error(".txt", b"Private data", "large")
            with self.assertRaisesRegex(ValueError, "large"):
                resume.infer("Software Engineer")

    def test_optional_pdf_dependency(self):
        with patch.dict(sys.modules, {"pypdf": None}):
            self.assert_private_error(".pdf", b"%PDF-1.4\nPrivate", r"install '\.\[pdf\]' in the JobHawk checkout")
            self.assertEqual(self.read(".txt", b"Teacher"), "Teacher")

    @unittest.skipUnless(find_spec("pypdf"), "requires the pdf extra")  # check-tests: allow optional PDF reader
    def test_pdf_text_scan_encryption_and_parser_diagnostics(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        writer = PdfWriter()

        def pdf():
            data = BytesIO()
            writer.write(data)
            return data.getvalue()

        page = writer.add_blank_page(612, 792)
        self.assert_private_error(".pdf", pdf(), "text")
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf 50 750 Td (Data Analyst) Tj ET")
        page[NameObject("/Contents")] = content
        self.assertEqual(self.read(".pdf", pdf()), "Data Analyst")
        writer.encrypt("Private")
        self.assert_private_error(".pdf", pdf(), "encrypted")
        self.assert_private_error(".pdf", b"Private\n%PDF-1.4\nPrivate", "PDF")
        writer = PdfWriter()
        for _ in range(resume._MAX_PAGES + 1):
            writer.add_blank_page(612, 792)
        self.assert_private_error(".pdf", pdf(), "large")
