"""Explicitly enrolled local runner. No external writes from ordinary search or MCP."""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from tempfile import NamedTemporaryFile
import time

from . import (apply, approval, ats, boards, companies, engine, fit, hunt, ledger, mailapply, pay, plans,
               platforms, preparation, priority, profiles, reports, research_sources, resume, routing, storage,
               suitability)

_NO_CONTACT = re.compile(
    r"\b(?:no|do not|don['’]t|refrain from|without|avoid|not accept|discourage|prohibit)"
    r".{0,160}(?:e-?mail|contact|inquir|calls?|outreach|solicit|reach(?:ing)? out|messages?)"
    r"|(?:e-?mail|contact|inquiries|calls?|outreach|solicitation|messages?).{0,160}"
    r"(?:prohibited|not |discouraged|unwelcome|ignored|disqualif|reject|unanswered)"
    r"|\b(?:no (?:direct )?enquir|unsolicited|only shortlisted|do not reach out)"
    r"|\b(?:only|exclusively) (?:via|through|using|on)\b"
    r"|\b(?:apply|applications?|applying|submit|submission|website|portal|online|careers page|form)"
    r"\b.{0,240}\b(?:only|exclusively)\b"
    r"|\b(?:only|exclusively)\b.{0,240}\b(?:apply|accept|submit|website|portal|online|form|applications?)\b",
    re.I)
_UNKNOWN = "Check the employer portal or Sent before taking any further action. Never retry automatically."
_LETTER_BODY = "{{cover_letter}}"


def _blank(mode):
    return dict(run_id=secrets.token_hex(12), checked_at=datetime.now(timezone.utc).isoformat(),
                mode=mode, jobs=[], errors=[], coverage={}, recommendations=[])


def _row(job, track, file_check=None):
    decision = job["decision"]
    step = job["application"]
    skip = step["mode"] == "stop" or decision.get("priority") == "skip"
    tailored = track.get("tailor") == plans.TAILOR
    letter = plans.version(track["letter"]) if track["letter"] else "No saved letter"
    row = dict(title=job["title"], company=job["company"], url=job["url"], location=job["location"],
               status="skipped" if skip else "manual", fit=decision["fit"], effort=decision["effort"],
               approach=decision.get("approach", decision["route"]), reason=decision["fit_reason"],
               next_step=step["instructions"], cv=plans.version(track["cv"]), letter="None" if tailored else letter)
    if decision.get("minutes"):
        row["effort"] += f" ({decision['minutes']} min)"
    if skip:
        row["next_step"] = decision["next_step"]
    elif job["location"] != track["location"] and track["location"]:
        row["reason"] = "Location differs from the approved target."
    elif (job["provider"] in platforms.BROWSER and step["mode"] == "assisted"
          and decision["status"] == "open" and decision["fit"] == "strong"
          and decision["constraints"] == "clear" and decision["route"] == "form"
          and job["title"].casefold() == track["title"].casefold()):
        name = platforms.BROWSER[job["provider"]]
        row.update(status="recommended", next_step=f"Check the {name} form for automatic eligibility."
                   + ("" if tailored else " CV only."))
    if row["status"] == "manual":
        row["next_step"] += " Review the listed CV and include a letter only if requested."
    if job["url"].startswith("https://himalayas.app/"):
        row["approach"] = reports.HIMALAYAS
    check, parse = job["suitability"], job["ats"]
    if file_check and file_check["status"] != "ready" and not (tailored and parse["status"] == "blocked"):
        parse = dict(parse, status=file_check["status"], fixes=file_check["fixes"] + parse["fixes"])
    row.update(suitability=check, ats=parse)
    row["fit"] += " / " + check["outlook"]
    row["reason"] = "ATS " + parse["status"] + ". " + check["explanation"]
    if not skip:
        issues = [g for g in check["gaps"] if g["blocking"]]
        if row["status"] == "recommended" and (not check["ready"] or issues or parse["status"] == "blocked"):
            row["status"] = "held"
            row["next_step"] = "Review and approve a corrected CV before automatic submission."
        if issues:
            row["next_step"] = issues[0]["requirement"] + ". " + issues[0]["action"] + " " + row["next_step"]
        if parse["status"] == "blocked":
            row["next_step"] = " ".join(parse["fixes"][:2]) + " " + row["next_step"]
    return row


def _outreach(row, info, action, mail, text, active, guard):
    if info["provider"] != "lever" or active() is not True:
        return "held", "Authorization ended."
    try:
        job = apply._verified(info)
    except (boards.BoardError, OSError, ValueError) as error:
        approval._propagate_interrupt(error)
        return engine.PreflightHold("Could not verify the current public posting.")
    try:
        decision = priority.evaluate(fit.profile(text), job.title, job.description, provider="lever",
                                     status="open", location=job.location)
        # Scope restrictions to their own sentence. Keep dots inside URLs intact.
        sentences = re.split(r"(?<=[.!?])\s+", " ".join(job.description.split()))
        if (job.title != row["title"] or job.location != row["location"] or job.url != row["url"]
                or not job.description.strip() or any(_NO_CONTACT.search(s) for s in sentences)
                or not suitability.assess(text, job.title, job.description)["ready"]
                or decision["fit"] != "strong" or decision["status"] != "open"
                or decision["constraints"] != "clear" or decision["route"] != "form"):
            return engine.PreflightHold("Check the current listing and its contact instructions.")
        ledger.check(apply._folder(), job.url)
        if active() is not True:
            return "held", "Authorization ended."
    except (ledger.Blocked, ValueError, OSError) as error:
        approval._propagate_interrupt(error)
        return "held", "Could not verify the posting or history."
    if reports.email(mail["account"], mail["service"], action["to"], action["subject"], action["body"],
                     guard=guard):
        return "sent", "Mail service confirmed outreach. No application was submitted."
    return "uncertain", _UNKNOWN


def _verified_postings(jobs, evidence):
    """Only unique, open board postings from this bounded discovery pass."""
    if len(jobs) > 50 or len(evidence) > 50:
        return
    counts = Counter(job["url"] for job in jobs)
    postings = ((body if type(body) is str else "", url) for body, url in evidence)
    for job, body, account in companies.verified(jobs, postings):
        if counts[job["url"]] == 1:
            yield job, body, account


def _catalog(expected):
    from . import profile_library

    if type(expected) is not dict:
        raise ValueError
    catalog = profile_library.load(expected)
    if catalog.grant != expected:
        raise ValueError
    return catalog


def _inventory(as_json):
    from . import profile_library

    catalog = profile_library.load()
    summary = dict(count=catalog.grant["count"], families=catalog.grant["families"],
                   profiles=[dict(key=p.key, families=list(p.families)) for p in catalog.profiles])
    if as_json:
        print(json.dumps(summary))
    else:
        print(f"Profiles | {summary['count']}")
        print("Search families | " + ", ".join(summary["families"]))
        for item in summary["profiles"]:
            print(item["key"] + " | " + ", ".join(item["families"]))
    return 0


def _resumes(root, as_json):
    from . import resume_library

    pool = resume_library.scan(root)
    if as_json:
        items = [dict(key=e.key, sha256=e.pin["sha256"]) for e in pool.entries]
        print(json.dumps(dict(count=len(items), skipped=pool.skipped, resumes=items)))
    else:
        print(f"Resumes | {len(pool.entries)} | Skipped | {pool.skipped}")
        for entry in pool.entries:
            relative = Path(entry.pin["path"]).relative_to(pool.grant["root"])
            print(entry.key + " | " + json.dumps(str(relative)))
    return 0


def _resume_pool(track):
    from . import resume_library

    try:
        grant = track["resume_library"]
        pool = resume_library.load(grant)
        if (pool.grant != grant or not pool.entries or track["cv"] != pool.entries[0].pin
                or [entry.pin for entry in pool.entries] != grant["files"]
                or any(e.key != f"R{i:03}" for i, e in enumerate(pool.entries, 1))):
            raise ValueError
        return pool
    except Exception as error:
        approval._propagate_interrupt(error)
        raise ValueError("Check the resume library and reapprove changes in setup.") from None


def _resume_choice(pool, match, job, body):
    from . import resume_choice

    choice = resume_choice.choose(pool, match, job, body)
    if choice is None or choice.entry not in pool.entries:
        raise ValueError
    summary = choice.summary
    if (type(summary) is not dict or summary.keys() != {"key", "duties", "skills", "signals"}
            or summary["key"] != choice.entry.key
            or any(type(summary[k]) is not int or summary[k] < 0 for k in ("duties", "skills", "signals"))
            or choice.file_check["status"] not in ("ready", "review", "blocked")
            or any(choice.job[k] != job[k] for k in ("url", "provider", "company", "title", "location"))
            or choice.job["decision"]["status"] != "open"
            or (job["decision"]["constraints"] != "clear" and choice.job["decision"]["constraints"] == "clear")):
        raise ValueError
    return choice


def _guest_screen(row, text, body):
    """Recheck a document-only hold without treating an upload as a qualification."""
    check = row["suitability"]
    if (row["status"] != "held" or row["ats"]["status"] not in ("ready", "review")
            or check["ready"] is not False):
        return None
    blockers = [(gap["kind"], gap["requirement"]) for gap in check["gaps"] if gap["blocking"]]
    if blockers != [suitability._REVIEW] or set(preparation._directions(body)) != {"required"}:
        return None
    remaining = apply._without_letter_request(body)
    if remaining == body:
        return None
    screen = suitability.assess(text, row["title"], remaining)
    if screen["ready"] is True and not any(gap["blocking"] for gap in screen["gaps"]):
        return screen
    return None


def _listing_rows(jobs, display, file_check, *, automatic):
    """Keep malformed listings visible without feeding them to matching or dispatch."""
    valid, rows, rejected, excluded = [], [], {}, set()
    for index, job in enumerate(jobs):
        try:
            if (not boards._link(job["url"]) or type(job["provider"]) is not str
                    or any(type(job[k]) is not str or len(job[k]) > 500 or not job[k].isprintable()
                           for k in ("title", "company", "location"))
                    or job["decision"]["status"] not in ("open", "unverified", "closed")
                    or job["decision"]["constraints"] not in ("clear", "check", "conflict")
                    or type(job["suitability"]["gaps"]) is not list):
                raise ValueError
            if display is None:
                # A resume library's discovery seed cannot make a recommendation.
                row = dict(title=job["title"], company=job["company"], url=job["url"], location=job["location"],
                           status="held", cv="None", letter="None", fit="Not assessed", effort="", approach="",
                           reason="No verified resume selection.",
                           next_step="Review the posting, profile and approved resumes locally.")
            else:
                target = dict(display, title=job["title"]) if automatic else display
                row = _row(job, target, file_check)
                if any(type(row[k]) is not str for k in ("fit", "effort", "approach", "reason", "next_step")):
                    raise ValueError
        except (AttributeError, KeyError, IndexError, TypeError, ValueError) as error:
            approval._propagate_interrupt(error)
            # Removing a bad duplicate must not make its evidence unique.
            if type(job) is dict and type(job.get("url")) is str:
                excluded.add(job["url"])
            rejected[index] = dict(status="held", title="Unverified listing", company="", location="", url="",
                                   reason="Could not read this listing.", next_step="Check the source manually.")
            continue
        valid.append(job)
        rows.append(row)
    return valid, rows, rejected, excluded


def _profile_rows(jobs, rows, evidence, catalog, plan, track, text, file_check, enrolled, *, pool=None, selected=None):
    """Bind each verified URL to its own role and proof. Only counts go in the report."""
    from . import profile_match

    registered = {p.key: p.families for p in catalog.profiles}
    postings = {job["url"]: (body, account) for job, body, account in _verified_postings(jobs, evidence)}
    matches, descriptions, emails, required_letters = {}, {}, {}, set()
    if selected is None:
        selected = {}
    ranks = {}
    for job, row in zip(jobs, rows, strict=True):
        title, url, provider = job["title"], job["url"], job["provider"]
        local = dict(track, title=title)
        if pool is None:
            display = mailapply.report_track(local)
            source_text, source_check = text, file_check
        try:
            body, account = postings[url]
            match = profile_match.choose(catalog, title, body)
            if (match is None or resume.resolve_title(title) != (match.family,)
                    or match.family not in catalog.grant["families"]
                    or match.family not in registered.get(match.key, ())):
                raise ValueError
            summary = dict(key=match.key, family=match.family, duties=len(match.duties),
                           skills=len(match.skills), signals=len(match.signals))
            if pool is not None:
                choice = _resume_choice(pool, match, job, body)
                entry, job = choice.entry, choice.job
                source_text, source_check = entry.text, choice.file_check
                local["cv"] = entry.pin
                display = mailapply.report_track(local)
                decision = {"priority": "check_fit", **job["decision"]}
                ranks[url] = (priority.key(decision), -job.get("score", 0), url)
                row.update(_row(job, display, source_check), resume_match=choice.summary.copy())
                selected[url], descriptions[url] = entry, body
            rules = mailapply.for_track(plan, local)
            route = (provider, account)
            if pool is not None and route not in rules and any(
                    (rule["provider"], rule["company"], rule["title"]) == (provider, account, title)
                    for rule in plan.get("email_applications", ())):
                # A refused binding cannot release an enrolled email destination to a form.
                raise ValueError
            if provider != "lever" and provider in enrolled and route not in rules:
                screen = _guest_screen(row, source_text, body)
                if screen is not None:
                    row.update(_row(dict(job, suitability=screen), display, source_check))
                    required_letters.add(url)
            row["profile_match"] = summary
            approved = mailapply.prepare(rules, local, [job], [row], [(body, url)])
            if route in rules:
                # A refused email must never fall through to a form.
                if approved.get(url) != rules[route]:
                    if row["status"] != "skipped":
                        row.update(status="held", next_step="Review the approved email route.")
                    continue
                emails[url] = rules[route]
            matches[url] = local, match
            descriptions[url] = body
        except Exception as error:
            approval._propagate_interrupt(error)
            if pool is not None:
                row.update(status="held", next_step="Review the posting, profile and approved resumes locally.")
            elif row["status"] == "recommended":
                row.update(status="held", next_step="Review the verified posting and profile match locally.")
    if pool is not None:
        rows.sort(key=lambda row: (row["url"] not in ranks, ranks.get(row["url"])))
    return rows, matches, descriptions, emails, required_letters


def _document(file, *, original=None):
    if (type(file) is not dict or file.keys() != {"name", "mimeType", "buffer"}
            or type(file["buffer"]) is not bytes or not 0 < len(file["buffer"]) <= resume._MAX_FILE
            or type(file["name"]) is not str or not file["name"].isprintable()
            or not 1 <= len(file["name"]) <= 255 or re.search(r'[/\\"<>:|?*]', file["name"])):
        raise ValueError
    suffix = Path(file["name"]).suffix.lower()
    if original is not None:
        if file["buffer"] != original["buffer"] or file["mimeType"] != original["mimeType"]:
            raise ValueError
    elif suffix != ".docx":
        raise ValueError
    if suffix not in apply._TYPES or file["mimeType"] != apply._TYPES[suffix]:
        raise ValueError


def _select(row, text, attachment, track, profile, descriptions, email, *, screen_requires_letter, guest_form):
    from . import tailor

    if (track.get("tailor") != plans.TAILOR or row["title"].casefold() != track["title"].casefold()
            or row["location"] != track["location"] or row["ats"]["status"] not in ("ready", "review")
            or row["suitability"]["ready"] is not True):
        raise ValueError
    body = descriptions[row["url"]]
    packet = tailor.select(text, attachment, track, profile, body)
    letter_required = getattr(packet, "letter_required", False)
    if (type(letter_required) is not bool or packet.description != body
            or packet.variant not in ("original", "tailored")
            or type(packet.text) is not str or not 0 < len(packet.text) <= resume._MAX_TEXT
            or not packet.text.strip() or type(packet.ats) is not dict or type(packet.suitability) is not dict
            or packet.ats["status"] != "ready"
            or packet.suitability["ready"] is not True or packet.ats.get("missing")
            or any(gap["blocking"] for gap in packet.suitability.get("gaps", ()))
            or (email and packet.suitability.get("gaps"))):
        raise ValueError
    original = packet.variant == "original"
    if original and packet.text != text:
        raise ValueError
    _document(packet.attachment, original=attachment if original else None)
    required = screen_requires_letter or letter_required
    if required or packet.letter is not None:
        _document(packet.letter)
    if "resume_library" in track:
        digest = sha256(packet.attachment["buffer"]).hexdigest()
        if (original or packet.attachment["name"] != "Resume.docx"
                or packet.attachment["buffer"] == attachment["buffer"]
                or any(pin["sha256"] == digest for pin in track["resume_library"]["files"])
                or (packet.letter is not None and packet.letter["name"] != "Cover Letter.docx")):
            raise ValueError
    if email and email["body"] == _LETTER_BODY:
        if type(packet.body) is not str or not 0 < len(packet.body) <= resume._MAX_TEXT or not packet.body.strip():
            raise ValueError
    elif required and not guest_form:
        raise ValueError
    return packet


def _version(label, data):
    return plans.version(dict(path=label, sha256=sha256(data).hexdigest()))


def _actions(report, plan, base, text, attachment, active, guard, *, emails, profile=None, descriptions=None,
             required_letters=(), matches=None, selected=None):
    approved = base
    library = "resume_library" in base
    if library and ("auto_profile" not in base or plan["outreach"]):
        raise ValueError

    def pinned():
        try:
            if library:
                from . import resume_library

                grant = base["resume_library"]
                if (approved["cv"] != entry.pin or approved["cv"] not in grant["files"]
                        or resume_library.check(grant) is not None):
                    return False
            if plans.read_cv(approved) != (text, attachment):
                return False
            if "auto_profile" in base:
                _catalog(base["auto_profile"])
            return True
        except (ValueError, OSError, ImportError) as error:
            approval._propagate_interrupt(error)
            return False

    def current():
        return pinned() and active() is True

    @contextmanager
    def pinned_guard():
        with guard() as enabled:
            yield enabled is True and pinned() and time.time() < report["next_check"]

    used = False
    seen = set()
    enrolled = platforms.enrollment(plan.get("platforms", ["lever"])) if plan["apply"] else []
    for row in report["jobs"]:
        if row["status"] != "recommended":
            continue
        track = base
        if "auto_profile" in base:
            if not matches or row["url"] not in matches or base.get("tailor") != plans.TAILOR:
                continue
            track, match = matches[row["url"]]
        email = emails.get(row["url"])
        try:
            info = apply._target(row["url"], False)
            provider = info["provider"]
            slug = platforms.board(info)
            if (info["url"] != row["url"] or (not email and provider != "workable" and slug != row["company"])
                    or row["title"].casefold() != track["title"].casefold()
                    or (track["location"] and row["location"] != track["location"])):
                raise ValueError
            # Match the journal's job identity even after releasing a pacing ticket.
            source, number, company = ledger.identity(row["url"])
            key = (source, number, company if source == "workday" else None)
            if not used and key in seen:
                row.update(status="held", reason="Already screened this posting in this pass.",
                           next_step="Review the first listing for this opening.")
                continue
            seen.add(key)
            ledger.check(apply._folder(), row["url"])
        except storage.UpgradeRequired:
            raise
        except (ValueError, ledger.Blocked) as error:
            approval._propagate_interrupt(error)
            row.update(status="held", reason="Check the application history, company cooldown or job link.",
                       next_step="Check local records before proceeding.")
            if error.args == (ledger._UNAVAILABLE,):
                raise engine.Blocked from None
            continue
        action = next((a for a in plan["outreach"] if provider == "lever" and a["company"] == slug
                       and a["title"] == track["title"]), None)
        if not email and not action and provider not in enrolled:
            continue
        if email:
            kind, recipient, scope = "email_application", email["to"], [email["provider"]]
        elif action:
            kind, recipient, scope = "outreach", action["to"], None
            row["approach"] = "Approved email only"
        else:
            kind, recipient, scope = "application", "", enrolled
            row["approach"] = f"Automatic {platforms.BROWSER[provider]} application"
        if used or active() is not True:
            used = True
            row.update(status="deferred", next_step="Recheck on a later authorized run.")
            continue
        packet = None
        if library or ("tailor" in track and kind != "outreach"):
            try:
                proof = profile
                if library:
                    entry = selected[row["url"]]
                    if (entry.pin not in base["resume_library"]["files"]
                            or track != dict(base, title=row["title"], cv=entry.pin)):
                        raise ValueError
                    approved, text, attachment = track, entry.text, entry.attachment
                if "auto_profile" in base:
                    from . import profile_match
                    proof = profile_match.focus(text, track["title"], match)
                packet = _select(row, text, attachment, track, proof, descriptions, email,
                                 screen_requires_letter=row["url"] in required_letters,
                                 guest_form=kind == "application" and provider != "lever")
                if not current():
                    used = True
                    raise ValueError
            except Exception as error:
                approval._propagate_interrupt(error)
                row.update(status="held", reason="Could not verify the selected documents and final ATS readiness.",
                           next_step="Review the verified posting, approved documents and tailoring settings.")
                continue
        folder = plans.root() / "pacing"
        try:
            ticket = engine.reserve(folder, kind, row["url"], slug, recipient=recipient,
                                    hours=plan["hours"], days=plan["days"], platforms=scope)
        except engine.Blocked as error:
            approval._propagate_interrupt(error)
            reason = "The local action limit blocked this attempt."
            if not library and error.args in (("Company cooldown.",),
                                              ("The shared employer cooldown is still active.",)):
                reason = "Company cooldown."
            row.update(status="held", reason=reason, next_step="Review the local history and waiting period.")
            if error.args == (engine._UNAVAILABLE,):
                raise
            continue
        used = True
        interrupted = False
        started = False
        letter = None
        try:
            options = {}
            if packet is not None:
                options["package"] = packet
                label = "Original CV" if packet.variant == "original" else "Tailored CV.docx"
                # Keep the original fit assessment. Only the final ATS status and
                # document fingerprints belong in the report, never packet details.
                row.update(cv=_version(label, packet.attachment["buffer"]), selected_documents=True,
                           ats=dict(status=packet.ats["status"], fixes=[]))
            if packet is not None and not current():
                result = "held", "Authorization or the approved documents changed."
            elif email:
                if packet is not None and email["body"] == _LETTER_BODY:
                    letter = _version("Cover letter.txt", packet.body.encode())

                @contextmanager
                def exchange():
                    nonlocal started
                    started = True
                    with (pinned_guard() if packet is not None else guard()) as enabled:
                        yield enabled

                result = mailapply.send(row, info, email, plan, track, text, attachment,
                                        active=current if packet is not None else active, guard=exchange,
                                        folder=folder, ticket=ticket, due=report["next_check"], **options)
            elif action:
                result = _outreach(row, info, action, plan["mail"], text, active, guard)
            else:
                contacts = track["contacts"].copy()
                allowed = active
                dispatch = None
                if provider == "lever":
                    contacts.pop("first_name", None)
                    contacts.pop("last_name", None)
                if provider != "lever" or packet is not None:
                    valid = current if packet is not None else active

                    def allowed(folder=folder, ticket=ticket):
                        return engine.pending(folder, ticket) is True and valid()

                    @contextmanager
                    def dispatch(check, folder=folder, ticket=ticket, due=report["next_check"]):
                        nonlocal started
                        started = True
                        # The guard already owns the plan transaction. Calling
                        # active() here would try to lock it a second time.
                        with guard() as enabled:
                            yield (enabled is True and engine.pending(folder, ticket) is True
                                   and check() is True and (packet is None or pinned()) and time.time() < due)

                selected_text, selected_file = text, attachment
                if packet is not None:
                    selected_text, selected_file = packet.text, packet.attachment

                    def on_letter():
                        nonlocal letter, started
                        started = True
                        letter = _version("Cover letter.docx", packet.letter["buffer"])

                    options["on_letter"] = on_letter
                result = engine.submit(row["url"], selected_text, selected_file, contacts, allowed=allowed,
                                       role=track["title"], location=track["location"], days=plan["days"],
                                       platforms=enrolled, dispatch=dispatch, **options)
            success = "submitted" if kind == "application" else "sent"
            if not isinstance(result, tuple):
                raise ValueError
            status, reason = result
            if (type(status) is not str or status not in (success, "held", "uncertain")
                    or type(reason) is not str or len(reason) > 500 or not reason.isprintable()
                    or (type(result) is engine.PreflightHold and (started or status != "held"))):
                raise ValueError
        except (Exception, KeyboardInterrupt) as error:
            result = None
            status, reason = "uncertain", _UNKNOWN
            try:
                approval._propagate_interrupt(error)
            except KeyboardInterrupt:
                interrupted = True
        # Record the observed outcome before the interruptible pacing commit.
        if status in ("held", "uncertain"):
            row["hold_kind"] = "review"
        if letter and status in ("submitted", "sent", "uncertain"):
            row["letter"] = letter
        row.update(status=status, reason=reason + " ATS " + row["ats"]["status"] + ".", next_step={
            "submitted": ("Keep the receipt for the CV, cover letter and approved contact fields." if letter else
                          "Keep the receipt. Only the CV and approved contact fields were submitted."),
            "sent": ("Check Sent and wait for employer confirmation. Do not resubmit." if email else
                     "Check Sent. The employer may still require a separate application."),
            "held": "Review the posting and local records yourself. This attempt will not repeat.",
            "uncertain": _UNKNOWN,
        }[status])
        try:
            if type(result) is engine.PreflightHold and active() is True:
                # Keep revocation serialized with the release. Never call active()
                # while the plan lock is held.
                released = False
                with pinned_guard() as enabled:
                    if enabled:
                        if engine.release_preflight(folder, ticket, result) is not None:
                            raise engine.Blocked
                        released = True
                if released:
                    row.update(hold_kind="recheck", next_step="Recheck this posting on a later authorized run.")
                    used = False
                    continue
            engine.finish(folder, ticket, status)
        except (engine.Blocked, OSError, ValueError, sqlite3.Error) as error:
            approval._propagate_interrupt(error)
            report["errors"].append("Could not finalize the local action log. Check history before continuing.")
            if not interrupted:
                raise engine.Blocked from None
        if interrupted:
            raise KeyboardInterrupt


def _save(folder, report):
    target = folder / (report["run_id"] + ".json")
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as file:
        json.dump(report, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, target)


def _deliver(report, token, plan, active, *, local_only=False):
    folder = plans.private(plans.root() / "reports")
    _save(folder, report)
    plans.remember(token, report["run_id"])
    for extension in plan["files"]:
        try:
            reports.export(report, folder / (report["run_id"] + "." + extension))
        except (ValueError, OSError):
            report["errors"].append(f"Could not export {extension}. The JSON report is saved.")
    if local_only:
        _save(folder, report)
        return

    def guard():
        return plans.dispatch(token, plan, report["next_check"])

    mail = plan["mail"]
    if mail and mail.get("report_to"):
        if not active() or not reports.email(mail["account"], mail["service"], mail["report_to"],
                                             "JobHawk run " + report["run_id"],
                                             reports.render(report, local=False), guard=guard):
            report["errors"].append("Report email unconfirmed. Check Sent. No automatic retry.")
    if plan["sheet"]:
        if not active() or not reports.sheet(**plan["sheet"], report=report, guard=guard):
            report["errors"].append("Sheet append unconfirmed. Check the tab. No automatic retry.")
    _save(folder, report)


def _coverage(result, providers):
    """Check the discovery source and return coverage and the legacy Exa pause flag."""
    if result.get("source") != ("fallback" if providers is not None else "exa"):
        raise ValueError
    coverage = result.get("coverage")
    if type(coverage) is not dict:
        raise ValueError
    if providers is None:
        # Legacy coverage has one entry per Exa query.
        statuses = {part["status"] for part in coverage.values()}
        return coverage, "rate_limited" in statuses or "ok" not in statuses
    allowed = ("ok", "failed", "rate_limited", "skipped", "empty", "partial")
    if (list(coverage) != providers
            or any(type(part) is not dict or part.get("status") not in allowed for part in coverage.values())):
        raise ValueError
    return coverage, coverage.get("exa", {}).get("status") not in ("ok", "empty", "partial")


def once(expected=None):
    token, plan, slot, due = plans.claim(expected)
    if slot is None:
        report = _blank("waiting")
        report["next_check"] = due
        return report
    # Authorization compares the exact enrolled plan. Keep private pay settings
    # out of the working copies used by research and applications.
    working = dict(plan, tracks=[pay.without_salary(item) for item in plan["tracks"]])
    tracks = plan["tracks"]
    index = slot % len(tracks)
    track = working["tracks"][index]
    catalog = None
    pool = None
    if "resume_library" in track and (
            "auto_profile" not in track or track["letter"] or track.get("queries")
            or plan.get("research") or plan.get("prospects") is not None
            or "research_providers" in plan or "research_grant" in track):
        raise ValueError
    role, rotation = track["search"], len(tracks)
    if "auto_profile" in track:
        if (len(tracks) != 1 or type(slot) is not int or slot < 0 or plan["outreach"]
                or ((plan["apply"] or plan.get("email_applications")) and track.get("tailor") != plans.TAILOR)):
            raise ValueError
        catalog = _catalog(track["auto_profile"])
        families = catalog.grant["families"]
        if (not families or track["title"] != families[0] or role != families[0]
                or any(family not in resume.ROLE_TITLES for family in families)):
            raise ValueError
        rotation = len(families)
        role = families[slot % rotation]
        if "resume_library" in track:
            pool = _resume_pool(track)
            display = None
        else:
            display = mailapply.report_track(track)
        workday_tenants = {r["company"] for r in working.get("email_applications", ()) if r["provider"] == "workday"}
    else:
        rules = mailapply.for_track(working, track)
        display = mailapply.report_track(track) if rules or "tailor" in track else track
        workday_tenants = {company for provider, company in rules if provider == "workday"}
    report = _blank("automatic" if plan["apply"] or plan["outreach"] or plan.get("email_applications") else "review")
    report["next_check"] = due
    report["target"] = role if catalog is not None else track["title"]
    if pool is None:
        report["recommendations"].append("CV | " + plans.version(display["cv"]))
        if track["letter"]:
            report["recommendations"].append("Letter for manual review | " + plans.version(display["letter"]))

    def active():
        return time.time() < due and plans.allowed(token, plan)

    def guard():
        return plans.dispatch(token, plan, due)

    try:
        if pool is None:
            text, attachment = plans.read_cv(track)
        else:
            text, attachment = pool.entries[0].text, None
    except (ValueError, OSError) as error:
        approval._propagate_interrupt(error)
        report["errors"].append("Document changed or unavailable. Review the CV and letter in setup.")
        _deliver(report, token, plan, active)
        raise ValueError("Check the saved report.") from None
    evidence, gaps, verified, emails = [], [], [], {}
    descriptions, required_letters = {}, set()
    matches = None
    selected = {}
    research = {}
    if "research_providers" in plan:
        research = dict(research_providers=plan["research_providers"], unavailable=[])
    if not active():
        raise ValueError
    enrolled = platforms.enrollment(plan.get("platforms", ["lever"])) if plan["apply"] else []
    crawl = hunt.find_spec("crawlee") is not None

    def verify_workday(tenant, url):
        return ("workday" in enrolled or tenant in workday_tenants) and active()

    search = {}
    if "search_providers" in plan:
        search = dict(providers=plan["search_providers"], board_ids=plan["fallback_boards"], active=active)
        if "directory" in plan["search_providers"]:
            search["directory_round"] = slot // rotation
    workday = verify_workday if "workday" in enrolled or workday_tenants else None
    confirmed = () if catalog is not None else profiles.confirmed(track)
    try:
        result = hunt.report(text, role=role, crawl=crawl, limit=50, evidence=evidence, confirmed=confirmed,
                             verify_workday=workday, **search)
        report["coverage"], limited = _coverage(result, plan.get("search_providers"))
        if type(result["jobs"]) is not list or len(result["jobs"]) > 50:
            raise ValueError
        if "directory" in report["coverage"] and "directory" in result:
            report["directory"] = result["directory"]
        if research:
            statuses = {p: part["status"] for p, part in report["coverage"].items()}
            research["unavailable"] = [p for p in research["research_providers"]
                                       if statuses.get(p) in ("failed", "rate_limited")]
            limited = not active() or not any(s in ("ok", "empty", "partial") for s in statuses.values())
        if reports.used_himalayas(report["coverage"]):
            report["attribution"] = reports.HIMALAYAS
        report["errors"].extend(result["errors"])
    except storage.UpgradeRequired:
        raise
    except (boards.BoardError, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        approval._propagate_interrupt(error)
        limited = True
        evidence = []
        report["errors"].append("Could not complete discovery. Check your network and installation.")
    else:
        file_check = ats.assess(text, attachment=attachment) if pool is None else None
        jobs, rows, rejected, excluded = _listing_rows(result["jobs"], display, file_check,
                                                      automatic=catalog is not None)
        if not crawl or len(evidence) > 50:
            evidence = []
        else:
            evidence = [(pair[0] if type(pair[0]) is str else "", pair[1]) for pair in evidence
                        if type(pair) in (tuple, list) and len(pair) == 2 and type(pair[1]) is str
                        and pair[1] not in excluded]
        if catalog is not None:
            rows, matches, descriptions, emails, required_letters = _profile_rows(
                jobs, rows, evidence, catalog, working, track, text, file_check, enrolled,
                pool=pool, selected=selected)
        else:
            if crawl and track.get("tailor") == plans.TAILOR:
                by_url = {row["url"]: row for row in rows}
                for job, body, account in _verified_postings(jobs, evidence):
                    provider, url = job["provider"], job["url"]
                    descriptions[url] = body
                    # A mail rule owns its route even if mail preparation later refuses it.
                    if provider == "lever" or provider not in enrolled or (provider, account) in rules:
                        continue
                    row = by_url[url]
                    screen = _guest_screen(row, text, body)
                    if screen is not None:
                        row.update(_row(dict(job, suitability=screen), display, file_check))
                        required_letters.add(url)
            emails = mailapply.prepare(rules, track, jobs, rows, evidence)
        if crawl:
            verified = jobs
        else:
            for row in rows:
                if row["status"] == "recommended":
                    row.update(status="held", next_step="Restore the crawl extra before automatic actions.")
        if pool is None:
            gaps = [(gap, row["url"]) for row in rows if row["status"] == "held"
                    for gap in row["suitability"]["gaps"] if gap["blocking"]][:8]
            if file_check["fixes"]:
                report["recommendations"].append("ATS check | " + file_check["fixes"][0])
        for position, rejected_row in rejected.items():
            rows.insert(position, rejected_row)
        report["jobs"] = rows
    profile = None
    if pool is None:
        if catalog is not None:
            research["refresh_library"] = False
        profile = profiles.refresh(text, track, active=active, limited=limited, jobs=verified,
                                   prospects=plan.get("prospects"), guard=guard,
                                   postings=evidence, gaps=gaps, errors=report["errors"], **research)
        report["research"] = {kind: profile[kind]["status"] for kind in ("past", "prospective")}
        if catalog is None:
            report["recommendations"].extend(profile["focus"][:1])
        if profile["questions"]:
            report["recommendations"].append("Review possible missing responsibilities locally with profile --review.")
        if profile["confirmed"]:
            report["recommendations"].append("Review your confirmed details for the next CV revision.")
    selection = {}
    if "tailor" in track:
        selection = dict(profile=profile, descriptions=descriptions, required_letters=required_letters)
        if catalog is not None:
            selection["matches"] = matches
        if pool is not None:
            selection["selected"] = selected
    from . import holds

    prior = holds.previous(token)
    holds.defer(report, prior, time.time())
    try:
        _actions(report, working, track, text, attachment, active, guard, emails=emails, **selection)
    except (KeyboardInterrupt, engine.Blocked) as error:
        if isinstance(error, KeyboardInterrupt):
            report["errors"].append("Interrupted. Check the local record before taking another action.")
        elif not report["errors"]:
            report["errors"].append("Could not verify local action history. Check it before continuing.")
        holds.update(report, prior, time.time())
        _deliver(report, token, plan, active, local_only=True)
        raise
    holds.update(report, prior, time.time())
    salary = tracks[index].get("salary", {})
    if pool is None:
        report = dict(report, jobs=pay.annotate(report["jobs"], text, salary, evidence))
    else:
        for row in report["jobs"]:
            url = row["url"]
            if url in selected:
                row.update(pay.annotate([row], selected[url].text, salary, [(descriptions[url], url)])[0])
    _deliver(report, token, plan, active)
    return report


def _latest():
    key = plans.current()[-1]
    if not key or not re.fullmatch("[a-f0-9]{24}", key):
        raise ValueError
    path = plans.private(plans.root() / "reports") / (key + ".json")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16_000_000:
        raise ValueError
    return json.loads(path.read_text(encoding="utf-8"))


def _demo():
    report = _blank("fictional preview")
    report.update(run_id="demo", checked_at="2030-04-12T12:00:00Z",
                  recommendations=["Analyst CV v2 for Paper Museum. Project CV v3 and letter v1 for North Studio."])
    for company, title, status, step in (
        ("Paper Museum", "Systems Analyst", "recommended", "Check the Lever form. Use the analyst CV alone."),
        ("North Studio", "Project Manager", "manual", "Review the budget question and include the requested letter.")
    ):
        report["jobs"].append(dict(company=company, title=title, status=status, location="Remote", fit="strong",
                                   effort="low" if status == "recommended" else "medium", approach="Employer form",
                                   reason="Relevant rollout experience.", next_step=step,
                                   url="https://example.org/jobs/" + status,
                                   cv="Analyst CV v2.pdf" if status == "recommended" else "Project CV v3.pdf",
                                   letter="None" if status == "recommended" else "Project letter v1.docx"))
    return report


def search_arguments(parser, group):
    group.add_argument("--no-exa", action="store_true", help="search Himalayas then the starter boards without Exa")
    group.add_argument("--provider", choices=routing.PROVIDERS, action="append",
                       help="repeat in search order, boards last. SearXNG requires local JSON on port 8080")
    parser.add_argument("--discover-companies", action="store_true",
                        help="search the open jobs directory, Himalayas and starter boards without Exa. "
                             "Select up to 6 matching directory boards locally")


def arguments(commands):
    from .cli import _days

    profile = commands.add_parser("profile", help="build Profile DNA offline", allow_abbrev=False)
    source = profile.add_mutually_exclusive_group(required=True)
    source.add_argument("resume", type=Path, nargs="?")
    source.add_argument("--refresh-saved", metavar="DIRECTORY", type=Path,
                        help="refresh derived fields in a private library of dna.json files at an absolute path")
    profile.add_argument("--dry-run", action="store_true", help="preview saved profile counts without writing")
    profile.add_argument("--auto-refresh", choices=("on", "off"),
                         help="enroll the refreshed files for future profile saves or remove this registration")
    profile.add_argument("--role", action="append", default=[])
    profile.add_argument("--location", help="job location for a local annual salary estimate")
    profile.add_argument("--salary-profile", type=Path, help="private salary preferences in a local JSON file")
    profile.add_argument("--job", type=Path, help="compare a local job description and check ATS readiness")
    profile.add_argument("--draft", type=Path, help="with --review, make a new Word CV with selected details")
    profile.add_argument("--save", action="store_true", help="save or load one private role profile")
    profile.add_argument("--review", action="store_true", help="review and save missing details in a terminal")
    profile.add_argument("--json", action="store_true")
    parser = commands.add_parser("autopilot", help="configure a private local runner", allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    inbox = sub.add_parser("inbox", allow_abbrev=False,
                           help="plan or reconcile local status updates for an authorized mailbox host")
    action = inbox.add_mutually_exclusive_group(required=True)
    action.add_argument("--plan", choices=("gmail", "outlook"), action="append",
                        help="print fixed searches and a private local checklist")
    action.add_argument("--sync", choices=("gmail", "outlook"), action="append",
                        help="read the snapshot and verified events from private stdin")
    inbox.add_argument("--dry-run", action="count", default=0, help="preview --sync without saving")
    inbox.add_argument("--json", action="count", required=True)
    setup = sub.add_parser("setup", allow_abbrev=False,
                           description="With a CV, review recurring discovery through Exa, Himalayas, "
                                       "then public boards by default. Discovery sends only a generic role to indexes.")
    document = setup.add_mutually_exclusive_group()
    document.add_argument("cv", type=Path, nargs="?")
    document.add_argument("--cv", dest="cv_path", type=Path, metavar="FILE", help="local CV for setup")
    document.add_argument("--resume-library", type=Path, metavar="DIRECTORY",
                          help="review a local DOCX library and automatic profile selection without a title")
    setup.add_argument("--title")
    setup.add_argument("--auto-profile", action="store_true",
                       help="review separate approval to rotate saved profile families and match verified jobs")
    setup.add_argument("--location")
    search = setup.add_mutually_exclusive_group()
    search.add_argument("--plan", type=Path, help="JSON plan with optional search_providers and fallback_boards. "
                        "Omitting search_providers keeps Exa only")
    search_arguments(setup, search)
    setup.add_argument("--apply", action="store_true")
    setup.add_argument("--tailor", action="store_true",
                       help="with --apply and a DOCX master CV, review tailoring for verified openings")
    setup.add_argument("--cooldown-days", type=_days, metavar="N",
                       help="with a CV, days to wait per company after an attempt (1 to 365, default 7)")
    setup.add_argument("--platform", choices=tuple(platforms.BROWSER), action="append",
                       help="repeat for the exact --apply allowlist (default Lever only)")
    setup.add_argument("--research", action="store_true",
                       help="review past employer queries when research providers or Exa are selected")
    setup.add_argument("--research-provider", choices=research_sources.PROVIDERS, action="append",
                       help="repeat in order for separate research without Exa. Review exact queries in setup")
    setup.add_argument("--prospect-board", action="append", default=[], metavar="ACCOUNT",
                       help="repeat for public employer accounts to review for separate research")
    inventory = sub.add_parser("profiles", allow_abbrev=False,
                               help="preview registered profile keys and public search families locally")
    inventory.add_argument("--json", action="store_true")
    resumes = sub.add_parser("resumes", allow_abbrev=False, help="preview eligible DOCX resumes locally")
    resumes.add_argument("directory", type=Path, metavar="DIRECTORY")
    resumes.add_argument("--json", action="store_true")
    for name in ("run", "demo", "report", "holds", "status", "stop"):
        item = sub.add_parser(name, allow_abbrev=False)
        if name == "run":
            item.add_argument("--loop", action="store_true", help="stay open and repeat while authorized")
        if name == "holds":
            item.add_argument("--summary", action="store_true", help="show hold counts only")
        if name in ("demo", "report"):
            item.add_argument("--out", type=Path, help="new .csv or .xlsx file")
        if name != "stop":
            item.add_argument("--json", action="store_true")


def _inbox_input(provider):
    from . import inbox_match

    def reject(number):
        raise ValueError

    if sys.stdin is None or sys.stdin.isatty():
        raise ValueError
    limit = 512 * 1024
    data = getattr(sys.stdin, "buffer", sys.stdin).read(limit + 1)
    if isinstance(data, str):
        data = data.encode()
    if type(data) is not bytes or len(data) > limit:
        raise ValueError
    payload = json.loads(data.decode("utf-8"), object_pairs_hook=plans._unique,
                         parse_constant=reject, parse_float=reject, parse_int=reject)
    if (type(payload) is not dict or payload.keys() != {"snapshot", "events"}
            or type(payload["snapshot"]) is not str or not re.fullmatch("[0-9a-f]{64}", payload["snapshot"])):
        raise ValueError
    inbox_match._claims(payload["events"], provider)
    return payload


def _inbox(args):
    try:
        provider = (args.plan or args.sync)[0]
        payload = _inbox_input(provider) if args.sync else None
        from . import inbox_sync
        report = inbox_sync.run(apply._folder(), provider, payload, dry_run=bool(args.dry_run))
        print(json.dumps(report, allow_nan=False))
        return 0
    except (ledger.Blocked, ValueError, TypeError, OSError, OverflowError, RecursionError,
            sqlite3.Error, ImportError, KeyboardInterrupt, EOFError):
        print(json.dumps({"error": "Could not verify inbox updates. Check the input and request a fresh plan."}))
        return 2


def _run(args):
    token = plans.current()[0]
    if not token:
        raise ValueError
    while True:
        report = once(token)
        if report["mode"] != "waiting" or not args.loop:
            if args.json:
                print(json.dumps(report), flush=True)
            elif report["mode"] == "waiting":
                print("Waiting for the next scheduled check.")
            else:
                print(reports.render(report), flush=True)
        if not args.loop:
            return 0
        while plans.current()[0] == token:
            wait = report["next_check"] - time.time()
            if wait <= 0:
                break
            time.sleep(min(wait, 30))
        else:
            return 0


def command(args):
    try:
        if args.mode == "profile":
            return profiles.command(args)
        if args.action == "inbox":
            return _inbox(args)
        if args.action == "holds":
            from . import holds

            if args.summary:
                return holds.show(args.json, summary=True)
            return holds.show(args.json)
        if args.action == "profiles":
            return _inventory(args.json)
        if args.action == "resumes":
            return _resumes(args.directory, args.json)
        if args.action == "setup":
            if args.resume_library is not None:
                args.auto_profile = True
            if args.auto_profile and args.title is not None:
                raise ValueError
            return plans.setup(args)
        if args.action == "stop":
            return plans.stop()
        if args.action == "run":
            return _run(args)
        if args.action == "status":
            token, _, _, due, key = plans.current()
            status = dict(configured=bool(token), next_check=due, latest=key)
            print(json.dumps(status) if args.json else
                  ("Configured. A running process or scheduler is required." if token else "Stopped."))
            return 0
        report = _demo() if args.action == "demo" else _latest()
        if args.out:
            reports.export(report, args.out)
        print(json.dumps(report) if args.json else reports.render(report))
        return 0
    except (storage.UpgradeRequired, plans.TailoringRequiresDocx) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (ValueError, KeyError, IndexError, TypeError, OSError, sqlite3.Error, engine.Blocked, ImportError,
            RecursionError, EOFError, KeyboardInterrupt):
        message = "JobHawk stopped. Check your files, private directory and setup."
        if getattr(args, "action", None) in ("profiles", "resumes", "run") or getattr(args, "auto_profile", False):
            message += " Check the profile library and approved resumes, then reapprove changes in setup."
        else:
            message += " See docs/autopilot.md."
        print(message, file=sys.stderr)
        return 2
