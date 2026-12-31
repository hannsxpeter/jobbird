"""Local Profile DNA for a CV or a text export.

Work, projects, education, certificates, skills and volunteer records report
what the document says. Timeline entries point to those records by section and
zero-based index. Each evidence snippet has a corresponding one-based physical
source line. Unknown fields are empty. Role profiles, transferable skills,
focus, gaps and platform suggestions are interpretations for the applicant to
check. Separate public context never participates in extraction or inference.
"""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

from . import context as research, resume


_RECORDS = ("work", "projects", "education", "certificates", "volunteer")
_MONTH = (r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]{0,6}\.? +"
          r"|(?:0?[1-9]|1[012])[/.-])?")
_YEAR = _MONTH + r"(?:19|20)\d{2}"
_DATES = re.compile(rf"\b{_YEAR}(?: *(?:[-\u2013\u2014]|to|through) *(?:{_YEAR}|present|current|now))?\b", re.I)
_SEP = re.compile(r"\s*(?:[|\u00b7\u2022\u2013\u2014]| +[-/] +| +at +| +@ +)\s*", re.I)
_TRIM = " ,:|()-\u2013\u2014\u00b7"
_LABEL = re.compile(r"^(job title|title|role|position|employer|company|organi[sz]ation|"
                    r"institution|school|university|degree|program|dates?|duration|period|issuer) *: *", re.I)
_COMPANY = re.compile(
    r"\b(?:incorporated|inc|llc|ltd|limited|corp|corporation|company|group|enterprises|bank|"
    r"foundation|society|association|centre|center|university|college|institute|council|"
    r"clinic|hospital|library|studio|works|agency|industries|labs|systems|solutions|"
    r"services|technologies|software|analytics|logistics|consulting|partners|co)\.?$", re.I)
_SCHOOL = re.compile(r"\b(?:university|college|school|institute|polytechnic|academy|université)\b", re.I)
_DEGREE = re.compile(
    r"\b(?:bachelor\w*|master(?:['’]?s| of| in| degree)|doctor(?:ate| of)|diploma|certificate|"
    r"associate(?:'s)? (?:of|degree)|"
    r"[bm]\.?(?:a|s|sc|eng|ba|ed|tech|com|fa|phil)|ph\.?d|mba|ged|degree)\b", re.I)
_POSITION = re.compile(
    r"(?:^| )(?:analyst|engineer|designer|technician|assistant|developer|manager|supervisor|"
    r"consultant|specialist|coordinator|officer|lead|director|architect|administrator|clerk|"
    r"associate|conservator|intern|mentor|tutor|volunteer|advisor|researcher|writer|editor|"
    r"strategist|scientist|trainer|coach|counsellor|founder|attorney|president|executive|"
    r"operator|planner|representative|librarian|mechanic|accountant|instructor|teacher|professor|nurse)"
    r"(?: (?:I{1,3}|IV|[1-4]))?$", re.I)
_AS = re.compile(r"^(?:I )?(?:(?:worked|served|work|working) as|am|was|as) (?:an? )?", re.I)
_NEGATED = re.compile(r"\b(?:no|without|never|not|lack(?:ing)?|unfamiliar with)\b", re.I)
_TARGET = re.compile(r"^(?:target|desired|seeking|looking for)(?: (?:job )?(?:titles?|roles?|positions?))?"
                     r"(?: an?)?[: ]+(.+?)(?: roles?| positions?)?$", re.I)
_CONTACT_LINE = re.compile(r"^(?:e-?mail|address|phone|cell|mobile(?= *:|$)|tel|linkedin|github|website|"
                           r"references?|contact me|date of birth|postal code|fax)\b", re.I)
_TENURE = re.compile(r"^(?:full-time *\u00b7 *)?\d+ (?:years?|yrs?|months?|mos?)\b", re.I)
_VOLUNTEERING = re.compile(r"^volunteer(?:ed|ing)? (?:at|with) ", re.I)
_SYSTEMS = ("Systems Analyst", "System Analyst", "Computer Systems Analyst", "Information Systems Analyst")
_TITLE = {**resume._TITLE, **{s.lower(): "Systems Analyst" for s in _SYSTEMS}}
_TITLES = resume._pattern(_TITLE)


@dataclass(frozen=True)
class _Line:
    number: int
    section: str
    text: str
    body: str
    bullet: bool
    inline: bool

    @property
    def quote(self):
        return self.number, self.text


def _lines(text):
    # Keep the reader's 256 KiB ceiling. Also bound structure and the cost
    # of repeating excerpts in indexes for highly fragmented exports.
    if (not isinstance(text, str) or len(text) > resume._MAX_TEXT
            or not any(c.isalnum() for c in text)):
        raise ValueError("Supply readable CV text up to 256 KiB.")
    section = ""
    sidebar = 0
    count = 0
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        count += 1
        if count > 4096:
            raise ValueError("Use a shorter CV with at most 4096 nonempty lines.")
        clean = research.redact("".join(c if c.isprintable() else " " for c in raw))
        if not clean or re.fullmatch(r"Page \d+ (?:of|/) \d+", clean, re.I):
            continue
        clean = clean.lstrip("# ").replace("**", "")
        # A flattened export can contain several labelled sections per line.
        for part in re.split(r"; *(?=[A-Za-z &]{2,32}:)", clean):
            body = part.lstrip("-*\u2022\u25cf\u25aa ")
            bullet = body != part
            heading, colon, rest = body.partition(":")
            header = resume._HEADERS.get(heading.strip().casefold())
            if header == "contact" and colon:
                continue
            if header:
                # LinkedIn's three-item sidebar can run straight into a name
                # and headline. Do not treat those as more free-form skills.
                sidebar = 3 if heading.casefold() == "top skills" and section == "contact" else 0
                body = rest.strip()
                if not body or header not in ("skip", "skills", "certificates"):
                    section = header
            kind = header or section
            if not header and section == "contact":
                if not (_occupation(body) or _TARGET.match(body) or _LABEL.match(body)):
                    continue
                section = kind = ""
            if _VOLUNTEERING.match(body):
                section = kind = "volunteer"
            if (not body or kind == "skip" or _CONTACT_LINE.match(body)
                    or not any(c.isalnum() for c in body)):
                continue
            if sidebar:
                sidebar -= 1
                if not sidebar:
                    section = ""
            # Bound excerpts and pattern windows without discarding long prose.
            for start in range(0, len(body), 1024):
                piece = body[start:start + 1024]
                yield _Line(number, kind, part if len(part) <= 1024 else piece,
                            piece, bullet, bool(header))


def _date_parts(body):
    match = _DATES.search(body)
    if not match:
        return "", body
    left = re.sub(r"\b(?:from|since|dates?:) *$", "", body[:match.start()], flags=re.I)
    right = re.sub(r"^ *\([^)]{0,48}\)", "", body[match.end():]).rstrip(".")
    return match[0], (left + " | " + right).strip(_TRIM)


def _occupation(value):
    if len(value) > 100 or len(value.split()) > 9:
        return False
    return bool(research.public_title(value) or (
        _POSITION.search(value) and re.fullmatch(r"[\w .&'+#/-]+", value)
        and not re.search(r"\b(?:to|with|our|the|an?|for|from|and)\b", value, re.I)))


def _company(value, section):
    return research.organization(value, section) or (len(value.split()) <= 6
            and (value.istitle() or value.isupper()) and _COMPANY.search(value))


def _compound_employer(company, separator, dated, bullet, *, title_first):
    if _occupation(company):
        return False
    if _company(company, "employer"):
        return True
    # A structured heading can identify a local employer without a company
    # suffix. An undated bullet can also contain a short task description.
    separator = separator.strip().casefold()
    if not dated and separator not in ("at", "@", "|"):
        return False
    words = company.split()
    if bullet and not dated and not _SCHOOL.search(company):
        if not title_first or separator not in ("at", "@") or len(words) != 1:
            return False
    return (len(words) <= 6 and company[0].isupper()
            and all(word[0].isupper() or word in ("of", "and", "&") for word in words))


def _job(body, section, *, dated=False, bullet=False):
    """Read only heading-like fields. Narrative references are not appointments."""
    if _NEGATED.search(body):
        return {}
    body = _AS.sub("", body).strip(" |,-")
    if _VOLUNTEERING.match(body):
        return {"company": _VOLUNTEERING.sub("", body).strip(), "title": body.split()[0]}
    if _LABEL.match(body):
        labelled = {}
        for part in re.split(r" *[|;] *", body):
            if label := _LABEL.match(part):
                key = label[1].lower()
                value = part[label.end():].strip()
                if key in ("employer", "company", "organization", "organisation"):
                    labelled["company"] = value
                elif key in ("role", "title", "job title", "position"):
                    labelled["title"] = value
        return labelled
    # A comma or dash can qualify a title. Keep the complete original
    # wording instead of inventing an employer from the department.
    if ("," in body or _SEP.search(body)) and resume.resolve_title(body):
        return {"title": body}
    fields = [v.strip(" ,") for v in _SEP.split(body) if v.strip(" ,")]
    # A slash or dash inside a complete title belongs to that field. Try
    # the two outer boundaries before reading the first two fragments.
    if len(fields) >= 3 and (" / " in body or " - " in body):
        cuts = list(_SEP.finditer(body))
        left = body[:cuts[-1].start()].strip(" ,")
        right = body[cuts[0].end():].strip(" ,")
        compound = False
        for title, company, cut in ((left, fields[-1], cuts[-1]), (right, fields[0], cuts[0])):
            if resume.resolve_title(title):
                compound = True
                if _compound_employer(company, cut[0], dated, bullet, title_first=cut is cuts[-1]):
                    return {"title": title, "company": company}
        if compound:
            # Do not reinterpret an inner title fragment as the employer.
            return {}
    if len(fields) == 1 and "," in body:
        fields = re.split(r",(?! *(?:Inc|Ltd|Corp|Co)\b) *", body)
    if len(fields) >= 2:
        first, second = fields[:2]
        if _occupation(first) and _occupation(second):
            return {}
        if _occupation(first) or (" at " in body.lower() and first.istitle() and len(first.split()) <= 6):
            return {"title": first, "company": second}
        if _occupation(second):
            if not section and not _COMPANY.search(first) and not research.organization(first, "employer"):
                return {}
            return {"company": first, "title": second}
        if section in ("work", "volunteer") and _COMPANY.search(second):
            return {"title": first, "company": second}
        if section in ("work", "volunteer") and _COMPANY.search(first):
            return {"company": first, "title": second}
    if _occupation(body):
        return {"title": body}
    if _company(body, section):
        return {"company": body}
    return {}


def _education(body):
    fields = {}
    for value in _SEP.split(body):
        label = _LABEL.match(value)
        key = label[1].casefold() if label else ""
        if label:
            value = value[label.end():]
        if key in ("institution", "school", "university"):
            fields["institution"] = value
        elif key in ("degree", "program"):
            fields["degree"] = value
        elif _DEGREE.search(value):
            before, sep, after = value.partition(", ")
            if sep and _SCHOOL.search(after):
                fields.update(degree=before, institution=after)
            elif sep and _SCHOOL.search(before):
                fields.update(institution=before, degree=after)
            else:
                fields["degree"] = value
        elif _SCHOOL.search(value):
            fields["institution"] = value
    return fields


def _record(section):
    keys = {"work": ("company", "title"), "volunteer": ("company", "title"),
            "education": ("institution", "degree")}.get(section, ("name",))
    return dict.fromkeys(keys, "") | {"dates": "", "evidence": [], "source_lines": []}


def _append(record, line):
    record["evidence"].append(line.text)
    record["source_lines"].append(line.number)


def _new(groups, section):
    if len(groups[section]) >= 512:
        raise ValueError("Supply at most 512 records per CV section.")
    item = _record(section)
    groups[section].append(item)
    return item


def _history(lines):
    groups = {key: [] for key in _RECORDS}
    active = None
    current = ""
    for i, line in enumerate(lines):
        section, body = line.section, line.body
        if _TARGET.match(body) or section == "skills":
            current, active = "", None
            continue
        dates, stripped = _date_parts(body)
        if not section and not _NEGATED.search(stripped):
            if _DEGREE.search(stripped) or (_SCHOOL.search(stripped) and not _SEP.search(stripped)
                                             and not _occupation(stripped)):
                section = "education"
            elif stripped and len(stripped.split()) <= 6 and research.credential(stripped) == stripped:
                section = "certificates"
        if section == "certificates":
            if _LABEL.match(body) or re.match(r"(?:issued|expires?|credential id)\b", body, re.I):
                if active and current == section and not body.lower().startswith("credential id"):
                    _append(active, line)
                    active["dates"] = active["dates"] or dates
                continue
            # Unlabelled two-word names often separate a LinkedIn sidebar from
            # the main profile. They are not proof of a credential.
            if (not line.inline and re.fullmatch(r"[A-Z][a-z]+ [A-Z][a-z]+", stripped)
                    and not research.credential(stripped)
                    and not re.search(r"certifi|diploma|license", stripped, re.I)):
                continue
            for name in re.split(r"[,;|] *", stripped):
                if name:
                    active = _new(groups, section)
                    active.update(name=name, dates=dates)
                    _append(active, line)
            current = section
            continue
        if section == "projects":
            fields = {}
            if stripped and (current != section or line.inline or dates or
                             (line.bullet and ":" in stripped) or
                             (len(stripped.split()) <= 8 and not stripped.endswith("."))):
                fields["name"] = re.split(r"[:|]", stripped, 1)[0].strip()
        elif section == "education":
            fields = _education(stripped)
        else:
            fields = _job(stripped, section, dated=bool(dates), bullet=line.bullet)
            following = lines[i + 1] if i + 1 < len(lines) else None
            neighbor = following.body if following and following.section == section else ""
            # A responsibility under an existing job needs independent
            # employment context before it can start another work record.
            if (line.bullet and section in ("", "work") and current == "work" and active
                    and active["title"] and not dates and fields == {"title": stripped}):
                next_dates, detail = _date_parts(neighbor)
                paired = (next_dates and not detail) or _job(detail, section).keys() == {"company"}
                if not paired or following.bullet:
                    fields = {}
            if (not fields and section == "work" and re.fullmatch(r"[A-Z][a-zA-Z]{2,40}", stripped)
                    and _occupation(neighbor)):
                fields = {"company": stripped}
            if (not section and not dates and len(fields) == 1 and not active
                    and not _LABEL.match(body) and not _AS.match(body)):
                # Bare headlines imply a role of interest, not a job. Look
                # ahead one line for a complementary field in a plain CV.
                other = _job(_date_parts(neighbor)[1], section)
                if not _DATES.match(neighbor) and len(fields.keys() | other.keys()) < 2:
                    continue
            if section == "summary" and not {"title", "company"} <= fields.keys():
                active, current = None, ""
                continue
            if not section and not fields and current in ("education", "work"):
                section = current
            if section != "volunteer":
                section = section or "work"
                if section == "summary":
                    section = "work"
        if section != current:
            active, current = None, section
        leading_date = dates and not stripped and (not active or active["dates"])
        if leading_date or (fields and (not active or any(active[key] for key in fields))):
            active = _new(groups, section)
        if active:
            active.update(fields)
            if dates and not active["dates"] and (fields or not stripped or _LABEL.match(body)):
                active["dates"] = dates
            _append(active, line)
    # A LinkedIn tenure line explicitly groups multiple positions. Never
    # carry an employer across unrelated consecutive job headings.
    shared = None
    for job in groups["work"]:
        if job["company"]:
            shared = (job if len(job["evidence"]) >= 2 and _TENURE.match(job["evidence"][1])
                      and job["company"] in job["evidence"][0] else None)
        elif shared and job["title"] and job["dates"]:
            job["company"] = shared["company"]
            for key in ("source_lines", "evidence"):
                job[key].insert(0, shared[key][0])
    return groups


# These are possible applications of document language, never additional facts.
_SIGNALS = {
    "requirements analysis": r"requirements?|business analysis|user stories|needs assessment",
    "process mapping": r"process mapping|workflows?|mapped processes|process analysis|process models?",
    "systems integration": r"integrat(?:ed|ions?)|interfaces?|systems? design|systems? analysis|ERP|APIs?",
    "testing": r"UAT|user acceptance|testing|test cases?|integration tests?|quality assurance",
    "technical support": r"help desk|troubleshooting|troubleshot|ticketing|service desk",
    "data analysis": r"SQL|data analysis|dashboards?|reporting|analytics|data visualization",
    "project coordination": r"project management|project planning|PMP|coordinat(?:ed|ing|ion)|"
                            r"(?:led|managed|delivered|planned) (?:\w+ ){0,2}(?:projects?|rollouts?|implementations?)",
    "scheduling": r"milestones?|timelines?|schedules?|scheduling|deadlines?|sprints?|roadmaps?",
    "budget tracking": r"budgets?|budgeting|cost control|cost estimates?",
    "risk assessment": r"risk management|risk registers?|risks?|risk assessment",
    "stakeholder communication": r"stakeholders?|cross[- ]functional|facilitat(?:ed|ion)|client presentations?",
    "delivery": r"releases?|deployments?|rollouts?|implementation|Agile|Scrum",
    "mentoring": r"coach(?:ed|ing)|mentor(?:ed|ing)|trained|training|onboarding",
    "process improvement": r"process improvement|streamlined|optimi[sz]ed|automated",
    "customer service": r"customer (?:service|support|retention)|client support|resolved tickets",
}
_SIGNALS = {label: re.compile(rf"\b(?:{pattern})\b", re.I) for label, pattern in _SIGNALS.items()}
_RELEVANT = {
    "Systems Analyst": ("requirements analysis", "process mapping", "systems integration", "testing",
                        "technical support", "data analysis"),
    "Business Analyst": ("requirements analysis", "process mapping", "stakeholder communication",
                         "process improvement", "data analysis"),
    "Project Manager": ("project coordination", "scheduling", "budget tracking", "risk assessment",
                        "stakeholder communication", "delivery"),
    "Operations Analyst": ("process improvement", "process mapping", "data analysis"),
    "Customer Success Manager": ("customer service", "mentoring", "stakeholder communication"),
}
_PRIMARY = {
    "Systems Analyst": ("requirements analysis", "process mapping", "systems integration"),
    "Business Analyst": ("requirements analysis", "process mapping"),
    "Project Manager": ("project coordination", "scheduling", "budget tracking"),
    "Operations Analyst": ("process improvement", "process mapping"),
    "Customer Success Manager": ("customer service",),
}
_EXAMPLE = {
    "Systems Analyst": "a requirement, the affected system and how you validated the change",
    "Project Manager": "a delivery milestone, your responsibility for scope and the final result",
    "Business Analyst": "a stakeholder need, your analysis and the decision it informed",
    "Data Analyst": "a data source, the analysis you performed and a decision it changed",
    "Software Engineer": "a feature you implemented, its tests and its effect on users",
    "Operations Analyst": "a process baseline, the change you recommended and the measured effect",
    "Customer Success Manager": "an onboarding or retention problem and how the customer responded",
}


def _targets(roles):
    if not isinstance(roles, (tuple, list)) or len(roles) > 64:
        raise ValueError("Supply up to 64 target titles.")
    targets = {}
    for title in roles:
        if (not isinstance(title, str) or not 1 <= len(title) <= 120 or not title.isprintable()
                or not any(c.isalpha() for c in title) or research.redact(title) != " ".join(title.split())):
            raise ValueError("Use a short printable target title without contact details.")
        title = " ".join(title.split())
        targets.setdefault(title.casefold(), title)
    return targets


def _canonical(title):
    key = (research.public_title(title) or title).casefold()
    return _TITLE.get(key, title)


def _collect(lines, targets, groups):
    skills, signals, mentions = {}, {}, {}
    # "Analytics" in an employer name is not a skill. Keep the original
    # line in the source index, but exclude its organization from matching.
    organizations = {}
    for section in ("work", "volunteer", "education"):
        for item in groups[section]:
            name = item.get("company") or item.get("institution")
            if name:
                for n, text in zip(item["source_lines"], item["evidence"]):
                    if name in text:
                        organizations[n] = name

    def skill(term):
        if 1 < len(term) <= 80 and any(c.isalpha() for c in term) and len(skills) < 512:
            skills.setdefault(term.casefold(), (term, line.quote))

    for line in lines:
        body = line.body
        if match := _TARGET.match(body):
            parts = re.split(r"[,|;]| / | and ", match[1], flags=re.I)
            if len(parts) > 1 and resume.resolve_title(match[1]) and not all(map(resume.resolve_title, parts)):
                parts = [match[1]]
            for title in parts:
                title = title.strip()
                if title and len(title) <= 120 and len(targets) < 128:
                    targets.setdefault(title.casefold(), title)
                    canonical = _canonical(title)
                    targets.setdefault(canonical.casefold(), canonical)
            continue
        if _NEGATED.search(body):
            continue
        if company := organizations.get(line.number):
            body = body.replace(company, " ")
        if line.section in ("", "summary", "work"):
            folded = body.casefold()
            for priority, title in resume._headings(folded, _TITLES, _TITLE):
                if priority:
                    mentions.setdefault(title, line.quote)
            if folded in targets:
                mentions.setdefault(targets[folded], line.quote)
        if line.section == "skills":
            for term in re.split(r"[,;|\u00b7\u2022]", body):
                skill(term.strip().rstrip("."))
        for term in resume.skill_terms(body):
            skill(term)
        if line.section not in ("education", "certificates"):
            for label, pattern in _SIGNALS.items():
                if label not in signals and pattern.search(body):
                    signals[label] = line.quote
    return list(skills.values()), signals, mentions


def _held(work):
    """Link an exact title to its own heading and up to three following examples."""
    held = {}
    for job in work:
        title = job["title"]
        if not title:
            continue
        quotes = []
        for number, text in zip(job["source_lines"], job["evidence"]):
            if title.casefold() in text.casefold():
                quotes.insert(0, (number, text))
            elif (quotes and len(text.split()) >= 3 and text != job["company"]
                  and not _DATES.match(text) and not _LABEL.match(text) and not _NEGATED.search(text)):
                quotes.append((number, text))
            if len(quotes) == 4:
                break
        if quotes:
            evidence = held.setdefault(title.casefold(), (title, []))[1]
            evidence.extend(quotes[:8 - len(evidence)])
    return held


def _roles(targets, work, skills, signals, mentions):
    held = _held(work)
    titles = dict(targets)
    for title in (*mentions, *(title for title, _ in held.values())):
        canonical = _canonical(title)
        titles.setdefault(canonical.casefold(), canonical)
    skill_index = {term.casefold(): source for term, source in skills}
    related = {}
    for title, (_, terms) in resume._ROLES.items():
        related[title] = [skill_index[t.casefold()] for t in terms if t.casefold() in skill_index]
        if len(related[title]) >= 2:
            titles.setdefault(title.casefold(), title)
    for title, labels in _RELEVANT.items():
        # Require at least one primary signal and one independent additional cue.
        if (any(label in signals for label in _PRIMARY[title])
                and sum(label in signals for label in labels) >= 2):
            titles.setdefault(title.casefold(), title)

    result = []
    recognized = {}
    for name, excerpts in held.values():
        entries = recognized.setdefault(_canonical(name).casefold(), [])
        entries.extend(excerpts[:8 - len(entries)])
    for key, title in titles.items():
        canonical = _canonical(title)
        exact = held.get(key)
        proof = list(recognized.get(canonical.casefold(), ()))
        if canonical in mentions:
            proof.append(mentions[canonical])
        origin = "target" if key in targets else "inferred" if proof else "adjacent"
        labels = [label for label in _RELEVANT.get(canonical, ()) if label in signals]
        proof.extend(signals[label] for label in labels)
        proof.extend(related.get(canonical, ()))
        proof = list(dict.fromkeys(proof))[:8]
        example = _EXAMPLE.get(canonical, "one relevant task, your specific contribution and its outcome")
        focus = [f"For {title}, describe {example}."]
        if labels:
            focus.append(f"Explain where you used {labels[0]} and who benefited.")
        gaps = []
        if not exact:
            gaps.append(f"Confirm any work as {title} before using it as a past job title.")
        if not any(re.search(r"\d+\s*%|\b\d+ (?:users|customers|hours|days|projects)\b", text, re.I)
                   for _, text in proof):
            gaps.append("Add a verifiable outcome or scale if one is available.")
        if exact and len(exact[1]) == 1:
            gaps.append("Identify a specific responsibility and a work sample you may share.")
        result.append({"title": title, "origin": origin, "evidence": [s for _, s in proof],
                       "source_lines": [n for n, _ in proof], "transferable": labels,
                       "focus": focus, "gaps": gaps})
    return result


def _timeline(groups, skills):
    entries = []
    for section, records in groups.items():
        for i, record in enumerate(records):
            entries.append({"section": section, "index": i, "dates": record["dates"],
                            "source_lines": record["source_lines"], "evidence": record["evidence"]})
    for i, (_, (number, text)) in enumerate(skills):
        entries.append({"section": "skills", "index": i, "dates": "",
                        "source_lines": [number], "evidence": [text]})
    return sorted(entries, key=lambda item: item["source_lines"][0])


def build(text: str, *, roles=(), context=None) -> dict:
    """Extract document facts first, then suggest roles without asserting employment."""
    targets = _targets(roles)
    sources = research.vetted(context)
    lines = list(_lines(text))
    groups = _history(lines)
    skills, signals, mentions = _collect(lines, targets, groups)
    profiles = _roles(targets, groups["work"], skills, signals, mentions)
    focus = [role["focus"][0] for role in profiles]
    gaps = list(dict.fromkeys(gap for role in profiles for gap in role["gaps"]))
    if not profiles:
        gaps.append("Supply a target role or add an explicit position title to the CV.")
    if not groups["work"] or any(not all((r["title"], r["company"], r["dates"])) for r in groups["work"]):
        gaps.append("Check each employer, job title and date range against your records.")
    target = profiles[0]["title"] if profiles else "your target role"
    profile = {
        "schema_version": 1, **groups, "skills": [term for term, _ in skills],
        "timeline": _timeline(groups, skills), "roles": profiles,
        "transferable": list(signals), "focus": focus, "gaps": gaps,
        "transferable_evidence": [
            {"skill": label, "source_lines": [number], "evidence": [quote]}
            for label, (number, quote) in signals.items()
        ],
        "linkedin": [
            f"Tailor the About section to {target} with a verified example of your contribution.",
            "Check the dates and exact titles in Experience. Add a measurable result where supported.",
        ],
        "github": [
            f"Pin a public sample relevant to {target} using fictional data and no employer material.",
            "Document the problem, your part, how to reproduce the example and how to check the result.",
        ],
        "context": sources,
    }
    profile.update(derived(profile))
    return profile


def derived(profile):
    """Resolve complete saved headings in role order, without reinterpreting evidence."""
    titles = dict.fromkeys(title for role in profile["roles"]
                           for title in resume.resolve_title(role["title"]) if title in resume.ROLE_TITLES)
    return dict(search_titles=list(titles)[:resume.MAX_SEARCH_TITLES], research_plan=research.plan(profile))


def queries(profile: dict) -> list[str]:
    """Return at most twelve reviewable public queries. Do not send them."""
    return research.queries(profile)


def _check_directory(path):
    """Reject links and Windows junctions, including in ancestor components."""
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Use a local directory without links.")
    return info


def _local_path(folder):
    if ".." in folder.parts or folder.drive.startswith("\\\\"):
        raise ValueError("Use a direct local profile directory.")
    path = folder.absolute()
    # macOS exposes the system temporary roots under two spellings. Select
    # the physical one before walking the caller's directory components.
    if (sys.platform == "darwin" and len(path.parts) > 1 and path.parts[1] in ("tmp", "var")
            and os.readlink("/" + path.parts[1]) == "private/" + path.parts[1]):
        path = Path("/private", *path.parts[1:])
    return path


@contextmanager
def _directory(folder):
    path = _local_path(folder)
    if os.name == "nt":
        yield path, None, _check_directory(path)
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:]:
            old, fd = fd, os.open(component, flags, dir_fd=fd)
            os.close(old)
        yield path, fd, os.fstat(fd)
    finally:
        os.close(fd)


@contextmanager
def _locked(folder, *, verify=None):
    """Lock the directory, which survives replacement of the snapshot."""
    with _directory(folder) as location:
        path, directory, _ = location
        if verify is not None:
            verify(location)
        if directory is not None:
            import fcntl
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield location
        else:
            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_TEMPORARY
            fd = os.open(path / ".dna.lock", flags)
            try:
                yield location
            finally:
                os.close(fd)


class PublishedUnsynced(OSError):
    """The new snapshot is visible, but its directory sync failed."""


def save(folder: Path, profile: dict, *, locked=None, check=None) -> Path:
    """Publish a complete snapshot. A refresh holds _locked from read to commit
    and supplies a check of the original contents immediately before replacement.
    """
    if not isinstance(profile, dict):
        raise ValueError("Supply a structured profile.")
    payload = json.dumps(profile, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8") + b"\n"
    folder = Path(folder)
    with (_locked(folder) if locked is None else nullcontext(locked)) as (path, directory, original):
        if locked is not None and (path != folder or check is None):
            raise ValueError
        base = path if directory is None else Path(".")
        name = base / "dna.json"
        temp = base / (".dna-" + secrets.token_hex(16) + ".tmp")

        def check_destination():
            if not os.path.samestat(original, _check_directory(path)):
                raise ValueError("The profile directory changed.")
            try:
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("Use a regular profile file without links.")

        check_destination()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if directory is None:
            from . import reports
            fd = reports._private(str(temp), flags)
        else:
            fd = os.open(temp, flags, 0o600, dir_fd=directory)
        owned = os.fstat(fd)
        published = False
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            check_destination()
            staged = os.stat(temp, dir_fd=directory, follow_symlinks=False)
            if not os.path.samestat(owned, staged) or staged.st_nlink != 1 or staged.st_size != len(payload):
                raise ValueError("The temporary profile changed.")
            if check is not None:
                check(temp, payload)
            os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
            published = True
            if directory is not None:
                try:
                    os.fsync(directory)
                except OSError as exc:
                    raise PublishedUnsynced("Profile published but directory sync failed.") from exc
        finally:
            if not published:
                info = os.stat(temp, dir_fd=directory, follow_symlinks=False)
                if os.path.samestat(owned, info):
                    os.unlink(temp, dir_fd=directory)
    return folder / "dna.json"
