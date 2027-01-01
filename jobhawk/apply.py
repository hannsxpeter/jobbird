"""Local applicant commands. Search and assistant tools cannot initiate submissions."""

from dataclasses import dataclass
from functools import partial
import getpass
from importlib.util import find_spec
import json
from pathlib import Path
import re
import secrets
import sys
import warnings

from . import application_log, approval, boards, fit, ledger, links, platforms, preparation, priority
from . import resume, review, storage, workable


_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}
_EMAIL = re.compile(r"[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[a-zA-Z]{2,63}")
_PHONE = re.compile(r"\+?\d[\d() .-]{5,32}\d")


_PERMISSION = (r"authori[sz](?:e[ds]?|ing|ations?)|permissions?|consent(?:s|ed|ing)?|"
               r"agree(?:ment|[ds]|ing)?|accept(?:ance|s|ed|ing)?|"
               r"certif(?:y|ies|ied|ying|ication)|attest(?:s|ed|ing|ation)?|"
               r"acknowledg(?:e[ds]?|ing|e?ment)|permit(?:s|ted|ting)?|allows?")
_DECLARATION = re.compile(
    r"\b(?:by\s+(?:applying|submitting|clicking|continuing|sending|completing)|"
    r"(?:i|you|applicants?|candidates?)\s+(?:(?:must|hereby|also|will)\s+)?"
    rf"(?:{_PERMISSION})\b|"
    r"(?:applications?|applying|submission|submitting|applicants?|candidates?)\b[^.!?]{0,120}"
    rf"\b(?:{_PERMISSION}|terms (?:of|and)|privacy policy)\b)", re.I,
)


def available():
    return find_spec("playwright") is not None


def _open_form(url, title):
    from .lever import open_form
    return open_form(url, title)


def _guest_form(url, title, *, job, **options):
    from .hosted import open_form

    if isinstance(job, _GreenhousePosting):
        # The optional resume_text control is an alternative to the file upload.
        required = frozenset(fields[0][0] for _, mandatory, fields in job.requirements if mandatory)
        if required:
            options["required_fields"] = required
    return open_form(url, title, description=job.description, **options)


def _single(pattern, header):
    matches = set(pattern.findall(header))
    return matches.pop() if len(matches) == 1 else ""


def contacts(text):
    """Suggest only header values. Let the applicant correct or remove them."""
    header = text[:1000].splitlines()[:6]
    name = header[0].split("|", 1)[0].strip()
    if not (2 <= len(name.split()) <= 5 and len(name) <= 100
            and not resume.resolve_title(name)
            and all(c.isalpha() or c in " .'-" for c in name)):
        name = ""
    header = "\n".join(header)
    email = _single(re.compile(r"(?<!\S)[\w.+-]{1,64}@[\w.-]{1,190}\.[A-Za-z]{2,63}(?!\S)"), header)
    phone = _single(_PHONE, header)
    if not 10 <= sum(c.isdecimal() for c in phone) <= 15:
        phone = ""
    print("Check each suggestion. Press Enter to keep it or type a correction. Use - to omit the phone.")
    result = {}
    for field, value in (("name", name), ("email", email), ("phone", phone)):
        answer = input(f"{field} [{ascii(value)}] ").strip() or value
        if field == "phone" and answer in ("", "-"):
            continue
        if (not answer or len(answer) > 254 or not answer.isprintable()
                or (field == "email" and not _EMAIL.fullmatch(answer))
                or (field == "phone" and not _PHONE.fullmatch(answer))):
            raise ValueError
        result[field] = answer
    return result


@dataclass(frozen=True)
class _GreenhousePosting(boards.Posting):
    """Include published controls in the same equality check as the public job."""

    requirements: tuple = ()


_GREENHOUSE_LABELS = {
    "name": ("name", "full name"), "first_name": ("first name", "given name"),
    "last_name": ("last name", "family name", "surname"),
    "email": ("email", "email address", "e-mail", "e-mail address"),
    "phone": ("phone", "phone number", "mobile phone", "mobile phone number"),
    "location": ("location", "current location"),
    "resume": ("resume", "résumé", "cv", "resume/cv", "resume / cv"),
    "cover_letter": ("cover letter",),
}


def _greenhouse_requirements(row, *, allow_letter=False):
    """A required letter is supported only by the enrolled guest route."""
    if (not isinstance(row, dict) or row.keys() - {
            "id", "title", "absolute_url", "location", "content", "contentPlain", "company_name",
            "questions", "location_questions", "compliance", "data_compliance", "demographic_questions",
            "internal_job_id", "requisition_id", "updated_at", "first_published", "language", "metadata",
            "departments", "offices", "pay_input_ranges"}
            or row.get("demographic_questions") is not None
            or any(row.get(key, []) != [] for key in ("location_questions", "compliance", "data_compliance"))):
        raise ValueError
    questions = row.get("questions", [])
    if type(questions) is not list or len(questions) > len(_GREENHOUSE_LABELS):
        raise ValueError
    seen, snapshot = set(), []
    for question in questions:
        if (type(question) is not dict or question.keys() - {"label", "required", "fields", "description"}
                or question.get("description") not in (None, "") or type(question.get("required")) is not bool):
            raise ValueError
        fields, label, required = question.get("fields"), question.get("label"), question["required"]
        if (type(fields) is not list or not 1 <= len(fields) <= 2 or type(fields[0]) is not dict
                or type(label) is not str or len(label) > 100):
            raise ValueError
        name = fields[0].get("name")
        if (type(name) is not str or name in seen or label.lower() not in _GREENHOUSE_LABELS.get(name, ())
                or (required and name in ("phone", "location"))
                or (required and name == "cover_letter" and not allow_letter)):
            raise ValueError
        if name in ("resume", "cover_letter"):
            upload = {"name": name, "type": "input_file"}
            if fields not in ([upload], [upload, {"name": name + "_text", "type": "textarea"}]):
                raise ValueError
        elif fields != [{"name": name, "type": "input_text"}]:
            raise ValueError
        seen.add(name)
        snapshot.append((label, required, tuple((field["name"], field["type"]) for field in fields)))
    if "name" in seen and seen.intersection(("first_name", "last_name")):
        raise ValueError
    return tuple(snapshot)


def _verified(info, *, employer_api=False, allow_letter=False):
    job, row = review._public_job(info)
    if (links.identify(job.url) != info or
            (not employer_api and info["provider"] != "lever" and job.url != info["url"])):
        raise ValueError
    if not employer_api and info["provider"] == "greenhouse":
        return _GreenhousePosting(job.title, job.location, job.url, job.description, job.external_id,
                                  _greenhouse_requirements(row, allow_letter=allow_letter))
    return job


def _letter_directions(job):
    directions = set(preparation._directions(job.description))
    if isinstance(job, _GreenhousePosting):
        for _, required, fields in job.requirements:
            if fields[0][0] == "cover_letter":
                directions.add("required" if required else "optional")
    return directions


def _without_letter_request(description):
    """Separate whole, recognized upload instructions from applicant qualifications."""
    def retain(match):
        clause = match[0]
        if "letter" in clause.casefold() and list(preparation._directions(clause)) == ["required"]:
            return ""
        return clause

    return re.sub(r"[^.!;\n]+", retain, description)


def _terminal():
    return sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()


def _folder():
    return storage.directory(Path.home()) / "applications"


def history(args):
    """Manage local records without reading a resume or visiting any provider."""
    mail = args.receipt_plan or args.sync_receipts
    if mail:
        from . import receipts
        try:
            report = receipts.mail(_folder(), mail[0], plan=bool(args.receipt_plan), dry_run=args.dry_run)
            print(json.dumps(report, allow_nan=False))
            return 0
        except (ledger.Blocked, ValueError, TypeError, OSError, OverflowError, RecursionError,
                ImportError, KeyboardInterrupt, EOFError):
            print(json.dumps({"error": "Could not verify receipts. Check the input and refresh the connected log.",
                              "rows": []}))
            return 2
    syncing = args.sync_log is not None or args.stop_log_sync
    try:
        if args.dry_run and args.sync_log is None:
            raise ValueError
        if syncing:
            if args.company is not None or args.limit != 20 or args.stop_log_sync and args.cooldown_days != 7:
                raise ValueError
            if args.stop_log_sync:
                ledger.stop_log_sync(_folder())
                print(json.dumps({"stopped": True}) if args.json else "Log sync stopped. History retained.")
            else:
                result = ledger.sync_log(_folder(), args.sync_log, days=args.cooldown_days, dry_run=args.dry_run)
                if args.json:
                    print(json.dumps(result))
                else:
                    print("Preview only." if args.dry_run else "Local log sync enabled.")
                    for key, lines in result["rows"].items():
                        print(key, len(lines), "| lines", ", ".join(map(str, lines)) or "none")
            return 0
        if args.reserve_browser is not None or args.confirm_browser is not None:
            if not args.company or args.json or args.limit != 20:
                raise ValueError
            if args.reserve_browser is not None:
                ledger.reserve(_folder(), args.reserve_browser, company=args.company, days=args.cooldown_days,
                               mode="browser")
                print("Reserved locally. No application sent or authorized. Do not retry an unknown outcome.")
            else:
                if args.cooldown_days != 7:
                    raise ValueError
                ledger.confirm_browser(_folder(), args.confirm_browser, args.company)
                print("Browser receipt recorded locally.")
            return 0
        url = args.record or args.check
        if not url and not args.company and args.cooldown_days == 7:
            rows = ledger.recent(_folder(), args.limit)
            if args.json:
                print(json.dumps(rows))
            elif not rows:
                print("No applications in this log. Older duplicate markers still apply.")
            else:
                for row in rows:
                    result = application_log._LABELS[row["outcome"]] + " | " if "outcome" in row else ""
                    print("{time} | {provider} | {company} | {job} | {mode} | {status} | "
                          "{result}company eligible {next_allowed}".format(result=result, **row))
            return 0
        if not url or args.json or (args.check and args.cooldown_days != 7):
            print("Use --json for the list. Use --company with a job and --cooldown-days with --record.")
            return 2
        provider, job, employer = ledger.identity(url, company=args.company)
        ledger.check(_folder(), url, company=args.company)
        if args.check:
            print("No matching local attempt or active company cooldown.")
            return 0
        print(f"Record an existing application for {provider!a} | {employer!a} | {job!a}.")
        print(f"This permanently blocks this job and starts a {args.cooldown_days}-day company cooldown.")
        if not _terminal() or not approval._ask("Type RECORD to save locally.", "RECORD"):
            return 2
        ledger.reserve(_folder(), url, mode="manual", days=args.cooldown_days, company=args.company)
        print("Recorded locally. No application was sent.")
        return 0
    except (ledger.Blocked, storage.UpgradeRequired, ValueError, OSError, KeyboardInterrupt, EOFError) as exc:
        message = (str(exc) if isinstance(exc, (ledger.Blocked, storage.UpgradeRequired, application_log.Invalid))
                   else "Check the posting link, company identifier and local log.")
        rows = getattr(exc, "rows", [])
        if syncing and args.json:
            print(json.dumps({"error": message, "rows": rows}))
        else:
            print(message, *rows)
    return 2


def _key():
    # No secrets in command arguments, config, environment or redirected input.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass("Employer-issued API credential for this board only (hidden): ")
    if not key or not key.isascii() or not key.isprintable() or len(key) > 4096:
        raise ValueError
    return key


def _contact_field(prompt, *, optional=False):
    answer = input(prompt).strip()
    if len(answer) > 150 or (not answer and not optional) or not answer.isprintable():
        raise ValueError
    return answer


def split_name(values):
    print("Enter the names for guest forms with separate name fields. They must match the reviewed name.")
    first = _contact_field("First name: ")
    last = _contact_field("Last name: ")
    if values["name"] != first + " " + last:
        raise ValueError
    values.update(first_name=first, last_name=last)


def _operator(info, values, description):
    from . import provider

    board = info["slug"] or workable.account(info["url"])
    if info["provider"] == "greenhouse":
        values["first_name"] = _contact_field("First name for Greenhouse: ")
        values["last_name"] = _contact_field("Last name for Greenhouse: ")
        if values["name"] != values["first_name"] + " " + values["last_name"]:
            raise ValueError
    print(f"Employer integration for {info['provider']} board {board!a}.")
    print("Only continue if you are authorized to use this employer's application API.")
    if not approval._ask("Enter the board identifier from your employer integration.", board):
        raise ValueError
    return partial(provider.open_form, key=_key(), board=board, public_description=description)


def _target(url, employer_api):
    info = links.identify(url)
    if not employer_api:
        if (info["kind"] != "job" or info["provider"] not in platforms.BROWSER or not platforms.board(info)
                or (url != info["url"] and not (info["provider"] == "lever" and url == info["url"] + "/apply"))):
            raise ValueError
    elif (info["kind"] != "job" or url != info["url"] or
          (info["provider"] not in ("greenhouse", "ashby") and not workable.account(url))):
        raise ValueError
    return info


def _scout(text):
    from . import hunt

    approved = set()

    def verify_workday(tenant, url):
        if not _terminal():
            return False
        token = f"VERIFY WORKDAY {tenant} {secrets.token_hex(5)}"
        if approval._ask(f"Check this public Workday job and recheck it during this run? {url!a}\n"
                         f"Type {token} to allow the reads. Press Enter to skip.", token) is not True:
            return False
        approved.add(url)
        return True

    result = hunt.report(text, crawl=True, limit=48, verify_workday=verify_workday)
    if result["errors"]:
        print("Some sources were unavailable. Considering only verified openings.")
    for row in result["jobs"]:
        d = row["decision"]
        if (row["provider"] in platforms.BROWSER and d["status"] == "open" and d["fit"] == "strong"
                and d["constraints"] == "clear" and d["route"] == "form"):
            try:
                info = _target(row["url"], False)
            except ValueError:
                continue
            if info["provider"] == row["provider"] and (info["provider"] != "workday" or info["url"] in approved):
                yield info


def _eligible(info, text, auto, discovered, *, employer_api=False, selected=None, allow_letter=False):
    guest = not employer_api and info["provider"] != "lever"
    if allow_letter and not (auto and discovered and guest and selected is not None):
        return None
    job = _verified(info, employer_api=employer_api, allow_letter=allow_letter)
    decision = priority.evaluate(fit.profile(text), job.title, job.description, provider=info["provider"],
                                 status="open", location=job.location)
    if info["provider"] == "workday":
        platforms.verified_workday(decision, job.description)
    if decision["status"] != "open" or decision["constraints"] == "conflict":
        print("The listing appears closed or conflicts with a firm requirement. Run prepare to review.")
        return None
    if decision["route"] != "form":
        print("Check the employer's instructions. JobHawk could not recommend the hosted form.")
        return None
    from . import suitability, ats
    directions = _letter_directions(job) if allow_letter else None
    screen = suitability.assess(text, job.title, job.description)
    if directions == {"required"} and not screen["ready"]:
        # The general screen treats an explicit document requirement as an unknown qualification.
        remaining = _without_letter_request(job.description)
        if remaining != job.description:
            screen = suitability.assess(text, job.title, remaining)
    parsing = ats.assess(text, job.description, attachment=selected)
    print("Screening outlook |", screen["outlook"], "|", screen["explanation"])
    for gap in screen["gaps"]:
        print("Required check" if gap["blocking"] else "Optional", "|", gap["requirement"], "|", gap["action"])
    print("ATS terms missing |", ", ".join(parsing["missing"]) or "None detected")
    if auto:
        if (not screen["ready"] or any(gap["blocking"] for gap in screen["gaps"]) or parsing["status"] == "blocked"
                or (selected is not None and (screen["ready"] is not True or parsing["status"] != "ready"))):
            print("Held for review. Check the job requirements and evidence with profile --job.")
            return None
        if directions is None:
            directions = set(preparation._directions(job.description))
        supported = {"optional", "omit"} if selected is None else {"optional"}
        if allow_letter:
            supported.add("required")
        if _DECLARATION.search(job.description):
            print("Held for manual review. Check the declaration in the posting.")
            return None
        if (decision["constraints"] != "clear" or not job.description.strip()
                or (guest and (not job.location or len(job.description) > 100000))
                or decision["fit"] not in (("strong",) if discovered or guest else ("strong", "moderate"))
                or directions - supported or len(directions) > 1):
            print("Held for manual review. Check fit, required documents and eligibility.")
            return None
    elif decision["constraints"] == "check":
        print(decision["constraint_reason"], "Resolve this before giving permission to fill.")
    return job


def _prepare(targets, text, auto, scout, company, employer_api=False):
    jobs, employers = [], set()
    for info in targets:
        print(f"Checking {info['url']!a}")
        try:
            _, _, employer = ledger.identity(info["url"], company=company)
            if employer in employers:
                print("Held another opening at the same company.")
                continue
            ledger.check(_folder(), info["url"], company=company)
            job = _eligible(info, text, auto, scout, employer_api=employer_api)
        except storage.UpgradeRequired as exc:
            print(str(exc))
            return []
        except ledger.Blocked as exc:
            print(str(exc))
            continue
        except (ValueError, boards.BoardError, OSError):
            print("Could not verify this exact job on the public board. Check the employer page.")
            continue
        if job is not None:
            print(f"Location from the public board: {ascii(job.location)}")
            jobs.append((info, job))
            employers.add(employer)
            if scout and len(jobs) == 3:
                break
    return jobs


def command(path, urls, *, auto=False, scout=False, employer_api=False, days=7, company=None):
    if not _terminal():
        print("Run apply yourself in an interactive terminal.")
        return 2
    if ((scout and (urls or not auto or employer_api or company is not None))
            or (not scout and not 1 <= len(urls) <= (10 if auto else 1))
            or ((employer_api or company is not None) and len(urls) != 1)):
        print("Supply one URL, up to ten with --auto-submit, or --auto-submit --scout without URLs.")
        return 2
    try:
        history_dir = _folder()
        targets = [_target(url, employer_api) for url in urls]
    except storage.UpgradeRequired as exc:
        print(str(exc))
        return 2
    except ValueError:
        print("Use canonical Lever, Greenhouse, Ashby, Workable or public Workday job links.")
        print("Employer API mode supports Greenhouse, Ashby and Workable only.")
        return 2
    if not employer_api and not available():
        print("Install the apply extra and Chromium first. See docs/assisted-apply.md.")
        return 2
    try:
        suffix = path.suffix.lower()
        if suffix not in _TYPES or not path.name.isprintable() or "\\" in path.name:
            raise ValueError
        data, text = resume.read_document(path)
    except (OSError, ValueError):
        print("Choose a readable DOCX or text PDF with a simple filename (up to 5 MiB).")
        return 2
    attachment = {"name": path.name, "mimeType": _TYPES[suffix], "buffer": data}
    try:
        from . import ats
        parsing = ats.assess(text, attachment=attachment)
        print("ATS file check |", parsing["status"])
        for fix in parsing["fixes"]:
            print("Check |", fix)
        if auto and parsing["status"] == "blocked":
            print("Check the CV extraction with profile before applying.")
            return 2
        jobs = _prepare(_scout(text) if scout else targets, text, auto, scout, company, employer_api)
        if not jobs:
            print("No eligible applications in this run.")
            return 2
        values = contacts(text)
        guest = not employer_api and any(info["provider"] != "lever" for info, _ in jobs)
        if guest:
            split_name(values)
        if employer_api:
            opener = _operator(jobs[0][0], values, jobs[0][1].description)
        elif auto:
            location = _contact_field("Your current location if asked (Enter to skip forms needing it): ",
                                      optional=True)
            if location:
                values["location"] = location
        if company is not None:
            print(f"Additional cooldown identifier {company!a}")
        grant = None
        if auto:
            grant = approval.authorize(jobs, values, attachment, days, company, guest=guest)
            if grant is None:
                print("Cancelled before filling.")
                return 2
    except (EOFError, KeyboardInterrupt, ValueError, OSError, getpass.GetPassWarning):
        print("Stopped before filling. Check the details and installed extras.")
        return 2
    confirmed = 0
    for info, job in jobs:
        if not employer_api:
            opener = _open_form if info["provider"] == "lever" else partial(_guest_form, job=job)

        def recheck(info=info, job=job):
            try:
                return _verified(info, employer_api=employer_api) == job
            except (ValueError, boards.BoardError, OSError):
                return False

        if auto:
            print(f"Processing {info['url']!a}")
        result = approval.run(slug=platforms.board(info), title=job.title,
                              url=info["url"], contacts=values, attachment=attachment,
                              open_form=opener, recheck=recheck, history_dir=history_dir, days=days,
                              company=company, grant=grant, employer_api=employer_api)
        if result == 1:
            print("Stopped the run. Check your application history before proceeding.")
            return 1
        confirmed += result == 0
    if auto:
        print(f"Confirmed {confirmed} of {len(jobs)} authorized applications.")
    return 0 if confirmed == len(jobs) else 2
