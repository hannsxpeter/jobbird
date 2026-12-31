"""Optional Agent Reach public index searches. Never open a result URL."""

import json
import os
import shutil
import subprocess
from threading import Thread
from time import monotonic

from . import boards, resume, webindex


MAX_BYTES = 5 * 1024 * 1024
MAX_RESULTS = 10
_INVALID = "Invalid response"


class Stopped(boards.BoardError):
    """Do not start another Agent Reach search in this run."""


def _record(item):
    if not isinstance(item, dict) or "url" not in item:
        raise Stopped(_INVALID)
    fields = [item.get(key) for key in ("url", "title", "text", "published_at")]
    if any(value is not None and not isinstance(value, str) for value in fields):
        raise Stopped(_INVALID)
    url, title, text, published = (value or "" for value in fields)
    if len(url) > 2048 or len(title) > 500 or len(published) > 64:
        raise Stopped(_INVALID)
    # signals checks the complete original title before displaying an employer.
    return {"url": url, "title": title, "snippet": boards._text(text[:4096]), "published": published}


def _records(message, returncode, channel, action, backend):
    if (not isinstance(message, dict) or type(message.get("schema_version")) is not int
            or message["schema_version"] != 1 or message.get("channel") != channel
            or message.get("action") != action or not isinstance(message.get("meta"), dict)
            or not isinstance(message.get("items"), list) or len(message["items"]) > MAX_RESULTS
            or "error" not in message or "backend" not in message):
        raise Stopped(_INVALID)
    error = message["error"]
    if message.get("ok") is False:
        if (message["backend"] is not None or message["items"] or not isinstance(error, dict)
                or not all(isinstance(error.get(key), str) for key in ("code", "message", "hint"))):
            raise Stopped(_INVALID)
        # Only branch on the documented code. Messages and hints are untrusted.
        code = error["code"]
        if code == "RATE_LIMITED":
            raise webindex.RateLimited("Search rate limited")
        if code in ("UPSTREAM_BROKEN", "NOT_FOUND", "TIMEOUT"):
            raise boards.BoardError("Search timed out" if code == "TIMEOUT" else "Search failed")
        raise Stopped("Public search unavailable")
    if returncode or message.get("ok") is not True or message["backend"] != backend or error is not None:
        raise Stopped(_INVALID)
    return [_record(item) for item in message["items"]]


def _capture(argv):
    """Bound stdout while the child runs, sharing one deadline with its exit."""
    deadline = monotonic() + 30
    data = bytearray()
    eof = False

    def read():
        nonlocal eof
        try:
            while len(data) <= MAX_BYTES:
                chunk = process.stdout.read(min(65536, MAX_BYTES + 1 - len(data)))
                if not chunk:
                    eof = True
                    return
                data.extend(chunk)
        except (OSError, ValueError):
            # A partial response is never usable, even if it parses as JSON.
            return

    reader = Thread(target=read, daemon=True)
    # Raw reads avoid prefetch beyond the limit and a buffered lock on close.
    process = subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    try:
        try:
            reader.start()
        except RuntimeError:
            raise Stopped("Tool unavailable") from None
        reader.join(timeout=max(0, deadline - monotonic()))
        remaining = deadline - monotonic()
        if reader.is_alive() or remaining <= 0:
            raise TimeoutError
        if len(data) > MAX_BYTES:
            raise Stopped(_INVALID)
        if not eof:
            raise Stopped("Tool unavailable")
        return data, process.wait(timeout=remaining)
    except BaseException:
        process.kill()
        process.wait()
        if reader.is_alive():
            reader.join(timeout=1)
        raise
    finally:
        process.stdout.close()


def lookup(title: str, kind: str) -> list[dict]:
    """Run one fixed public search for a canonical title, with no fallback."""
    if (type(title) is not str or title not in resume.ROLE_TITLES
            or type(kind) is not str or kind not in ("job", "post", "web")):
        raise Stopped("Invalid search")
    if kind == "job":
        channel, action, query, backend = "linkedin", "jobs", title, "public-web"
    elif kind == "post":
        channel, action, query, backend = "web", "search", f'site:linkedin.com/posts "{title}" "hiring"', "exa"
    else:
        channel, action, query, backend = "web", "search", f'"{title}" job opening', "exa"
    try:
        executable = shutil.which("agent-reach")
        if not executable or os.path.basename(executable).casefold() not in ("agent-reach", "agent-reach.exe"):
            raise Stopped("Tool unavailable")
        argv = [executable, channel, action, query, "--backend", backend, "--limit", str(MAX_RESULTS)]
        data, returncode = _capture(argv)
        return _records(json.loads(data.decode("utf-8")), returncode, channel, action, backend)
    except (subprocess.TimeoutExpired, TimeoutError):
        raise Stopped("Search timed out") from None
    except (OSError, subprocess.SubprocessError):
        raise Stopped("Tool unavailable") from None
    except (ValueError, RecursionError):
        raise Stopped(_INVALID) from None
