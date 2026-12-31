"""Offline maintenance of explicitly selected, private Profile DNA libraries."""

from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import stat
import sys

from . import dna, localfiles, plans, storage, timeline


_REGISTRY = "profile-refresh.json"
_RESERVED = {".jobbird", storage.NAME}
_ENTRIES = 10_000
_DEPTH = 16
_FILES = 512
_BYTES = 4 * 1024 * 1024
_TOTAL = 64 * 1024 * 1024
_ERRORS = (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError, InvalidOperation)


def _root(folder):
    if not folder.is_absolute() or not localfiles.safe_path(folder):
        raise ValueError
    folder = dna._local_path(folder)
    if (any(part.casefold() in _RESERVED for part in folder.parts)
            or dna._local_path(Path.home()).is_relative_to(folder)):
        raise ValueError
    return folder


def _pin(info):
    return [info.st_dev, info.st_ino]


def _verify(location, pin):
    path, directory, info = location
    current = dna._check_directory(path)
    if _pin(info) != pin or not os.path.samestat(info, current):
        raise ValueError
    timeline._private(path, current, 0o077)
    # Also exclude native snapshot trees copied outside the reserved state paths.
    try:
        os.stat("snapshot.sqlite3" if directory is not None else path / "snapshot.sqlite3",
                dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError


def _inventory(root, counts):
    """Bound the whole walk before writing. Store only exact relative parent paths."""
    with dna._directory(root) as location:
        pin = _pin(location[2])
        _verify(location, pin)
    pending = [(root, pin)]
    folders = {}
    remaining = _ENTRIES
    while pending:
        folder, expected = pending.pop()
        try:
            with dna._directory(folder) as location:
                _verify(location, expected)
                directory = location[1]
                with os.scandir(directory if directory is not None else folder) as entries:
                    for entry in entries:
                        remaining -= 1
                        if remaining < 0:
                            raise OverflowError
                        if entry.name == "dna.json":
                            if len(folders) >= _FILES:
                                raise OverflowError
                            folders[str(folder.relative_to(root))] = expected
                            continue
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                        child = folder / entry.name
                        if (entry.name.casefold() in _RESERVED or not localfiles.safe_path(child)
                                or len(child.relative_to(root).parts) > _DEPTH):
                            counts["skipped"] += 1
                            continue
                        info = os.stat(entry.name if directory is not None else child,
                                       dir_fd=directory, follow_symlinks=False)
                        pending.append((child, _pin(info)))
        except OverflowError:
            raise ValueError("The saved profile library exceeds the scan limits.") from None
        except (ValueError, OSError):
            if folder == root:
                raise
            counts["skipped"] += 1
    return dict(identity=pin, folders=folders)


def _read(name, directory, expected):
    """Check the opened file as well as the directory entry before and after reading."""
    def validate(info):
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= _BYTES
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (os.name == "posix" and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600))):
            raise ValueError

    current = os.stat(name, dir_fd=directory, follow_symlinks=False)
    validate(current)
    if timeline._identity(current) != timeline._identity(expected):
        raise ValueError
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        opened = os.fstat(stream.fileno())
        validate(opened)
        if not os.path.samestat(opened, expected):
            raise ValueError
        if timeline.windows_acl is not None:
            timeline.windows_acl.check_file(stream.fileno())
        data = stream.read(expected.st_size + 1)
        current = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if (len(data) != expected.st_size or timeline._identity(current) != timeline._identity(expected)
                or timeline._identity(os.fstat(stream.fileno())) != timeline._identity(opened)):
            raise ValueError
        return data


def _number(value):
    # Refuse numeric edits that JSON's float round trip would silently change.
    number = timeline._number(value)
    if Decimal(value) != Decimal(str(number)):
        raise ValueError
    return number


def _check_depth(value, depth=0):
    # Bound indentation costs even for deeply nested, unfamiliar fields.
    if depth > 32:
        raise ValueError
    if isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            _check_depth(item, depth + 1)


def _decode(data):
    profile = json.loads(data.decode("utf-8"), object_pairs_hook=plans._unique,
                         parse_float=_number, parse_constant=_number)
    _check_depth(profile)
    lists = (*dna._RECORDS, "roles", "timeline", "skills", "context", "transferable", "transferable_evidence",
             "focus", "gaps", "linkedin", "github")
    if (type(profile) is not dict or type(profile.get("schema_version")) is not int
            or profile["schema_version"] != 1 or any(type(profile.get(k)) is not list for k in lists)
            or len(profile["roles"]) > 4096):
        raise ValueError
    for role in profile["roles"]:
        if type(role) is not dict or type(role.get("title")) is not str or not role["title"].strip():
            raise ValueError
    for section in dna._RECORDS:
        if len(profile[section]) > 512:
            raise ValueError
        fields = dna._record(section)
        for record in profile[section]:
            if (type(record) is not dict
                    or any(type(record.get(key)) is not type(default) for key, default in fields.items())):
                raise ValueError
    return profile


def _refresh(root, library, counts, dry_run, budget):
    with dna._directory(root) as base:
        _verify(base, library["identity"])

    def verify(location):
        with dna._directory(root) as base:
            _verify(base, library["identity"])
        _verify(location, pin)

    def check(temp, payload):
        staged = os.stat(temp, dir_fd=directory, follow_symlinks=False)
        if _read(temp, directory, staged) != payload:
            raise ValueError
        verify(location)
        if _read(name, directory, original) != data:
            raise ValueError

    accepted = {}
    for relative, pin in library["folders"].items():
        folder = root / relative
        try:
            with (dna._directory(folder) if dry_run else dna._locked(folder, verify=verify)) as location:
                verify(location)
                directory = location[1]
                name = "dna.json" if directory is not None else folder / "dna.json"
                original = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if original.st_size > budget or original.st_size > _BYTES:
                    raise ValueError
                budget -= original.st_size
                data = _read(name, directory, original)
                profile = _decode(data)
                fields = dna.derived(profile)
                changed = any(profile.get(k) != v for k, v in fields.items())
                if changed and not dry_run:
                    try:
                        dna.save(folder, profile | fields, locked=location, check=check)
                    except dna.PublishedUnsynced:
                        counts["unsynced"] = counts.get("unsynced", 0) + 1
            counts["updated" if changed else "unchanged"] += 1
            accepted[relative] = pin
        except _ERRORS:
            counts["skipped"] += 1
    return accepted, budget


def _validate(state):
    plans._fields(state, ("version", "libraries"))
    libraries = state["libraries"]
    if (type(state["version"]) is not int or state["version"] != 1
            or type(libraries) is not dict or len(libraries) > 16):
        raise ValueError
    files = 0
    for name, library in libraries.items():
        if str(_root(Path(name))) != name:
            raise ValueError
        plans._fields(library, ("identity", "folders"))
        folders = library["folders"]
        if type(folders) is not dict or not folders:
            raise ValueError
        files += len(folders)
        if files > _FILES:
            raise ValueError
        for pin in (library["identity"], *folders.values()):
            if type(pin) is not list or len(pin) != 2 or any(type(n) is not int or n < 0 for n in pin):
                raise ValueError
        for key in folders:
            part = Path(key)
            if (part.anchor or str(part) != key or len(part.parts) > _DEPTH
                    or (key != "." and not localfiles.safe_path(part))
                    or any(p == ".." or p.casefold() in _RESERVED for p in part.parts)):
                raise ValueError
    return libraries


@contextmanager
def _registry(*, create=False, preview=False):
    """Reuse the guarded private JSON store. Serialize opt-out with automatic writes."""
    if not create:
        with timeline._storage(False) as location:
            if location is None:
                yield {}
                return
            folder, directory, _ = location
            name = _REGISTRY if directory is not None else folder / _REGISTRY
            previous = timeline._existing(name, directory)
            if previous is None:
                yield {}
                return
            if preview:
                yield _validate(timeline._read(name, directory, previous, private=True))
                return
    with timeline._storage(True) as location:
        folder, directory, _ = location
        name = _REGISTRY if directory is not None else folder / _REGISTRY
        previous = timeline._existing(name, directory)
        state = (timeline._read(name, directory, previous, private=True) if previous is not None
                 else dict(version=1, libraries={}))
        libraries = _validate(state)
        before = libraries.copy()
        yield libraries
        if libraries != before:
            _validate(state)
            timeline._save(location, name, previous, state)


def _removals(root, libraries):
    """Use the stored identity for an exact path, even if another folder now occupies it."""
    if str(root) in libraries:
        identity = libraries[str(root)]["identity"]
    else:
        try:
            with dna._directory(root) as (_, _, info):
                identity = _pin(info)
        except (OSError, ValueError):
            return []
    return [name for name, item in libraries.items() if item["identity"] == identity]


def _enroll(root, library, counts):
    """Check the largest possible union under the registry lock before any profile write."""
    with _registry(create=True) as libraries:
        name = str(root)
        previous = libraries.get(name)
        retained = previous["folders"] if previous else {}
        if previous and previous["identity"] != library["identity"]:
            raise ValueError
        for key, pin in library["folders"].items():
            if key in retained and retained[key] != pin:
                raise ValueError

        # One physical directory can hold only one dna.json. Reserve unavailable
        # paths as well, including those in an ancestor or nested registration.
        pins, paths = set(), set()
        for other, item in libraries.items():
            if other == name:
                continue
            if item["identity"] == library["identity"]:
                raise ValueError
            for key, pin in item["folders"].items():
                pins.add(tuple(pin))
                paths.add(Path(other) / key)
        folders = retained | library["folders"]
        for key, pin in folders.items():
            if tuple(pin) in pins or root / key in paths:
                raise ValueError
            pins.add(tuple(pin))
            paths.add(root / key)

        if folders:
            candidate = dict(version=1, libraries=libraries | {name: dict(library, folders=folders)})
            _validate(candidate)
            if len(json.dumps(candidate, separators=(",", ":"))) > timeline._BYTES:
                raise ValueError
        accepted, _ = _refresh(root, library, counts, False, _TOTAL)
        enrolled = retained | accepted
        if enrolled:
            libraries[name] = dict(library, folders=enrolled)
        counts["enrolled"] = len(enrolled)


def _warn_unsynced(counts):
    if total := counts.get("unsynced"):
        noun = "update" if total == 1 else "updates"
        print(f"Warning | Published {total} saved profile {noun}. Directory sync failed. "
              "Changes may be lost after a crash.", file=sys.stderr)


def automatic():
    """A library failure never changes the outcome of a native profile save."""
    counts = dict(updated=0, unchanged=0, skipped=0)
    budget = _TOTAL
    try:
        with _registry() as libraries:
            for name, library in libraries.items():
                try:
                    _, budget = _refresh(Path(name), library, counts, False, budget)
                except _ERRORS:
                    counts["skipped"] += len(library["folders"])
    except _ERRORS:
        counts["skipped"] += 1
    _warn_unsynced(counts)
    if counts["skipped"]:
        print("Saved profile refresh | Skipped", counts["skipped"], file=sys.stderr)


def command(args):
    root = _root(args.refresh_saved)
    counts = dict(updated=0, unchanged=0, skipped=0)
    if args.auto_refresh == "off":
        with _registry(preview=args.dry_run) as libraries:
            names = _removals(root, libraries)
            if args.dry_run:
                counts = dict(would_remove=len(names))
            else:
                for name in names:
                    del libraries[name]
                counts = dict(removed=len(names))
    else:
        library = _inventory(root, counts)
        try:
            if args.auto_refresh == "on" and not args.dry_run:
                _enroll(root, library, counts)
            else:
                _refresh(root, library, counts, args.dry_run, _TOTAL)
                if args.dry_run:
                    counts["would_update"] = counts.pop("updated")
        finally:
            _warn_unsynced(counts)
    print(json.dumps(counts) if args.json else " | ".join(
        f"{key.replace('_', ' ').capitalize()} {value}" for key, value in counts.items()))
    return 0
