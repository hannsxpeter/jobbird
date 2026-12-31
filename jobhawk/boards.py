"""Read fixed public ATS endpoints. Listing links are display data only."""

from dataclasses import dataclass
from html import unescape
import http.client
import json
import re
from time import monotonic
from urllib.parse import urlsplit

from .config import Board, ENDPOINTS


MAX_BYTES = 16 * 1024 * 1024
MAX_JOBS = 5000
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_TAG = re.compile(
    r"<(?P<end>/?)(?P<name>[a-z][\w:-]{0,63})"
    r"""(?P<attrs>\s(?:[^<>"']|"[^"]{0,1024}"|'[^']{0,1024}'){0,1024}+)?/?>"""
    r"|<!--[^<>]{0,1024}-->", re.I | re.ASCII,
)
_ESCAPE = re.compile(r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\|$)")
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::443)?", re.I | re.ASCII)


class BoardError(Exception):
    """Safe diagnostic for a board that could not be read."""


@dataclass(frozen=True)
class Posting:
    title: str
    location: str
    url: str
    description: str = ""
    external_id: str = ""


def fetch(board: Board):
    host, path = ENDPOINTS[board.provider]
    return _fetch_json(host, path.format(board.slug))


def _fetch_json(host: str, path: str):
    try:
        return json.loads(_fetch_bytes(host, path, "application/json").decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise BoardError("Invalid JSON response") from exc


def _fetch_bytes(host: str, path: str, accept: str):
    """Share the fixed-host GET and response limits with the public CSV directory."""
    deadline = monotonic() + 15
    connection = http.client.HTTPSConnection(host, timeout=8)
    try:
        connection.request("GET", path, headers={"Accept": accept})
        with connection.getresponse() as response:
            if response.status != 200:  # Includes redirects. Never follow a supplied URL.
                raise BoardError(f"HTTP {response.status}")
            length = response.length
            if length is not None and length > MAX_BYTES:
                raise BoardError("Response exceeds 16 MiB")
            body = bytearray()
            while True:
                chunk = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
                if monotonic() > deadline:
                    raise TimeoutError
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise BoardError("Response exceeds 16 MiB")
            if length is not None and len(body) != length:
                raise BoardError("Incomplete response")
        return body
    except TimeoutError as exc:
        raise BoardError("Request timed out") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise BoardError("Could not read board") from exc
    finally:
        connection.close()


def _text(value):
    if not isinstance(value, str):
        return ""
    value = _ESCAPE.sub("", value)
    if not value.isprintable():
        value = "".join(c if c.isprintable() else " " for c in value)
    return " ".join(value.split())


def _link(value):
    if not isinstance(value, str) or len(value) > 2048 or not value.startswith("https://"):
        return ""
    if not value.isprintable() or re.search(r'[\s\\<>"\x60]', value):
        return ""
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    return value if _HOST.fullmatch(parts.netloc) else ""


def _description(row, plain, html, *, encoded=False):
    value = row.get(plain)
    if isinstance(value, str) and value.strip():
        return value
    value = row.get(html)
    if not isinstance(value, str):
        return ""
    # Prefer raw markup. Greenhouse can also encode the entire HTML fragment.
    if not encoded or _TAG.search(value):
        return unescape(_TAG.sub(" ", value))
    fragment = unescape(value)
    closing = _VOID.union(tag["name"].lower() for tag in _TAG.finditer(fragment) if tag["end"])

    def strip_tag(tag):
        # Decoding can turn a comparison like "&lt;SLO and SQL ... &gt;1000"
        # into a possible tag with bare attributes. Require a closing tag for non-void elements.
        attrs = tag["attrs"]
        if (attrs and attrs.strip() and "=" not in attrs and not tag["end"]
                and not tag[0].endswith("/>") and tag["name"].lower() not in closing):
            return tag[0]
        return " "

    return unescape(_TAG.sub(strip_tag, fragment))


def _locations(primary, extra, remote=False):
    values = [primary]
    if isinstance(extra, list):
        for entry in extra[:100]:
            values.append(entry.get("location") if isinstance(entry, dict) else entry)
    if remote:
        values.append("Remote")
    return " / ".join(dict.fromkeys(s for s in map(_text, values) if s))


def _posting(provider, row):
    if provider == "greenhouse":
        location = row.get("location")
        where = location.get("name") if isinstance(location, dict) else location
        title, url = row.get("title"), row.get("absolute_url")
        description = _description(row, "contentPlain", "content", encoded=True)
    elif provider == "ashby":
        title, url = row.get("title"), row.get("jobUrl")
        where = _locations(row.get("location"), row.get("secondaryLocations"),
                           row.get("isRemote") is True or row.get("workplaceType") == "Remote")
        description = _description(row, "descriptionPlain", "descriptionHtml")
    else:
        categories = row.get("categories")
        if not isinstance(categories, dict):
            categories = {}
        title, url = row.get("text"), row.get("hostedUrl")
        where = _locations(categories.get("location"), categories.get("allLocations"),
                           row.get("workplaceType") == "remote")
        sections = row.get("lists")
        parts = [_description(row, "descriptionPlain", "description")]
        if isinstance(sections, list):
            for section in sections[:100]:
                if isinstance(section, dict):
                    parts.extend([_text(section.get("text")), _description(section, "plain", "content")])
        parts.append(_description(row, "additionalPlain", "additional"))
        description = " ".join(parts)
    key = row.get("id")
    external_id = str(key) if type(key) in (int, str) and len(str(key)) <= 200 else ""
    return Posting(_text(title), _text(where), _link(url), _text(description), _text(external_id))


def read(board: Board):
    data = fetch(board)
    if board.provider != "lever":
        data = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(data, list) or len(data) > MAX_JOBS:
        raise BoardError(f"Expected an array of up to {MAX_JOBS} jobs")
    invalid = valid = 0
    for row in data:
        if not isinstance(row, dict):
            invalid += 1
            continue
        if board.provider == "ashby" and row.get("isListed", True) is not True:
            continue
        job = _posting(board.provider, row)
        if not job.url or not 1 <= len(job.title) <= 500 or len(job.location) > 4096:
            invalid += 1
            continue
        valid += 1
        yield job
    if invalid and not valid:
        raise BoardError("No usable listings in response")
