"""Render and check a single-column resume entirely in memory."""

from dataclasses import dataclass
from importlib.resources import files
from io import BytesIO
import sys
from threading import Lock
from types import ModuleType
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import draft, resume


@dataclass(frozen=True)
class _Type:
    size: float
    leading: float
    before: float
    color: str
    bold: bool = False


_CLASSIC = {
    "name": _Type(24, 30, 0, "142F4B", True),
    "contact": _Type(10, 13, 2, "47596C"),
    "heading": _Type(13, 20, 12, "096272", True),
    "role": _Type(11, 15, 5, "142F4B", True),
    "body": _Type(11, 15, 3, "202933"),
}
_COMPACT = {
    "name": _Type(20, 25, 0, "161616", True),
    "contact": _Type(10, 12.5, 1, "454545"),
    "heading": _Type(12, 15, 8, "161616", True),
    "role": _Type(10, 13, 3, "202020", True),
    "body": _Type(10, 13, 1.5, "262626"),
}
_STYLES = {"classic": (57.6, _CLASSIC), "compact": (46.8, _COMPACT)}
_BULLETS = "-+*\u2022\u25cf\u25aa\u25e6\u2013\u2014"
_MAX_INDENT = 32
_RULE = "8BB5BC"
_PDF_LOCK = Lock()  # ReportLab shares its registered TrueType fonts across documents.


def _fields(obj, keys):
    if (type(obj) is not dict or len(obj) != len(keys)
            or any(type(k) is not str or k not in keys for k in obj)):
        raise ValueError


def _paragraphs(document):
    """Snapshot plain v1 values within the reader's text and structure budgets."""
    _fields(document, ("version", "header", "sections"))
    version, header, sections = document["version"], document["header"], document["sections"]
    if (type(version) is not int or version != 1 or type(header) is not list
            or type(sections) is not list):
        raise ValueError
    rows = []
    remaining = resume._MAX_TEXT
    remaining_lines = 4096

    def add(kind, text, after_bullet=False):
        nonlocal remaining, remaining_lines
        if type(text) is not str or not remaining_lines or len(text) >= remaining:
            raise ValueError
        remaining -= len(text) + 1
        remaining_lines -= 1
        if kind == "body" and text == "":
            return False  # A list separator ends the bullet without adding a row.
        if not text or text.rstrip() != text or not text.replace("\xa0", " ").isprintable():
            raise ValueError
        content = text.lstrip(" ")
        if len(text) - len(content) > _MAX_INDENT or content[0].isspace():
            raise ValueError
        if kind == "body" and content[0] in _BULLETS and content[1:2].isspace():
            kind = "bullet"
            previous, label = rows[-1]
            # A short lead-in can end in a company abbreviation such as Inc.
            if previous == "body" and len(label) <= 140:
                rows[-1] = ("role", label)
        elif text.startswith(" "):
            if not after_bullet:
                raise ValueError
            kind = "continuation"
        rows.append((kind, text))
        return kind == "bullet"

    for i, text in enumerate(header):
        add("contact" if i else "name", text)
    for section in sections:
        _fields(section, ("heading", "lines"))
        add("heading", section["heading"])
        lines = section["lines"]
        if type(lines) is not list:
            raise ValueError
        after_bullet = False
        for text in lines:
            after_bullet = add("body", text, after_bullet)
        if rows[-1][0] == "heading":
            raise ValueError
    if not any(c.isalnum() for _, text in rows for c in text):
        raise ValueError
    return rows


def _word_paragraph(kind, text, styles):
    face = styles.get(kind, styles["body"])
    keep = "<w:keepNext/><w:keepLines/>" if face.bold else ""
    rule = ""
    if kind == "heading" and styles is _CLASSIC:
        rule = (f'<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="2" '
                f'w:color="{_RULE}"/></w:pBdr>')
    indent = ""
    if kind in ("bullet", "continuation"):
        # Literal spaces position the first line. Offset continuations by about 2.5 pt per space.
        hanging = (200 if kind == "bullet" else 0) + 50 * (len(text) - len(text.lstrip(" ")))
        indent = f'<w:ind w:left="{hanging}" w:hanging="{hanging}"/>'
    weight = "<w:b/>" if face.bold else ""
    return (f'<w:p><w:pPr>{keep}{rule}<w:spacing w:before="{round(face.before * 20)}" '
            f'w:after="0" w:line="{round(face.leading * 20)}" w:lineRule="atLeast"/>{indent}</w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>{weight}'
            f'<w:color w:val="{face.color}"/><w:sz w:val="{round(face.size * 2)}"/></w:rPr>'
            f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>')


def _docx(rows, margin, styles):
    body = "".join(_word_paragraph(kind, text, styles) for kind, text in rows)
    m = round(margin * 20)
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:body>{body}<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
           f'<w:pgMar w:top="{m}" w:right="{m}" w:bottom="{m}" w:left="{m}" '
           'w:header="0" w:footer="0" w:gutter="0"/></w:sectPr></w:body></w:document>').encode()
    if len(xml) > resume._MAX_XML:
        raise ValueError
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, part in (("[Content_Types].xml", draft._TYPES), ("_rels/.rels", draft._RELS),
                           ("word/document.xml", xml)):
            archive.writestr(ZipInfo(name), part, compress_type=ZIP_DEFLATED)
    data = buffer.getvalue()
    if len(data) > resume._MAX_FILE:
        raise ValueError
    extracted = resume._docx(data)
    if len(extracted) > resume._MAX_TEXT or extracted.strip().splitlines() != [text for _, text in rows]:
        raise ValueError
    return data, None


def _pdf_tools():
    # Bypass ReportLab's optional application and home-directory Python scripts.
    hooks = {key: ModuleType(key) for key in ("reportlab_mods", "reportlab_settings")}
    for key, module in hooks.items():
        sys.modules.setdefault(key, module)
    try:
        from pypdf import PdfReader
        import reportlab
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas
    finally:
        for key, module in hooks.items():
            if sys.modules.get(key) is module:
                del sys.modules[key]

    fonts = []
    for name, resource in (("ResumeSans", "Vera.ttf"), ("ResumeBold", "VeraBd.ttf")):
        font_data = files(reportlab).joinpath("fonts", resource).read_bytes()
        pdfmetrics.registerFont(TTFont(name, BytesIO(font_data)))
        font = pdfmetrics.getFont(name)
        if font.face._ttf_data != font_data:
            raise ValueError
        fonts.append(font)
    return Canvas, PdfReader, fonts


def _wrap(text, font, size, width, hanging):
    """Fit actual Vera advances, breaking even a long unspaced token in linear work."""
    start = 0
    while start < len(text):
        indent = hanging if start else 0
        room = (width - indent) * 1000 / size
        end = start
        space = start
        while end < len(text):
            code = ord(text[end])
            if not font.face.charToGlyph.get(code):
                raise ValueError
            room -= font.face.charWidths[code]
            if room < 0:
                break
            if text[end].isspace() and (start or not hanging or end > 1):
                space = end
            end += 1
        if end < len(text) and space > start and not text[end].isspace():
            end = space
        if end == start:
            raise ValueError
        yield indent, text[start:end].rstrip(), end == len(text)
        start = end
        while start < len(text) and text[start].isspace():
            start += 1


def _blocks(rows, styles, fonts, margin):
    """Keep each heading and any short role with the first line that follows."""
    block = []
    height = 0
    for kind, text in rows:
        face = styles.get(kind, styles["body"])
        font = fonts[face.bold]
        offset = hanging = 0
        if kind in ("bullet", "continuation"):
            content = text.lstrip(" ")
            offset = font.stringWidth(text[:len(text) - len(content)], face.size)
            text = content
        if kind == "bullet":
            hanging = font.stringWidth(text[:2], face.size)
        rule = kind == "heading" and styles is _CLASSIC
        wrapped = _wrap(text, font, face.size, 612 - 2 * margin - offset, hanging)
        for i, (indent, line, last) in enumerate(wrapped):
            gap = 0 if i else face.before
            if not block:
                before = gap
            else:
                height += gap
            height += face.leading
            if height > 792 - 2 * margin:
                raise ValueError
            block.append((face, font, line, offset + indent, gap, rule and last))
            if kind not in ("heading", "role"):
                yield before, height, block
                block = []
                height = 0


def _pdf(rows, margin, styles):
    Canvas, PdfReader, fonts = _pdf_tools()
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=(612, 792), invariant=1, pageCompression=1,
                    initialFontName=fonts[0].fontName)
    top = y = 792 - margin
    for before, height, block in _blocks(rows, styles, fonts, margin):
        if y != top and y - before - height < margin:
            if canvas.getPageNumber() + 1 >= resume._MAX_PAGES:
                raise ValueError
            canvas.showPage()
            y = top
        for face, font, line, indent, gap, rule in block:
            if y != top:
                y -= gap
            if y - face.leading < margin:
                raise ValueError
            canvas.setFont(font.fontName, face.size)
            canvas.setFillColor("#" + face.color)
            canvas.drawString(margin + indent, y - face.size, line)
            y -= face.leading
            if rule:
                canvas.setStrokeColor("#" + _RULE)
                canvas.setLineWidth(0.5)
                canvas.line(margin, y + 1, 612 - margin, y + 1)
    pages = canvas.getPageNumber()
    canvas.save()
    data = buffer.getvalue()
    if len(data) > resume._MAX_FILE:
        raise ValueError
    reader = PdfReader(BytesIO(data))
    if not 0 < len(reader.pages) == pages < resume._MAX_PAGES:
        raise ValueError
    recovered = "\n".join(page.extract_text() for page in reader.pages)
    original = "\n".join(text for _, text in rows)
    if len(recovered) > resume._MAX_TEXT or "".join(recovered.split()) != "".join(original.split()):
        raise ValueError
    return data, pages


def render(document, style, format):
    """Return verified bytes and a content-free receipt. PDF support is optional."""
    try:
        if type(style) is not str or type(format) is not str or format not in ("docx", "pdf"):
            raise ValueError
        margin, styles = _STYLES[style]
        rows = _paragraphs(document)
        if format == "docx":
            data, pages = _docx(rows, margin, styles)
        else:
            with _PDF_LOCK:
                data, pages = _pdf(rows, margin, styles)
    except ImportError:
        raise ImportError("PDF support requires ReportLab and pypdf.") from None
    except Exception:
        raise ValueError("Could not render and verify the resume.") from None
    return data, {"format": format, "verified": True, "pages": pages}
