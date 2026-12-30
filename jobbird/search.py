"""Filter public listings, then select previously unseen results in rank order."""

from contextlib import closing, contextmanager
import re
import sqlite3

from .config import Board, Config
from .boards import Posting


RANKING = "One point per distinct keyword in the title or description. Ties sort by company, title, location and link."


def _matches(phrases, *texts):
    for phrase in phrases:
        key = phrase.casefold()
        for text in texts:
            if key in text and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", text):
                yield phrase
                break


def match(config: Config, board: Board, job: Posting):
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
    return keys, result


def _order(candidate):
    keys, job = candidate
    return (-job["score"], job["company"].casefold(), job["title"].casefold(),
            job["location"].casefold(), job["url"], job["provider"], job["slug"],
            job["title"], job["location"], job["reasons"], keys)


@contextmanager
def select(path, candidates, new, limit):
    """Lock across the seen check, delivery and insert. Failed output rolls back."""
    directory = path.parent / ".jobbird"
    directory.mkdir(exist_ok=True)
    candidates.sort(key=_order)
    with closing(sqlite3.connect(directory / "history.sqlite3", timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None:
            db.execute("CREATE TABLE seen (key TEXT PRIMARY KEY NOT NULL)")
        if db.execute("PRAGMA table_info(seen)").fetchall() != [(0, "key", "TEXT", 1, None, 1)]:
            raise sqlite3.DatabaseError("Incompatible history table")
        shown = set()
        jobs = []
        for keys, job in candidates:
            if shown.intersection(keys):
                continue
            if new and any(db.execute("SELECT 1 FROM seen WHERE key=?", (key,)).fetchone()
                           for key in keys):
                continue
            shown.update(keys)
            jobs.append(job)
            if len(jobs) == limit:
                break
        db.executemany("INSERT OR IGNORE INTO seen (key) VALUES (?)", ((key,) for key in shown))
        yield jobs


def demo():
    board = Board("greenhouse", "sample", "Example Works")
    config = Config(("Engineer", "Designer"), (board,), ("Canada",), keywords=("Python", "SQL"))
    rows = [
        Posting("Product Designer", "Toronto, Canada", "https://example.com/jobs/design"),
        Posting("Python Engineer", "Remote, Canada", "https://example.com/jobs/engineering", "SQL"),
    ]
    return [job for _, job in sorted((match(config, board, row) for row in rows), key=_order)]
