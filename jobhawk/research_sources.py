"""Exact public research requests shared by setup and the recurring runner."""

from contextlib import closing
import http.client
import re
from urllib.parse import quote, urlencode, urlsplit

from . import boards, context, webindex


PROVIDERS = ("wikipedia", "searxng")
SCOPE = "public-research-v1"


def validate(providers):
    if (type(providers) is not list or not 1 <= len(providers) <= len(PROVIDERS)
            or any(type(p) is not str or p not in PROVIDERS for p in providers)
            or len(set(providers)) != len(providers)):
        raise ValueError("Choose distinct research providers in search order.")


def _topic(query):
    """Round-trip the public fields through the same filters that built the query."""
    from . import companies

    if type(query) is not str or not 1 <= len(query) <= 256:
        return ""
    terms = re.findall(r'"([^"]+)"', query)
    first = terms[0] if terms else ""
    if companies._ACCOUNT.fullmatch(first) and companies.queries([first]).get(first) == query:
        return first
    program = query.removesuffix(" academic program curriculum").rsplit('"', 1)[-1].strip()
    for topic in context._TEMPLATES:
        row = dict(topic=topic, organization=first, title=terms[-1] if terms else "",
                   credential=first, program=program)
        if context.queries({"research_plan": [row]}) == [query]:
            if topic == "duties":
                return " ".join(terms)
            if topic == "comparable":
                return row["title"]
            return first or program
    return ""


def requests(query, providers):
    """Omit unsafe terms. SearXNG uses the original query and Wikipedia a literal topic."""
    validate(providers)
    topic = _topic(query)
    if not topic:
        return {}
    return {p: topic if p == "wikipedia" else query for p in providers}


def _read(provider, term):
    headers = {"Accept": "application/json"}
    deadline = webindex.monotonic() + 12
    if provider == "wikipedia":
        headers["User-Agent"] = "JobHawk public research (https://github.com/hannsxpeter/jobhawk)"
        path = "/w/rest.php/v1/search/page?" + urlencode({"q": term, "limit": 3})
        connection = http.client.HTTPSConnection("en.wikipedia.org", timeout=8)
    elif provider == "searxng":
        path = "/search?" + urlencode({"q": term, "format": "json"})
        connection = http.client.HTTPConnection("127.0.0.1", 8080, timeout=8)
    else:
        raise ValueError
    with closing(connection):
        connection.request("GET", path, headers=headers)
        with connection.getresponse() as response:
            if response.status == 200 and response.headers.get_content_type() != "application/json":
                raise ValueError
            return webindex._read(response, deadline)


def _record(item, query, wiki):
    if not isinstance(item, dict):
        raise ValueError
    if wiki:
        key = item.get("key")
        if (not isinstance(key, str) or not 1 <= len(key) <= 255 or not key.isprintable()
                or not re.fullmatch(r"[\w()'.,&+-]+", key)):
            raise ValueError
        url = "https://en.wikipedia.org/wiki/" + quote(key, safe="")
        snippet = item.get("excerpt") or item.get("description")
    else:
        url = boards._link(item.get("url"))
        if not url or urlsplit(url).hostname.endswith(("linkedin.com", "lnkd.in")):
            raise ValueError
        snippet = item.get("content")
    if not isinstance(snippet, str):
        raise ValueError
    text = boards._description({"html": snippet[:4096]}, "plain", "html", encoded=True)
    summary = re.sub(r" +([.,!?])", r"\1", context.redact(boards._text(text)))[:650]
    return context.vetted([dict(topic=query[:160], url=url, summary=summary)])[0]


def _lookup(provider, query, term):
    """One fixed-host exchange. Result links are display data only."""
    if not term or requests(query, [provider]).get(provider) != term:
        raise ValueError
    try:
        data = _read(provider, term)
        wiki = provider == "wikipedia"
        rows = data.get("pages" if wiki else "results") if isinstance(data, dict) else None
        if not isinstance(rows, list) or "error" in data:
            raise ValueError
        results = {}
        for item in rows[:3]:
            try:
                row = _record(item, query, wiki)
            except ValueError:
                continue
            results.setdefault(row["url"], row)
        if not results and (rows or data.get("unresponsive_engines")):
            raise ValueError
        return list(results.values())
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise boards.BoardError("Public research unavailable.") from None


def search(query, attempts, dispatch, unavailable, errors):
    """Try one approved topic in order. A denied dispatch ends the pass."""
    for provider, term in attempts.items():
        if provider in unavailable:
            continue
        try:
            results = dispatch(_lookup, provider, query, term)
        except webindex.RateLimited:
            errors.append(f"{provider} research rate limited this pass.")
        except boards.BoardError:
            errors.append(f"{provider} research unavailable this pass.")
        else:
            if results is None or results:
                return results
            continue
        unavailable.add(provider)
    # Only a clean empty response from every provider is a completed search.
    return [] if attempts and unavailable.isdisjoint(attempts) else None
