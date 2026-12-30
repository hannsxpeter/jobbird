"""The local search file is validated in full before opening any board."""

from dataclasses import dataclass
from pathlib import Path
import re
import tomllib


MAX_CONFIG = 64 * 1024
MAX_BOARDS = 12
ENDPOINTS = {
    "greenhouse": ("boards-api.greenhouse.io", "/v1/boards/{}/jobs?content=true"),
    "ashby": ("api.ashbyhq.com", "/posting-api/job-board/{}"),
    "lever": ("api.lever.co", "/v0/postings/{}?mode=json"),
}


@dataclass(frozen=True)
class Board:
    provider: str
    slug: str
    company: str

    def __post_init__(self):
        if not isinstance(self.provider, str) or self.provider not in ENDPOINTS:
            raise ValueError("Board provider must be greenhouse, ashby or lever.")
        if not isinstance(self.slug, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}", self.slug):
            raise ValueError("Use a board slug with letters, digits, underscores or hyphens.")


@dataclass(frozen=True)
class Config:
    titles: tuple[str, ...]
    boards: tuple[Board, ...]
    locations: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()


def _phrase(value, name):
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value.strip()) <= 120:
        raise ValueError(f"{name} needs nonempty printable strings up to 120 characters.")
    return " ".join(value.split())


def load(path: Path) -> Config:
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG + 1)
    if len(raw) > MAX_CONFIG:
        raise ValueError("Config exceeds 64 KiB.")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeError, tomllib.TOMLDecodeError, RecursionError) as exc:
        raise ValueError("Invalid UTF-8 TOML.") from exc
    names = ("titles", "locations", "exclude", "keywords")
    if data.keys() - {*names, "boards"}:
        raise ValueError("Expected only titles, locations, exclude, keywords and boards.")
    terms = {}
    for name in names:
        values = data.get(name, [])
        if not isinstance(values, list) or len(values) > 64:
            raise ValueError(f"{name} must be an array of up to 64 phrases.")
        phrases = {}
        for value in values:
            phrase = _phrase(value, name)
            phrases.setdefault(phrase.casefold(), phrase)
        terms[name] = tuple(phrases.values())
    if not terms["titles"]:
        raise ValueError("Set titles to at least one title phrase.")

    rows = data.get("boards")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BOARDS:
        raise ValueError(f"Configure 1 to {MAX_BOARDS} boards.")
    boards = []
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"provider", "slug", "company"}:
            raise ValueError("Each board requires provider, slug and company.")
        board = Board(row["provider"], row["slug"], _phrase(row["company"], "company"))
        if any((b.provider, b.slug) == (board.provider, board.slug) for b in boards):
            raise ValueError("Duplicate provider and board slug.")
        boards.append(board)
    return Config(boards=tuple(boards), **terms)
