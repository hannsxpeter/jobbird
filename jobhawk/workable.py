"""Verify indexed Workable job codes against a fixed, public employer feed."""

import re

from . import boards


_HOST = "apply.workable.com"
_SLUG = r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}"
_CODE = r"[A-Fa-f0-9]{1,64}"


def endpoint(slug):
    if not re.fullmatch(_SLUG, slug):
        raise ValueError("Invalid Workable board.")
    return _HOST, f"/api/v1/widget/accounts/{slug}?details=true"


def account(url):
    result = re.fullmatch(rf"https://apply\.workable\.com/({_SLUG})/j/{_CODE}/?", url)
    return result[1] if result else None


def snapshot(slug):
    payload = boards._fetch_json(*endpoint(slug))
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list) or len(jobs) > boards.MAX_JOBS:
        raise boards.BoardError("Invalid public Workable board.")
    return slug, boards._text(payload.get("name")), jobs


def matches(slug, wanted):
    return match_snapshot(snapshot(slug), wanted)


def match_snapshot(board, wanted):
    slug, company, jobs = board
    codes = {url.rstrip("/").rsplit("/", 1)[1]: url for url in wanted if account(url) == slug}
    found, locations, ambiguous = {}, {}, set()
    for row in jobs:
        if not isinstance(row, dict):
            continue
        code = row.get("shortcode")
        if not isinstance(code, str) or code not in codes:
            continue
        url = codes[code]
        # Workable's public widget also emits short links without the board slug.
        link = boards._link(row.get("url")).removesuffix("/")
        if link not in (url.rstrip("/"), f"https://{_HOST}/j/{code}"):
            ambiguous.add(url)
            continue
        title = boards._text(row.get("title"))
        where = [boards._text(row.get(key)) for key in ("city", "state", "country")]
        if row.get("telecommuting") is True:
            where.insert(0, "Remote")
        location = ", ".join(filter(None, where))
        fields = ("description", "requirements", "benefits")
        if any(row.get(key) is not None and (not isinstance(row[key], str) or len(row[key]) > 100000)
               for key in fields):
            ambiguous.add(url)
            continue
        text = boards._text(" ".join(boards._description(row, None, key) for key in fields))
        if not 1 <= len(title) <= 500 or len(location) > 500 or len(text) > 100000:
            ambiguous.add(url)
            continue
        # Workable emits one row per location for the same job code.
        details = dict(title=title, company=company if 1 <= len(company) <= 120 else slug, description=text)
        places = locations.setdefault(url, {})
        if (found.setdefault(url, details) != details or location in places
                or (places and (not location or "" in places)) or len(places) >= 100):
            ambiguous.add(url)
            continue
        places[location] = None
    results = {}
    for url, details in found.items():
        location = " / ".join(locations[url])
        if url not in ambiguous and len(location) <= 500:
            results[url] = dict(details, location=location)
    return results
