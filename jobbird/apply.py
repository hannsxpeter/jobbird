"""Interactive handoff from a verified opening to a single hosted application."""

from importlib.util import find_spec
from pathlib import Path
import re
import sys

from . import approval, boards, fit, links, priority, resume, review


_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}
_EMAIL = re.compile(r"[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[a-zA-Z]{2,63}")
_PHONE = re.compile(r"\+?\d[\d() .-]{5,32}\d")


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


def command(path, url):
    if not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()):
        print("Run apply yourself in an interactive terminal.")
        return 2
    try:
        info = links.identify(url)
        if info["provider"] != "lever" or url not in (info["url"], info["url"] + "/apply"):
            raise ValueError
    except ValueError:
        print("Use a canonical https://jobs.lever.co/company/job-id link. Other sites support prepare.")
        return 2
    if not available():
        print("Install the apply extra and Chromium first. See docs/assisted-apply.md.")
        return 2
    try:
        suffix = path.suffix.lower()
        if suffix not in _TYPES or not path.name.isprintable() or "\\" in path.name:
            raise ValueError
        data, text = resume.read_document(path)
    except ValueError:
        print("Choose a readable DOCX or text PDF with a simple filename (up to 5 MiB).")
        return 2
    try:
        job = _verified(info)
    except (ValueError, boards.BoardError, OSError):
        print("Could not verify this exact job on the public board. Check the employer page.")
        return 2
    decision = priority.evaluate(fit.profile(text), job.title, job.description, provider="lever",
                                 status="open", location=job.location)
    if decision["status"] != "open" or decision["constraints"] == "conflict":
        print("The listing appears closed or conflicts with a firm requirement. Run prepare to review.")
        return 2
    if decision["route"] != "form":
        print("Check the employer's instructions. Jobbird could not recommend the hosted form.")
        return 2
    print(f"Location from the public board: {ascii(job.location)}")
    if decision["constraints"] == "check":
        print(decision["constraint_reason"], "Resolve this before giving permission to fill.")
    try:
        values = contacts(text)
    except (EOFError, KeyboardInterrupt, ValueError, OSError):
        print("Stopped before filling. Check your name, email and optional phone.")
        return 2

    def recheck():
        try:
            return _verified(info) == job
        except (ValueError, boards.BoardError, OSError):
            return False

    return approval.run(slug=info["slug"], title=job.title, url=info["url"], contacts=values,
                        attachment={"name": path.name, "mimeType": _TYPES[suffix], "buffer": data},
                        open_form=_open_form, recheck=recheck,
                        history_dir=Path.home() / ".jobbird" / "applications")
