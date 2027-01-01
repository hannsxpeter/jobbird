"""Local, durable reservation of public job IDs before any submission."""

from contextlib import closing, contextmanager, ExitStack
from contextvars import ContextVar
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

from . import alerts, application_log, links, sources, storage, workable


class Blocked(Exception):
    """A safe explanation for the applicant. Never continue on a journal error."""


_DUPLICATE = "An attempt is already recorded for this job."
_UNAVAILABLE = "Could not verify the local application journal. Application stopped."
_INVALID = "Use a supported public posting with a stable job ID."
_DAY = 86_400_000_000
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_UTC_END = (datetime.max.date() - _EPOCH.date()).days * _DAY + _DAY
_MAX_BYTES = 32 * 1024 * 1024
_MODES = ("auto", "review", "manual", "browser")
_EVIDENCE = ("unconfirmed", "sent", "confirmed")
_REHEARSAL = ContextVar("rehearsal", default=False)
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
    info = links.identify(application_log.posting_url(url))
    provider, canonical = info["provider"], info["url"]
    job, slug = info["id"], info["slug"]
    alias = _company(company) if company is not None else None
    if alias and alias.isdecimal():
        raise ValueError("Use a public company identifier containing a letter.")
    if provider in ("unknown", "icims", "smartrecruiters", "lever-eu") and alias:
        job = application_log.web_job(info)
        return _Posting("web", job, alias, None, job + ".attempt")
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

_LOG_SCHEMA = (
    "CREATE TABLE log_sync (path TEXT NOT NULL, parent TEXT NOT NULL, days INTEGER NOT NULL)",
    """CREATE TABLE logged (
        provider TEXT NOT NULL, job TEXT NOT NULL, day TEXT NOT NULL, date_only INTEGER NOT NULL,
        extra_day TEXT, extra_until INTEGER,
        PRIMARY KEY (provider, job)
    )""",
    """CREATE TABLE log_employers (
        provider TEXT NOT NULL, job TEXT NOT NULL, name TEXT NOT NULL,
        PRIMARY KEY (provider, job, name)
    )""",
    "CREATE INDEX logged_employer ON log_employers(name)",
)

_RECEIPT_SCHEMA = """CREATE TABLE log_receipts (
    digest TEXT NOT NULL PRIMARY KEY, provider TEXT NOT NULL, job TEXT NOT NULL, day TEXT NOT NULL
)"""

_OUTCOME_SCHEMA = (
    """CREATE TABLE log_outcomes (
        digest TEXT NOT NULL PRIMARY KEY, provider TEXT NOT NULL, job TEXT NOT NULL, day TEXT NOT NULL,
        kind TEXT NOT NULL, at INTEGER NOT NULL, UNIQUE(provider,job,day,kind,at)
    )""",
    "CREATE UNIQUE INDEX single_stage ON log_outcomes(provider,job,day,kind) WHERE kind!='interview_requested'",
)
_LOG_VERSIONS = (2, 3, 4)


def _version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def _valid(provider, job, company, alias, when, retry, mode, status):
    if (not isinstance(company, str) or not re.fullmatch("[a-z0-9]{1,100}", company)
            or not isinstance(job, str) or job.lower() != job or mode not in (*_MODES, "log")
            or status not in (_EVIDENCE if mode == "log" else ("unconfirmed", "confirmed"))
            or (mode == "manual" and status != "confirmed")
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
    if provider in ("web", "role"):
        return (mode == "log" or provider == "web" and mode in ("manual", "browser")) and re.fullmatch(
            "[a-f0-9]{64}", job)
    return False


def _verify(db):
    version = _version(db)
    expected = _SCHEMA + (_LOG_SCHEMA if version in _LOG_VERSIONS else ())
    if version in (3, 4):
        expected += (_RECEIPT_SCHEMA,)
    if version == 4:
        expected += _OUTCOME_SCHEMA
    schema = db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid LIMIT ?",
                        (len(expected) + 1,))
    if (version not in (1, *_LOG_VERSIONS) or tuple(row[0] for row in schema) != expected
            or db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",)):
        raise Blocked(_UNAVAILABLE)
    # Read-only SQLite integrity checks can skip CHECK constraints. Validate
    # every record, including ones a malformed employer key would hide from a lookup.
    if not all(_valid(*row) and (version != 1 or row[6] != "log")
               for row in db.execute("SELECT * FROM applications")):
        raise Blocked(_UNAVAILABLE)
    if version == 1:
        return None
    config = db.execute("SELECT * FROM log_sync LIMIT 2").fetchall()
    if len(config) != 1:
        raise Blocked(_UNAVAILABLE)
    path, parent, days = config[0]
    if (not isinstance(path, str) or not isinstance(parent, str) or type(days) is not int
            or not 1 <= days <= 365 or (not path and parent)
            or path and (not re.fullmatch(r"\d+:\d+", parent) or str(application_log.source_path(path)) != path)):
        raise Blocked(_UNAVAILABLE)
    for name, linked in db.execute(
            "SELECT e.name,l.day FROM log_employers e LEFT JOIN logged l USING(provider,job)"):
        if linked is None or not isinstance(name, str) or not re.fullmatch("[a-z0-9]{1,100}", name):
            raise Blocked(_UNAVAILABLE)
    for day, date_only, extra, until, when, retry, mode in db.execute(
            "SELECT l.day,l.date_only,l.extra_day,l.extra_until,a.time,a.next_allowed,a.mode "
            "FROM logged l LEFT JOIN applications a USING(provider,job)"):
        if (not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day)
                or date_only not in (0, 1) or when is None or (mode == "log" and not date_only)
                or date_only and mode not in ("log", "browser")):
            raise Blocked(_UNAVAILABLE)
        midnight = (datetime.fromisoformat(day).date() - _EPOCH.date()).days * _DAY + _DAY
        if date_only and abs(midnight - when) > _DAY:
            raise Blocked(_UNAVAILABLE)
        if extra is not None or until is not None:
            if (not isinstance(extra, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", extra)
                    or type(until) is not int or not 0 < until < _UTC_END
                    or mode == "log" and (extra >= day or until <= retry)):
                raise Blocked(_UNAVAILABLE)
            midnight = (datetime.fromisoformat(extra).date() - _EPOCH.date()).days * _DAY + _DAY
            if not midnight < until <= midnight + 366 * _DAY:
                raise Blocked(_UNAVAILABLE)
    if db.execute("SELECT 1 FROM logged LEFT JOIN log_employers USING(provider,job) "
                  "WHERE name IS NULL LIMIT 1").fetchone():
        raise Blocked(_UNAVAILABLE)
    if db.execute("SELECT 1 FROM applications a LEFT JOIN logged l USING(provider,job) "
                  "WHERE mode='log' AND l.day IS NULL LIMIT 1").fetchone():
        raise Blocked(_UNAVAILABLE)
    if version in (3, 4):
        if version == 3 and not db.execute("SELECT 1 FROM log_receipts LIMIT 1").fetchone():
            raise Blocked(_UNAVAILABLE)
        # A later attempt can advance the logged day and change its status.
        # The original receipt stays consumed against the earlier day.
        for digest, day, latest, mode, status in db.execute(
                "SELECT r.digest,r.day,l.day,a.mode,a.status FROM log_receipts r "
                "LEFT JOIN logged l USING(provider,job) LEFT JOIN applications a USING(provider,job)"):
            if (not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
                    or not isinstance(day, str) or not "1970-01-01" <= day < "9999-12-31"
                    or datetime.fromisoformat(day).date().isoformat() != day or latest is None
                    or mode == "log" and (day > latest or day == latest and status != "confirmed")):
                raise Blocked(_UNAVAILABLE)
    if version == 4:
        if not db.execute("SELECT 1 FROM log_outcomes LIMIT 1").fetchone():
            raise Blocked(_UNAVAILABLE)
        for digest, kind, at, day, latest, rejected, collision in db.execute(
                "SELECT o.digest,o.kind,o.at,o.day,l.day,t.at,"
                "r.digest IS NOT NULL AND (o.kind!='application_received' OR "
                "(r.provider,r.job,r.day)!=(o.provider,o.job,o.day)) FROM log_outcomes o "
                "LEFT JOIN logged l USING(provider,job) LEFT JOIN log_receipts r USING(digest) "
                "LEFT JOIN log_outcomes t ON (t.provider,t.job,t.day)=(o.provider,o.job,o.day) AND t.kind='rejected'"):
            if (not application_log.Outcome(digest, kind, at).valid(day) or latest is None or day > latest
                    or collision or kind == "interview_requested" and rejected is not None
                    and (type(rejected) is not int or at >= rejected)):
                raise Blocked(_UNAVAILABLE)
    return config[0]


def _initialize(path):
    folder = path.parent
    if folder.parent.name == storage.NAME:
        folder.parent.mkdir(mode=0o700, exist_ok=True)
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
        if os.name == "nt":
            from . import reports
            os.close(reports._private(str(fresh), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        else:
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
def rehearsal():
    """Include the latest log in a CLI rehearsal without persisting the preview."""
    token = _REHEARSAL.set(True)
    try:
        yield
    finally:
        _REHEARSAL.reset(token)


@contextmanager
def _journal(folder, *, write=False, posting=None, refresh=True, create=False, read_only=False):
    try:
        if read_only and (write or refresh or create):
            raise Blocked(_UNAVAILABLE)
        # Approval can hold this path across form review. Check again on each open.
        if folder.parent.name == storage.NAME:
            storage.directory(folder.parent.parent)
        if create:
            application_log.check_destination(folder)
        path = folder / "ledger.sqlite3"
        enrollment = folder / "log-sync.enrolled"
        directory = _stat(folder)
        if directory and not stat.S_ISDIR(directory.st_mode):
            raise Blocked(_UNAVAILABLE)
        marked = posting and _stat(folder / posting.marker)
        file = _stat(path)
        if file is None:
            if _stat(enrollment) is not None:
                raise Blocked(_UNAVAILABLE)
            if any(_stat(path.with_name(path.name + suffix)) for suffix in ("-journal", "-wal", "-shm")):
                # A concurrent initializer may already have started a transaction.
                file = path.lstat()
        if file is None:
            if marked:
                raise Blocked(_DUPLICATE)
            if not write or not (posting or create):
                yield None
                return
            _initialize(path)
            file = path.lstat()
        # Bound the integrity check on this local journal. Never prune attempts.
        if not stat.S_ISREG(file.st_mode) or not 0 < file.st_size <= _MAX_BYTES:
            raise Blocked(_UNAVAILABLE)
        # Ordinary reads may need SQLite to roll back an interrupted write.
        # Strict previews must refuse when that would require a write.
        uri = path.absolute().as_uri() + ("?mode=ro" if read_only else "?mode=rw")
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db, ExitStack() as stack:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4096)
            db.execute("PRAGMA trusted_schema=OFF")
            # Keep original unbound preflights read-only. If setup races this
            # read, the transaction below must see either v1 or a writer lock.
            preview = not write and _REHEARSAL.get()
            if refresh and not write and not preview:
                write = _version(db) in _LOG_VERSIONS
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
            config = _verify(db)
            enrolled = _stat(enrollment)
            if (config is None) != (enrolled is None):
                raise Blocked(_UNAVAILABLE)
            if enrolled is not None:
                application_log.private_journal(enrollment)
                if enrolled.st_size:
                    raise Blocked(_UNAVAILABLE)
            source = None
            if config is not None or create:
                application_log.private_journal(path)
            if refresh and config and config[0]:
                if preview:
                    copy = stack.enter_context(closing(sqlite3.connect(":memory:")))
                    db.backup(copy)
                    db = copy
                elif not write:
                    raise Blocked(_UNAVAILABLE)
                source, table = _read_log(config[0], config[1])
                _import(db, table, config[2], preview=preview)
            if not marked:
                yield db
            if source:
                source.verify()
            if config is not None or create:
                application_log.private_journal(path)
                if not os.path.samestat(file, path.lstat()):
                    raise Blocked(_UNAVAILABLE)
                # Mark first enrollment before commit under the SQLite writer
                # lock. Losing either half must block, even after disconnection.
                if enrolled is None:
                    application_log.mark_enrolled(enrollment)
                elif not os.path.samestat(enrolled, enrollment.lstat()):
                    raise Blocked(_UNAVAILABLE)
            # An older client can claim a marker without taking SQLite's lock.
            # Recheck before commit. The sender still needs its exclusive claim.
            if not marked and posting and _stat(folder / posting.marker):
                raise Blocked(_DUPLICATE)
        if marked:
            raise Blocked(_DUPLICATE)
    except storage.UpgradeRequired as exc:
        raise Blocked(str(exc)) from None
    except application_log.Invalid as exc:
        if not refresh:
            raise
        raise Blocked(str(exc)) from None
    except (OSError, sqlite3.Error, ValueError, OverflowError):
        raise Blocked(_UNAVAILABLE) from None


def _historical(entry):
    try:
        if not entry.urls:
            return _Posting("role", entry.role, entry.company, None, "")
        postings = [_posting(url, entry.company) for url in entry.urls]
        if len({(p.provider, p.key, p.company) for p in postings}) != 1:
            raise ValueError
        return postings[0]
    except ValueError:
        raise application_log.Invalid(entry.line) from None


def _read_log(path, parent=None):
    source, (entries, skipped) = application_log.read(path, parent)
    return source, ([(entry, _historical(entry)) for entry in entries], skipped)


def _receipt_binding(folder, db):
    """Pin both halves of enrollment across stdin and before publishing the log."""
    if db is None or _version(db) not in _LOG_VERSIONS:
        raise Blocked(_UNAVAILABLE)
    source = db.execute("SELECT path,parent FROM log_sync").fetchone()
    if not source[0]:
        raise Blocked(_UNAVAILABLE)
    journal = application_log.private_journal(folder / "ledger.sqlite3")
    enrolled = application_log.private_journal(folder / "log-sync.enrolled")
    if enrolled.st_size:
        raise Blocked(_UNAVAILABLE)
    return source, (journal.st_dev, journal.st_ino, enrolled.st_dev, enrolled.st_ino, enrolled.st_ctime_ns)


def _receipt_target(db, digest):
    if _version(db) in (3, 4):
        return db.execute("SELECT provider,job,day FROM log_receipts WHERE digest=?", (digest,)).fetchone()
    return None


def _bind_receipt(db, entry, posting, digest, *, preview=False):
    """Keep a message bound to its original posting and day across source changes."""
    target = posting.provider, posting.key, entry.day
    prior = _receipt_target(db, digest)
    if prior is not None and prior != target:
        raise application_log.Invalid(entry.line)
    if prior is not None:
        return
    if _outcome_target(db, digest):
        raise application_log.Invalid(entry.line)
    if preview:
        return
    if _version(db) == 2:
        db.execute(_RECEIPT_SCHEMA)
        db.execute("PRAGMA user_version=3")
    db.execute("INSERT INTO log_receipts VALUES (?,?,?,?)", (digest, *target))


def _outcome_target(db, digest):
    if _version(db) == 4:
        return db.execute("SELECT provider,job,day,kind,at FROM log_outcomes WHERE digest=?", (digest,)).fetchone()


def _outcomes(db, target):
    if _version(db) != 4:
        return {}
    return dict(db.execute("SELECT kind,max(at) FROM log_outcomes WHERE provider=? AND job=? AND day=? "
                           "GROUP BY kind", target))


def _reservation_floor(when, status, date_only):
    # Confirmation can replace the native reservation clock. A date-only time
    # is the following midnight, never an exact attempt time.
    return when // 1_000_000 if status == "unconfirmed" and not date_only else 0


def _same_attempt(db, entry, p, company, alias, day, when, date_only):
    # Independent native confirmation can move the reservation clock. A previous
    # binding still proves the original application day for that exact posting.
    if (company, alias, day) != (p.company, p.alias, entry.day):
        return False
    return bool(date_only or datetime.fromtimestamp(when // 1_000_000).date().isoformat() == day
                or _outcomes(db, (p.provider, p.key, day)))


def _bind_outcome(db, entry, posting, event, *, attempt=None):
    """Bind each message once. Only a paired confirmation can share a receipt digest."""
    target = posting.provider, posting.key, entry.day
    record = *target, event.kind, event.at
    prior = _outcome_target(db, event.digest)
    if prior is not None:
        if prior != record:
            raise application_log.Invalid(entry.line)
        return
    if attempt:
        company, alias, when, _, mode, status, day, date_only, _, _ = attempt
        if mode != "log" and not _same_attempt(db, entry, posting, company, alias, day, when, date_only):
            raise application_log.Invalid(entry.line)
        if event.at < _reservation_floor(when, status, date_only):
            raise application_log.Invalid(entry.line)
    receipt = _receipt_target(db, event.digest)
    stages = _outcomes(db, target)
    if receipt and (receipt != target or event.kind != "application_received" or entry.used != event.digest):
        raise application_log.Invalid(entry.line)
    if event.kind == "interview_requested":
        if "rejected" in stages or event.at <= stages.get(event.kind, -1):
            raise application_log.Invalid(entry.line)
    elif event.kind in stages:
        raise application_log.Invalid(entry.line)
    stages[event.kind] = event.at
    if stages.get("interview_requested", -1) >= stages.get("rejected", _UTC_END):
        raise application_log.Invalid(entry.line)
    if _version(db) == 2:
        db.execute(_RECEIPT_SCHEMA)
    if _version(db) != 4:
        for statement in _OUTCOME_SCHEMA:
            db.execute(statement)
        db.execute("PRAGMA user_version=4")
    db.execute("INSERT INTO log_outcomes VALUES (?,?,?,?,?,?)", (event.digest, *record))


def _import(db, table, days, *, preview=False):
    """Historical evidence never grants permission. Keep a single row per job."""
    entries, skipped = table
    rows = dict(imported=[], reconciled=[], unchanged=[], skipped=skipped)
    for entry, p in entries:
        if entry.used:
            _bind_receipt(db, entry, p, entry.used, preview=preview)
        key = p.provider, p.key
        prior = db.execute(
            "SELECT a.company,a.alias,time,next_allowed,mode,status,l.day,l.date_only,l.extra_day,l.extra_until "
            "FROM applications a "
            "LEFT JOIN logged l USING(provider,job) WHERE a.provider=? AND a.job=?", key).fetchone()
        for event in entry.outcomes:
            _bind_outcome(db, entry, p, event, attempt=prior)
        # Even a stale or same-day observation may supply a new employer name.
        names = db.executemany("INSERT INTO log_employers VALUES (?,?,?) ON CONFLICT DO NOTHING",
                               [(*key, name) for name in (p.company, p.alias) if name])
        outcome = "reconciled" if names.rowcount else "unchanged"
        bound = entry.bound
        if prior is None:
            day, date_only, extra, until = entry.day, 1, None, None
            row = (*key, p.company, p.alias, bound, bound + days * _DAY, "log", entry.status)
            if not _valid(*row):
                raise application_log.Invalid(entry.line)
            db.execute("INSERT INTO applications VALUES (?,?,?,?,?,?,?,?)", row)
            outcome = "imported"
        else:
            company, alias, when, retry, mode, status, day, date_only, extra, until = prior
            latest = max(day or "", extra or "")
            if entry.day < latest:
                rows[outcome].append(entry.line)
                continue
            # A stale note or sent email cannot supply a receipt. Do not
            # confirm a native in-flight attempt behind the browser's back.
            # Mail markers can replay a log-only update after an interrupted
            # commit. They are never evidence for a browser reservation.
            if entry.used and mode == "log" and day == entry.day and (
                    status == "sent" or (company, alias) != (p.company, p.alias)):
                raise application_log.Invalid(entry.line)
            receipt = (not entry.used and mode == "browser" and status == "unconfirmed"
                       and bound > when and entry.status == "confirmed" and company == p.company
                       and (alias is None or alias in (p.company, p.alias)))
            later = (mode != "log" and entry.day > latest and entry.day > (day if date_only else
                     datetime.fromtimestamp(when // 1_000_000).date().isoformat()))
            # An email may first appear after reconciliation, even in a later sync.
            email = (mode == "browser" and date_only and entry.status == "sent"
                     and entry.day == day and extra != day)
            updated = day != entry.day or _EVIDENCE.index(entry.status) > _EVIDENCE.index(status)
            if receipt or mode == "log" and updated:
                if receipt:
                    deadline = bound + (retry - when)
                    if not later and extra is None:
                        # Remember that the reservation day already has its own wait.
                        extra, until = entry.day, deadline
                elif day == entry.day:
                    bound, deadline = when, retry
                else:
                    # New day, new policy. Keep an older promise only until
                    # its original deadline, never restart its duration.
                    deadline = bound + days * _DAY
                    if retry > (until or 0):
                        extra, until = day, retry
                    if until <= deadline:
                        extra, until = None, None
                db.execute("UPDATE applications SET time=?, next_allowed=?, status=? WHERE provider=? AND job=?",
                           (bound, deadline, entry.status, *key))
                day, date_only = entry.day, 1
                outcome = "reconciled"
            elif later or email:
                extra, until = entry.day, max(until or 0, bound + days * _DAY)
                outcome = "reconciled"
            elif day:
                rows[outcome].append(entry.line)
                continue
        db.execute("INSERT INTO logged VALUES (?,?,?,?,?,?) ON CONFLICT(provider,job) "
                   "DO UPDATE SET day=excluded.day, date_only=excluded.date_only, "
                   "extra_day=excluded.extra_day, extra_until=excluded.extra_until",
                   (*key, day or entry.day, date_only or 0, extra, until))
        rows[outcome].append(entry.line)
    return {"rows": rows, **{k: len(v) for k, v in rows.items()}}


def _days(days):
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError("Choose a cooldown of 1 to 365 days.")


def sync_log(folder, path, *, days=7, dry_run=False):
    """Preview in memory or atomically bind a validated source and import it."""
    _days(days)
    try:
        source, table = _read_log(path)
    except application_log.Invalid:
        raise
    except (OSError, ValueError, OverflowError):
        raise application_log.Invalid() from None

    def sync(db):
        source.verify()
        if _version(db) == 1:
            for sql in _LOG_SCHEMA:
                db.execute(sql)
            db.execute("PRAGMA user_version=2")
        db.execute("DELETE FROM log_sync")
        db.execute("INSERT INTO log_sync VALUES (?,?,?)", (str(source.path), source.parent, days))
        result = _import(db, table, days, preview=dry_run)
        source.verify()
        return dict(result, dry_run=dry_run)

    with _journal(folder, write=not dry_run, create=not dry_run, refresh=False) as db:
        if not dry_run:
            return sync(db)
        with closing(sqlite3.connect(":memory:")) as preview:
            if db is None:
                for sql in _SCHEMA:
                    preview.execute(sql)
                preview.execute("PRAGMA user_version=1")
            else:
                db.backup(preview)
            return sync(preview)


def stop_log_sync(folder):
    """Disable future reads even if the source is missing. Retain all evidence."""
    with _journal(folder, write=True, refresh=False) as db:
        if db is not None and _version(db) in _LOG_VERSIONS:
            db.execute("UPDATE log_sync SET path='', parent=''")


def _conflict(db, posting, now, *, own=None):
    key = posting.provider, posting.key
    row = db.execute("SELECT * FROM applications WHERE provider=? AND job=?", key).fetchone()
    synced = _version(db) in _LOG_VERSIONS
    if row != own or (own and synced and db.execute(
            "SELECT 1 FROM logged WHERE provider=? AND job=?", key).fetchone()):
        return _DUPLICATE
    # Expired records still establish aliases. Visit each name once, with
    # at most three indexed lookups per name in the size-limited journal.
    fields = ("a.company", "a.alias") + (("e.name",) if synced else ())
    join = ("LEFT JOIN logged l USING(provider,job) LEFT JOIN log_employers e USING(provider,job)"
            if synced else "")
    deadline = "max(a.next_allowed,coalesce(l.extra_until,0))" if synced else "a.next_allowed"
    query = f"SELECT a.provider,a.job,{deadline},{','.join(fields)} FROM applications a {join}"
    pending = {posting.company, posting.alias} - {None}
    seen, retry = set(), 0
    while pending:
        name = pending.pop()
        seen.add(name)
        for field in fields:
            for provider, job, until, *names in db.execute(f"{query} WHERE {field}=?", (name,)):
                pending.update(n for n in names if n and n not in seen)
                if (provider, job) != key:
                    retry = max(retry, until)
    if retry > now:
        return f"Employer cooldown in effect until {_utc(retry)}."


def check(folder: Path, url: str, *, company=None) -> None:
    """Refresh an opted-in log, without reserving or authorizing anything."""
    posting = _posting(url, company)
    with _journal(folder, posting=posting) as db:
        error = db is not None and _conflict(db, posting, int(time.time() * 1_000_000))
    # A refusal must still commit newly discovered historical evidence.
    if error:
        raise Blocked(error)


def reserve(folder: Path, url: str, *, mode, days=7, company=None, with_row=False):
    """Check and commit under one writer lock. Never release a lost receipt."""
    if type(mode) is not str or mode not in _MODES or (mode == "browser" and company is None):
        raise ValueError("Choose an application mode and supply a company for browser reservations.")
    _days(days)
    posting = _posting(url, company)
    if posting.provider == "web" and mode not in ("manual", "browser"):
        raise ValueError(_INVALID)
    status = "confirmed" if mode == "manual" else "unconfirmed"
    with _journal(folder, write=True, posting=posting) as db:
        now = int(time.time() * 1_000_000)
        error = _conflict(db, posting, now)
        if not error:
            row = (posting.provider, posting.key, posting.company, posting.alias,
                   now, now + days * _DAY, mode, status)
            if not _valid(*row):
                raise Blocked(_UNAVAILABLE)
            db.execute("INSERT INTO applications VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
    if error:
        raise Blocked(error)
    identifier = f"{posting.provider}:{posting.key}"
    return (identifier, row) if with_row else identifier


def reserved(folder, url, company, row, *, email=False):
    """Recheck the exact in-flight reservation, excluding only its own wait."""
    if not row or row[6] not in ("auto", "review") or row[7] != "unconfirmed":
        return False
    posting = _posting(url, company)
    if row[:4] != (posting.provider, posting.key, posting.company, posting.alias):
        return False
    # Only the Lever form owns a legacy marker. CV email must still refuse one.
    owns_marker = posting.provider == "lever" and not email
    with _journal(folder, posting=None if owns_marker else posting) as db:
        if db is None or owns_marker and not _stat(folder / posting.marker):
            return False
        return not _conflict(db, posting, int(time.time() * 1_000_000), own=row)


def confirm_browser(folder, url, company):
    if company is None:
        raise ValueError
    posting = _posting(url, company)
    confirm(folder, f"{posting.provider}:{posting.key}", browser=posting)


def confirm(folder: Path, identifier: str, *, browser=None) -> None:
    """Start the full reserved cooldown at the first definite receipt."""
    if not isinstance(identifier, str) or len(identifier) > 180:
        raise Blocked(_UNAVAILABLE)
    provider, _, job = identifier.partition(":")
    with _journal(folder, write=True) as db:
        if db is None:
            raise Blocked(_UNAVAILABLE)
        row = db.execute("SELECT time, next_allowed, status, mode, company, alias FROM applications "
                         "WHERE provider=? AND job=?", (provider, job)).fetchone()
        if (row is None or row[3] == "log" or (row[3] == "browser") != (browser is not None)
                or browser and row[4:] != (browser.company, browser.alias)):
            raise Blocked(_UNAVAILABLE)
        when, retry, status = row[:3]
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
        dates = _version(db) in _LOG_VERSIONS
        columns = "max(a.next_allowed,coalesce(l.extra_until,0)),l.day,l.date_only" if dates else "a.next_allowed,NULL,NULL"
        join = "LEFT JOIN logged l USING(provider,job)" if dates else ""
        rows = db.execute(f"SELECT a.time,a.provider,a.company,a.job,a.status,a.mode,{columns} "
                          f"FROM applications a {join} ORDER BY a.time DESC, a.rowid DESC LIMIT ?", (limit,))
        return [
            {"provider": provider, "company": company, "job": job.rsplit(":", 1)[-1],
             "status": status, "mode": mode, "next_allowed": _utc(retry),
             **({"time": day, "precision": "date"} if date_only else {"time": _utc(when)}),
             **_latest_outcome(db, (provider, job, day))}
            for when, provider, company, job, status, mode, retry, day, date_only in rows
        ]


def _latest_outcome(db, target):
    stages = _outcomes(db, target)
    for kind in ("rejected", "interview_requested", "application_received"):
        if kind in stages:
            return dict(outcome=kind, outcome_at=stages[kind])
    return {}
