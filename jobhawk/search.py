"""Filter public listings, then select previously unseen results in rank order."""

from contextlib import closing, contextmanager
from dataclasses import replace
import re
import sqlite3

from . import boards, priority, review, shortlist, storage
from .config import Board, Config
from .boards import Posting


FORM_LIMIT = 5
ALERT_REASON = "Alert ID found on public board"


def _matches(phrases, *texts):
    for phrase in phrases:
        key = phrase.casefold()
        for text in texts:
            if key in text and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", text):
                yield phrase
                break


def match(config: Config, board: Board, job: Posting, *, person=None, resume_terms=None, rank=False,
          questions=None):
    title = job.title.casefold()
    required = next(_matches(config.titles, title), None)
    if not required or any(_matches(config.exclude, title)):
        return None
    reasons = [f"Title matches {required}"]
    if config.locations:
        location = next(_matches(config.locations, job.location.casefold()), None)
        if not location:
            return None
        reasons.append(f"Location matches {location}")
    hits = list(_matches(config.keywords, title, job.description.casefold()))
    if hits:
        reasons.append("Keywords match " + ", ".join(hits))

    keys = [job.url]
    if job.external_id:
        keys.append(f"{board.provider}/{board.slug}/{job.external_id}")
    result = {
        "company": board.company, "provider": board.provider, "slug": board.slug,
        "title": job.title, "location": job.location, "url": job.url,
        "score": len(hits), "reasons": reasons,
    }
    if rank:
        if person is not None:
            result["skills"] = review.compare(job.title + "\n" + job.description, resume_terms)
        result["decision"] = priority.evaluate(
            person, job.title, job.description, provider=board.provider, location=job.location,
            status="unverified" if board.provider == "himalayas" else "open",
            title_match=person is None or board.provider == "himalayas",
            skills=result.get("skills", {"matched": hits}), questions=questions,
        )
    return keys, result


def _sort(candidates, weight):
    weights = shortlist._group_weights((job for _, job, _ in candidates), weight)

    def order(candidate):
        keys, job, _ = candidate
        return (shortlist._rank_key(job, weights), job["location"].casefold(), job["url"],
                job["provider"], job["slug"], job["title"], job["location"], job["reasons"], keys)

    candidates.sort(key=order)


def _seen(db, keys):
    return any(db.execute("SELECT 1 FROM seen WHERE key=?", (key,)).fetchone() for key in keys)


def _refine(candidates, db, new, checks, person, terms, settings, weight=0):
    """Read a bounded set of public forms before opening the write transaction."""
    if not any(job.get("review_url") and job["provider"] == "greenhouse" for _, job, _ in candidates):
        return
    history = new and db.execute("SELECT 1 FROM sqlite_master WHERE name='seen'").fetchone()
    checked = {}
    limited = False
    for keys, job, original in candidates:
        url = job.get("review_url")
        if (not url or job["provider"] != "greenhouse" or job["decision"]["priority"] == "skip"
                or (history and _seen(db, keys))):
            continue
        if url not in checked and not limited and len(checked) < FORM_LIMIT:
            checks["attempted"] += 1
            try:
                posting, questions = review.check_form(job)
                if not questions or posting.title != job["title"]:
                    checks["failed"] += 1
                checked[url] = posting, questions
            except (OSError, boards.BoardError, ValueError) as exc:
                checked[url] = (None, None) if str(exc) in ("HTTP 404", "HTTP 410") else None
                checks["failed"] += 1
                if isinstance(exc, OSError) or str(exc) in ("HTTP 429", "Request timed out",
                                                            "Could not read board"):
                    limited = True
        if checked.get(url) is None:
            continue
        posting, questions = checked[url]
        if (posting is None or posting.title != job["title"] or
                (posting.location and job["location"] and posting.location != job["location"])):
            job["decision"] = priority.unconfirmed(job["decision"])
            continue
        # A question-only response supplements the board description.
        # Use the same evidence for fit, effort and keyword tie breakers.
        board = Board("greenhouse", job["slug"], job["company"])
        current = replace(posting, description=posting.description or original,
                          location=posting.location or job["location"])
        refreshed = match(settings, board, current, person=person, resume_terms=terms,
                          rank=True, questions=questions)
        if not refreshed:
            job["decision"] = priority.unconfirmed(job["decision"])
            continue
        _, updated = refreshed
        if ALERT_REASON in job["reasons"]:
            updated["reasons"].append(ALERT_REASON)
        updated["url"] = job["url"]
        job.update(updated)
    _sort(candidates, weight)


@contextmanager
def select(path, candidates, new, limit, checks, *, settings, person=None, terms=None, weight=0):
    """Lock across the seen check, delivery and insert. Failed output rolls back."""
    directory = storage.directory(path.parent)
    directory.mkdir(exist_ok=True)
    _sort(candidates, weight)
    with closing(sqlite3.connect(directory / "history.sqlite3", timeout=5)) as db, db:
        _refine(candidates, db, new, checks, person, terms, settings, weight)
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None:
            db.execute("CREATE TABLE seen (key TEXT PRIMARY KEY NOT NULL)")
        if db.execute("PRAGMA table_info(seen)").fetchall() != [(0, "key", "TEXT", 1, None, 1)]:
            raise sqlite3.DatabaseError("Incompatible history table")
        shown = set()
        jobs = []
        for keys, job, _ in candidates:
            if shown.intersection(keys):
                continue
            if new and _seen(db, keys):
                continue
            shown.update(keys)
            jobs.append(job)
            if len(jobs) == limit:
                break
        db.executemany("INSERT OR IGNORE INTO seen (key) VALUES (?)", ((key,) for key in shown))
        yield priority.numbered(jobs)


def demo():
    bio = "Senior Data Analyst\nBuilt sales dashboards in SQL. Automated revenue reports with Excel."
    entries = [
        ("Example Works", "Senior Data Analyst", "Build SQL dashboards. Automate sales reports in Excel.",
         [{"kind": "email", "minutes": 5}, {"kind": "form", "minutes": 25}]),
        ("Sample Labs", "Senior Data Analyst", "Build SQL dashboards. Automate sales reports in Excel.",
         [{"kind": "email", "minutes": 5}, {"kind": "form", "minutes": 25, "preference": "required"}]),
        ("Example Studio", "Data Analyst", "Analyze shipping costs with SQL and Excel.",
         [{"kind": "form", "minutes": 8}]),
        ("Sample Foods", "Data Analyst", "Analyze shipping costs with SQL and Excel.",
         [{"kind": "form", "minutes": 45}]),
    ]
    return shortlist.rank(bio, [
        {"url": f"https://example.com/jobs/{i}", "title": title, "company": company,
         "description": text, "routes": options, "status": "open", "location": "Remote"}
        for i, (company, title, text, options) in enumerate(entries, 1)
    ])
