"""Explicitly enrolled local runner. No external writes from ordinary search or MCP."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from tempfile import NamedTemporaryFile
import time

from . import (apply, ats, boards, engine, fit, hunt, ledger, mailapply, pay, plans, platforms, priority,
               profiles, reports, research_sources, routing, storage, suitability)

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
    elif (job["provider"] in platforms.BROWSER and step["mode"] == "assisted"
          and decision["status"] == "open" and decision["fit"] == "strong"
          and decision["constraints"] == "clear" and decision["route"] == "form"
          and job["title"].casefold() == track["title"].casefold()):
        name = platforms.BROWSER[job["provider"]]
        row.update(status="recommended", next_step=f"Check the {name} form for automatic eligibility. CV only.")
    if row["status"] == "manual":
        row["next_step"] += " Review the listed CV and include a letter only if requested."
    if job["url"].startswith("https://himalayas.app/"):
        row["approach"] = reports.HIMALAYAS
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
        if info["provider"] != "lever":
            raise ValueError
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


def _actions(report, plan, track, text, attachment, active, guard, *, emails):
    used = False
    enrolled = platforms.enrollment(plan.get("platforms", ["lever"])) if plan["apply"] else []
    for row in report["jobs"]:
        if row["status"] != "recommended":
            continue
        email = emails.get(row["url"])
        try:
            info = apply._target(row["url"], False)
            provider = info["provider"]
            slug = platforms.board(info)
            if (info["url"] != row["url"] or (not email and provider != "workable" and slug != row["company"])
                    or row["title"].casefold() != track["title"].casefold()
                    or (track["location"] and row["location"] != track["location"])):
                raise ValueError
            ledger.check(apply._folder(), row["url"])
        except (ValueError, ledger.Blocked):
            row.update(status="held", reason="Check the application history, company cooldown or job link.",
                       next_step="Check local records before proceeding.")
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
        if used or not active():
            row.update(status="deferred", next_step="Recheck on a later authorized run.")
            continue
        folder = plans.root() / "pacing"
        try:
            ticket = engine.reserve(folder, kind, row["url"], slug, recipient=recipient,
                                    hours=plan["hours"], days=plan["days"], platforms=scope)
        except engine.Blocked as error:
            row.update(status="held", reason=str(error), next_step="Review the local history and waiting period.")
            continue
        used = True
        interrupted = False
        try:
            if email:
                status, reason = mailapply.send(row, info, email, plan, track, text, attachment, active=active,
                                                guard=guard, folder=folder, ticket=ticket, due=report["next_check"])
            elif action:
                status, reason = _outreach(row, info, action, plan["mail"], text, active, guard)
            else:
                contacts = track["contacts"].copy()
                allowed = active
                dispatch = None
                if provider == "lever":
                    contacts.pop("first_name", None)
                    contacts.pop("last_name", None)
                else:
                    def allowed(folder=folder, ticket=ticket):
                        return engine.pending(folder, ticket) and active()

                    @contextmanager
                    def dispatch(check, folder=folder, ticket=ticket, due=report["next_check"]):
                        # The guard already owns the plan transaction. Calling
                        # active() here would try to lock it a second time.
                        with guard() as enabled:
                            yield (enabled is True and engine.pending(folder, ticket) is True
                                   and check() is True and time.time() < due)

                status, reason = engine.submit(row["url"], text, attachment, contacts, allowed=allowed,
                                               role=track["title"], location=track["location"], days=plan["days"],
                                               platforms=enrolled, dispatch=dispatch)
        except KeyboardInterrupt:
            interrupted = True
            status, reason = "uncertain", _UNKNOWN
        except Exception:
            status, reason = "uncertain", _UNKNOWN
        # Record the observed outcome before the interruptible pacing commit.
        row.update(status=status, reason=reason + " ATS " + row["ats"]["status"] + ".", next_step={
            "submitted": "Keep the receipt. Only the CV and approved contact fields were submitted.",
            "sent": ("Check Sent and wait for employer confirmation. Do not resubmit." if email else
                     "Check Sent. The employer may still require a separate application."),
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
    rules = mailapply.for_track(working, track)
    display = mailapply.report_track(track) if rules else track
    report = _blank("automatic" if plan["apply"] or plan["outreach"] or plan.get("email_applications") else "review")
    report["next_check"] = due
    report["target"] = track["title"]
    report["recommendations"].append("CV | " + plans.version(display["cv"]))
    if track["letter"]:
        report["recommendations"].append("Letter for manual review | " + plans.version(display["letter"]))

    def active():
        return time.time() < due and plans.allowed(token, plan)

    def guard():
        return plans.dispatch(token, plan, due)

    try:
        text, attachment = plans.read_cv(track)
    except (ValueError, OSError):
        report["errors"].append("Document changed or unavailable. Review the CV and letter in setup.")
        _deliver(report, token, plan, active)
        raise ValueError("Check the saved report.") from None
    evidence, gaps, verified, emails = [], [], [], {}
    research = {}
    if "research_providers" in plan:
        research = dict(research_providers=plan["research_providers"], unavailable=[])
    try:
        if not active():
            raise ValueError
        enrolled = platforms.enrollment(plan.get("platforms", ["lever"])) if plan["apply"] else []
        crawl = hunt.find_spec("crawlee") is not None
        workday_tenants = {company for provider, company in rules if provider == "workday"}

        def verify_workday(tenant, url):
            return ("workday" in enrolled or tenant in workday_tenants) and active()

        search = {}
        if "search_providers" in plan:
            search = dict(providers=plan["search_providers"], board_ids=plan["fallback_boards"], active=active)
            if "directory" in plan["search_providers"]:
                search["directory_round"] = slot // len(tracks)
        workday = verify_workday if "workday" in enrolled or workday_tenants else None
        result = hunt.report(text, role=track["search"], crawl=crawl,
                             limit=50, evidence=evidence, confirmed=profiles.confirmed(track),
                             verify_workday=workday, **search)
        report["coverage"], limited = _coverage(result, plan.get("search_providers"))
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
        file_check = ats.assess(text, attachment=attachment)
        rows = [_row(job, display, file_check) for job in result["jobs"]]
        if not crawl:
            evidence = []
        emails = mailapply.prepare(rules, track, result["jobs"], rows, evidence)
        report["jobs"] = rows
        if crawl:
            verified = result["jobs"]
        else:
            for row in rows:
                if row["status"] == "recommended":
                    row.update(status="held", next_step="Restore the crawl extra before automatic actions.")
        gaps = [(gap, row["url"]) for row in report["jobs"] if row["status"] == "held"
                for gap in row["suitability"]["gaps"] if gap["blocking"]][:8]
        if file_check["fixes"]:
            report["recommendations"].append("ATS check | " + file_check["fixes"][0])
    except (boards.BoardError, ValueError, OSError):
        limited = True
        report["errors"].append("Could not complete discovery. Check your network and installation.")
    profile = profiles.refresh(text, track, active=active, limited=limited, jobs=verified,
                               prospects=plan.get("prospects"), guard=guard,
                               postings=evidence, gaps=gaps, errors=report["errors"], **research)
    report["research"] = {kind: profile[kind]["status"] for kind in ("past", "prospective")}
    report["recommendations"].extend(profile["focus"][:1])
    if profile["questions"]:
        report["recommendations"].append("Review possible missing responsibilities locally with profile --review.")
    if profile["confirmed"]:
        report["recommendations"].append("Review your confirmed details for the next CV revision.")
    try:
        _actions(report, working, track, text, attachment, active, guard, emails=emails)
    except KeyboardInterrupt:
        report["errors"].append("Interrupted. Check the local record before taking another action.")
        _deliver(report, token, plan, active, local_only=True)
        raise
    report = dict(report, jobs=pay.annotate(report["jobs"], text, tracks[index].get("salary", {}), evidence))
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
    setup.add_argument("--title")
    setup.add_argument("--location")
    search = setup.add_mutually_exclusive_group()
    search.add_argument("--plan", type=Path, help="JSON plan with optional search_providers and fallback_boards. "
                        "Omitting search_providers keeps Exa only")
    search_arguments(setup, search)
    setup.add_argument("--apply", action="store_true")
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
    for name in ("run", "demo", "report", "status", "stop"):
        item = sub.add_parser(name, allow_abbrev=False)
        if name == "run":
            item.add_argument("--loop", action="store_true", help="stay open and repeat while authorized")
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
    except storage.UpgradeRequired as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (ValueError, KeyError, IndexError, TypeError, OSError, sqlite3.Error, engine.Blocked,
            RecursionError, EOFError, KeyboardInterrupt):
        print("JobHawk stopped. Check your files, private directory and setup. See docs/autopilot.md.", file=sys.stderr)
        return 2
