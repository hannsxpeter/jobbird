"""Publish one validated resume as a new private local file."""

from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import stat
import string


_FORMATS = ("json", "txt", "md", "docx", "pdf")
_JSON_LIMIT = 512 * 1024
# Character references render as literal text, including inside headings.
# Escape URL and email punctuation too, so readers cannot infer bare links.
_LITERAL = str.maketrans({ch: f"&#{ord(ch)};" for ch in string.punctuation + "\t"})


def _literal(line):
    # Markdown treats four leading spaces as code, where references stay raw.
    body = line.lstrip(" ")
    return "&#32;" * (len(line) - len(body)) + body.translate(_LITERAL)


def _markdown(document):
    blocks = []
    header = document["header"]
    if header:
        blocks.append("# " + _literal(header[0]))
        blocks.extend(map(_literal, header[1:]))
    for section in document["sections"]:
        blocks.append("## " + _literal(section["heading"]))
        blocks.extend(map(_literal, section["lines"]))
    return "\n\n".join(blocks) + "\n"


def _generate(document, style, fmt):
    from . import cv, resume

    if fmt == "json":
        data = (json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
        if len(data) > _JSON_LIMIT:
            raise ValueError
        return data, None
    if fmt in ("txt", "md"):
        text = _markdown(document) if fmt == "md" else "\n".join(cv.lines(document)) + "\n"
        if len(text) > resume._MAX_TEXT:
            raise ValueError
        return text.encode(), None

    from . import cv_render

    data, details = cv_render.render(document, style, fmt)
    if (type(data) is not bytes or not 0 < len(data) <= resume._MAX_FILE
            or type(details) is not dict or details.get("format") != fmt or details.get("verified") is not True):
        raise ValueError
    pages = details["pages"]
    if fmt == "docx":
        if pages is not None or not data.startswith(b"PK\x03\x04"):
            raise ValueError
        text = resume._docx(data)
        if len(text) > resume._MAX_TEXT or text.strip().splitlines() != cv.lines(document):
            raise ValueError
    elif type(pages) is not int or not 1 <= pages <= resume._MAX_PAGES or not data.startswith(b"%PDF-"):
        raise ValueError
    return data, pages


def _check_parent(folder, original):
    from . import application_log

    if not os.path.samestat(original, application_log._parent(folder)):
        raise ValueError


def _verify(target, data, owned, location):
    from . import application_log

    folder, directory, original = location

    def snapshot(info):
        application_log._trusted(info, private=True)
        if (not os.path.samestat(owned, info) or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1 or info.st_size != len(data)):
            raise ValueError
        return info.st_mtime_ns, info.st_ctime_ns

    def destination():
        _check_parent(folder, original)
        return snapshot((folder / target.name).lstat())

    # Windows can report different change times by name and by handle.
    before = destination()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(target, flags, dir_fd=directory), "rb") as stream:
        opened = snapshot(os.fstat(stream.fileno()))
        if os.name == "nt":
            from . import windows_acl
            windows_acl.check_file(stream.fileno())
        saved = stream.read(len(data) + 1)
        if saved != data or snapshot(os.fstat(stream.fileno())) != opened:
            raise ValueError
    version = sha256(saved).hexdigest()[:10]
    if destination() != before:
        raise ValueError
    return version


def _publish(path, data):
    from . import dna, reports

    with dna._directory(path.parent) as location:
        folder, directory, original = location
        # Pin creation, publication and cleanup to the same opened parent
        # where supported. Windows uses the protected ACL at creation.
        _check_parent(folder, original)
        if os.name == "nt":
            _check_state(folder.resolve(strict=True))  # Expand short directory names.
        base = folder if directory is None else Path(".")
        target = base / path.name
        try:
            os.stat(target, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError

        temp = base / (".resume-" + secrets.token_hex(16) + ".tmp")
        owned = None

        def create(name, flags):
            if directory is None:
                return reports._private(name, flags)
            return os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=directory)

        def staged():
            info = os.stat(temp, dir_fd=directory, follow_symlinks=False)
            if not os.path.samestat(owned, info):
                raise ValueError
            return info

        try:
            with open(temp, "xb", opener=create) as stream:
                owned = os.fstat(stream.fileno())
                if not stat.S_ISREG(owned.st_mode) or owned.st_nlink != 1:
                    raise ValueError
                if directory is not None:
                    staged()
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            _check_parent(folder, original)
            info = staged()
            if info.st_nlink != 1 or info.st_size != len(data):
                raise ValueError
            # The link itself refuses any competing entry, even a dangling link.
            if directory is None:
                os.link(temp, target)
            else:
                os.link(temp, target, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        finally:
            if owned is not None:
                if directory is None:
                    _check_parent(folder, original)
                staged()
                os.unlink(temp, dir_fd=directory)
        # Only the scratch name is ours to clean up. Verify the single remaining
        # link without removing a destination that may have changed hands.
        return _verify(target, data, owned, location)


def _check_state(folder):
    if any(part.casefold() in (".jobhawk", ".jobbird") for part in folder.parts):
        raise ValueError


def export(document: dict, style: str, path: Path) -> dict:
    """Return only a format, page count, verification flag and short content hash."""
    from . import localfiles

    try:
        if not isinstance(path, Path) or not localfiles.safe_path(path) or style not in ("classic", "compact"):
            raise ValueError
        fmt = path.suffix[1:].lower()
        if fmt not in _FORMATS or ".." in path.parts:
            raise ValueError
        path = path.absolute()
        _check_state(path.parent)
        data, pages = _generate(document, style, fmt)
        version = _publish(path, data)
    except ImportError:
        raise ImportError("Resume rendering support is unavailable.") from None
    except FileExistsError:
        raise FileExistsError("Choose a new resume file.") from None
    except OSError:
        raise OSError("Cannot save the resume in this folder.") from None
    except (ValueError, TypeError, KeyError, RuntimeError):
        raise ValueError("Cannot verify this resume export. Check the format, size and output folder.") from None
    return {"format": fmt, "pages": pages, "verified": True, "version": version}
