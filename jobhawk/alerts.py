"""Resolve public links extracted by a mail connector against fixed board APIs."""

import json
from pathlib import Path
import re

from .config import Board


_SLUG = r"([A-Za-z0-9][A-Za-z0-9_-]{0,99})"
_UUID = r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
_LINKS = {
    "greenhouse": re.compile(rf"https://(?:job-)?boards\.greenhouse\.io/{_SLUG}/jobs/([0-9]{{1,25}})/?"),
    "ashby": re.compile(rf"https://jobs\.ashbyhq\.com/{_SLUG}/{_UUID}/?"),
    "lever": re.compile(rf"https://jobs\.lever\.co/{_SLUG}/{_UUID}/?"),
}


def load(path: Path):
    with path.open("rb") as stream:
        data = stream.read(16385)
    if len(data) > 16384:
        raise ValueError("Alerts file exceeds 16 KiB.")
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Expected a UTF-8 JSON array of public posting links.") from exc


def group(links: list[str]) -> dict[Board, set[str]]:
    """The only value sent to a board is its public slug. Never fetch a link."""
    if not isinstance(links, list) or len(links) > 20:
        raise ValueError("Supply a list of up to 20 public job links.")
    groups = {}
    for link in links:
        for provider, pattern in _LINKS.items():
            match = isinstance(link, str) and pattern.fullmatch(link)
            if match:
                slug, number = match.groups()
                board = Board(provider, slug, slug)
                groups.setdefault(board, set()).add(number.lower())
                break
        else:
            raise ValueError("Use public Greenhouse, Ashby or Lever posting links without tracking parameters.")
    if len(groups) > 5:
        raise ValueError("Use at most five different alert boards per search.")
    return groups
