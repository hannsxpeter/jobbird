"""Discover unverified openings on fixed public sites without following links."""

import re
from time import sleep
from urllib.parse import unquote, urlsplit

from . import boards, fit, links, resume, signals, webindex


PROVIDERS = tuple(webindex.PROVIDER_SITES)
_LIMITS = {"url": 2048, "title": 500, "snippet": 4096, "published": 64}
_QUERY = re.compile(r"(?:[?&#][\w.-]+|token)=", re.I)
_HIRING = re.compile(
    r"(?P<tag>(?:[|:!\u2013\u2014-] *)?[#\uff03]\w*hiring\w*|[|:!\u2013\u2014-] *we are hiring\b)"
    r"|\bhiring\b", re.I
)
_POSITION_END = re.compile(r"\b(?:for|in|at)\b|[|,:;!\u2013\u2014\u2022]| -")
_CONTACT = re.compile(r"\blinkedin\b|\d[\d\W_]{5,32}\d", re.I)
_WORKDAY = re.compile(
    r"(?:/[a-z]{2}-[A-Z]{2})?(?:/[\w.-]+)?/job/(?:[\w.,() -]+/)?(?=[^/]*[0-9])[\w.,() -]+/?"
)


def _validate(hits):
    if (type(hits) is not dict or len(hits) > len(PROVIDERS)
            or any(type(p) is not str or p not in PROVIDERS for p in hits)):
        raise ValueError("Supply search results by supported provider.")
    for rows in hits.values():
        if type(rows) is not list or len(rows) > webindex.MAX_RESULTS:
            raise ValueError("Supply up to 10 results per provider.")
        for row in rows:
            if (type(row) is not dict or len(row) > len(_LIMITS) or not {"title", "url"} <= row.keys()
                    or any(type(k) is not str or k not in _LIMITS or type(v) is not str or len(v) > _LIMITS[k]
                           for k, v in row.items())):
                raise ValueError("Supply a public URL, title and optional snippet and publication date.")


def _listing(provider, url):
    try:
        info = links.identify(url)
    except ValueError:
        return None
    if info["provider"] != provider or info["kind"] != "job":
        return None
    # The general link recognizer also handles search pages and broader manual routes.
    parts = urlsplit(url)
    if provider == "linkedin":
        if (not re.fullmatch(r"(?:(?:www|[a-z]{2})\.)?linkedin\.com", parts.hostname)
                or not parts.path.startswith("/jobs/view/")):
            return None
    elif provider == "workable":
        if (parts.hostname != "apply.workable.com"
                or not re.fullmatch(r"/[A-Za-z0-9][A-Za-z0-9_-]{0,99}/j/[A-Fa-f0-9]{1,64}/?", parts.path)):
            return None
    elif provider == "workday":
        if (not re.fullmatch(r"[a-z0-9-]+(?:\.wd[0-9]+)?\.myworkdayjobs\.com", parts.hostname)
                or not _WORKDAY.fullmatch(unquote(parts.path))):
            return None
    return info


def _text(row, field):
    text = signals._clean(row.get(field, ""), _LIMITS[field])
    return " ".join(word for word in text.split() if not _QUERY.search(word))


def _standalone_role(field):
    job = resume._TITLES.search(field)
    if (job and (not job.start() or resume._MODIFIERS.fullmatch(field[:job.start()]))
            and re.fullmatch(r"(?: (?:i{1,3}|iv|v|[1-9]))?", field[job.end():])):
        return resume._TITLE[job[0]]
    return None


def _headline(provider, raw, title, role):
    hiring = _HIRING.search(title)
    if provider != "linkedin" and not hiring and not _CONTACT.search(title):
        return title
    field = title.casefold()
    if hiring:
        after = _CONTACT.split(title[hiring.end():].casefold(), maxsplit=1)[0].rstrip(" +(")
        # A trailing tag qualifies only a standalone heading, never an employer name.
        if hiring["tag"] and not after.strip(" .!|"):
            field = title[:hiring.start()].casefold().strip()
        else:
            # A leading "for" introduces the position. Later clauses name employers or places.
            after = re.sub(r"^(?:for )?(?:an? )?", "", after.lstrip(" :!"))
            field = _POSITION_END.split(after, maxsplit=1)[0].strip(" .")
        # Validate the singular title while retaining the level and plurals for signals._role.
        position = re.sub(r"^entry[- ]level ", "", field)
        advertised = _standalone_role(position)
        if not advertised:
            advertised = _standalone_role(re.sub(r"s(?= of |\Z)", "", position, count=1))
        if advertised != role:
            return ""
    elif _standalone_role(field):
        # Plain role headings can differ from the search role or include a level.
        return title
    matched = signals._role(role, field, post=False)
    # Validate details against the original heading, before cleaning can hide unsafe text.
    return signals._job_headline(raw, matched) if matched else ""


def _openings(provider, rows, role):
    found = {}
    closed = set()
    for row in rows:
        info = _listing(provider, row["url"])
        if not info:
            continue
        key = info["url"].rstrip("/")
        title = _text(row, "title")
        description = _text(row, "snippet")
        # Even a duplicate without a usable headline can establish closure.
        if fit.assess(None, title, description)["closed"]:
            closed.add(key)
        if key in found:
            continue
        headline = _headline(provider, row["title"], title, role)
        if not headline:
            continue
        found[key] = {
            "title": headline, "company": info["slug"] or "Employer unverified", "url": info["url"],
            "description": description, "status": "unverified",
        }
    for key in closed:
        if key in found:
            found[key]["status"] = "closed"
    return list(found.values())[:8]


def find(role: str, *, hits=None) -> dict:
    """Search once per provider. Supplying even an empty mapping stays offline."""
    if type(role) is not str or role not in resume.ROLE_TITLES:
        raise ValueError("Use a supported role.")
    if hits is not None:
        _validate(hits)
    coverage = {p: {"status": "skipped", "accepted": 0} for p in PROVIDERS}
    openings, errors = [], []
    for i, provider in enumerate(PROVIDERS):
        if hits is not None:
            if provider not in hits:
                continue
            rows = hits[provider]
        else:
            if i:
                sleep(7)  # Match the existing spacing on Exa's shared public service.
            try:
                rows = webindex.lookup_provider(role, provider)
            except webindex.RateLimited:
                coverage[provider]["status"] = "rate_limited"
                errors.append(f"Exa rate limit during {provider} search. Stopped public index requests.")
                break
            except (boards.BoardError, OSError):
                coverage[provider]["status"] = "failed"
                errors.append(f"Exa {provider} search failed.")
                continue
        accepted = _openings(provider, rows, role)
        coverage[provider].update(status="ok", accepted=len(accepted))
        openings.extend(accepted)
    return {"openings": openings, "coverage": coverage, "errors": errors}
