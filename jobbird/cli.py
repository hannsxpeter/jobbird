"""Command line and JSON interface for Jobbird."""

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import sys

from . import alerts, boards, config, discovery, resume, search


def _limit(value):
    number = int(value)
    if not 1 <= number <= 100:
        raise argparse.ArgumentTypeError("limit must be between 1 and 100")
    return number


def _arguments(argv):
    parser = argparse.ArgumentParser(prog="jobbird", allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    demo = commands.add_parser("demo", help="show fictional jobs offline", allow_abbrev=False)
    live = commands.add_parser("search", help="read configured public boards", allow_abbrev=False)
    auto = commands.add_parser("discover", help="find jobs from a resume", allow_abbrev=False)
    auto.add_argument("resume", type=Path, help="path to a TXT, MD, DOCX or text PDF resume")
    auto.add_argument("--alerts", type=Path, help="JSON file of public job links from alerts")
    for command in (demo, live, auto):
        command.add_argument("--json", action="store_true", help="print one JSON document")
    live.add_argument("--config", type=Path, default=Path("jobbird.toml"), help="default jobbird.toml")
    for command in (live, auto):
        command.add_argument("--new", action="store_true", help="skip jobs previously shown from this directory")
        command.add_argument("--limit", type=_limit, default=20, help="show 1 to 100 jobs (default 20)")
    return parser.parse_args(argv)


def _show_location(job):
    value = job["location"]
    if job["provider"] == "himalayas" and len(value) > 200:
        return "Remote | See the listing or --json for full country and time zone restrictions."
    return value or "Location not listed"


def _render(report):
    if report["sample"]:
        lines = ["Jobbird demo | Offline sample data with fictional jobs and links"]
    else:
        lines = [f"Jobbird search | {report['boards_succeeded']}/{report['boards_total']} boards read"]
    if "profile" in report:
        lines.extend(["Roles | " + ", ".join(report["profile"]["titles"]),
                      "Skills | " + (", ".join(report["profile"]["keywords"]) or "None identified"),
                      report["attribution"]])
        if report["alert_links"]:
            lines.append(f"Alerts | {report['alerts_found']}/{report['alert_links']} IDs on public boards before filters")
    lines.extend(f"Error | {message}" for message in report["errors"])
    if report["jobs"]:
        lines.extend([report["ranking"], "Locations are listing text. Check eligibility with the employer."])
        for job in report["jobs"]:
            lines.extend(["", f"{job['title']} at {job['company']} | {job['provider']}/{job['slug']}",
                          _show_location(job),
                          f"Score {job['score']} | " + " | ".join(job["reasons"]), job["url"]])
    elif report["boards_succeeded"]:
        lines.append("No new matches." if report["new_only"] else "No matches.")
    return "\n".join(lines)


def _find(report, settings, groups):
    candidates = []
    queries = report.get("profile", {}).get("titles", [])
    report["boards_total"] = len(queries) + len(settings.boards) + len(groups)

    def add(source, job, from_alert=False):
        candidate = search.match(settings, source, job)
        if candidate:
            if from_alert:
                candidate[1]["reasons"].append("Alert ID found on public board")
            candidates.append(candidate)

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

    return run(args.mode, on_report or output, config_path=getattr(args, "config", None),
               resume_path=getattr(args, "resume", None), alerts_path=getattr(args, "alerts", None),
               new=getattr(args, "new", False), limit=getattr(args, "limit", 20),
               terminal=on_report is None)


def run(mode, output, *, config_path=None, resume_path=None, alerts_path=None,
        resume_text=None, alert_links=None, new=False, limit=20, terminal=False):
    """Shared command and local MCP entry point. File paths come from startup arguments."""
    report = {
        "mode": mode, "sample": mode == "demo", "new_only": new,
        "ranking": search.RANKING, "boards_total": 0, "boards_succeeded": 0,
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
    if mode == "discover":
        try:
            if resume_text is None:
                if resume_path is None:
                    raise ValueError("Pass resume_text or start Jobbird with --resume.")
                resume_text = resume.read_resume(resume_path)
                history_at = resume_path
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
        )
        settings = replace(profile, titles=resume.aliases(profile.titles))
    else:
        try:
            settings = config.load(config_path)
        except OSError:
            report["errors"].append("Cannot read config file. Check --config (default jobbird.toml).")
            return emit(2)
        except ValueError as exc:
            report["errors"].append(f"Invalid config. {exc}")
            return emit(2)

    candidates = _find(report, settings, groups)
    if not report["boards_succeeded"]:
        return emit(1)

    output_started = False
    try:
        with search.select(history_at, candidates, new, limit) as jobs:
            report["jobs"] = jobs
            output_started = True
            emit(0)
    except (sqlite3.Error, OSError, UnicodeEncodeError):
        if output_started:
            message = "Could not finish writing the report or saving history."
            if terminal:
                print(message, file=sys.stderr)
            else:
                report["errors"].append(message)
                return emit(1)
            return 1
        report["errors"].append("Could not access local .jobbird history.")
        return emit(1)
    return 0
