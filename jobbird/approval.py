"""Local, interactive approval for one verified Lever application."""

from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
import secrets
import sys
from typing import Callable

from . import links


_DUPLICATE = "An attempt is already recorded for this job. Check its status before taking any action."


def _finish(message="Cancelled.", code=2):
    try:
        print(message, flush=True)
    except (OSError, ValueError):
        return 1
    return code


def _ask(prompt, *choices):
    print(prompt, flush=True)
    # Require a complete line, including Enter. Even the longest valid command fits.
    line = sys.stdin.readline(256)
    return any(line == choice + "\n" for choice in choices)


def _recorded(marker):
    try:
        marker.lstat()
    except FileNotFoundError:
        return False
    return True


def _claim(marker):
    """Only the exclusive creator may click. Never remove even an interrupted attempt."""
    folder = marker.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    if os.name == "posix":
        for directory in (folder, folder.parent):
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    return True


def run(*, slug: str, title: str, url: str, contacts: dict, attachment: dict,
        open_form: Callable, recheck: Callable, history_dir: Path) -> int:
    """Return 0 for confirmation, 1 for errors or uncertainty and 2 for a blocked action."""
    attempted = confirmed = False
    try:
        if sys.stdin.isatty() is not True or sys.stdout.isatty() is not True:
            return _finish("An interactive terminal is required.")
        try:
            job = links.identify(url)
        except ValueError:
            return _finish("Invalid posting URL.")
        if (job["provider"] != "lever" or job["slug"] != slug or job["url"] != url
                or not title.strip()):
            return _finish("Expected a verified Lever posting.")
        marker = history_dir.resolve() / (sha256(url.lower().encode("ascii")).hexdigest() + ".attempt")
        if _recorded(marker):
            return _finish(_DUPLICATE)

        contacts, attachment = contacts.copy(), attachment.copy()
        if (contacts.keys() not in ({"name", "email"}, {"name", "email", "phone"})
                or attachment.keys() != {"name", "mimeType", "buffer"}
                or not isinstance(attachment["buffer"], bytes) or not attachment["buffer"]
                or not all(isinstance(s, str) and s.strip() for s in
                           (*contacts.values(), attachment["name"], attachment["mimeType"]))):
            return _finish("Invalid contact or attachment details.")
        print(f"Local preview for {slug!a}\nRole {title!a}\nPosting {url!a}")
        for key, value in contacts.items():
            print(f"{key} {value!a}")
        print(f"Attachment {attachment['name']!a} ({len(attachment['buffer'])} bytes)")
        print("The site may receive your details and attachment during filling, before submission.")
        if not _ask(f"To open and fill the form, type FILL {slug}", f"FILL {slug}"):
            return _finish()

        with open_form(url, title) as form:
            if _recorded(marker):
                return _finish(_DUPLICATE)
            if recheck() is not True:
                return _finish("The job could not be verified as unchanged.")
            if _recorded(marker):
                return _finish(_DUPLICATE)
            form.fill(contacts, attachment)
            print("Complete remaining fields and review every answer in the browser. Do not click Submit.")
            if not _ask("Press Enter or type REVIEW when ready.", "", "REVIEW"):
                return _finish()
            snapshot = deepcopy(form.snapshot())
            if (not isinstance(snapshot, dict) or snapshot.get("missing") != []
                    or snapshot.get("fields") is None):
                return _finish("The form is incomplete or could not be verified.")

            command = f"SUBMIT {slug} {secrets.token_hex(8)}"
            print("Review all answers and the attachment in the browser now. Leave the form unchanged.")
            if not _ask(f"To submit this application once, type {command}", command):
                return _finish()
            if recheck() is not True or form.snapshot() != snapshot:
                return _finish("The job or the form could not be verified as unchanged.")
            if not _claim(marker):
                return _finish(_DUPLICATE)
            attempted = True
            confirmed = form.submit(snapshot) is True
    except (Exception, KeyboardInterrupt) as exc:
        if confirmed:
            return _finish("Submission confirmed. Browser cleanup failed.", 1)
        if not attempted and isinstance(exc, (EOFError, KeyboardInterrupt)):
            return _finish()

    if confirmed:
        return _finish("Submission confirmed.", 0)
    if attempted:
        return _finish("Submission attempted but unconfirmed. Do not retry. Check its status.", 1)
    return _finish("Application stopped before submission.", 1)
