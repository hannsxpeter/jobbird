"""Rank public opening evidence assembled by a person or a web-enabled assistant."""

import re
from urllib.parse import parse_qsl, urlsplit

from . import fit, forms, links, priority, resume, review, tiebreak


_REQUIRED = {"company", "title", "url"}
_KEYS = _REQUIRED | {"location", "description", "status", "constraints", "fields", "routes"}


def _opening_link(url):
    info = links.identify(url)
    if info["provider"] != "unknown":
        return info
    # Some employers publish multiple openings on the same path. Retain
    # only one numeric posting identifier, never the rest of the query.
    ids = [(key, value) for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
           if key.lower() in ("jobid", "job_id", "requisitionid", "requisition_id", "gh_jid")]
    if ids:
        key, value = ids[0]
        if len(ids) != 1 or not re.fullmatch(r"[0-9]{1,25}", value):
            raise ValueError("Use a public posting link with one numeric job ID or a unique path.")
        info["url"] = info["url"].partition("?")[0] + f"?{key}={value}"
    return info


def _label(value, limit, *, optional=False):
    if (not isinstance(value, str) or len(value) > limit or not value.isprintable()
            or (not optional and not value.strip())):
        raise ValueError("Use short plain-text company, title and location labels.")
    return value.strip()


def _options(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 3:
        raise ValueError("Supply one to three accepted routes.")
    found = {}
    for row in rows:
        if not isinstance(row, dict) or row.keys() - {"kind", "minutes", "preference"}:
            raise ValueError("Use only kind, preference and total minutes per route.")
        kind = row.get("kind")
        preference = row.get("preference", "accepted")
        minutes = row.get("minutes")
        if (kind not in ("form", "email", "easy_apply") or kind in found
                or preference not in ("accepted", "preferred", "required")
                or (minutes is not None and (type(minutes) is not int or not 1 <= minutes <= 1440))):
            raise ValueError("Check route type, preference and whole minutes from 1 to 1440.")
        found[kind] = {"kind": kind, "minutes": minutes, "preference": preference}
    if sum(r["preference"] == "required" for r in found.values()) > 1:
        raise ValueError("Count all mandatory steps as a single required route.")
    return list(found.values())


def _group_weights(jobs, weight):
    """Keep the original order when distinct priorities share a sort prefix."""
    if not weight:
        return {}
    labels = {}
    for job in jobs:
        decision = job["decision"]
        group = priority.key(decision)[:3]
        labels.setdefault(group, set()).add(decision["priority"])
    return {group: weight for group, priorities in labels.items()
            if len(priorities) == 1 and priorities.isdisjoint(("skip", "skip_for_now"))}


def _rank_key(job, weights):
    """Keep priority, fit and known time ahead of any effort tradeoff."""
    decision = job["decision"]
    group = priority.key(decision)[:3]
    weight = weights.get(group, 0)
    # Unverified openings can still have a known conflict.
    conflict = bool(weight) and decision["constraints"] == "conflict"
    return (group, conflict,
            tiebreak.key(decision["minutes"], job["score"], 0 if conflict else weight),
            job["company"].casefold(), job["title"].casefold())


def rank(resume_text, openings, *, weight=0):
    if not isinstance(openings, list) or not 1 <= len(openings) <= 50:
        raise ValueError("Supply between 1 and 50 public openings.")
    person = fit.profile(resume_text)
    terms = resume.resume_skills(resume_text)
    jobs = []
    urls = set()
    for row in openings:
        if not isinstance(row, dict) or not _REQUIRED <= row.keys() <= _KEYS:
            raise ValueError("Supply company, title, URL and only supported public evidence.")
        title = _label(row["title"], 500)
        company = _label(row["company"], 120)
        location = _label(row.get("location", ""), 500, optional=True)
        info = _opening_link(row["url"])
        if info["url"] in urls:
            raise ValueError("Combine routes for the same job in a single opening.")
        urls.add(info["url"])
        status = row.get("status", "unverified")
        constraints = row.get("constraints")
        description = row.get("description", "")
        if not isinstance(description, str) or len(description) > 100000:
            raise ValueError("Use up to 100000 characters of posting text per opening.")
        if (status not in ("open", "closed", "unverified")
                or constraints not in (None, "check", "clear", "conflict")):
            raise ValueError("Invalid opening status or constraint assessment.")
        if info["provider"] == "linkedin" and status == "open":
            status = "unverified"
        if "fields" in row and "routes" in row:
            raise ValueError("Choose visible form fields or complete route estimates.")
        questions = forms.from_labels(row["fields"]) if "fields" in row else None
        options = _options(row["routes"]) if "routes" in row else None
        skills = review.compare(title + "\n" + description, terms)
        decision = priority.evaluate(person, title, description, provider=info["provider"],
                                     location=location, status=status, constraints=constraints,
                                     skills=skills, questions=questions, options=options)
        jobs.append({"title": title, "company": company, "location": location, "url": info["url"],
                     "skills": skills, "decision": decision, "provider": info["provider"],
                     "score": len(skills["matched"]), "reasons": [decision["fit_reason"]]})
    weights = _group_weights(jobs, weight)
    jobs.sort(key=lambda j: (_rank_key(j, weights), j["url"]))
    return priority.numbered(jobs)
