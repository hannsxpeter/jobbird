"""Read one local application table. No link is ever opened or returned to the CLI."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import sys
import time
import unicodedata
from urllib.parse import unquote, urlsplit

from . import boards, dna, localfiles, sources

if os.name == "nt":
    import msvcrt
    from . import windows_acl


_MAX_BYTES = 4 * 1024 * 1024
_HEADER = ("Date", "Company and role", "Route", "Package confidence", "Interview odds",
           "Result", "Likely reason", "Change next time")
_LINK = re.compile(
    r"\[([^\[\]]{1,1024})\]\(\s*(<[^<>\n]{1,2048}>|[^\s<>()]{1,2048})"
    r"""(?:\s+(?:"[^"\n]{0,1024}"|'[^'\n]{0,1024}'|\([^()\n]{0,1024}\)))?\s*\)""")
_URL = re.compile(r"<(https?://[^\s<>]+)>|\[(https?://[^\s\[\]]+)\]|(https?://[^\s<>]+)", re.I)
_AGGREGATE = re.compile(
    r"^(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:additional |confirmed |distinct )?"
    r"(?:submissions(?: confirmed)?|postings|applications|jobs)\b", re.I)
_SKIP = re.compile(
    r"^(?:held|skipped|unsubmitted|sign[ -]?in|draft|in preparation|"
    r"(?:not(?: yet)?|never|did not) (?:sent|send|submit(?:ted)?|appl(?:y|ied))|no application(?: sent)?|"
    r"on hold|prepared|withdrawn before submission)\b", re.I)
_NON_ACTION = re.compile(r"(?:^|[.,;:])\s*(?:not submitted|no submission|no application sent)(?=$|[.,;:])", re.I)
_SUCCESS = re.compile(r"^(?:(?:submitted|applied)\.?$|(?:submitted once|sent once|"
                      r"sent to .{1,100} on \d{4}-\d\d-\d\d|rejected at screening)(?=$|[.,:;! ]))", re.I)
_UNSENT_REPLY = re.compile(r"(?<=[.!;])\s*(?:reply|response|follow[ -]?up) drafted,? (?:but )?not sent(?=[.!;]|$)", re.I)
# A recognized prefix establishes an attempt. Only an unambiguous whole
# result can reconcile a pending reservation.
_CONFIRMED = re.compile(
    r"(?:submitted|applied|rejected at screening(?: the same day, no feedback)?|"
    r"submitted once(?: through (?:lever|greenhouse|ashby|workable|workday|a form))?"
    r"(?: at (?:noon|midnight|\d{1,2}:\d{2}(?: ?[ap]m)?))?"
    r"(?:[.,] (?:confirmed|receipt|(?:confirmation|receipt) received))?)[.!]?", re.I)
_PRIVATE = ("google.com", "googlemail.com", "outlook.com", "office.com", "office365.com",
            "live.com", "proton.me", "icloud.com", "mail.yahoo.com")
_RECEIPTS = {"jobs.lever.co": "/thanks", "boards.greenhouse.io": "/confirmation",
             "job-boards.greenhouse.io": "/confirmation"}
_MARKER = re.compile(r" Confirmed by (?:Gmail|Outlook)\. <!-- jobhawk-receipt:"
                     r"(gmail|outlook):([0-9a-f]{64}):[0-9a-f]{32} -->\Z")
_LABELS = {"application_received": "Application received", "interview_requested": "Interview requested",
           "rejected": "Rejected"}
_OUTCOME = re.compile(r" (?:Application received|Interview requested|Rejected) via (?:Gmail|Outlook) "
                      r"on [0-9-]{10} [0-9:]{8} UTC\. <!-- jobhawk-outcome:(gmail|outlook):"
                      r"([a-z_]{1,24}):([0-9]{1,12}):([0-9a-f]{64}):[0-9a-f]{32} -->\Z")
_MARKER_HINT = re.compile(r"jobhawk-(?:receipt|outcome):|<!--\s*jobhawk-(?:receipt|outcome)\b", re.I)


class Invalid(ValueError):
    def __init__(self, line=None):
        self.rows = [] if line is None else [line]
        super().__init__("Could not verify the local application log.")


def source_path(value):
    path = Path(value)
    if (not path.is_absolute() or not localfiles.safe_path(path) or ".." in path.parts
            or not str(path).isprintable() or len(os.fsencode(path)) > 3000 or len(path.parts) > 100):
        raise Invalid()
    return dna._local_path(path)


def _trusted(info, *, ancestor=None, private=False):
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise Invalid()
    if os.name == "posix":
        # A root-owned sticky temp root is safe above a protected user directory.
        if ancestor and info.st_uid == 0 and info.st_mode & stat.S_ISVTX:
            return
        # A macOS volume may grant write access to the root group at its mount point.
        if (ancestor and sys.platform == "darwin" and info.st_uid == info.st_gid == 0
                and info.st_mode & 0o022 == stat.S_IWGRP and os.path.ismount(ancestor)):
            return
        if (info.st_uid != os.getuid() and not (ancestor and info.st_uid == 0)
                or info.st_mode & (0o077 if private else 0o022)):
            raise Invalid()


def _parent(folder, *, private=False):
    for path in (*reversed(folder.parents), folder):
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise Invalid()
        _trusted(info, ancestor=path if path != folder else None, private=private and path == folder)
    if os.name == "nt":
        windows_acl.check_directory(folder, info, private=private)
    return info


def check_destination(folder):
    """Refuse a shared or redirected parent before initializing the registry."""
    target = source_path(folder)
    for parent in (target, *target.parents):
        try:
            parent.lstat()
        except FileNotFoundError:
            continue
        _parent(parent, private=parent == target)
        return
    raise Invalid()


def private_journal(path):
    _parent(source_path(path).parent, private=True)
    info = path.lstat()
    _trusted(info, private=True)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Invalid()
    if os.name == "nt":
        with path.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise Invalid()
            windows_acl.check_file(stream.fileno())
    return info


def mark_enrolled(path):
    """Publish an empty, permanent marker in the checked journal directory."""
    with dna._directory(path.parent) as (folder, directory, info):
        if not os.path.samestat(info, _parent(folder, private=True)):
            raise Invalid()
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if directory is None:
            from . import reports
            fd = reports._private(str(path), flags)
        else:
            fd = os.open(path.name, flags, 0o600, dir_fd=directory)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        if directory is not None:
            os.fsync(directory)


def _snapshot(info):
    _trusted(info)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= _MAX_BYTES:
        raise Invalid()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@dataclass(frozen=True)
class Source:
    path: Path
    parent: str
    snapshot: tuple
    data: bytes = field(repr=False)

    def verify(self):
        info = _parent(self.path.parent)
        if (self.parent != f"{info.st_dev}:{info.st_ino}"
                or _snapshot(self.path.lstat()) != self.snapshot):
            raise Invalid()


def read(value, expected=None):
    path = source_path(value)
    parent = _parent(path.parent)
    identity = f"{parent.st_dev}:{parent.st_ino}"
    if expected is not None and expected != identity:
        raise Invalid()
    with dna._directory(path.parent) as (_, directory, current):
        if not os.path.samestat(parent, current):
            raise Invalid()
        name = path if directory is None else path.name
        before = os.stat(name, dir_fd=directory, follow_symlinks=False)
        snapshot = _snapshot(before)
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
            opened = _snapshot(os.fstat(stream.fileno()))
            if opened[:4] != snapshot[:4]:
                raise Invalid()
            if os.name == "nt":
                # Use the outer directory ACL policy for the user-owned source:
                # other users may read it, only trusted principals may write.
                windows_acl._check(msvcrt.get_osfhandle(stream.fileno()), directory=True, private=False)
            data = stream.read(before.st_size + 1)
            if len(data) != before.st_size or _snapshot(os.fstat(stream.fileno())) != opened:
                raise Invalid()
    source = Source(path, identity, snapshot, data)
    source.verify()
    return source, parse(data.decode("utf-8-sig"))


def _domain(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def posting_url(url):
    """Accept only the known board's receipt suffix on an otherwise valid job."""
    if not boards._link(url):
        raise ValueError
    parts = urlsplit(url)
    suffix = _RECEIPTS.get(parts.hostname)
    path = parts.path.removesuffix("/")
    if suffix and path.endswith(suffix):
        base = path.removesuffix(suffix)
        if base.endswith(("/", "/apply", "/application")):
            raise ValueError
        return parts._replace(path=base).geturl()
    return url


def web_job(info):
    """Hash only a validated public host and stable path, never the query."""
    parts = urlsplit(info["url"])
    host = parts.hostname
    path = unquote(parts.path, errors="strict").casefold().removesuffix("/")
    if (_domain(host, (*_PRIVATE, "greenhouse.io", "lever.co", "ashbyhq.com"))
            or info["provider"] != "unknown" and info["kind"] != "job"
            or "//" in path or "%" in path or "@" in path
            or re.search(r"/(?:confirmation|thanks?|thank-you|receipt|login|sign-in|account|inbox|profile)(?:/|$)", path)):
        raise ValueError
    path = re.sub(r"/(?:apply|applications?|applications/new)$", "", path)
    if _domain(host, ("catsone.com",)):
        match = re.fullmatch(r"/careers/\d+(?:-[^/]+)?/jobs/(\d+)(?:-[^/]+)?", path)
        if not match:
            raise ValueError
        path = "/jobs/" + match[1]
    elif _domain(host, ("bamboohr.com",)):
        path = path.removesuffix("/detail")
        if not re.fullmatch(r"/careers/[0-9]+", path):
            raise ValueError
    elif match := re.fullmatch(r"/jobs/(\d+)(?:-[^/]+)?", path):
        path = "/jobs/" + match[1]
    elif (not path.strip("/") or _domain(host, ("teamtailor.com",))
          or sources._DIRECTORY.search(path) or sources._NOT_POSTING.search(path)
          or path.endswith(("/apply", "/application", "/viewjob"))):
        raise ValueError
    return sha256((host + path).encode()).hexdigest()


@dataclass(frozen=True)
class Outcome:
    digest: str
    kind: str
    at: int

    def valid(self, day):
        if (type(self.digest) is not str or not re.fullmatch("[0-9a-f]{64}", self.digest)
                or type(self.kind) is not str or self.kind not in _LABELS
                or type(self.at) is not int or not 0 <= self.at <= time.time()
                or type(day) is not str or not "1970-01-01" <= day < "9999-12-31"):
            return False
        # A saved local calendar day must survive a change of time zone.
        logged = date.fromisoformat(day)
        utc = datetime.fromtimestamp(self.at, timezone.utc).date()
        return logged.isoformat() == day and -1 <= (utc - logged).days <= 181


@dataclass(frozen=True)
class Entry:
    line: int
    day: str
    bound: int
    company: str
    role: str
    urls: tuple
    status: str
    name: str
    title: str
    result: str = field(repr=False)
    used: str = ""
    outcomes: tuple = ()

    @property
    def screened_out(self):
        return _LINK.sub(r"\1", self.result).strip().casefold().startswith("rejected at screening")


def receipt_marker(provider, digest, day, title, route, result):
    # Line order, confidence, interview odds and follow-up notes can change.
    visible = f" Confirmed by {provider.capitalize()}."
    raw = "\0".join((provider, digest, day, title, route, result, visible))
    tag = sha256(raw.encode()).hexdigest()[:32]
    return f"{visible} <!-- jobhawk-receipt:{provider}:{digest}:{tag} -->"


def outcome_marker(provider, event, day, title, route, result):
    if not event.valid(day):
        raise ValueError
    stamp = datetime.fromtimestamp(event.at, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    visible = f" {_LABELS[event.kind]} via {provider.capitalize()} on {stamp}."
    record = f"{provider}:{event.kind}:{event.at}:{event.digest}"
    tag = sha256("\0".join((record, day, title, route, result, visible)).encode()).hexdigest()[:32]
    return f"{visible} <!-- jobhawk-outcome:{record}:{tag} -->"


def _markers(day, title, route, result):
    # Each suffix checks its exact prefix, including older annotations.
    # The standalone receipt workflow may run before or after an inbox pass.
    used = receipt_provider = ""
    outcomes, seen = [], {}
    while _MARKER_HINT.search(result):
        if marker := _OUTCOME.search(result):
            provider, kind, at, digest = marker.groups()
            event = Outcome(digest, kind, int(at))
            # Reading backwards, each older invitation must strictly precede
            # the next round. Other kinds can occur only once.
            if kind in seen and (kind != "interview_requested" or event.at >= seen[kind]):
                raise ValueError
            seen[kind] = event.at
            outcomes.append((provider, event))
            result = result[:marker.start()]
            expected = outcome_marker(provider, event, day, title, route, result)
        elif not used and (marker := _MARKER.search(result)):
            receipt_provider, used = marker.groups()
            result = result[:marker.start()]
            expected = receipt_marker(receipt_provider, used, day, title, route, result)
        else:
            raise ValueError
        if marker[0] != expected:
            raise ValueError
    for provider, event in outcomes:
        if event.digest == used and (event.kind != "application_received" or provider != receipt_provider):
            raise ValueError
    return result, used, tuple(event for _, event in reversed(outcomes))


def _destinations(text):
    # Only the destination counts. Never scan labels or tooltips as bare links.
    for link in _LINK.finditer(text):
        target = link[2].removeprefix("<").removesuffix(">")
        if re.match(r"https?://", target, re.I):
            yield target
        elif ":" in target or target.startswith("//"):
            raise ValueError
    plain = _LINK.sub(" ", text)
    if "](" in plain:
        raise ValueError
    for match in _URL.finditer(plain):
        yield match[1] or match[2] or match[3].rstrip(".,;!")


def _urls(title, route, result):
    for text in (title, route, result):
        for target in _destinations(text):
            if re.search(r"[()\[\]]", target):
                raise ValueError
            scheme, rest = target.split(":", 1)
            url = scheme.lower() + ":" + rest
            host = urlsplit(url).hostname or ""
            if (_domain(host, (*_PRIVATE, "localhost", "local", "internal"))
                    or host.startswith(("mail.", "webmail."))):
                continue
            if not boards._link(url):
                raise ValueError
            path = urlsplit(url).path.rstrip("/").lower()
            if re.search(r"/(?:thanks|confirmation|receipt|thank-you)(?:/|$)", path) and posting_url(url) == url:
                continue
            yield url


def _entry(line, fields, today):
    day, title, route, _, _, result, _, _ = fields
    if any(_MARKER_HINT.search(cell) for cell in fields[:5] + fields[6:]):
        raise ValueError
    result, used, outcomes = _markers(day, title, route, result)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        raise ValueError
    logged = date.fromisoformat(day)
    if not date(1970, 1, 1) <= logged <= today:
        raise ValueError
    plain = _LINK.sub(r"\1", result).strip()
    aggregate = _AGGREGATE.match(plain)
    confirmed = aggregate and "confirmed" in aggregate[0].casefold()
    if aggregate:
        qualifier = "additional " if confirmed else "(?:additional )?"
        plain = re.sub(r"(?<=\.)\s*no " + qualifier + r"(?:applications?(?: or outreach)?|outreach) sent(?=\.|$)",
                       "", plain[aggregate.end():], flags=re.I)
    if aggregate and not confirmed:
        plain = re.sub(r"(\bexisting(?: [\w-]+){0,5}) submission(?=\.|$)", r"\1", plain, flags=re.I)
    if aggregate or _SKIP.match(plain) or _NON_ACTION.search(plain):
        if used or outcomes:
            raise ValueError
        remainder = plain if confirmed else _NON_ACTION.sub(" ", _SKIP.sub("", plain))
        if re.search(r"\?|\b(?:sent|submitted|submission|applied|confirmed|attempted|failed|uncertain|"
                     r"not sure|rejected at screening)\b", remainder, re.I):
            raise ValueError
        return None
    if plain.casefold().startswith("sent "):
        plain = _UNSENT_REPLY.sub("", plain)
    if (not _SUCCESS.match(plain) or "?" in plain
            or re.search(r"\b(?:not submitted|no submission|never sent|not sent|draft only|failed|"
                         r"unsuccessful|uncertain)\b", plain, re.I)):
        raise ValueError
    name, _, role = _LINK.sub(r"\1", title).partition(",")
    if not role.strip() or not name.strip() or re.search(r"[@<>\[\]:/\\]", name):
        raise ValueError
    company = re.sub("[^a-z0-9]", "", unicodedata.normalize("NFKD", name.casefold()))
    if not 1 <= len(company) <= 100 or company.isdecimal():
        raise ValueError
    display = role.strip()
    role = " ".join(role.casefold().split())
    fingerprint = sha256(f"{day}\n{company}\n{role}".encode()).hexdigest()
    bound = datetime.combine(logged + timedelta(days=1), datetime.min.time()).timestamp()
    status = "confirmed" if _CONFIRMED.fullmatch(plain) else "unconfirmed"
    if plain.casefold().startswith("sent "):
        status = "sent"
    if used:
        if status != "unconfirmed":
            raise ValueError
        status = "confirmed"
    return Entry(line, day, int(bound) * 1_000_000, company, fingerprint, tuple(_urls(title, route, result)),
                 status, name.strip(), display, result, used, outcomes)


def parse(text):
    today = datetime.fromtimestamp(time.time()).date()
    entries, skipped = [], []
    used = set()
    stage = 0
    for number, raw in enumerate(text.split("\n", 12000), 1):
        line = raw.strip()
        try:
            if number > 12000 or len(raw) > 16384 or "\x00" in raw:
                raise ValueError
            if not line:
                continue
            if stage == 0:
                if line != "# Application log":
                    raise ValueError
                stage = 1
                continue
            if stage == 1 and "|" not in line:
                if _MARKER_HINT.search(line):
                    raise ValueError
                continue
            fields = tuple(part.strip() for part in line[1:-1].split("|"))
            if not line.startswith("|") or not line.endswith("|") or len(fields) != len(_HEADER):
                raise ValueError
            if stage == 1:
                if fields != _HEADER:
                    raise ValueError
                stage = 2
            elif stage == 2:
                if not all(re.fullmatch(":?-{3,}:?", field) for field in fields):
                    raise ValueError
                stage = 3
            elif entry := _entry(number, fields, today):
                for event in entry.outcomes:
                    if event.digest in used:
                        raise ValueError
                    used.add(event.digest)
                if entry.used and not any(e.digest == entry.used for e in entry.outcomes):
                    if entry.used in used:
                        raise ValueError
                    used.add(entry.used)
                entries.append(entry)
            else:
                skipped.append(number)
        except (ValueError, OSError, OverflowError):
            raise Invalid(number) from None
    if stage != 3:
        raise Invalid()
    return entries, skipped
