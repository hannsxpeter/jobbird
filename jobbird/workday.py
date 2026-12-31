"""Bounded public Workday job checks for explicitly authorized applicant flows."""

from datetime import datetime, timezone
from html.parser import HTMLParser
import http.client
import json
import re
from time import monotonic
from urllib.parse import urlsplit

from . import boards, ledger, links


_HOST = re.compile(r"([a-z0-9][a-z0-9-]{0,62})\.wd[0-9]{1,3}\.myworkdayjobs\.com")
_PATH = re.compile(
    r"(?:/[a-z]{2}-[A-Z]{2})?/[A-Za-z0-9][A-Za-z0-9_-]{0,99}/job/"
    r"(?:[A-Za-z0-9][A-Za-z0-9_.,()-]{0,199}/)?[A-Za-z0-9][A-Za-z0-9_.,()-]{0,499}"
)
_MAX_BYTES = 2 * 1024 * 1024


def tenant(url):
    """Share requisition and tenant identity with the duplicate journal."""
    if links.identify(url)["url"] != url:
        raise ValueError
    parts = urlsplit(url)
    match = _HOST.fullmatch(parts.netloc)
    if not match or not _PATH.fullmatch(parts.path):
        raise ValueError
    ledger.identity(url)
    return match[1]


def _read(url):
    tenant(url)
    parts = urlsplit(url)
    deadline = monotonic() + 15
    connection = http.client.HTTPSConnection(parts.netloc, timeout=8)
    try:
        connection.request("GET", parts.path, headers={"Accept": "text/html"})
        with connection.getresponse() as response:
            size = response.length
            if (response.status != 200 or (size is not None and not 0 < size <= _MAX_BYTES)
                    or response.headers.get("Content-Type", "").partition(";")[0].strip().lower() != "text/html"):
                raise ValueError
            data = bytearray()
            while True:
                chunk = response.read1(min(65536, _MAX_BYTES + 1 - len(data)))
                if monotonic() > deadline or len(data) + len(chunk) > _MAX_BYTES:
                    raise ValueError
                if not chunk:
                    break
                data.extend(chunk)
            if size is not None and len(data) != size:
                raise ValueError
            return data.decode("utf-8")
    finally:
        connection.close()


class _Postings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.script = None
        self.job = None
        self.reading = False

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            types = [(value or "").lower() for name, value in attrs if name == "type"]
            if any("ld+json" in kind for kind in types):
                if (types != ["application/ld+json"] or self.script is not None
                        or len(attrs) != len(dict(attrs)) or "src" in dict(attrs)):
                    raise ValueError
                self.script = []
                self.reading = True

    def handle_data(self, data):
        if self.reading:
            self.script.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.reading = False

    def _unique(self, items):
        # Check every object. Linked records and aliases can add restrictions to a job.
        obj = dict(items)
        if len(items) != len(obj) or not isinstance(obj.get("@type", ""), str):
            raise ValueError
        for key in obj:
            if (key.startswith("@") and key not in ("@context", "@type")
                    or re.search(r"(?:^|[:/#])applicantLocationRequirements\Z", key)):
                raise ValueError
        if obj.get("@type") == "JobPosting":
            if self.job is not None or obj.get("@context") not in (
                    "https://schema.org", "https://schema.org/", "http://schema.org", "http://schema.org/"):
                raise ValueError
            self.job = obj
        elif "@context" in obj:
            raise ValueError
        return obj

    def posting(self):
        if self.reading or self.script is None:
            raise ValueError
        job = json.loads("".join(self.script), object_pairs_hook=self._unique)
        if isinstance(job, list):
            job, = job
        if self.job is None or job is not self.job:
            raise ValueError
        return job


def _location(row):
    places = []
    if row.get("jobLocationType") == "TELECOMMUTE":
        places.append("Remote")
    locations = row.get("jobLocation", [])
    if not isinstance(locations, list):
        locations = [locations]
    if len(locations) > 20:
        raise ValueError
    for place in locations:
        if not isinstance(place, dict):
            raise ValueError
        address = place.get("address")
        if isinstance(address, dict):
            country = address.get("addressCountry")
            if isinstance(country, dict):
                country = country.get("name")
            parts = (address.get("addressLocality"), address.get("addressRegion"), country)
            where = ", ".join(filter(None, map(boards._text, parts)))
        else:
            where = boards._text(address or place.get("name"))
        if not where:
            raise ValueError
        places.append(where)
    return " / ".join(dict.fromkeys(places))


def read(url):
    """Accept one JobPosting bound to this public URL or its exact requisition."""
    try:
        parser = _Postings()
        parser.feed(_read(url))
        parser.close()
        row = parser.posting()
        _, number, _ = ledger.identity(url)
        identifier = row.get("identifier")
        if isinstance(identifier, dict):
            identifier = identifier.get("value")
        if ("url" in row and row["url"] != url
                or "identifier" in row and (not isinstance(identifier, str) or identifier.lower() != number)
                or not identifier and "url" not in row):
            raise ValueError
        if "validThrough" in row:
            expiry = datetime.fromisoformat(row["validThrough"])
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= datetime.now(timezone.utc):
                raise ValueError
        title = boards._text(row.get("title"))
        location = _location(row)
        description = boards._text(boards._description(row, None, "description"))
        if not 1 <= len(title) <= 500 or not 1 <= len(location) <= 500 or not 1 <= len(description) <= 100000:
            raise ValueError
        return boards.Posting(title, location, url, description, number)
    except (ValueError, OSError, TypeError, RecursionError, http.client.HTTPException, AssertionError) as exc:
        raise boards.BoardError("Could not verify the public Workday posting.") from exc
