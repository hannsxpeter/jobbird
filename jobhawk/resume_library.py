"""Read-only discovery and exact revalidation of local DOCX sources."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from unicodedata import normalize

from . import localfiles


_VERSION = "resumes-v1"
_ENTRIES = 10_000
_DEPTH = 16
_CANDIDATES = 512
_FILES = 128
_TOTAL = 32 * 1024 * 1024
_TEXT = 8 * 1024 * 1024
_GRANT = 256 * 1024
_HOLD = "Check the approved DOCX files and repeat setup."
_OMIT = re.compile(r"(?:covers?|coverletters?|letters?|drafts?\d*|examples?|samples?|templates?|"
                   r"temp|temporary|tmp|backup|bak|autosave|autorecovery)")
_DIRECTED = re.compile(
    r"\b(?:dear|attn|to whom it may concern|hiring (?:manager|team|committee)|cover[ -]?letters?|"
    r"letter of (?:interest|motivation|application)|sincerely|(?:best|kind|warm) regards|"
    r"thank you for|your (?:team|company|organization|consideration|mission|posting|opportunity)|"
    r"(?:writing to|express(?:ing)? my interest|(?:love|like) to join|i look forward to)|"
    r"(?:apply|applying) (?:for|to)|application for|(?:prepared|tailored|submitted|written) for|"
    r"(?:target(?:ed)?|prospective|desired) (?:employer|company|organization)|"
    r"(?:role|position|opening) at)\b"
)
_TARGET = re.compile(
    r"\b(?:target|objective|seeking|interested in|looking for|excited|eager|hoping|opportunity)"
    r"\b.{0,120}?\b(?:at|with|join|joining)\b"
)
_PAY_TERM = (
    r"(?:(?:annual|yearly|monthly|weekly|hourly|base|total|cash|gross|net|starting) ){0,3}"
    r"(?:pay(?: rate)?|salary|wages?(?: rate)?|comp(?:ensation)?|rate of pay|(?:hourly|daily|day) rate)"
    r"(?: range)?"
)
_PAY_MINIMUM = re.compile(
    rf"\b(?:(?:minimum|min\.?|required) (?:acceptable )?{_PAY_TERM}|"
    rf"{_PAY_TERM} (?:min(?:imum)?|floor|requirements?|required))\b"
)
_PAY_INTENT = r"(?:requests?|requested|expectations?|expected|preferences?|preferred|target(?:ed)?|desired|sought)"
_MONEY = r"(?:(?:cad|usd|gbp|eur|aud) *)?[$£€¥] *\d|(?:cad|usd|gbp|eur|aud) *\d|\d{2,3}(?:k\b|,\d{3})"
_PAY_LABEL = re.compile(
    rf"(?:^|[|*\u2022]) *(?:my )?{_PAY_TERM}\b *(?:[:=]|(?:(?:is|would be|of) )?(?:{_MONEY}|\d))",
    re.MULTILINE,
)
_PAY_PREFERENCE = re.compile(
    rf"\b(?:{_PAY_INTENT} (?:(?:for|of) )?{_PAY_TERM}|{_PAY_TERM} {_PAY_INTENT})\b"
    r"|\b(?:seeking|looking for|requesting|asking for|i (?:request|expect|want|seek|would like)) "
    rf"(?:(?:an?|the|to earn|to be paid) )?(?:{_PAY_TERM}\b|{_MONEY})"
)
_APPLICATION_TO = re.compile(r"\bapplication\s+to\b", re.I)
_SOFTWARE_WORK = re.compile(
    r"\b(?:built|coded|created|designed|developed|engineered|implemented|maintained|programmed|"
    r"deployed|enhanced|extended|modified|refactored|tested|upgraded|development of)[ \t]+"
    r"(?:(?!(?:and|my|our|job|employment|submitted|sent|mailed|emailed|forwarded)\b)[\w+#-]+[ \t]+){0,6}\Z",
    re.I,
)
_PURPOSE = re.compile(
    r"[ \t]+(?:analy[sz]e|automate|calculate|capture|check|collect|compare|convert|detect|display|"
    r"export|extract|filter|generate|handle|import|integrate|manage|monitor|process|query|record|"
    r"reconcile|report|retrieve|route|scan|schedule|search|store|streamline|support|track|transform|"
    r"update|validate|verify|visuali[sz]e)\b"
)


@dataclass(frozen=True, repr=False)
class Entry:
    key: str
    pin: dict
    text: str
    attachment: dict


@dataclass(frozen=True, repr=False)
class Pool:
    grant: dict
    entries: tuple[Entry, ...]
    skipped: int


def _tokens(name):
    return re.findall(r"[^\W_]+", normalize("NFC", name.casefold()))


def _candidate(path):
    return (path.suffix.lower() == ".docx"
            and any(word in ("resume", "résumé", "cv") for word in _tokens(path.stem)))


def _allowed(name):
    return (not name.startswith((".", "~", "#")) and not Path(name).stem.endswith("~")
            and name == name.strip() and name.isprintable()
            and not re.search(r'[/\\":<>|?*]', name)
            and not any(_OMIT.fullmatch(word) for word in _tokens(name)))


def _path(value):
    if type(value) is not str or not 1 <= len(value) <= 4096 or not value.isprintable():
        raise ValueError
    path = Path(value)
    if (not path.is_absolute() or str(path) != value or not localfiles.safe_path(path)
            or len(path.parts) > 100 or len(os.fsencode(path)) > 4096
            or any(p.startswith(".") or p.strip() != p or "\\" in p or ":" in p for p in path.parts[1:])):
        raise ValueError
    return path


def _relative(path, root):
    relative = path.relative_to(root)
    if (str(root / relative) != str(path) or len(relative.parts) > _DEPTH + 1
            or len(path.name) > 120 or not _candidate(path) or not all(map(_allowed, relative.parts))):
        raise ValueError
    return str(relative)


def _validate(grant):
    if (type(grant) is not dict or grant.keys() != {"version", "root", "files"}
            or type(grant["version"]) is not str or grant["version"] != _VERSION
            or type(grant["files"]) is not list or not 1 <= len(grant["files"]) <= _FILES):
        raise ValueError
    root = _path(grant["root"])
    paths, hashes = set(), set()
    previous = ""
    for pin in grant["files"]:
        if (type(pin) is not dict or pin.keys() != {"path", "sha256"}
                or type(pin["sha256"]) is not str or not re.fullmatch("[0-9a-f]{64}", pin["sha256"])):
            raise ValueError
        path = _path(pin["path"])
        relative = _relative(path, root)
        if relative <= previous or path in paths or pin["sha256"] in hashes:
            raise ValueError
        paths.add(path)
        hashes.add(pin["sha256"])
        previous = relative
    if len(json.dumps(grant, separators=(",", ":"))) > _GRANT:
        raise ValueError


def validate(grant) -> None:
    """Check only the bounded, local grant schema. Do not consult the filesystem."""
    try:
        return _validate(grant)
    except Exception:
        pass
    raise ValueError(_HOLD)


def _visible(info):
    unsafe = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_TEMPORARY
    if (getattr(info, "st_file_attributes", 0) & unsafe
            or getattr(info, "st_flags", 0) & getattr(stat, "UF_HIDDEN", 0)):
        raise ValueError


def _folder(path):
    from . import application_log

    info = application_log._parent(path)
    _visible(info)
    return info.st_dev, info.st_ino


def _root(path):
    from . import dna

    if not isinstance(path, Path) or not localfiles.safe_path(path) or ".." in path.parts:
        raise ValueError
    root = _path(str(dna._local_path(path)))
    if dna._local_path(Path.home()).is_relative_to(root):
        raise ValueError
    return root


def _stamp(info):
    from . import application_log, resume

    application_log._trusted(info)
    _visible(info)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= resume._MAX_FILE:
        raise ValueError
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@dataclass(frozen=True, repr=False)
class _Source:
    path: Path
    parent: tuple
    stamp: tuple

    def verify(self):
        if _folder(self.path.parent) != self.parent or _stamp(self.path.lstat()) != self.stamp:
            raise ValueError

    def read(self):
        from . import dna

        with dna._directory(self.path.parent) as (_, directory, info):
            if (info.st_dev, info.st_ino) != self.parent or _folder(self.path.parent) != self.parent:
                raise ValueError
            name = self.path if directory is None else self.path.name
            if _stamp(os.stat(name, dir_fd=directory, follow_symlinks=False)) != self.stamp:
                raise ValueError
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
                opened = _stamp(os.fstat(stream.fileno()))
                # Windows can report different change times by handle and by name.
                if opened[:4] != self.stamp[:4]:
                    raise ValueError
                if os.name == "nt":
                    import msvcrt
                    from . import windows_acl
                    # Use the same read-only sharing policy as application_log.read.
                    windows_acl._check(msvcrt.get_osfhandle(stream.fileno()), directory=True, private=False)
                data = stream.read(opened[2] + 1)
                if len(data) != opened[2] or _stamp(os.fstat(stream.fileno())) != opened:
                    raise ValueError
        self.verify()
        return data


def _inventory(root):
    """Charge every directory entry, including unrelated files, before sorting."""
    from . import dna

    remaining, found = _ENTRIES, 0
    sources = []
    pending = [(root, _folder(root))]
    while pending:
        folder, expected = pending.pop()
        try:
            with dna._directory(folder) as (_, directory, info):
                if (info.st_dev, info.st_ino) != expected or _folder(folder) != expected:
                    raise ValueError
                with os.scandir(directory if directory is not None else folder) as entries:
                    for entry in entries:
                        remaining -= 1
                        if remaining < 0:
                            raise OverflowError
                        path = folder / entry.name
                        name = path if directory is None else entry.name
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                if len(path.relative_to(root).parts) <= _DEPTH and _allowed(entry.name):
                                    _path(str(path))
                                    # On Windows only os.stat supplies the directory identity.
                                    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                                    _visible(info)
                                    pending.append((path, (info.st_dev, info.st_ino)))
                            elif _candidate(path):
                                found += 1
                                _relative(_path(str(path)), root)
                                if len(sources) >= _CANDIDATES:
                                    raise OverflowError
                                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                                sources.append(_Source(path, expected, _stamp(info)))
                        except (OSError, ValueError):
                            continue
        except (OSError, ValueError):
            if folder == root:
                raise
    sources.sort(key=lambda source: str(source.path.relative_to(root)))
    return sources, found


def _approved(root, grant):
    # Never enumerate on reopen. Check intermediate folders even for deeply nested files.
    if str(root) != grant["root"]:
        raise ValueError
    folders = {root: _folder(root)}
    sources = []
    for pin in grant["files"]:
        path = Path(pin["path"])
        folder = root
        for part in path.relative_to(root).parts[:-1]:
            folder /= part
            if folder not in folders:
                folders[folder] = _folder(folder)
        sources.append(_Source(path, folders[folder], _stamp(path.lstat())))
    return sources


def _read(sources, grant):
    """Debit attempted reads, including duplicates and failed candidates."""
    remaining = _TOTAL
    for index, source in enumerate(sources):
        remaining -= source.stamp[2]
        if remaining < 0:
            raise ValueError
        try:
            data = source.read()
        except (OSError, ValueError):
            if grant is not None:
                raise
            continue
        pin = dict(path=str(source.path), sha256=sha256(data).hexdigest())
        if grant is not None and pin != grant["files"][index]:
            raise ValueError
        yield source, pin, data


def _directed(text):
    # Keep target statements separate from the employers in subsequent work history.
    normalized = normalize("NFKC", text)
    folded = normalized.casefold()
    if _DIRECTED.search(" ".join(folded.split())) or _TARGET.search(folded):
        return True
    # Each occurrence needs both a nearby software action and a lowercase purpose.
    # Preserve case here so a recipient name cannot double as a verb.
    for phrase in _APPLICATION_TO.finditer(normalized):
        start = phrase.start()
        if (not _SOFTWARE_WORK.search(normalized, max(0, start - 120), start)
                or not _PURPOSE.match(normalized, phrase.end())):
            return True
    return False


class _MinimumPay(ValueError):
    """Keep a minimum-pay constraint from being silently dropped from a mixed pool."""


def _eligible(text, pin, data):
    from . import ats, cv, fit, tailor

    # A minimum holds the entire library, even if another check would skip this file.
    lines = re.sub(r"[ \t_\-\u2010-\u2015]+", " ", normalize("NFKC", text).casefold())
    pay_text = " ".join(lines.split())
    if fit._MIN_PAY.search(pay_text) or _PAY_MINIMUM.search(pay_text):
        raise _MinimumPay
    profile = fit.profile(text)
    if profile.minimum_pay:
        raise _MinimumPay
    if _PAY_LABEL.search(lines) or _PAY_PREFERENCE.search(pay_text):
        raise ValueError

    attachment = tailor._file(Path(pin["path"]).name, data)
    tailor._master(text, attachment, dict(tailor="dna-v1", cv=pin))
    document, report = cv.build(text, attachment=attachment)
    source = report["source_ats"]
    if (source["status"], source["fixes"]) not in (
            ("ready", []), ("review", ["Move table contents into normal paragraphs in reading order."])):
        raise ValueError
    if _directed(text):
        raise ValueError
    header = document["header"]
    name = tailor._signoff(header, None)
    top = "\n".join(header[:6])[:1000]
    email, = set(ats._EMAIL.findall(top.casefold()))
    phone, = {re.sub(r"\D", "", number) for number in ats._PHONE.findall(top)
              if 10 <= sum(c.isdecimal() for c in number) <= 15}
    owner = normalize("NFC", " ".join(name.casefold().split())), email, phone
    return attachment, (owner, profile.remote_only, profile.minimum_pay)


def _pool(root, sources, found, grant=None):
    from . import resume

    entries, accepted, seen = [], [], set()
    identity, remaining = None, _TEXT
    # Verify every previously approved digest before decoding any document.
    records = _read(sources, grant)
    if grant is not None:
        records = list(records)
    for source, pin, data in records:
        if pin["sha256"] in seen:
            continue
        seen.add(pin["sha256"])
        try:
            text = resume._docx(data).strip()
            remaining -= len(text.encode("utf-8"))
            if remaining < 0:
                raise OverflowError
            attachment, person = _eligible(text, pin, data)
        except (OverflowError, _MinimumPay):
            raise
        except Exception:
            if grant is not None:
                raise
            continue
        if len(entries) >= _FILES or identity is not None and identity != person:
            raise ValueError
        identity = person
        entries.append(Entry(f"R{len(entries) + 1:03}", pin, text, attachment))
        accepted.append(source)
    actual = dict(version=_VERSION, root=str(root), files=[entry.pin.copy() for entry in entries])
    _validate(actual)
    if grant is not None and actual != grant:
        raise ValueError
    for source in accepted:
        source.verify()
    return Pool(actual, tuple(entries), found - len(entries))


def scan(root: Path) -> Pool:
    """Preview one explicitly selected folder without registering or writing anything."""
    try:
        root = _root(root)
        sources, found = _inventory(root)
        return _pool(root, sources, found)
    except Exception:
        pass
    raise ValueError("Choose a trusted folder with readable DOCX resumes for one applicant. "
                     "Check file names, contact details, preferences and library size.")


def load(grant) -> Pool:
    """Load only the approved sources. Any unavailable or changed file holds the pool."""
    try:
        _validate(grant)
        root = _root(Path(grant["root"]))
        sources = _approved(root, grant)
        return _pool(root, sources, len(sources), grant)
    except Exception:
        pass
    raise ValueError(_HOLD)


def check(grant) -> None:
    """Recheck the entire approved byte set without parsing Word or retaining documents."""
    try:
        _validate(grant)
        root = _root(Path(grant["root"]))
        sources = _approved(root, grant)
        for _ in _read(sources, grant):
            pass
        for source in sources:
            source.verify()
        return
    except Exception:
        pass
    raise ValueError(_HOLD)


def validate_contacts(pool, contacts) -> None:
    """Apply the tailoring signoff rules to each master before approving a destination."""
    from . import cv, tailor

    try:
        if not isinstance(pool, Pool) or not pool.entries or type(contacts) is not dict:
            raise ValueError
        for entry in pool.entries:
            _, header, _ = cv._parse(entry.text)
            tailor._signoff([row.text for row in header], contacts)
        return
    except Exception:
        pass
    raise ValueError("Check the contact details against every approved DOCX resume.")
