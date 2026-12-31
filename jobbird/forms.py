"""Inventory visible questions from public metadata or supplied labels only."""

from html import unescape
import re

from .boards import _text


_INVALID = "Invalid form metadata."
_MAX_SUPPLIED = 100
_MAX_QUESTIONS = 200
_MAX_CONTROLS = 20
_MAX_LABEL = 1000
_TYPES = frozenset("text textarea file select radio checkbox email tel url number date".split())
_GREENHOUSE_TYPES = {
    **{t: t for t in _TYPES},
    **{"input_" + t: t for t in _TYPES},
    "multi_value_single_select": "select",
    "multi_value_multi_select": "select",
}
_NAMES = {
    "resume": "resume", "resume_text": "resume",
    "cover_letter": "cover_letter", "cover_letter_text": "cover_letter",
    "first_name": "contact", "last_name": "contact", "preferred_name": "contact",
    "email": "contact", "phone": "contact", "location": "contact",
}
_LETTER = r"(?:cover[ -]?letters?|letter of (?:interest|motivation))"
_ANNOTATION = r"(?:required|mandatory|optional|\.?(?:pdf|docx?|rtf|txt|odt)(?: only)?)"
_LETTER_FIELD = re.compile(
    r"(?:(?:please )?(?:upload|attach|provide|submit|paste|include) )?"
    rf"(?:your |a )?(?:brief |short )?{_LETTER}(?: here)?"
    rf"(?: ?\({_ANNOTATION}(?:(?:, ?| ?/ ?| or ){_ANNOTATION}){{0,4}}\)){{0,2}}")
_GENERIC_FIELD = re.compile(r"(?:additional |supporting )?(?:file|document|attachment|text)")


def _rows(value, limit=_MAX_QUESTIONS):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(_INVALID)
    for row in value:
        if not isinstance(row, dict):
            raise ValueError(_INVALID)
        yield row


def _flag(value):
    if value is not None and not isinstance(value, bool):
        raise ValueError(_INVALID)
    return value


def _label(value, *, public=False):
    if not isinstance(value, str) or len(value) > _MAX_LABEL:
        raise ValueError(_INVALID)
    label = _text(unescape(value) if public else value)
    if not label or re.search(r"<[!/?a-zA-Z]", unescape(label)):
        raise ValueError(_INVALID)
    return label


def _kind(label, types):
    text = label.casefold()
    if re.search(r"\b(consent|agree|acknowledge|privacy|terms and conditions|certify)\b", text):
        return "consent"
    if re.search(r"\b(gender|sex|race|racial|ethnic\w*|veterans?|disabilit\w*|demographic\w*|"
                 r"sexual orientation|pronouns|eeoc?|self[- ]identification)\b", text):
        return "demographic"
    if re.search(r"\b(visas?|sponsor\w*|work permit|work authori[sz]ation|right to work|"
                 r"(?:authori[sz](?:ed|ation)|eligible|eligibility|permission) to work)\b", text):
        return "work_authorization"
    if re.search(r"\b(salary|compensation|pay|hourly rate|remuneration)\b", text):
        return "compensation"
    if re.search(rf"\b{_LETTER}\b", text):
        return "cover_letter"
    if re.search(r"\b(r[ée]sum[ée](?! work)|cv|curriculum vitae)\b", text):
        return "resume"
    if re.search(r"\b(portfolio|website|github|linkedin|(?:work|writing|code) samples?)\b", text):
        return "portfolio"
    if re.search(r"\b(relocat\w*|essay|skills|experience|availab\w*|start date|referral|"
                 r"tell us|describe|explain|employer)\b", text):
        return "screening"
    if ("email" in types or "tel" in types or
            re.search(r"\b(name|e-?mail|phone|telephone|mobile|address|city|location|"
                      r"postal code|zip code|country|state|province)\b", text)):
        return "contact"
    if "file" in types or re.search(r"\b(documents?|transcripts?|certificates?)\b", text):
        return "document"
    if "?" in text or "textarea" in types:
        return "screening"
    return "other"


def _letter_kind(label, types):
    # A question about a letter or a choice of uploads is not a letter field.
    if all(control in ("file", "textarea") for control in types):
        text = label.casefold().strip(" *:.")
        if _LETTER_FIELD.fullmatch(text):
            return "cover_letter"
        # A named Greenhouse control can supply the kind behind a generic label.
        if types and _GENERIC_FIELD.fullmatch(text):
            return "cover_letter"
    return "document" if "file" in types else "screening"


def _item(label, required, types, kind=None):
    kind = kind or _kind(label, types)
    if kind == "cover_letter":
        kind = _letter_kind(label, types)
    return {"label": label, "kind": kind,
            "required": _flag(required), "types": types}


_LABEL_KEYS = {"label", "type", "required"}
_PROGRESS = ("section", "page", "repeat", "answered", "changed")
_HISTORY = ("employment", "education")


def _progress(field):
    if "section" in field and field["section"] not in _HISTORY:
        raise ValueError(_INVALID)
    for key in ("page", "repeat"):
        if key in field and (type(field[key]) is not int or not 1 <= field[key] <= _MAX_SUPPLIED):
            raise ValueError(_INVALID)
    for key in ("answered", "changed"):
        if key in field and type(field[key]) is not bool:
            raise ValueError(_INVALID)


def _control(value):
    if not isinstance(value, str) or len(value) > 8 or value not in _TYPES:
        raise ValueError(_INVALID)
    return value


def from_labels(fields: list[dict], *, for_review=False) -> list[dict]:
    """Only offline inspection accepts progress hints. Never accept answer contents."""
    allowed = _LABEL_KEYS.union(_PROGRESS) if for_review else _LABEL_KEYS
    result = []
    for field in _rows(fields, _MAX_SUPPLIED):
        if len(field) > len(allowed) or field.keys() - allowed:
            raise ValueError(_INVALID)
        types = [_control(field["type"])] if "type" in field else []
        question = _item(_label(field.get("label")), field.get("required"), types)
        if for_review:
            _progress(field)
            question.update({k: field[k] for k in _PROGRESS if k in field})
        result.append(question)
    return result


# Guide names are deliberately separate from the kinds used for effort and consent.
# Match whole labels. A mention of a school or employer in a question is ambiguous.
_ALIASES = {
    "employment": {
        "employer": ("employer name", "company", "company name", "name of employer", "organization",
                     "organization name", "organisation", "organisation name", "current employer",
                     "previous employer", "name of your current employer", "company or organization",
                     "company organization", "employer company", "company employer"),
        "job_title": ("position held", "position title", "job position", "role", "position", "role title"),
        "duties": ("job duties", "job description", "role description", "responsibilities",
                   "key responsibilities", "duties and responsibilities"),
        "current_job": ("i currently work here", "currently employed here", "i currently work there",
                        "i currently work in this role", "still employed"),
        "start_date": ("employment start date", "date hired", "hire date", "job start date"),
        "end_date": ("employment end date", "last day worked", "job end date"),
        "employment_dates": ("dates of employment", "employment period", "employment dates"),
    },
    "education": {
        "institution": ("school", "college", "university", "school name", "school or university",
                        "institution name", "name of institution", "college or university",
                        "school university", "university name", "educational institution"),
        "degree": ("degree type", "degree awarded", "degree earned", "degree diploma", "qualification", "diploma"),
        "major": ("field of study", "area of study", "discipline", "program", "programme", "course of study"),
        "graduation_date": ("graduation year", "year of graduation", "expected graduation date",
                            "expected graduation year", "date of graduation", "degree date"),
        "attendance_dates": ("dates attended", "dates of attendance", "attendance period"),
        "gpa": ("grade point average", "overall gpa", "overall result gpa"),
    },
    "contact": {
        "name": ("first name", "last name", "given name", "family name", "surname", "full name",
                 "legal name", "preferred name"),
        "email": ("e mail", "email address", "e mail address"),
        "phone": ("phone number", "telephone", "mobile", "mobile number", "mobile phone", "cell phone"),
        "address": ("street address", "city", "country", "province", "state", "postal code", "zip code"),
    },
    "documents": {
        "resume": ("résumé", "cv", "resume cv", "résumé cv", "curriculum vitae", "upload resume",
                   "upload your resume", "attach resume"),
        "portfolio": ("portfolio url", "website", "personal website", "github", "linkedin", "linkedin url"),
        "document": ("transcript", "supporting documents", "writing sample"),
    },
}
_LOOKUP = {alias: (section, name) for section, names in _ALIASES.items()
           for name, aliases in names.items() for alias in (name.replace("_", " "), *aliases)}
_CONTEXT = {
    "start date": "start_date", "from": "start_date", "start": "start_date", "start year": "start_date",
    "start month": "start_date", "from year": "start_date", "from month": "start_date",
    "end date": "end_date", "to": "end_date", "end": "end_date", "end year": "end_date",
    "end month": "end_date", "to year": "end_date", "to month": "end_date",
    "to actual or expected": "end_date",
    "location": "location", "city": "location", "country": "location",
}
_PREFIX = re.compile(r"(employment|employment history|work experience|work history|education|"
                     r"education history|job) (100|[1-9][0-9]?) (.+)")
_PERSONAL = ("consent", "demographic", "compensation", "work_authorization")
_SENSITIVE = re.compile(r"\b(password|sign in|login|date of birth|birth date|dob|ssn|social security|"
                        r"national id|passport|citizenship|background check|references?|supervisor|"
                        r"reason for leaving|signature|medical|accommodations?|criminal)\b")
_UNKNOWN = ("review", "unknown", None)


def _guide_name(question, context):
    text = re.sub(r"[\s_#:/.*\[\]()-]+", " ", question["label"].casefold()).strip()
    text = text.removesuffix(" mm yyyy")
    kind = question["kind"]
    if kind in _PERSONAL:
        return "personal_decisions", kind, None
    if _SENSITIVE.search(text):
        return "personal_decisions", "sensitive", None
    if re.search(r"\b(certifications?|licen[cs]es?|attestation)\b", text):
        return "personal_decisions", "certification", None

    section, repeat = question.get("section"), question.get("repeat")
    if match := _PREFIX.fullmatch(text):
        prefix = "education" if match[1].startswith("education") else "employment"
        if section and section != prefix:
            return _UNKNOWN
        section, number, text = prefix, int(match[2]), match[3]
    elif match := re.fullmatch(r"(.+) (100|[1-9][0-9]?)", text):
        text, number = match[1], int(match[2])
    else:
        number = None
    if number and repeat and number != repeat:
        return _UNKNOWN
    repeat = repeat or number
    hint = section or context
    if hint and text in _CONTEXT:
        group, name = hint, _CONTEXT[text]
    elif hint == "employment" and text in ("title", "description"):
        group, name = hint, "job_title" if text == "title" else "duties"
    elif kind == "cover_letter":
        group, name = "documents", "cover_letter"
    elif text in _LOOKUP and text not in ("start date", "end date"):
        group, name = _LOOKUP[text]
    elif kind == "screening" and text.startswith(("describe ", "tell us ", "explain ", "why ")):
        group, name = "screening", "screening"
    else:
        return _UNKNOWN
    if (section and section != group) or (repeat and group not in _HISTORY):
        return _UNKNOWN
    control = question["types"][0] if question["types"] else None
    if (control == "file" and group != "documents" or control == "email" and name != "email"
            or control == "tel" and name != "phone" or control == "url" and name != "portfolio"
            or control == "checkbox" and name != "current_job"
            or control == "date" and "date" not in name):
        return _UNKNOWN
    return group, name, repeat


def guide_fields(questions):
    """Walk at most 100 supplied questions once. Never carry date context across pages."""
    page = context = None
    entries, seen = {}, set()
    for index, question in enumerate(_rows(questions, _MAX_SUPPLIED), 1):
        # The renderer can also receive a modified report. Bound it before matching.
        label, types = question.get("label"), question.get("types")
        if (not isinstance(label, str) or not 1 <= len(label) <= _MAX_LABEL
                or not isinstance(types, list) or len(types) > 1
                or not isinstance(question.get("kind"), str) or "required" not in question):
            raise ValueError(_INVALID)
        if types:
            _control(types[0])
        _flag(question["required"])
        _progress(question)
        if page != question.get("page"):
            page, context = question.get("page"), None
        group, name, repeat = _guide_name(question, context)
        if group in _HISTORY:
            key = page, group
            if repeat is None:
                repeat = entries.get(key, 1)
                if name in ("employer", "job_title", "institution", "degree") and (key, repeat, name) in seen:
                    repeat += 1
            if repeat > _MAX_SUPPLIED:
                group, name, repeat = _UNKNOWN
            else:
                entries[key] = repeat
                seen.add((key, repeat, name))
        context = group if group in _HISTORY else None
        yield index, page, group, repeat, name, question


def _hidden(row):
    return _flag(row.get("hidden")) or row.get("type") in ("hidden", "input_hidden")


def _question(row, kind):
    if _hidden(row):
        return None
    # Demographic questions can carry a type directly instead of a fields array.
    controls = row.get("fields", [row])
    if not controls:
        raise ValueError(_INVALID)
    types = []
    for field in _rows(controls, _MAX_CONTROLS):
        if _hidden(field):
            continue
        control = field.get("type")
        if not isinstance(control, str) or len(control) > 40 or control not in _GREENHOUSE_TYPES:
            raise ValueError(_INVALID)
        standard = _GREENHOUSE_TYPES[control]
        if standard not in types:
            types.append(standard)
        name = field.get("name", "")
        if not isinstance(name, str) or len(name) > 200:
            raise ValueError(_INVALID)
        kind = kind or _NAMES.get(name)
    if not types:
        return None
    return _item(_label(row.get("label"), public=True), row.get("required"), types, kind)


def _questions(data):
    for row in _rows(data.get("questions")):
        yield row, None
    for row in _rows(data.get("location_questions", [])):
        yield row, "contact"
    for group in _rows(data.get("compliance", [])):
        if _hidden(group):
            continue
        if "questions" in group:
            kind = "demographic" if group.get("type") == "eeoc" else None
            for row in _rows(group["questions"]):
                yield row, kind
        else:
            yield group, None
    demographics = data.get("demographic_questions")
    if demographics is not None:
        if not isinstance(demographics, dict):
            raise ValueError(_INVALID)
        if not _hidden(demographics):
            for row in _rows(demographics.get("questions")):
                yield row, "demographic"


def _consents(row):
    # Greenhouse can publish both a summary flag and purpose-specific flags.
    general = _flag(row.get("requires_consent"))
    processing = _flag(row.get("requires_processing_consent"))
    retention = _flag(row.get("requires_retention_consent"))
    if general and not (processing or retention):
        yield _item("Data consent", True, [], "consent")
    if processing:
        yield _item("Data processing consent", True, [], "consent")
    if retention:
        yield _item("Data retention consent", True, [], "consent")
    if _flag(row.get("demographic_data_consent_applies")):
        yield _item("Demographic data consent", None, [], "consent")


def from_greenhouse(data: dict) -> list[dict]:
    """Read a single-job response with questions enabled. Never inspect answers."""
    if not isinstance(data, dict):
        raise ValueError(_INVALID)
    result = []
    for count, (row, kind) in enumerate(_questions(data), 1):
        if count > _MAX_QUESTIONS:
            raise ValueError(_INVALID)
        question = _question(row, kind)
        if question is not None:
            result.append(question)
    for row in _rows(data.get("data_compliance", [])):
        if not _hidden(row):
            result.extend(_consents(row))
    if not result or len(result) > _MAX_QUESTIONS:
        raise ValueError(_INVALID)
    return result
