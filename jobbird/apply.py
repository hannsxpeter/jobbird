"""Local applicant commands. Search and assistant tools cannot initiate submissions."""

from functools import partial
import getpass
from importlib.util import find_spec
import json
from pathlib import Path
import re
import sys
import warnings

from . import approval, boards, fit, ledger, links, preparation, priority, resume, review, workable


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


def _single(pattern, header):
    matches = set(pattern.findall(header))
    return matches.pop() if len(matches) == 1 else ""


def contacts(text):
    """Suggest only header values. Let the applicant correct or remove them."""
    header = text[:1000].splitlines()[:6]
    name = header[0].split("|", 1)[0].strip()
    if not (2 <= len(name.split()) <= 5 and len(name) <= 100
            and name.casefold() not in {role.casefold() for role in resume.aliases(tuple(resume.ROLE_TITLES))}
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


def _verified(info):
    job, _ = review._public_job(info)
    if links.identify(job.url) != info:
        raise ValueError
    return job


def _terminal():
    return sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()


def _folder():
    return Path.home() / ".jobbird" / "applications"


def history(args):
    """Manage local records without reading a resume or visiting any provider."""
    try:
        url = args.record or args.check
        if not url and not args.company and args.cooldown_days == 7:
            rows = ledger.recent(_folder(), args.limit)
            if args.json:
                print(json.dumps(rows))
            elif not rows:
                print("No applications in this log. Older duplicate markers still apply.")
            else:
                for row in rows:
                    print("{time} | {provider} | {company} | {job} | {mode} | {status} | "
                          "company eligible {next_allowed}".format(**row))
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
    except ledger.Blocked as exc:
        print(str(exc))
    except (ValueError, OSError, KeyboardInterrupt, EOFError):
        print("Check the posting link, company identifier and local log.")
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
        if info["provider"] != "lever" or url not in (info["url"], info["url"] + "/apply"):
            raise ValueError
    elif (info["kind"] != "job" or url != info["url"] or
          (info["provider"] not in ("greenhouse", "ashby") and not workable.account(url))):
        raise ValueError
    return info


def _scout(text):
    from . import hunt

    result = hunt.report(text, crawl=True, limit=48)
    if result["errors"]:
        print("Some sources were unavailable. Considering only verified openings.")
    for row in result["jobs"]:
        d = row["decision"]
        if (row["provider"] == "lever" and d["status"] == "open" and d["fit"] == "strong"
                and d["constraints"] == "clear" and d["route"] == "form"):
            yield _target(row["url"], False)


def _eligible(info, text, auto, discovered):
    job = _verified(info)
    decision = priority.evaluate(fit.profile(text), job.title, job.description, provider=info["provider"],
                                 status="open", location=job.location)
    if decision["status"] != "open" or decision["constraints"] == "conflict":
        print("The listing appears closed or conflicts with a firm requirement. Run prepare to review.")
        return None
    if decision["route"] != "form":
        print("Check the employer's instructions. Jobbird could not recommend the hosted form.")
        return None
    from . import suitability, ats
    screen = suitability.assess(text, job.title, job.description)
    parsing = ats.assess(text, job.description)
    print("Screening outlook |", screen["outlook"], "|", screen["explanation"])
    for gap in screen["gaps"]:
        print("Required check" if gap["blocking"] else "Optional", "|", gap["requirement"], "|", gap["action"])
    print("ATS terms missing |", ", ".join(parsing["missing"]) or "None detected")
    if auto:
        if not screen["ready"]:
            print("Held for review. Check the job requirements and evidence with profile --job.")
            return None
        directions = set(preparation._directions(job.description))
        if _DECLARATION.search(job.description):
            print("Held for manual review. Check the declaration in the posting.")
            return None
        if (decision["constraints"] != "clear" or not job.description.strip()
                or decision["fit"] not in (("strong",) if discovered else ("strong", "moderate"))
                or directions - {"optional", "omit"} or len(directions) > 1):
            print("Held for manual review. Check fit, required documents and eligibility.")
            return None
    elif decision["constraints"] == "check":
        print(decision["constraint_reason"], "Resolve this before giving permission to fill.")
    return job


def _prepare(targets, text, auto, scout, company):
    jobs, employers = [], set()
    for info in targets:
        print(f"Checking {info['url']!a}")
        try:
            _, _, employer = ledger.identity(info["url"], company=company)
            if employer in employers:
                print("Held another opening at the same company.")
                continue
            ledger.check(_folder(), info["url"], company=company)
            job = _eligible(info, text, auto, scout)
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
        targets = [_target(url, employer_api) for url in urls]
    except ValueError:
        print("Use canonical Lever links. Greenhouse, Ashby and Workable need authorized --employer-api.")
        print("For Workday or LinkedIn, apply yourself and use applications --record.")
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
        jobs = _prepare(_scout(text) if scout else targets, text, auto, scout, company)
        if not jobs:
            print("No eligible applications in this run.")
            return 2
        values = contacts(text)
        opener = _open_form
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
            grant = approval.authorize(jobs, values, attachment, days, company)
            if grant is None:
                print("Cancelled before filling.")
                return 2
    except (EOFError, KeyboardInterrupt, ValueError, OSError, getpass.GetPassWarning):
        print("Stopped before filling. Check the details and installed extras.")
        return 2
    confirmed = 0
    for info, job in jobs:
        def recheck(info=info, job=job):
            try:
                return _verified(info) == job
            except (ValueError, boards.BoardError, OSError):
                return False

        if auto:
            print(f"Processing {info['url']!a}")
        result = approval.run(slug=info["slug"] or workable.account(info["url"]), title=job.title,
                              url=info["url"], contacts=values, attachment=attachment,
                              open_form=opener, recheck=recheck, history_dir=_folder(), days=days,
                              company=company, grant=grant, employer_api=employer_api)
        if result == 1:
            print("Stopped the run. Check your application history before proceeding.")
            return 1
        confirmed += result == 0
    if auto:
        print(f"Confirmed {confirmed} of {len(jobs)} authorized applications.")
    return 0 if confirmed == len(jobs) else 2
