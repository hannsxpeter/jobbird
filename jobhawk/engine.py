"""Single-posting browser submissions and durable pacing for the opted-in local runner."""

from contextlib import closing, contextmanager, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
from threading import Lock
import time

from . import apply, approval, ledger, preparation, resume
from .platforms import BROWSER, board, enrollment


class Blocked(Exception):
    """Safe to report without disclosing local details."""


class PreflightHold(tuple):
    """A vacancy refusal before any application claim, fill or delivery."""

    __slots__ = ()

    def __new__(cls, reason: str):
        return super().__new__(cls, ("held", reason))


_ELIGIBILITY = Lock()
_HELD = ("held", "Could not verify the posting, authorization or application details.")
_UNCERTAIN = ("uncertain", "Submission or local confirmation is uncertain. Do not retry.")


def _target(url, platforms=None):
    if type(url) is not str:
        raise ValueError
    info = apply._target(url, False)
    enrolled = ["lever"] if platforms is None else enrollment(platforms)
    if info["kind"] != "job" or info["url"] != url or info["provider"] not in enrolled:
        raise ValueError
    return info


def _days(days):
    return type(days) is int and 1 <= days <= 365


def _inputs(contacts, attachment, guest):
    if type(contacts) is not dict or type(attachment) is not dict or len(contacts) > 6 or len(attachment) != 3:
        raise ValueError
    values, file = contacts.copy(), attachment.copy()
    required = {"name", "email"}
    if guest:
        required.update(("first_name", "last_name"))
    if (not required <= values.keys() <= required | {"phone", "location"}
            or (guest and values["name"] != values["first_name"] + " " + values["last_name"])
            or file.keys() != {"name", "mimeType", "buffer"}
            or not all(type(s) is str and 0 < len(s) <= 255 and s.strip() and s.isprintable()
                       for s in (*values.values(), file["name"], file["mimeType"]))
            or not apply._EMAIL.fullmatch(values["email"])
            or ("phone" in values and not apply._PHONE.fullmatch(values["phone"]))
            or re.search(r'[/\\"<>:|?*]', file["name"])
            or apply._TYPES.get(Path(file["name"]).suffix.lower()) != file["mimeType"]
            or type(file["buffer"]) is not bytes or not 0 < len(file["buffer"]) <= resume._MAX_FILE):
        raise ValueError
    return values, file


def _selection(package, text, attachment, contacts, guest):
    """Bind the selected inputs and copy any generated document before the first board read."""
    description = package.description
    if (type(description) is not str or not 0 < len(description) <= 100000 or not description.strip()
            or type(package.text) is not str or package.text != text
            or type(package.attachment) is not dict or package.attachment != attachment
            or package.variant not in ("original", "tailored")
            or type(package.ats) is not dict or package.ats.get("status") != "ready"
            or type(package.suitability) is not dict or package.suitability.get("ready") is not True):
        raise ValueError
    letter, body = package.letter, package.body
    if letter is None:
        if body is not None:
            raise ValueError
        return description, None
    _, letter = _inputs(contacts, letter, guest)
    if (letter["mimeType"] != apply._TYPES[".docx"] or not letter["buffer"].startswith(b"PK\x03\x04")
            or letter["name"].casefold() == attachment["name"].casefold()
            or letter["buffer"] == attachment["buffer"]
            or type(body) is not str or not 0 < len(body) <= resume._MAX_TEXT or not body.strip()
            or body.casefold().split() == text.casefold().split()
            or resume._docx(letter["buffer"]).split() != body.split()):
        raise ValueError
    return description, letter if guest else None


def submit(url: str, text: str, attachment: dict, contacts: dict, *, allowed, role: str,
           location: str, days=7, platforms=None, dispatch=None, package=None, on_letter=None) -> tuple[str, str]:
    """The caller supplies a locked dispatch(check) context for guest and tailored forms."""
    def preflight_hold(check):
        # A vacancy refusal cannot override a concurrent revocation or history failure.
        ledger.check(apply._folder(), url)
        if check() is True:
            return PreflightHold("The public posting or form did not meet all authorized application requirements.")
        return _HELD

    grant = None
    try:
        if (not _days(days) or type(text) is not str or not 0 < len(text) <= resume._MAX_TEXT
                or not text.strip() or not callable(allowed)
                or any(type(s) is not str or not 0 < len(s) <= limit or not s.strip() or not s.isprintable()
                       for s, limit in ((role, 500), (location, 4096)))):
            return _HELD
        info = _target(url, platforms)
        guest = info["provider"] != "lever"
        if (guest or package is not None) and not callable(dispatch):
            return _HELD
        contacts, attachment = _inputs(contacts, attachment, guest)
        if guest and package is None:
            from . import ats
            if ats.assess(text, attachment=attachment)["status"] == "blocked":
                return _HELD
        if allowed() is not True:
            return "held", "The recurring authorization is not active."
        eligibility = {}
        description = letter = None
        letter_required = False
        if package is not None:
            letter_required = getattr(package, "letter_required", False)
            if type(letter_required) is not bool or (letter_required and (not guest or not callable(on_letter))):
                return _HELD
            description, letter = _selection(package, text, attachment, contacts, guest)
            if on_letter is not None and not callable(on_letter):
                return _HELD
            # An optional upload control can accept a mandatory letter. A contrary
            # instruction in the posting itself requires manual review.
            if letter_required and (letter is None or "optional" in preparation._directions(description)):
                return _HELD
            eligibility = dict(selected=attachment, allow_letter=letter is not None)
        try:
            ledger.check(apply._folder(), url)
        except ledger.Blocked as exc:
            approval._propagate_interrupt(exc)
            return "held", "Local application history did not clear this posting and employer."
        # The interactive eligibility helper prints on refusal. Keep the runner's
        # JSON channel clean and serialize these short-lived stdout redirections.
        with _ELIGIBILITY:
            if allowed() is not True:
                return _HELD
            with redirect_stdout(StringIO()):
                try:
                    job = apply._eligible(info, text, auto=True, discovered=True, **eligibility)
                except approval._PUBLIC_ERRORS as exc:
                    approval._propagate_interrupt(exc)
                    job = None
        if (job is None or job.url != url or job.title.casefold() != role.casefold()
                or job.location != location or (package is not None and job.description != description)):
            return preflight_hold(allowed)
        grant = approval._Recurring(info, job, contacts, attachment, days, allowed, guest=guest, dispatch=dispatch,
                                    letter=letter, on_letter=on_letter, letter_required=letter_required)
        code = grant.submit()
        if grant.attempted and type(code) is int and code == 0:
            return "submitted", BROWSER[info["provider"]] + " confirmed the application."
        if grant.preflight_hold is True and grant.action_started is False and grant.attempted is False:
            return preflight_hold(grant.check)
    except Exception as exc:
        # Never expose board text, browser errors, local paths or callback details.
        approval._propagate_interrupt(exc)
    return _UNCERTAIN if grant is not None and grant.attempted else _HELD


_UNAVAILABLE = "Could not verify the shared pacing ledger. Stop and check local history."
_INVALID = "Invalid recurring action, target or pacing limits."
_HOUR = 3_600_000_000
_MAX_BYTES = 32 * 1024 * 1024
_SCHEMA = (
    "CREATE TABLE state (created INTEGER NOT NULL, checksum TEXT NOT NULL)",
    """CREATE TABLE actions (
        seq INTEGER PRIMARY KEY, ticket TEXT NOT NULL UNIQUE,
        job TEXT NOT NULL UNIQUE, company TEXT NOT NULL, recipient TEXT UNIQUE,
        hours INTEGER NOT NULL, days INTEGER NOT NULL, stamp INTEGER NOT NULL, status TEXT NOT NULL
    )""",
    "CREATE INDEX employer ON actions(company, seq)",
)


def _require(ok):
    if not ok:
        raise Blocked(_UNAVAILABLE)


def _stat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _directory(folder, enroll):
    _require(isinstance(folder, Path))
    folder = folder.absolute()
    _require(folder.name and ".." not in folder.parts)
    # On macOS the system's temporary roots are aliases for /private.
    if sys.platform == "darwin" and folder.parts[1] in ("tmp", "var"):
        folder = Path("/private", *folder.parts[1:])
    for parent in (*reversed(folder.parents), folder):
        info = _stat(parent)
        if info is None:
            _require(enroll)
            parent.mkdir(mode=0o700, exist_ok=True)
            info = parent.lstat()
            if os.name == "posix":
                _sync_directory(parent.parent)
        _require(stat.S_ISDIR(info.st_mode) and not _reparse(info))
    return folder


def _reparse(info):
    return getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _sync_directory(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _regular(info):
    _require(stat.S_ISREG(info.st_mode) and not _reparse(info) and info.st_nlink == 1)
    if os.name == "posix":
        _require(info.st_uid == os.getuid() and not info.st_mode & 0o077)
    _require(info.st_size <= _MAX_BYTES)


def _files(path):
    directory = path.parent.lstat()
    _require(stat.S_ISDIR(directory.st_mode) and not _reparse(directory))
    if os.name == "posix":
        _require(directory.st_uid == os.getuid() and not directory.st_mode & 0o022)
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar = _stat(path.with_name(path.name + suffix))
        if sidecar is not None:
            _require(suffix == "-journal")
            _regular(sidecar)
    database, identity = _stat(path), _stat(path.with_name("pacing.id"))
    if database is not None:
        _regular(database)
    if identity is not None:
        _regular(identity)
        _require(identity.st_size == 32)
    return directory, database, identity


def _unchanged(path, files):
    _require(all(b and os.path.samestat(a, b) for a, b in zip(files, _files(path))))


def _enrollment(path, enroll):
    """Create both files exclusively. Never repair a missing half by starting over."""
    marker = path.with_name("pacing.id")
    directory, database, identity = _files(path)
    fresh = database is None and identity is None
    if fresh:
        _require(enroll and _stat(path.with_name(path.name + "-journal")) is None)
        salt = secrets.token_bytes(32)
        with os.fdopen(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            out.write(salt)
            out.flush()
            os.fsync(out.fileno())
        path.touch(mode=0o600, exist_ok=False)
        if os.name == "posix":
            _sync_directory(path.parent)
        current, database, identity = _files(path)
        _require(os.path.samestat(directory, current))
    _require(database is not None and identity is not None)
    _require(fresh or database.st_size > 0)
    with marker.open("rb") as source:
        _require(os.path.samestat(identity, os.fstat(source.fileno())))
        salt = source.read(33)
        _require(len(salt) == 32)
    return fresh, salt, (directory, database, identity)


def _checksum(db, salt, created):
    # SQLite integrity_check alone cannot detect lost or edited logical records.
    # Bind the complete bounded history to this enrollment, including its order.
    digest = sha256(salt + str(created).encode("ascii"))
    for row in db.execute("SELECT * FROM actions ORDER BY seq"):
        digest.update(json.dumps(row, separators=(",", ":")).encode("ascii"))
    return digest.hexdigest()


def _verify(db, salt):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid LIMIT ?",
                        (len(_SCHEMA) + 1,))
    _require(tuple(row[0] for row in schema) == _SCHEMA
             and db.execute("PRAGMA user_version").fetchone() == (1,)
             and db.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",))
    (created, checksum), = db.execute("SELECT * FROM state LIMIT 2")
    _require(type(created) is int and created >= 0 and checksum == _checksum(db, salt, created))
    return created


@contextmanager
def _transaction(folder, *, enroll=False):
    try:
        path = _directory(folder, enroll) / "pacing.sqlite3"
        fresh, salt, files = _enrollment(path, enroll)
        uri = path.as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4096)
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=EXTRA")
            db.execute("PRAGMA fullfsync=ON")
            _require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
            db.execute("BEGIN IMMEDIATE")
            _unchanged(path, files)
            pages = _MAX_BYTES // db.execute("PRAGMA page_size").fetchone()[0]
            _require(db.execute(f"PRAGMA max_page_count={pages}").fetchone() == (pages,))
            if fresh:
                for statement in _SCHEMA:
                    db.execute(statement)
                db.execute("PRAGMA user_version=1")
                created = int(time.time() * 1_000_000)
                db.execute("INSERT INTO state VALUES (?, '')", (created,))
            else:
                created = _verify(db, salt)
            last = db.execute("SELECT stamp, hours, status FROM actions ORDER BY seq DESC LIMIT 1").fetchone()
            now = int(time.time() * 1_000_000)
            _require(0 <= created <= now < ledger._UTC_END - 365 * 24 * _HOUR)
            if last and now < last[0]:
                raise Blocked("The local clock moved backward. Check the pacing ledger.")
            yield db, salt, now, last
            if db.total_changes:
                digest = _checksum(db, salt, created)
                _require(db.execute("UPDATE state SET checksum=?", (digest,)).rowcount == 1)
            _unchanged(path, files)
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RuntimeError):
        raise Blocked(_UNAVAILABLE) from None


def initialize(folder: Path) -> None:
    """Enroll shared storage once. A later enrollment validates the same history."""
    with _transaction(folder, enroll=True):
        pass


def _recipient(value):
    if type(value) is not str or len(value) > 254 or not value.isascii():
        return False
    local, _, domain = value.partition("@")
    return (len(local) <= 64 and re.fullmatch(r"[a-zA-Z0-9_+'%-]+(?:\.[a-zA-Z0-9_+'%-]+)*", local)
            and re.fullmatch(r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}", domain))


def reserve(folder: Path, kind: str, url: str, company: str, *, recipient="", hours=1, days=7, platforms=None) -> str:
    """Claim one global pending slot and permanent job and recipient keys before any dispatch."""
    if (type(kind) is not str or kind not in ("application", "outreach", "email_application")
            or type(hours) is not int or not 1 <= hours <= 365 * 24 or not _days(days)
            or type(company) is not str or type(recipient) is not str
            or (recipient != "" if kind == "application" else not _recipient(recipient))):
        raise Blocked(_INVALID)
    try:
        info = _target(url, platforms)
        if (company != board(info) or (kind == "outreach" and info["provider"] != "lever")
                or (kind == "email_application" and platforms != [info["provider"]])):
            raise ValueError
        provider, job, company = ledger.identity(url)
        if provider == "workday":
            job = company + ":" + job
        if provider != "lever":
            job = provider + ":" + job
    except ValueError:
        raise Blocked(_INVALID) from None

    with _transaction(folder) as (db, salt, now, last):
        if last:
            stamp, previous_hours, status = last
            if status == "pending":
                raise Blocked("Another recurring action is unresolved. Check local history.")
            if now - stamp < max(hours, previous_hours) * _HOUR:
                raise Blocked("The shared recurring waiting period is still active.")

        def key(value):
            return sha256(salt + value.encode("ascii")).hexdigest()

        job, company = key(job), key(company)
        address = key(recipient.lower()) if recipient else None
        if db.execute("SELECT 1 FROM actions WHERE job=? OR recipient=?", (job, address)).fetchone():
            raise Blocked("This posting or recipient already has a recurring attempt.")
        prior = db.execute("SELECT stamp, days FROM actions WHERE company=? ORDER BY seq DESC LIMIT 1",
                           (company,)).fetchone()
        if prior and now - prior[0] < max(days, prior[1]) * 24 * _HOUR:
            raise Blocked("The shared employer cooldown is still active.")
        ticket = secrets.token_hex(24)
        db.execute("INSERT INTO actions VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, 'pending')",
                   (ticket, job, company, address, hours, days, now))
    return ticket


def pending(folder, ticket, *, recipient=None):
    """Recheck the pending form slot or the specific recipient's mail slot."""
    if recipient is not None and not _recipient(recipient):
        return False
    with _transaction(folder) as (db, salt, _, _):
        key = sha256(salt + recipient.lower().encode("ascii")).hexdigest() if recipient else None
        return db.execute("SELECT 1 FROM actions WHERE ticket=? AND status='pending' AND recipient IS ?",
                          (ticket, key)).fetchone() == (1,)


def finish(folder: Path, ticket: str, status: str) -> None:
    """Finalize once. All finalized outcomes consume the slot and deduplication keys."""
    if (type(ticket) is not str or not re.fullmatch("[0-9a-f]{48}", ticket)
            or type(status) is not str or status not in ("submitted", "sent", "held", "uncertain")):
        raise Blocked(_INVALID)
    with _transaction(folder) as (db, _, now, _):
        changed = db.execute("""UPDATE actions SET stamp=?, status=?
            WHERE ticket=? AND status='pending'
            AND (? IN ('held', 'uncertain') OR (?='sent') = (recipient IS NOT NULL))""",
                             (now, status, ticket, status, status))
        _require(changed.rowcount == 1)


def release_preflight(folder: Path, ticket: str, result: PreflightHold) -> None:
    """Undo only the matching pending reservation, under the shared writer lock."""
    if (type(ticket) is not str or not re.fullmatch("[0-9a-f]{48}", ticket)
            or type(result) is not PreflightHold or len(result) != 2
            or type(result[0]) is not str or result[0] != "held"
            or type(result[1]) is not str or not result[1].strip() or not result[1].isprintable()):
        raise Blocked(_INVALID)
    with _transaction(folder) as (db, _, _, _):
        changed = db.execute("""DELETE FROM actions WHERE ticket=? AND status='pending'
                                AND seq=(SELECT MAX(seq) FROM actions)""", (ticket,))
        _require(changed.rowcount == 1)
