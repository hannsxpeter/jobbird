"""In-memory rendering checks with fictional, literal resume text."""

from importlib.util import find_spec
from io import BytesIO
import sys
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from jobhawk import ats, resume
from jobhawk.cv_render import render


PDF = find_spec("reportlab") and find_spec("pypdf")
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ROLE = "Analyst | Example & Co."
BULLET = "- Reduced delays by 17% (Q1) using SQL."
CONTINUED = ["Analyst | Alpha", "- Filed invoices.", "- Built SQL dashboards for",
             "  North America in 2024.", BULLET, " " * 32 + "across both teams."]
VERA_MARKERS = "-+*\u2022\u2013\u2014"
MISSING_MARKERS = "\u25cf\u25aa\u25e6"


def sample():
    return {
        "version": 1,
        "header": ["Zoë García", "zoe@example.test | +1 202 555 0123", "Montréal · QC"],
        "sections": [
            {"heading": "Experience", "lines": [
                ROLE, BULLET, BULLET, "• Compared “A” < B & C > D for €45.",
                '</w:t><w:hyperlink r:id="x"><script>test</script>',
                '<img src="https://example.test/private"/>',
            ]},
            {"heading": "Skills & Tools", "lines": ["SQL, R&D, C++ (C#)"]},
            {"heading": "Education", "lines": ["Example Academy"]},
        ],
    }


def expected(doc):
    lines = doc["header"].copy()
    for section in doc["sections"]:
        lines.extend([section["heading"], *section["lines"]])
    return "\n".join(lines)


def marked_bullet(marker):
    doc = sample()
    doc["sections"][0]["lines"] = [ROLE, marker + " Built SQL dashboards for", CONTINUED[3]]
    return doc


class RenderTests(unittest.TestCase):
    def test_docx_all_v1_markers_preserve_continuations(self):
        for marker in VERA_MARKERS + MISSING_MARKERS:
            doc = marked_bullet(marker)
            data, _ = render(doc, "classic", "docx")
            self.assertEqual(resume._docx(data).strip(), expected(doc))

    def test_docx_bullet_continuations_keep_spaces_and_body_style(self):
        doc = sample()
        doc["sections"][0]["lines"] = CONTINUED.copy()
        data, _ = render(doc, "classic", "docx")
        self.assertEqual(resume._docx(data).strip(), expected(doc))
        with ZipFile(BytesIO(data)) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        paragraphs = list(root.iter(WORD + "p"))
        for index in (7, 9):
            self.assertIsNone(paragraphs[index].find(".//" + WORD + "b"))
            self.assertIsNone(paragraphs[index].find(".//" + WORD + "keepNext"))

    def test_docx_preserves_indented_bullets_and_their_wrapped_alignment(self):
        doc = sample()
        doc["sections"][0]["lines"] = [
            ROLE, "  - Indented bullet", BULLET, "  - Nested example", "    • Deeper example",
        ]
        for style in ("classic", "compact"):
            data, _ = render(doc, style, "docx")
            self.assertEqual(resume._docx(data).strip(), expected(doc))
            file = {"name": "sample.docx", "buffer": data}
            self.assertEqual(ats.assess(expected(doc), attachment=file)["status"], "ready")
            with ZipFile(BytesIO(data)) as archive:
                root = ElementTree.fromstring(archive.read("word/document.xml"))
            role = list(root.iter(WORD + "p"))[4]
            self.assertIsNotNone(role.find(".//" + WORD + "keepNext"))
            first, parent, nested, deeper = [
                int(node.get(WORD + "left")) for node in root.iter(WORD + "ind")
            ]
            self.assertEqual(first, nested)
            self.assertTrue(parent < nested < deeper)

    def test_docx_skips_list_separators_without_dropping_repeated_bullets(self):
        doc = sample()
        doc["sections"][0]["lines"] = [ROLE, BULLET, "", BULLET]
        data, _ = render(doc, "compact", "docx")
        self.assertEqual(doc["sections"][0]["lines"], [ROLE, BULLET, "", BULLET])
        self.assertEqual(resume._docx(data).strip(), expected(doc).replace("\n\n", "\n"))

    def test_only_bullets_allow_bounded_indentation_and_only_sections_allow_separators(self):
        doc = sample()
        doc["sections"][0]["lines"] = [" " * 32 + BULLET]
        data, _ = render(doc, "classic", "docx")
        self.assertEqual(resume._docx(data).strip(), expected(doc))
        invalid = [
            dict(doc, header=["  - Name"]), dict(doc, header=[""]),
            dict(doc, sections=[{"heading": "  - Heading", "lines": [BULLET]}]),
            dict(doc, sections=[{"heading": "", "lines": [BULLET]}]),
            *(dict(doc, sections=[{"heading": "Experience", "lines": lines}])
              for lines in ([""], ["", ""], ["  "], [BULLET, " "], ["  Role"], ["\t- Tab"],
                            [BULLET, "", "  Text"], [BULLET, " " * 33 + "Text"],
                            [BULLET, " \xa0Text"], [BULLET, "\tText"], [ROLE, "  Text"],
                            ["+123", "  Text"], ["\u2022Joined", "  Text"], ["# Label", "  Text"],
                            ["  - Bad\x00text"], ["  - Trailing "], ["\xa0- Space"],
                            [" " * 33 + BULLET], [BULLET] + [""] * 4096 + [BULLET])),
        ]
        for item in invalid:
            for fmt in ("docx", "pdf"):
                with self.assertRaises(ValueError):
                    render(item, "classic", fmt)

    def test_docx_literal_order_layout_and_ats(self):
        doc = sample()
        for style, margin, size in (("classic", "1152", "22"), ("compact", "936", "20")):
            with self.subTest(style=style), patch("socket.socket.connect") as connect:
                data, checks = render(doc, style, "docx")
                self.assertIsInstance(data, bytes)
                self.assertEqual(checks, {"format": "docx", "verified": True, "pages": None})
                self.assertEqual(render(doc, style, "docx"), (data, checks))
                connect.assert_not_called()
                self.assertEqual(doc, sample())
                self.assertEqual(resume._docx(data).strip(), expected(doc))
                file = {"name": "sample.docx", "buffer": data}
                self.assertEqual(ats.assess(expected(doc), attachment=file)["status"], "ready")
                with ZipFile(BytesIO(data)) as archive:
                    self.assertCountEqual(archive.namelist(),
                                          ["[Content_Types].xml", "_rels/.rels", "word/document.xml"])
                    self.assertTrue(all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in archive.infolist()))
                    root = ElementTree.fromstring(archive.read("word/document.xml"))
                for tag in ("hyperlink", "tbl", "drawing", "fldSimple", "instrText", "script"):
                    self.assertIsNone(root.find(".//" + WORD + tag))
                self.assertEqual(root.find(".//" + WORD + "pgMar").get(WORD + "left"), margin)
                name, contact, _, heading, role, bullet, *_ = root.iter(WORD + "p")
                self.assertIsNotNone(name.find(".//" + WORD + "b"))
                self.assertIsNone(contact.find(".//" + WORD + "b"))
                self.assertIsNotNone(heading.find(".//" + WORD + "keepNext"))
                self.assertIsNotNone(role.find(".//" + WORD + "b"))
                self.assertGreater(int(bullet.find(".//" + WORD + "ind").get(WORD + "hanging")), 0)
                self.assertEqual(bullet.find(".//" + WORD + "sz").get(WORD + "val"), size)
                if style == "classic":
                    self.assertIsNotNone(heading.find(".//" + WORD + "pBdr"))

    def test_invalid_inputs_and_budget_refused_before_formatting(self):
        doc = sample()
        invalid = [
            {}, dict(doc, version=True), dict(doc, version=2), dict(doc, file="private"),
            dict(doc, header="private"), dict(doc, header=[], sections=[]),
            dict(doc, sections=[dict(doc["sections"][0], link="private")]),
            dict(doc, sections=[{"heading": "Skills", "lines": []}]),
            dict(doc, header=["x"] * 4097), dict(doc, header=["x" * resume._MAX_TEXT]),
            *(dict(doc, header=[v]) for v in (None, 5, "", "  ", "a\nb", "a\x00b", "\ud800")),
        ]
        messages = set()
        with patch.object(ZipFile, "__init__") as opened:
            for args in ([(d, "classic", "docx") for d in invalid]
                         + [(doc, "private", "pdf"), (doc, "compact", "private")]):
                with self.assertRaises(ValueError) as error:
                    render(*args)
                messages.add(str(error.exception))
            opened.assert_not_called()
        self.assertEqual(len(messages), 1)
        self.assertNotIn("private", messages.pop())

    def test_docx_rejects_changed_readback_and_private_diagnostics(self):
        doc = sample()
        changed = expected(doc).replace("17%", "18%")
        with patch.object(resume, "_docx", return_value=changed), self.assertRaises(ValueError):
            render(doc, "classic", "docx")
        with patch.object(resume, "_docx", side_effect=RuntimeError("private")):
            with self.assertRaises(ValueError) as error:
                render(doc, "compact", "docx")
            self.assertNotIn("private", str(error.exception))
        for cap in ("_MAX_FILE", "_MAX_XML"):
            with patch.object(resume, cap, 100), self.assertRaises(ValueError):
                render(doc, "classic", "docx")

    def test_optional_pdf_dependencies_leave_word_available(self):
        for missing in ("pypdf", "reportlab"):
            with patch.dict(sys.modules, {missing: None}):
                with self.assertRaises(ImportError):
                    render(sample(), "classic", "pdf")
                data, _ = render(sample(), "compact", "docx")
                self.assertEqual(resume._docx(data).strip(), expected(sample()))


@unittest.skipUnless(PDF, "Optional PDF extras")  # check-tests: allow full suite installs both extras
class PdfTests(unittest.TestCase):
    def test_pdf_v1_markers_preserve_continuations_or_refuse_missing_glyphs(self):
        from pypdf import PdfReader

        for marker in VERA_MARKERS:
            doc = marked_bullet(marker)
            data, _ = render(doc, "compact", "pdf")
            page, = PdfReader(BytesIO(data)).pages
            self.assertEqual(page.extract_text().split(), expected(doc).split())
        for marker in MISSING_MARKERS:
            with self.assertRaises(ValueError):
                render(marked_bullet(marker), "compact", "pdf")

    def test_pdf_bullet_continuations_remain_indented_body_text(self):
        from pypdf import PdfReader

        doc = sample()
        doc["sections"][0]["lines"] = CONTINUED.copy()
        positions = {}

        def position(text, cm, tm, font, size):
            if text.strip():
                positions[text.strip()] = (tm[4], font["/BaseFont"])

        data, _ = render(doc, "compact", "pdf")
        page, = PdfReader(BytesIO(data)).pages
        text = page.extract_text(visitor_text=position)
        self.assertEqual(text.split(), expected(doc).split())
        left, body = positions[BULLET]
        for index in (3, 5):
            x, face = positions[CONTINUED[index].strip()]
            self.assertGreater(x, left)
            self.assertEqual(face, body)
            left = x

    def test_nested_bullets_wrap_within_margins_and_skip_list_separators(self):
        from pypdf import PdfReader

        doc = sample()
        doc["sections"][0]["lines"] = [
            ROLE, BULLET, "  - Nested example", "    - " + "W" * 140, "", "  - Indented bullet",
        ]
        for style, margin in (("classic", 57.6), ("compact", 46.8)):
            positions = []

            def position(text, cm, tm, font, size):
                if text.strip():
                    positions.append((text.strip(), tm[4], tm[5], size))

            data, _ = render(doc, style, "pdf")
            from reportlab.pdfbase.pdfmetrics import stringWidth

            page, = PdfReader(BytesIO(data)).pages
            text = page.extract_text(visitor_text=position)
            self.assertEqual("".join(text.split()), "".join(expected(doc).split()))
            self.assertNotIn("\n\n", text)
            parent, nested, deep = positions[5:8]
            self.assertEqual(parent[1], margin)
            self.assertTrue(parent[1] < nested[1] < deep[1])
            self.assertTrue(deep[0].startswith("- W"))
            continuation = deep[1] + stringWidth("- ", "ResumeSans", deep[3])
            wrapped = [row for row in positions if row[0].startswith("W")]
            self.assertTrue(wrapped)
            for line, x, _, size in [deep, *wrapped]:
                self.assertLessEqual(x + stringWidth(line, "ResumeSans", size), 612 - margin)
            for _, x, _, _ in wrapped:
                self.assertAlmostEqual(x, continuation, places=4)
            after = next(row for row in positions if row[0] == "- Indented bullet")
            self.assertEqual(after[1], nested[1])
            self.assertAlmostEqual(wrapped[-1][2] - after[2], parent[2] - nested[2])

    def test_literal_selectable_text_and_deterministic_styles(self):
        from pypdf import PdfReader

        doc = sample()
        outputs = []
        for style in ("classic", "compact"):
            with self.subTest(style=style), patch("socket.socket.connect") as connect:
                data, checks = render(doc, style, "pdf")
                self.assertIsInstance(data, bytes)
                self.assertEqual(checks, {"format": "pdf", "verified": True, "pages": 1})
                self.assertEqual(render(doc, style, "pdf"), (data, checks))
                connect.assert_not_called()
                outputs.append(data)
                reader = PdfReader(BytesIO(data))
                page, = reader.pages
                self.assertEqual((page.mediabox.width, page.mediabox.height), (612, 792))
                self.assertNotIn("/Annots", page)
                self.assertNotIn("/XObject", page["/Resources"])
                self.assertNotIn("/AcroForm", reader.root_object)
                self.assertNotIn("/OpenAction", reader.root_object)
                self.assertNotIn("example.test", str(reader.metadata))
                self.assertEqual(page.extract_text().strip().splitlines(), expected(doc).splitlines())
                self.assertEqual(doc, sample())
        self.assertNotEqual(*outputs)

    def test_multipage_long_line_and_headings_stay_with_content(self):
        from pypdf import PdfReader

        doc = sample()
        doc["sections"][0]["lines"].append("- " + "W" * 4500 + " end")
        for i in range(55):
            doc["sections"].append({"heading": f"Project {i}",
                                    "lines": [ROLE, f"- Result {i}", BULLET]})
        for style, margin, body in (("classic", 57.6, 11), ("compact", 46.8, 10)):
            positions = []

            def position(text, cm, tm, font, size):
                if text.strip():
                    positions.append((text.strip(), tm[4], tm[5], size))

            data, checks = render(doc, style, "pdf")
            from reportlab.pdfbase.pdfmetrics import stringWidth

            pages = [page.extract_text(visitor_text=position).strip() for page in PdfReader(BytesIO(data)).pages]
            self.assertEqual(checks["pages"], len(pages))
            self.assertTrue(1 < len(pages) < 25)
            self.assertEqual("".join(" ".join(pages).split()), "".join(expected(doc).split()))
            self.assertEqual(positions[0][1], margin)
            self.assertGreater(positions[0][3], body)
            self.assertTrue(any(line.startswith("WW") and x > margin for line, x, _, _ in positions))
            for line, x, y, size in positions:
                self.assertTrue(margin <= y <= 792 - margin)
                if line.startswith("WW"):
                    self.assertEqual(size, body)
                    self.assertLessEqual(x + stringWidth(line, "ResumeSans", size), 612 - margin)
            for page in pages:
                self.assertNotRegex(page, r"Project \d+$")
                self.assertFalse(page.endswith(ROLE))

    def test_missing_and_zero_index_glyphs_fail_privately(self):
        for char in ("漢", "\u010e"):
            doc = sample()
            doc["sections"][1]["lines"].append("private" + char)
            with self.assertRaises(ValueError) as error:
                render(doc, "classic", "pdf")
            self.assertNotIn(char, str(error.exception))
            self.assertNotIn("private", str(error.exception))
            data, _ = render(doc, "classic", "docx")
            self.assertEqual(resume._docx(data).strip(), expected(doc))

    def test_page_budget_stops_before_serialization(self):
        doc = sample()
        doc["sections"][0]["lines"].append("W" * 150000)
        with patch("reportlab.pdfgen.canvas.Canvas.save") as save, self.assertRaises(ValueError):
            render(doc, "compact", "pdf")
        save.assert_not_called()

    def test_pdf_rejects_changed_readback(self):
        doc = sample()
        with patch("pypdf.PageObject.extract_text", return_value=expected(doc).replace("17%", "18%")):
            with self.assertRaises(ValueError):
                render(doc, "classic", "pdf")
