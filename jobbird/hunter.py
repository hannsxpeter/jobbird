"""One interactive Hunter request through an already connected local Composio CLI."""

from datetime import date
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from threading import Thread
from time import monotonic
import unicodedata


DEMO = {
    "find": {"domain": "sampleworks.test", "first_name": "Mira", "last_name": "Vale"},
    "pattern": {"domain": "sampleworks.test"},
    "count": {"domain": "sampleworks.test"},
    "verify": {"email": "mira.vale@sampleworks.test"},
}
_TOOLS = {
    "find": "HUNTER_EMAIL_FINDER", "pattern": "HUNTER_DOMAIN_SEARCH",
    "count": "HUNTER_EMAIL_COUNT", "verify": "HUNTER_EMAIL_VERIFIER",
}
_FIELDS = {action: frozenset(data) for action, data in DEMO.items()}
_PROVENANCE = ("found", "inferred", "previously_found")
_STATES = ("valid", "invalid", "unknown", "accept_all", "webmail", "disposable")
_RISKS = ("block", "disposable", "webmail", "gibberish")
_CHECKS = ("regexp", "mx_records", "smtp_server", "smtp_check")
_FINDER_CAUTION = "Finder match. Confirm the person and address independently before use."
_NEXT = {
    "preview": "No request sent. Check the fields and confirm this is a professional lookup.",
    "pending": "Hunter returned 202. The lookup is incomplete. Check its status before trying again.",
    "no_match": "No match. Check the employer's published contact route. Do not guess an address.",
    "count": "This is an estimate of Hunter's coverage. It says nothing about a specific address.",
    "pattern": "This pattern is an estimate. Do not use it to generate addresses.",
    "match": _FINDER_CAUTION,
    "found": _FINDER_CAUTION,
    "previously_found": _FINDER_CAUTION,
    "inferred": "Unverified suggestion. Confirm the person and address independently before use.",
    "valid": "Hunter reports a valid mailbox. Check the recipient's identity and contact preferences.",
    "unknown": "Deliverability is uncertain. Check the employer's published contact route.",
    "accept_all": "The domain accepts all addresses. This mailbox is unconfirmed.",
    "invalid": "Do not use this address. Check the employer's published contact route.",
}
MAX_BYTES = 1024 * 1024
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PERSONAL = frozenset("gmail.com googlemail.com yahoo.com hotmail.com outlook.com live.com msn.com "
                      "icloud.com me.com aol.com proton.me protonmail.com gmx.com mail.com".split())
_PATTERN = re.compile(r"\{(?:first|last|f|l)\}(?:[._-]?\{(?:first|last|f|l)\})?")


def _require(ok):
    if not ok:
        raise ValueError("Invalid Hunter request.")


def _domain(value):
    _require(type(value) is str and 3 <= len(value) <= 253 and value.isascii())
    labels = value.lower().split(".")
    _require(len(labels) >= 2 and all(_LABEL.fullmatch(part) for part in labels)
             and re.fullmatch("[a-z]{2,63}", labels[-1])
             and labels[-1] not in ("local", "internal", "localhost", "lan", "home", "onion", "arpa", "invalid")
             and ".".join(labels[-2:]) not in _PERSONAL)
    return ".".join(labels)


def _email(value):
    _require(type(value) is str and len(value) <= 254 and value.isascii())
    local, _, domain = value.partition("@")
    _require(len(local) <= 64 and re.fullmatch(r"[A-Za-z0-9]+(?:[._+-][A-Za-z0-9]+)*", local))
    return local + "@" + _domain(domain)


def _name(value):
    _require(type(value) is str and 1 <= len(value) <= 80)
    name = unicodedata.normalize("NFC", value)
    _require(all(part.isalpha() for part in re.split("[- '’]", name)))
    return name


def _request(action, data):
    _require(type(action) is str and action in _TOOLS and type(data) is dict
             and len(data) == len(_FIELDS[action]) and all(type(key) is str for key in data)
             and data.keys() == _FIELDS[action])
    if action == "verify":
        return {"email": _email(data["email"])}
    request = {"domain": _domain(data["domain"])}
    if action == "find":
        request.update(first_name=_name(data["first_name"]), last_name=_name(data["last_name"]))
    if action == "pattern":
        request["limit"] = 1
    return request


def _report(action, status, **fields):
    return {"mode": "hunter", "action": action, "status": status, "errors": [],
            "next_step": _NEXT[status], **fields}


def preview(action, data) -> dict:
    request = _request(action, data)
    return _report(action, "preview", tool=_TOOLS[action], request=request)


def _confirm(action, account, payload):
    try:
        if sys.stdin.isatty() is not True or sys.stderr.isatty() is not True:
            raise OSError
    except (AttributeError, OSError, ValueError):
        raise ValueError("An interactive terminal is required for Hunter.") from None
    try:
        executable = shutil.which("composio")
        if (not executable or not os.path.isabs(executable)
                or os.path.basename(executable).casefold() not in ("composio", "composio.exe")):
            raise OSError
        phrase = f"HUNTER {action} {secrets.token_hex(4)}"
    except (OSError, ValueError):
        raise ValueError("Composio CLI unavailable.") from None
    try:
        print(f"Hunter {action} | Account {account}\n{payload}\n"
              "This lookup may cost credits. Hunter may automatically save or update leads.\n"
              "Invalid verifications can cancel unsent sequence messages.\n"
              "To confirm this professional lookup and disclose this one request to Hunter via Composio,\n"
              f"type {phrase}", file=sys.stderr, flush=True)
        if sys.stdin.readline(len(phrase) + 2) == phrase + "\n":
            return executable
    except (OSError, ValueError, EOFError, KeyboardInterrupt):
        pass
    raise ValueError("Hunter lookup cancelled.")


def _execute(argv, payload):
    """Use one deadline for bounded pipe I/O and exit. Never capture diagnostics."""
    deadline = monotonic() + 30
    output = bytearray()
    complete = False

    def exchange():
        nonlocal complete
        try:
            if process.stdin.write(payload) != len(payload):
                return
            process.stdin.close()
            while len(output) <= MAX_BYTES:
                chunk = process.stdout.read(min(65536, MAX_BYTES + 1 - len(output)))
                if not chunk:
                    complete = True
                    return
                output.extend(chunk)
        except (OSError, ValueError):
            return

    worker = Thread(target=exchange, daemon=True)
    process = subprocess.Popen(argv, shell=False, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, bufsize=0)
    try:
        worker.start()
        worker.join(timeout=max(0, deadline - monotonic()))
        remaining = deadline - monotonic()
        _require(not worker.is_alive() and complete and remaining > 0)
        code = process.wait(timeout=remaining)
    except BaseException:
        process.kill()
        process.wait(timeout=2)
        if worker.is_alive():
            worker.join(timeout=1)
        raise
    finally:
        process.stdin.close()
        process.stdout.close()
    _require(code == 0)
    return output.decode("utf-8")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _match(row, request):
    domain = request["domain"] if "domain" in request else request["email"].split("@")[1]
    if "domain" in row:
        _require(_domain(row["domain"]) == domain)
    if "email" in request and "email" in row:
        email = None if row["email"] is None else _email(row["email"])
        _require(email == request["email"])
    if "first_name" in request:
        for key in ("first_name", "last_name"):
            if row.get(key) is not None:
                _require(_name(row[key]).casefold() == request[key].casefold())
        full = row.get("full_name")
        if full is not None:
            expected = request["first_name"] + " " + request["last_name"]
            _require(type(full) is str and len(full) <= 161
                     and unicodedata.normalize("NFC", full).casefold() == expected.casefold())


def _unwrap(message):
    """Keep every envelope so its identity can be checked against the final result."""
    _require(type(message) is dict and ("success" in message or "successful" in message))
    pending = False
    layers = []
    row = message
    for depth in range(3):
        _require(type(row) is dict and row.get("success", True) is True and row.get("successful", True) is True
                 and row.get("error") in (None, "") and row.get("errors") in (None, []))
        layers.append(row)
        # Never let a second payload mask contradictory verification evidence.
        if "data" in row:
            _require(row.keys().isdisjoint(("verification", "accept_all", "result", *_RISKS, *_CHECKS)))
        for key in ("code", "status_code", "http_status", "http_status_code", "status"):
            if key not in row:
                continue
            status = row[key]
            if key == "status" and (status in ("success", "ok") or ("data" not in row and status in _STATES)):
                continue
            _require(type(status) in (int, str) and status in (200, "200", 202, "202"))
            pending |= status in (202, "202")
        if "data" not in row:
            _require(depth > 0 or pending)
            return (None if pending else row), layers
        row = row["data"]
        if row is None and pending:
            return None, layers
    raise ValueError


def _status(row, finding):
    verification = row.get("verification")
    _require(verification is None or type(verification) is dict)
    invalid = catch_all = uncertain = False
    for item in (row, verification or {}):
        status, result = item.get("status"), item.get("result")
        _require(status is None or status in _STATES)
        _require(result in (None, "deliverable", "undeliverable", "risky", "unknown"))
        for key in ("accept_all", *_RISKS, *_CHECKS):
            _require(item.get(key) is None or type(item[key]) is bool)
            uncertain |= key in item and item[key] is None
        invalid |= status == "invalid" or result == "undeliverable"
        catch_all |= status == "accept_all" or item.get("accept_all") is True
        uncertain |= (status in ("unknown", "webmail", "disposable") or result in ("risky", "unknown")
                      or any(item.get(key) for key in _RISKS) or any(item.get(key) is False for key in _CHECKS))
    if invalid:
        return "invalid"
    if catch_all:
        return "accept_all"
    if uncertain:
        return "unknown"
    if finding:
        return "match"
    return "valid" if row.get("status") == "valid" else "unknown"


def _normalize(action, request, message):
    row, layers = _unwrap(message)
    identity = request
    if row is not None and action in ("find", "verify"):
        # An echoed parameter or nested verification cannot supply the result's mailbox.
        _require("email" in row)
        if action == "find":
            email = None if row["email"] is None else _email(row["email"])
            _require(email is None or email.split("@")[1] == request["domain"])
            identity = dict(request, email=email)
        if row.get("verification") is not None:
            _require(type(row["verification"]) is dict)
            layers.append(row["verification"])
    for layer in layers:
        _match(layer, identity)
        meta = layer.get("meta", {})
        _require(type(meta) is dict and type(meta.get("params", {})) is dict)
        _match(meta.get("params", {}), identity)
    if row is None:
        return _report(action, "pending")
    if action == "count":
        count = row.get("total")
        _require(type(count) is int and 0 <= count <= 2**31 - 1)
        return _report(action, "count", domain=request["domain"], count=count)
    if action == "pattern":
        _require("pattern" in row)
        pattern = row["pattern"]
        if pattern is None:
            return _report(action, "no_match", domain=request["domain"])
        _require(type(pattern) is str and _PATTERN.fullmatch(pattern))
        return _report(action, "pattern", domain=request["domain"], pattern=pattern)
    if action == "find" and identity["email"] is None:
        return _report(action, "no_match", domain=request["domain"])
    if action == "verify":
        _require("status" in row or "result" in row)
    fields = {"email": identity["email"]}
    if row.get("score") is not None:
        _require(type(row["score"]) is int and 0 <= row["score"] <= 100)
        fields["score"] = row["score"]
    if row.get("sources") is not None:
        _require(type(row["sources"]) is list)
        fields["source_count"] = len(row["sources"])
        for source in row["sources"]:
            _require(type(source) is dict)
            seen = source.get("last_seen_on")
            if seen is not None:
                _require(type(seen) is str and len(seen) == 10 and date.fromisoformat(seen).isoformat() == seen)
                fields["last_seen_on"] = max(seen, fields.get("last_seen_on", ""))
    status = _status(row, action == "find")
    if action == "find":
        provenance = row.get("provenance")
        fields["provenance"] = provenance if provenance in _PROVENANCE else "unknown"
        if status == "match" and fields["provenance"] != "unknown":
            status = fields["provenance"]
        verification = (row.get("verification") or {}).get("status") or row.get("status")
        if verification in _STATES:
            fields["verification_status"] = verification
    return _report(action, status, **fields)


def lookup(action, data, *, account) -> dict:
    """For the local CLI only. Approve the exact serialized request once."""
    request = _request(action, data)
    if (type(account) is not str or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", account)
            or account.lower() == "instant_account"):
        raise ValueError("Use a named Composio account alias.")
    payload = json.dumps(request)
    executable = _confirm(action, account, payload)
    argv = [executable, "execute", _TOOLS[action], "--account", account, "-d", "-"]
    try:
        message = json.loads(_execute(argv, payload.encode()), object_pairs_hook=_unique)
        return _normalize(action, request, message)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, KeyboardInterrupt):
        raise ValueError("Hunter lookup failed. Check its status before trying again.") from None


def example(action) -> dict:
    _require(type(action) is str and action in _TOOLS)
    request = _request(action, DEMO[action])
    fixture = {
        "find": {**DEMO["verify"], "provenance": "inferred", "score": 88, "sources": []},
        "verify": {**DEMO["verify"], "status": "valid", "score": 99, "accept_all": False},
        "count": {"total": 12}, "pattern": {"pattern": "{first}.{last}"},
    }
    return {**_normalize(action, request, {"success": True, "data": fixture[action]}), "sample": True}


def render(report) -> str:
    action, status = report["action"], report["status"]
    _require(type(action) is str and action in _TOOLS and type(status) is str and status in _NEXT)
    lines = [f"Jobbird Hunter | {action} | {status}"]
    if report.get("sample"):
        lines.append("Fictional example. No request sent.")
    for field in ("tool", "request", "domain", "count", "pattern", "email", "provenance",
                  "verification_status", "score", "source_count", "last_seen_on"):
        if field in report:
            lines.append(f"{field.replace('_', ' ').capitalize()} | {json.dumps(report[field])}")
    return "\n".join([*lines, _NEXT[status]])
