"""Select public board IDs locally. Directory rows never supply opening evidence."""

import csv
from io import BytesIO, TextIOWrapper

from . import boards, links, resume, search


_HOST = "raw.githubusercontent.com"
_PATH = "/ConorsCode/open-jobs-data/main/data/jobs.csv"
URL = "https://" + _HOST + _PATH
_HEADER = ["company", "platform", "jobId", "title", "department", "locations",
           "isRemote", "employmentType", "applyUrl", "postedAt", "scrapedAt"]
_MAX_ROWS = 100_000
_MAX_RECORD = 16_384
_MAX_FIELD = 4096
_LIMIT = 6


def _rows(stream):
    # Bound each logical record before csv.reader can allocate an array of tiny fields.
    remaining = _MAX_RECORD

    def lines():
        nonlocal remaining
        while line := stream.readline(remaining + 1):
            remaining -= len(line)
            if remaining < 0 or "\x00" in line:
                raise ValueError
            yield line

    reader = csv.reader(lines(), strict=True)
    try:
        if next(reader, None) != _HEADER:
            raise ValueError
        remaining = _MAX_RECORD
        for n, row in enumerate(reader, 1):
            if n > _MAX_ROWS or len(row) != len(_HEADER) or any(len(v) > _MAX_FIELD for v in row):
                raise ValueError
            yield row
            remaining = _MAX_RECORD
    except csv.Error:
        raise ValueError from None


def _board(platform, number, url):
    if platform not in ("greenhouse", "ashby", "lever"):
        return None
    try:
        info = links.identify(url)
    except ValueError:
        return None
    slug = info["slug"]
    if info["kind"] != "job" or info["provider"] != platform or not slug or slug != slug.lower():
        return None
    if number.lower() != info["id"] and not (platform == "ashby" and number == info["url"]):
        return None
    return f"{platform}:{slug}"


def select(aliases, skills, directory_round):
    body = boards._fetch_bytes(_HOST, _PATH, "text/csv")
    scores = {}
    with TextIOWrapper(BytesIO(body), encoding="utf-8-sig", newline="") as stream:
        for row in _rows(stream):
            title, department = row[3:5]
            match = next(search._matches(aliases, title.casefold()), None)
            if not match:
                continue
            board = _board(row[1].lower(), row[2], row[8])
            if board:
                overlap = skills.intersection(resume.skill_terms(title + "\n" + department))
                # Only the best match counts, regardless of duplicates or employer size.
                score = 2 * len(overlap) + (match == aliases[0])
                scores[board] = max(score, scores.get(board, 0))
    ranked = sorted(scores, key=lambda board: (-scores[board], board))
    count = len(ranked)
    if count > _LIMIT:
        start = directory_round * _LIMIT % count
        ranked = [ranked[(start + i) % count] for i in range(_LIMIT)]
    return {"eligible": count, "selected": ranked}
