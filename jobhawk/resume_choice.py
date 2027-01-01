"""Select one enrolled source for a verified opening without combining claims."""

from dataclasses import dataclass
from hashlib import sha256
from itertools import groupby
from pathlib import PurePath
import re

from . import (apply, approval, ats, companies, dna, fit, platforms, preparation, priority,
               profile_match, resume, shortlist, suitability, tailor)


@dataclass(frozen=True, repr=False)
class Choice:
    entry: object
    job: dict
    file_check: dict
    summary: dict


_LIMIT = 128
_IDENTITY = ("company", "title", "location", "url")


def _entries(pool):
    # The loader owns filesystem checks. Bind each in-memory source to one
    # enrolled pin before using its text, including sources that rank last.
    entries, grant = pool.entries, pool.grant
    if (type(entries) is not tuple or not 1 <= len(entries) <= _LIMIT
            or type(grant) is not dict or grant.keys() != {"version", "root", "files"}
            or grant["version"] != "resumes-v1" or type(grant["root"]) is not str
            or type(grant["files"]) is not list or len(grant["files"]) != len(entries)
            or type(pool.skipped) is not int or pool.skipped < 0):
        raise ValueError
    root = PurePath(grant["root"])
    if not root.is_absolute() or ".." in root.parts:
        raise ValueError
    pins = {pin["path"]: pin for pin in grant["files"]}
    seen = set()
    for item in entries:
        key, pin, file = item.key, item.pin, item.attachment
        if (type(key) is not str or not re.fullmatch("R[0-9]{3}", key)
                or not 1 <= int(key[1:]) <= _LIMIT or key in seen
                or type(pin) is not dict or pin.keys() != {"path", "sha256"} or type(pin["path"]) is not str
                or pins.pop(pin["path"]) != pin or not re.fullmatch("[0-9a-f]{64}", pin["sha256"])
                or type(item.text) is not str or not 0 < len(item.text) <= resume._MAX_TEXT
                or type(file) is not dict or file.keys() != {"buffer", "name", "mimeType"}
                or type(file["buffer"]) is not bytes or not 0 < len(file["buffer"]) <= resume._MAX_FILE
                or file["mimeType"] != apply._TYPES[".docx"] or type(file["name"]) is not str):
            raise ValueError
        path = PurePath(pin["path"])
        if (not path.is_relative_to(root) or ".." in path.parts or path.name != file["name"]
                or path.suffix.lower() != ".docx"):
            raise ValueError
        seen.add(key)
        yield item


def _opening(job, body):
    decision = job["decision"]
    if (type(body) is not str or not 0 < len(body) <= ats._MAX_POSTING
            or not companies._account(job) or decision["constraints"] != "clear"
            or decision["route"] not in ("form", "email") or decision["fit"] not in priority._FIT
            or decision["priority"] != priority.classify("open", "clear", decision["fit"],
                                                         decision["route"], decision["minutes"])):
        raise ValueError
    step = platforms.handoff(job["provider"], decision)
    if job.get("application", step)["mode"] != step["mode"]:
        raise ValueError
    tailor._clean(body)
    return dict({field: job[field] for field in _IDENTITY}, status="open", description=body)


def _signals(text):
    # A skill such as SQL alone cannot also earn a transfer point.
    independent = resume._SKILLS.sub(" ", text)
    return {label for label, pattern in dna._SIGNALS.items() if pattern.search(independent)}


def _posting(match, title, body):
    profile_match._check(match)
    clean = fit._NOT_EXPERIENCE.sub("", resume._clean(body).replace("\u2019", "'"))
    duties, skills = fit._duties(clean), set(resume.skill_terms(clean))
    if (match.family != profile_match._family(title) or not match.duties
            or not match.duties <= duties or not match.skills <= skills
            or any(not dna._SIGNALS[label].search(clean) for label in match.signals)):
        raise ValueError
    # Use exactly the posting normalization from ats.assess for the cheap
    # missing-term veto. The full check still runs on each potential winner.
    terms = frozenset(resume.resume_skills(" ".join(body.split())))
    return duties, skills, _signals(clean), terms


def _work(text, duties):
    shared, work = set(), []
    for row in dna._lines(text):
        if row.section not in ("work", "projects", "volunteer"):
            continue
        line = resume._clean(row.body).replace("\u2019", "'")
        if suitability._UNSUPPORTED.search(line) or fit._NOT_EXPERIENCE.search(line):
            continue
        for clause in suitability._without_organizations(line):
            if evidence := fit._duties(clause):
                shared.update(evidence & duties)
                work.append(clause)
    return shared, "\n".join(work)


def _score(item, posting, match):
    duties, skills, signals, terms = posting
    shared, work = _work(item.text, duties)
    actions = {verb for verb, _ in shared}
    if len(actions) < 2 or len({subject for _, subject in shared}) < 2:
        return None
    tools = skills.intersection(resume.skill_terms(work))
    if not terms <= tools and not terms.issubset(resume.resume_skills(item.text)):
        return None
    cues = signals & _signals(work)
    aligned = shared & match.duties
    summary = dict(key=item.key, duties=len(aligned), skills=len(tools & match.skills),
                   signals=len(cues & match.signals))
    score = (len({verb for verb, _ in aligned}), len(actions), len(aligned), len(shared),
             summary["skills"], summary["signals"], len(tools), len(cues))
    return score, item, summary


def _qualified(job, text, body):
    screen = job["suitability"]
    if tailor._ready(screen):
        return job["decision"]["route"] != "email" or not screen["gaps"]
    # The runner owns guest enrollment and must still see the original hold.
    blockers = [(g["kind"], g["requirement"]) for g in screen["gaps"] if g["blocking"]]
    if (screen["ready"] is not False or blockers != [suitability._REVIEW]
            or job["provider"] == "lever" or job["decision"]["route"] != "form"
            or set(preparation._directions(body)) != {"required"}):
        return False
    remaining = apply._without_letter_request(body)
    return remaining != body and tailor._ready(suitability.assess(text, job["title"], remaining))


def _assess(item, summary, opening, original):
    job, = shortlist.rank(item.text, [opening])
    body, decision = opening["description"], job["decision"]
    if job["provider"] == "workday":
        platforms.verified_workday(decision, body)
    job["application"] = platforms.handoff(job["provider"], decision)
    if (any(job[key] != original[key] for key in (*_IDENTITY, "provider"))
            or decision["route"] != original["decision"]["route"]):
        raise ValueError
    if (decision["status"] != "open" or decision["constraints"] != "clear"
            or decision["fit"] != "strong" or decision["priority"] == "skip"
            or job["ats"]["status"] != "ready" or job["ats"]["missing"]
            or not _qualified(job, item.text, body)):
        return None
    if sha256(item.attachment["buffer"]).hexdigest() != item.pin["sha256"]:
        raise ValueError
    check = ats.assess(item.text, attachment=item.attachment)
    if (check["status"], check["fixes"]) not in (
            ("ready", []), ("review", ["Move table contents into normal paragraphs in reading order."])):
        return None
    return Choice(item, job, check, summary)


def _choose(pool, match, job, body):
    opening = _opening(job, body)
    posting = _posting(match, opening["title"], body)
    # Compare all enrolled sources locally. Run full screening only through
    # the first viable group, including every tie in that group.
    ranked = [row for item in _entries(pool) if (row := _score(item, posting, match))]
    ranked.sort(key=lambda row: row[0], reverse=True)
    for _, group in groupby(ranked, key=lambda row: row[0]):
        winner, best, tied = None, (), False
        for _, item, summary in group:
            choice = _assess(item, summary, opening, job)
            if choice is None:
                continue
            rank = (-len(choice.job["suitability"]["gaps"]), choice.file_check["status"] == "ready")
            if rank > best:
                winner, best, tied = choice, rank, False
            elif rank == best:
                if item.text != winner.entry.text:
                    tied = True
                elif item.key < winner.entry.key:
                    winner = choice
        if winner is not None:
            return None if tied else winner
    return None


def choose(pool, match, job, body) -> Choice | None:
    """Hold privately on inconsistent evidence, malformed input or an ambiguous match."""
    try:
        return _choose(pool, match, job, body)
    except Exception as error:
        approval._propagate_interrupt(error)
        return None
