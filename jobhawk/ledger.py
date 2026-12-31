"""Local, durable reservation of public job IDs before any submission."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory
import time
from urllib.parse import unquote, urlsplit

from . import alerts, links, sources, storage, workable


class Blocked(Exception):
    """A safe explanation for the applicant. Never continue on a journal error."""


_DUPLICATE = "An attempt is already recorded for this job."
_UNAVAILABLE = "Could not verify the local application journal. Application stopped."
_INVALID = "Use a supported public posting with a stable job ID."
_DAY = 86_400_000_000
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_UTC_END = (datetime.max.date() - _EPOCH.date()).days * _DAY + _DAY
_MAX_BYTES = 32 * 1024 * 1024
_MODES = ("auto", "review", "manual")
_REQUISITION = r"(?:(?:r|jr|req|j|job)-?)?[0-9]+(?:-[0-9]+)*"


@dataclass(frozen=True)
class _Posting:
    provider: str
    job: str
    company: str
    alias: str | None
    marker: str

    @property
    def key(self):
        # Workday tenants issue their own requisition numbers.
        return f"{self.company}:{self.job}" if self.provider == "workday" else self.job


def _company(value):
    if not isinstance(value, str) or not re.fullmatch(alerts._SLUG, value):
        raise ValueError("Use a short public company identifier.")
    return value.lower().replace("-", "").replace("_", "")


def _posting(url, company):
    info = links.identify(url)
    provider, canonical = info["provider"], info["url"]
    job, slug = info["id"], info["slug"]
    alias = _company(company) if company is not None else None
    if alias and alias.isdecimal():
        raise ValueError("Use a public company identifier containing a letter.")
    if info["kind"] != "job":
        raise ValueError(_INVALID)
    if provider == "linkedin":
        if alias is None:
            raise ValueError("Supply a public company identifier for LinkedIn jobs.")
        slug = alias
    elif provider == "workable":
        slug = workable.account(canonical)
        if not slug:
            raise ValueError(_INVALID)
        job = canonical.rstrip("/").rsplit("/", 1)[1].lower()
    elif provider == "workday":
        if not sources._listing(provider, canonical):
            raise ValueError(_INVALID)
        parts = urlsplit(canonical)
        slug = parts.hostname.split(".")[0]
        # Discard the location and title. Do not fall back to a path or title hash.
        job = unquote(parts.path).rstrip("/").rsplit("/", 1)[1].rsplit("_", 1)[-1].lower()
        if len(job) > 64 or not re.fullmatch(_REQUISITION, job):
            raise ValueError(_INVALID)
    elif provider not in ("lever", "greenhouse", "ashby"):
        raise ValueError(_INVALID)
    if provider in ("greenhouse", "linkedin"):
        job = job.lstrip("0") or "0"
    primary = _company(slug)
    marker = sha256(canonical.lower().encode("utf-8")).hexdigest() + ".attempt"
    return _Posting(provider, job, primary, alias if alias != primary else None, marker)


def identity(url: str, company=None) -> tuple[str, str, str]:
    """Return the provider, public job ID and normalized primary employer."""
    posting = _posting(url, company)
    return posting.provider, posting.job, posting.company


def _utc(value):
    return (_EPOCH + timedelta(microseconds=value)).replace(tzinfo=None).isoformat(" ") + " UTC"


_SCHEMA = (
    """CREATE TABLE applications (
        provider TEXT NOT NULL, job TEXT NOT NULL, company TEXT NOT NULL, alias TEXT,
        time INTEGER NOT NULL, next_allowed INTEGER NOT NULL,
        mode TEXT NOT NULL, status TEXT NOT NULL,
        PRIMARY KEY (provider, job)
    )""",
    "CREATE INDEX employer ON applications(company, next_allowed)",
    "CREATE INDEX alternative ON applications(alias, next_allowed)",
    "CREATE INDEX newest ON applications(time)",
)


def _valid(provider, job, company, alias, when, retry, mode, status):
    if (not isinstance(company, str) or not re.fullmatch("[a-z0-9]{1,100}", company)
            or not isinstance(job, str) or job.lower() != job or mode not in _MODES
            or status not in ("unconfirmed", "confirmed") or (mode == "manual" and status != "confirmed")
            or type(when) is not int or type(retry) is not int or not 0 <= when < retry < _UTC_END
            or (retry - when) % _DAY or retry - when > 365 * _DAY):
        return False
    if alias is not None and (not isinstance(alias, str) or not re.fullmatch("[a-z0-9]{1,100}", alias)
                              or alias.isdecimal() or alias == company):
        return False
    if provider in ("lever", "ashby"):
        return re.fullmatch(alerts._UUID, job)
    if provider in ("greenhouse", "linkedin"):
        return re.fullmatch("0|[1-9][0-9]{0,24}", job)
    if provider == "workable":
        return re.fullmatch(workable._CODE, job)
    if provider == "workday":
        tenant, _, number = job.partition(":")
        return tenant == company and len(number) <= 64 and re.fullmatch(_REQUISITION, number)
    return False


def _verify(db):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid LIMIT ?",
                        (len(_SCHEMA) + 1,))
    if (tuple(row[0] for row in schema) != _SCHEMA
            or db.execute("PRAGMA user_version").fetchone() != (1,)
            or db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",)):
        raise Blocked(_UNAVAILABLE)
    # Read-only SQLite integrity checks can skip CHECK constraints. Validate
    # every record, including ones a malformed employer key would hide from a lookup.
    if not all(_valid(*row) for row in db.execute("SELECT * FROM applications")):
        raise Blocked(_UNAVAILABLE)


def _initialize(path):
    folder = path.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        # SQLite syncs the containing directory, but the directory itself may be new.
        fd = os.open(folder.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    # Publish a complete empty schema without ever resetting an existing file,
    # including a truncated one. Concurrent initializers cannot replace the winner.
    with TemporaryDirectory(dir=folder) as directory:
        fresh = Path(directory) / path.name
        fresh.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(fresh)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for statement in _SCHEMA:
                db.execute(statement)
            db.execute("PRAGMA user_version=1")
        try:
            os.link(fresh, path)
        except FileExistsError:
            pass


def _stat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


@contextmanager
def _journal(folder, *, write=False, posting=None):
    try:
        # Approval can hold this path across form review. Check again on each open.
        if folder.parent.name == storage.NAME:
            storage.directory(folder.parent.parent)
        path = folder / "ledger.sqlite3"
        directory = _stat(folder)
        if directory and not stat.S_ISDIR(directory.st_mode):
            raise Blocked(_UNAVAILABLE)
        if posting and _stat(folder / posting.marker):
            raise Blocked(_DUPLICATE)
        file = _stat(path)
        if file is None:
            if any(_stat(path.with_name(path.name + suffix)) for suffix in ("-journal", "-wal", "-shm")):
                # A concurrent initializer may already have started a transaction.
                file = path.lstat()
        if file is None:
            if not write or not posting:
                yield None
                return
            _initialize(path)
            file = path.lstat()
        # Bound the integrity check on this local journal. Never prune attempts.
        if not stat.S_ISREG(file.st_mode) or not 0 < file.st_size <= _MAX_BYTES:
            raise Blocked(_UNAVAILABLE)
        # Even a reader may need SQLite to roll back an interrupted write.
        # mode=rw never creates a database if it disappeared after the stat.
        uri = path.absolute().as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4096)
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("PRAGMA synchronous=EXTRA")
                db.execute("PRAGMA fullfsync=ON")
            else:
                db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if write:
                pages = _MAX_BYTES // db.execute("PRAGMA page_size").fetchone()[0]
                if db.execute(f"PRAGMA max_page_count={pages}").fetchone() != (pages,):
                    raise Blocked(_UNAVAILABLE)
            _verify(db)
            yield db
            # An older client can claim a marker without taking SQLite's lock.
            # Recheck before commit. The sender still needs its exclusive claim.
            if posting and _stat(folder / posting.marker):
                raise Blocked(_DUPLICATE)
    except storage.UpgradeRequired as exc:
        raise Blocked(str(exc)) from None
    except (OSError, sqlite3.Error, UnicodeError, OverflowError):
        raise Blocked(_UNAVAILABLE) from None


def _check(db, posting):
    if db.execute("SELECT 1 FROM applications WHERE provider=? AND job=?",
                  (posting.provider, posting.key)).fetchone():
        raise Blocked(_DUPLICATE)
    retry = 0
    for name in (posting.company, posting.alias):
        if name:
            for field in ("company", "alias"):
                query = f"SELECT max(next_allowed) FROM applications WHERE {field}=?"
                retry = max(retry, db.execute(query, (name,)).fetchone()[0] or 0)
    now = int(time.time() * 1_000_000)
    if retry > now:
        raise Blocked(f"Employer cooldown in effect until {_utc(retry)}.")
    return now


def check(folder: Path, url: str, *, company=None) -> None:
    """Read-only preflight. Only reserve can authorize a new attempt."""
    posting = _posting(url, company)
    with _journal(folder, posting=posting) as db:
        if db is not None:
            _check(db, posting)


def reserve(folder: Path, url: str, *, mode, days=7, company=None) -> str:
    """Check and commit under one writer lock. Never release a lost receipt."""
    if type(mode) is not str or mode not in _MODES:
        raise ValueError("Choose auto, review or manual mode.")
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError("Choose a cooldown of 1 to 365 days.")
    posting = _posting(url, company)
    status = "confirmed" if mode == "manual" else "unconfirmed"
    with _journal(folder, write=True, posting=posting) as db:
        now = _check(db, posting)
        row = (posting.provider, posting.key, posting.company, posting.alias,
               now, now + days * _DAY, mode, status)
        if not _valid(*row):
            raise Blocked(_UNAVAILABLE)
        db.execute("INSERT INTO applications VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
    return f"{posting.provider}:{posting.key}"


def confirm(folder: Path, identifier: str) -> None:
    """Start the full reserved cooldown at the first definite receipt."""
    if not isinstance(identifier, str) or len(identifier) > 180:
        raise Blocked(_UNAVAILABLE)
    provider, _, job = identifier.partition(":")
    with _journal(folder, write=True) as db:
        if db is None:
            raise Blocked(_UNAVAILABLE)
        row = db.execute("SELECT time, next_allowed, status FROM applications WHERE provider=? AND job=?",
                         (provider, job)).fetchone()
        if row is None:
            raise Blocked(_UNAVAILABLE)
        when, retry, status = row
        if status == "confirmed":
            return
        delta = max(0, int(time.time() * 1_000_000) - when)
        if retry + delta >= _UTC_END:
            raise Blocked(_UNAVAILABLE)
        if db.execute("UPDATE applications SET time=?, next_allowed=?, status='confirmed' "
                      "WHERE provider=? AND job=?", (when + delta, retry + delta, provider, job)).rowcount != 1:
            raise Blocked(_UNAVAILABLE)


def recent(folder: Path, limit=20) -> list[dict]:
    """Return the newest 1 to 100 records without links or auxiliary aliases."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a history limit of 1 to 100.")
    with _journal(folder) as db:
        if db is None:
            return []
        rows = db.execute("SELECT time, provider, company, job, status, mode, next_allowed "
                          "FROM applications ORDER BY time DESC, rowid DESC LIMIT ?", (limit,))
        return [
            {"time": _utc(when), "provider": provider, "company": company, "job": job.rsplit(":", 1)[-1],
             "status": status, "mode": mode, "next_allowed": _utc(retry)}
            for when, provider, company, job, status, mode, retry in rows
        ]
