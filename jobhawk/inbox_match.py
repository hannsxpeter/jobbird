"""Local checks for individual inbound messages verified by the authorized host."""

from datetime import date, datetime, timedelta
from hashlib import sha256
import re
import time

from . import mail_receipts as receipts


_TERMS = receipts._WORDS + (
    '"interview"', '"availability"', '"unfortunately"', '"not selected"', '"rejected"', '"rejection"',
    '"not moving forward"', '"other candidates"', '"not to proceed"',
)
_FIELDS = {"id", "company", "role", "kind", "received_at"}
_KINDS = ("application_received", "interview_requested", "rejected")
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                    r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))")
_GENERIC = re.compile(
    r"(?:(?:our|the|your|general|job) )?(?:application|company|employer|job|opening|"
    r"opportunity|position|role|title|availability|interview|candidate|applicant)|"
    r"none|n a|unspecified|not specified")
_RESPONSE = re.compile(
    r"\b(?:unfortunately|rejected|rejection|not selected|not moving forward|"
    r"your application|application (?:status|update)|interview (?:request(?:ed)?|invitation)|"
    r"invitation to interview)\b")
_AGE = timedelta(days=180)


def _specific(label):
    words = " ".join(receipts._words(label))
    return not (receipts._RECEIPT.search(words) or _GENERIC.fullmatch(words) or _RESPONSE.search(words))


def _rows(rows):
    for row, pending in receipts._rows(rows):
        labels = (row["company"], row["role"], *row["aliases"])
        # A confirmed application or emailed CV can still receive an outcome.
        eligible = pending or row["status"] in ("confirmed", "sent") and all(map(receipts._safe, labels))
        yield row, eligible and all(map(_specific, labels))


def _start(now):
    day = datetime.fromtimestamp(now).date() - timedelta(days=6)
    return datetime.combine(day, datetime.min.time())


def _query(provider, start):
    end = start + timedelta(days=7)
    if provider == "outlook":
        return "(" + " OR ".join(_TERMS) + f") received>={start.date()} received<{end.date()}"
    # Resolve both local midnights independently across daylight saving changes.
    return (f"in:anywhere -in:sent -in:draft -in:spam after:{int(start.timestamp()) - 1} "
            f"before:{int(end.timestamp())} " + "{subject:application " + " ".join(_TERMS) + "}")


def plan(rows, provider):
    """Only the fixed search string goes to the provider. Candidates stay local."""
    receipts._check(rows, provider)
    start = _start(time.time())
    earliest, latest = start.date() - _AGE, start.date() + timedelta(days=6)
    candidates = []
    for row, eligible in _rows(rows):
        if eligible and earliest <= date.fromisoformat(row["day"]) <= latest:
            candidates.append(dict(line=row["line"], company=row["company"], role=row["role"],
                                   aliases=row["aliases"].copy(), day=row["day"], status=row["status"]))
            if len(candidates) > receipts._LIMIT:
                raise ValueError
    return dict(provider=provider, tool=receipts._TOOLS[provider],
                queries=[_query(provider, start)] if candidates else [], candidates=candidates)


def _timestamp(value):
    if type(value) is not str or not _STAMP.fullmatch(value):
        raise ValueError
    try:
        return int(datetime.fromisoformat(value).timestamp())
    except (ValueError, OSError, OverflowError):
        raise ValueError from None


def _claims(events, provider):
    if type(events) is not list or len(events) > 100:
        raise ValueError
    claims = {}
    for item in events:
        if type(item) is not dict or item.keys() != _FIELDS:
            raise ValueError
        message, kind = item["id"], item["kind"]
        if (type(message) is not str or not 1 <= len(message) <= 512
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_+-]*={0,2}", message)
                or type(kind) is not str or kind not in _KINDS
                or not all(receipts._safe(s) and _specific(s) for s in (item["company"], item["role"]))):
            raise ValueError
        digest = sha256(f"{provider}\n{message}".encode()).hexdigest()
        key = receipts._words(item["company"]), receipts._words(item["role"])
        claim = key, kind, _timestamp(item["received_at"])
        # Conflicting versions invalidate the ID even if one would be out of scope.
        if claims.setdefault(digest, claim) != claim:
            claims[digest] = None
    return claims


def match(rows, provider, events):
    """Resolve identity across the whole log before checking the message date."""
    receipts._check(rows, provider)
    claims = _claims(events, provider)
    wanted = {claim[0] for claim in claims.values() if claim}
    targets = {}
    for row, eligible in _rows(rows):
        claims.pop(row["used"], None)
        company = receipts._words(row["company"])
        target = (row["line"], row["day"]) if eligible else None
        for role in (row["role"], *row["aliases"]):
            key = company, receipts._words(role)
            if key in wanted and targets.setdefault(key, target) != target:
                targets[key] = None

    now = time.time()
    start = _start(now).timestamp()
    accepted = []
    for digest, claim in claims.items():
        if not claim or not (target := targets.get(claim[0])):
            continue
        _, kind, at = claim
        if start <= at <= now:
            line, day = target
            received = datetime.fromtimestamp(at).date()
            if received - _AGE <= date.fromisoformat(day) <= received:
                accepted.append(dict(line=line, kind=kind, digest=digest, at=at))
    return sorted(accepted, key=lambda event: (event["at"], event["line"], event["digest"]))
