"""Local authorization for reviewed applications and single-use automatic runs."""

from copy import deepcopy
from functools import partial
from hashlib import sha256
import os
from pathlib import Path
import secrets
import sys
from time import monotonic, time
from typing import Callable

from . import boards, ledger, links, platforms


_DUPLICATE = "An attempt is already recorded for this job. Check its status before taking any action."
_PUBLIC_ERRORS = (boards.BoardError, OSError, ValueError)


class _BrowserFailure(ValueError):
    """Browser infrastructure failed. Keep the manual form error contract."""


def _prefill_error(error, message, *, blocked_status=False):
    """Only explicit form checks and page timeouts identify a vacancy refusal."""
    # The optional browser driver imports its sync API before opening a page.
    api = sys.modules.get("playwright.sync_api")
    # Aborting a document response in the gate makes goto raise a generic driver error.
    if (type(error) in (ValueError, TimeoutError, getattr(api, "TimeoutError", None))
            or (blocked_status is True and type(error) is getattr(api, "Error", None))):
        return ValueError(message)
    return _BrowserFailure(message)


def _terminal_finish(message="Cancelled.", code=2):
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


def _details(contacts, attachment):
    for key, value in contacts.items():
        print(f"{key} {value!a}")
    print(f"Attachment {attachment['name']!a} ({len(attachment['buffer'])} bytes)")


class _Run:
    """One in-memory grant, bound to the displayed jobs, contacts, file and limits."""

    def __init__(self, jobs, contacts, attachment, days, company, *, guest=False):
        self.guest = guest
        self.remaining = set(jobs)
        self.details = (contacts.copy(), attachment.copy(), days, company)
        self.started, self.wall = monotonic(), time()

    def check(self):
        if not (0 <= monotonic() - self.started < 900 and 0 <= time() - self.wall < 900):
            raise ledger.Blocked("Automatic run expired. Start a new run to continue.")
        return True

    def take(self, job, *details):
        self.check()
        if job not in self.remaining or details != self.details:
            raise ledger.Blocked("This application is outside the authorized run.")
        self.remaining.remove(job)


def authorize(jobs, contacts, attachment, days, company, *, guest=False):
    """Authorize a fixed set once. Never persist or infer permission."""
    if not 1 <= len(jobs) <= 10 or not sys.stdin.isatty() or not sys.stdout.isatty():
        return None
    print("One automatic run. Only these jobs, no further approval before submission.")
    allowed = []
    for info, job in jobs:
        print(f"{info['provider']} | {job.title!a} | {job.location!a} | {info['url']!a}")
        allowed.append((info["url"], job.title))
    _details(contacts, attachment)
    print(f"Cooldown per company is {days} days. This run expires in 15 minutes.")
    print("Filling can share these details immediately. Check every employer and file.")
    print("Use Ctrl+C to stop future attempts. Sent data cannot be recalled.")
    command = f"AUTO {len(jobs)} {secrets.token_hex(8)}"
    if _ask(f"To authorize just this run, type {command}", command):
        return _Run(allowed, contacts, attachment, days, company, guest=guest)
    return None


def _propagate_interrupt(error):
    """Cleanup can mask Ctrl+C even when it raises from None."""
    pending = [error]
    seen = set()
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        if isinstance(current, KeyboardInterrupt):
            raise current from None
        seen.add(id(current))
        pending.extend((current.__cause__, current.__context__))


class _RecurringPost:
    """Ordinary preflight checks and a separate, serialized browser release."""

    def __init__(self, current, dispatch):
        self.current = current
        self.dispatch = dispatch

    def __call__(self):
        return self.current()


class _Recurring(_Run):
    """One job from the armed local runner. Revocation is final for this grant."""

    def __init__(self, info, job, contacts, attachment, days, allowed, *, guest=False, dispatch=None,
                 letter=None, on_letter=None, letter_required=False):
        super().__init__([(info["url"], job.title)], contacts, attachment, days, None, guest=guest)
        self.info, self.job = info, job
        self._allowed = allowed
        self.dispatch = dispatch
        self.letter = letter
        self.on_letter = on_letter
        self.letter_required = letter_required
        self.attempted = False
        # Lever fills before the journal claim. Guest forms claim before filling.
        self.action_started = False
        self.preflight_hold = False

    def check(self):
        super().check()
        allowed, self._allowed = self._allowed, None
        if not callable(allowed) or allowed() is not True:
            raise ledger.Blocked("The recurring authorization is no longer active.")
        self._allowed = allowed
        return True

    def recheck(self):
        from . import apply

        if self.check() is not True:
            return False
        try:
            unchanged = apply._verified(self.info, allow_letter=self.letter is not None) == self.job
        except _PUBLIC_ERRORS as exc:
            _propagate_interrupt(exc)
            unchanged = False
        self.preflight_hold = not self.action_started and unchanged is False
        return unchanged

    def submit(self):
        contacts, attachment, days, _ = self.details
        return _execute(slug=platforms.board(self.info), title=self.job.title, url=self.info["url"],
                        contacts=contacts, attachment=attachment, days=days, scope=self)


def run(*, slug: str, title: str, url: str, contacts: dict, attachment: dict,
        open_form: Callable, recheck: Callable, history_dir: Path, days=7, company=None,
        grant=None, employer_api=False) -> int:
    """Return 0 for confirmation, 1 for errors or uncertainty and 2 for a blocked action."""
    return _execute(slug=slug, title=title, url=url, contacts=contacts, attachment=attachment,
                    open_form=open_form, recheck=recheck, history_dir=history_dir, days=days,
                    company=company, grant=grant, employer_api=employer_api)


def _execute(*, slug, title, url, contacts, attachment, days, open_form=None, recheck=None,
             history_dir=None, company=None, grant=None, employer_api=False, scope=None):
    attempted = confirmed = opening = False

    def _finish(message="Cancelled.", code=2):
        if attempted and not confirmed and code == 2:
            message += " Filling may have shared data. Attempt unconfirmed. Do not retry."
            code = 1
        return code if scope is not None else _terminal_finish(message, code)

    try:
        if scope is not None:
            from . import apply

            if (type(scope) is not _Recurring or grant is not None or employer_api or company is not None
                    or any(value is not None for value in (open_form, recheck, history_dir))):
                return _finish("Expected the local application workflow.")
            grant, history_dir, recheck = scope, apply._folder(), scope.recheck
            if scope.guest:
                open_form = partial(apply._guest_form, headless=True, job=scope.job)
                if scope.letter is not None:
                    open_form = partial(open_form, letter_scope=scope)
            else:
                from .lever import open_form as browser
                open_form = partial(browser, headless=True)
        elif sys.stdin.isatty() is not True or sys.stdout.isatty() is not True:
            return _finish("An interactive terminal is required.")
        try:
            job = links.identify(url)
        except ValueError as exc:
            if scope is not None:
                _propagate_interrupt(exc)
            return _finish("Invalid posting URL.")
        provider = job["provider"]
        board = platforms.board(job)
        guest = not employer_api and provider != "lever"
        if (not board or board != slug or job["url"] != url or not title.strip()
                or job["kind"] != "job"
                or (grant is not None and provider != "lever" and grant.guest != guest)
                or (provider not in ("greenhouse", "ashby", "workable") if employer_api
                    else provider not in platforms.BROWSER)):
            return _finish("Expected an exact verified posting.")
        history_dir = history_dir.absolute()
        marker = history_dir / (sha256(url.lower().encode("ascii")).hexdigest() + ".attempt")
        ledger.check(history_dir, url, company=company)
        contacts, attachment = contacts.copy(), attachment.copy()
        required = {"name", "email"}
        if provider == "greenhouse" or guest:
            required.update(("first_name", "last_name"))
        optional = {"phone"}
        if grant is not None and not employer_api:
            if provider == "lever" and grant.guest:
                optional.update(("first_name", "last_name"))
            optional.add("location")
        if (not required <= contacts.keys() <= required | optional
                or (guest and contacts["name"] != contacts["first_name"] + " " + contacts["last_name"])
                or attachment.keys() != {"name", "mimeType", "buffer"}
                or not isinstance(attachment["buffer"], bytes) or not attachment["buffer"]
                or not all(isinstance(s, str) and s.strip() for s in
                           (*contacts.values(), attachment["name"], attachment["mimeType"]))):
            return _finish("Invalid contact or attachment details.")
        if grant is None:
            print(f"Local preview for {slug!a}\nRole {title!a}\nPosting {url!a}")
            _details(contacts, attachment)
            print(f"Company cooldown after an attempt is {days} days.")
            if employer_api:
                print("Check the contact details and file above. Employer API mode uses these fields only.")
            else:
                print("The site may receive your details and attachment during filling, before submission.")
            if not _ask(f"To open and fill the form, type FILL {slug}", f"FILL {slug}"):
                return _finish()
        else:
            grant.take((url, title), contacts, attachment, days, company)
            if provider == "lever":
                contacts.pop("first_name", None)
                contacts.pop("last_name", None)

        opening = True
        with open_form(url, title) as form:
            opening = False
            ledger.check(history_dir, url, company=company)
            if recheck() is not True:
                return _finish("The job could not be verified as unchanged.")
            if grant is not None:
                grant.check()
            identifier = claim = None

            def reserve():
                nonlocal identifier, claim, attempted
                if identifier is not None:
                    return False
                if grant is not None:
                    grant.check()
                if scope is not None:
                    scope.action_started = True
                identifier, claim = ledger.reserve(history_dir, url, mode="auto" if grant is not None else "review",
                                                    days=days, company=company, with_row=True)
                # Older Lever clients use a marker instead of the SQLite log.
                if provider == "lever" and not _claim(marker):
                    raise ledger.Blocked(_DUPLICATE)
                if grant is not None:
                    grant.check()
                if scope is not None:
                    scope.attempted = True
                attempted = True
                return True

            def reserved():
                return ledger.reserved(history_dir, url, company, claim)

            def current():
                if grant is not None:
                    return grant.check() and reserved()
                return sys.stdin.isatty() is True and sys.stdout.isatty() is True and reserved()

            if guest:
                reserve()
                if not reserved():
                    return _finish()
            else:
                ledger.check(history_dir, url, company=company)
            if scope is not None:
                scope.action_started = True
            if grant is not None and not employer_api:
                accepted = form.fill_auto(contacts, attachment)
                if scope is not None and scope.letter_required and accepted is not True:
                    return _finish("The required letter upload was not verified.")
                if scope is not None and scope.letter is not None and accepted is True:
                    scope.on_letter()
            else:
                form.fill(contacts, attachment)
            if grant is None and not employer_api:
                print("Complete remaining fields and review every answer in the browser. Do not click Submit.")
                if not _ask("Press Enter or type REVIEW when ready.", "", "REVIEW"):
                    return _finish()
            snapshot = deepcopy(form.snapshot())
            if (not isinstance(snapshot, dict) or snapshot.get("missing") != []
                    or snapshot.get("fields") is None):
                return _finish("The form is incomplete or could not be verified.")

            if grant is None:
                command = f"SUBMIT {slug} {secrets.token_hex(8)}"
                if employer_api:
                    print("Review the local preview above before sending it to the employer API.")
                else:
                    print("Review all answers and the attachment in the browser now. Leave the form unchanged.")
                if not _ask(f"To submit this application once, type {command}", command):
                    return _finish()
            if recheck() is not True or form.snapshot() != snapshot:
                return _finish("The job or the form could not be verified as unchanged.")
            if employer_api:
                # Only claim after the adapter finishes its final metadata read.
                receipt = form.submit(snapshot, before_send=reserve)
                if not attempted:
                    return _finish("Stopped before API dispatch. Check the form, authorization and history.")
            else:
                if guest:
                    if not current():
                        return _finish()
                elif not reserve() or not reserved():
                    return _finish(_DUPLICATE)
                authorize = current
                if scope is not None and (guest or scope.dispatch is not None):
                    def locked_check():
                        # Plan validity is checked by the dispatch transaction.
                        # Recheck the separate journal and grant lifetime here.
                        return reserved() and _Run.check(scope)

                    authorize = _RecurringPost(current, partial(scope.dispatch, locked_check))
                receipt = form.submit(snapshot, still_authorized=authorize)
            confirmed = receipt is True
            if confirmed:
                ledger.confirm(history_dir, identifier)
    except ledger.Blocked as exc:
        if scope is not None:
            _propagate_interrupt(exc)
            scope.preflight_hold = False
        if confirmed:
            return _finish("Submission confirmed. Could not update local history.", 1)
        if not attempted:
            return _finish(str(exc))
    except (Exception, KeyboardInterrupt) as exc:
        if scope is not None:
            _propagate_interrupt(exc)
            # Infrastructure failures use a separate ValueError subclass.
            scope.preflight_hold = opening and type(exc) in (ValueError, boards.BoardError, TimeoutError)
        if confirmed:
            return _finish("Submission confirmed. Browser cleanup failed.", 1)
        if not attempted and isinstance(exc, (EOFError, KeyboardInterrupt)):
            return _finish("Cancelled.", 1 if grant is not None else 2)
        if not attempted and isinstance(exc, ValueError):
            return _finish("Incompatible form or unanswered questions. Complete it manually.")

    if confirmed:
        return _finish("Submission confirmed.", 0)
    if attempted:
        return _finish("Submission attempted but unconfirmed. Do not retry. Check its status.", 1)
    return _finish("Application stopped before submission.", 1)
