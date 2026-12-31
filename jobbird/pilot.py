"""Explicitly enrolled local runner. No external writes from ordinary search or MCP."""

from datetime import datetime, timezone
from functools import partial
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from tempfile import NamedTemporaryFile
import time

from . import apply, ats, boards, engine, fit, hunt, ledger, links, plans, priority, profiles, reports, suitability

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


def _blank(mode):
    return dict(run_id=secrets.token_hex(12), checked_at=datetime.now(timezone.utc).isoformat(),
                mode=mode, jobs=[], errors=[], coverage={}, recommendations=[])


def _row(job, track, file_check=None):
    decision = job["decision"]
    step = job["application"]
    skip = step["mode"] == "stop" or decision.get("priority") == "skip"
    letter = plans.version(track["letter"]) if track["letter"] else "No saved letter"
    row = dict(title=job["title"], company=job["company"], url=job["url"], location=job["location"],
               status="skipped" if skip else "manual", fit=decision["fit"], effort=decision["effort"],
               approach=decision.get("approach", decision["route"]), reason=decision["fit_reason"],
               next_step=step["instructions"], cv=plans.version(track["cv"]), letter=letter)
    if decision.get("minutes"):
        row["effort"] += f" ({decision['minutes']} min)"
    if skip:
        row["next_step"] = decision["next_step"]
    elif job["location"] != track["location"] and track["location"]:
        row["reason"] = "Location differs from the approved target."
    elif (job["provider"] == "lever" and step["mode"] == "assisted"
          and decision["status"] == "open" and decision["fit"] == "strong"
          and decision["constraints"] == "clear" and decision["route"] == "form"
          and job["title"].casefold() == track["title"].casefold()):
        row.update(status="recommended", next_step="Check the Lever form for automatic eligibility. CV only.")
    if row["status"] == "manual":
        row["next_step"] += " Review the listed CV and include a letter only if requested."
    check, parse = job["suitability"], job["ats"]
    if file_check and file_check["status"] != "ready":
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
    try:
        job = apply._verified(info)
        decision = priority.evaluate(fit.profile(text), job.title, job.description, provider="lever",
                                     status="open", location=job.location)
        # Scope restrictions to their own sentence. Keep dots inside URLs intact.
        sentences = re.split(r"(?<=[.!?])\s+", " ".join(job.description.split()))
        if (job.title != row["title"] or job.location != row["location"] or job.url != row["url"]
                or not job.description.strip() or any(_NO_CONTACT.search(s) for s in sentences)
                or not suitability.assess(text, job.title, job.description)["ready"]
                or decision["fit"] != "strong" or decision["status"] != "open"
                or decision["constraints"] != "clear" or decision["route"] != "form"):
            return "held", "Check the current listing and its contact instructions."
        ledger.check(apply._folder(), job.url)
        if not active():
            return "held", "Authorization ended."
    except (ledger.Blocked, ValueError, boards.BoardError, OSError):
        return "held", "Could not verify the posting or history."
    if reports.email(mail["account"], mail["service"], action["to"], action["subject"], action["body"],
                     guard=guard):
        return "sent", "Mail service confirmed outreach. No application was submitted."
    return "uncertain", _UNKNOWN


def _actions(report, plan, track, text, attachment, active, guard):
    used = False
    for row in report["jobs"]:
        if row["status"] != "recommended":
            continue
        try:
            info = links.identify(row["url"])
            if info["provider"] != "lever" or info["url"] != row["url"] or info["slug"] != row["company"]:
                raise ValueError
            ledger.check(apply._folder(), row["url"])
        except (ValueError, ledger.Blocked):
            row.update(status="held", reason="Check the application history, company cooldown or job link.",
                       next_step="Check local records before proceeding.")
            continue
        action = next((a for a in plan["outreach"] if a["company"] == info["slug"]
                       and a["title"] == track["title"]), None)
        if not (action or plan["apply"]):
            continue
        kind = "outreach" if action else "application"
        row["approach"] = "Approved email only" if action else "Automatic Lever application"
        if used or not active():
            row.update(status="deferred", next_step="Recheck on a later authorized run.")
            continue
        folder = plans.root() / "pacing"
        try:
            ticket = engine.reserve(folder, kind, row["url"], info["slug"], recipient=action["to"] if action else "",
                                    hours=plan["hours"], days=plan["days"])
        except engine.Blocked as error:
            row.update(status="held", reason=str(error), next_step="Review the local history and waiting period.")
            continue
        used = True
        interrupted = False
        try:
            if action:
                status, reason = _outreach(row, info, action, plan["mail"], text, active, guard)
            else:
                status, reason = engine.submit(row["url"], text, attachment, track["contacts"], allowed=active,
                                               role=track["title"], location=track["location"], days=plan["days"])
        except KeyboardInterrupt:
            interrupted = True
            status, reason = "uncertain", _UNKNOWN
        except Exception:
            status, reason = "uncertain", _UNKNOWN
        # Record the observed outcome before the interruptible pacing commit.
        row.update(status=status, reason=reason + " ATS " + row["ats"]["status"] + ".", next_step={
            "submitted": "Keep the receipt. Only the CV and approved contact fields were submitted.",
            "sent": "Check Sent. The employer may still require a separate application.",
            "held": "Review the posting and local records yourself. This attempt will not repeat.",
            "uncertain": _UNKNOWN,
        }[status])
        try:
            engine.finish(folder, ticket, status)
        except engine.Blocked:
            report["errors"].append("Could not finalize the local action log. Check history before continuing.")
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
    guard = partial(plans.dispatch, token, plan, report["next_check"])
    mail = plan["mail"]
    if mail and mail.get("report_to"):
        if not active() or not reports.email(mail["account"], mail["service"], mail["report_to"],
                                             "Jobbird run " + report["run_id"], reports.render(report), guard=guard):
            report["errors"].append("Report email unconfirmed. Check Sent. No automatic retry.")
    if plan["sheet"]:
        if not active() or not reports.sheet(**plan["sheet"], report=report, guard=guard):
            report["errors"].append("Sheet append unconfirmed. Check the tab. No automatic retry.")
    _save(folder, report)


def once(expected=None):
    token, plan, slot, due = plans.claim(expected)
    if slot is None:
        report = _blank("waiting")
        report["next_check"] = due
        return report
    track = plan["tracks"][slot]
    report = _blank("automatic" if plan["apply"] or plan["outreach"] else "review")
    report["next_check"] = due
    report["target"] = track["title"]
    report["recommendations"].append("CV | " + plans.version(track["cv"]))
    if track["letter"]:
        report["recommendations"].append("Letter for manual review | " + plans.version(track["letter"]))

    def active():
        return time.time() < due and plans.allowed(token, plan)

    try:
        text, attachment = plans.read_cv(track)
    except (ValueError, OSError):
        report["errors"].append("Document changed or unavailable. Review the CV and letter in setup.")
        _deliver(report, token, plan, active)
        raise ValueError("Check the saved report.") from None
    evidence, gaps = [], []
    try:
        if not active():
            raise ValueError
        result = hunt.report(text, role=track["search"], crawl=hunt.find_spec("crawlee") is not None,
                             limit=50, evidence=evidence, confirmed=profiles.confirmed(track))
        report["coverage"] = result["coverage"]
        report["errors"].extend(result["errors"])
        file_check = ats.assess(text, attachment=attachment)
        report["jobs"] = [_row(job, track, file_check) for job in result["jobs"]]
        gaps = [(gap, row["url"]) for row in report["jobs"] if row["status"] == "held"
                for gap in row["suitability"]["gaps"] if gap["blocking"]][:8]
        if file_check["fixes"]:
            report["recommendations"].append("ATS check | " + file_check["fixes"][0])
    except (boards.BoardError, ValueError, OSError):
        report["errors"].append("Could not complete discovery. Check your network and installation.")
    limited = any(c["status"] == "rate_limited" for c in report["coverage"].values())
    profile = profiles.refresh(text, track, active=None if limited else active,
                               postings=evidence, gaps=gaps, errors=report["errors"])
    report["recommendations"].extend(profile["focus"][:1])
    if profile["questions"]:
        report["recommendations"].append("Review possible missing responsibilities locally with profile --review.")
    if profile["confirmed"]:
        report["recommendations"].append("Review your confirmed details for the next CV revision.")
    try:
        _actions(report, plan, track, text, attachment, active, partial(plans.dispatch, token, plan, due))
    except KeyboardInterrupt:
        report["errors"].append("Interrupted. Check the local record before taking another action.")
        _deliver(report, token, plan, active, local_only=True)
        raise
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


def arguments(commands):
    profile = commands.add_parser("profile", help="build Profile DNA offline", allow_abbrev=False)
    profile.add_argument("resume", type=Path)
    profile.add_argument("--role", action="append", default=[])
    profile.add_argument("--job", type=Path, help="compare a local job description and check ATS readiness")
    profile.add_argument("--draft", type=Path, help="with --review, make a new Word CV with selected details")
    profile.add_argument("--save", action="store_true", help="save or load one private role profile")
    profile.add_argument("--review", action="store_true", help="review and save missing details in a terminal")
    profile.add_argument("--json", action="store_true")
    parser = commands.add_parser("autopilot", help="configure a private local runner", allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("setup", allow_abbrev=False)
    setup.add_argument("cv", type=Path, nargs="?")
    setup.add_argument("--title")
    setup.add_argument("--location")
    setup.add_argument("--plan", type=Path)
    setup.add_argument("--apply", action="store_true")
    setup.add_argument("--research", action="store_true")
    for name in ("run", "demo", "report", "status", "stop"):
        item = sub.add_parser(name, allow_abbrev=False)
        if name == "run":
            item.add_argument("--loop", action="store_true", help="stay open and repeat while authorized")
        if name in ("demo", "report"):
            item.add_argument("--out", type=Path, help="new .csv or .xlsx file")
        if name != "stop":
            item.add_argument("--json", action="store_true")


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
        if args.action == "setup":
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
    except (ValueError, KeyError, IndexError, TypeError, OSError, sqlite3.Error, engine.Blocked,
            RecursionError, EOFError, KeyboardInterrupt):
        print("Jobbird stopped. Check your files, private directory and setup. See docs/autopilot.md.", file=sys.stderr)
        return 2
