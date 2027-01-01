"""Local CV comparison and explicit receipt reconciliation for a connected log."""

from collections import Counter
from contextlib import nullcontext
from hashlib import sha256
import json
import math
import os
import re
import secrets
import stat
import sys

from . import application_log, dna, ledger, localfiles, pipeline, plans, platforms, resume


_GUIDANCE = "Short CV version comparison only. A match cannot prove file identity, submission or employer receipt."
_ERROR = "Use one local Autopilot report and one CV file. Check both files and the review date."
_FORMS = {f"Automatic {name} application" for name in platforms.BROWSER.values()}
_LABELS = {
    "matching": "Matching version", "changed": "Changed version", "missing": "Missing version",
    "no_attachment": "No attachment", "unknown": "Unknown method",
}


def _identity(info, limit):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read(path, limit, *, exclude=None):
    """Read a single bounded regular file, checking the name and the opened handle."""
    if not localfiles.safe_path(path):
        raise ValueError
    with dna._directory(path.parent) as (folder, directory, parent):
        name = folder / path.name if directory is None else path.name

        def current():
            return os.stat(name, dir_fd=directory, follow_symlinks=False)

        before = current()
        path_identity = _identity(before, limit)
        if exclude is not None and os.path.samestat(before, exclude):
            raise ValueError
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
            opened = os.fstat(stream.fileno())
            handle_identity = _identity(opened, limit)
            # Windows can report different ctimes by path and by handle.
            # Check each against its own snapshot across the read.
            if (not os.path.samestat(before, opened) or before.st_size != opened.st_size
                    or before.st_mtime_ns != opened.st_mtime_ns):
                raise ValueError
            data = stream.read(before.st_size + 1)
            if (len(data) != before.st_size or _identity(os.fstat(stream.fileno()), limit) != handle_identity
                    or _identity(current(), limit) != path_identity
                    or not os.path.samestat(parent, dna._check_directory(folder))):
                raise ValueError
    return data, before


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def _version(job, prefix):
    stage, method = job["status"], job.get("approach")
    if stage in ("sent", "uncertain") and method == "Approved email only":
        return "no_attachment"
    form = stage in ("submitted", "uncertain") and method in _FORMS
    email = stage in ("sent", "uncertain") and method in ("Email application with CV", "Cold email with CV")
    if not (form or email):
        return "unknown"

    # plans.version appends one bracketed marker to a display name. Never open that name.
    label = job.get("cv")
    if type(label) is not str or not label.isprintable():
        return "missing"
    name, _, suffix = label.rpartition(" ")
    if not name.strip() or not re.fullmatch(r"\[[0-9a-f]{10}\]", suffix):
        return "missing"
    return "matching" if prefix == suffix[1:-1] else "changed"


def _compare(report_path, cv_path, as_of):
    if as_of is not None:
        pipeline._day(as_of)
    raw, source = _read(report_path, 512 * 1024)
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=plans._unique,
                      parse_float=_finite, parse_constant=_finite)
    if type(data) is not dict or data.get("mode") == "fictional preview":
        raise ValueError
    jobs = pipeline._rows(data.get("jobs"))
    for job in jobs:
        if type(job) is not dict:
            raise ValueError
        # A malformed method conveys no channel information for an uncertain attempt.
        if type(job.get("approach")) is not str:
            job["approach"] = ""
    result = pipeline.analyze(data, as_of=as_of)
    cv, _ = _read(cv_path, resume._MAX_FILE, exclude=source)
    prefix = sha256(cv).hexdigest()[:10]
    attempts = [
        dict(id=f"A{index}", stage=job["status"], version=_version(job, prefix))
        for index, job in enumerate(jobs, 1) if job["status"] in ("submitted", "sent", "uncertain")
    ]
    result["cv_comparison"] = dict(guidance=_GUIDANCE, attempts=attempts)
    return result


def command(args) -> int:
    try:
        if args.demo or args.records is None or len(args.compare_cv) != 1:
            raise ValueError
        report = _compare(args.records, args.compare_cv[0], args.as_of)
        if args.json:
            text = json.dumps(report)
        else:
            lines = [pipeline.render(report), "", _GUIDANCE]
            for item in report["cv_comparison"]["attempts"]:
                lines.append(f"{item['id']} | {item['stage']} | {_LABELS[item['version']]}")
            text = "\n".join(lines)
    except (OSError, TypeError, ValueError, OverflowError, RecursionError):
        print(json.dumps(dict(mode="pipeline", errors=[_ERROR])) if args.json else _ERROR)
        return 2
    print(text)
    return 0


_INPUT_LIMIT = 512 * 1024
_ALIASES = (
    re.compile(r"\bdisplayed Application received for (.{1,160}?) on CATS requisition [0-9]{1,24}\b", re.I),
    re.compile(r"\bat (?:0?[1-9]|1[0-2]):[0-5][0-9] [ap]\.m\. "
               r"(?:Newfoundland|Atlantic|Eastern|Central|Mountain|Pacific|UTC) uses (.{1,160}?)\. "
               r"This is the same submission\.(?=\s|$)", re.I),
)
_TITLE_FIELD = re.compile(r"Receipt\s+title\s*:", re.I)
_TITLE_NOTE = re.compile(r"(?:^|(?<=[.!;]) +)Receipt title: \[([^\[\]]{1,160})\]\.(?=\s|$)", re.I)


def _aliases(result):
    titles = {}
    for pattern in _ALIASES:
        for match in pattern.finditer(result):
            title = match[1].strip()
            if (re.fullmatch(r"[\w &'’(),+#-]+", title.replace(" / ", " "))
                    and any(c.isalpha() for c in title)):
                titles[title] = None
    # Dropping even one malformed field could hide a competing application.
    if fields := _TITLE_FIELD.findall(result):
        from .mail_receipts import _safe
        explicit = _TITLE_NOTE.findall(result)
        if len(explicit) != len(fields) or any(title != title.strip() or not _safe(title) for title in explicit):
            raise ValueError
        titles.update(dict.fromkeys(explicit))
    return list(titles)


def _rows(db, entries):
    counts = Counter((p.provider, p.key) for _, p in entries)
    rows = []
    for entry, p in entries:
        key = p.provider, p.key
        for event in entry.outcomes:
            if ledger._outcome_target(db, event.digest) != (*key, entry.day, event.kind, event.at):
                raise application_log.Invalid(entry.line)
        status = entry.status
        if status == "unconfirmed" or entry.used:
            prior = db.execute(
                "SELECT company,alias,day,mode,status FROM applications JOIN logged USING(provider,job) "
                "WHERE provider=? AND job=?", key).fetchone()
            eligible = prior == (p.company, p.alias, entry.day, "log", "unconfirmed")
            if entry.used and (eligible or ledger._receipt_target(db, entry.used) != (*key, entry.day)):
                # An interrupted publication or older log needs a normal refresh
                # to recover its binding before processing more evidence.
                raise application_log.Invalid(entry.line)
            if status == "unconfirmed" and (not eligible or counts[key] != 1):
                status = "ineligible"
        rows.append(dict(line=entry.line, company=entry.name, role=entry.title, day=entry.day,
                         aliases=_aliases(entry.result), status=status, used=entry.used))
    return rows


def _evidence():
    def reject(number):
        raise ValueError

    if sys.stdin is None or sys.stdin.isatty():
        raise ValueError
    data = getattr(sys.stdin, "buffer", sys.stdin).read(_INPUT_LIMIT + 1)
    if isinstance(data, str):
        data = data.encode()
    if not isinstance(data, bytes) or len(data) > _INPUT_LIMIT:
        raise ValueError
    items = json.loads(data.decode("utf-8"), object_pairs_hook=plans._unique,
                       parse_constant=reject, parse_float=reject, parse_int=reject)
    if type(items) is not list:
        raise ValueError
    return items


def _changes(db, rows, matches, count):
    by_line = {row["line"]: row for row in rows}
    used = {row["used"] for row in rows if row["used"]}
    changes = {}
    if type(matches) is not dict or len(matches) > count:
        raise ValueError
    for line, digest in matches.items():
        if (type(line) is not int or line not in by_line or type(digest) is not str
                or not re.fullmatch("[a-f0-9]{64}", digest)):
            raise ValueError
        if by_line[line]["used"] == digest:
            continue
        if digest in used or by_line[line]["status"] != "unconfirmed":
            raise ValueError
        if ledger._receipt_target(db, digest) or ledger._outcome_target(db, digest):
            continue
        used.add(digest)
        changes[line] = digest
    return changes


def _annotate(data, provider, changes, outcomes=()):
    # Keep the BOM, mixed line endings, padding and all other cells verbatim.
    lines = data.decode("utf-8").split("\n")

    def append(number, render, item):
        fields = lines[number - 1].split("|")
        result = fields[6].rstrip()
        marker = render(provider, item, fields[1].strip(), fields[2].strip(), fields[3].strip(), result.strip())
        fields[6] = result + marker + fields[6][len(result):]
        lines[number - 1] = "|".join(fields)

    for number, digest in changes.items():
        append(number, application_log.receipt_marker, digest)
    for number, event in outcomes:
        append(number, application_log.outcome_marker, event)
    payload = "\n".join(lines).encode()
    if len(payload) > application_log._MAX_BYTES:
        raise ValueError
    entries, _ = application_log.parse(payload.decode("utf-8-sig"))
    return payload, entries


def _confirm(db, entry, p, digest):
    ledger._bind_receipt(db, entry, p, digest)
    if db.execute(
            "UPDATE applications SET status='confirmed' WHERE provider=? AND job=? "
            "AND mode='log' AND status='unconfirmed'", (p.provider, p.key)).rowcount != 1:
        raise ValueError


def _publish(source, directory, payload, verify_binding):
    name = ".jobhawk-" + secrets.token_hex(16) + ".tmp"
    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    owned = None
    published = False
    try:
        owned = os.fstat(fd)
        with os.fdopen(fd, "w+b", closefd=False) as stream:
            os.fchmod(fd, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(fd)
            ready = application_log._snapshot(os.fstat(fd))
            stream.seek(0)
            if stream.read(len(payload) + 1) != payload:
                raise ValueError
            verify_binding()
            source.verify()
            staged = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if application_log._snapshot(staged) != ready or stat.S_IMODE(staged.st_mode) != 0o600:
                raise ValueError
            os.replace(name, source.path.name, src_dir_fd=directory, dst_dir_fd=directory)
            published = True
            os.fsync(directory)
        current, _ = application_log.read(source.path, source.parent)
        if current.snapshot[:2] != (owned.st_dev, owned.st_ino) or current.data != payload:
            raise ValueError
    finally:
        try:
            if not published:
                # If the initial fstat failed, establish ownership before unlinking.
                if owned is None:
                    owned = os.fstat(fd)
                if os.path.samestat(owned, os.stat(name, dir_fd=directory, follow_symlinks=False)):
                    os.unlink(name, dir_fd=directory)
        finally:
            os.close(fd)


def mail(folder, provider, *, plan, dry_run):
    """Never open a mailbox. Only the host supplies verified individual assertions."""
    from . import mail_receipts

    if provider not in ("gmail", "outlook") or plan and dry_run:
        raise ValueError
    with ledger._journal(folder, refresh=False, read_only=True) as db:
        binding = ledger._receipt_binding(folder, db)
        original, (entries, _) = ledger._read_log(*binding[0])
        if plan:
            report = mail_receipts.plan(_rows(db, entries), provider)
            original.verify()
            return report

    # Do not hold either lock while waiting for the host's bounded input.
    if not dry_run and os.name != "posix":
        raise ValueError
    evidence = _evidence()
    lock = nullcontext() if dry_run else dna._locked(original.path.parent)
    with lock as location, ledger._journal(folder, write=not dry_run, refresh=False, read_only=dry_run) as db:
        def verify_binding():
            if ledger._receipt_binding(folder, db) != binding:
                raise ValueError

        verify_binding()
        source, (entries, _) = ledger._read_log(*binding[0])
        if original != source:
            raise ValueError
        rows = _rows(db, entries)
        changes = _changes(db, rows, mail_receipts.match(rows, provider, evidence), len(evidence))
        if changes:
            payload, _ = _annotate(source.data, provider, changes)
        source.verify()
        if changes and not dry_run:
            _, directory, parent = location
            if directory is None or source.parent != f"{parent.st_dev}:{parent.st_ino}":
                raise ValueError
            for entry, p in entries:
                if entry.line not in changes:
                    continue
                _confirm(db, entry, p, changes[entry.line])
            # Publish first. A crash before commit leaves a bound, replayable
            # marker for the next normal ledger refresh, with no change to waits.
            _publish(source, directory, payload, verify_binding)
    return dict(provider=provider, dry_run=dry_run, matched=len(changes), rows=sorted(changes))
