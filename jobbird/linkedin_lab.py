"""Offline Easy Apply rehearsal and manual message drafts from supplied text."""

from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from . import boards, forms, ledger, links


WARNING = (
    "WARNING | Experimental education only. LinkedIn prohibits unauthorized automated activity, "
    "including automated messaging. You risk account restriction. Repeated restrictions may be permanent. "
    "You are responsible for your actions. No warranty is provided. Liability is disclaimed to the "
    "extent the law permits. This simulation sends nothing and submits nothing.\n"
    "https://www.linkedin.com/help/linkedin/answer/a1341387"
)
DEMO = {
    "apply": {
        "url": "https://www.linkedin.com/jobs/view/42/", "company": "Fictional-Depot",
        "fields": [
            {"label": "Resume", "type": "file", "required": True},
            {"label": "Do you need visa sponsorship?", "type": "radio"},
            {"label": "Salary expectations", "type": "number", "required": False},
        ],
        "reviewed": [1],
    },
    "message": {
        "url": "https://www.linkedin.com/in/fictional-imani/", "name": "Imani",
        "role": "Operations Analyst",
        "team_fact": "Your team is testing overnight pickups at three depots.",
        "evidence": "I changed a dispatch report to flag late pickups by promised window instead of calendar day.",
        "question": "Who sets the pickup windows for the night shift?",
    },
}

_APPLY = {"url", "company", "fields"}
_MESSAGE = {"url", "name", "role", "team_fact", "evidence", "question"}
_SENSITIVE = {"work_authorization", "compensation", "demographic", "consent"}
_INVALID_URL = "Use a public LinkedIn job for apply or a public profile or hiring post for message."


def _destination(action, url):
    if not boards._link(url):
        raise ValueError(_INVALID_URL)
    parts = urlsplit(url)
    if parts.netloc.lower() not in ("linkedin.com", "www.linkedin.com"):
        raise ValueError(_INVALID_URL)
    # Profiles are deliberately outside the posting recognizer. Never decode a handle.
    if action == "message" and parts.path.startswith("/in/"):
        match = re.fullmatch(r"/in/([a-zA-Z0-9][a-zA-Z0-9-]{1,98}[a-zA-Z0-9])/?", parts.path)
        try:
            decoded = unquote(url, errors="strict")
        except UnicodeError:
            raise ValueError(_INVALID_URL) from None
        if (not match or not decoded.isprintable() or "\\" in decoded
                or re.search(r"%(?![a-fA-F0-9]{2})|%25", url)):
            raise ValueError(_INVALID_URL)
        return "profile", f"https://www.linkedin.com/in/{match[1]}/"
    info = links.identify(url)
    if info["provider"] != "linkedin" or info["kind"] != ("job" if action == "apply" else "post"):
        raise ValueError(_INVALID_URL)
    return info["kind"], info["url"]


def _apply(data, url, folder):
    _, job, company = ledger.identity(url, company=data["company"])
    questions = forms.from_labels(data["fields"])
    if not questions or any(not field["label"].isprintable() for field in data["fields"]):
        raise ValueError("Supply visible field labels without controls.")
    indices = data.get("reviewed", [])
    if (type(indices) is not list or len(indices) > len(questions)
            or any(type(i) is not int or not 1 <= i <= len(questions) for i in indices)):
        raise ValueError("Use field numbers from the supplied list, starting at 1.")
    reviewed = set(indices)
    if len(reviewed) != len(indices):
        raise ValueError("List each personally reviewed field number once, starting at 1.")

    steps, held = [], []
    for index, question in enumerate(questions, 1):
        kind, required = question["kind"], question["required"]
        pending = index not in reviewed and (required is not False or kind in _SENSITIVE)
        if pending:
            held.append(index)
        steps.append({"index": index, "kind": kind, "type": next(iter(question["types"]), None),
                      "required": required, "reviewed": index in reviewed, "held": pending})

    warnings = [
        "These labels cannot verify the opening, Easy Apply availability, evidence or eligibility.",
        "Review sensitive fields even when optional. Decide what to disclose and whether to give consent.",
    ]
    canonical = f"https://www.linkedin.com/jobs/view/{job}/"
    result = {"url": canonical, "job_id": job, "company": company, "steps": steps, "held": held,
              "warnings": warnings, "errors": []}
    if folder is None:
        warnings.append("The local application journal was not checked.")
    else:
        if (not isinstance(folder, (str, Path)) or not 1 <= len(str(folder)) <= 4096
                or not str(folder).isprintable()):
            raise ValueError("Supply a local application journal folder.")
        folder = Path(folder)
        try:
            ledger.check(folder, canonical, company=company)
            if url != canonical:
                # Older duplicate markers are keyed by URL, including leading zeroes.
                ledger.check(folder, url, company=company)
        except ledger.Blocked as exc:
            result["errors"].append(str(exc))
        except (OSError, ValueError):
            result["errors"].append("Could not check the local application journal.")
    if result["errors"]:
        result.update(status="blocked", next_step="Stop. Respect the journal block before any further action.")
    elif held:
        result.update(status="needs_review", next_step="Review each held field yourself before rehearsing again.")
    else:
        result.update(status="rehearsed", next_step="Verify the opening and check the full form yourself "
                      "before deciding whether to apply manually.")
    return result


def _message(data, kind):
    for key, limit in (("name", 40), ("role", 80), ("team_fact", 160), ("evidence", 160), ("question", 120)):
        value = data[key]
        if (type(value) is not str or not 1 <= len(value) <= limit or not value.isprintable()
                or value != value.strip() or not any(c.isalpha() for c in value)
                or re.search(r"[@<>]|://|\bwww\.", value, re.I)):
            raise ValueError(f"Use plain text without contact details for {key}, up to {limit} characters.")
    name, role = data["name"], data["role"]
    fact, evidence, question = data["team_fact"], data["evidence"], data["question"]
    if not re.fullmatch(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", name) or re.search(r"[?!]", role):
        raise ValueError("Supply one first name and a role title.")
    for sentence in (fact, evidence):
        if " " not in sentence or re.search(r"[?!]|\.\s", sentence):
            raise ValueError("Give one verified team fact and one sentence about your own work.")
    if not re.search(r"\b(I|my)\b", evidence, re.I):
        raise ValueError("Describe your own relevant work in the first person.")
    if not question.endswith("?") or re.search(r"[?!]|\.\s", question[:-1]):
        raise ValueError("Ask one short question ending in a question mark.")
    draft = (f"Hi {name},\n\nI'm writing about the {role} role. "
             f"{fact.removesuffix('.')}. {evidence.removesuffix('.')}.\n\n{question}")
    return {"status": "draft", "draft": draft, "characters": len(draft), "errors": [],
            "next_step": f"Check the {kind}, recipient and facts yourself. A public {kind} gives no "
                         "permission to contact someone. Only send manually if invited and permitted."}


def rehearse(action: str, data: dict, *, folder=None) -> dict:
    """Rehearse only the supplied fields or text. Only apply reads a supplied journal."""
    if type(action) is not str or action not in ("apply", "message") or type(data) is not dict:
        raise ValueError("Choose apply or message and supply one object.")
    required = _APPLY if action == "apply" else _MESSAGE
    allowed = required | {"reviewed"} if action == "apply" else required
    if len(data) > len(allowed) or not required <= data.keys() <= allowed:
        raise ValueError("Supply only the fields for the chosen rehearsal.")
    kind, url = _destination(action, data["url"])
    details = _apply(data, url, folder) if action == "apply" else _message(data, kind)
    return {"mode": "linkedin-lab", "action": action, "warning": WARNING, "url": url,
            "sent": False, "submitted": False, **details}


def render(report: dict) -> str:
    """Display numbered steps without repeating untrusted labels or answers."""
    title = "Easy Apply rehearsal" if report["action"] == "apply" else "Message draft"
    lines = [WARNING, "", f"{title} | {report['status']}", report["url"]]
    lines.extend("Error | " + error for error in report["errors"])
    if report["action"] == "apply":
        lines.append(f"Company | {report['company']} | Job {report['job_id']}")
        for step in report["steps"]:
            required = {True: "required", False: "optional", None: "requirement unknown"}[step["required"]]
            state = "held" if step["held"] else "reviewed" if step["reviewed"] else "unreviewed"
            lines.append(f"Step {step['index']} | {step['kind'].replace('_', ' ')} | "
                         f"{step['type'] or 'type unknown'} | {required} | {state}")
        lines.extend(report["warnings"])
    else:
        lines.extend([f"{report['characters']} characters", "", report["draft"], ""])
    lines.append("Next | " + report["next_step"])
    return "\n".join(lines)
