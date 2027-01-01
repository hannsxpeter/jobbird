"""Read-only matching inputs from registered Profile DNA folders."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from . import dna, fit, resume


_VERSION = "profiles-v1"
_QUOTE_LIMIT = 1024
_COORDINATION = "project coordination"
_INDEPENDENT_CUES = frozenset(("coordinated", "coordinating", "coordination", "pmp",
                               "project planning", "project management"))
# Also bound the expanded in-memory index across the entire byte budget.
_MAX_DUTIES = 262_144


@dataclass(frozen=True, repr=False)
class Profile:
    key: str
    families: tuple[str, ...]
    skills: frozenset[str]
    duties: frozenset[tuple[str, str]]
    signals: frozenset[str]


@dataclass(frozen=True, repr=False)
class Catalog:
    grant: dict
    profiles: tuple[Profile, ...]


def _validate(grant, limit):
    if (type(grant) is not dict or grant.keys() != {"version", "count", "digest", "families"}
            or type(grant["version"]) is not str or grant["version"] != _VERSION
            or type(grant["count"]) is not int or not 1 <= grant["count"] <= limit
            or type(grant["digest"]) is not str or not re.fullmatch("[0-9a-f]{64}", grant["digest"])):
        raise ValueError
    families = grant["families"]
    if (type(families) is not list or not 1 <= len(families) <= grant["count"] * resume.MAX_SEARCH_TITLES
            or any(type(title) is not str or title not in resume.ROLE_TITLES for title in families)
            or len(set(families)) != len(families)):
        raise ValueError


def _snapshot(libraries, *, read):
    """Walk only registered names. Recheck the same identities after extraction."""
    from . import profile_refresh as refresh, timeline

    remaining = refresh._TOTAL
    roots, folders = set(), set()
    records, payloads = [], []
    for name, library in sorted(libraries.items()):
        root = refresh._root(Path(name))
        identity = library["identity"]
        if tuple(identity) in roots:
            raise ValueError
        roots.add(tuple(identity))
        with dna._directory(root) as base:
            refresh._verify(base, identity)
            for relative, pin in sorted(library["folders"].items()):
                if tuple(pin) in folders:
                    raise ValueError
                folders.add(tuple(pin))
                folder = root / relative
                with dna._directory(folder) as location:
                    refresh._verify(location, pin)
                    directory = location[1]
                    file = "dna.json" if directory is not None else folder / "dna.json"
                    info = os.stat(file, dir_fd=directory, follow_symlinks=False)
                    if not 0 < info.st_size <= min(refresh._BYTES, remaining):
                        raise ValueError
                    remaining -= info.st_size
                    records.append((name, identity, relative, pin, timeline._identity(info)))
                    if read:
                        payloads.append(refresh._read(file, directory, info))
                    refresh._verify(location, pin)
                    refresh._verify(base, identity)
    return records, payloads


def _digest(records, payloads):
    digest = sha256()
    for record, data in zip(records, payloads, strict=True):
        for block in (json.dumps(record, separators=(",", ":")).encode("ascii"), data):
            digest.update(len(block).to_bytes(8, "big"))
            digest.update(block)
    return digest.hexdigest()


def _references(item, limit):
    numbers, evidence = item["source_lines"], item["evidence"]
    if (type(numbers) is not list or type(evidence) is not list or not len(numbers) == len(evidence) <= limit
            or any(type(n) is not int or not 1 <= n <= resume._MAX_TEXT for n in numbers)
            or any(type(text) is not str or not 1 <= len(text) <= _QUOTE_LIMIT or not text.isprintable()
                   for text in evidence)):
        raise ValueError
    return evidence


def _labels(labels):
    if (type(labels) is not list or len(labels) > 512
            or any(type(label) is not str or not 1 <= len(label) <= 80 or not label.isprintable()
                   or not label.strip() for label in labels)
            or len(set(labels)) != len(labels)):
        raise ValueError
    return frozenset(labels)


def _independent_coordination(citations):
    # A phrase like "managed rollouts" can supply both labels even when the
    # role excerpt omits it. A word cut at the quote limit is also uncertain.
    return any(match.end() < _QUOTE_LIMIT and match[0].casefold() in _INDEPENDENT_CUES
               for text in citations for match in dna._SIGNALS[_COORDINATION].finditer(text))


def _profile(index, data, remaining):
    terms = data["skills"]
    if (len(terms) > 512 or any(type(term) is not str or not 1 <= len(term) <= 80 or not term.isprintable()
                                for term in terms)):
        raise ValueError
    skills = frozenset(resume._SKILL[term.casefold()] for term in terms if term.casefold() in resume._SKILL)
    # Check historical labels verbatim before restricting the scoring vocabulary.
    labels = _labels(data["transferable"])
    transfers = data["transferable_evidence"]
    if len(transfers) != len(labels) or _labels([item["skill"] for item in transfers]) != labels:
        raise ValueError
    coordination = ()
    for item in transfers:
        citations = _references(item, 4096)
        if item["skill"] == _COORDINATION:
            coordination = citations
    for section in dna._RECORDS:
        for item in data[section]:
            _references(item, 4096)
    if len(data["timeline"]) > 512 * (len(dna._RECORDS) + 1):
        raise ValueError
    for item in data["timeline"]:
        section, position = item["section"], item["index"]
        if (section not in (*dna._RECORDS, "skills") or type(position) is not int
                or not 0 <= position < len(data[section])):
            raise ValueError
        _references(item, 1 if section == "skills" else 4096)

    duties = set()
    for role in data["roles"]:
        if (role["origin"] not in ("target", "inferred", "adjacent")
                or len(role["title"]) > 120 or not role["title"].isprintable()
                or not _labels(role["transferable"]) <= labels):
            raise ValueError
        for text in _references(role, 8):
            duties.update(fit._duties(text.lower()))
            if len(duties) > remaining:
                raise ValueError

    # Derive search families from headings alone. Never read cached queries,
    # research, employers or free-form notes into the matching index.
    headings = dict.fromkeys(dna._RECORDS, ())
    headings["roles"] = data["roles"]
    families = tuple(dna.derived(headings)["search_titles"])
    signals = labels.intersection(dna._SIGNALS)
    if (_COORDINATION in signals and len(signals) > 1 and len({action for action, _ in duties}) == 1
            and not _independent_coordination(coordination)):
        signals = signals - {_COORDINATION}
    if not families or not (skills or duties or signals):
        raise ValueError
    return Profile(f"P{index:03}", families, skills, frozenset(duties), signals)


def _load(expected, refresh):
    if expected is not None:
        _validate(expected, refresh._FILES)
    with refresh._registry(preview=True) as libraries:
        count = sum(len(item["folders"]) for item in libraries.values())
        if not 1 <= count <= refresh._FILES or (expected is not None and count != expected["count"]):
            raise ValueError
        records, payloads = _snapshot(libraries, read=True)

    # Keep the bounded original bytes until the whole corpus is approved.
    digest = _digest(records, payloads)
    if expected is not None and digest != expected["digest"]:
        raise ValueError
    profiles = []
    remaining = _MAX_DUTIES
    for index, payload in enumerate(payloads, 1):
        profile = _profile(index, refresh._decode(payload), remaining)
        profiles.append(profile)
        remaining -= len(profile.duties)
    families = list(dict.fromkeys(title for profile in profiles for title in profile.families))
    grant = dict(version=_VERSION, count=count, digest=digest, families=families)
    _validate(grant, refresh._FILES)
    if expected is not None and grant != expected:
        raise ValueError

    if _snapshot(libraries, read=False)[0] != records:
        raise ValueError
    with refresh._registry(preview=True) as current:
        if current != libraries:
            raise ValueError
    return Catalog(grant, tuple(profiles))


def load(expected=None) -> Catalog:
    """Return every registered profile or hold the entire selection for fresh setup."""
    # The registry depends on plans, which can itself use this loader.
    from . import profile_refresh as refresh

    try:
        return _load(expected, refresh)
    except (*refresh._ERRORS, RuntimeError):
        pass
    raise ValueError("Saved profiles are unavailable or changed. Run a fresh setup.")
