"""Make a new, single-column Word draft from applicant-approved text only."""
from io import BytesIO
import os
import re
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

from . import resume

_TYPES = """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml"
 ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
_RELS = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
 Target="word/document.xml"/></Relationships>"""
_SECTION = re.compile("(?i)(?:professional |work |relevant )?(?:experience|skills|summary|education|"
                      "projects|certifications|training|volunteering|additional experience):?")


def _paragraph(line, index):
    header = not index or _SECTION.fullmatch(line)
    size, before = (36, 0) if not index else (24, 200) if header else (22, 0)
    weight = '<w:b/><w:color w:val="16456A"/>' if header else ""
    together = "<w:keepNext/>" if header else ""
    return (f'<w:p><w:pPr>{together}<w:spacing w:before="{before}" w:after="80"/></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>{weight}'
            f'<w:sz w:val="{size}"/></w:rPr><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>')


def write(path, text, details):
    """The draft has no external references, fields or copied source formatting."""
    if path.suffix.lower() != ".docx" or path.exists() or path.is_symlink():
        raise ValueError
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    answers = []
    for item in details:
        answer = item["answer"]
        if answer not in answers and input(f"Include {ascii(answer)}? Type yes to include. ") == "yes":
            answers.append(answer)
    if not answers:
        raise ValueError
    lines += ["Additional experience", *answers]
    paragraphs = "".join(_paragraph(line, i) for i, line in enumerate(lines))
    document = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:body>{paragraphs}<w:sectPr><w:pgMar w:top="900" w:right="1080" w:bottom="900" '
                'w:left="1080" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr></w:body></w:document>')
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("word/document.xml", document)
    data = buffer.getvalue()
    if resume._docx(data).strip().splitlines() != lines or len("\n".join(lines)) > resume._MAX_TEXT:
        raise ValueError
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600),
                   "wb") as stream:
        stream.write(data)
    print("Review this new document, including contact details and dates. Run setup to approve a new version.")
