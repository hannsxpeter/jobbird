"""Compare a CV with one public posting locally. Only fixed labels leave this module."""

import re

from . import fit, resume


_EDUCATION = {
    "Bachelor's degree": ("bachelor", "bachelors", "bachelor's", "bsc", "b.s."),
    "Master's degree": ("master's", "masters", "msc", "mba"),
    "Doctorate": ("phd", "ph.d.", "doctorate", "doctoral"),
    "Diploma": ("diploma",), "Degree": ("degree",),
}
_CREDENTIALS = {
    "Licence": ("license", "licence", "licensed"),
    "Certification": ("certification", "certificate", "credential", "certified"),
    "Clearance": ("clearance",),
}
_NAMED = {
    name: re.compile(r"\b(?:(?:certified|earned|obtained|hold|active|valid) (?:a |an )?"
                     + name.lower() + "|" + name.lower() + r" certified)\b")
    for name in ("PMP", "CPA", "CDL", "BLS")
}
_NAMES = {**resume._SKILL, "go": "Golang"}
for _name in _NAMED:
    _NAMES[_name.lower() + " certification"] = _name
    _NAMES[_name.lower() + " certified"] = _name
for _label, _aliases in {**_EDUCATION, **_CREDENTIALS}.items():
    for _alias in _aliases:
        _NAMES[_alias] = _label
        if _label in ("Bachelor's degree", "Master's degree", "Doctorate"):
            _NAMES[_alias + " degree"] = _label
_TERMS = resume._pattern(_NAMES)

# Preserve lines and recognize section changes even when a board flattens the text.
_SECTION = re.compile(
    r"\b(?P<soft>(?:preferred|desired|optional) (?:skills|qualifications|requirements|tools)|"
    r"nice[- ]to[- ]haves?|bonus points|(?:optional|preferred|bonus|desired) *:|"
    r"^(?:preferred|optional|desired) *(?=\n))|"
    r"\b(?P<hard>(?:minimum|required|essential|mandatory|basic|core|must[- ]have) (?:skills|"
    r"qualifications|requirements|tools)|qualifications|requirements(?! gathering)|"
    r"must[- ]haves?\b(?= *[:\n-])|^(?:required|mandatory|essential) *(?=\n)|"
    r"what (?:you bring|you'll need|we require)|(?:required|mandatory|essential|skills|tools) *:)|"
    r"\b(?P<work>responsibilities|duties|what you'll do|what we offer|benefits|about us)\b", re.M
)
_BREAK = re.compile(r"[!?;|\n\u2022]|\.(?!\w)")
_HARD = re.compile(r"\b(?:must|requires?|required|mandatory|essential|not optional|"
                   r"need to|you need|non[- ]negotiable)\b")
_QUALIFICATION = re.compile(r"\b(?:at least|minimum|proficien(?:t|cy) in|experience (?:in|with)|"
                            r"knowledge of|familiarity with|fluent in)\b")
_SOFT = re.compile(r"\b(?:optional|preferred|preferably|desired|desirable|a plus|an asset|bonus|"
                   r"nice[- ]to[- ]have|helpful|ideally)\b")
_WAIVED = re.compile(r"\b(?:not (?:required|necessary|needed|mandatory)|"
                     r"no [^,]{1,80} (?:required|necessary|needed)|do not require|don't require)\b")
# A flattened list can end in a single preference or waiver. Only lift the
# exception when its subject is clear. Keep the rest under the hard heading.
_EXCEPTION = re.compile(
    rf"(?:(?:experience (?:in|with) )?{_TERMS.pattern} (?:is |are )?"
    rf"(?:{_SOFT.pattern}|not (?:required|necessary|needed|mandatory))"
    rf"|{_WAIVED.pattern})$"
)
# In an explicit requirement every word must be accounted for. Unknown tools,
# fields of study, alternatives and proficiency levels stay with the applicant.
_GLUE = re.compile(
    r"\b(?:a|an|the|and|with|of|in|using|is|are|we|you|must|have|has|hold|know|use|"
    r"experience|skills?|knowledge|familiarity|require[ds]?|mandatory|essential|"
    r"at least|minimum|years?|yrs?|need to|you need|candidates?|applicants?)\b|[\s,:()&*+\-]+"
)
_UNSUPPORTED = re.compile(
    r"\b(?:no|not|never|none|zero|(?<!\.)0+|without|lack\w*|cannot|unable|limited|unfamiliar|"
    r"(?<!machine )(?<!deep )learning|studying|pursuing|aspiring|preparing|seeking|interested|want|wish|hope|"
    r"plan(?:ning)?|aim|will|would|in progress|pending|expected|expired|inactive|"
    r"less than|up to|under|almost|target|desired|required|preferred)\b|n't\b|-free\b"
)
_SKILL_LABEL = (r"(?:[-*] )?(?:(?:(?:technical|core|key|professional|additional|relevant|hard|soft) )?"
                r"skills|tools|technologies|competencies) *:")
_WRAP = re.compile(
    r"\b(no|never|not|without|learning|zero|0|used?|experience|knowledge|with|in|of|"
    rf"years?|yrs?|months?) *:?\n(?! *(?:(?:i|we)\b|{_SKILL_LABEL}|"
    r"(?:projects|education|certifications|work experience|experience|summary|languages) *:)) *"
)
_AMBIGUOUS = re.compile(r"\b(?:excel (?:at|in|as)|react (?:to|quickly)|swift (?:response|action)|"
                        r"spark (?:interest|ideas)|go(?! (?:programming|language|developer)))\b")
_NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_YEARS = re.compile(r"\b([0-9]{1,2}|" + "|".join(_NUMBERS) + r")\b ?[+-]? ?(?:years?|yrs?)\b")
_DURATION = re.compile(r"\b(?:years?|yrs?)\b")
_REVIEW = ("review", "Other requirements")
_HEADING_SEP = re.compile(r"[|,;\u00b7\u2022\u2013\u2014]| (?:[-/@]|at) ")
_ORGANIZATION = (
    r"\b(?:incorporated|inc|llc|ltd|limited|corp|corporation|company|group|enterprises|bank|"
    r"foundation|society|association|centre|center|university|college|institute|council|"
    r"clinic|hospital|library|studio|works|agency|industries|labs|systems|solutions|"
    r"services|technologies|software|analytics|logistics|consulting|partners|co)\b"
)
_ORG_END = re.compile(_ORGANIZATION + r"$")
_ORG_LABEL = re.compile(r"^(?:employer|company|organi[sz]ation|school|institution|university|issuer) *:"
                        r"|^(?:university|college|school|institute) of ")
_AT_ORG = re.compile(r"\b(?:at|for|worked with) [^,;|.]{1,120}?" + _ORGANIZATION)


def _clauses(text):
    for part in _BREAK.split(text.replace("\u2019", "'")):
        if clause := part.strip(" :-*\t"):
            yield clause


def _extract(clause, *, requirement=False):
    """Return fixed requirement keys, minimum counts and any unexplained wording."""
    items = {}

    def collect(match):
        name = _NAMES[match[0]]
        kind = "skill"
        if name in _EDUCATION:
            kind = "education"
        elif name in _CREDENTIALS or name in _NAMED:
            kind = "credential"
        # Independent mentions of a skill and a degree cannot prove a major.
        if requirement and kind == "education" and clause.startswith(" in ", match.end()):
            items[kind, name] = 0
        else:
            items.setdefault((kind, name), 1)
        return " "

    rest = _TERMS.sub(collect, clause)
    if not requirement:
        rest = rest.removeprefix("i have ")
    years = _YEARS.search(rest)
    if years:
        rest = rest[:years.start()] + " " + rest[years.end():]
    residual = _GLUE.sub("", rest)
    if _DURATION.search(clause):
        # Never add periods or credit unrelated tenure. Only a single, explicit
        # duration with an unambiguous subject can satisfy the same minimum.
        subject = next(iter(items))[1] if len(items) == 1 else ""
        label = subject + " experience" if subject else "Years of experience"
        number = 0
        if years and not residual and len(items) <= 1:
            value = years[1]
            number = int(value) if value.isdigit() else _NUMBERS.index(value)
        items["experience", label] = number
    return items, residual


def _narrative(text):
    first = text.lstrip(" -*\t").partition(" ")[0]
    return first in fit._ACTIONS or first in ("i", "we", "used", "using")


def _without_organizations(clean):
    """Keep role headings for fit, excluding organization fields before splitting on pipes."""
    for line in clean.splitlines():
        # A tool name can end in an organization suffix in any list position.
        if label := re.match(_SKILL_LABEL, line.lstrip()):
            for clause in _clauses(label.string[label.end():]):
                for item in re.split(r",| and ", clause):
                    if item.strip() in resume._SKILL:
                        yield item.strip()
            continue
        line = _AT_ORG.sub(" ", line)
        if _HEADING_SEP.search(line) and not _narrative(line):
            fields = _HEADING_SEP.split(line)
            roles = [field for field in fields if resume._TITLES.search(field)]
            dated = re.search(r"\b(?:19|20)\d{2}\b", line) and not re.search(r", (?:i|we) ", line)
            if roles or dated or _ORG_END.search(fields[0].strip()):
                yield from roles
                continue
        for clause in _clauses(line):
            if _ORG_LABEL.match(clause):
                continue
            if _narrative(clause) or not _ORG_END.search(clause):
                yield clause


def _evidence(text):
    """A denial or unresolved claim overrides another keyword hit."""
    evidence, doubtful, lines = {}, set(), []
    clean = resume._clean(text.replace("\r\n", "\n")) if text.strip() else ""
    # Read denials before heading and organization filters can discard them.
    # Join soft wraps for this pass only, preserving headings for positive evidence.
    for clause in _clauses(_WRAP.sub(r"\1 ", clean)):
        if _UNSUPPORTED.search(clause):
            doubtful.update(_extract(clause)[0])
    for clause in _without_organizations(clean):
        clause = _AMBIGUOUS.sub(" ", clause)
        if _UNSUPPORTED.search(clause):
            continue
        lines.append(clause)
        items, _ = _extract(clause)
        for key, count in items.items():
            kind, label = key
            if kind == "credential" and (label not in _NAMED or not _NAMED[label].search(clause)):
                continue
            if count:
                evidence[key] = max(count, evidence.get(key, 0))
    for key in doubtful:
        evidence.pop(key, None)
    return evidence, "\n".join(lines)


def _sections(text):
    start, section = 0, "work"
    for match in _SECTION.finditer(text):
        yield section, text[start:match.start()]
        start, section = match.end(), match.lastgroup
    yield section, text[start:]


def _conditions(section, block):
    for clause in _clauses(block):
        if section == "hard" and (_SOFT.search(clause) or _WAIVED.search(clause)):
            for item in re.split(r",| and ", clause):
                item = item.strip()
                if tail := _EXCEPTION.search(item):
                    if prefix := item[:tail.start()].strip():
                        yield section, prefix
                    yield "work", tail[0]
                elif item:
                    yield section, item
        else:
            yield section, clause


def _requirements(text):
    requirements = {}
    text = re.sub(r"[^\S\n]+", " ", text.casefold().replace("\u2019", "'"))
    text = re.sub(r"\b(required|mandatory|preferred|optional|essential|a plus)"
                  r"(?:, *(?:and |but )?| (?:and|but) )", r"\1;", text)
    for heading, block in _sections(text):
        for section, clause in _conditions(heading, block):
            waiver = _WAIVED.search(clause)
            if (section != "hard" and waiver
                    and not _HARD.search(clause[:waiver.start()] + clause[waiver.end():])):
                continue
            explicit = bool(_HARD.search(clause))
            optional = bool(_SOFT.search(clause))
            hard = section == "hard" or explicit or (section != "soft" and not optional)
            items, residual = _extract(clause, requirement=True)
            if hard and (explicit or section == "hard" or _QUALIFICATION.search(clause)) and (
                    residual or not items):
                items[_REVIEW] = 1
            for key, count in items.items():
                # A later preference cannot weaken a minimum or an unresolved count.
                previous = requirements.get(key)
                if not previous or hard > previous[0]:
                    requirements[key] = hard, count
                elif hard == previous[0]:
                    requirements[key] = hard, max(previous[1], count) if previous[1] and count else 0
    return requirements


_ACTION = {
    "skill": ("Find a real example showing the task and result. If new to this skill, "
              "build a small work sample with public data and document how you tested it."),
    "education": ("Check the degree level and field against your transcript. If they differ, "
                  "check whether equivalent coursework or experience is accepted."),
    "credential": ("Check the issuer, status and expiry. If missing, check exam or renewal "
                   "requirements or look for roles that accept trainees."),
    "experience": ("Check dates and duties against the stated minimum. Count overlapping work once. "
                   "If short, look for a role with a lower minimum."),
    "review": ("Read the original requirements and verify each condition against your records "
               "before proceeding."),
    "confirmed": ("Add the confirmed evidence for this requirement to the CV with accurate "
                  "details and review the updated version before applying."),
    "fit": ("Compare the core duties with actual work. Add relevant examples and their results "
            "only if you can document them, or look for a closer role."),
}
_SAMPLES = {
    "SQL": "Use a real example or practice joining two public tables and checking the totals.",
    "Python": "Use a real example or write and test a script that cleans a public dataset.",
    "Tableau": "Use a real example or build a filtered dashboard and verify its totals.",
    "Power BI": "Use a real example or model two tables and validate a dashboard measure.",
    "Excel": "Use a real example or reconcile a sample ledger with formulas and a pivot table.",
}


def _gap(label, kind, blocking=True):
    action = _SAMPLES.get(label, _ACTION[kind]) if kind == "skill" else _ACTION[kind]
    return {"requirement": label, "kind": kind if blocking else "optional",
            "action": action, "blocking": blocking}


def assess(text: str, title: str, description: str, *, confirmed=()) -> dict:
    """Assess screening evidence only. Separate applicant facts can change advice, never fit."""
    if (not isinstance(description, str) or len(description) > 100000 or not description.strip()
            or not isinstance(title, str) or len(title) > 500
            or not isinstance(text, str) or len(text) > resume._MAX_TEXT
            or len(text.casefold()) > resume._MAX_TEXT):
        return {"outlook": "unknown", "explanation": "A complete CV and job description are needed.",
                "matched": [], "gaps": [_gap("Complete inputs", "review")], "ready": False}

    evidence, work = _evidence(text)
    suggestions = {}
    if isinstance(confirmed, (tuple, list)):
        for fact in confirmed[:64]:
            if isinstance(fact, str) and len(fact) <= 4096:
                for key, count in _evidence(fact)[0].items():
                    suggestions[key] = max(suggestions.get(key, 0), count)

    matched, gaps = [], []
    for key, (hard, minimum) in _requirements(title + "\n" + description).items():
        kind, label = key
        if minimum and evidence.get(key, 0) >= minimum:
            if label.casefold() in resume._SKILL:
                matched.append(label)
        else:
            if minimum and suggestions.get(key, 0) >= minimum:
                kind = "confirmed"
            gaps.append(_gap(label, kind, hard))

    comparison = fit.assess(fit.profile(work), title, description, matches=matched)
    strength = comparison["fit"]
    if strength != "strong":
        gaps.append(_gap("Role and duties", "fit"))
    ready = not any(gap["blocking"] for gap in gaps)
    if ready:
        outlook = "promising"
        reason = "The CV shows the role and several duties with no detected blocking gaps."
    elif strength == "strong":
        outlook = "possible"
        reason = "The work aligns, but the CV leaves requirements to verify."
    else:
        outlook = {"unknown": "unknown", "weak": "unlikely", "moderate": "possible"}[strength]
        reason = comparison["fit_reason"]
    return {"outlook": outlook, "explanation": reason, "matched": matched,
            "gaps": gaps, "ready": ready}
