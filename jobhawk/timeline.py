"""Opt-in, offline CLI history. Nothing here reads a plan or runs Autopilot."""

from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import sys

from . import dna, localfiles, pipeline, plans, reports, storage

if os.name == "nt":
    from . import windows_acl
else:
    windows_acl = None


_FILE = "timeline.json"
_BYTES = 512 * 1024
_EVENTS = 5000
_REMOVE = "To erase this history, close timeline commands and delete only ~/.jobhawk/autopilot/timeline.json."
_ERROR = ("Could not complete the timeline request. Check the report, ID, dates, channel and private "
          "history. Retry if another timeline command is running.")


def arguments(commands):
    parser = commands.add_parser("timeline", help="track anonymous application stages offline",
                                 description="Save up to 500 anonymous IDs and 5,000 dated events locally.",
                                 allow_abbrev=False, epilog=_REMOVE)
    sub = parser.add_subparsers(dest="action", required=True)
    load = sub.add_parser("import", allow_abbrev=False, help="import attempts from one local Autopilot report")
    load.add_argument("path", type=Path, metavar="PATH", help="UTF-8 JSON up to 512 KiB")
    record = sub.add_parser("record", allow_abbrev=False, help="append a dated stage to a new or existing ID",
                            description="Use an uppercase letter and 1 to 5 digits. Keep the same channel per ID.")
    record.add_argument("id", metavar="ID")
    record.add_argument("stage", choices=pipeline._STAGES)
    record.add_argument("--date", required=True, metavar="YYYY-MM-DD", help="stage date, through today (UTC)")
    record.add_argument("--channel", choices=pipeline._CHANNELS, help="default for a new ID is manual")
    record.add_argument("--next-date", metavar="YYYY-MM-DD")
    show = sub.add_parser("show", allow_abbrev=False, help="review progress and next actions (UTC)", epilog=_REMOVE)
    for item in (load, record, show):
        item.add_argument("--json", action="store_true", help="print one JSON document")


def _number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def _regular(info, private):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= _BYTES
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError
    if private and os.name == "posix" and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _opened(name, directory, info, *, private):
    """Check the same handle that supplies the data, including its current Windows DACL."""
    _regular(info, private)
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        opened = os.fstat(stream.fileno())
        _regular(opened, private)
        if not os.path.samestat(opened, info):
            raise ValueError
        if private and windows_acl is not None:
            windows_acl.check_file(stream.fileno())
        yield stream, opened


def _bytes(name, directory, info, *, private):
    with _opened(name, directory, info, private=private) as (stream, opened):
        data = stream.read(_BYTES + 1)
        if len(data) != info.st_size or _identity(opened) != _identity(os.fstat(stream.fileno())):
            raise ValueError
    return data


def _read(name, directory, info, *, private=False):
    data = _bytes(name, directory, info, private=private)
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=plans._unique,
                      parse_float=_number, parse_constant=_number)


def _project(path, today):
    if not localfiles.safe_path(path):
        raise ValueError
    with dna._directory(path.parent) as (folder, directory, _):
        name = path.name if directory is not None else folder / path.name
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        report = _read(name, directory, info)
    if type(report) is not dict:
        raise ValueError
    skipped = dict.fromkeys(pipeline._SKIPPED, 0)
    rows = pipeline._autopilot(report, today, skipped)
    if "run_id" in report:
        key = report["run_id"]
        demo = report["mode"] == "fictional preview" and key == "demo"
        if not demo and (type(key) is not str or not re.fullmatch("[0-9a-f]{24}", key)):
            raise ValueError
    else:
        # Normalize equivalent UTC spellings for older reports without a run ID.
        key = datetime.fromisoformat(report["checked_at"]).isoformat()
    return sha256(key.encode("ascii")).hexdigest(), rows, sum(skipped.values())


def _private(path, info, mask):
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & mask):
        raise ValueError
    if windows_acl is not None:
        windows_acl.check_directory(path, info, private=mask == 0o077)


@contextmanager
def _storage(write):
    """Pin the same private directory as plans.root. A first show must create nothing."""
    home = Path.home()
    if not home.is_absolute() or home.anchor == "//":
        raise ValueError
    with ExitStack() as stack:
        folder, directory, info = stack.enter_context(dna._directory(home))
        if windows_acl is not None:
            windows_acl.check_directory(folder, info, private=False)
        base = storage.directory(folder, dir_fd=directory)
        for part, mask in ((base.name, 0o022), ("autopilot", 0o077)):
            child = folder / part
            if write:
                try:
                    os.mkdir(part if directory is not None else child, 0o700, dir_fd=directory)
                except FileExistsError:
                    pass
            try:
                folder, directory, info = stack.enter_context(dna._directory(child))
            except FileNotFoundError:
                if write:
                    raise
                yield None
                return
            _private(folder, info, mask)
        if write:
            # The history inode changes at every commit. Lock a stable object instead.
            if directory is not None:
                import fcntl
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_TEMPORARY
                stack.callback(os.close, os.open(folder / ".timeline.lock", flags))
        yield folder, directory, info


def _existing(name, directory):
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    _regular(info, True)
    return info


def _publish_new(temp, name, directory):
    """Move once without replacement. A link then unlink can strand two names after a crash."""
    if os.name == "nt":
        os.rename(temp, name)  # Windows refuses an existing destination.
        return
    # POSIX os.rename overwrites. Keep both names relative to the pinned directory.
    import ctypes
    if sys.platform == "darwin":
        symbol, flags = "renameatx_np", 4  # RENAME_EXCL
    elif sys.platform == "linux":
        symbol, flags = "renameat2", 1  # RENAME_NOREPLACE
    else:
        raise OSError
    rename = getattr(ctypes.CDLL(None, use_errno=True), symbol, None)
    if rename is None:
        raise OSError
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    if rename(directory, os.fsencode(temp), directory, os.fsencode(name), flags) != 0:
        raise OSError(ctypes.get_errno(), "Exclusive timeline publication failed.")


def _save(location, name, previous, state):
    folder, directory, original = location
    data = json.dumps(state, separators=(",", ":")).encode("ascii")
    if len(data) > _BYTES:
        raise ValueError
    temp = ".timeline-" + secrets.token_hex(16) + ".tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if directory is None:
        temp = folder / temp
        fd = reports._private(str(temp), flags)
    else:
        fd = os.open(temp, flags, 0o600, dir_fd=directory)
    owned = None
    try:
        with os.fdopen(fd, "wb") as stream:
            owned = os.fstat(fd)
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        current = dna._check_directory(folder)
        if windows_acl is not None:
            home = folder.parent.parent
            windows_acl.check_directory(home, home.lstat(), private=False)
        _private(folder.parent, folder.parent.lstat(), 0o022)
        _private(folder, current, 0o077)
        storage.directory(folder.parent.parent)
        fresh = _existing(temp, directory)
        if (not os.path.samestat(original, current) or fresh is None or not os.path.samestat(owned, fresh)
                or _bytes(temp, directory, fresh, private=True) != data):
            raise ValueError
        if previous is None:
            _publish_new(temp, name, directory)
        else:
            latest = _existing(name, directory)
            if latest is None or _identity(latest) != _identity(previous):
                raise ValueError
            if windows_acl is not None:
                # ACL changes need not affect file timestamps. Close before Windows rename.
                with _opened(name, directory, latest, private=True):
                    pass
            os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
        owned = None
    finally:
        if owned is not None and os.path.samestat(owned, os.stat(temp, dir_fd=directory, follow_symlinks=False)):
            os.unlink(temp, dir_fd=directory)
    if directory is not None:
        os.fsync(directory)


def _validate(state, today):
    """Validate every dated event, including history hidden by a later stage."""
    plans._fields(state, ("version", "items"))
    items = state["items"]
    if (type(state["version"]) is not int or state["version"] != 1
            or type(items) is not dict or len(items) > pipeline._LIMIT):
        raise ValueError
    sources = {}
    count = 0
    for label, item in items.items():
        imported = type(item) is dict and "source" in item
        plans._fields(item, ("channel", "events", "source", "row") if imported else ("channel", "events"))
        events = item["events"]
        if type(events) is not list or not events:
            raise ValueError
        count += len(events)
        if count > _EVENTS:
            raise ValueError
        previous = None
        for event in events:
            plans._fields(event, ("stage", "date"), ("next_date",))
            pipeline._snapshot(dict(event, id=label, channel=item["channel"]), today, set())
            if previous and (event["date"] < previous["date"] or event == previous):
                raise ValueError
            previous = event
        if imported:
            key, row = item["source"], item["row"]
            stage = events[0]["stage"]
            if (type(key) is not str or not re.fullmatch("[0-9a-f]{64}", key)
                    or type(row) is not int or not 1 <= row <= pipeline._LIMIT or (key, row) in sources
                    or not re.fullmatch("T[1-9][0-9]{0,2}", label) or int(label[1:]) > pipeline._LIMIT
                    or stage not in ("submitted", "sent", "uncertain") or "next_date" in events[0]
                    or (stage != "uncertain" and pipeline._channel(stage, "") != item["channel"])):
                raise ValueError
            sources[key, row] = label
    return sources


def _receipt(label, item):
    return dict(id=label, row=item["row"], date=item["events"][0]["date"])


def _merge(items, sources, key, rows, skipped):
    unused = (f"T{i}" for i in range(1, pipeline._LIMIT + 1) if f"T{i}" not in items)
    before = len(items)
    receipts = []
    for snapshot in rows:
        row = int(snapshot["id"][1:])
        label = sources.get((key, row))
        if label is None:
            label = next(unused, None)
            if label is None:
                raise ValueError
            event = dict(stage=snapshot["stage"], date=snapshot["date"])
            items[label] = dict(channel=snapshot["channel"], events=[event], source=key, row=row)
        receipts.append(_receipt(label, items[label]))
    return dict(added=len(items) - before, skipped=skipped, receipts=receipts)


def _current(label, item):
    return dict(item["events"][-1], id=label, channel=item["channel"])


def _append(items, args, event):
    item = items.setdefault(args.id, dict(channel=args.channel or "manual", events=[]))
    if args.channel is not None and args.channel != item["channel"]:
        raise ValueError
    events = item["events"]
    added = not events or events[-1] != event
    if added:
        events.append(event)
    return dict(added=int(added), current=_current(args.id, item))


def _show(items, today):
    current = [_current(label, item) for label, item in items.items()]
    result = pipeline.analyze(current, as_of=today.isoformat())
    progress = {channel: dict(total=0, ever_interviewed=0, ever_offered=0,
                              stage_counts=dict.fromkeys(result["stage_counts"], 0))
                for channel in result["channel_counts"]}
    receipts = []
    for label, item in items.items():
        counts = progress[item["channel"]]
        stages = {event["stage"] for event in item["events"]}
        counts["total"] += 1
        counts["ever_interviewed"] += "interview" in stages
        counts["ever_offered"] += "offer" in stages
        counts["stage_counts"][item["events"][-1]["stage"]] += 1
        if "source" in item:
            receipts.append(_receipt(label, item))
    return dict(result, by_channel=progress, current=current, receipts=receipts)


def _run(args):
    today = datetime.now(timezone.utc).date()
    if args.action == "import":
        key, rows, skipped = _project(args.path, today)
        if not rows:
            return dict(added=0, skipped=skipped, receipts=[])
    elif args.action == "record":
        event = dict(stage=args.stage, date=args.date)
        if args.next_date is not None:
            event["next_date"] = args.next_date
        channel = "manual" if args.channel is None else args.channel
        pipeline._snapshot(dict(event, id=args.id, channel=channel), today, set())
    elif args.action != "show":
        raise ValueError
    with _storage(args.action != "show") as location:
        if location is None:
            return _show({}, today)
        folder, directory, _ = location
        name = _FILE if directory is not None else folder / _FILE
        previous = _existing(name, directory)
        state = (_read(name, directory, previous, private=True) if previous is not None
                 else dict(version=1, items={}))
        sources = _validate(state, today)
        items = state["items"]
        if args.action == "show":
            return _show(items, today)
        result = (_merge(items, sources, key, rows, skipped) if args.action == "import"
                  else _append(items, args, event))
        if result["added"]:
            _validate(state, today)
            _save(location, name, previous, state)
        return result


def _line(row):
    line = " | ".join((row["id"], row["stage"], row["channel"], row["date"]))
    return line + (" | next " + row["next_date"] if "next_date" in row else "")


def _render(result):
    if result["action"] == "record":
        status = "Recorded" if result["added"] else "Already recorded"
        return status + " | " + _line(result["current"]) + "\n" + _REMOVE
    if result["action"] == "import":
        lines = [f"Imported {result['added']} | Skipped {result['skipped']}"]
    else:
        lines = [f"JobHawk timeline | {result['as_of']} UTC"]
        for channel, counts in result["by_channel"].items():
            stages = " | ".join(f"{n} {stage}" for stage, n in counts["stage_counts"].items() if n)
            lines.append(f"{channel} | {counts['total']} IDs | {counts['ever_interviewed']} ever interviewed"
                         f" | {counts['ever_offered']} ever offered" + (" | " + stages if stages else ""))
        lines.extend(_line(row) for row in result["current"])
        lines.append(pipeline.render(dict(result, mode="pipeline")))
    for row in result["receipts"]:
        lines.append(f"{row['id']} | row {row['row']} | {row['date']} UTC")
    return "\n".join([*lines, _REMOVE])


def command(args) -> int:
    try:
        result = dict(_run(args), mode="timeline", action=args.action, removal=_REMOVE)
        text = json.dumps(result) if args.json else _render(result)
    except (OSError, ValueError, RuntimeError, TypeError, OverflowError, ImportError, KeyboardInterrupt) as exc:
        message = str(exc) if isinstance(exc, storage.UpgradeRequired) else _ERROR
        if args.json:
            print(json.dumps(dict(mode="timeline", errors=[message])))
        else:
            print(message, file=sys.stderr)
        return 2
    print(text)
    return 0
