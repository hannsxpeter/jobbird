"""Offline interview rehearsal and skill evidence across displayed openings."""

from collections import Counter
import re

from . import ledger, links, resume, suitability


_BOXES = {10: (2, 4, 2, 1, 1), 20: (4, 7, 4, 3, 2), 45: (9, 16, 9, 6, 5)}
_TITLES = ("Practice questions", "STAR story", "Rehearse gaps", "Ask the employer", "Debrief")
_BAD_TEXT = "Supply readable resume text, a title and a posting within the text limits."
_BAD_REPORT = "Invalid coaching report."
_BAD_JOB = "Invalid opening data."
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")

# Optional gaps lose their underlying kind in assess(). Recover it from the
# fixed vocabulary so a preferred degree or licence never becomes a skill.
_TERMS = frozenset(resume._SKILL.values())
_KINDS = dict.fromkeys(_TERMS, "skill")
_KINDS.update(dict.fromkeys(suitability._EDUCATION, "education"))
_KINDS.update(dict.fromkeys((*suitability._CREDENTIALS, *suitability._NAMED), "credential"))
_KINDS.update({name + " experience": "experience" for name in _KINDS})
_KINDS.update({"Years of experience": "experience", "Role and duties": "fit",
               "Other requirements": "review", "Complete inputs": "review"})


def _evidence(data, error):
    """Read only bounded labels. Never trust supplied explanations or actions."""
    if type(data) is not dict:
        raise ValueError(error)
    matched, gaps = data.get("matched", []), data.get("gaps")
    if (type(matched) is not list or len(matched) > len(_TERMS)
            or any(type(s) is not str or len(s) > 80 or s not in _TERMS for s in matched)
            or type(gaps) is not list or len(gaps) > 512):
        raise ValueError(error)
    checked = []
    for gap in gaps:
        if type(gap) is not dict:
            raise ValueError(error)
        label, kind, blocking = gap.get("requirement"), gap.get("kind"), gap.get("blocking")
        if (type(label) is not str or len(label) > 80 or label not in _KINDS
                or type(kind) is not str or type(blocking) is not bool
                or (kind not in (_KINDS[label], "confirmed") if blocking else kind != "optional")):
            raise ValueError(error)
        checked.append(suitability._gap(label, kind if blocking else _KINDS[label], blocking))
    return list(matched), checked


_QUESTIONS = {
    "SQL": "Which SQL query could you walk through? How would you catch missing or duplicate rows?",
    "Python": "Which Python task could you explain? What test would catch a bad input?",
    "Excel": "Which Excel calculation could you explain? How would you check its result independently?",
    "Tableau": "How would you check whether a Tableau filter changes the conclusion?",
    "Power BI": "How would you check a Power BI measure against the source totals?",
}


def _plan(minutes, matched, gaps):
    limit = {10: 1, 20: 2, 45: 3}[minutes]
    skills = [name for name in matched if _KINDS[name] == "skill"]
    questions = [_QUESTIONS.get(name, f"What decision involving {name} could you explain? "
                                "Which alternative would you consider and why?")
                 for name in skills[:limit]]
    if not questions:
        questions.append("Which task in the role could you explain step by step? How would you check the work?")
    focus = f" involving {skills[0]}" if skills else " related to a core duty"
    story = [
        f"Choose a real example{focus} only if you can support it. Otherwise explain the limit.",
        "Situation | What problem mattered, to whom, and what made it difficult?",
        "Task | What outcome was needed? Which part was yours?",
        "Action | Explain one decision, the alternative and how you checked your work.",
        "Result | What changed? What record or feedback could verify it? Omit unsupported numbers.",
    ]
    if minutes == 45:
        story.append("Try a second example with a setback. What did you change after the first attempt?")
    ask = ["What would a successful first three months look like, and how would you measure it?"]
    rehearsal = []
    if gaps:
        rehearsal.append("Give an honest answer in two sentences. Say where your experience stops "
                         "and what you would try next. Label practice work clearly.")
        focus_gaps = sorted(gaps, key=lambda g: not g["blocking"])[:limit]
        for gap in focus_gaps:
            topic = "Check" if gap["blocking"] else "Optional"
            rehearsal.append(f"{topic} | {gap['requirement']} | What can you document? {gap['action']}")
        if minutes > 10:
            skill = next((g["requirement"] for g in focus_gaps if _KINDS[g["requirement"]] == "skill"), None)
            if skill:
                ask.append(f"How does the team use {skill}? What level would you expect on day one?")
            else:
                ask.append("Which responsibilities would I take on first, and what support is available?")
    else:
        rehearsal.append("Try a follow-up on the weakest part of the story. What remains uncertain?")
    debrief = ["Which answer lacked evidence? Remove any unsupported detail and rehearse that answer again."]
    sections = [{"title": title, "minutes": length, "prompts": prompts}
                for title, length, prompts in zip(_TITLES, _BOXES[minutes],
                                                   (questions, story, rehearsal, ask, debrief), strict=True)]
    return {"mode": "practice", "minutes": minutes, "matched": matched, "gaps": gaps, "sections": sections}


def practice(resume_text, title, description, *, minutes=20) -> dict:
    """Assess once within the same CV, title and posting limits as suitability."""
    if type(minutes) is not int or minutes not in _BOXES:
        raise ValueError("Use 10, 20 or 45 whole minutes.")
    for text, limit in ((resume_text, resume._MAX_TEXT), (title, 500), (description, 100000)):
        if type(text) is not str or len(text) > limit or not text.strip() or _CONTROL.search(text):
            raise ValueError(_BAD_TEXT)
    if not title.isprintable() or len(resume_text.casefold()) > resume._MAX_TEXT:
        raise ValueError(_BAD_TEXT)
    try:
        result = suitability.assess(resume_text, title, description)
    except ValueError:
        raise ValueError(_BAD_TEXT) from None
    return _plan(minutes, *_evidence(result, _BAD_REPORT))


def demo() -> dict:
    return practice("Data Analyst\nBuilt SQL dashboards for dispatchers. Analyzed late deliveries with Excel.",
                    "Data Analyst", "Build SQL dashboards and analyze delivery delays with Excel. "
                    "Required: Python. Preferred: Tableau.")


def render(report) -> str:
    """Rebuild from fixed labels so a modified prompt cannot reach the terminal."""
    minutes = report.get("minutes") if type(report) is dict else None
    if type(minutes) is not int or minutes not in _BOXES:
        raise ValueError(_BAD_REPORT)
    plan = _plan(minutes, *_evidence(report, _BAD_REPORT))
    if report != plan:
        raise ValueError(_BAD_REPORT)
    lines = [f"Interview practice | {minutes} min"]
    for section in plan["sections"]:
        lines.append(f"\n{section['title']} | {section['minutes']} min")
        lines.extend("  " + prompt for prompt in section["prompts"])
    return "\n".join(lines)


_DECISIONS = {
    "status": ("open", "closed", "unverified"),
    "constraints": ("clear", "check", "conflict"),
    "fit": ("strong", "moderate", "unknown", "weak"),
    "priority": ("quick_win", "worth_investing", "opportunistic", "verify_opening",
                 "check_constraints", "check_fit", "check_route", "check_effort", "skip_for_now", "skip"),
}
_BUCKETS = ("unverified", "eligible", "excluded", "closed")
_MAX_JOBS = 100


def _normalize_escape(match):
    """Decode only RFC 3986 unreserved bytes. Keep delimiters and percent signs escaped."""
    char = chr(int(match[1], 16))
    if char.isascii() and (char.isalnum() or char in "-._~"):
        return char
    return match[0].upper()


def _identity(info):
    """Return a grouping key and whether it identifies a comparable opening."""
    if info["id"]:
        number = info["id"]
        return (info["provider"], number.lstrip("0") if number.isdigit() else number), True
    if info["provider"] in ("workday", "workable"):
        # Use only the pure URL parser. Without a requisition we can count
        # displayed URLs for coverage but cannot distinguish localized copies.
        try:
            provider, number, company = ledger.identity(info["url"])
        except ValueError:
            return info["url"].rstrip("/"), False
        return (provider, number, company if provider == "workday" else ""), True
    url, sep, query = info["url"].partition("?")
    url = re.sub(r"%([0-9A-Fa-f]{2})", _normalize_escape, url)
    return url.rstrip("/") + sep + query, info["kind"] == "job" or info["provider"] == "unknown"


def _opening(job):
    if type(job) is not dict or type(job.get("url")) is not str:
        raise ValueError(_BAD_JOB)
    try:
        info = links.opening(job["url"])
    except ValueError:
        raise ValueError(_BAD_JOB) from None
    key, identified = _identity(info)
    decision = job.get("decision")
    if (type(decision) is not dict or any(type(decision.get(k)) is not str or decision[k] not in values
                                         for k, values in _DECISIONS.items())):
        raise ValueError(_BAD_JOB)
    if decision["status"] == "closed":
        return key, "closed", set()
    if decision["status"] == "unverified" or info["provider"] == "linkedin":
        return key, "unverified", set()
    if (not identified or decision["constraints"] != "clear" or decision["fit"] not in ("strong", "moderate")
            or decision["priority"] not in ("quick_win", "worth_investing", "opportunistic",
                                            "check_route", "check_effort")
            or job.get("suitability") is None):
        return key, "excluded", set()
    matched, gaps = _evidence(job["suitability"], _BAD_JOB)
    if any(g["requirement"] == "Complete inputs" for g in gaps):
        return key, "excluded", set()
    known = set(matched) | {g["requirement"] for g in gaps if g["kind"] == "confirmed"}
    missing = {g["requirement"] for g in gaps if g["kind"] == "skill"} - known
    optional = {g["requirement"] for g in gaps if g["kind"] == "optional"
                and _KINDS[g["requirement"]] == "skill"} - known - missing
    return key, "eligible", {(name, True) for name in missing} | {(name, False) for name in optional}


def _rows(counts):
    return [{"skill": name, "count": count, "action": suitability._gap(name, "skill")["action"]}
            for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
            if count >= 2]


def trends(jobs) -> dict:
    """Compare up to 100 displayed jobs without changing or rescoring any decision."""
    if type(jobs) is not list or len(jobs) > _MAX_JOBS:
        raise ValueError(_BAD_JOB)
    distinct = {}
    for job in jobs:
        key, bucket, gaps = _opening(job)
        if key in distinct:
            # Closure and exclusions veto an open copy. An unverified snippet
            # cannot supply evidence. Keep only gaps shared by open copies.
            previous, earlier = distinct[key]
            if _BUCKETS.index(previous) > _BUCKETS.index(bucket):
                continue
            if previous == bucket:
                gaps &= earlier
        distinct[key] = bucket, gaps
    totals = dict.fromkeys(_BUCKETS, 0)
    missing, optional = Counter(), Counter()
    for bucket, gaps in distinct.values():
        totals[bucket] += 1
        for name, blocking in gaps:
            (missing if blocking else optional)[name] += 1
    return {"mode": "trends", **totals, "duplicates": len(jobs) - len(distinct),
            "missing_evidence": _rows(missing), "optional_skills": _rows(optional)}


def render_trends(trends) -> str:
    if trends is None:
        return ""
    if type(trends) is not dict or trends.get("mode") != "trends":
        raise ValueError(_BAD_REPORT)
    fields = ("eligible", "unverified", "closed", "excluded", "duplicates")
    if (any(type(trends.get(k)) is not int or not 0 <= trends[k] <= _MAX_JOBS for k in fields)
            or sum(trends[k] for k in fields) > _MAX_JOBS):
        raise ValueError(_BAD_REPORT)
    lines = ["Skill trends | " + " | ".join(f"{trends[k]} {k}" for k in fields)]
    for field, heading in (("missing_evidence", "Missing evidence"), ("optional_skills", "Optional skills")):
        rows = trends.get(field)
        if type(rows) is not list or len(rows) > len(_TERMS):
            raise ValueError(_BAD_REPORT)
        counts = {}
        for row in rows:
            if (type(row) is not dict or type(row.get("skill")) is not str or len(row["skill"]) > 80
                    or _KINDS.get(row["skill"]) != "skill" or type(row.get("count")) is not int
                    or not 2 <= row["count"] <= trends["eligible"]):
                raise ValueError(_BAD_REPORT)
            counts[row["skill"]] = row["count"]
        checked = _rows(counts)
        if checked != rows:
            raise ValueError(_BAD_REPORT)
        if checked:
            lines.append(heading)
            for row in checked:
                lines.append(f"  {row['skill']} | {row['count']} of {trends['eligible']} | {row['action']}")
    if len(lines) == 1:
        lines.append("No repeated skill gaps across comparable open jobs.")
    return "\n".join(lines)
