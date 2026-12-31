"""Lexical checks for explicit local file inputs. No filesystem access."""

import ntpath
from pathlib import PurePath, PureWindowsPath


def _reserved(part):
    if ":" in part:
        return True
    if hasattr(ntpath, "isreserved"):  # os.path.isreserved on Windows since Python 3.13
        return ntpath.isreserved(part)
    # Python 3.11 and 3.12 only check device names in the last component.
    return (part.endswith((" ", ".")) or any(ord(c) < 32 or c in '<>"|?*' for c in part)
            or PureWindowsPath(part).is_reserved())


def safe_path(path: PurePath) -> bool:
    if not path.name or path.name == ".." or path.anchor == "//" or path.drive.startswith("\\\\"):
        return False
    if not isinstance(path, PureWindowsPath):
        return True
    if path.drive and not path.is_absolute():
        return False
    return not any(_reserved(part) for part in path.parts if part != path.anchor)
