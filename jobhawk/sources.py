"""Discover unverified public openings through the index without following links."""

import re
from time import sleep
from urllib.parse import parse_qsl, unquote, urlsplit

from . import boards, fit, links, resume, signals, webindex


PROVIDERS = ("web", *webindex.PROVIDER_SITES)
_PER_SOURCE = 8
_RANK_LIMIT = 50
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
_NOT_POSTING = re.compile(
    r"/all(?:[-_ ](?:jobs|positions|openings|vacancies))?(?:$|/|\.[a-z]+$)|"
    r"[/_. -](?:search(?:jobs)?|jobsearch|results|list|browse|blog|advice|tips|guides?|how-to)(?:$|[/_. -])"
)
_DIRECTORY = re.compile(
    r"(?:/(?:job|career|position|opening|listing|posting|index)|"
    r"[/_ -](?:jobs|careers|positions|openings|opportunities|vacancies|listings|postings))(?:\.[a-z]+)?$"
)
_DETAIL = re.compile(r"/(?:jobs?|careers?|positions?|openings?|opportunities|vacancies|listings?|postings?)/.")
_LIST_TITLE = re.compile(
    r"\b(?:job search|search results|(?:all|more|open|available|latest|find|search|\d+) jobs|"
    r"openings|vacancies|positions|job listings|salary guide|"
    r"resume (?:examples?|templates?)|career paths?)\b"
)
_SITE_SUFFIX = re.compile(r" (?:\||-) [a-z][\w .&'-]* jobs$")
_SEARCH_KEYS = {"q", "query", "search", "keyword", "keywords"}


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
        info = links.opening(url) if provider == "web" else links.identify(url)
    except ValueError:
        return None
    if provider == "web":
        # Apply the same board checks to the original route even when it came from the broad query.
        provider = info["provider"]
        if provider == "unknown":
            # Reject searches before the stripped URL could count as evidence for another row.
            params = parse_qsl(urlsplit(url).query, keep_blank_values=True)
            if "?" not in info["url"] and any(key.casefold() in _SEARCH_KEYS for key, _ in params):
                return None
            return info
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


def _individual(info, title, description, role):
    heading = title.casefold()
    if re.search(r"\bjobs\b", _SITE_SUFFIX.sub("", heading)):
        return False
    if any(pattern.search(heading) for pattern in (_LIST_TITLE, signals._ADVICE, signals._SEEKER, signals._SERVICES)):
        return False
    if info["provider"] != "unknown":
        return True
    parts = urlsplit(info["url"])
    path = unquote(parts.path).casefold().rstrip("/")
    if _NOT_POSTING.search(path):
        return False
    if parts.query:  # Only a single validated posting identifier survives links.opening.
        return True
    if not path or _DIRECTORY.search(path):
        return False
    return bool(_DETAIL.search(path) or signals._role(role, heading, post=False)
                or signals._role(role, description.casefold(), post=True))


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


def _merge(row, fragments, person):
    """Assess the cleaned title locally. Only approved headlines may appear in the output."""
    conflict_title = ""
    hidden_check = False
    parts = {}
    for title, headline, body in fragments:
        if fit.assess(person, title, body)["constraints"] == "conflict":
            row["constraints"] = "conflict"
            conflict_title = conflict_title or headline
        if title != headline:
            # Keep only vocabulary terms and a requirement flag from undisplayed text.
            parts.update(dict.fromkeys(resume.skill_terms(title)))
            hidden_check = hidden_check or fit.assess(None, title, "")["constraints"] == "check"
        for text in (headline, body):
            if text:
                parts[text] = None
    row["title"] = conflict_title or row["title"]
    # At most two queries can contribute ten 500 + 4096 character pairs
    # each. Separate them so a negation or a partial phrase cannot spill over.
    parts.pop(row["title"], None)
    row["description"] = ". ".join(parts)
    # An explicit override would replace any more specific reason found during ranking.
    if hidden_check and "constraints" not in row:
        if fit.assess(person, row["title"], row["description"])["constraints"] == "clear":
            row["constraints"] = "check"
        # Keep undisplayed text local. Only the generic check categories go to scout.
        evidence = ". ".join(text for title, _, body in fragments for text in (title, body) if text)
        combined = fit.assess(person, row["title"], evidence)
        if combined["constraints"] == "check":
            return combined["constraint_reason"]


def _openings(provider, rows, role, seen, closed, evidence):
    found = []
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
        if provider == "web" and not _individual(info, title, description, role):
            continue
        headline = _headline(info["provider"], row["title"], title, role)
        # A rejected heading can contribute evidence only if another hit admits this URL.
        evidence.setdefault(key, {})[title, headline, description] = None
        if not headline or key in seen or len(found) == _PER_SOURCE:
            continue
        company = info["slug"] or "Employer unverified"
        if provider == "web" and not info["slug"]:
            company = urlsplit(info["url"]).hostname
            # Drop whole subdomains to fit the shortlist label while preserving the domain suffix.
            while len(company) > 120:
                company = company.partition(".")[2]
        seen.add(key)
        found.append({
            "title": headline, "company": company, "url": info["url"],
            "description": description, "status": "unverified",
        })
    return found


def web_openings(rows: list[dict], role: str, *, person=None) -> list[dict]:
    """Validate and filter one supplied web query using scout's offline rules."""
    return find(role, hits={"web": rows}, person=person)["openings"]


def find(role: str, *, hits=None, person=None, _check_reasons=None, _closed=None, _active=None) -> dict:
    """Search once per provider. Supplying even an empty mapping stays offline."""
    if type(role) is not str or role not in resume.ROLE_TITLES:
        raise ValueError("Use a supported role.")
    if hits is not None:
        _validate(hits)
    coverage = {p: {"status": "skipped", "accepted": 0} for p in PROVIDERS}
    groups, errors = {}, []
    seen, closed = set(), set() if _closed is None else _closed
    evidence = {}
    for i, provider in enumerate(PROVIDERS):
        if hits is not None:
            if provider not in hits:
                continue
            rows = hits[provider]
        else:
            if i:
                sleep(7)  # Match the existing spacing on Exa's shared public service.
                if _active is not None and not _active():
                    break
            try:
                if provider == "web":
                    rows = webindex.lookup(role, "web")
                else:
                    rows = webindex.lookup_provider(role, provider)
            except webindex.RateLimited:
                coverage[provider]["status"] = "rate_limited"
                errors.append(f"Exa rate limit during {provider} search. Stopped public index requests.")
                break
            except (boards.BoardError, OSError):
                coverage[provider]["status"] = "failed"
                errors.append(f"Exa {provider} search failed.")
                continue
        groups[provider] = _openings(provider, rows, role, seen, closed, evidence)

    # Trim the largest groups first, keeping earlier sources ahead in a tie.
    for _ in range(len(seen) - _RANK_LIMIT):
        max(reversed(groups.values()), key=len).pop()
    openings = []
    for provider, accepted in groups.items():
        coverage[provider].update(status="ok", accepted=len(accepted))
        for row in accepted:
            key = row["url"].rstrip("/")
            if key in closed:
                row["status"] = "closed"
            reason = _merge(row, evidence[key], person)
            if reason and _check_reasons is not None:
                _check_reasons[row["url"]] = reason
        openings.extend(accepted)
    return {"openings": openings, "coverage": coverage, "errors": errors}
