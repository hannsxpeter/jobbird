"""Local review notes for one inspection. Only the applicant makes decisions."""

from collections import Counter
import re

from . import forms, links, resume, workable
from .config import ENDPOINTS
from .forms import _LETTER
from .routes import _LETTER_VERB, _letter_lines


_TERMS = frozenset(resume._SKILL.values())
_KINDS = frozenset("contact resume cover_letter document portfolio screening consent demographic "
                   "work_authorization compensation other".split())
_LIMIT = 8
_PLACEHOLDER = re.compile(r"\[[^\[\]\n]{1,80}\]|\{[^{}\n]{1,80}\}|<[^<>\n]{1,80}>|"
                          r"\b(?:todo|tbd|xxx|insert here)\b", re.I)


def _state(report, decision):
    if decision["status"] == "closed":
        return "stop", "This opening is closed."
    if decision["constraints"] == "conflict":
        return "stop", "Resolve the conflicting requirement before continuing."
    if report["source"] != "public_board" or decision["status"] != "open" or report["errors"]:
        return "verify", "Verify the opening and its requirements on the employer's careers page."
    if decision["constraints"] != "clear":
        return "verify", decision["constraint_reason"] or "Check your eligibility first."
    link = report.get("link") or {}
    try:
        canonical = links.identify(link.get("url"))
    except ValueError:
        canonical = None
    if (canonical != link or link["kind"] != "job"
            or (link["provider"] not in ENDPOINTS and not workable.account(link["url"]))):
        return "verify", "Confirm the exact posting on the employer's careers page."
    return "review", "Check the deadline, instructions and final documents yourself."


def _mentions(skills, text):
    # Count original nonempty lines, including lines cleaned to an empty string.
    # Scan each line once for all terms and retain at most three pointers per term.
    matched = {term: [] for term in skills.get("matched", ()) if term in _TERMS}
    gaps = [term for term in skills.get("not_seen", ()) if term in _TERMS]
    pending = set(matched)
    if pending:
        lines = (line for line in text.splitlines() if line.strip())
        for number, line in enumerate(lines, 1):
            for term in resume.resume_skills(line):
                if term in pending:
                    matched[term].append(number)
                    if len(matched[term]) == 3:
                        pending.remove(term)
            if not pending:
                break
    gaps.extend(term for term, lines in matched.items() if not lines)
    return {term: lines for term, lines in matched.items() if lines}, gaps


def _form(questions):
    required = Counter()
    uploads, unspecified = [], []
    letter_signals = set()
    for question in questions:
        kind = question["kind"] if question["kind"] in _KINDS else "other"
        flag = question["required"]
        if kind == "cover_letter":
            letter_signals.add({True: "required", False: "optional", None: "unknown"}[flag])
        if flag is True:
            required[kind] += 1
            if "file" in question["types"] and kind not in uploads:
                uploads.append(kind)
        elif flag is None and kind not in unspecified:
            unspecified.append(kind)
    summary = {"available": bool(questions), "required": dict(required),
               "uploads": uploads, "unspecified": unspecified}
    return summary, letter_signals


_GUIDANCE = {
    "employer": "Check the employer name on the contract or employment record for this role.",
    "job_title": "Match the title to the offer or promotion letter for this period.",
    "duties": "Use one documented example of your own work and check any figures.",
    "current_job": "Confirm whether this role is current before deciding how to handle the end date.",
    "employment_dates": "Compare the first and last months with employment records. Check overlaps.",
    "start_date": "Check the first working month and year against the employment record.",
    "end_date": "Check the last working month and year. Never invent an end date for a current role.",
    "location": "Check the location for this entry against the original record.",
    "institution": "Use the school name on the transcript for this program.",
    "degree": "Check the exact degree and completion status on the transcript or diploma.",
    "major": "Check the program and major on the transcript. Keep minors separate.",
    "graduation_date": "Check the award date on the diploma. Distinguish expected and awarded dates.",
    "attendance_dates": "Use the transcript to verify attendance dates separately from graduation.",
    "gpa": "Check the original grade and scale on the transcript. Avoid guessing a conversion.",
    "name": "Check whether the form asks for your legal or preferred name.",
    "email": "Verify the address and that you can receive replies.",
    "phone": "Check the number and country code against your current contact details.",
    "address": "Check which location the question asks for before sharing an address.",
    "resume": "Preview the intended resume and check its version and file format.",
    "cover_letter": "Check the posting and form instructions before including a letter.",
    "document": "Confirm the requested document, format and any information you should redact.",
    "portfolio": "Check the intended link, sharing permissions and rights to share the work.",
    "screening": "Read the full question and support your own answer with a verifiable example.",
    "work_authorization": "Check the jurisdiction, dates and sponsorship wording against your own records.",
    "compensation": "Decide your own range after checking currency, period and base versus total pay.",
    "demographic": "Read the disclosure options and decide what you want to share.",
    "consent": "Read the terms and decide personally. A recorded answer does not establish consent.",
    "certification": "Check the exact credential, issuer and expiry or review the attestation yourself.",
    "sensitive": "Verify the request and decide personally. Keep sensitive details out of this checklist.",
    "unknown": "Check the original wording, choices and conditions yourself. Do not guess.",
}
_STUDY_DATES = {
    "start_date": "Check the first month and year of attendance on the transcript.",
    "end_date": "Check the last month of attendance on the transcript, including any ongoing study.",
}


def form_guide(questions):
    """Index each supplied field once, in first-seen page and group order."""
    pages, groups = {}, {}
    guide = {"missing_required": [], "changed": [], "unknown_fields": [], "manual": []}
    for number, page, section, repeat, name, q in forms.guide_fields(questions):
        if page not in pages:
            pages[page] = dict(page=page, answered=0, missing=0, unknown=0, groups=[])
        key = page, section, repeat
        if key not in groups:
            groups[key] = []
            pages[page]["groups"].append(dict(section=section, repeat=repeat, fields=groups[key]))
        answer = {True: "answered", False: "missing", None: "unknown"}[q.get("answered")]
        pages[page][answer] += 1
        requirement = {True: "required", False: "optional", None: "unspecified"}[q["required"]]
        if requirement == "required" and answer == "missing":
            guide["missing_required"].append(number)
        if q.get("changed"):
            guide["changed"].append(number)
        if name == "unknown":
            guide["unknown_fields"].append(number)
        manual = (section in ("personal_decisions", "review", "screening")
                  or requirement == "unspecified" or q.get("changed") is True)
        if manual:
            guide["manual"].append(number)
        guidance = _GUIDANCE[name]
        if section == "education":
            guidance = _STUDY_DATES.get(name, guidance)
        groups[key].append(dict(number=number, field=name, requirement=requirement, answer=answer,
                                changed=q.get("changed"), manual=manual, guidance=guidance))
    return dict(guide, pages=list(pages.values()))


def _guide_checks(guide, count):
    for key, action in (("missing_required", "Missing required answers"),
                        ("changed", "Recheck changed fields"), ("manual", "Review personally")):
        numbers = guide[key]
        if (not isinstance(numbers, list) or len(numbers) > count
                or any(type(n) is not int or not 1 <= n <= count for n in numbers)):
            raise ValueError("Invalid form metadata.")
        if numbers:
            yield action + " | " + ", ".join(map(str, numbers))


# Match short, explicit directions. A mention alone says nothing about obligation.
_REQUEST = (rf"{_LETTER_VERB} "
            r"(?:(?:your |a )?(?:resume|cv) and )?(?:a |your )?(?:short |brief )?" + _LETTER)
_DIRECTIONS = {
    "omit": rf"(?:do not|don't|never) {_REQUEST}|{_LETTER} (?:is |are )?not accepted|no {_LETTER} please",
    "optional": (rf"(?:a )?{_LETTER} (?:is |are )?(?:optional|not required|not needed)|"
                 rf"no {_LETTER} (?:is |are )?(?:required|needed)|(?:you )?(?:may|can) {_REQUEST}|"
                 rf"(?:an )?optional {_LETTER}"),
    "required": (rf"(?:a )?{_LETTER} (?:is |are )?(?:required|mandatory)|"
                 rf"(?:(?:you |applicants )?must )?{_REQUEST}|we require a {_LETTER}"),
}


def _directions(text):
    if len(text) > 100000:
        yield "unknown"
        return
    for part in re.split(r"[.!;\n]", _letter_lines(text)):
        part = " ".join(part.split()).replace(": ", " ").replace("(", "").replace(")", "")
        if not re.search(rf"\b{_LETTER}\b", part):
            continue
        part = part.removeprefix("to apply, ").removeprefix("please ")
        part = part.removesuffix(" with your resume").removesuffix(" with your application")
        for name, pattern in _DIRECTIONS.items():
            if re.fullmatch(pattern, part):
                yield name
                break
        else:
            yield "unknown"


def _letter(form_signals, posting, text, bio, gaps):
    signals = form_signals | set(_directions(posting))
    terms = set(resume.resume_skills(text)) if text else set()
    return {
        "requirement": next(iter(signals)) if signals in ({"required"}, {"optional"}) else "unknown",
        "do_not_include": "omit" in signals, "conflict": len(signals - {"unknown"}) > 1,
        "supplied": bool(text), "verify_terms": [term for term in gaps if term in terms][:_LIMIT],
        "placeholders": bool(text and _PLACEHOLDER.search(text)),
        "duplicates_resume": bool(text and text.casefold().split() == bio.casefold().split()),
    }


def _checks(form, letter):
    if not form["available"] or form["unspecified"]:
        yield "Check the form for required fields and any extra steps."
    if "screening" in form["required"]:
        yield "Check each screening question against your records."
    if "consent" in form["required"]:
        yield "Read each consent and decide what you agree to."
    if form["uploads"]:
        yield "Check file formats and preview the selected uploads."
    if letter["conflict"]:
        yield "Cover letter instructions conflict. Check the original directions first."
    elif letter["do_not_include"]:
        yield "Do not include a cover letter."
    elif letter["requirement"] == "unknown":
        yield "Check whether the employer wants a cover letter."
    elif letter["requirement"] == "required" and not letter["supplied"]:
        yield "Prepare the required cover letter and check the length limit."
    if letter["placeholders"]:
        yield "Check for leftover placeholders and verify the names."
    if letter["duplicates_resume"]:
        yield "The letter repeats the resume. Check that you selected the correct file."
    if letter["verify_terms"]:
        yield "Verify letter-only references independently. They may describe the job."
    if letter["supplied"] and not letter["do_not_include"]:
        yield "Explain why the work interests you and give one specific example."


def prepare(report, resume_text, *, letter_text=None, job_text=None):
    """Prepare a bounded checklist from inspect_job and the same local inputs."""
    if not isinstance(resume_text, str) or len(resume_text) > resume._MAX_TEXT or not resume_text.strip():
        raise ValueError("Supply readable resume text within the resume limit.")
    if letter_text is not None and (not isinstance(letter_text, str) or len(letter_text) > 100000
                                    or not letter_text.strip()):
        raise ValueError("Use 1 to 100000 characters of cover letter text.")
    decision = report["decision"]
    state, step = _state(report, decision)
    mentions, gaps = _mentions(report["skills"] or {}, resume_text)
    questions = report["form"]["questions"]
    form, form_signals = _form(questions)
    letter = _letter(form_signals, job_text or "", letter_text, resume_text, gaps)
    checks = [step]
    if state != "stop":
        if mentions:
            checks.append("Read each mention in context. A keyword alone cannot show experience.")
        if gaps:
            checks.append("Check which gaps matter. Add an example only if you can support it.")
        checks.append("Match a core duty to what you did and the result. Verify dates and figures.")
        if "guide" in report["form"]:
            checks.extend(_guide_checks(report["form"]["guide"], len(questions)))
        checks.extend(_checks(form, letter))
    result = {
        "state": state, "priority": decision["priority"], "effort": decision["effort"],
        "minutes": decision["minutes"], "mentions": dict(list(mentions.items())[:_LIMIT]),
        "gaps": gaps[:_LIMIT], "more_terms": max(len(mentions), len(gaps)) > _LIMIT,
        "form": form, "letter": letter, "checks": checks,
    }
    if state == "review":
        result["application_page"] = report["link"]["url"]
    return result


def describe(preparation):
    """Render the same notes without displaying private text or field labels."""
    data = preparation
    effort = data["effort"].replace("_", " ")
    if data["minutes"] is not None:
        effort += f" (about {data['minutes']} min)"
    lines = [f"Preparation | {data['state'].capitalize()}",
             f"Priority | {data['priority'].replace('_', ' ')} | Effort | {effort}", data["checks"][0]]
    if data["state"] == "stop":
        return lines
    if "application_page" in data:
        lines.append("Application page | " + data["application_page"])
    if data["mentions"]:
        lines.append("Resume mentions | First three nonempty line numbers per term")
        for term, numbers in data["mentions"].items():
            lines.append(f"  {term} | " + ", ".join(map(str, numbers)))
    form, letter = data["form"], data["letter"]
    if form["required"]:
        fields = [f"{kind.replace('_', ' ')} ({n})" for kind, n in form["required"].items()]
        lines.append("Required fields | " + ", ".join(fields))
    for title, values in (("Gaps to verify", data["gaps"]), ("Upload options", form["uploads"]),
                          ("Required status unclear", form["unspecified"]),
                          ("Letter only", letter["verify_terms"])):
        if values:
            lines.append(title + " | " + ", ".join(values).replace("_", " "))
    if data["more_terms"]:
        lines.append("Showing up to eight terms per list. Check the full posting.")
    if not letter["do_not_include"] and not letter["conflict"]:
        lines.append("Cover letter | " + letter["requirement"])
    return lines + data["checks"][1:]
