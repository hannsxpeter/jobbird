"""Explicitly approved CV emails for verified openings in the local runner only."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re
import time

from . import alerts, apply, approval, ats, delivery, engine, fit, ledger, pay, platforms, priority, resume, suitability


_FIELDS = ("provider", "company", "title", "to", "subject", "body", "kind")
_PERSONAL = frozenset("gmail.com googlemail.com yahoo.com hotmail.com outlook.com live.com msn.com "
                      "icloud.com me.com aol.com proton.me protonmail.com gmx.com mail.com".split())
_KINDS = {"application": "Email application with CV", "cold": "Cold email with CV"}
_LETTER = "{{cover_letter}}"
_HELD = "Check the verified posting, contact rules, approved CV and local history."
_UNKNOWN = "Check Sent and the employer's records. No automatic retry."


def _tailored(track):
    grant = track.get("tailor")
    return type(grant) is str and grant == "dna-v1"


def _proposed(track):
    # Setup discloses the proposed grant before the plan can be enabled.
    return track.get("tailor") is True or _tailored(track)


def _check_message(item, allow_letter):
    for field in ("title", "subject", "body"):
        value = item[field]
        if field == "body" and allow_letter and value == _LETTER:
            continue
        if "{{" in value or "}}" in value:
            raise ValueError("Use the cover letter token only as the entire body on a tailored track.")


def _work_address(mail, to):
    delivery.validate_email(mail["account"], mail["service"], to)
    local, domain = to.lower().split("@")
    if (re.fullmatch(r"(?:do[._-]?)?no(?:t)?[._-]?reply", local.split("+")[0])
            or ".".join(domain.split(".")[-2:]) in _PERSONAL
            or domain.split(".")[-1] in ("local", "internal", "localhost", "lan", "home", "onion", "arpa", "invalid")):
        raise ValueError("Specify a verified work mailbox.")


def _in_family(track, title):
    roles = resume.resolve_title(title)
    return bool(roles) and all(role in track["auto_profile"]["families"] for role in roles)


def _rule_track(plan, title):
    from . import plans

    track = plans._profile_track(plan)
    if track is not None:
        if not _proposed(track) or not _in_family(track, title):
            raise ValueError
        plans._require_docx(Path(track["cv"]["path"]))
        return track
    track, = (t for t in plan["tracks"] if t["title"].casefold() == title.casefold())
    if track["title"] != title:
        raise ValueError
    return track


def _bound(plan, track):
    """Permit only the verified title and, when enrolled, one exact source pin."""
    from . import plans

    enrolled = plans._profile_track(plan)
    if enrolled is None:
        return track in plan["tracks"]
    if "auto_profile" not in track:
        return False
    # Dict equality alone would accept a float or boolean in place of a signed count.
    plans._profile_families(track.get("auto_profile"))
    expected = pay.without_salary(enrolled)
    if "resume_library" in enrolled:
        if track.get("cv") not in enrolled["resume_library"]["files"]:
            return False
        expected["cv"] = track["cv"]
    return (_tailored(enrolled) and _in_family(enrolled, track["title"])
            and track == dict(expected, title=track["title"]))


def enroll(rules, plan):
    """Each destination must identify exactly one title, location and pinned document."""
    from . import plans

    mail = plan["mail"]
    if type(rules) is not list or len(rules) > 30 or (rules and not mail):
        raise ValueError
    recipients = {item["to"].casefold() for item in plan["outreach"]}
    if mail and mail.get("report_to"):
        recipients.add(mail["report_to"].casefold())
    scopes = {("lever", item["company"].casefold(), item["title"].casefold()) for item in plan["outreach"]}
    for item in rules:
        plans._fields(item, _FIELDS)
        provider = platforms.enrollment([item["provider"]])[0]
        company = plans._line(item["company"], 100)
        title = plans._line(item["title"])
        if (item["kind"] not in ("application", "cold") or not re.fullmatch(alerts._SLUG, company)
                or (provider == "workday" and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", company))):
            raise ValueError
        track = _rule_track(plan, title)
        if not track["location"] or Path(track["cv"]["path"]).suffix.lower() not in apply._TYPES:
            raise ValueError
        _work_address(mail, item["to"])
        plans._line(item["subject"], 150)
        if type(item["body"]) is not str:
            raise ValueError
        plans._line(item["body"].replace("\n", " "), 2000)
        _check_message(item, _proposed(track))
        scope = provider, company.casefold(), title.casefold()
        recipient = item["to"].casefold()
        if scope in scopes or recipient in recipients:
            raise ValueError("Use one channel per employer and role and a distinct work mailbox.")
        scopes.add(scope)
        recipients.add(recipient)
    plan["email_applications"] = rules


def confirm(plan, ask):
    for kind, prompt in (("application", "EMAIL APPLICATION"), ("cold", "COLD EMAIL")):
        rules = [a for a in plan.get("email_applications", ()) if a["kind"] == kind]
        if not rules:
            continue
        print(_KINDS[kind] + ". Verify each work address and permission to contact the employer.")
        mail = plan["mail"]
        if any(_proposed(_rule_track(plan, a["title"])) for a in rules):
            print(f"Use Composio {mail['service']} account {mail['account']} once per approved rule for a verified "
                  "opening on the listed board with the approved title and location. This replaces the form. "
                  "No follow-up.")
            if "resume_library" in plan["tracks"][0]:
                print("Regenerate Resume.docx locally from one approved source selected for the opening. "
                      "Email attachments use CV.docx. Original files and filenames stay local.")
            else:
                print("Tailored tracks may send the pinned CV or a version tailored locally to the posting. "
                      "Other tracks send the pinned CV. Only one CV is attached. Saved letters stay local.")
            if any(a["body"] == _LETTER for a in rules):
                print("Only a body of {{cover_letter}} authorizes a generated plain-text cover letter "
                      "in the email body. Other bodies and all subjects stay exactly as approved.")
            else:
                print("Send each exact approved subject and body. No generated cover letter.")
        else:
            print(f"Use Composio {mail['service']} account {mail['account']} to send each exact message and "
                  "matching pinned CV once, for any verified opening on the listed board with the approved title "
                  "and location. This replaces the form. No letter or follow-up.")
        if kind == "cold":
            print("These are speculative pitches without an employer request for email applications.")
        else:
            print("The employer must explicitly request the CV at the approved address.")
        if any(a["provider"] == "workday" for a in rules):
            print("This includes checking public job pages on Workday tenant sites for this search.")
        ask(prompt)


def for_track(plan, track):
    rules = {(a["provider"], a["company"]): a for a in plan.get("email_applications", ())
             if a["title"] == track["title"]}
    if rules and ("auto_profile" in track or "resume_library" in track
                  or "resume_library" in plan["tracks"][0]) and not _bound(plan, track):
        return {}
    return rules


def report_track(track):
    """Keep version fingerprints, omitting names that could identify the applicant."""
    public = track.copy()
    public.pop("auto_profile", None)
    public.pop("resume_library", None)
    for field in ("cv", "letter"):
        if track[field]:
            public[field] = dict(track[field], path=field.upper())
    return public


# Accept one simple standalone CV request. Examine everything else for competing
# directions, including those in another sentence. Never extract a destination.
_REQUEST = (r"(?:^|(?<=[.!?]) )(?:(?:how )?to apply[:,]? )?(?:please )?"
            r"(?:(?P<letter>email your cv and a cover letter in the email body)|"
            r"(?:e-?mail|send|submit) (?:(?:a|your) )?(?:cv|r[ée]sum[ée]|curriculum vitae)) "
            r"to {address}(?:[.!](?= |$)|$)")
_OTHER = re.compile(
    r"[@?]|https?://|www\.|\b(?:apply|applying|applications?|submi\w*|forms?|online|portal|website|"
    r"careers? (?:site|page)|click|register|sign up|log ?in|upload\w*|attach\w*|send\w*|"
    r"e[ -]?mails?\w*|mail\w*|contact\w*|reach(?:ing)? out|messages?|inquir\w*|enquir\w*|"
    r"calls?|solicit\w*|unsolicited|approach\w*|outreach|correspondence|shortlisted|recruiters?|"
    r"cold|pitch(?:es|ing)?|dms?|canvass\w*|direct (?:approaches|communications?)|"
    r"cvs?|r[ée]sum[ée]s?|curriculum vitae|letters?|cover[ -]?letter\w*|portfolios?|"
    r"samples?|documents?|references?|referees?|transcripts?|certificates?|videos?|essays?|links?|"
    r"pdf|docx?|format|filenames?|subject\w*|body|quote|mention|indicate|state your|"
    r"include\w*|provide\w*|enclose\w*|specify|describe|explain|tell us|write|"
    r"answer\w*|questions?|responses?|assessments?|tests?|challenges?|assignments?|"
    r"salary expectations?|availability|instructions?|consent|terms|agree\w*|"
    r"please|add|notes?|use (?:the|this|our|code)|start (?:your|with)|respond|reply|"
    r"put|share|exercises?|writing tasks?|screening|referrals?|motivation|"
    r"only|exclusively|forbidden|prohibited|discouraged|disqualif\w*|do not|don['’]t|"
    r"never|avoid|refrain|ignore|disregard|example|if asked)\b", re.I)


def _instructions(description, action, track):
    if type(description) is not str or not 1 <= len(description) <= 100000:
        return False
    text = " ".join(description.split())
    if not text or apply._DECLARATION.search(text):
        return False
    if action["kind"] == "application":
        request = _REQUEST.format(address=re.escape(action["to"]))
        match = re.search(request, text, flags=re.I | re.ASCII)
        if not match or (match["letter"] and not (_tailored(track) and action["body"] == _LETTER)):
            return False
        text = text[:match.start()] + " " + text[match.end():]
    return action["kind"] in _KINDS and not _OTHER.search(text)


def _matches_title(title, track):
    if _tailored(track):
        return title == track["title"]
    return title.casefold() == track["title"].casefold()


def _ready(action, decision, screen, parsing):
    return (decision["status"] == "open" and decision["fit"] == "strong"
            and decision["constraints"] == "clear" and decision.get("priority") != "skip"
            and decision["route"] == ("email" if action["kind"] == "application" else "form")
            and screen["ready"] is True and not screen["gaps"]
            and parsing["status"] in ("ready", "review") and not parsing.get("missing"))


def prepare(rules, track, jobs, rows, evidence):
    """Keep private rules out of report rows. A matching rule owns even a refused route."""
    if not rules:
        return {}
    descriptions = {url: body for body, url in evidence}
    approved = {}
    for job, row in zip(jobs, rows, strict=True):
        try:
            info = apply._target(job["url"], False)
            action = rules.get((info["provider"], platforms.board(info)))
        except ValueError:
            continue
        if not action or row["status"] == "skipped":
            continue
        row["approach"] = _KINDS[action["kind"]]
        if (row["status"] not in ("recommended", "manual")
                or job["provider"] != info["provider"] or info["url"] != job["url"]
                or ("auto_profile" in track and action["title"] != track["title"])
                or not _matches_title(job["title"], track) or job["location"] != track["location"]
                or row["ats"]["status"] not in ("ready", "review")
                or not _ready(action, job["decision"], job["suitability"], job["ats"])
                or not _instructions(descriptions.get(job["url"]), action, track)):
            row.update(status="held", next_step=_HELD)
            continue
        row.update(status="recommended", next_step="Recheck the posting and approved email route before sending.")
        approved[job["url"]] = action
    return approved


def _eligible(action, job, text, attachment, *, selected=False):
    # A ready file assessment checks the selected DOCX against its extracted text.
    # The original pin retains its existing review allowance.
    parsing = ats.assess(text, job.description, attachment=attachment)
    if selected and parsing["status"] != "ready":
        return False
    decision = priority.evaluate(fit.profile(text), job.title, job.description, provider=action["provider"],
                                 status="open", location=job.location)
    if action["provider"] == "workday":
        platforms.verified_workday(decision, job.description)
    return _ready(action, decision, suitability.assess(text, job.title, job.description), parsing)


def _selected(package, action, job, text, attachment, *, library=None):
    description = package.description
    if (type(description) is not str or not 0 < len(description) <= ats._MAX_POSTING or not description.strip()
            or package.variant not in ("original", "tailored")
            or type(package.ats) is not dict or package.ats["status"] != "ready" or package.ats.get("missing")
            or type(package.suitability) is not dict or package.suitability["ready"] is not True
            or package.suitability.get("gaps")):
        raise ValueError
    selected, file = package.text, package.attachment
    if type(selected) is not str or type(file) is not dict or file.keys() != {"name", "mimeType", "buffer"}:
        raise ValueError
    file = file.copy()
    name = file["name"]
    if (type(name) is not str or not 0 < len(name) <= 255 or not name.isprintable()
            or re.search(r'[/\\"<>:|?*]', name) or type(file["mimeType"]) is not str
            or file["mimeType"] != apply._TYPES.get(Path(name).suffix.lower())):
        raise ValueError
    if library is not None:
        if (package.variant != "tailored" or file["name"] != "Resume.docx"
                or file["mimeType"] != apply._TYPES[".docx"] or type(file["buffer"]) is not bytes
                or not 0 < len(file["buffer"]) <= resume._MAX_FILE):
            raise ValueError
        digest = sha256(file["buffer"]).hexdigest()
        if any(pin["sha256"] == digest for pin in library["files"]):
            raise ValueError
    if (type(file["buffer"]) is not bytes
            or (package.variant == "original" and (selected != text or file["buffer"] != attachment["buffer"]))
            or not _eligible(action, job, selected, file, selected=True)):
        raise ValueError
    body = action["body"]
    if body == _LETTER:
        body = package.body
        if type(body) is not str or not 1 <= len(body) <= 65536 or not body.strip() or _LETTER in body:
            raise ValueError
    return description, body, file


def send(row, info, action, plan, track, text, attachment, *, active, guard, folder, ticket, due, package=None):
    """Recheck the public vacancy. Serialize the final pin check, journal claim and exchange with stop."""
    from . import plans

    authorized = False
    history = reservation = None

    def bound():
        return (_bound(plan, track) and action in plan["email_applications"]
                and action["title"] == track["title"] and action["provider"] == info["provider"]
                and action["company"] == platforms.board(info) and info["url"] == row["url"])

    def pinned():
        plans._check_resumes(track)
        return plans.read_cv(track) == (text, attachment)

    def preflight_hold():
        # Only a public refusal before entering delivery can release a mail ticket.
        ledger.check(apply._folder(), row["url"])
        if (active() is True and engine.pending(folder, ticket, recipient=action["to"]) is True
                and bound() and pinned() and time.time() < due):
            return engine.PreflightHold(_HELD)
        return "held", _HELD

    @contextmanager
    def authorize():
        nonlocal authorized, history, reservation
        if info["provider"] == "greenhouse" and (active() is not True or apply._verified(info) != job):
            yield False
            return
        with guard() as enabled:
            if (enabled is not True or engine.pending(folder, ticket, recipient=action["to"]) is not True
                    or not bound() or not pinned() or time.time() >= due):
                yield False
                return
            provider, number, company = ledger.identity(row["url"])
            key = company + ":" + number if provider == "workday" else number
            history = apply._folder()
            claim, reservation = ledger.reserve(history, job.url, mode="auto", days=plan["days"], with_row=True)
            authorized = claim == provider + ":" + key and time.time() < due
            yield authorized

    def recheck():
        # plans.dispatch still holds the settings lock. active() would try to acquire it again.
        nonlocal authorized
        if not authorized:
            return False
        authorized = False
        authorized = (engine.pending(folder, ticket, recipient=action["to"]) is True
                      and ledger.reserved(history, job.url, None, reservation, email=True) is True
                      and bound() and pinned()
                      and ("auto_profile" not in track
                           or plans._load_profile_grant(track["auto_profile"]) == track["auto_profile"])
                      and time.time() < due)
        return authorized

    try:
        if (not bound() or ("tailor" in track and not _tailored(track))
                or _tailored(track) != (package is not None)):
            return "held", _HELD
        if package is not None:
            _check_message(action, True)
        if active() is not True or engine.pending(folder, ticket, recipient=action["to"]) is not True:
            return "held", _HELD
        try:
            job = apply._verified(info)
        except approval._PUBLIC_ERRORS as exc:
            approval._propagate_interrupt(exc)
            job = None
        if (job is None or job.url != row["url"] or job.title != row["title"] or job.location != row["location"]
                or not _matches_title(job.title, track)
                or job.location != track["location"] or not _instructions(job.description, action, track)
                or not _eligible(action, job, text, attachment)):
            return preflight_hold()
        body, cv = action["body"], attachment
        if package is not None:
            description, body, cv = _selected(package, action, job, text, attachment,
                                              library=track.get("resume_library"))
            if description != job.description:
                return preflight_hold()
        if active() is not True:
            return "held", _HELD
        mail = plan["mail"]
        sent = delivery.email_application(mail["account"], mail["service"], action["to"], action["subject"],
                                          body, cv, guard=authorize, recheck=recheck)
        if authorized and sent is True:
            return "sent", "Mail service reported the CV email sent. Employer receipt remains unconfirmed."
    except Exception as exc:
        approval._propagate_interrupt(exc)
    return ("uncertain", _UNKNOWN) if authorized else ("held", _HELD)
