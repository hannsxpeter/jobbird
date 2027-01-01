"""A bounded local view of blocked jobs. A report can delay a job, never authorize one."""

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import sys

from . import application_log, dna, ledger, links, plans, storage


_LIMIT = 200
_AGE = 30 * 86400
_DELAYS = (3600, 21600, 86400)
_KINDS = {
    "screen": "Review the match, eligibility and local history on rediscovery.",
    "review": "Check the portal, Sent and local records. Do not resubmit.",
    "recheck": "Blocked before filling or sending. Recheck only on rediscovery.",
}
_FIELDS = {"url", "title", "company", "kind", "checks", "last_seen", "recheck_after"}


def _key(row):
    url = row.get("url")
    if type(url) is not str or len(url) > 2048 or not url.isprintable() or "?" in url or "#" in url:
        return None
    try:
        if links.identify(url)["url"] != url:
            return None
        provider, job, company = ledger.identity(url)
        return provider, job, company if provider == "workday" else ""
    except (TypeError, ValueError, UnicodeError):
        return None


def _labels(item):
    return all(type(s) is str and 0 < len(s) <= 500 and s.isprintable()
               for s in (item.get("title"), item.get("company")))


def _read(run_id):
    if run_id is None:
        return []
    if type(run_id) is not str or not re.fullmatch("[0-9a-f]{24}", run_id):
        raise ValueError
    folder = plans.root() / "reports"
    name = run_id + ".json"
    # This file is advisory. Never follow a substituted path into private documents.
    with dna._directory(folder) as (root, directory, parent):
        application_log._trusted(parent, private=True)
        file = root / name if directory is None else name
        info = os.stat(file, dir_fd=directory, follow_symlinks=False)
        application_log._trusted(info, private=True)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= 16_000_000:
            raise ValueError
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(file, flags, dir_fd=directory), "rb") as stream:
            opened = os.fstat(stream.fileno())
            application_log._trusted(opened, private=True)
            if not os.path.samestat(opened, info) or opened.st_nlink != 1 or opened.st_size != info.st_size:
                raise ValueError
            data = stream.read(info.st_size + 1)
            if len(data) != info.st_size or os.fstat(stream.fileno()).st_mtime_ns != opened.st_mtime_ns:
                raise ValueError
    report = json.loads(data, object_pairs_hook=plans._unique)
    if type(report) is not dict or report.get("run_id") != run_id:
        raise ValueError
    items = report.get("holds", [])
    if type(items) is not list or len(items) > _LIMIT:
        raise ValueError
    seen = set()
    for item in items:
        if (type(item) is not dict or item.keys() != _FIELDS or not _labels(item)
                or type(item["kind"]) is not str or item["kind"] not in _KINDS
                or type(item["checks"]) is not int or not 0 <= item["checks"] <= len(_DELAYS)
                or type(item["last_seen"]) is not int or not 0 <= item["last_seen"] < 253400000000):
            raise ValueError
        key = _key(item)
        checks, due = item["checks"], item["recheck_after"]
        if (not key or key in seen or bool(checks) != (item["kind"] == "recheck")
                or (checks and (type(due) is not int or due != item["last_seen"] + _DELAYS[checks - 1]))
                or (not checks and due is not None)):
            raise ValueError
        seen.add(key)
    return items


def previous(token):
    """Read the last local snapshot only while this plan is active."""
    state = plans.current()
    if len(state) != 5 or not token or token != state[0]:
        return []
    try:
        return _read(state[-1])
    except storage.UpgradeRequired:
        raise
    except (ValueError, OSError, RecursionError, OverflowError):
        # A missing report cannot remove a real attempt from either journal.
        return []


def defer(report, prior, now):
    """Filter the current verified shortlist only. Never enqueue a saved URL."""
    waiting = {_key(item) for item in prior if item["kind"] == "recheck"
               and now < item["recheck_after"] <= now + _DELAYS[-1]}
    if waiting:
        for row in report["jobs"]:
            if row.get("status") == "recommended" and _key(row) in waiting:
                row.update(status="held", hold_kind="waiting", reason="Waiting after a pre-application blocker.",
                           next_step="Recheck on a later authorized search.")


def update(report, prior, now):
    """Roll a local list forward across search families and source outages."""
    now = int(now)
    pending = {_key(item): item for item in prior if 0 <= now - item["last_seen"] < _AGE}
    resolved = {_key(row) for row in report["jobs"] if row.get("status") in ("sent", "submitted")}
    changes = {}
    for row in report["jobs"]:
        key = _key(row)
        if not key or key in resolved or not _labels(row):
            continue
        status, marker = row.get("status"), row.get("hold_kind")
        past = pending.get(key, {})
        if (past.get("kind") == "recheck" and now < past["recheck_after"]
                and status != "uncertain" and marker != "review"):
            continue
        if status in ("skipped", "manual", "recommended") and past.get("kind") != "review":
            pending.pop(key, None)
        if status not in ("held", "uncertain") or marker == "waiting":
            continue
        kind = "review" if status == "uncertain" or past.get("kind") == "review" else marker
        if kind not in ("review", "recheck"):
            kind = "screen"
        if key in changes and (changes[key]["kind"] == "review" or kind != "review"):
            continue
        checks = min(past.get("checks", 0) + 1, len(_DELAYS)) if kind == "recheck" else 0
        changes[key] = dict(url=row["url"], title=row["title"], company=row["company"], kind=kind,
                            last_seen=now, checks=checks, recheck_after=now + _DELAYS[checks - 1] if checks else None)
    items = list(changes.values())
    items.extend(item for key, item in pending.items() if key not in changes and key not in resolved)
    report["holds"] = items[:_LIMIT]


def show(as_json, *, summary=False):
    base = storage.directory(Path.home().resolve()) / "autopilot"
    if not base.is_dir():
        raise ValueError
    run_id = plans.current()[-1]
    if run_id is None:
        print("No saved run report for this plan yet.", file=sys.stderr)
        return 2
    items = _read(run_id)
    counts = Counter(item["kind"] for item in items)
    totals = dict(total=len(items), **{kind: counts[kind] for kind in _KINDS})
    if as_json:
        print(json.dumps(totals if summary else dict(totals, holds=items)))
    else:
        print(" | ".join(f"{label.capitalize()} {count}" for label, count in totals.items()))
        if not summary:
            for item in items:
                print(item["company"], "|", item["title"], "|", item["url"])
                print(_KINDS[item["kind"]])
                if item["recheck_after"]:
                    print("Earliest recheck", datetime.fromtimestamp(
                        item["recheck_after"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    return 0
