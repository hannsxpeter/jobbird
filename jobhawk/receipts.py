"""Compare one explicit local file with short CV labels in an Autopilot report."""

from hashlib import sha256
import json
import math
import os
import re
import stat

from . import dna, localfiles, pipeline, plans, platforms, resume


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
