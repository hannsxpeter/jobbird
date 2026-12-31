"""Local public research plan. No resolver, network client or search provider."""

from itertools import zip_longest
import re
from urllib.parse import unquote, urlsplit

from . import boards, resume, signals


# Only the fixed vocabulary below and short, organization-shaped names can
# cross from a CV to the plan. A target typed by the user is still private.
# Only the original public literals allow a modifier in saved plans. New
# families enter as exact titles after local resolution at proposal time.
_LEGACY_TITLES = {title.casefold(): title for title in (
    *resume._ROLES, *(name for names, _ in resume._ROLES.values() for name in names),
    "Systems Analyst", "System Analyst", "Computer Systems Analyst", "Information Systems Analyst",
    "Support Technician", "Implementation Specialist", "IT Project Manager", "Technical Project Manager",
    "Business Process Analyst", "Management Consultant", "Scrum Master", "Solutions Architect",
    "Technical Writer", "Research Assistant", "Operations Coordinator", "Project Administrator",
    "Volunteer Coordinator", "Tutor", "Mentor", "Social Worker", "Librarian", "Paralegal",
    "Mechanical Engineer", "Civil Engineer", "Electrical Engineer", "Museum Conservator",
)}
_TITLES = _LEGACY_TITLES | {title.casefold(): title for title in resume.ROLE_TITLES}
_PROGRAMS = (
    "Computer Science", "Information Systems", "Information Technology", "Software Engineering",
    "Computer Engineering", "Engineering", "Business Administration", "Business Management",
    "Finance", "Accounting", "Economics", "Marketing", "Management Information Systems",
    "Project Management", "Data Analytics", "Data Science", "Mathematics", "Statistics",
    "Education", "Nursing", "Psychology", "Communications", "Conservation", "Design",
    "Bachelor of Science", "Bachelor of Arts", "Master of Science", "Master of Arts",
    "MBA", "BSc", "BA", "MSc", "PhD",
)
_CREDENTIALS = (
    "Project Management Professional PMP", "PMP", "CAPM", "PRINCE2", "ITIL", "CISSP", "CISA",
    "Certified ScrumMaster", "Scrum Master", "CSM", "CPA", "CBAP", "CCNA", "Six Sigma",
    "AWS Certified Solutions Architect", "CompTIA Security+", "CompTIA A+", "First Aid", "CPR",
    "Project Management Professional", "Professional Scrum Master", "Google Data Analytics",
)
_SCHOOLS = frozenset("university college school institute polytechnic academy".split())
_CIVIC = frozenset("foundation association society charity centre center trust alliance shelter "
                   "library club hospital council network museum collective".split())
_COMPANIES = signals._ORGANIZATION | frozenset(
    "logistics consulting manufacturing industries insurance hospital retail energy design "
    "transport transportation telecom communications studios studio markets construction "
    "engineering healthcare agency atelier glassworks robotics research laboratory cooperative".split()
)
_DESCRIPTORS = (_COMPANIES | _CIVIC | _SCHOOLS | frozenset(
    "community public state city national international united regional technical food youth "
    "health science arts relief aid care animal family medical housing valley river coast "
    "north south east west central northern southern eastern western".split()
))
_WORD = r"(?:[A-Z][a-z]{1,29}|[A-Z]{2,8})"
_NAME = re.compile(rf"{_WORD}(?: (?:of |& )?{_WORD}){{1,4}}")
_TEMPLATES = {
    "role": '"{title}" typical responsibilities and qualifications',
    "employer": '"{organization}" official business products and services',
    "duties": '"{organization}" "{title}" job duties careers',
    "comparable": '"{organization}" "{title}" aggregate comparable roles job descriptions',
    "education": '"{organization}" {program} academic program curriculum',
    "credential": '"{credential}" credential issuer requirements',
    "volunteer": '"{organization}" volunteer programs and mission',
}


def organization(value, topic):
    """Require an organization marker. Never accept arbitrary name pairs."""
    if not isinstance(value, str) or len(value) > 90 or signals._UNSAFE_DETAIL.search(value):
        return ""
    name = re.sub(r",? (Inc|Ltd|Corp|Co)\.?$", r" \1", value)
    if not _NAME.fullmatch(name):
        return ""
    words = name.lower().split()
    markers = (_SCHOOLS if topic == "education" else
               _CIVIC | {"bank", "university", "college"} if topic == "volunteer" else _COMPANIES)
    if words[-1] in markers:
        prefix = words[:-1]
    elif topic == "education" and words[:2] in (["university", "of"], ["college", "of"]):
        prefix = words[2:]
    else:
        return ""
    # At most one unclassified word. "First Last LLC" could identify a person.
    if sum(word not in _DESCRIPTORS for word in prefix) > 1:
        return ""
    return name


def public_title(value):
    if type(value) is not str or len(value) > 120:
        return ""
    key = value.casefold()
    if key in _TITLES:
        return _TITLES[key]
    for match in re.finditer(" ", key):
        if resume._MODIFIERS.fullmatch(key[:match.end()]):
            if title := _LEGACY_TITLES.get(key[match.end():]):
                return title
    return ""


def proposed_titles(value):
    """Keep previously accepted literals. Resolve other headings only at proposal time."""
    if title := public_title(value):
        return (title,)
    return resume.resolve_title(value)


def _term(text, choices):
    for term in choices:
        if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.I):
            return term
    return ""


def credential(text):
    return _term(text, _CREDENTIALS)


def plan(profile):
    """Interleave topics so the first twelve include more than job titles."""
    groups = {topic: [] for topic in _TEMPLATES}
    seen = set()

    def add(topic, **fields):
        key = (topic, *fields.values())
        if key not in seen:
            groups[topic].append(dict(topic=topic, **fields))
            seen.add(key)

    for role in profile["roles"]:
        for title in proposed_titles(role["title"]):
            add("role", title=title)
    for work in profile["work"]:
        if name := organization(work["company"], "employer"):
            add("employer", organization=name)
            for title in proposed_titles(work["title"]):
                add("duties", organization=name, title=title)
                add("comparable", organization=name, title=title)
    for school in profile["education"]:
        name = organization(school["institution"], "education")
        program = _term(school["degree"], _PROGRAMS)
        if name or program:
            add("education", organization=name, program=program)
    for item in profile["certificates"]:
        if term := credential(item["name"]):
            add("credential", credential=term)
    for item in profile["volunteer"]:
        if name := organization(item["company"], "volunteer"):
            add("volunteer", organization=name)
    return [item for batch in zip_longest(*groups.values()) for item in batch if item]


def queries(profile):
    """Revalidate even a saved plan. Never accept a raw query or source URL."""
    rows = profile.get("research_plan")
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows[:128]:
        if not isinstance(row, dict):
            continue
        topic = row.get("topic")
        if not isinstance(topic, str) or topic not in _TEMPLATES:
            continue
        name = organization(row.get("organization"), topic)
        title = public_title(row.get("title"))
        program, credential = row.get("program"), row.get("credential")
        if topic == "education":
            if program not in ("", *_PROGRAMS) or not (name or program):
                continue
        elif topic == "credential":
            if credential not in _CREDENTIALS:
                continue
        else:
            if topic != "role" and not name:
                continue
            if topic in ("role", "duties", "comparable") and not title:
                continue
        query = _TEMPLATES[topic].format(organization=name, title=title, program=program,
                                         credential=credential)
        query = " ".join(query.replace('""', "").split())
        if query not in result:
            result.append(query)
            if len(result) == 12:
                break
    return result


# Contact fragments are removed before local evidence is retained. Preserve
# year ranges, even when they resemble a short phone number.
_DATE = r"(?:(?:0?[1-9]|1[012])[/.-])?(?:19|20)\d\d"
_CONTACT = re.compile(
    r"(?:https?://|www\.|mailto:|tel:)\S+|(?<![^\s|<>])[^\s|<>]*@[^\s|<>]+|"
    r"\b[\w.+-]{1,64} *(?:\[at\]|@) *[\w.-]{1,253}\.[a-z]{2,63}\b|"
    r"\b(?:[a-z0-9-]{1,63}\.){1,6}(?:[a-z]{2,63}/|"
    r"(?:com|org|net|io|dev|me|ca|co|edu|example|invalid|xyz|test|info|site|us|uk)\b)\S*|"
    rf"(?P<years>\b{_DATE} *[-\u2013\u2014] *{_DATE}\b)|"
    r"(?:\+?\d|\((?!19\d\d|20\d\d)\d)[\d() ./-]{5,30}\d(?:\s*(?:x|ext\.?)\s*\d+)?|"
    r"\b\d{1,6} +(?:[\w.-]+ +){1,5}(?:street|st|avenue|ave|lane|ln|road|rd|boulevard|blvd|"
    r"drive|dr|court|ct|way|place|pl|terrace|crescent)\b.*|\bP\.?O\.? Box +\d+.*",
    re.I,
)


def redact(text):
    def keep_date(match):
        return match[0] if match["years"] or re.fullmatch(_DATE, match[0]) else " "

    return " ".join(_CONTACT.sub(keep_date, text).split())


def _public_source(value):
    if not boards._link(value) or re.search(r"%(?![a-f0-9]{2})", value, re.I):
        return False
    parts = urlsplit(value)
    try:
        path = unquote(parts.path, errors="strict")
    except UnicodeError:
        return False
    return (len(parts.hostname) <= 253 and not parts.hostname.endswith(
        (".local", ".internal", ".localhost", ".lan", ".home", ".onion", ".arpa", ".invalid"))
        and not parts.query and not parts.fragment and path.isprintable()
        and not re.search(r"[@%\\]|(?:^|/)(?:\.{1,2}|in|people|users?|profiles?)(?:/|$)", path, re.I)
        and not _CONTACT.search(path))


def vetted(records):
    """Validate the shape of caller-vetted public sources, without visiting them."""
    if records is None:
        return []
    error = "Supply up to 64 public research records with a topic, HTTPS source and summary."
    if not isinstance(records, list) or len(records) > 64:
        raise ValueError(error)
    result = []
    for row in records:
        if (not isinstance(row, dict) or row.keys() != {"topic", "url", "summary"}
                or not _public_source(row["url"])):
            raise ValueError(error)
        for key, limit in (("topic", 160), ("summary", 4000)):
            value = row[key]
            if (not isinstance(value, str) or not 1 <= len(value) <= limit or not value.isprintable()
                    or not value.strip() or redact(value) != " ".join(value.split())):
                raise ValueError(error)
        result.append(row.copy())
    return result
