"""Offline resume review. Only the CLI selects local files or saves a copy."""

import argparse
import json
import os
from pathlib import Path
import re
from typing import Literal, get_args

from . import cli, localfiles, resume


First = Literal["experience", "education", "skills", "projects"]
Style = Literal["classic", "compact"]
_FORMATS = (".txt", ".md", ".pdf", ".docx", ".json")
_TARGET_ERROR = "Choose a new local filename ending in .docx, .pdf, .json, .md or .txt."

_DEMO_RESUME = """Morgan Chen
Data Analyst
morgan.chen@example.test | 202-555-0146

Professional Summary
Data analyst who helps operations teams track orders and resolve billing errors.

Experience
Data Analyst | Example Supply | 2022 to present
- Trained 12 coordinators to review weekly order exceptions.
- Wrote SQL queries that cut weekly reconciliation from six hours to 45 minutes.

Reporting Assistant | Sample Distribution | 2020 to 2022
- Checked 300 invoices each month and flagged duplicate charges.
- Built an Excel tracker that reduced late invoices by 18 percent.

Skills
SQL, Excel, Python

Projects
Order audit
- Compared 500 sample orders with shipping records and found 14 missing deliveries.

Education
Bachelor of Science in Statistics | Example College | 2020"""

_DEMO_JOB = """Data Analyst
Use SQL to reconcile orders and build weekly dashboards in Tableau.
SQL and Tableau are required."""


class _Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error("Use each option only once.")
        setattr(namespace, self.dest, values)


def arguments(commands):
    parser = commands.add_parser("resume", help="review a resume offline and optionally save a local copy",
                                 description="Review only by default. Use --out to save one new local file.",
                                 allow_abbrev=False)
    parser.add_argument("source", metavar="SOURCE", nargs="?", help="local TXT, MD, DOCX, PDF or JobHawk v1 JSON")
    parser.add_argument("--text", metavar="PATH", action=_Once, help="local UTF-8 job posting in TXT or MD")
    parser.add_argument("--tailor", action="store_true", help="prioritize evidence for the posting")
    parser.add_argument("--first", choices=get_args(First), action=_Once, help="section to show first")
    parser.add_argument("--style", choices=get_args(Style), action=_Once, help="layout (default classic)")
    parser.add_argument("--out", metavar="PATH", action=_Once, help=_TARGET_ERROR)
    parser.add_argument("--demo", action="store_true", help="use a fictional resume and posting")
    parser.add_argument("--json", action="store_true", help="print the review as JSON")


def _local(value, suffixes):
    path = Path(value)
    if (value.startswith(("//", "\\\\")) or ":" in value[len(path.drive):]
            or not localfiles.safe_path(path) or path.suffix.lower() not in suffixes):
        raise ValueError
    return path


def _editable(path):
    document = json.loads(cli._guidance_text(path), object_pairs_hook=cli._unique)
    if (type(document) is not dict or document.keys() != {"version", "header", "sections"}
            or type(document["version"]) is not int or document["version"] != 1
            or type(document["sections"]) is not list
            or any(type(section) is not dict or section.keys() != {"heading", "lines"}
                   for section in document["sections"])):
        raise ValueError
    return document


def _check_text(value):
    if (type(value) is not str or len(value) > 100000 or not value.strip()
            or re.search(r"[\x00-\x08\x0e-\x1f\x7f]", value)):
        raise ValueError


def _save(document, style, target):
    from . import cv_export

    saved = cv_export.export(document, style, target)
    if (type(saved) is not dict or saved.keys() != {"format", "pages", "version", "verified"}
            or saved["verified"] is not True or saved["format"] != target.suffix[1:].lower()
            or type(saved["version"]) is not str or not re.fullmatch(r"[0-9a-f]{10}", saved["version"])
            or saved["pages"] is not None and (type(saved["pages"]) is not int or saved["pages"] < 1)):
        raise ValueError
    return saved


def render(report):
    from . import cv

    lines = cv.describe(report)
    if saved := report.get("export"):
        pages = saved["pages"]
        count = "" if pages is None else f" ({pages} {'page' if pages == 1 else 'pages'})"
        lines = [*lines, f"Saved {saved['format'].upper()} version {saved['version']}{count}. "
                 "Review the file before using it."]
    return "\n".join(lines)


def command(output, *, source=None, text=None, demo=False, resume_text=None, job_text=None,
            tailor=False, first=None, style="classic", out=None):
    if out is not None:
        try:
            target = _local(out, _FORMATS)
            if (resume_text is not None or job_text is not None or not out.isprintable()
                    or os.path.basename(out) != target.name
                    or any(target == Path(value) for value in (source, text) if value is not None)):
                raise ValueError
        except ValueError:
            output({"mode": "resume", "errors": [_TARGET_ERROR]})
            return 2
    try:
        attachment = None
        if demo:
            if any(value is not None for value in (source, text, resume_text, job_text)):
                raise ValueError
            resume_text, job_text = _DEMO_RESUME, _DEMO_JOB
        elif source is not None or text is not None:
            if source is None or (tailor and text is None) or resume_text is not None or job_text is not None:
                raise ValueError
            path = _local(source, _FORMATS)
            if text is not None:
                job_text = cli._guidance_text(_local(text, (".txt", ".md")))
            if path.suffix.lower() == ".json":
                resume_text = _editable(path)
            else:
                data, resume_text = resume.read_document(path)
                attachment = {"name": path.name, "buffer": data}
        else:
            _check_text(resume_text)
        if job_text is not None:
            _check_text(job_text)
        elif tailor:
            raise ValueError
        from . import cv
        document, report = cv.build(resume_text, job_text or "", tailor=tailor, first=first,
                                    style=style, attachment=attachment)
        if (type(document) is not dict or type(report) is not dict or report.get("mode") != "resume"
                or report.get("errors") != [] or report.get("style") != style or "export" in report):
            raise ValueError
    except (OSError, ValueError, TypeError, RecursionError):
        output(cli.guidance_error("resume"))
        return 2
    if out is not None:
        try:
            report = dict(report, export=_save(document, style, target))
        except ImportError:
            message = "PDF export needs the optional builder package. Run pip install '.[builder]'."
        except FileExistsError:
            message = "That file already exists. Choose a new local filename."
        except OSError:
            message = "Could not save or verify the file. Choose a new local filename in a writable folder."
        except ValueError:
            message = ("Could not save or verify the file. Check for unsupported characters "
                       "or try a new local TXT filename.")
        else:
            output(report)
            return 0
        output({"mode": "resume", "errors": [message]})
        return 2
    output(report)
    return 0
