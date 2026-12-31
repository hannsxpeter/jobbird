"""Recognize public posting links and build manual searches without opening URLs."""

import re
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlsplit

from . import alerts, boards
from .resume import ROLE_TITLES


_INVALID = "Use a public HTTPS URL."
_LINKEDIN = "https://www.linkedin.com"
_BOARDS = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}
_MANUAL = {
    "myworkdayjobs.com": ("workday", r"/job/[^/]+"),
    "smartrecruiters.com": ("smartrecruiters", r"^/[^/]+/[0-9]+"),
    "workable.com": ("workable", r"/(?:j|view|jobs)/[^/]+"),
    "icims.com": ("icims", r"/jobs/[0-9]+"),
}


def _result(provider, url, kind, slug="", number=""):
    # Canonicalization can lengthen a URL, for example by adding www.
    url = boards._link(url)
    if not url:
        raise ValueError(_INVALID)
    return {"provider": provider, "url": url, "slug": slug, "id": number, "kind": kind}


def _single(params, key):
    values = params.get(key, [])
    if len(values) != 1 or "/" in values[0]:
        raise ValueError(_INVALID)
    return values[0]


def _listing(host, path, query):
    provider = _BOARDS[host]
    if provider == "greenhouse":
        host = "job-boards.greenhouse.io"
        if path in ("/embed/job_app", "/embed/job_app/"):
            params = parse_qs(query, keep_blank_values=True)
            path = f"/{_single(params, 'for')}/jobs/{_single(params, 'token')}"
    else:
        path = re.sub(r"(?<!/)/(?:apply|application)/?$", "", path)

    # Keep the board slug and ID grammar identical to the alert resolver's.
    match = alerts._LINKS[provider].fullmatch(f"https://{host}{path}")
    if not match:
        raise ValueError(_INVALID)
    slug, number = match.groups()
    number = number.lower()
    prefix = "/jobs" if provider == "greenhouse" else ""
    return _result(provider, f"https://{host}/{slug}{prefix}/{number}", "job", slug, number)


def _linkedin(path, query):
    job = re.fullmatch(r"/jobs/view/(?:[\w-]+-)?([0-9]{1,25})/?", path)
    if job:
        return _result("linkedin", f"{_LINKEDIN}/jobs/view/{job[1]}/", "job", number=job[1])
    if re.fullmatch(r"/jobs/(?:search|collections(?:/[\w-]+)?)/?", path):
        number = _single(parse_qs(query, keep_blank_values=True), "currentJobId")
        if not re.fullmatch(r"[0-9]{1,25}", number):
            raise ValueError(_INVALID)
        return _result("linkedin", f"{_LINKEDIN}/jobs/view/{number}/", "job", number=number)

    if re.fullmatch(r"/posts/[\w-]+/?", path):
        # Select the last marker before validating its ID so a slug year cannot win.
        marker = re.match(r".*[/_-]activity-(.*)", path)
        activity = marker and re.match(r"([0-9]{1,25})(?:-|/|$)", marker[1])
        if not activity:
            return _result("linkedin", _LINKEDIN + quote(path), "post")
    else:
        activity = re.fullmatch(r"/feed/update/urn:li:activity:([0-9]{1,25})/?", path)
        if not activity:
            raise ValueError(_INVALID)
    url = f"{_LINKEDIN}/feed/update/urn:li:activity:{activity[1]}/"
    return _result("linkedin", url, "post", number=activity[1])


def identify(url: str) -> dict:
    """Return a clean public URL and local metadata. Only board jobs get slugs."""
    url = boards._link(url)
    if not url or re.search(r"%(?![0-9a-fA-F]{2})", url):
        raise ValueError(_INVALID)
    parts = urlsplit(url)
    host = parts.hostname
    try:
        decoded = unquote(url, errors="strict")
    except UnicodeError:
        raise ValueError(_INVALID) from None
    path = unquote(parts.path)
    if (not decoded.isprintable() or "\\" in decoded or re.search(r"%2[fF]", parts.path)
            or re.search(r"%(?:25)*(?:[01][0-9a-f]|7f|5c)", decoded, re.I)
            or {"..", "."}.intersection(path.split("/")) or len(host) > 253
            or host.endswith((".localhost", ".local", ".internal"))):
        raise ValueError(_INVALID)

    if host in _BOARDS:
        return _listing(host, parts.path, parts.query)
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return _linkedin(path, parts.query)

    clean = f"https://{host}{parts.path}"
    if host == "jobs.eu.lever.co":
        return _result("lever-eu", clean, "job" if "/" in path.strip("/") else "page")
    for domain, (provider, job_path) in _MANUAL.items():
        if host == domain or host.endswith("." + domain):
            return _result(provider, clean, "job" if re.search(job_path, path) else "page")
    job_ids = parse_qs(parts.query, keep_blank_values=True).get("gh_jid", [])
    if len(job_ids) == 1 and re.fullmatch(r"[0-9]{1,25}", job_ids[0]):
        clean += f"?gh_jid={job_ids[0]}"
    return _result("unknown", clean, "page")


_POSTING_KEYS = {"jobid", "job_id", "requisitionid", "requisition_id", "gh_jid", "jk"}
_DISCARD_KEYS = {
    "lang", "language", "locale", "hl", "culture",
    "source", "src", "ref", "referrer", "trk", "trackingid", "token", "gclid", "fbclid",
    "gh_src", "lever-source", "lever-origin",
}


def opening(url: str) -> dict:
    """Keep a unique public posting ID through discovery, comparison and review."""
    info = identify(url)
    if info["provider"] != "unknown":
        return info
    # An arbitrary query can identify the posting. Never merge different
    # vacancies under a generic URL just because the query was removed.
    parts = urlsplit(url)
    params = parse_qsl(parts.query, keep_blank_values=True)
    ids = [(key, value) for key, value in params if key.lower() in _POSTING_KEYS]
    viewjob = parts.path.rstrip("/") == "/viewjob"
    error = "Use a direct public posting link with a unique path or one supported job ID."
    if ids:
        key, value = ids[0]
        if len(ids) != 1:
            raise ValueError(error)
        if key.lower() == "jk":
            if key != "jk" or not viewjob or not re.fullmatch(r"[a-fA-F0-9]{6,32}", value):
                raise ValueError(error)
        elif not re.fullmatch(r"[0-9]{1,25}", value):
            raise ValueError(error)
        info["url"] = info["url"].partition("?")[0] + f"?{key}={value}"
    elif viewjob or any(key.lower() not in _DISCARD_KEYS and not key.lower().startswith("utm_")
                         for key, _ in params):
        raise ValueError(error)
    return info


def searches(titles: tuple[str, ...]) -> list[dict]:
    """Build manual LinkedIn searches for up to three distinct canonical roles."""
    results = []
    # Config inputs contain at most 64 phrases. Resume inference supplies at most three.
    for title in dict.fromkeys(titles[:64]):
        if title not in ROLE_TITLES:
            continue
        term = quote(title, safe="")
        results.append({
            "title": title,
            "jobs": f"{_LINKEDIN}/jobs/search/?keywords={term}",
            "posts": f"{_LINKEDIN}/search/results/content/?keywords=hiring%20{term}",
            "people": f"{_LINKEDIN}/search/results/people/?keywords=recruiter%20{term}",
        })
        if len(results) == 3:
            break
    return results
