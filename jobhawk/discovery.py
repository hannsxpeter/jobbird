"""Read one public Himalayas search page across employers."""

from collections.abc import Iterator
from dataclasses import dataclass
import re
from time import time
from urllib.parse import quote

from . import boards


_LISTING = re.compile(
    r"https://himalayas\.app/companies/(?P<slug>[a-zA-Z0-9][a-zA-Z0-9_-]{0,99})"
    r"/jobs/[a-zA-Z0-9][a-zA-Z0-9_-]*(?:\?[^#]*)?"
)
# Himalayas uses either [] or this full set of UTC offsets for unrestricted hours.
_ALL_OFFSETS = {*range(-11, 15), -9.5, -3.5, 3.5, 4.5, 5.5, 5.75, 6.5, 8.75, 9.5, 10.5, 12.75}


@dataclass(frozen=True)
class Source:
    provider: str
    slug: str
    company: str


def _location(row):
    countries = row.get("locationRestrictions")
    offsets = row.get("timezoneRestrictions")
    # Some listings enumerate nearly every country. Never truncate eligibility.
    if not isinstance(countries, list) or len(countries) > 256:
        return ""
    if not isinstance(offsets, list) or len(offsets) > 64:
        return ""
    places = [boards._text(country) for country in countries]
    if not all(places):
        return ""
    parts = ["Remote", *(places or ["Worldwide"])]
    zones = []
    for offset in offsets:
        if type(offset) not in (int, float) or not -12 <= offset <= 14 or offset * 60 % 1:
            return ""
        hours, minutes = divmod(int(abs(offset) * 60), 60)
        zone = f"UTC{'-' if offset < 0 else '+'}{hours}"
        zones.append(zone + (f":{minutes:02d}" if minutes else ""))
    if zones and set(offsets) != _ALL_OFFSETS:
        parts.append(", ".join(zones))
    return " / ".join(parts)


def _listing(row):
    url = boards._link(row.get("applicationLink"))
    listing = _LISTING.fullmatch(url)
    if not listing or listing["slug"] != row.get("companySlug"):
        return None
    company = boards._text(row.get("companyName"))
    title = boards._text(row.get("title"))
    location = _location(row)
    if not 1 <= len(company) <= 120 or not 1 <= len(title) <= 500 or not 1 <= len(location) <= 4096:
        return None
    description = boards._description(row, plain=None, html="description")
    external_id = url.partition("?")[0]
    return (Source("himalayas", listing["slug"], company),
            boards.Posting(title, location, url, boards._text(description), external_id))


def read_himalayas(title: str) -> Iterator[tuple[Source, boards.Posting]]:
    """Search for a canonical title already allowlisted by the caller."""
    path = "/jobs/api/search?q=" + quote(title, safe="")
    data = boards._fetch_json("himalayas.app", path)
    rows = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > boards.MAX_JOBS:
        raise boards.BoardError(f"Expected an array of up to {boards.MAX_JOBS} jobs")
    now = time()
    invalid = valid = 0
    for row in rows:
        if not isinstance(row, dict) or type(row.get("expiryDate")) is not int:
            invalid += 1
            continue
        if row["expiryDate"] <= now:
            continue
        pair = _listing(row)
        if pair is None:
            invalid += 1
            continue
        valid += 1
        yield pair
    if invalid and not valid:
        raise boards.BoardError("No usable listings in response")
