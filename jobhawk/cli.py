"""Command line and JSON interface for JobHawk."""

import argparse
from dataclasses import replace
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

from . import alerts, boards, config, discovery, fit, links, preparation, priority, research
from . import resume, review, routing, search, shortlist, storage, watch


_DEFAULT_LIMIT = object()
_GUIDANCE_ERRORS = {
    "resume": "Check the resume, posting, section and style. Tailoring requires a posting.",
    "practice": "Check the resume, title, posting and duration. Use 10, 20 or 45 minutes.",
    "pipeline": "Check the pipeline records and dates. Use YYYY-MM-DD for dates.",
    "feeds": "Check the resume, selected sources, age and result limit.",
    "harness": "Run jobhawk harness to list names. Choose one format. --prompt and --skill require a name.",
    "timeline": "Check the timeline action and its arguments.",
}


def guidance_error(mode):
    return {"mode": mode, "errors": [_GUIDANCE_ERRORS[mode]]}


def _limit(value):
    number = int(value)
    if not 1 <= number <= 100:
        raise argparse.ArgumentTypeError("limit must be between 1 and 100")
    return number


def _days(value):
    number = int(value)
    if not 1 <= number <= 365:
        raise argparse.ArgumentTypeError("cooldown must be between 1 and 365 days")
    return number


def _interval(value):
    hours = int(value)
    if not 1 <= hours <= 168:
        raise argparse.ArgumentTypeError("interval must be between 1 and 168 hours")
    return hours


def _arguments(argv):
    argv = sys.argv[1:] if argv is None else argv

    class Parser(argparse.ArgumentParser):
        def error(self, message):
            # Even the root parser can quote paths after a misplaced flag.
            mode = argv[0] if argv and argv[0] in commands.choices else next(
                (arg for arg in argv if arg in _GUIDANCE_ERRORS), None)
            if mode in (None, "autopilot") and "autopilot" in argv and "inbox" in argv:
                message = "Check the Autopilot inbox options."
                if "--json" in argv:
                    print(json.dumps({"error": message}))
                    self.exit(2)
            if mode == "applications":
                message = "Check the applications options."
                if "--json" in argv:
                    print(json.dumps({"error": message, "rows": []}))
                    self.exit(2)
            if mode in _GUIDANCE_ERRORS:
                if "--json" in argv:
                    print(json.dumps(guidance_error(mode)))
                    self.exit(2)
                message = _GUIDANCE_ERRORS[mode]
            super().error(message)

    parser = Parser(prog="jobhawk", allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    from . import cv_command, feeds, harness, pilot, timeline
    pilot.arguments(commands)
    cv_command.arguments(commands)
    feeds.arguments(commands)
    harness.arguments(commands)
    timeline.arguments(commands)
    demo = commands.add_parser("demo", help="show fictional jobs offline", allow_abbrev=False)
    lab = commands.add_parser("autoresearch", help="test ranking or email preferences offline", allow_abbrev=False)
    source = lab.add_mutually_exclusive_group(required=True)
    source.add_argument("dataset", nargs="?", type=Path, help="local JSON preference pairs")
    source.add_argument("--demo", action="store_true", help="run both fictional experiments")
    practice = commands.add_parser("practice", help="practice an interview offline", allow_abbrev=False)
    practice.add_argument("resume", nargs="?", type=Path, help="local resume")
    practice.add_argument("--title", help="job title")
    practice.add_argument("--text", type=Path, help="local UTF-8 posting text")
    practice.add_argument("--minutes", choices=("10", "20", "45"), help="practice duration (default 20)")
    pipeline = commands.add_parser("pipeline", help="review a supplied pipeline offline", allow_abbrev=False)
    pipeline.add_argument("records", nargs="?", type=Path, help="anonymous snapshots or an Autopilot JSON report")
    pipeline.add_argument("--as-of", metavar="YYYY-MM-DD", help="review date (default today)")
    pipeline.add_argument("--compare-cv", type=Path, action="append", metavar="PATH",
                          help="compare one local CV with short version labels in an Autopilot report")
    for command in (practice, pipeline):
        command.add_argument("--demo", action="store_true", help="use only a fictional offline example")
    rehearsal = commands.add_parser(
        "linkedin-lab", help="rehearse Easy Apply or draft a message offline", allow_abbrev=False,
        description="Experimental, educational use only. No LinkedIn access, submission or sending.")
    rehearsal.add_argument("action", choices=("apply", "message"))
    hunter = commands.add_parser(
        "hunter", help="preview one Hunter lookup or use your connected account", allow_abbrev=False)
    hunter.add_argument("action", choices=("find", "pattern", "verify", "count"))
    hunter.add_argument("--composio-account", metavar="ALIAS",
                        help="request one interactive lookup with this connected Hunter account")
    for command in (rehearsal, hunter):
        inputs = command.add_mutually_exclusive_group(required=True)
        inputs.add_argument("--input", type=Path, help="local JSON object for one request")
        inputs.add_argument("--demo", action="store_true", help="use a fictional offline example")
        command.add_argument("--json", action="store_true", help="print one JSON document")
    live = commands.add_parser("search", help="read configured public boards", allow_abbrev=False)
    auto = commands.add_parser("discover", help="find remote jobs and public alert matches from a resume", allow_abbrev=False)
    scout = commands.add_parser(
        "scout", help="find openings across the public web and major hiring platforms", allow_abbrev=False,
        description="One read-only search using a generic role. Exa is the default. "
                    "Local SearXNG at http://127.0.0.1:8080/search needs JSON enabled and forwards queries "
                    "to its configured engines. Check those engines if you want to exclude Exa.",
        epilog="Starter boards | " + ", ".join(routing.DEFAULT_BOARDS))
    scout.add_argument("resume", type=Path)
    preview = scout.add_mutually_exclusive_group()
    preview.add_argument("--index", type=Path, help="use saved public results keyed by web or platform instead of Exa")
    pilot.search_arguments(scout, preview)
    scout.add_argument("--crawlee", action="store_true", help="also check up to six public ATS board feeds")
    scout.add_argument("--salary-profile", type=Path, help="private salary preferences in a local JSON file")
    scout.add_argument("--json", action="store_true")
    scout.add_argument("--limit", type=_limit, default=10)
    monitor = commands.add_parser("watch", help="check the web, LinkedIn and remote feed for new matches", allow_abbrev=False)
    for command in (auto, monitor):
        command.add_argument("resume", type=Path, help="path to a TXT, MD, DOCX or text PDF resume")
        command.add_argument("--alerts", type=Path, help="JSON file of public job links from alerts")
    schedule = monitor.add_mutually_exclusive_group()
    schedule.add_argument("--once", action="store_true", help="check once and exit")
    schedule.add_argument("--interval-hours", type=_interval, metavar="N",
                          help="wait 1 to 168 hours after each check (default 24)")
    monitor.add_argument("--limit", type=_limit, default=5, help="show 1 to 100 new jobs per check (default 5)")
    monitor.add_argument("--json", action="store_true", help="print one JSON line per check")
    inspect = commands.add_parser("inspect", help="check a posting and its form", allow_abbrev=False)
    prepare = commands.add_parser("prepare", help="review materials for one job without submitting", allow_abbrev=False)
    prepare.add_argument("resume", type=Path)
    prepare.add_argument("--letter", type=Path, help="optional local cover letter, same formats as resume")
    apply = commands.add_parser("apply", help="review one application or opt in to one automatic run",
                                allow_abbrev=False)
    apply.add_argument("resume", type=Path, help="local DOCX or text PDF to attach")
    apply.add_argument("urls", nargs="*", metavar="URL", help="one verified posting, up to 10 with --auto-submit")
    apply.add_argument("--auto-submit", action="store_true",
                       help="authorize one exact list in the terminal, then submit eligible jobs without more prompts")
    apply.add_argument("--scout", action="store_true",
                       help="find up to 3 strong hosted matches, including public Workday checks (requires crawl)")
    apply.add_argument("--employer-api", action="store_true",
                       help="one Greenhouse, Ashby or Workable job with employer-issued API access")
    log = commands.add_parser("applications", help="view, check or record local applications", allow_abbrev=False)
    action = log.add_mutually_exclusive_group()
    action.add_argument("--record", metavar="URL", help="record an application you submitted elsewhere")
    action.add_argument("--check", metavar="URL", help="check one job and company against local history")
    action.add_argument("--sync-log", metavar="ABSOLUTE_PATH",
                        help="import one local Markdown log and refresh it on future checks")
    action.add_argument("--stop-log-sync", action="store_true", help="stop reading the log and keep history")
    action.add_argument("--receipt-plan", choices=("gmail", "outlook"), action="append",
                        help="print read-only search queries for the connected log (requires --json)")
    action.add_argument("--sync-receipts", choices=("gmail", "outlook"), action="append",
                        help="read sanitized receipt assertions from stdin for the connected log (requires --json)")
    action.add_argument("--reserve-browser", metavar="URL",
                        help="reserve locally before an authorized outside application, requires --company")
    action.add_argument("--confirm-browser", metavar="URL",
                        help="record a verified receipt for your browser reservation, requires --company")
    log.add_argument("--dry-run", action="store_true", help="preview --sync-log or --sync-receipts without saving")
    log.add_argument("--json", action="store_true", help="print history or a log sync summary as JSON")
    log.add_argument("--limit", type=_limit, help="list the latest 1 to 100 entries")
    for cmd in (apply, log):
        cmd.add_argument("--cooldown-days", type=_days, default=7 if cmd is apply else None,
                         help="days to wait after this attempt (1 to 365)")
        cmd.add_argument("--company", help="shared company alias for one posting, required for LinkedIn")
    inspect.add_argument("--resume", type=Path, help="optional resume to compare")
    for command in (inspect, prepare):
        command.add_argument("url", help="public posting URL")
        command.add_argument("--text", type=Path, help="local UTF-8 posting text, disables network")
        command.add_argument("--fields", type=Path, help="JSON list of visible form labels, disables network")
    linkedin = commands.add_parser("linkedin", help="find public LinkedIn jobs and hiring posts", allow_abbrev=False)
    linkedin.add_argument("resume", type=Path)
    linkedin.add_argument("--offline", action="store_true", help="build manual searches without any web requests")
    linkedin.add_argument("--limit", type=_limit, default=5, help="maximum indexed leads per kind (default 5)")
    linkedin.add_argument("--saved", type=Path, help="review a JSON list of shared leads offline")
    for command in (linkedin, monitor):
        command.add_argument("--agent-reach", action="store_true",
                             help="use an installed Agent Reach CLI for public index searches")
    rank = commands.add_parser("rank", help="rank supplied openings offline from a resume", allow_abbrev=False)
    rank.add_argument("resume", type=Path)
    rank.add_argument("openings", type=Path, help="JSON array of public openings")
    live.add_argument("--resume", type=Path, help="compare work examples as well as saved preferences")
    for command in (live, auto, monitor, rank):
        command.add_argument("--feedback", type=Path, help="test ranking preferences and use a validated winner")
    for command in (demo, live, auto, inspect, prepare, linkedin, rank, lab, practice, pipeline):
        command.add_argument("--json", action="store_true", help="print one JSON document")
    live.add_argument("--config", type=Path, default=Path("jobhawk.toml"), help="default jobhawk.toml")
    for command in (live, auto):
        command.add_argument("--new", action="store_true", help="skip jobs previously shown from this directory")
        command.add_argument("--limit", type=_limit, default=20, help="show 1 to 100 jobs (default 20)")
    args = parser.parse_args(argv)
    if args.mode == "harness" and args.name is None and (args.prompt or args.skill):
        parser.error(_GUIDANCE_ERRORS["harness"])
    if args.mode == "autopilot" and args.action == "inbox":
        if (len(args.plan or args.sync) != 1 or args.json != 1 or args.dry_run > 1
                or args.plan and args.dry_run):
            parser.error("Invalid inbox options.")
    if args.mode == "applications":
        mail = args.receipt_plan or args.sync_receipts
        if mail and (len(mail) != 1 or not args.json or args.receipt_plan and args.dry_run
                     or args.company is not None or args.limit is not None or args.cooldown_days is not None):
            parser.error("Invalid receipt options.")
        args.limit = args.limit or 20
        args.cooldown_days = args.cooldown_days or 7
    if getattr(args, "discover_companies", False):
        if args.provider or getattr(args, "plan", None) or getattr(args, "index", None):
            parser.error("--discover-companies cannot be combined with --provider, --plan or --index")
        args.provider = ["directory", "himalayas", "boards"]
    elif getattr(args, "no_exa", False):
        args.provider = ["himalayas", "boards"]
    return args


def _show_location(job):
    value = job["location"]
    if job["provider"] == "himalayas" and len(value) > 200:
        return "Remote | See the listing or --json for full country and time zone restrictions."
    return value or "Location not listed"


def _read_input(path, *, json_list=False):
    with path.open("rb") as stream:
        data = stream.read(512 * 1024 + 1)
    if len(data) > 512 * 1024:
        raise ValueError("Input file exceeds 512 KiB.")
    try:
        text = data.decode("utf-8-sig")
        if not json_list:
            return text
        rows = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("Expected UTF-8 text and valid JSON for lists.") from None
    if not isinstance(rows, list):
        raise ValueError("Expected a JSON array.")
    return rows


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _one_record(path):
    try:
        data = json.loads(_read_input(path), object_pairs_hook=_unique)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, RecursionError):
        pass
    raise ValueError("Use one UTF-8 JSON object up to 512 KiB with no duplicate keys.")


def _guidance_text(path):
    # As for resumes, verify the opened handle and avoid waiting for a pipe.
    def opener(name, flags):
        return os.open(name, flags | getattr(os, "O_NONBLOCK", 0))

    with open(path, "rb", opener=opener) as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError
        data = stream.read(512 * 1024 + 1)
    if len(data) > 512 * 1024:
        raise ValueError
    return data.decode("utf-8-sig")


def guidance_command(mode, output, *, demo=False, resume_path=None, text_path=None, records_path=None,
                     resume_text=None, title=None, job_text=None, minutes=None, records=None, as_of=None):
    """Only CLI arguments can select local files or a fictional example."""
    try:
        if demo:
            if any(value is not None for value in (resume_path, text_path, records_path, resume_text,
                                                   title, job_text, minutes, records, as_of)):
                raise ValueError
            from . import coach, pipeline
            report = (coach if mode == "practice" else pipeline).demo()
        elif mode == "practice":
            if minutes is None:
                minutes = 20
            if type(minutes) is not int or minutes not in (10, 20, 45):
                raise ValueError
            if type(title) is not str or len(title) > 500 or not title.strip() or not title.isprintable():
                raise ValueError
            if resume_path is not None or text_path is not None:
                if resume_path is None or text_path is None:
                    raise ValueError
                resume_text = resume.read_resume(resume_path)
                job_text = _guidance_text(text_path)
            if any(type(s) is not str or len(s) > 100000 or not s.strip() for s in (resume_text, job_text)):
                raise ValueError
            from . import coach
            report = coach.practice(resume_text, title, job_text, minutes=minutes)
        else:
            if as_of is not None and (type(as_of) is not str or len(as_of) != 10
                                      or date.fromisoformat(as_of).isoformat() != as_of):
                raise ValueError
            if records_path is not None:
                records = json.loads(_guidance_text(records_path), object_pairs_hook=_unique)
            if type(records) is list:
                if len(records) > 500:
                    raise ValueError
            elif records_path is None or type(records) is not dict:
                raise ValueError
            from . import pipeline
            report = pipeline.analyze(records, as_of=as_of)
        if type(report) is not dict or report.get("mode") != mode or report.get("errors"):
            raise ValueError
    except (OSError, ValueError, TypeError, RecursionError):
        output(guidance_error(mode))
        return 2
    output(report)
    return 0


def _outreach(args, on_report):
    from . import hunter, linkedin_lab

    is_lab = args.mode == "linkedin-lab"
    action = args.action
    code = 0
    try:
        if is_lab:
            if args.demo:
                report = linkedin_lab.rehearse(action, linkedin_lab.DEMO[action])
            else:
                from . import ledger
                from .apply import _folder
                folder = _folder() if action == "apply" else None
                with ledger.rehearsal():
                    report = linkedin_lab.rehearse(action, _one_record(args.input), folder=folder)
            if report["status"] == "blocked":
                code = 1
        elif args.composio_account is not None:
            if args.demo or on_report is not None:
                raise ValueError("Use one input file in your local terminal for a Hunter lookup.")
            report = hunter.lookup(action, _one_record(args.input), account=args.composio_account)
        elif args.demo:
            report = hunter.example(action)
        else:
            report = hunter.preview(action, _one_record(args.input))
    except ValueError as exc:
        report = {"mode": args.mode, "action": action, "status": "error", "errors": [str(exc)]}
        if is_lab:
            report.update(warning=linkedin_lab.WARNING, submitted=False, sent=False)
        code = 2

    if on_report is not None:
        on_report(report)
    elif args.json:
        print(json.dumps(report))
    elif code == 2:
        if is_lab:
            print(linkedin_lab.WARNING)
        print(report["errors"][0])
    else:
        print((linkedin_lab if is_lab else hunter).render(report))
    return code


def _terms(evidence):
    if evidence is None:
        return ["No posting text available for comparison."]
    if "terms" in evidence:
        return ["Posting terms | " + (", ".join(evidence["terms"]) or "None recognized")]
    return ["In both | " + (", ".join(evidence["matched"]) or "None recognized"),
            "Not seen in resume | " + (", ".join(evidence["not_seen"]) or "None recognized")]


def _readiness(item):
    if result := item.get("suitability"):
        yield f"Screening outlook | {result['outlook']} | {result['explanation']}"
        for gap in result["gaps"][:4]:
            yield f"Gap | {gap['requirement']} | {gap['action']}"
    if ats := item.get("ats"):
        yield "ATS | " + ats["status"] + " | " + " ".join(ats["fixes"][:2])


def _render_review(report):
    lines = ["JobHawk | " + report["mode"]]
    lines.extend("Error | " + message for message in report["errors"])
    if "coverage" in report:
        source = {"exa": "Exa web search", "agent_reach": "Agent Reach via Exa",
                  "assistant_index": "Assistant web results"}[report["source"]]
        lines.append(f"{report['role']} | {source} | Unverified. Check the employer posting.")
        for kind, section in report["coverage"].items():
            label = "Jobs" if kind == "job" else "Hiring posts"
            lines.extend(["", f"{label} | {section['status']}"])
            if section["status"] == "ok" and not section["accepted"]:
                lines.append("No qualifying results in this search.")
            for lead in report["leads"]:
                if lead["kind"] == kind:
                    lines.extend([f"#{lead['rank']} {lead['headline']}", lead["published"] or "Publication date unknown",
                                  lead["url"], *_terms(lead["skills"]), *priority.describe(lead["decision"])])
    elif "searches" in report:
        if report["searches"]:
            lines.append("Open these searches yourself. Saved leads are unverified.")
        else:
            lines.append("No recognized role for searches. Only supplied, unverified leads were compared.")
        for item in report["searches"]:
            lines.extend(["", item["title"], "Jobs | " + item["jobs"], "Hiring posts | " + item["posts"],
                          "People | " + item["people"]])
        for lead in report["leads"]:
            lines.extend(["", f"#{lead['rank']} {lead['kind']} | {lead['url']}",
                          *_terms(lead["skills"]), *priority.describe(lead["decision"])])
    lines.extend(_readiness(report))
    if "preparation" in report:
        plan, decision = report["preparation"], report["decision"]
        lines.append("Application review | Nothing submitted")
        if "title" in report:
            lines.append(" | ".join(filter(None, [report["title"], report["location"]])))
        lines.append(f"Fit | {decision['fit'].capitalize()} | {decision['fit_reason']}")
        if plan["state"] != "stop" and decision["route"] != "unknown":
            lines.append("Route | " + decision["route"].replace("_", " "))
        lines.extend(preparation.describe(plan))
        if step := report.get("application"):
            lines.append(f"Application | {step['mode']} | {step['instructions']}")
    elif "link" in report:
        info, form = report["link"], report["form"]
        lines.extend([info["provider"] + " | " + report["source"], info["url"]])
        if "title" in report:
            lines.extend([report["title"] + " | " + report["location"], report["posting_url"]])
        elif report["source"] == "link_only":
            lines.append("Listing unverified. Use --text or --fields for an offline review.")
        lines.extend(_terms(report["skills"]))
        lines.extend(priority.describe(report["decision"]))
        if form["source"] == "unknown":
            lines.append("Form unknown. Check the employer's application page.")
        else:
            lines.append(f"Form | {form['source']} | {form['required']} required, "
                         f"{form['optional']} optional, {form['unspecified']} unspecified")
            for field in form["questions"]:
                state = {True: "Required", False: "Optional", None: "Unspecified"}[field["required"]]
                lines.append(f"{state} | {field['kind']} | {field['label']} | {', '.join(field['types'])}")
    if report["mode"] in ("inspect", "prepare"):
        lines.extend(review.render_guide(report))
    return "\n".join(lines)


def _preview_available(report):
    return bool(report["jobs"]) or any(row["status"] in ("ok", "empty") for row in report["coverage"].values())


def scout_command(output, *, resume_path=None, resume_text=None, index=None, hits=None, crawl=False, limit=10,
                  providers=None, local=False, salary_profile=None):
    from . import coach, hunt, pay

    try:
        salary = pay.load(salary_profile) if local else None
        preview = {}
        if providers is not None:
            if index is not None or hits is not None:
                raise ValueError("Choose saved results or a live preview.")
            board_ids = list(routing.DEFAULT_BOARDS) if "boards" in providers else []
            routing.validate(providers, board_ids)
            preview = dict(providers=providers, board_ids=board_ids)
        if resume_text is None:
            if not resume_path:
                raise ValueError("Pass a resume or start JobHawk with --resume.")
            resume_text = resume.read_resume(resume_path)
        if index is not None:
            try:
                hits = json.loads(_read_input(index))
                if not isinstance(hits, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                raise ValueError("Use a UTF-8 JSON object of public search results up to 512 KiB.") from None
        evidence = []
        options = preview.copy()
        if local and crawl and hits is None:
            options["evidence"] = evidence
        report = hunt.report(resume_text, hits=hits, limit=limit, crawl=crawl, **options)
        jobs = report["jobs"]
        if preview and "himalayas" in providers:
            # Compare the same listing paths as discovery, preserving full attribution links in the report.
            jobs = [dict(job, url=job["url"].partition("?")[0]) if job["provider"] == "himalayas" else job
                    for job in jobs]
        report["trends"] = coach.trends(jobs)
        if local:
            report = dict(report, jobs=pay.annotate(report["jobs"], resume_text, salary, evidence))
    except (ValueError, OSError) as exc:
        output({"mode": "scout", "errors": [str(exc) if isinstance(exc, ValueError) else "Cannot read input."]})
        return 2
    output(report)
    if preview:
        return int(not _preview_available(report))
    return int(not any(row["status"] == "ok" for row in report["coverage"].values()))


def review_command(mode, output, *, resume_path=None, resume_text=None, url=None,
                   job_text=None, fields=None, saved=None, text_path=None, fields_path=None, saved_path=None,
                   offline=False, limit=5, index_hits=None, openings_path=None, openings=None,
                   feedback_path=None, feedback=None, letter_path=None, letter_text=None, use_reach=False):
    try:
        if resume_text is None and resume_path is not None:
            resume_text = resume.read_resume(resume_path)
        if mode in ("linkedin", "rank"):
            if resume_text is None:
                raise ValueError("Pass resume_text or start JobHawk with --resume.")
            if mode == "rank":
                from . import coach
                if openings_path is not None:
                    openings = _read_input(openings_path, json_list=True)
                report = {"mode": mode, "source": "supplied", "ranking": priority.RANKING,
                          "errors": []}
                weight = research.configure(report, feedback_path, feedback)
                report["jobs"] = shortlist.rank(resume_text, openings, weight=weight)
                report["trends"] = coach.trends(report["jobs"])
            else:
                if saved_path is not None:
                    saved = _read_input(saved_path, json_list=True)
                report = review.linkedin(resume_text, saved, offline=offline, limit=limit,
                                         index_hits=index_hits, use_reach=use_reach)
        else:
            if text_path is not None:
                job_text = _read_input(text_path)
            if fields_path is not None:
                fields = _read_input(fields_path, json_list=True)
            if letter_path is not None:
                try:
                    letter_text = resume.read_resume(letter_path)
                except ValueError:
                    raise ValueError("Cannot read the letter. Use a text, Markdown, DOCX or text PDF file.") from None
            report = review.inspect_job(url, resume_text=resume_text, job_text=job_text, fields=fields,
                                        prepare=mode == "prepare", letter_text=letter_text)
    except (ValueError, OSError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Cannot read an input file."
        output({"mode": mode, "errors": [message]})
        return 2
    output(report)
    if "coverage" in report:
        return int(not any(part["status"] == "ok" for part in report["coverage"].values()))
    return int(bool(report["errors"]))


def _render(report):
    if report["mode"] in ("resume", "practice", "pipeline"):
        if report.get("errors"):
            return "\n".join(report["errors"])
        if report["mode"] == "resume":
            from . import cv_command
            return cv_command.render(report)
        from . import coach, pipeline
        return (coach if report["mode"] == "practice" else pipeline).render(report)
    if report["mode"] == "autoresearch":
        return research.render(report)
    if report["mode"] in ("inspect", "linkedin", "prepare"):
        return _render_review(report)
    if report["mode"] == "scout":
        if "coverage" not in report:
            return "\n".join(report["errors"])
        preview = report["source"] == "fallback"
        label = "Read-only preview" if preview else report["source"]
        lines = [f"JobHawk | {report['role']} | {label}"]
        for provider, data in report["coverage"].items():
            name = "Open web" if provider == "web" else provider
            unit = "lead" if preview and data["accepted"] == 1 else "leads"
            lines.append(f"{name} | {data['status']} | {data['accepted']} {unit}")
        if "directory" in report:
            from . import reports
            lines.append(reports.directory_summary(report["directory"]))
        if credit := report.get("attribution"):
            lines.append(credit)
        if summary := report.get("boards"):
            lines.append(f"Public boards | {summary['checked']} checked, {summary['failed']} unavailable, "
                         f"{summary['verified']} matching postings")
    elif report["mode"] == "rank":
        lines = ["JobHawk | Offline comparison of supplied evidence"]
        if report["errors"]:
            return "\n".join(lines + report["errors"])
    elif report["sample"]:
        lines = ["JobHawk demo | Offline sample data with fictional jobs and links"]
    elif report["mode"] == "watch":
        checked = report["checked_at"].replace("T", " ").replace("+00:00", " UTC")
        lines = [f"JobHawk watch | {checked} | "
                 f"{report['boards_succeeded']}/{report['boards_total']} boards read"]
        if coverage := report["coverage"]:
            source = "Agent Reach via Exa" if report.get("linkedin_source") == "agent_reach" else "Exa"
            if web := coverage.get("web"):
                lines.append(f"Open web via {source} | {web['status']} | {web['accepted']} leads")
            lines.append(f"LinkedIn via {source} | Jobs {coverage['job']['status']} | "
                         f"Hiring posts {coverage['post']['status']}")
    else:
        lines = [f"JobHawk search | {report['boards_succeeded']}/{report['boards_total']} boards read"]
    if "profile" in report:
        lines.extend(["Roles | " + ", ".join(report["profile"]["titles"]),
                      "Skills | " + (", ".join(report["profile"]["keywords"]) or "None identified"),
                      report["attribution"]])
        if report["alert_links"]:
            lines.append(f"Alerts | {report['alerts_found']}/{report['alert_links']} IDs on public boards before filters")
    lines.extend(f"Error | {message}" for message in report["errors"])
    if "experiment" in report:
        lines.append(research.summary(report["experiment"]))
    if "trends" in report:
        from . import coach
        lines.append(coach.render_trends(report["trends"]))
    checks = report.get("form_checks")
    if checks and checks["attempted"]:
        lines.append(f"Greenhouse forms | {checks['attempted']} checked, {checks['failed']} unavailable")
    if report["jobs"]:
        lines.extend([report["ranking"], "Estimates only. Check eligibility and hidden steps with the employer."])
        for job in report["jobs"]:
            source = job["provider"] + ("/" + job["slug"] if "slug" in job else "")
            if job["provider"] in ("unknown", "web"):
                source = "Open web" if report["mode"] in ("scout", "watch") else "supplied"
            indexed = source == "Open web" or (report["mode"] == "watch" and job["provider"] == "linkedin")
            separator = " | " if indexed else " at "
            lines.extend(["", f"#{job['rank']} {job['title']}{separator}{job['company']} | {source}",
                          _show_location(job), job["url"], *priority.describe(job["decision"])])
            if "slug" in job:
                lines.append(f"Score {job['score']} | " + " | ".join(job["reasons"]))
            if "skills" in job:
                lines.extend(_terms(job["skills"]))
            lines.extend(_readiness(job))
            if report["mode"] == "scout" and "salary" in job:
                from . import pay
                lines.append(pay.describe(job["salary"]))
            if step := job.get("application"):
                lines.append(f"Application | {step['mode']} | {step['instructions']}")
            if job.get("review_url"):
                lines.append("Review link | " + job["review_url"])
    elif report["mode"] == "scout" and report["source"] == "fallback":
        lines.append("No matches." if _preview_available(report) else "All selected sources unavailable.")
    elif report["mode"] == "scout":
        lines.append("No usable leads. Check the source statuses above.")
    elif watch.available(report):
        if not report.get("history_error"):
            lines.append("No new matches." if report["new_only"] else "No matches.")
    elif report["mode"] == "watch" and report["coverage"]:
        lines.append("All sources unavailable.")
    return "\n".join(lines)


def _find(report, settings, groups, resume_terms=None, person=None):
    candidates = []
    queries = report.get("profile", {}).get("titles", [])
    report["boards_total"] = len(queries) + len(settings.boards) + len(groups)

    def add(source, job, from_alert=False):
        candidate = search.match(settings, source, job, person=person, resume_terms=resume_terms, rank=True)
        if candidate:
            if from_alert:
                candidate[1]["reasons"].append(search.ALERT_REASON)
            check = review.review_url(source, job)
            if check:
                candidate[1]["review_url"] = check
            original = job.description if check and source.provider == "greenhouse" else ""
            candidates.append((*candidate, original))

    for title in queries:
        try:
            for source, job in discovery.read_himalayas(title):
                add(source, job)
        except (boards.BoardError, OSError) as exc:
            reason = str(exc) if isinstance(exc, boards.BoardError) else "Could not read feed"
            report["errors"].append(f"Himalayas / {title} | {reason}")
            if reason == "HTTP 429":
                report["errors"].append("Himalayas rate limit reached. Stopped feed queries.")
                break
        else:
            report["boards_succeeded"] += 1

    for board in (*settings.boards, *groups):
        wanted = groups.get(board)
        try:
            for job in boards.read(board):
                if wanted is not None:
                    key = job.external_id.lower()
                    if key not in wanted:
                        continue
                    wanted.remove(key)
                    report["alerts_found"] += 1
                add(board, job, wanted is not None)
        except (boards.BoardError, OSError) as exc:
            reason = str(exc) if isinstance(exc, boards.BoardError) else "Could not read board"
            report["errors"].append(f"{board.provider}/{board.slug} | {reason}")
        else:
            report["boards_succeeded"] += 1
    return candidates


def main(argv=None, *, on_report=None) -> int:
    args = _arguments(argv)

    def output(report):
        print(json.dumps(report) if args.json else _render(report), flush=True)

    if args.mode in ("autopilot", "profile"):
        from . import pilot
        return 2 if on_report is not None else pilot.command(args)
    if args.mode == "harness":
        from . import harness
        return 2 if on_report is not None else harness.command(args)
    if args.mode in ("feeds", "timeline"):
        from . import feeds, timeline
        if on_report is not None:
            return 2
        return (feeds if args.mode == "feeds" else timeline).command(args)
    if args.mode in ("linkedin-lab", "hunter"):
        return _outreach(args, on_report)
    if args.mode == "resume":
        from . import cv_command
        if args.out is not None and on_report is not None:
            return 2
        return cv_command.command(on_report or output, source=args.source, text=args.text, demo=args.demo,
                                  tailor=args.tailor, first=args.first, style=args.style or "classic", out=args.out)
    if args.mode == "practice":
        return guidance_command("practice", on_report or output, demo=args.demo, resume_path=args.resume,
                                title=args.title, text_path=args.text,
                                minutes=int(args.minutes) if args.minutes is not None else None)
    if args.mode == "pipeline":
        if args.compare_cv is not None:
            from . import receipts
            return 2 if on_report is not None else receipts.command(args)
        return guidance_command("pipeline", on_report or output, demo=args.demo,
                                records_path=args.records, as_of=args.as_of)
    if args.mode == "scout":
        if on_report is not None and args.salary_profile is not None:
            return 2
        return scout_command(on_report or output, resume_path=args.resume, index=args.index,
                             limit=args.limit, crawl=args.crawlee, providers=args.provider,
                             local=on_report is None, salary_profile=args.salary_profile)
    if args.mode in ("apply", "applications"):
        if on_report is not None:
            return 2
        from . import apply
        if args.mode == "applications":
            return apply.history(args)
        return apply.command(args.resume, args.urls, auto=args.auto_submit, scout=args.scout,
                             employer_api=args.employer_api, days=args.cooldown_days, company=args.company)
    if args.mode == "autoresearch":
        return research.command(on_report or output, path=args.dataset, demo=args.demo)
    if args.mode == "watch":
        return watch.repeat(run, on_report or output, once=args.once, interval_hours=args.interval_hours or 24,
                            resume_path=args.resume, alerts_path=args.alerts, limit=args.limit,
                            feedback_path=args.feedback, use_reach=args.agent_reach)
    if args.mode in ("inspect", "prepare", "linkedin", "rank"):
        return review_command(args.mode, on_report or output, resume_path=args.resume,
                              openings_path=getattr(args, "openings", None), feedback_path=getattr(args, "feedback", None),
                              letter_path=getattr(args, "letter", None), use_reach=getattr(args, "agent_reach", False),
                              offline=getattr(args, "offline", False), limit=getattr(args, "limit", 5),
                              url=getattr(args, "url", None), text_path=getattr(args, "text", None),
                              fields_path=getattr(args, "fields", None), saved_path=getattr(args, "saved", None))
    return run(args.mode, on_report or output, config_path=getattr(args, "config", None),
               resume_path=getattr(args, "resume", None), alerts_path=getattr(args, "alerts", None),
               new=getattr(args, "new", False), limit=getattr(args, "limit", 20),
               feedback_path=getattr(args, "feedback", None), terminal=on_report is None)


def run(mode, output, *, config_path=None, resume_path=None, alerts_path=None,
        resume_text=None, alert_links=None, new=False, limit=_DEFAULT_LIMIT, terminal=False,
        feedback_path=None, feedback=None, use_reach=False):
    """Shared command and local MCP entry point. File paths come from startup arguments."""
    if limit is _DEFAULT_LIMIT:
        limit = 5 if mode == "watch" else 20
    if mode == "watch":
        new = True
    report = {
        "mode": mode, "sample": mode == "demo", "new_only": new,
        "ranking": priority.RANKING, "boards_total": 0, "boards_succeeded": 0,
        "errors": [], "jobs": [],
    }

    def emit(status):
        output(report)
        return status

    if mode == "demo":
        report["jobs"] = search.demo()
        return emit(0)
    groups = {}
    history_at = config_path
    if mode == "watch":
        report.update(checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), coverage={})
        history_at = config_path or resume_path or Path("jobhawk.toml")
        if type(limit) is not int or not 1 <= limit <= 100:
            report["errors"].append("Use an integer limit from 1 to 100.")
            return emit(2)
    if mode in ("discover", "watch") and resume_text is None and resume_path is not None:
        history_at = resume_path
    try:
        if history_at is not None:
            storage.directory(history_at.parent)
        weight = research.configure(report, feedback_path, feedback)
    except ValueError as exc:
        report["errors"].append(str(exc))
        return emit(2)
    if mode in ("discover", "watch"):
        try:
            if resume_text is None:
                if resume_path is None:
                    raise ValueError("Pass resume_text or start JobHawk with --resume.")
                resume_text = resume.read_resume(resume_path)
            profile = resume.infer(resume_text)
            if not profile.titles or not set(profile.titles) <= resume.ROLE_TITLES:
                raise ValueError("Cannot identify a supported job title.")
            if alerts_path is not None:
                groups = alerts.group(alerts.load(alerts_path))
            elif alert_links is not None:
                groups = alerts.group(alert_links)
        except OSError:
            report["errors"].append("Cannot read the resume or alerts file.")
            return emit(2)
        except ValueError as exc:
            report["errors"].append(str(exc))
            return emit(2)
        report.update(
            profile={"titles": list(profile.titles), "keywords": list(profile.keywords)},
            attribution="Remote job data from Himalayas | https://himalayas.app",
            alert_links=sum(map(len, groups.values())), alerts_found=0,
            linkedin_searches=links.searches(profile.titles),
        )
        settings = replace(profile, titles=resume.aliases(profile.titles))
    else:
        try:
            settings = config.load(config_path)
            if resume_text is None and resume_path is not None:
                resume_text = resume.read_resume(resume_path)
        except OSError:
            report["errors"].append("Cannot read config file or resume. Check --config (default jobhawk.toml) and --resume.")
            return emit(2)
        except ValueError as exc:
            report["errors"].append(f"Invalid config. {exc}")
            return emit(2)

    try:
        person = fit.profile(resume_text) if resume_text is not None else None
        terms = resume.resume_skills(resume_text) if resume_text is not None else None
    except ValueError as exc:
        report["errors"].append(str(exc))
        return emit(2)
    candidates = _find(report, settings, groups, terms, person)
    if mode == "watch":
        candidates = watch.combine(report, candidates, profile, terms, person, use_reach=use_reach)
    if not watch.available(report):
        return emit(1)

    output_started = False
    try:
        report["form_checks"] = {"attempted": 0, "failed": 0}
        with search.select(history_at, candidates, new, limit, report["form_checks"],
                           person=person, terms=terms, settings=settings, weight=weight) as jobs:
            report["jobs"] = jobs
            output_started = True
            emit(0)
    except storage.UpgradeRequired as exc:
        report["history_error"] = True
        report["errors"].append(str(exc))
        return emit(2)
    except (sqlite3.Error, OSError, UnicodeEncodeError):
        if output_started:
            message = "Could not finish writing the report or saving history."
            if terminal:
                print(message, file=sys.stderr)
            else:
                report["errors"].append(message)
                return emit(1)
            return 1
        if mode == "watch":
            report["history_error"] = True
        report["errors"].append("Could not access local .jobhawk history.")
        return emit(1)
    return 0
