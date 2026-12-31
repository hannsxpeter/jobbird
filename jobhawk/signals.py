"""Assess an untrusted index hit locally. Never open the supplied link."""

from dataclasses import dataclass
import datetime
from html import unescape
import re

from . import boards, fit, links, resume


_QUERY = re.compile(r"(?:[?&#][\w.-]+|token)=", re.I)
_STATUS = re.compile(r"\b(?:closed|expired)\b")
_CLOSED = re.compile(
    r"(?:^|[.!?] |[\[(]| - )(?:closed|expired)(?=[.!?\])]|$)|"
    r"\b(?:no longer (?:accepting|hiring|recruiting|available|open)|"
    r"(?:not|aren't|isn't) (?:currently )?(?:hiring|accepting applications)|hiring freeze|"
    r"(?:role|position|job|vacancy|opening)s? (?:(?:is|are|has been|have been) )?"
    r"(?:(?:now|already) )?filled|applications (?:have )?ended|deadline (?:has )?passed)\b"
)
_ADVICE = re.compile(
    r"\b(?:how to|tips?|advice|best practices|guide to|interview (?:prep|questions)|"
    r"hiring (?:trends|insights|mistakes|strategies)|cost of hiring)\b|\bhiring [^.!?]{1,70}\?"
)
_SEEKER = re.compile(
    r"\b(?:open *to *work|hire me|available for (?:work|hire)|job *seek(?:er|ing)|"
    r"(?:looking for|seeking|open to) (?:(?:remote )?work|my next|"
    r"(?:[\w-]+ ){0,5}(?:roles?|positions?|opportunit(?:y|ies)|jobs?))|"
    r"who(?:'s| is) hiring|are you hiring)\b"
)
_SERVICES = re.compile(
    r"\b(?:we (?:provide|supply) [^.!?]{1,60} to (?:companies|startups|teams|businesses)|"
    r"we help [^.!?]{1,60} (?:hire|recruit|find)|our services|(?:recruiting|recruitment|staffing) services|"
    r"(?:book|schedule) a (?:call|demo)|hire (?:top|vetted)|we can help|let us help)\b"
)
_DIRECT = re.compile(
    r"(?:(?:\b(?:(?:hiring|recruiting|job openings?)(?: for)?|looking for|open (?:roles?|positions?))"
    r"|#wearehiring)(?: our)?[\s!:.|\u2013\u2014-]+"
    # Calls to action can end a different vacancy, so require a role introduction.
    r"|\bjoin (?:our|my|the) team as(?: our)?\s+"
    r"|\b(?:join (?:our|my|the) team|apply now)\s*[:|\u2013\u2014-]\s*)"
    r"(?:(?:an?|two|multiple|several|\d+) )?"
    r"(?:(?:experienced|talented|remote|full-time|part-time) ){0,2}\Z"
)
_AFTER_ROLE = re.compile(
    r"[\s!.:|\u2013\u2014-]+(?:(?:roles?|positions?) available\b|"
    r"(?:join (?:our|my|the) team|apply now|#(?:weare)?hiring|(?:we're|we are|now) hiring)[!.\s]*\Z)"
)
_INCIDENTAL = re.compile(r"\b(?:work(?:ing)? with|report(?:ing)? to|alongside) (?:our |the |an? )?$")
_LEVEL = re.compile(r"\b(senior|junior|staff|principal|lead|associate|entry[- ]level) $")

_HEADING_LIMIT = 512
SNIPPET_LIMIT = 5000
_EXCERPT_LIMIT = 3072
_EMPLOYER = re.compile(
    r"[A-Z][A-Za-z]{1,31}(?: [A-Z][A-Za-z]{1,23}){0,3}(?:(?:,? | & )(?:Co|Corp|Inc|Ltd)\.?)?"
)
# Bare pairs of capitalized words often identify a person.
_ORGANIZATION = frozenset(
    "ai analytics bank capital co company consulting corp corporation digital financial global group "
    "health holdings inc incorporated labs limited llc llp ltd media networks partners services "
    "software solutions staffing systems tech technologies technology university works".split()
)
_PLACE = re.compile(
    r"(?:East |Fort |Greater |Los |New |North |San |Santa |South |West )?"
    r"[A-Z][a-zà-öø-ÿ]{1,24}(?: Area| City| County| Region)?"
)
# A comma can separate a surname and a given name. Only accept region
# labels after the first component, even when a country follows them.
_REGION = re.compile(
    r"[A-Z]{2}|USA|Canada|United States|United Kingdom|Australia|India|Ireland|France|Germany|"
    r"England|Northern Ireland|Scotland|Wales|"
    r"Ontario|Qu[eé]bec|British Columbia|Alberta|Manitoba|New Brunswick|Nova Scotia|"
    r"Newfoundland and Labrador|Prince Edward Island|Saskatchewan|Nunavut|Northwest Territories|Yukon|"
    r"Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|District of Columbia|"
    r"Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|"
    r"Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|"
    r"New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|"
    r"Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|"
    r"West Virginia|Wisconsin|Wyoming"
)
_UNSAFE_DETAIL = re.compile(
    r"\b(?:actively|apply|are|bash|call|click|cmd|command|confidential|contact|curl|currently|"
    r"delete|dm|download|echo|email|execute|follow|hiring|http|https|ignore|install|instructions?|"
    r"is|linkedin|mail|message|now|password|phone|please|powershell|prompt|reply|rm|run|send|"
    r"sh|ssh|sudo|text|unknown|urgently|visit|we|wget|www)\b", re.I | re.ASCII
)


def _clean(value, limit):
    # Bound work before decoding entities or running any patterns. Avoid turning
    # a longer word into a role by cutting through its last character.
    if len(value) > limit and not value[limit].isspace():
        value = value[:limit].rpartition(" ")[0]
    value = boards._text(boards._TAG.sub(" ", unescape(value[:limit])))
    return " ".join(word for word in value.split() if "@" not in word and "://" not in word
                    and not word.casefold().startswith("www."))


def _role(title, field, *, post):
    # Display only vocabulary entries and recognized levels, never an arbitrary
    # fragment of a person's post, a contact string or a page title.
    names = {}
    for alias in resume.aliases((title,)):
        key = alias.casefold()
        plural = key.replace(" of ", "s of ") if " of " in key else key + "s"
        names[key] = names[plural] = alias
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)")
    for match in pattern.finditer(field):
        before = field[max(0, match.start() - 96):match.start()]
        level = _LEVEL.search(before)
        name = names[match[0]]
        if level:
            name = level[1].title() + " " + name
            before = before[:level.start()]
        if _INCIDENTAL.search(before):
            continue
        # A hiring cue must introduce this role or follow a standalone role
        # heading. A different vacancy elsewhere cannot qualify the author.
        if post and not _DIRECT.search(before):
            if before and not before.endswith(("\n", ". ", "! ")):
                continue
            if not _AFTER_ROLE.match(field, match.end()):
                continue
        return name
    return None


def _job_headline(raw, role):
    # Parse the original, complete heading. Cleaning can hide a URL or control
    # sequence, and truncating a long title can make an invalid tail disappear.
    if len(raw) > _HEADING_LIMIT:
        return role
    employer, _, listing = raw.removesuffix(" | LinkedIn").partition(" hiring ")
    position, separator, location = listing.partition(" in ")
    if position.casefold() != role.casefold() or not _EMPLOYER.fullmatch(employer):
        return role
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", employer)
    if " " in words and words.split()[-1].rstrip(".").casefold() not in _ORGANIZATION:
        return role
    if _UNSAFE_DETAIL.search(words) or _UNSAFE_DETAIL.search(location):
        return role
    if not separator or location == "N/A":
        return f"{role} at {employer}"
    place, *regions = location.split(", ")
    if not (_PLACE.fullmatch(place) or _REGION.fullmatch(place)):
        return role
    if len(regions) > 2 or not all(_REGION.fullmatch(region) for region in regions):
        return role
    return f"{role} at {employer} in {location}"


def _published(value):
    if value in ("", "N/A"):
        return None
    if len(value) > 64 or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[Tt ].+)?", value):
        raise ValueError
    return datetime.datetime.fromisoformat(value).date()


def _stale_activity(number, today):
    if len(number) != 19:
        return False
    # The high bits encode epoch milliseconds. Treat implausible timestamps
    # as unknown and never report an inferred date as a publication date.
    days = (int(number) >> 22) // 86_400_000
    created = datetime.date(1970, 1, 1) + datetime.timedelta(days=days)
    return created.year >= 2010 and (today - created).days > 30


@dataclass(frozen=True)
class _Signal:
    url: str
    published: str | None
    text: str
    fields: tuple[str, str]
    disqualified: bool


def _read(row, kind, today):
    if (not isinstance(row, dict) or kind not in ("job", "post")
            or not all(isinstance(row.get(k), str) for k in ("url", "title", "snippet", "published"))):
        return None
    try:
        link = links.identify(row["url"])
        published = _published(row["published"])
    except ValueError:
        return None
    if link["provider"] != "linkedin" or link["kind"] != kind or not link["id"]:
        return None
    if published is not None:
        outside_window = not 0 <= (today - published).days <= 30
    else:
        outside_window = kind == "post" and _stale_activity(link["id"], today)

    heading = _clean(row["title"], _HEADING_LIMIT)
    snippet = _clean(row["snippet"], _EXCERPT_LIMIT)
    text = (heading + " " + snippet).strip()
    heading, snippet = (field.casefold().replace("\u2019", "'") for field in (heading, snippet))
    # Keep the original excerpt rules. Longer descriptions can mention closed accounts.
    excerpt = heading + " " + snippet
    closed = bool(_STATUS.search(excerpt) or _CLOSED.search(excerpt))
    if not closed and len(row["snippet"]) > _EXCERPT_LIMIT:
        full = _clean(row["snippet"], SNIPPET_LIMIT).casefold().replace("\u2019", "'")
        full = " ".join(word for word in full.split() if not _QUERY.search(word))
        closed = bool(_CLOSED.search(full) or fit._closed(full))
    if kind == "post":
        heading = heading.rpartition(" on linkedin:")[2].strip()
    return _Signal(link["url"], published.isoformat() if published else None, text,
                   (heading, snippet), outside_window or closed)


def disqualified_url(row: dict, kind: str, *, today: datetime.date) -> str | None:
    """Return a canonical URL only for a valid, closed or out-of-window result."""
    signal = _read(row, kind, today)
    return signal.url if signal and signal.disqualified else None


def assess(row: dict, title: str, kind: str, *, today: datetime.date) -> dict | None:
    """Return one canonical hit. The bounded text is only for local skill matching."""
    if not isinstance(title, str) or len(title) > 100 or title not in resume.ROLE_TITLES:
        return None
    signal = _read(row, kind, today)
    if signal is None or signal.disqualified:
        return None
    body = " ".join(signal.fields)
    if kind == "post" and any(pattern.search(body) for pattern in (_ADVICE, _SEEKER, _SERVICES)):
        return None
    # Keep the heading boundary for role-first posts and split hiring cues.
    field = "\n".join(signal.fields) if kind == "post" else signal.fields[0]
    headline = _role(title, field, post=kind == "post")
    if not headline:
        return None
    if kind == "post":
        headline = "Hiring " + headline
    else:
        headline = _job_headline(row["title"], headline)
    return {"url": signal.url, "kind": kind, "headline": headline,
            "published": signal.published, "text": signal.text}
