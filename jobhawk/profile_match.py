"""Compare one verified opening locally. Library evidence is never applicant proof."""

from dataclasses import dataclass
import re

from . import ats, dna, fit, resume, tailor


@dataclass(frozen=True, repr=False)
class Match:
    key: str
    family: str
    skills: frozenset[str]
    duties: frozenset[tuple[str, str]]
    signals: frozenset[str]


_SKILLS = frozenset(resume._SKILL.values())
_SIGNALS = frozenset(dna._SIGNALS)
_LIMIT = 512


def _family(title):
    family, = resume.resolve_title(title)
    if (family not in resume.ROLE_TITLES or title != " ".join(title.split())
            or title.startswith("-") or title.endswith("-") or "--" in title):
        raise ValueError
    # Fit screens against the first literal role, which can be less specific
    # than the complete heading. Both must name the same family.
    heading = fit._field(title, 500)
    role = resume._TITLES.search(heading)
    if role and resume._TITLE[role[0]] != family:
        raise ValueError
    levels = list(fit._LEVEL.finditer(heading))
    if len(levels) > 1 or levels and role and levels[0].start() >= role.end():
        raise ValueError
    return family


def approved_family(title, grant):
    """Require a complete heading in the enrolled scope, including for letter fallback."""
    family = _family(title)
    if (type(grant) is not dict or grant.keys() != {"version", "count", "digest", "families"}
            or grant["version"] != "profiles-v1" or type(grant["count"]) is not int
            or not 1 <= grant["count"] <= _LIMIT or type(grant["digest"]) is not str
            or not re.fullmatch("[0-9a-f]{64}", grant["digest"])):
        raise ValueError
    names = grant["families"]
    if (type(names) is not list or not 1 <= len(names) <= len(resume.ROLE_TITLES)
            or len(set(names)) != len(names) or not set(names) <= resume.ROLE_TITLES or family not in names):
        raise ValueError
    return family


def _check(row):
    if (type(row.key) is not str or not re.fullmatch("P[0-9]{3}", row.key)
            or not 1 <= int(row.key[1:]) <= _LIMIT
            or type(row.skills) is not frozenset or not row.skills <= _SKILLS
            or type(row.signals) is not frozenset or not row.signals <= _SIGNALS
            or type(row.duties) is not frozenset or len(row.duties) > resume._MAX_TEXT):
        raise ValueError


# In dna._SIGNALS, "integration tests" and "customer service desk" each
# trigger two labels. The catalog has no spans to prove separate mentions.
_OVERLAPS = ({"systems integration", "testing"}, {"customer service", "technical support"})
# Project coordination can include delivery ("managed rollouts") or another
# signal in its two wildcard words. Check the normalized end objects on each
# side, even if that duty was not shared. The action index bounds the lookup.
_PROJECT_DUTIES = frozenset((action, subject) for action in set(fit._ACTIONS.values())
                            for subject in ("project", "rollout", "implementation"))


def _corroborated(match, profile_duties, posting_duties):
    """Require independent shared evidence for a single-action winner."""
    labels = match.signals
    if "project coordination" in labels and (
            not _PROJECT_DUTIES.isdisjoint(profile_duties) or not _PROJECT_DUTIES.isdisjoint(posting_duties)):
        labels = labels - {"project coordination"}
    if len(labels) >= 2 and labels not in _OVERLAPS:
        return True
    if any(all(not dna._SIGNALS[label].search(skill) for label in match.signals)
           for skill in match.skills - match.signals):
        return True
    if len(match.signals) != 1:
        return False
    label, = match.signals
    pattern = dna._SIGNALS[label]
    # A shared subject can establish the signal independently of the skill.
    # Exclude parts of multiword skills using the same plural handling as fit.
    parts = {token[0].removesuffix("s") for skill in match.skills
             for token in fit._TOKEN.finditer(skill.casefold())}
    return any(subject not in parts and pattern.fullmatch(subject) for _, subject in match.duties)


def _choose(catalog, title, description):
    grant, profiles = catalog.grant, catalog.profiles
    family = approved_family(title, grant)
    if (type(profiles) is not tuple or len(profiles) != grant["count"]
            or type(description) is not str or not 0 < len(description) <= ats._MAX_POSTING):
        return None
    tailor._clean(description)
    body = fit._NOT_EXPERIENCE.sub("", resume._clean(description).replace("\u2019", "'"))
    duties = fit._duties(body)
    actions = {verb for verb, _ in duties}
    if len(actions) < 2 or len({subject for _, subject in duties}) < 2:
        return None
    skills = frozenset(resume.skill_terms(body))
    signals = frozenset(label for label, pattern in dna._SIGNALS.items() if pattern.search(body))

    # Parse the posting once, then compare bounded sets for every registered
    # profile, including secondary families. Do not pool evidence across rows.
    seen, scope = set(), set(grant["families"])
    best, winner, evidence, tied = (), None, None, False
    for row in profiles:
        _check(row)
        names = row.families
        if (row.key in seen or type(names) is not tuple or not 1 <= len(names) <= len(scope)
                or len(set(names)) != len(names) or not set(names) <= scope):
            return None
        seen.add(row.key)
        if family not in names:
            continue
        shared = duties & row.duties
        if not shared:
            continue
        covered = {verb for verb, _ in shared}
        match = Match(row.key, family, skills & row.skills, shared, signals & row.signals)
        if len(covered) == 1:
            # Only a genuinely single-action profile may use supporting labels.
            # Count a label shared by both vocabularies once.
            if (names[0] != family or not match.signals or len(match.signals | match.skills) < 2
                    or any(verb not in covered for verb, _ in row.duties)):
                continue
        elif 2 * len(covered) < len(actions) or len({subject for _, subject in shared}) < 2:
            continue
        breadth = len(row.duties) + len(row.skills) + len(row.signals) + len(names)
        # Action count always ranks ordinary strong matches above sparse ones.
        rank = (len(covered), len(shared), len(match.skills), len(match.signals),
                names[0] == family, -breadth)
        signature = (names, row.duties, row.skills, row.signals)
        if rank > best:
            best, winner, evidence, tied = rank, match, signature, False
        elif rank == best:
            if signature != evidence:
                tied = True
            elif match.key < winner.key:
                winner = match
    # Never resolve an ambiguous ranking by dropping a tied candidate.
    if tied or winner is None:
        return None
    if best[0] == 1:
        _, profile_duties, _, _ = evidence
        if not _corroborated(winner, profile_duties, duties):
            return None
    return winner


def choose(catalog, title, description) -> Match | None:
    """Hold the whole selection on malformed input, without exposing private diagnostics."""
    try:
        return _choose(catalog, title, description)
    except Exception:
        return None


def focus(text, title, match) -> dict:
    """Keep the full master DNA. Only master line priorities travel to the tailor."""
    try:
        _check(match)
        if match.family != _family(title):
            raise ValueError
        profile = dna.build(text, roles=[title])
        priority = {}
        for row in dna._lines(text):
            if row.section not in ("work", "projects", "volunteer") or dna._NEGATED.search(row.body):
                continue
            shared = bool(match.duties & fit._duties(row.body.casefold())
                          or match.skills.intersection(resume.skill_terms(row.body)))
            signal = any(dna._SIGNALS[label].search(row.body) for label in match.signals)
            if signal or shared:
                priority[row.number] = 2 * signal + shared
        profile["_proof_priority"] = priority
        return profile
    except Exception:
        pass
    raise ValueError("Check the approved CV and selected profile.")
