"""Choose private state without creating it or following links."""

import os
from pathlib import Path
import stat


NAME = ".jobhawk"
_UNSAFE = "Cannot use .jobhawk history. Check that .jobhawk is a readable directory without links or junctions."


class UpgradeRequired(ValueError):
    """History cannot safely be opened until the manual upgrade is complete."""


def directory(parent: Path, *, dir_fd=None) -> Path:
    """Check relative to the pinned parent when the caller has one."""
    legacy = ".jobbird"
    try:
        os.stat(legacy if dir_fd is not None else parent / legacy, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return _checked_directory(parent, dir_fd)
    except OSError:
        raise UpgradeRequired("Cannot check for .jobbird history. Check directory access before using .jobhawk.") from None
    raise UpgradeRequired(
        "Finish the JobHawk upgrade. Stop all commands and schedules. Rename .jobbird to .jobhawk "
        "only if .jobbird is a real directory and .jobhawk is absent. If both exist or either is a "
        "link, resolve the conflict without merging or overwriting history.")


def _checked_directory(parent, dir_fd):
    path = parent / NAME
    name = NAME if dir_fd is not None else path
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return path
    except OSError:
        raise UpgradeRequired(_UNSAFE) from None
    if (not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise UpgradeRequired(_UNSAFE)
    try:
        if os.name == "nt":
            # Windows access() does not check directory ACLs.
            with os.scandir(path):
                pass
        elif not os.access(name, os.R_OK | os.X_OK, dir_fd=dir_fd, follow_symlinks=False):
            raise UpgradeRequired(_UNSAFE)
    except OSError:
        raise UpgradeRequired(_UNSAFE) from None
    return path
