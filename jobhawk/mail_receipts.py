"""Local receipt queries and cross-checks. Only the host can verify a message.

Search with the query string alone. Check the individual inbound message, its
sender, local date and explicit confirmation. Exclude junk, spam, drafts and
sent mail even when a connector returns them.
"""

from datetime import date, datetime, timedelta
from hashlib import sha256
import re
import unicodedata

from . import pipeline, signals


_TOOLS = {"gmail": "search_emails", "outlook": "search_messages"}
_WORDS = ('"application received"', '"received your application"', '"application confirmation"',
          '"application was received"', '"application has been received"', '"application submitted"',
          '"thank you for applying"', '"thanks for applying"', '"thank you for your application"')
_PRIVATE = re.compile(r"\.\.|\w\.\w{2,}|\.(?!net\b)\w{2,}|[a-f0-9]{16}|[\w+-]{32}", re.I)
_RECEIPT = re.compile(r"\b(?:" + "|".join(re.escape(word.strip('"')) for word in _WORDS) + r")\b", re.I)
_ROW = {"line", "company", "role", "day", "aliases", "status", "used"}
_ASSERTION = {"id", "company", "role", "day", "kind"}
_LIMIT = 500
_LINES = 12000  # application_log.parse


def _fields(item, fields):
    if (type(item) is not dict or len(item) != len(fields)
            or not all(type(k) is str for k in item) or item.keys() != fields):
        raise ValueError
    if not date(1970, 1, 1) <= pipeline._day(item["day"]) < date.max:
        raise ValueError


def _safe(label):
    """Short display labels only. Never shorten or redact a value into a match."""
    if type(label) is not str or not 1 <= len(label) <= 256:
        raise ValueError
    text = unicodedata.normalize("NFC", label)
    return (any(c.isalpha() for c in text) and sum(c.isdigit() for c in text) < 7
            and re.fullmatch(r"[\w .,&'’()+#\u2010-\u2014-]+", text.replace(" / ", " "))
            and not _PRIVATE.search(text) and not signals._UNSAFE_DETAIL.search(text)
            and not _RECEIPT.search(text))


def _check(rows, provider):
    if (type(provider) is not str or len(provider) > 7 or provider not in _TOOLS
            or type(rows) is not list or len(rows) > _LINES):
        raise ValueError


def _rows(rows):
    seen = set()
    for row in rows:
        _fields(row, _ROW)
        line, used, aliases = row["line"], row["used"], row["aliases"]
        if (type(line) is not int or not 1 <= line <= _LINES or line in seen
                or type(used) is not str or used and not re.fullmatch("[0-9a-f]{64}", used)
                or type(aliases) is not list or len(aliases) > 8
                or type(row["status"]) is not str
                or row["status"] not in ("unconfirmed", "confirmed", "ineligible", "sent")):
            raise ValueError
        seen.add(line)
        # Check every label, even after an unsafe one, before indexing the row.
        safe = all([_safe(value) for value in (row["company"], row["role"], *aliases)])
        yield row, safe and row["status"] == "unconfirmed" and not used


def _query(provider, day):
    start = datetime.fromisoformat(day)
    end = start + timedelta(days=1)
    if provider == "outlook":
        return "(" + " OR ".join(_WORDS) + f") received>={day} received<{end.date()}"
    # Gmail interprets calendar literals in Pacific time. Use both local
    # midnights independently for DST, including the first second of the day.
    try:
        after, before = int(start.timestamp()) - 1, int(end.timestamp())
    except (OverflowError, OSError):
        raise ValueError from None
    return (f"in:anywhere -in:sent -in:draft -in:spam after:{after} before:{before} "
            + "{subject:application " + " ".join(_WORDS) + "}")


def plan(rows, provider):
    """Return bounded read-only searches and a separate local checklist."""
    _check(rows, provider)
    pending, days = [], set()
    for row, eligible in _rows(rows):
        if eligible:
            days.add(row["day"])
            pending.append(dict(line=row["line"], company=row["company"], role=row["role"],
                                day=row["day"], aliases=row["aliases"].copy()))
            if len(days) > 90 or len(pending) > _LIMIT:
                raise ValueError
    queries = [dict(day=day, query=_query(provider, day)) for day in sorted(days)]
    return dict(provider=provider, tool=_TOOLS[provider], queries=queries, pending=pending)


def _words(text):
    text = unicodedata.normalize("NFC", text.casefold()).replace("&", " and ")
    return tuple(re.findall(r"[^\W_]+|[+#]", text))


def _key(item, role):
    return item["day"], _words(item["company"]), _words(role)


def _claims(evidence, provider):
    if type(evidence) is not list or len(evidence) > _LIMIT:
        raise ValueError
    claims = {}
    for item in evidence:
        _fields(item, _ASSERTION)
        message = item["id"]
        if (type(message) is not str or not 1 <= len(message) <= 512
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_+-]*={0,2}", message)
                or type(item["kind"]) is not str or item["kind"] != "application_received"
                or not _safe(item["company"]) or not _safe(item["role"])):
            raise ValueError
        digest = sha256(f"{provider}\n{message}".encode()).hexdigest()
        key = _key(item, item["role"])
        # A conflicting assertion disqualifies this ID even if only one
        # version would have matched a local row.
        if claims.setdefault(digest, key) != key:
            claims[digest] = None
    return claims


def match(rows, provider, evidence):
    """Return one unused message digest per uniquely identified pending line."""
    _check(rows, provider)
    claims = _claims(evidence, provider)
    wanted = set(claims.values())
    targets = {}
    for row, eligible in _rows(rows):
        claims.pop(row["used"], None)
        # Ineligible rows still compete. Multiple spellings on the same
        # line count once, while a collision across lines stays ambiguous.
        line = row["line"] if eligible else None
        for role in (row["role"], *row["aliases"]):
            key = _key(row, role)
            if key in wanted and targets.setdefault(key, line) != line:
                targets[key] = None

    accepted = {}
    for digest, key in claims.items():
        if line := targets.get(key):
            accepted[line] = min(accepted.get(line, digest), digest)
    return accepted
