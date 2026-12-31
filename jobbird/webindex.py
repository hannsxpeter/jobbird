"""One public Exa search per lookup. Returned links are untrusted data only."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import http.client
import json
import re
from time import monotonic

from . import boards, resume


MAX_BYTES = 1024 * 1024
MAX_RESULTS = 10
PROVIDER_SITES = {
    "greenhouse": "job-boards.greenhouse.io",
    "ashby": "jobs.ashbyhq.com",
    "lever": "jobs.lever.co",
    "workable": "apply.workable.com",
    "workday": "myworkdayjobs.com",
    "linkedin": "linkedin.com/jobs/view",
}
_INVALID = "Invalid web index response"
_THROTTLED = "Web index rate limited"
_SEPARATOR = re.compile(r"\n(?:---\n+)?(?=Title:[^\n]*\nURL:)")
_HEADER = re.compile(
    r"Title:(?P<title>[^\n]*)\nURL:(?P<url>[^\n]*)\n"
    r"(?:Published:(?P<published>[^\n]*)\n)?(?:Author:[^\n]*\n)?Highlights:"
)
_EMPTY = re.compile(
    r"No (?:search )?results (?:were )?found(?: for (?:this|your) query)?[.!]?"
    r"(?: Please try a different query\.)?", re.I,
)
_LIMIT = re.compile(r"\brate[ -]?limit(?:ed|s|ing)?\b|\btoo many requests\b", re.I)


class RateLimited(boards.BoardError):
    """The public search quota was reached."""


def _request(title, kind, provider="linkedin"):
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=30)
    if kind == "web":
        query = f'"{title}" job opening'
        focus = "individual job listings from employers, job boards, institutions and other public sites"
    elif kind == "post":
        query = f'site:linkedin.com/posts "{title}" "hiring"'
        focus = "LinkedIn hiring posts from employers or recruiters for specific openings"
    else:
        site = PROVIDER_SITES[provider]
        source = "LinkedIn" if provider == "linkedin" else site
        query = f'site:{site} "{title}" job opening'
        focus = f"{source} individual job listings with employer, location and required skills"
    objective = (
        f"Find public {focus} for {title} in the last 30 days ({start} to {today}). "
        "Exclude stale or closed openings, job seekers and advice."
    )
    return json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "web_search_exa", "arguments": {
            "query": query, "objective": objective, "numResults": MAX_RESULTS,
        }},
    }).encode("utf-8")


def _sse_message(text):
    # Join data lines only within one event. Never combine separate responses.
    data = []
    finished = False
    for line in text.replace("\r\n", "\n").split("\n"):
        if not line:
            if data:
                finished = True
        elif line.startswith("data:") and not finished:
            data.append(line[5:].removeprefix(" "))
        elif not line.startswith((":", "id:", "retry:")) and line not in ("event: message", "event:message"):
            raise boards.BoardError(_INVALID)
    return "\n".join(data)


def _read(response, deadline):
    if response.status == 429:
        raise RateLimited(_THROTTLED)
    if response.status != 200:
        raise boards.BoardError("Web index request failed")
    media = response.headers.get_content_type()
    if media not in ("application/json", "text/event-stream"):
        raise boards.BoardError(_INVALID)
    length = response.length
    if length is not None and length > MAX_BYTES:
        raise boards.BoardError(_INVALID)
    body = bytearray()
    while True:
        chunk = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
        if monotonic() > deadline:
            raise TimeoutError
        if not chunk:
            break
        body.extend(chunk)
        if len(body) > MAX_BYTES:
            raise boards.BoardError(_INVALID)
    if length is not None and len(body) != length:
        raise boards.BoardError(_INVALID)
    text = body.decode("utf-8")
    return json.loads(_sse_message(text) if media == "text/event-stream" else text)


def _check_meta(item):
    if not isinstance(item, dict) or not isinstance(item.get("_meta", {}), dict):
        raise boards.BoardError(_INVALID)
    if item.get("_meta", {}).get("ai.exa/rateLimited") is True:
        raise RateLimited(_THROTTLED)


def _content(message):
    _check_meta(message)
    if message.get("jsonrpc") != "2.0" or type(message.get("id")) is not int or message["id"] != 1:
        raise boards.BoardError(_INVALID)
    if "error" in message:
        error = message["error"]
        _check_meta(error)
        detail = error.get("message")
        if error.get("code") == 429 or (isinstance(detail, str) and _LIMIT.search(detail)):
            raise RateLimited(_THROTTLED)
        raise boards.BoardError("Web index search failed")
    result = message.get("result")
    _check_meta(result)
    content = result.get("content")
    if not isinstance(content, list) or not 1 <= len(content) <= MAX_RESULTS:
        raise boards.BoardError(_INVALID)
    texts = []
    for item in content:
        _check_meta(item)
        if item.get("type") != "text" or not isinstance(item.get("text"), str):
            raise boards.BoardError(_INVALID)
        texts.append(item["text"].strip())
    if result.get("isError", False) is not False:
        if any(_LIMIT.search(text) for text in texts):
            raise RateLimited(_THROTTLED)
        raise boards.BoardError("Web index search failed")
    return texts


def _field(value):
    value = boards._text(value)
    return "" if value.casefold() in ("n/a", "unknown") else value


def _records(texts):
    if len(texts) == 1 and _EMPTY.fullmatch(texts[0]):
        return []
    rows = []
    for text in texts:
        for block in _SEPARATOR.split(text.replace("\r\n", "\n"), MAX_RESULTS):
            block = block.strip()
            header = _HEADER.match(block)
            if not header:
                raise boards.BoardError(_INVALID)
            url = header["url"].strip()
            # Heading validation needs the original title, including control sequences.
            title = header["title"].removeprefix(" ")
            published = _field(header["published"])
            if not 1 <= len(url) <= 2048 or len(title) > 500 or len(published) > 64:
                raise boards.BoardError(_INVALID)
            if title.strip().casefold() in ("", "n/a", "unknown"):
                title = ""
            rows.append({
                "url": url, "title": title, "published": published,
                "snippet": _field(block[header.end():].lstrip()[:4096]),
            })
            if len(rows) == MAX_RESULTS:
                return rows
    return rows


def lookup(title: str, kind: str) -> list[dict]:
    """Search only for a canonical role and a public job or hiring post."""
    if (type(title) is not str or title not in resume.ROLE_TITLES
            or type(kind) is not str or kind not in ("web", "job", "post")):
        raise boards.BoardError("Invalid web index search")
    return _search(_request(title, kind))


def lookup_provider(title: str, provider: str) -> list[dict]:
    """Search one fixed site for individual job listings."""
    if (type(title) is not str or title not in resume.ROLE_TITLES
            or type(provider) is not str or provider not in PROVIDER_SITES):
        raise boards.BoardError("Invalid web index search")
    return _search(_request(title, "job", provider))


def _search(body):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    deadline = monotonic() + 12
    try:
        with closing(http.client.HTTPSConnection("mcp.exa.ai", timeout=8)) as connection:
            connection.request("POST", "/mcp?tools=web_search_exa", body=body, headers=headers)
            with connection.getresponse() as response:
                message = _read(response, deadline)
        return _records(_content(message))
    except TimeoutError:
        raise boards.BoardError("Web index request timed out") from None
    except (OSError, http.client.HTTPException):
        raise boards.BoardError("Could not read web index") from None
    except (ValueError, RecursionError):
        raise boards.BoardError(_INVALID) from None
