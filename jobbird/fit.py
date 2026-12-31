"""Local evidence for the opening checks in the decision tree."""

from dataclasses import dataclass
import re

from . import forms, resume


# Match an action and nearby subject together. Shared verbs or tools in a
# skills list cannot establish that someone has done the work.
_ACTIONS = {
    word: group for group in (
        "build built building create created creating develop developed developing implement implemented",
        "design designed designing", "automate automated automating",
        "analyze analyzed analyzing analyse analysed analysing investigate investigated",
        "assess assessed assessing evaluate evaluated evaluating review reviewed reviewing",
        "prepare prepared preparing produce produced producing write wrote writing",
        "manage managed managing own owned owning oversee oversaw overseeing",
        "lead led leading direct directed directing", "support supported supporting help helped",
        "deliver delivered delivering provide provided providing", "test tested testing",
        "maintain maintained maintaining operate operated operating", "deploy deployed deploying",
        "improve improved improving optimize optimized optimizing reduce reduced reducing",
        "coordinate coordinated coordinating organize organized organizing plan planned planning",
        "teach taught teaching train trained training mentor mentored mentoring",
        "resolve resolved resolving troubleshoot troubleshot troubleshooting",
        "sell sold selling close closed closing", "install installed installing repair repaired repairing",
        "audit audited auditing", "monitor monitored monitoring track tracked tracking",
    ) for word in group.split()
}
_IGNORE = frozenset(
    "and for with from into using the this that their our your new these across through other "
    "weekly monthly daily multiple team teams work business key internal end".split()
)
_TOKEN = re.compile(r"[a-z]+|[.!?;\n]")
_NOT_EXPERIENCE = re.compile(
    r"\b(?:never|did not|do not|haven't|didn't|no experience|want to|seeking|looking to|"
    r"aspiring to|hoping to|interested in)\b[^.!?;\n]*"
)


def _duties(text):
    """Index at most six words per action, stopping at sentence and line boundaries."""
    pairs = set()
    remaining = 0
    for match in _TOKEN.finditer(text):
        word = match[0]
        if word in _ACTIONS:
            action = _ACTIONS[word]
            remaining = 6
        elif word in (".", "!", "?", ";", "\n"):
            remaining = 0
        elif remaining:
            remaining -= 1
            if 3 <= len(word) <= 32 and word not in _IGNORE and word not in resume._SKILL:
                pairs.add((action, word.removesuffix("s")))
    return frozenset(pairs)


_LEVEL = re.compile(r"\b(junior|jr|intern|entry[- ]level|senior|sr|staff|principal|lead|director|head|vp)\b")


def _level(heading):
    level = _LEVEL.search(heading)
    if not level:
        return ""
    if level[0] in ("senior", "sr"):
        return "senior"
    if level[0] in ("staff", "principal", "lead", "director", "head", "vp"):
        return "lead"
    return "entry"


_REMOTE_ONLY = re.compile(
    r"(?:^|[\n|,.:;]) *(?:(?:i am |i'm )?(?:seeking|looking for|open to|require) )?"
    r"(?:remote[- ]only|only remote|(?:i )?can only work remotely)"
    r"(?: (?:roles?|positions?|work|jobs?))? *(?=$|[\n|,.;])"
)
_MIN_PAY = re.compile(
    r"\b(?:minimum|min\.?|required) (?:annual |base )?(?:salary|pay|compensation|hourly rate)\b"
    r"|\b(?:salary|pay|compensation) (?:floor|minimum|requirements?)\b"
)


@dataclass(frozen=True, repr=False)
class _Profile:
    roles: frozenset[tuple[str, str]]
    duties: frozenset[tuple[str, str]]
    multiple_actions: bool
    remote_only: bool
    minimum_pay: bool


def profile(text: str) -> _Profile:
    """Precompute private evidence once, using the resume reader's limits and vocabulary."""
    clean = resume._clean(text) if text else ""
    roles = set()
    for match in resume._TITLES.finditer(clean):
        prefix = clean[max(0, match.start() - 80):match.start()].rpartition("\n")[2]
        before = resume._MODIFIERS.sub("", prefix)
        if resume._HEADING.search(before) and not resume._TARGET.search(before):
            roles.add((resume._TITLE[match[0]], _level(prefix[len(before):] + match[0])))
    duties = _duties(_NOT_EXPERIENCE.sub("", clean))
    return _Profile(frozenset(roles), duties, len({verb for verb, _ in duties}) >= 2,
                    bool(_REMOTE_ONLY.search(clean)), bool(_MIN_PAY.search(clean)))


def _fit(person, title, body, title_match, matches):
    if person is None:
        if not title_match:
            return "unknown", "No resume or matching search title to compare."
        if matches:
            return "moderate", "Title and keywords match search preferences. Work experience is unknown."
        return "unknown", "Only the search title matches. Check the duties."

    # Supplied offline text can include its own heading.
    heading = title or body[:200]
    role = resume._TITLES.search(heading)
    levels = {level for name, level in person.roles if role and name == resume._TITLE[role[0]]}
    aligned = title_match or bool(levels)
    level = _level(heading[:role.end()] if role else title)
    duties = _duties(body)
    shared = duties & person.duties
    actions = {verb for verb, _ in duties}
    covered = {verb for verb, _ in shared}

    if shared and aligned:
        if level and level not in levels:
            return "moderate", "Related work is shown. Check the level of responsibility."
        if (len(covered) >= 2 and len(covered) * 2 >= len(actions)
                and len({subject for _, subject in shared}) >= 2):
            return "strong", "The role aligns and the resume shows several of the listed duties."
        return "moderate", "The role and some duties align. Check the remaining responsibilities."
    if shared:
        return "moderate", "Work examples overlap. Check the role and level."
    if len(actions) >= 2 and person.multiple_actions:
        return "weak", "The listed duties show little overlap with the work examples."
    if aligned and matches:
        return "moderate", "The title and skills align. Check the core duties."
    if len(matches) >= 2:
        return "moderate", "Several skills overlap. Check the role and core duties."
    if role and person.roles and not aligned:
        return "weak", "The roles differ and there is little evidence of shared work."
    return "unknown", "Too little evidence to compare the core duties."


_CLOSED = re.compile(
    r"\b(?:(?:job|position|role|opening|vacancy|posting|listing|applications|application window)"
    r" (?:(?:is|are|has|have|has been|have been) )?(?:(?:now|already) )?"
    r"(?:closed|expired|filled|ended|no longer (?:available|open))|"
    r"no longer accepting applications(?! (?:by|via|through|from|on)\b)|"
    r"no longer (?:hiring|recruiting)|deadline (?:has )?passed)\b"
)
_STATUS = re.compile(
    r"(?:^|[(\[]| - )(?:closed|expired)[)\].! ]*$|^(?:[(\[])?(?:closed|expired)(?:[)\]:]| - )"
)


def _closed(text):
    for match in _CLOSED.finditer(text):
        before = text[max(0, match.start() - 32):match.start()]
        if not re.search(r"\b(?:before|until|when|if|once|after|previous|previously) (?:a |the |this )?$", before):
            return True
    return False


_RIGHTS = re.compile(
    r"\b(?:(?:legally )?(?:authori[sz]ed|eligible|permission|right|eligibility) to work|"
    r"work (?:authori[sz]ation|permit|rights?)(?! (?:is )?not required)|"
    r"citizens? only|citizenship (?:is )?required|must be (?:[a-z.]+ ){0,3}citizens?|"
    r"no (?:visa |immigration )?sponsorship|(?:cannot|can't|unable to|do not|will not) "
    r"(?:(?:offer|provide) (?:visa )?)?sponsor(?:ship)?|sponsorship (?:is )?not (?:available|provided))\b"
)
_CREDENTIAL = re.compile(
    r"\b(?:(?:must (?:have|hold|possess|be)|requires?|mandatory|required:) (?:[\w'-]+ ){0,5}"
    r"(?:licen[sc]ed?|certifi(?:ed|cation)|degree|credential|clearance|cpa|pmp|cdl)|"
    r"(?<!no )(?:licen[sc]e|certification|degree|credential|clearance|cpa|pmp|cdl)"
    r" (?:is )?(?:mandatory|required|essential|a must))\b"
)
_LOCATION = re.compile(
    r"\b(?:must (?:currently )?(?:be (?:based|located|resident)|reside|live|relocate|commute|work from)|"
    r"only (?:applicants|candidates) (?:in|from|based)|local candidates only|"
    r"(?:us|usa|uk|canada|united states|residents?) only|remote (?:in|within|from)|"
    r"on[- ]?site(?! (?:gym|parking|meals|childcare))|in[- ]office|in[- ]person attendance|hybrid)\b"
)
_ONSITE = re.compile(
    r"\b(?:(?:must (?:work|be)|fully|strictly|100%) (?:on[- ]?site|in[- ]office)|"
    r"(?:on[- ]?site|in[- ]office)(?:[- ]only| (?:is )?required))\b(?! (?:if|when|for|or)\b)"
)
_PAY = re.compile(r"\b(?:salary|pay|compensation) (?:is )?(?:capped at|cap|maximum|up to|fixed at)\b"
                  r"|\b(?:maximum|fixed) (?:base )?(?:salary|pay|compensation)\b")
_ANYWHERE = re.compile(r"(?:fully |100% )?remote(?:[- ]only)?|anywhere|worldwide|global|[\W_]+")

# Screening questions can ask about a requirement without saying "must".
_ASK_RIGHTS = re.compile(
    r"\b(?:visas?|sponsorship|be sponsored|sponsor (?:you|me)|authori[sz]ation to work|"
    r"(?:work|employment) eligibility|eligible for employment|legally (?:able|allowed|permitted) to work)\b"
)
_ASK_LOCATION = re.compile(
    r"\b(?:(?:based|located|reside|live) in|resident of|relocate to|commute to|"
    r"work (?:from|in) (?:our|the) office|(?:can you|are you able to) work in "
    r"(?!(?:a|an|teams?|shifts?|groups?)\b))\b"
)
_ASK_CREDENTIAL = re.compile(
    r"^(?:valid |active )?(?:driver'?s |security |professional )?"
    r"(?:licen[sc]e|certification|clearance|cpa|pmp|cdl)\??$|"
    r"\b(?:have|hold|possess|provide|upload|are you|i am) (?:[\w'-]+ ){0,5}"
    r"(?:licen[sc]ed?|certifi(?:ed|cation)|degree|credential|clearance|cpa|pmp|cdl)\b"
)


def _constraints(person, text, location, truncated, questions):
    remote_only = person and person.remote_only
    if remote_only and not truncated and not re.search(r"\b(?:optional|remote|hybrid)\b", text):
        for match in _ONSITE.finditer(text):
            before = text[max(0, match.start() - 60):match.start()].rpartition(".")[2]
            if not re.search(r"\b(?:no|not|was|previously|if|unless)\b|n't\b", before):
                return "conflict", "Remote-only work conflicts with the required on-site schedule."
    # A required answer warrants a check, but supplies no evidence of a conflict.
    labels = [_field(q["label"], forms._MAX_LABEL) for q in (questions or ())[:forms._MAX_QUESTIONS]
              if q["required"] is True]

    def mentions(rule, question_rule=None):
        if rule.search(text):
            return True
        return any(rule.search(label) or (question_rule and question_rule.search(label))
                   for label in labels)

    checks = []
    if mentions(_RIGHTS, _ASK_RIGHTS):
        checks.append("work authorization")
    if (_ANYWHERE.sub("", location) or mentions(_LOCATION, _ASK_LOCATION)
            or (remote_only and not re.search(r"\bremote\b", text))):
        checks.append("work location")
    if mentions(_CREDENTIAL, _ASK_CREDENTIAL):
        checks.append("required credentials")
    if mentions(_PAY) or (person and person.minimum_pay):
        checks.append("pay terms")
    if truncated:
        checks.append("requirements beyond the text limit")
    if checks:
        return "check", "Check " + ", ".join(checks) + "."
    return "clear", ""


def _field(value, limit):
    prefix = value[:limit]
    if len(value) > limit and not value[limit].isspace():
        prefix = prefix.rpartition(" ")[0]
    return " ".join(prefix.casefold().split()).replace("\u2019", "'")


def assess(person, title: str, description: str, *, title_match: bool = False,
           matches=(), missing=(), location: str = "", questions=None) -> dict:
    """Compare one opening. Only required questions from forms inform constraint checks."""
    # Use the public board field limits and the offline review text budget.
    truncated = len(title) > 500 or len(description) > 100000 or len(location) > 4096
    heading, body, place = _field(title, 500), _field(description, 100000), _field(location, 4096)
    fit, reason = _fit(person, heading, body, title_match, matches)
    constraints, detail = _constraints(person, ". ".join((heading, body, place)), place, truncated,
                                       questions)
    return {
        "fit": fit, "fit_reason": reason, "constraints": constraints, "constraint_reason": detail,
        "closed": bool(_STATUS.search(heading) or _STATUS.fullmatch(body)
                       or _closed(heading) or _closed(body)),
    }
