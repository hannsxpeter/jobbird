"""One authorized delivery through a named local Composio connection.

The caller owns approval and deduplication. False includes an unknown outcome.
Never automatically repeat a request after a failure.
"""

from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic


_MAIL = {"gmail": "GMAIL_SEND_EMAIL", "outlook": "OUTLOOK_SEND_EMAIL"}
_APPEND = "GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND"
_MAX_REQUEST = 1024 * 1024
_MAX_RESPONSE = 65536
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_FLAGS = frozenset(("successful", "success", "error", "errors"))


def _account(account):
    if (type(account) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", account)
            or account.lower() == "instant_account"):
        raise ValueError("Specify one named connected Composio account.")


def validate_email(account: str, service: str, to: str) -> None:
    """Check a single bare address locally, without resolving any contacts."""
    _account(account)
    if type(service) is not str or service not in _MAIL:
        raise ValueError("Choose gmail or outlook.")
    if type(to) is str and len(to) <= 254 and to.isascii():
        local, _, host = to.partition("@")
        labels = host.split(".")
        if (len(local) <= 64 and re.fullmatch(r"[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*", local)
                and len(labels) >= 2 and re.fullmatch(r"[A-Za-z]{2,63}", labels[-1])
                and all(_LABEL.fullmatch(label) for label in labels)):
            return
    raise ValueError("Supply one full email address without a display name.")


def validate_sheet(account: str, spreadsheet_id: str, tab: str) -> None:
    """Require an explicit spreadsheet ID and a literal, existing tab name."""
    _account(account)
    if type(spreadsheet_id) is not str or not re.fullmatch(r"[a-zA-Z0-9_-]{30,128}", spreadsheet_id):
        raise ValueError("Supply a spreadsheet ID of 30 to 128 characters.")
    if (type(tab) is not str or not 1 <= len(tab) <= 100 or tab != tab.strip(" '")
            or not all(c.isalnum() or c in " ._-'()" for c in tab)):
        raise ValueError("Supply a single tab name up to 100 characters, without a cell range.")


def _environment(blocked):
    # The CLI normally writes tool arguments to session-history.jsonl. A regular
    # file cannot host a session subdirectory, even while a request is in flight.
    keep = ("HOME", "USERPROFILE", "SYSTEMROOT", "LOCALAPPDATA", "APPDATA", "PATH",
            "TMPDIR", "TMP", "TEMP", "LANG", "COMPOSIO_ORG_ID", "COMPOSIO_PROJECT_ID")
    return {**{k: os.environ[k] for k in keep if k in os.environ},
            "COMPOSIO_SESSION_DIR": str(blocked), "COMPOSIO_RUN_OUTPUT_DIR": str(blocked),
            "COMPOSIO_CLI_TELEMETRY_DISABLED": "1"}


def _finish(process, worker, failure):
    """Attempt every cleanup step. An interrupt must always stop the caller."""
    def join_worker():
        if worker.is_alive():
            worker.join(timeout=1)

    steps = []
    if failure is not None:
        steps.extend((process.kill, lambda: process.wait(timeout=2), join_worker))
    steps.extend((process.stdin.close, process.stdout.close))
    for step in steps:
        try:
            step()
        except BaseException as exc:
            if failure is None or (isinstance(exc, KeyboardInterrupt) and not isinstance(failure, KeyboardInterrupt)):
                failure = exc
    if failure is not None:
        raise failure


def _exchange(argv, payload, env):
    """Bound both pipes and exit by one deadline, including on Windows."""
    output = bytearray()
    complete = False

    def transfer():
        nonlocal complete
        try:
            remaining = memoryview(payload)
            while remaining:
                written = process.stdin.write(remaining)
                if not written:
                    return
                remaining = remaining[written:]
            process.stdin.close()
            while len(output) <= _MAX_RESPONSE:
                part = process.stdout.read(_MAX_RESPONSE + 1 - len(output))
                if not part:
                    complete = True
                    return
                output.extend(part)
        except (OSError, ValueError):
            return

    deadline = monotonic() + 30
    worker = Thread(target=transfer, daemon=True)
    failure = None
    process = subprocess.Popen(argv, shell=False, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, bufsize=0)
    try:
        worker.start()
        worker.join(timeout=max(0, deadline - monotonic()))
        remaining = deadline - monotonic()
        if worker.is_alive() or not complete or remaining <= 0:
            raise ValueError
        if process.wait(timeout=remaining) != 0:
            return None
    except BaseException as exc:
        failure = exc
    finally:
        _finish(process, worker, failure)
    return output.decode("utf-8")


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _invalid_number(_):
    raise ValueError


def _positive(obj):
    return (obj.get("successful", True) is True and obj.get("success", True) is True
            and obj.get("error") in (None, "") and obj.get("errors") in (None, []))


@contextmanager
def _preserve_interrupt(manager):
    """Let the guard or directory see the interruption even if its exit later fails."""
    interrupted = None
    try:
        with manager as resource:
            try:
                yield resource
            except KeyboardInterrupt as exc:
                interrupted = exc
                raise
    finally:
        if interrupted is not None:
            raise interrupted from None


def _request(account, tool, fields, *, guard=None, cv=None):
    payload = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > _MAX_REQUEST or "attachment" in fields:
        return None
    exe = shutil.which("composio")
    if (not exe or not os.path.isabs(exe)
            or os.path.basename(exe).casefold() not in ("composio", "composio.exe")):
        return None
    argv = [exe, "execute", tool, "--account", account, "-d", "-"]
    with _preserve_interrupt(TemporaryDirectory()) as folder:
        blocked = Path(folder) / "no-history"
        blocked.touch(mode=0o600, exist_ok=False)
        env = _environment(blocked)
        # Resolve and prepare first, then hold the caller's revocation lock through dispatch.
        output = None
        with _preserve_interrupt(nullcontext(True) if guard is None else guard()) as authorized:
            if authorized is not True:
                return None
            if cv is None:
                output = _exchange(argv, payload, env)
            else:
                if guard is None or tool not in _MAIL.values():
                    return None
                suffix, data, recheck = cv
                if suffix not in (".docx", ".pdf"):
                    return None
                path = blocked.with_name("CV" + suffix)
                # Only the guarded copy of the reviewed bytes goes to the CLI.
                # Close it before the child opens it, including on Windows.
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                    if out.write(data) != len(data):
                        raise OSError
                request = dict(fields, attachment=str(path))
                payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                if len(payload) <= _MAX_REQUEST and recheck() is True:
                    output = _exchange(argv, payload, env)
    if not output:
        return None
    result = json.loads(output, object_pairs_hook=_unique, parse_constant=_invalid_number)
    # Reject dry runs, redirected output, pending writes and contradictory flags.
    if (type(result) is not dict or not _positive(result)
            or result.get("successful", result.get("success")) is not True
            or result.keys() - _FLAGS - {"data", "logId", "slug", "account"}
            or type(result.get("logId", "")) is not str
            or result.get("slug", tool) != tool or result.get("account", account) != account):
        return None
    data = result.get("data")
    if type(data) is not dict or not _positive(data):
        return None
    # A tool can wrap the provider payload. Never ignore competing evidence
    # beside it or accept an arbitrary chain of envelopes.
    for key in ("response_data", "data"):
        if key in data:
            inner = data[key]
            if data.keys() - _FLAGS - {key} or type(inner) is not dict or not _positive(inner):
                return None
            return inner
    return data


def _identifier(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value) is not None


def _mail_receipt(service, to, data):
    if not data:
        return False
    common = _FLAGS | {"to", "recipient_email"}
    if data.get("to", to) != to or data.get("recipient_email", to) != to:
        return False
    if service == "gmail":
        if "labelIds" in data:
            labels = data["labelIds"]
            if (type(labels) is not list or not all(map(_identifier, labels))
                    or "SENT" not in labels or "DRAFT" in labels or "TRASH" in labels):
                return False
        return (not data.keys() - common - {"id", "threadId", "labelIds"} and _identifier(data.get("id"))
                and ("threadId" not in data or _identifier(data["threadId"])))
    message = data.get("message", "")
    return (not data.keys() - common - {"message", "status", "sent"}
            and data.get("sent", True) is True and data.get("status", "sent") in ("sent", "success")
            and type(message) is str and message.lower() in ("email sent successfully", "email sent successfully."))


_FAILURES = (OSError, RuntimeError, ValueError, subprocess.SubprocessError)


def email(account: str, service: str, to: str, subject: str, body: str, *, guard=None) -> bool:
    """Send one approved plain-text message. Never add signatures or attachments."""
    return _mail(account, service, to, subject, body, guard=guard)


def email_application(account, service, to, subject, body, attachment, *, guard, recheck=None):
    """Require a pinned buffer, a dispatch lock and a final check under that lock."""
    from . import apply, resume

    if (not callable(guard) or not callable(recheck) or type(attachment) is not dict
            or attachment.keys() != {"name", "mimeType", "buffer"}):
        return False
    name, data = attachment["name"], attachment["buffer"]
    if (type(name) is not str or not name.isprintable() or re.search(r'[/\\"<>:|?*]', name)
            or type(data) is not bytes or not 0 < len(data) <= resume._MAX_FILE):
        return False
    suffix = Path(name).suffix.lower()
    if suffix not in apply._TYPES or apply._TYPES[suffix] != attachment["mimeType"]:
        return False
    return _mail(account, service, to, subject, body, guard=guard, cv=(suffix, data, recheck))


def _mail(account, service, to, subject, body, *, guard, cv=None):
    try:
        validate_email(account, service, to)
        if (type(subject) is not str or not 1 <= len(subject) <= 255 or not subject.strip()
                or not subject.isprintable() or type(body) is not str or not 1 <= len(body) <= 65536
                or not body.strip() or any(not c.isprintable() and c not in "\n\r\t" for c in body)):
            return False
        fields = dict(subject=subject, body=body, is_html=False, user_id="me")
        if service == "gmail":
            fields.update(recipient_email=to, include_signature=False)
        else:
            fields.update(to=to, save_to_sent_items=True)
        options = {} if guard is None else {"guard": guard}
        if cv is not None:
            options["cv"] = cv
        return _mail_receipt(service, to, _request(account, _MAIL[service], fields, **options))
    except _FAILURES:
        return False


def _append(account, spreadsheet_id, tab, values, *, guard=None):
    """Confirm the precise destination and dimensions, even if Sheets relocated the table."""
    quoted = "'" + tab.replace("'", "''") + "'"
    width = len(values[0])
    last = chr(64 + width)
    fields = dict(spreadsheetId=spreadsheet_id, range=f"{quoted}!A:{last}", values=values,
                  valueInputOption="RAW", majorDimension="ROWS", insertDataOption="INSERT_ROWS",
                  includeValuesInResponse=False)
    try:
        options = {} if guard is None else {"guard": guard}
        data = _request(account, _APPEND, fields, **options)
    except _FAILURES:
        return False
    if (not data or data.get("spreadsheetId") != spreadsheet_id
            or data.keys() - _FLAGS - {"spreadsheetId", "tableRange", "updates"}):
        return False
    table = data.get("tableRange", "")
    if type(table) is not str or (table and table.partition("!")[0] not in (tab, quoted)):
        return False
    update = data.get("updates")
    expected = {"updatedRows": len(values), "updatedColumns": width, "updatedCells": width * len(values)}
    if (type(update) is not dict or update.get("spreadsheetId", spreadsheet_id) != spreadsheet_id
            or update.keys() - expected.keys() - {"spreadsheetId", "updatedRange"}
            or any(type(update.get(k)) is not int or update[k] != v for k, v in expected.items())):
        return False
    target = update.get("updatedRange")
    if type(target) is not str:
        return False
    name, _, area = target.partition("!")
    cells = re.fullmatch(rf"A([1-9][0-9]{{0,7}}):{last}([1-9][0-9]{{0,7}})", area)
    return name in (tab, quoted) and cells is not None and int(cells[2]) - int(cells[1]) + 1 == len(values)
