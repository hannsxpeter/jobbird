"""Inventory visible questions from public metadata or supplied labels only."""

from html import unescape
import re

from .boards import _text


_INVALID = "Invalid form metadata."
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


def from_labels(fields: list[dict]) -> list[dict]:
    """Accept only plain labels, optional required flags and optional control types."""
    result = []
    for field in _rows(fields, 100):
        if len(field) > 3 or field.keys() - {"label", "type", "required"}:
            raise ValueError(_INVALID)
        types = []
        if "type" in field:
            control = field["type"]
            if not isinstance(control, str) or len(control) > 8 or control not in _TYPES:
                raise ValueError(_INVALID)
            types.append(control)
        result.append(_item(_label(field.get("label")), field.get("required"), types))
    return result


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
