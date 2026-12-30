"""Command line and JSON interface for Jobbird."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

from . import boards, config, search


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
    for command in (demo, live):
        command.add_argument("--json", action="store_true", help="print one JSON document")
    live.add_argument("--config", type=Path, default=Path("jobbird.toml"), help="default jobbird.toml")
    live.add_argument("--new", action="store_true", help="skip jobs previously shown from this directory")
    live.add_argument("--limit", type=_limit, default=20, help="show 1 to 100 jobs (default 20)")
    return parser.parse_args(argv)


def _render(report):
    if report["sample"]:
        lines = ["Jobbird demo | Offline sample data with fictional jobs and links"]
    else:
        lines = [f"Jobbird search | {report['boards_succeeded']}/{report['boards_total']} boards read"]
    lines.extend(f"Error | {message}" for message in report["errors"])
    if report["jobs"]:
        lines.extend([report["ranking"], "Locations are listing text. Check eligibility with the employer."])
        for job in report["jobs"]:
            lines.extend(["", f"{job['title']} at {job['company']} | {job['provider']}/{job['slug']}",
                          job["location"] or "Location not listed",
                          f"Score {job['score']} | " + " | ".join(job["reasons"]), job["url"]])
    elif report["boards_succeeded"]:
        lines.append("No new matches." if report["new_only"] else "No matches.")
    return "\n".join(lines)


def main(argv=None, *, on_report=None) -> int:
    args = _arguments(argv)
    report = {
        "mode": args.mode, "sample": args.mode == "demo", "new_only": getattr(args, "new", False),
        "ranking": search.RANKING, "boards_total": 0, "boards_succeeded": 0,
        "errors": [], "jobs": [],
    }

    def emit(status):
        if on_report is None:
            print(json.dumps(report) if args.json else _render(report), flush=True)
        else:
            on_report(report)
        return status

    if args.mode == "demo":
        report["jobs"] = search.demo()
        return emit(0)
    try:
        settings = config.load(args.config)
    except OSError:
        report["errors"].append("Cannot read config file. Check --config (default jobbird.toml).")
        return emit(2)
    except ValueError as exc:
        report["errors"].append(f"Invalid config. {exc}")
        return emit(2)

    report["boards_total"] = len(settings.boards)
    candidates = []
    for board in settings.boards:
        try:
            for job in boards.read(board):
                candidate = search.match(settings, board, job)
                if candidate:
                    candidates.append(candidate)
        except (boards.BoardError, OSError) as exc:
            reason = str(exc) if isinstance(exc, boards.BoardError) else "Could not read board"
            report["errors"].append(f"{board.provider}/{board.slug} | {reason}")
        else:
            report["boards_succeeded"] += 1
    if not report["boards_succeeded"]:
        return emit(1)

    output_started = False
    try:
        with search.select(args.config, candidates, args.new, args.limit) as jobs:
            report["jobs"] = jobs
            output_started = True
            emit(0)
    except (sqlite3.Error, OSError, UnicodeEncodeError):
        if output_started:
            message = "Could not finish writing the report or saving history."
            if on_report is None:
                print(message, file=sys.stderr)
            else:
                report["errors"].append(message)
                return emit(1)
            return 1
        report["errors"].append("Could not access .jobbird history beside the config.")
        return emit(1)
    return 0
