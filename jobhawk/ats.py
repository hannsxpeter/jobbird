"""Local checks on recoverable resume text and layout. No screening predictions."""

from io import BytesIO
import re
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from . import resume


_MAX_POSTING = 100_000
_MAX_TERMS = 10
_SECTIONS = {
    "Experience": {"experience", "work experience", "professional experience", "relevant experience",
                   "work history", "employment history", "employment", "professional history"},
    "Skills": {"skills", "technical skills", "key skills", "core skills", "core competencies",
               "skills and tools", "skills & tools", "technologies"},
    "Education": {"education", "education and training", "education & training", "academic background",
                  "education and certifications", "education & certifications"},
}
_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w.-]{1,190}\.[a-zA-Z]{2,63}\b")
_PHONE = re.compile(r"(?<!\w)\+?\(?\d[\d() .-]{5,32}\d(?!\w)")
_UNREADABLE = "Export selectable text or use OCR for a scan. Check the extracted words before continuing."


def _blocked(fix):
    return {"status": "blocked", "checks": ["Could not verify readable resume text."],
            "fixes": [fix], "matched": [], "missing": []}


def _layout(data, text, fixes):
    """Inspect the verified main part and a bounded set of Word headers and footers."""
    with ZipFile(BytesIO(data)) as archive:
        def parse(info):
            with archive.open(info) as stream:
                xml = stream.read(info.file_size + 1)
            if len(xml) != info.file_size:
                raise ValueError
            parser = ElementTree.XMLParser(target=resume._WordDocument())
            return ElementTree.fromstring(xml, parser=parser)

        root = parse(archive.getinfo("word/document.xml"))
        w = root.tag.removesuffix("document")
        tags = {node.tag for node in root.iter()}
        if w + "tbl" in tags:
            fixes.append("Move table contents into normal paragraphs in reading order.")
        if w + "txbxContent" in tags or "{urn:schemas-microsoft-com:vml}textbox" in tags:
            fixes.append("Move text box content into the main document body.")
        if any(node.get(w + "num", "1") != "1" or len(node.findall(w + "col")) > 1
               for node in root.iter(w + "cols")):
            fixes.append("Use one column so lines from different sections stay in order.")

        margins = [info for info in archive.infolist()
                   if re.fullmatch(r"word/(?:header|footer)[0-9]*\.xml", info.filename)]
        if not margins:
            return
        if (len(margins) > 12 or sum(info.file_size for info in margins) > resume._MAX_XML
                or any(info.flag_bits & 1 or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                       for info in margins)):
            fixes.append("Check headers and footers manually. Keep essential details in the document body.")
            return
        words = set(re.findall(r"\w+", text.casefold())) | {"page", "of"}
        for info in margins:
            margin = parse(info)
            # Ignore short page numbers but keep phone numbers and dates.
            if any(word not in words and not (word.isdecimal() and len(word) <= 2)
                   for node in margin.iter(w + "t")
                   for word in re.findall(r"\w+", (node.text or "").casefold())):
                fixes.append("Repeat any essential header or footer details in the main document body.")
                break


def _attachment(file, text, checks, fixes):
    if file is None:
        checks.append("Original formatting is unknown from text alone.")
        return text
    data, name = file.get("buffer"), file.get("name")
    if not isinstance(data, bytes) or not 0 < len(data) <= resume._MAX_FILE:
        raise ValueError
    if not isinstance(name, str) or len(name) > 1024 or "." not in name:
        raise ValueError
    suffix = name.rpartition(".")[2].lower()
    if suffix == "pdf" and re.match(rb"%PDF-[0-9]\.[0-9]", data):
        checks.append("PDF formatting and reading order are unknown. Check a plain text copy against each page.")
        return text
    if suffix == "docx" and data.startswith(b"PK\x03\x04"):
        extracted = resume._docx(data)
        if len(extracted) > resume._MAX_TEXT:
            raise ValueError
        _layout(data, extracted, fixes)
        checks.append("Checked the DOCX body for common layout risks.")
    elif suffix in ("txt", "md"):
        extracted = data.decode("utf-8-sig")
        if len(extracted) > resume._MAX_TEXT:
            raise ValueError
        fixes.append("Check the requested file format before using a plain text or Markdown resume.")
    else:
        raise ValueError
    extracted = extracted.strip()
    if extracted != text.strip():
        fixes.append("The supplied text differs from the file. Check that you selected the intended version.")
    return extracted


def _structure(text, checks, fixes):
    seen = set()
    header = []
    for line in text.splitlines():
        label = line.partition(":")[0].strip(" \t#*_").casefold()
        section = next((name for name, aliases in _SECTIONS.items() if label in aliases), None)
        if section:
            seen.add(section)
        elif not seen and len(header) < 6 and line.strip():
            header.append(line.strip(" \t#*_")[:1000])
    first = header[0].split("|", 1)[0].strip() if header else ""
    top = "\n".join(header)[:1000]
    contacts = []
    if not (2 <= len(first.split()) <= 5 and first.casefold() not in resume._TITLE
            and all(c.isalpha() or c in " .'-" for c in first)):
        contacts.append("name")
    if not _EMAIL.search(top):
        contacts.append("email address")
    if contacts:
        fixes.append("Put your " + " and ".join(contacts) + " at the top of the main body in plain text.")
    if not any(10 <= sum(c.isdecimal() for c in m[0]) <= 15 for m in _PHONE.finditer(top)):
        fixes.append("If you share a phone number, put it in plain text near the top.")
    elif not contacts:
        checks.append("Name, email and phone patterns appear near the top.")
    missing = [name for name in _SECTIONS if name not in seen]
    if missing:
        fixes.append("Use clear headings for relevant sections such as " + ", ".join(missing) + ".")
    else:
        checks.append("Experience, Skills and Education headings are visible.")


def assess(text: str, description: str = "", *, attachment=None) -> dict:
    """Check extracted text locally. Return fixed guidance and known posting terms only."""
    if not isinstance(text, str) or len(text) > resume._MAX_TEXT:
        return _blocked("Supply a shorter resume with readable text.")
    if not text.strip():
        return _blocked(_UNREADABLE)
    checks, fixes = [], []
    try:
        text = _attachment(attachment, text, checks, fixes)
    except Exception:
        # Archive, XML and decoding diagnostics may contain private data.
        return _blocked("Re-export a small readable DOCX, text PDF or UTF-8 .txt or .md file.")
    if len(text) > resume._MAX_TEXT or re.search(r"[\x00-\x08\x0e-\x1f\x7f]", text):
        return _blocked(_UNREADABLE)
    letters = sum(c.isalpha() for c in text)
    damaged = text.count("\ufffd")
    if not letters or damaged >= letters:
        return _blocked(_UNREADABLE)
    checks.append("Readable text was recovered.")
    if damaged:
        fixes.append("Check broken characters against the original and re-export with embedded fonts.")
    if letters < 30:
        fixes.append("Very little text came through. Check for missing pages or images that need OCR.")
    elif re.search(r"\b(?:[^\W\d_]\s+){6}[^\W\d_]\b", text):
        fixes.append("Letters appear separated. Remove extra spacing and check words in a plain text copy.")
    _structure(text, checks, fixes)

    matched, missing = [], []
    if description:
        if len(description) > _MAX_POSTING:
            prefix = description[:_MAX_POSTING]
            if not description[_MAX_POSTING].isspace() and not prefix[-1].isspace():
                prefix = prefix.removesuffix(prefix.rsplit(None, 1)[-1])
            description = prefix
            fixes.append("Only part of the posting was checked. Compare the remaining terms manually.")
        if description.strip():
            known = set(resume.resume_skills(text))
            for term in resume.resume_skills(" ".join(description.split())):
                (matched if term in known else missing).append(term)
            if matched or missing:
                checks.append("Compared recognizable posting terms with the extracted text.")
            else:
                checks.append("No known skill terms found in the posting. Check the wording manually.")
            if missing:
                fixes.append("Use a missing term only if it accurately describes an example you can support.")
    return {"status": "review" if fixes else "ready", "checks": checks, "fixes": fixes,
            "matched": matched[:_MAX_TERMS], "missing": missing[:_MAX_TERMS]}
