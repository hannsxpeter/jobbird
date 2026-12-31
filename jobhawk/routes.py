"""Plan one candidate's application from public evidence. Never echo posting text."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import re


_FORMS = ("greenhouse", "lever", "ashby", "workable")
_PRIORITY = {"required": 0, "preferred": 1, "accepted": 2}
_NAMES = {"form": "Employer form", "easy_apply": "Easy Apply", "email": "Email application"}
_GUIDANCE = {
    "form": "Use the employer's application form.",
    "easy_apply": "Check the employer's listing and use Easy Apply.",
    "email": "Follow the employer's email instructions for applications.",
    "unknown": "Check the employer's application instructions.",
}


def level(minutes: int | None) -> str:
    """Use the inclusive planning bands in docs/decision-tree.md."""
    if minutes is None:
        return "unknown"
    for limit, name in ((5, "very_low"), (10, "low"), (20, "medium"), (44, "high")):
        if minutes <= limit:
            return name
    return "very_high"


def _result(route, minutes, reason):
    approach = _GUIDANCE[route]
    if route != "unknown" and minutes is None:
        approach += " Check all required steps before budgeting time."
    return {"route": route, "approach": approach, "effort": level(minutes),
            "minutes": minutes, "effort_reason": reason}


def _priority(preference, minutes):
    return _PRIORITY[preference], minutes is None, minutes or 0


_RESUME = r"(?:r[ée]sum[ée]s?|cv|curriculum vitae)"
_LETTER_VERB = r"(?:include|upload|attach|provide|submit|send)"
_LETTER_PHRASE = re.compile(
    r"\b(?:no\s+|"
    r"(?:(?:do\s+not|don't|never|not|may|can|must|please)(?:\s+(?:need|have)\s+to)?\s+|"
    rf"to[ \t]*\r?\n[ \t]*|^){_LETTER_VERB}\s+)?"
    rf"(?:(?:a|your)\s+)?(?:{_RESUME}\s+(?:and|or)\s+(?:(?:a|your)\s+)?)?"
    r"(?:(?:brief|short)\s+)?(?:cover(?:\s+|-)?letters?|letter\s+of\s+(?:interest|motivation))"
    r"(?:\s+(?:(?:is|are)\s+)?(?:not\s+)?(?:required|mandatory|optional|needed|accepted))?\b",
    re.M)


def _letter_lines(text):
    # Join only within a letter instruction. A heading ending in "submit"
    # must not swallow the separate instruction on the next line.
    text = text.casefold().replace("\u2019", "'")
    return _LETTER_PHRASE.sub(lambda match: " ".join(match[0].split()), text)


_EMAIL = re.compile(
    r"\b(?:apply (?:by|via|through) e-?mail(?:ing)?|"
    r"applications? (?:(?:must be |are )?(?:submitted|accepted) )?(?:by|via) e-?mail|"
    rf"e-?mail (?:us )?(?:(?:a|your|only|just) ){{0,2}}(?:{_RESUME}|application)|"
    rf"{_RESUME} (?:only )?(?:by|via) e-?mail|"
    rf"(?:send|submit) (?:your |a )?(?:{_RESUME}|application)"
    r"(?: and (?:a |your )?cover letter)? to @address|"
    r"to apply,? e-?mail @address|"
    r"(?:send|write) a (?:brief|short) e-?mail\b.{0,60}\bto apply|"
    r"to apply,? (?:send|write) a (?:brief|short) e-?mail|"
    r"e-?mail applications? (?:(?:are )?(?:accepted|required|preferred)|requires?|must)|"
    r"(?:brief|short) e-?mail (?:is )?accepted as (?:the |a )?(?:full |complete )?application)\b"
)
_FORM = re.compile(
    r"\b(?:(?:application|online|web|minute|min) form|apply online|"
    r"(?:complete|fill (?:out|in)|submit|use) (?:the |our |this |a )?form|"
    r"apply (?:via|through|using|on) (?:the |our )?(?:form|portal|careers? (?:page|site)))\b"
)
_NEGATIVE = re.compile(
    r"\b(?:no|not(?! shown)|never|without|optional|voluntary|unnecessary|closed|declined|"
    r"(?:may|can) (?:also )?(?:include|submit|provide|attach|upload|complete)|"
    r"if (?:desired|available)|\w+n['’]t)\b"
)
_HIDDEN = re.compile(
    r"\b(?:hidden|undisclosed|unseen|additional|remaining|more|further|conditional) "
    r"(?:required |mandatory |application |screening ){0,2}(?:steps?|fields?|questions?|pages?)\b|"
    r"\b(?:steps?|fields?|questions?|pages?)\b.{0,48}\b(?:hidden|undisclosed|not shown|"
    r"after (?:you )?(?:log ?in|sign ?in|registration|signing in))\b"
)
_CONTACT = re.compile(
    r"\b(?:accommodations?|inquiries|assistance|(?:for|with|have) (?:any |additional )?"
    r"(?:application )?questions?|e-?mail application questions?|questions? (?:about|regarding|to))\b"
)
_REQUIRED = re.compile(r"\b(?:must|required?|requires|mandatory)\b")
# Requiring a document or a time commitment does not mandate the method.
_REQUIRED_ROUTE = re.compile(
    r"\b(?:(?:must|required to|require (?:all )?applicants to) (?:also )?"
    r"(?:apply|complete|use|fill|e-?mail|be submitted(?! with\b)|"
    rf"(?:send|submit) (?:your |a |the )?(?:{_RESUME}|application|form))|"
    r"(?:form|online|easy apply|e-?mail(?: applications?)?) (?:is |are )?(?:required|mandatory)|"
    r"(?:mandatory|required) (?:application form|online form|easy apply|e-?mail application)|"
    r"apply only|only via|only by|form only|(?:by|via) e-?mail only)\b"
)
_REQUEST = re.compile(
    r"\b(?:include|upload|submit|send|e-?mail|attach|provide|complete|take|answer|write|prepare|"
    r"create|fill out|apply)\b"
)
_DUTIES = re.compile(
    r"\b(?:experience (?:with|in)|risk assessment|patient assessment|"
    r"(?:client|investment|product) portfolio|portfolio (?:reports?|management))\b"
)
_TASKS = {
    "assessment": re.compile(r"\b(?:assessment|coding (?:test|challenge)|"
                             r"take[- ]home (?:test|assignment))\b"),
    "new sample": re.compile(r"\b(?:new|original|custom|create|write|prepare|produce)\b"
                             r".{0,40}\b(?:sample|portfolio piece)\b"),
    "cover letter": re.compile(r"\b(?:cover[ -]?letter|letter of (?:interest|motivation))\b"),
    "work history": re.compile(r"\b(?:full|detailed|complete) (?:work|employment) history\b"),
    "portfolio": re.compile(r"\bportfolio\b(?! (?:sample|piece))"),
    "written answer": re.compile(r"\b(?:essay|written (?:answers?|responses?|questions?)|"
                                 r"describe|explain|tell us)\b"),
    "short answer": re.compile(r"\bscreening questions?\b"),
}
_COUNTS = {"two": 2, "three": 3, "four": 4, "five": 5, "several": 3}
_TIME = re.compile(
    r"\b(?:(\d{1,3}) *(?:-|\u2013|to) *)?(\d{1,3})[ -]?(minutes?|mins?|hours?|hrs?)\b"
)
_TIME_PREFIX = (
    r"(?: (?:usually |should |will )?(?:takes?|in|lasts?|requires?))?[: (]*"
    r"(?:(?:about|around|approximately|just|only|up to) )?$"
)
_APPLY_BEFORE = re.compile(
    r"\b(?:application(?: form| process| time)?|applying|apply(?: online)?|form)" + _TIME_PREFIX
)
_APPLY_AFTER = re.compile(
    r" (?:to apply|to complete (?:the |our )?application|(?:online )?(?:form|application))\b"
)
_TEST_BEFORE = re.compile(r"\b(?:assessment|test|challenge|assignment)" + _TIME_PREFIX)
_TEST_AFTER = re.compile(r" (?:\w+ ){0,2}(?:assessment|test|challenge|assignment)\b")


def _times(text):
    """Bind each duration to nearby words naming the work."""
    for match in _TIME.finditer(text):
        before = text[max(0, match.start() - 80):match.start()]
        after = text[match.end():match.end() + 60]
        multiplier = 60 if match[3].startswith("h") else 1
        low, high = int(match[1] or match[2]) * multiplier, int(match[2]) * multiplier
        if before.endswith("up to "):
            low = 1
        if low <= 0 or low > high:
            continue
        if _TEST_AFTER.match(after) or _TEST_BEFORE.search(before):
            yield "assessment", (low, high)
        elif _APPLY_BEFORE.search(before) or _APPLY_AFTER.match(after):
            form = re.search(r"\bform\b.{0,36}$", before) or re.match(
                r" (?:online |application )?form\b", after)
            yield "form" if form else "application", (low, high)


# A ready resume and contact details share a five-minute setup. These are
# incremental planning allowances, not measurements of a particular platform.
_COST = {"resume": 0, "short answer": 2, "brief email": 3, "portfolio": 2,
         "written answer": 8, "work history": 20, "cover letter": 20,
         "new sample": 45, "assessment": 45}


@dataclass
class _Evidence:
    preference: str = "accepted"
    steps: Counter = field(default_factory=Counter)
    totals: set = field(default_factory=set)
    assessments: list = field(default_factory=list)
    hidden: bool = False


def _routes(text):
    if _EMAIL.search(text) and not _CONTACT.search(text):
        yield "email"
    if re.search(r"\beasy apply\b", text):
        yield "easy_apply"
    if _FORM.search(text):
        yield "form"


def _record_work(part, data):
    # Repeated prose is evidence of the same step, not another question.
    for task, pattern in _TASKS.items():
        if pattern.search(part):
            number = 1
            if task.endswith("answer"):
                count = re.search(r"\b(two|three|four|five|several|[1-9]) (?:written|screening)\b", part)
                if count:
                    number = int(_COUNTS.get(count[1], count[1]))
            data.steps[task] = max(data.steps[task], number)


def _clauses(text):
    for clause in re.split(r"[.!?;\n]+|\bbut\b|"
                           r"\band (?=(?:you )?(?:may|can) )|"
                           r"(?:,| and|\() *(?=(?:an? )?(?:optional|no|not)\b)", text):
        choices = re.split(rf"\bor (?=(?:e-?mail|apply|use|complete|send (?:your |a )?{_RESUME}) )",
                           clause)
        for choice in choices:
            part = " ".join(choice.split())
            if part and not _NEGATIVE.search(part):
                yield part, len(choices) > 1


def _posting(description):
    # Keep route-specific work separate. Unqualified requirements apply to all.
    evidence = defaultdict(_Evidence)
    text = re.sub(r"(?<!\S)[^@\s]+@[\w.-]+\b", "@address", _letter_lines(description))
    for part, alternative in _clauses(text):
        methods = list(_routes(part))
        route = methods[0] if methods else None
        data = evidence[route]
        if not alternative and _REQUIRED_ROUTE.search(part):
            for method in methods:
                evidence[method].preference = "required"
        elif data.preference == "accepted" and re.search(r"\bprefer(?:red)?\b", part):
            data.preference = "preferred"
        if _HIDDEN.search(part) and not _CONTACT.search(part):
            data.hidden = True
        if re.search(rf"\b{_RESUME}\b", part) and (
                route == "email" or re.search(r"\b(?:only|just|all you need)\b", part)):
            data.steps["resume"] = 1
        if route == "email" and re.search(r"\b(?:brief|short) e-?mail\b", part):
            data.steps["brief email"] = 1

        if (_REQUIRED.search(part) or _REQUEST.search(part)) and not _DUTIES.search(part):
            _record_work(part, data)
        for task, duration in _times(part):
            if task != "assessment":
                data.totals.add((task, *duration))
            elif "assessment" in data.steps:
                data.assessments.append(duration)
    return evidence


def _form(questions):
    data = _Evidence()
    for q in questions:
        if q["required"] is False:
            continue
        label = q["label"].casefold()
        if q["required"] is None or _HIDDEN.search(label):
            data.hidden = True
            break
        # An upload and a paste box may be two ways to answer one question.
        kind = q["kind"]
        if kind in ("resume", "contact"):
            task = "resume"
        elif kind == "cover_letter":
            task = "cover letter"
        else:
            default = ("portfolio" if kind == "portfolio" else
                       "written answer" if q["types"] == ["textarea"] else "short answer")
            # Only the form's classified letter field can require a letter.
            task = next((key for key, pattern in _TASKS.items()
                         if key != "cover letter" and pattern.search(label)), default)
        data.steps[task] += 1
        if task == "assessment":
            data.assessments.extend(span for name, span in _times(label) if name == "assessment")
    return data


def _estimate(common, chosen, form):
    if common.hidden or chosen.hidden or form.hidden:
        return None, "Check hidden steps or unspecified requirements."
    totals = common.totals | chosen.totals
    if len(totals) > 1:
        return None, "Check conflicting application times."

    # A form duration covers its fields, but excludes separate preparation.
    steps = common.steps | chosen.steps | form.steps
    if not totals and not steps:
        return None, "Required work or application time is unclear."
    if totals:
        kind, low, high = next(iter(totals))
        if kind == "form":
            steps = Counter({key: steps[key] for key in ("assessment", "new sample", "cover letter")
                             if steps[key]})
        if kind == "application" or not steps:
            if low <= 10 < high:
                return None, "Posted times span the 10 min cutoff."
            return high, f"Posted application time of {high} min."
        basis = f"{high} min form"
    else:
        low = high = 5
        basis = "resume and contact details"

    # Preserve equal-duration assessments on distinct form rows. A duplicate
    # description of one of those assessments adds no time.
    posted = set(common.assessments + chosen.assessments)
    assessments = form.assessments + list(posted.difference(form.assessments))
    if len(assessments) > steps["assessment"]:
        return None, "Check the stated assessment times."
    extras = []
    for task, count in steps.items():
        if task == "resume":
            continue
        minimum = maximum = _COST[task] * count
        if task == "assessment" and assessments:
            for start, end in assessments:
                minimum += start - _COST[task]
                maximum += end - _COST[task]
            task = f"{maximum} min assessment" if count == 1 else task
        low += minimum
        high += maximum
        extras.append(task if count == 1 else f"{count} x {task}")
    if low <= 10 < high:
        return None, "Estimated total spans the 10 min cutoff."
    if extras:
        basis += " plus " + ", ".join(extras)
    return high, f"Allow {high} min for {basis}."


def recommend(description: str, *, provider: str, questions: list[dict] | None = None,
              options: list[dict] | None = None) -> dict:
    """Compare accepted routes. Supplied options already describe the complete route."""
    if options is not None:
        if not options:
            return _result("unknown", None, "No accepted route supplied.")
        best = min(options, key=lambda row: _priority(row["preference"], row["minutes"]))
        route, minutes = best["kind"], best["minutes"]
        total = "Total time unknown." if minutes is None else f"Supplied total of {minutes} min."
        return _result(route, minutes, f"{_NAMES[route]} {best['preference']}. {total}")

    # Same input budget as offline review. A prefix may omit a required step.
    questions = questions or []
    fallback = "form" if provider in _FORMS or questions else "unknown"
    if len(description) > 100000:
        return _result(fallback, None, "Posting exceeds the review limit. Check the full instructions.")
    evidence = _posting(description)
    common = evidence.pop(None, _Evidence())
    if not evidence or (questions and evidence.keys() == {"email"}):
        if fallback == "unknown":
            return _result("unknown", None, "No accepted application route identified.")
        evidence[fallback] = _Evidence()
    form = _form(questions)
    required = [route for route, data in evidence.items() if data.preference == "required"]
    if len(required) > 1:
        # Only a posted overall duration can cover multiple mandatory methods.
        minutes, reason = None, "Total time unknown."
        if (any(kind == "application" for kind, *_ in common.totals)
                and not any(evidence[r].hidden or evidence[r].totals for r in required)):
            minutes, reason = _estimate(common, _Evidence(), form)
        methods = " and ".join(_NAMES[r].lower() for r in required)
        count = "both" if len(required) == 2 else "all"
        return _result("unknown", minutes, f"Check {count} required steps ({methods}). {reason}")
    results = []
    for route, data in evidence.items():
        minutes, reason = _estimate(common, data, _Evidence() if route == "email" else form)
        results.append(_result(route, minutes, f"{_NAMES[route]} {data.preference}. {reason}"))
    return min(results, key=lambda r: _priority(evidence[r["route"]].preference, r["minutes"]))
