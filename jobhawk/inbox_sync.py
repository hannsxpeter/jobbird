"""Apply bounded host assertions to a connected log without opening a mailbox."""

from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time

from . import application_log, dna, ledger, receipts


def _window(now):
    local = time.localtime(now)
    return local.tm_year, local.tm_yday, local.tm_zone, local.tm_gmtoff, os.environ.get("TZ")


def _snapshot(folder, provider, binding, source, cutoff, window):
    journal = application_log.private_journal(folder / "ledger.sqlite3")
    scope = (provider, binding, source.snapshot, journal.st_size, journal.st_mtime_ns, journal.st_ctime_ns,
             cutoff, window)
    token = sha256(json.dumps(scope).encode())
    token.update(source.data)
    # Carry the plan's last eligible second inside the existing 64 hex characters.
    return f"{cutoff:010x}" + token.hexdigest()[10:]


@contextmanager
def _open(folder, save):
    if not save:
        with ledger._journal(folder, refresh=False, read_only=True) as db:
            yield db, ledger._receipt_binding(folder, db), None
        return

    # Locate the directory before taking the locks in the same order as receipts.
    with ledger._journal(folder, refresh=False, read_only=True) as db:
        original = ledger._receipt_binding(folder, db)
    try:
        with dna._locked(Path(original[0][0]).parent) as location, ledger._journal(
                folder, write=True, refresh=False) as db:
            if ledger._receipt_binding(folder, db) != original:
                raise ValueError
            yield db, original, location
    except OSError:
        raise ledger.Blocked(ledger._UNAVAILABLE) from None


def _rows(db, entries):
    rows = receipts._rows(db, entries)
    counts = Counter((p.provider, p.key) for _, p in entries)
    eligible = {}
    for row, (entry, p) in zip(rows, entries, strict=True):
        key = p.provider, p.key
        prior = db.execute(
            "SELECT company,alias,day,mode,status,time,date_only FROM applications JOIN logged USING(provider,job) "
            "WHERE provider=? AND job=?", key).fetchone()
        row["status"] = "ineligible"
        if counts[key] != 1 or not prior:
            continue
        company, alias, day, mode, status, when, date_only = prior
        if not ledger._same_attempt(db, entry, p, company, alias, day, when, date_only):
            continue
        if mode == "log" and status != entry.status:
            continue
        row["status"] = entry.status
        floor = ledger._reservation_floor(when, status, date_only)
        eligible[entry.line] = entry, p, mode == "log" and status == "unconfirmed", floor
    return rows, eligible


def _changes(db, eligible, matches, count, cutoff):
    if type(matches) is not list or len(matches) > count:
        raise ValueError
    candidates = []
    seen = set()
    invites, rejections = {}, {}
    for match in matches:
        if type(match) is not dict or match.keys() != {"line", "digest", "at", "kind"}:
            raise ValueError
        line = match["line"]
        if type(line) is not int or line not in eligible:
            raise ValueError
        entry, _, _, floor = eligible[line]
        event = application_log.Outcome(match["digest"], match["kind"], match["at"])
        if not event.valid(entry.day) or event.digest in seen:
            raise ValueError
        seen.add(event.digest)
        if not floor <= event.at <= cutoff or entry.screened_out:
            continue
        if ledger._receipt_target(db, event.digest) or ledger._outcome_target(db, event.digest):
            continue
        if event.kind == "interview_requested":
            invites[line] = max(invites.get(line, -1), event.at)
        elif event.kind == "rejected":
            rejections[line] = min(rejections.get(line, event.at), event.at)
        candidates.append((line, event))

    changes, confirmations, stages = [], {}, {}
    for line, event in sorted(candidates, key=lambda item: item[1].at):
        entry, p, confirmable, _ = eligible[line]
        if line not in stages:
            stages[line] = ledger._outcomes(db, (p.provider, p.key, entry.day))
        prior = stages[line]
        if event.kind == "interview_requested" and event.at != invites[line]:
            continue
        if event.kind == "application_received":
            # A late receipt can still establish submission without changing a later result.
            if entry.used or event.kind in prior or (prior and not confirmable):
                continue
            if confirmable:
                confirmations[line] = event.digest
        elif ("rejected" in prior or invites.get(line, -1) >= rejections.get(line, ledger._UTC_END)
              or event.at <= prior.get("interview_requested", -1)):
            continue
        changes.append((line, event))
        prior[event.kind] = event.at
    return changes, confirmations


def run(folder, provider, payload=None, *, dry_run=False):
    """Plan or reconcile only the exact log and journal observed by the host."""
    from . import inbox_match

    if type(provider) is not str or provider not in ("gmail", "outlook") or type(dry_run) is not bool:
        raise ValueError
    if payload is None:
        if dry_run:
            raise ValueError
    elif (type(payload) is not dict or payload.keys() != {"snapshot", "events"}
          or type(payload["snapshot"]) is not str or not re.fullmatch("[0-9a-f]{64}", payload["snapshot"])
          or type(payload["events"]) is not list or len(payload["events"]) > 100
          or not dry_run and os.name != "posix"):
        raise ValueError

    with _open(folder, payload is not None and not dry_run) as (db, binding, location):
        now = int(time.time())
        cutoff = now if payload is None else int(payload["snapshot"][:10], 16)
        if not 0 <= cutoff <= now:
            raise ValueError
        window = _window(now)

        def verify_binding():
            current = int(time.time())
            if current < cutoff or _window(current) != window or ledger._receipt_binding(folder, db) != binding:
                raise ValueError

        source, (entries, _) = ledger._read_log(*binding[0])
        snapshot = _snapshot(folder, provider, binding, source, cutoff, window)
        if payload is not None and payload["snapshot"] != snapshot:
            raise ValueError
        rows, eligible = _rows(db, entries)
        if payload is None:
            result = inbox_match.plan(rows, provider)
            source.verify()
            verify_binding()
            return dict(result, snapshot=snapshot)

        events = payload["events"]
        matches = inbox_match.match(rows, provider, events)
        changes, confirmations = _changes(db, eligible, matches, len(events), cutoff)
        if changes:
            data, annotated = receipts._annotate(source.data, provider, confirmations, changes)
        source.verify()
        verify_binding()
        if changes and not dry_run:
            _, directory, parent = location
            if directory is None or source.parent != f"{parent.st_dev}:{parent.st_ino}":
                raise ValueError
            by_line = {entry.line: entry for entry in annotated}
            for line, event in changes:
                entry, posting, _, _ = eligible[line]
                if confirmations.get(line) == event.digest:
                    receipts._confirm(db, entry, posting, event.digest)
                ledger._bind_outcome(db, by_line[line], posting, event)

            # An interruption before SQLite commit leaves replayable markers.
            receipts._publish(source, directory, data, verify_binding)
    return dict(provider=provider, dry_run=dry_run,
                changes=[dict(line=line, kind=event.kind, at=event.at) for line, event in changes])
