"""Read one public page per selected feed. Match and rank entirely locally."""

from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import islice, zip_longest
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from . import boards, links, priority, resume, search, shortlist, signals


@dataclass(frozen=True)
class _Feed:
    name: str
    host: str
    path: str
    collection: str
    listing: str


_SLUG = r"[a-zA-Z0-9][a-zA-Z0-9_-]*"
_FEEDS = {
    "arbeitnow": _Feed("Arbeitnow", "www.arbeitnow.com", "/api/job-board-api", "data",
                       rf"/jobs/(?:companies/{_SLUG}/)?{_SLUG}/?"),
    "remotive": _Feed("Remotive", "remotive.com", "/api/remote-jobs?limit=100", "jobs",
                      rf"/remote-jobs/(?:{_SLUG}/)?{_SLUG}/?"),
}
_RANK_LIMIT = 50
_LIMITS = range(1, _RANK_LIMIT + 1)
_DAYS = range(1, 366)
_REMOTIVE = "Remotive delays listings by 24 hours and advises at most 4 calls a day."
_ISO_DATE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:[Tt ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:?[0-5][0-9])?)?"
)


def arguments(commands):
    parser = commands.add_parser("feeds", help="read selected public job feeds once", allow_abbrev=False,
                                 description="Match locally. No resume or search terms are sent. " + _REMOTIVE)
    parser.add_argument("resume", type=Path, metavar="RESUME", help="local resume")
    parser.add_argument("--source", choices=tuple(_FEEDS), required=True, action="append",
                        help="read one page from this source (repeat to include both)")
    parser.add_argument("--max-age", type=int, choices=_DAYS, metavar="DAYS",
                        help="maximum age in UTC calendar days (1 to 365). Excludes unknown dates.")
    parser.add_argument("--limit", type=int, choices=_LIMITS, metavar="N", default=10,
                        help="show 1 to 50 results (default 10)")
    parser.add_argument("--json", action="store_true", help="print one JSON document")


def _now():
    return datetime.now(timezone.utc)


def _published(source, row, now):
    try:
        if source == "arbeitnow":
            value = row.get("created_at")
            if type(value) is not int or value <= 0:
                return None
            stamp = datetime.fromtimestamp(value, timezone.utc)
        else:
            value = row.get("publication_date")
            if not isinstance(value, str) or len(value) > 64 or not _ISO_DATE.fullmatch(value):
                return None
            stamp = datetime.fromisoformat(value)
            # Remotive also supplies timestamps without an explicit offset.
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            stamp = stamp.astimezone(timezone.utc)
        return stamp if stamp <= now else None
    except (OSError, ValueError, OverflowError):
        return None


def _label(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError
    label = signals._clean(value, limit)
    if "<" in label or ">" in label:
        raise ValueError
    return " ".join(word for word in label.split() if not signals._QUERY.search(word))


def _opening(source, row):
    if not isinstance(row, dict):
        raise ValueError
    feed = _FEEDS[source]
    # Keep the provider's posting path, never tracking parameters or fragments.
    url = links.identify(row.get("url"))["url"].partition("?")[0]
    parts = urlsplit(url)
    if parts.netloc != feed.host or not re.fullmatch(feed.listing, parts.path):
        raise ValueError
    title = _label(row.get("title"), 500)
    company = _label(row.get("company_name"), 120)
    if source == "remotive":
        place = _label(row.get("candidate_required_location", ""), 500)
        location = boards._locations("Remote", [place])
    else:
        remote = row.get("remote", False)
        if type(remote) is not bool:
            raise ValueError
        location = boards._locations(_label(row.get("location", ""), 500), None, remote)
    body = row.get("description", "")
    if not title or not company or len(location) > 500 or not isinstance(body, str) or len(body) > 100000:
        raise ValueError
    return {"url": url, "company": company, "title": title, "location": location, "status": "unverified",
            "description": boards._text(boards._description(row, None, "description"))}


def _read(source, titles, now, max_age, counts):
    feed = _FEEDS[source]
    data = boards._fetch_json(feed.host, feed.path)
    rows = data.get(feed.collection) if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > boards.MAX_JOBS:
        raise ValueError
    counts["received"] = len(rows)
    matches = {}
    for row in rows:
        try:
            opening = _opening(source, row)
        except ValueError:
            counts["invalid"] += 1
            continue
        if not any(search._matches(titles, opening["title"].casefold())):
            counts["unmatched"] += 1
            continue
        published = _published(source, row, now)
        age = (now.date() - published.date()).days if published else None
        if max_age is not None and (age is None or age > max_age):
            counts["undated" if age is None else "stale"] += 1
            continue
        key = opening["url"].rstrip("/")
        stamp = published.isoformat() if published else None
        if key in matches:
            counts["duplicates"] += 1
            # Use the same UTC ordering as the shortlist cap. Keep the first row on ties.
            if (stamp or "") <= (matches[key][1]["published"] or ""):
                continue
        freshness = {None: "unknown", 0: "today", 1: "1 day ago"}.get(age, f"{age} days ago")
        matches[key] = (opening, {"source": feed.name, "provider": source, "verified": False,
                                  "published": stamp, "age_days": age, "freshness": freshness})
    if rows and counts["invalid"] == len(rows):
        raise ValueError
    counts.update(status="ok", accepted=len(matches))
    return sorted(matches.values(), key=lambda pair: pair[1]["published"] or "", reverse=True)


def _report(text, titles, sources, max_age, limit):
    now = _now()
    coverage, groups, errors = {}, [], []
    attribution = []
    for source in sources:
        name = _FEEDS[source].name
        attribution.append(_REMOTIVE if source == "remotive" else "Jobs provided by Arbeitnow.")
        counts = coverage[source] = {
            "status": "failed", "received": 0, "invalid": 0, "unmatched": 0, "stale": 0,
            "undated": 0, "duplicates": 0, "accepted": 0, "ranked": 0, "shown": 0,
        }
        try:
            groups.append(_read(source, titles, now, max_age, counts))
        except (boards.BoardError, OSError, ValueError):
            errors.append(f"Could not read the {name} feed.")

    # Alternate sources before the shortlist cap so one busy feed cannot crowd out another.
    candidates = (pair for batch in zip_longest(*groups) for pair in batch if pair)
    openings, details = [], {}
    for opening, info in islice(candidates, _RANK_LIMIT):
        openings.append(opening)
        details[opening["url"]] = info
        coverage[info["provider"]]["ranked"] += 1
    jobs = []
    if openings:
        for job in shortlist.rank(text, openings)[:limit]:
            info = details[job["url"]]
            coverage[info["provider"]]["shown"] += 1
            # Keep the ranking and verification decision, without attachment or readiness assessments.
            fields = ("rank", "title", "company", "url", "location", "skills", "score", "decision")
            jobs.append({**{field: job[field] for field in fields}, **info})
    return {"mode": "feeds", "checked_at": now.isoformat(), "max_age_days": max_age,
            "coverage": coverage, "attribution": attribution, "jobs": jobs, "errors": errors}


def _available(report):
    return any(item["status"] == "ok" for item in report["coverage"].values())


def _render(report):
    if "coverage" not in report:
        return "\n".join(report["errors"])
    lines = ["Jobbird feeds | Manual review only", *report["attribution"]]
    for source, counts in report["coverage"].items():
        lines.append(f"{_FEEDS[source].name} | {counts['status']} | {counts['received']} received, "
                     f"{counts['invalid']} invalid, {counts['unmatched']} unrelated, "
                     f"{counts['stale']} stale and {counts['undated']} undated excluded, "
                     f"{counts['duplicates']} duplicates, {counts['accepted']} matches, "
                     f"{counts['ranked']} ranked, {counts['shown']} shown")
    lines.extend(report["errors"])
    for job in report["jobs"]:
        published = job["published"]
        when = "unknown"
        if published:
            when = published.replace("T", " ").replace("+00:00", " UTC") + " | " + job["freshness"]
        lines.extend(["", f"#{job['rank']} {job['title']} at {job['company']} | {job['source']}",
                      job["location"] or "Location not listed", job["url"],
                      f"Published | {when}", *priority.describe(job["decision"])])
    if not report["jobs"]:
        lines.append("No matches." if _available(report) else "All selected feeds unavailable.")
    return "\n".join(lines)


def command(args) -> int:
    error = "Select Arbeitnow or Remotive, a limit of 1 to 50 and an optional age of 1 to 365 days."
    try:
        if (not isinstance(args.source, list) or not args.source
                or any(type(s) is not str or s not in _FEEDS for s in args.source)
                or type(args.limit) is not int or args.limit not in _LIMITS
                or args.max_age is not None and (type(args.max_age) is not int or args.max_age not in _DAYS)):
            raise ValueError
        sources = tuple(dict.fromkeys(args.source))
        error = "Use a readable local resume with a supported target title."
        if not isinstance(args.resume, Path):
            raise ValueError
        text = resume.read_resume(args.resume)
        titles = resume.aliases(resume.infer(text).titles)
        error = "Could not rank the feed results."
        report = _report(text, titles, sources, args.max_age, args.limit)
        code = int(not _available(report))
    except (OSError, ValueError):
        report = {"mode": "feeds", "errors": [error]}
        code = 2
    print(json.dumps(report) if args.json else _render(report))
    return code
