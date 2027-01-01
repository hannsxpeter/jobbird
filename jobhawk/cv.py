"""Build an editable local resume. Only fixed labels and positions enter the preview."""

from dataclasses import dataclass, field
from hashlib import sha256
import re

from . import ats, fit, resume, suitability


_LIMITS = {"characters": resume._MAX_TEXT, "posting": ats._MAX_POSTING, "lines": 4096,
           "line_length": 4096, "sections": 128, "questions": 6}
_BAD = "Supply a readable resume within the text and line limits."
_EDIT = "Use a version 1 resume with a nonempty header and single-line text fields."
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_BREAK = re.compile(r"[\r\n\v\f\u2028\u2029]")
_LABELS = {"work": "Experience", "projects": "Projects", "education": "Education",
           "skills": "Skills", "certificates": "Certifications", "summary": "Summary",
           "volunteer": "Volunteer", "contact": "Contact", "skip": "Custom"}
_HEADINGS = {name: _LABELS[key] for name, key in resume._HEADERS.items()}
_HEADINGS.update({alias: label for label, aliases in ats._SECTIONS.items() for alias in aliases})
_HEADINGS.update({"career objective": "Summary", "professional profile": "Summary",
                  "career summary": "Summary", "about me": "Summary", "qualifications": "Skills",
                  "relevant projects": "Projects", "professional skills": "Skills",
                  "languages": "Languages", "awards": "Awards", "publications": "Publications",
                  "training": "Education", "coursework": "Education", "references": "References"})
_FIRST = ("experience", "education", "skills", "projects")
_WORK = ("Experience", "Projects")
_ENTRIES = (*_WORK, "Volunteer")
_HASH = re.compile(r"^(#{1,6})\s+")
_CUSTOM = re.compile(r"[^\W\d_][\w &'+()/.-]{0,79}")
_BULLET = re.compile(r"^(\s*[-+*\u2022\u25cf\u25aa\u25e6\u2013\u2014]\s+)(\S.*)")
_DATE = re.compile(r"\b(?:(?:19|20)\d\d|\d{1,2}[/.-]\d{2}|present|current|"
                   r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
                   r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b", re.I)
_ROLE = re.compile(r"\b(?:assistant|analyst|manager|engineer|developer|coordinator|advisor|"
                   r"director|specialist|associate|officer|supervisor|clerk|intern|lead|"
                   r"consultant|designer|architect|technician|administrator|scientist|auditor)"
                   r"(?: (?:I{1,3}|IV|[1-4]))?$", re.I)
_FIELDS = re.compile(r"[,;:|/@()\[\]\u00b7\u2022\u2013\u2014-]|\b(?:at|with|for)\b|\s{2,}", re.I)
_CONTINUATION = re.compile(r"\b(?:for|and|or|with|in|at|on|by|to|from|across|including|of|using|the)\b", re.I)


@dataclass(repr=False)
class _Line:
    number: int
    text: str
    prefix: str = ""
    indented: bool = False
    examples: list = field(default_factory=list)
    shared: bool = False
    movable: bool = False


@dataclass(repr=False)
class _Section:
    heading: _Line
    label: str
    body: list = field(default_factory=list)
    separators: set[int] = field(default_factory=set)

    def editable_lines(self):
        """Keep list boundaries at their original slots even after ranking bullets."""
        for index, row in enumerate(self.body):
            if index in self.separators:
                yield ""
            yield row.text


def _editable(document):
    """Bound the entire tree before joining any fields. Never infer structure here."""
    if (type(document) is not dict or len(document) > 3
            or document.keys() - {"version", "header", "sections"}
            or type(document.get("version")) is not int or document["version"] != 1):
        raise ValueError(_EDIT)
    header, sections = document.get("header"), document.get("sections", [])
    if (type(header) is not list or not header or type(sections) is not list
            or len(sections) > _LIMITS["sections"]):
        raise ValueError(_EDIT)
    rows = []
    size = 0

    def add(values, heading=False):
        nonlocal size
        if type(values) is not list or len(rows) + len(values) > _LIMITS["lines"]:
            raise ValueError(_EDIT)
        for value in values:
            if type(value) is not str or len(value) > _LIMITS["line_length"]:
                raise ValueError(_EDIT)
            size += len(value) + bool(rows)
            if (size > _LIMITS["characters"] or _BREAK.search(value) or _CONTROL.search(value)
                    or ((heading or not rows) and not value.strip())):
                raise ValueError(_EDIT)
            rows.append((heading, value))

    add(header)
    for section in sections:
        if type(section) is not dict or len(section) != 2 or section.keys() != {"heading", "lines"}:
            raise ValueError(_EDIT)
        add([section["heading"]], True)
        add(section["lines"])
    return rows


def lines(document) -> list[str]:
    """Flatten in reading order, omitting editable list separators."""
    return [value for _, value in _editable(document) if value.strip()]


def _has_role(value, *, boundary=False):
    """A possible role stops promotion. Only a clear title can end the preceding list."""
    parts = _FIELDS.split(value, maxsplit=8)
    if len(parts) > 8:
        return not boundary
    for part in parts:
        title = part.strip(" #*_")
        if not boundary:
            title = title.rstrip(".")
        if not title:
            continue
        if boundary and (not title[0].isupper() or _CONTINUATION.match(title) or len(title.split()) > 9):
            continue
        if resume.resolve_title(title) or (_ROLE.search(title) and (not boundary or not _CONTINUATION.search(title))):
            return True
    return False


def _markdown(value, level):
    """Recognize standalone headings and labelled inline sections such as Skills: SQL."""
    if _BULLET.match(value):
        return "", value, level
    hashes = _HASH.match(value)
    depth = len(hashes[1]) if hashes else 0
    if hashes:
        value = value[hashes.end():]
        prefix = value.rstrip("#")
        if prefix and prefix[-1].isspace():
            value = prefix.rstrip()
    bold = False
    for wrapper in ("**", "__", "*", "_"):
        if (value.startswith(wrapper) and value.endswith(wrapper)
                and (inner := value[len(wrapper):-len(wrapper)].strip())):
            value = inner
            bold = len(wrapper) == 2
            break
    name, _, body = value.partition(":")
    label = name.strip(" *_")
    key = " ".join(label.casefold().split())
    if key in _HEADINGS:
        if name.startswith(("**", "__")) and body.startswith(name[:2]):
            body = body[2:]
        return label, body.strip(), depth
    if ((depth or bold) and (not level or depth and depth <= level) and _CUSTOM.fullmatch(value)
            and not _DATE.search(value) and not _has_role(value)):
        return value, "", depth
    return "", value, level


def _local_label(rows, number, header, sections):
    """An inline field inside a job stays local unless it clearly stands alone."""
    if sections:
        label, group = sections[-1].label, sections[-1].body
    else:
        # A nameless excerpt can start with the section heading in the header.
        label, group = _HEADINGS.get(header[0].text.casefold()), header
    if label not in _ENTRIES:
        return False
    if not group or group[-1].number == number - 1 or _entry(group[-1]):
        return True
    # After a blank, check only the next nonempty line. Each gap is read at most once.
    for index in range(number, len(rows)):
        if value := rows[index][1].strip():
            heading, body, _ = _markdown(value, 0)
            return not heading or bool(body)
    return False


def _parse(source):
    if type(source) is str:
        if len(source) > _LIMITS["characters"] or _CONTROL.search(source):
            raise ValueError(_BAD)
        original = source
        values = source.splitlines()
        if len(values) > _LIMITS["lines"] or any(len(v) > _LIMITS["line_length"] for v in values):
            raise ValueError(_BAD)
        rows = [(None, value) for value in values]
    else:
        rows = _editable(source)
        original = "\n".join(value for _, value in rows)
    expanded = len(original.casefold())
    if expanded > _LIMITS["characters"] or not any(c.isalpha() for c in original):
        raise ValueError(_BAD)

    header, sections = [], []
    level = 0
    for number, (heading, raw) in enumerate(rows, 1):
        value = raw.strip().replace("\t", " ")
        if not value:
            continue
        name = value if heading else ""
        if heading is None:
            name, body, depth = _markdown(value, level)
            # A Markdown name may follow a standalone document title.
            title_only = (not sections and len(header) == 1
                          and header[0].text.casefold() in ("cv", "resume", "résumé", "curriculum vitae"))
            if name and (not header or (title_only and name.casefold() not in _HEADINGS)):
                name, body, depth = "", _HASH.sub("", value) if body else name, 0
            elif name and body and _local_label(rows, number, header, sections):
                name, body, depth = "", f"{name}: {body}", level
            level = depth
            value = body
        elif heading:
            value = ""
        if name:
            if len(sections) >= _LIMITS["sections"]:
                raise ValueError(_BAD)
            label = _HEADINGS.get(" ".join(name.casefold().split()), "Custom")
            sections.append(_Section(_Line(number, name), label))
        if value:
            group = sections[-1].body if sections else header
            bullet = _BULLET.match(raw)
            # Keep the distinction between an indented wrap and a separate job on reopen.
            if bullet or (raw[0].isspace() and group and group[-1].prefix):
                indent = raw[:len(raw) - len(raw.lstrip())]
                value = indent.replace("\t", "    ") + value
                expanded += 3 * indent.count("\t")
                if len(value) > _LIMITS["line_length"] or expanded > _LIMITS["characters"]:
                    raise ValueError(_BAD)
            row = _Line(number, value, bullet[1] if bullet else "", raw[0].isspace())
            if sections and bullet and group and group[-1].prefix and number > group[-1].number + 1:
                sections[-1].separators.add(len(group))
            group.append(row)
    count = len(header) + sum(1 + len(s.body) + len(s.separators) for s in sections)
    if not header or count > _LIMITS["lines"]:
        raise ValueError(_BAD)
    return original, header, sections


_ACTIONS = set(fit._ACTIONS) | set(
    "used ran saved cut processed handled updated recorded presented scheduled conducted launched "
    "increased generated performed worked completed collaborated supervised facilitated "
    "map mapped compare compared check checked verified validated reconciled matched balanced "
    "inspected sampled flagged identified corrected calculated measured documented reported "
    "collected compiled filed forecasted budgeted billed invoiced approved recovered confirmed traced "
    "served greeted answered assisted responded addressed advised escalated logged routed "
    "contacted onboarded guided explained demonstrated recommended negotiated retained booked "
    "sorted cleaned dispatched shipped packed picked received fulfilled stocked loaded transported "
    "ordered counted purchased sourced assembled manufactured supplied streamlined standardized "
    "triaged administered diagnosed treated screened referred admitted discharged cared counseled "
    "counselled charted prescribed vaccinated examined educated coached tutored instructed "
    "configured migrated integrated programmed extracted transformed queried modeled "
    "modelled visualized visualised published edited drafted researched translated".split())
_CAUTION = re.compile(
    r"\b(?:courses?|coursework|tutorials?|bootcamp|class(?:es)?|classroom|studied|learned|"
    r"student exercise|workshops?|training|train(?:ed)? (?:in|on|for|as|to|with|myself)|"
    r"watched|observed|shadowed|exposure|introductory|practice|hypothetical|example only|"
    r"disclaimer|unverified|planned|intended|intend|hoping|looking to|trying to|"
    r"could|might|dream|instead of|except|excluding|untrained|unrelated)\b")
_ORDERED = re.compile(r"\b(?:first|then|next|later|finally|formerly|previously|currently|"
                      r"before(?! month[- ]end[.!]?$)|after|subsequently|since|phase|step|following)\b")
_OUTCOME = re.compile(r"\b(?:cut|saved|reduced|improved|increased|prevented|resulted|enabled|"
                      r"eliminated|grew|decreased|shortened|avoided|helping)\b")
_QUESTIONS = {
    "proof": "Can you point to a task where you used this skill? Leave it out if you cannot support it.",
    "action": "What did you personally do, and what did you produce or change?",
    "scope": "Who relied on this work, and what part of it did you own?",
    "outcome": "What changed as a result? Which record or feedback could confirm it?",
}


def _question(kind, number=None, term=None):
    return {"kind": kind, "source_line": number, "term": term, "question": _QUESTIONS[kind]}


def _analyze(original, header, sections, job):
    """Index literal mentions separately from action clauses and transferable duties."""
    terms = {name: {"term": name, "mentions": [], "examples": []}
             for name in resume.resume_skills(" ".join(job.split()))} if job else {}
    evidence = suitability._evidence(original)[0] if terms else {}
    posting = resume._clean(job) if job else ""
    waived = {name for clause in suitability._clauses(posting) if suitability._WAIVED.search(clause)
              for name in resume.skill_terms(clause)}
    duties = fit._duties(posting)
    prompts = {kind: [] for kind in _QUESTIONS}

    def analyze(row, work=False):
        clean = resume._clean(row.text).strip().replace("\u2019", "'")
        mentions = [name for name in resume.skill_terms(clean) if name in terms] if terms else []
        for name in mentions:
            terms[name]["mentions"].append(row.number)
        if not work:
            return
        body = _BULLET.sub(r"\2", clean).strip()
        action = body.removeprefix("i ").partition(" ")[0] in _ACTIONS
        doubtful = suitability._UNSUPPORTED.search(body) or _CAUTION.search(body)
        # Even a bullet marker can introduce a role, date range or nested list.
        role = _has_role(_BULLET.sub(r"\2", row.text))
        row.movable = bool((action or body.startswith("responsible for "))
                           and not role and not _DATE.search(body) and not _ORDERED.search(body)
                           and not body.endswith((":", ",", "-", "/")) and "|" not in body)
        if action and not doubtful and not role:
            clause = next(suitability._clauses(suitability._AT_ORG.sub(" ", body)), "")
            clause = suitability._AMBIGUOUS.sub(" ", clause)
            supported = set(resume.skill_terms(clause)) if mentions else set()
            row.examples = [name for name in mentions if name in supported and ("skill", name) in evidence]
            for name in row.examples:
                terms[name]["examples"].append(row.number)
            row.examples = [name for name in row.examples if name not in waived]
            row.shared = bool(duties and (not mentions or row.examples) and duties & fit._duties(clause))
        if row.prefix and not doubtful:
            if not action or body.startswith(("helped with ", "worked on ", "assisted with ")):
                prompts["action"].append(_question("action", row.number))
            elif len(body.split()) <= 3:
                prompts["scope"].append(_question("scope", row.number))
            elif not _OUTCOME.search(body):
                prompts["outcome"].append(_question("outcome", row.number))

    for row in header:
        analyze(row)
    for section in sections:
        analyze(section.heading)
        for row in section.body:
            analyze(row, section.label in _ENTRIES)
    for item in terms.values():
        if not item["examples"] and item["term"] not in waived:
            prompts["proof"].append(_question("proof", next(iter(item["mentions"]), None), item["term"]))
    # Reserve room for concrete line edits even on a posting with many unseen terms.
    questions = [group[0] for group in prompts.values() if group]
    questions.extend(question for group in prompts.values() for question in group[1:])
    return list(terms.values()), questions[:_LIMITS["questions"]]


def _entry(row):
    """A date or punctuation alone cannot end an accomplishment."""
    return (not row.prefix and not row.indented and (row.text[0].isupper() or row.text[0].isdigit())
            and not _CONTINUATION.match(row.text) and _has_role(row.text, boundary=True))


# Local list recognition only. These extra database names do not enter matching or reports.
_LIST_SKILLS = frozenset(resume._SKILL) | {"mysql", "postgresql", "sqlite"}


def _skill_list(rows):
    """Require a known category or skills followed by bullets made entirely of skills."""
    for index, row in enumerate(rows):
        value = _BULLET.sub(r"\2", row.text).casefold()
        if index == 0 and value in ("databases", "frameworks", "languages", "platforms", "tools"):
            continue
        if index and not row.prefix:
            return False
        if any(item.strip() not in _LIST_SKILLS for item in value.split(",")):
            return False
    return True


def _split_entry(left, right):
    """Older drafts can split an inline job field into a heading, value and bullets."""
    if (left.label not in _ENTRIES or not left.body or len(right.body) < 2
            or _entry(right.body[0])):
        return False
    bare_role = _entry(left.body[-1])
    if not bare_role and right.body[0].prefix:
        return False
    if not any(row.prefix for row in right.body[1:]):
        return False
    if bare_role or right.heading.text.casefold() in ("tools", "technologies", "training"):
        return True
    return right.label == "Skills" and not _skill_list(right.body)


def _prioritize(body, tailor, offset):
    """Visit each contiguous list once. A wrap or mixed markers freeze the entire list."""
    moves = []
    ambiguous = False
    start = 0
    while start < len(body):
        row = body[start]
        if not row.prefix:
            start += 1
            continue
        end = start + 1
        while (end < len(body) and body[end].prefix
               and body[end].number == body[end - 1].number + 1):
            end += 1
        group = body[start:end]
        last = group[-1]
        wrapped = ((end < len(body) and body[end].number == last.number + 1
                    and (not _entry(body[end]) or _CONTINUATION.fullmatch(last.text.split()[-1])))
                   or (start and body[start - 1].number == row.number - 1
                       and not _entry(body[start - 1]) and not body[start - 1].text[0].isupper()))
        if wrapped or any(not item.movable or item.prefix != row.prefix for item in group):
            ambiguous = True
        elif tailor:
            # Stable partition keeps equally relevant examples in their original order.
            ranked = sorted(group, key=lambda item: not (item.examples or item.shared))
            for index, item in enumerate(ranked):
                if item.number > group[index].number:
                    moves.append({"source_line": item.number, "to_line": offset + start + index + 1,
                                  "terms": item.examples, "shared_duty": item.shared})
            body[start:end] = ranked
        start = end
    return moves, ambiguous


_CONTACT = re.compile(r"[@/\\]|www\.|\b(?:address|phone|email|mobile|linkedin|website|contact)\b", re.I)


def _version(sections):
    """Compare body edits only. Omit preamble, private sections and contact-like lines."""
    body = []
    for section in sections:
        if section.label in ("Contact", "Custom", "References"):
            continue
        for text in [section.heading.text, *section.editable_lines()]:
            if not _CONTACT.search(text) and not ats._PHONE.search(text):
                body.append(text)
    return sha256("\n".join(body).encode()).hexdigest() if body else None


_GUIDANCE = {
    "structure": "Review section boundaries and the header against the original before using this draft.",
    "duplicate": "Review repeated sections. Only the first matching section can move.",
    "absent": "The requested section was absent. Check its heading before changing the order.",
    "format": "Review ambiguous formatting. Check wrapped lines, bullets, roles and dates in order.",
    "layout": "Review extraction and file layout against the original document.",
    "proof": "Check each example yourself. Omit unsupported claims and figures.",
}


def build(source, job_text="", *, tailor=False, first=None, style="classic", attachment=None):
    """Return the private document separately from a one-based, source-referenced preview."""
    if (type(style) is not str or style not in ("classic", "compact") or type(tailor) is not bool
            or (first is not None and (type(first) is not str or first not in _FIRST))):
        raise ValueError("Choose a supported resume style, section order and tailoring option.")
    if (type(job_text) is not str or len(job_text) > _LIMITS["posting"] or _CONTROL.search(job_text)
            or ((tailor or job_text) and not job_text.strip())):
        raise ValueError("Supply readable posting text up to 100000 characters for tailoring.")
    if attachment is not None and type(attachment) is not dict:
        raise ValueError("Supply an original resume attachment for layout checks.")

    original, header, sections = _parse(source)
    terms, questions = _analyze(original, header, sections, job_text)
    labels = [s.label for s in sections]
    review = set()
    if not sections or "Custom" in labels or any(not s.body for s in sections):
        review.add("structure")
    known = [label for label in labels if label != "Custom"]
    if len(known) != len(set(known)):
        review.add("duplicate")
    selected = None
    if first:
        target = first.capitalize()
        if target not in labels:
            review.add("absent")
        else:
            index = labels.index(target)
            position = next(i for i, label in enumerate(labels) if label not in ("Contact", "Summary"))
            if index > position:
                if (_split_entry(sections[index - 1], sections[index])
                        or index + 1 < len(sections) and _split_entry(sections[index], sections[index + 1])):
                    review.add("format")
                else:
                    selected = sections.pop(index)
                    sections.insert(position, selected)

    document = {"version": 1, "header": [row.text for row in header], "sections": []}
    positions = [row.number for row in header]
    moves, section_move = [], None
    for section in sections:
        heading, body = section.heading, section.body
        positions.append(heading.number)
        if section is selected:
            section_move = {"section": section.label, "source_line": heading.number, "to_line": len(positions)}
        if section.label in _WORK:
            changes, ambiguous = _prioritize(body, tailor, len(positions))
            moves.extend(changes)
            if ambiguous or not any(row.prefix for row in body):
                review.add("format")
        positions.extend(row.number for row in body)
        document["sections"].append({"heading": heading.text, "lines": list(section.editable_lines())})

    source_ats = ats.assess(original, job_text, attachment=attachment)
    proposed = ats.assess("\n".join(lines(document)), job_text)
    if source_ats["status"] == "blocked" or attachment and source_ats["fixes"]:
        review.add("layout")
    return document, {
        "mode": "resume", "errors": [], "style": style, "tailor": tailor,
        "ats": proposed, "source_ats": source_ats, "content_version": _version(sections),
        "section_order": [section.label for section in sections], "source_lines": positions,
        "section_move": section_move, "moves": moves, "terms": terms, "questions": questions,
        "review_required": True, "review": [v for k, v in _GUIDANCE.items() if k in review or k == "proof"],
        "limits": dict(_LIMITS),
    }


def describe(report) -> list[str]:
    """Render bounded guidance from known labels and numbers, never supplied free text."""
    def number(value):
        return str(value) if type(value) is int and 1 <= value <= _LIMITS["lines"] else "?"

    def term(value):
        return resume._SKILL.get(value.casefold(), "") if type(value) is str and len(value) <= 80 else ""

    def status(check):
        value = check.get("status")
        return value if value in ("blocked", "review", "ready") else "unknown"

    result = ["Resume review | Check reading order and evidence before use.",
              f"ATS text checks | Original {status(report['source_ats'])} | Draft {status(report['ats'])}"]
    labels = [name for name in report["section_order"][:_LIMITS["sections"]] if name in _HEADINGS.values()]
    if labels:
        result.append("Section order | " + " > ".join(labels))
    if change := report["section_move"]:
        result.append(f"Requested section | Source line {number(change['source_line'])} "
                      f"to draft line {number(change['to_line'])}")
    for move in report["moves"][:10]:
        why = [term(value) for value in move["terms"][:6] if term(value)]
        if move["shared_duty"]:
            why.append("shared duty")
        result.append(f"Bullet | Source line {number(move['source_line'])} "
                      f"to draft line {number(move['to_line'])} | " + ", ".join(why))
    if report["tailor"] and not report["moves"]:
        result.append("Kept bullet order. No safe promotion found.")
    for item in report["terms"][:10]:
        if label := term(item["term"]):
            mentions = ", ".join(map(number, item["mentions"][:6])) or "none"
            examples = ", ".join(map(number, item["examples"][:6])) or "none"
            result.append(f"{label} | Mentions on source lines {mentions} | Possible examples {examples}")
    for item in report["questions"][:_LIMITS["questions"]]:
        if question := _QUESTIONS.get(item["kind"]):
            topic = term(item["term"]) or "Source line " + number(item["source_line"])
            result.append(topic + " | " + question)
    result.extend(message for message in _GUIDANCE.values() if message in report["review"])
    return result
