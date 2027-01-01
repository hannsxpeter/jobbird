"""Plain-text JobHawk digests and private, text-only spreadsheet exports."""

from collections import Counter
import csv
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unicodedata
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from . import pay
from .delivery import _append, email, validate_email, validate_sheet
from . import resume, routing


__all__ = ["rows", "export", "render", "email", "sheet", "validate_email", "validate_sheet"]

HIMALAYAS = "Remote job data from Himalayas | https://himalayas.app"

_COLUMNS = (
    ("status", "Status", 18), ("company", "Company", 26), ("title", "Title", 36),
    ("location", "Location", 22), ("fit", "Fit", 14), ("effort", "Effort", 16),
    ("approach", "Approach", 32), ("reason", "Reason", 46), ("next_step", "Next step", 46),
    ("url", "Job URL", 44), ("cv", "CV", 25), ("letter", "Cover letter", 25),
    ("run_id", "Run ID", 24), ("checked_at", "Checked at (UTC)", 26), ("mode", "Mode", 16),
)
_NEXT = {
    "submitted": "Keep the application confirmation for your records.",
    "sent": "Check Sent for the message. An email alone does not confirm an application.",
    "uncertain": "Do not retry until you check the employer portal or Sent for confirmation.",
    "recommended": "Verify the opening and review your materials before applying.",
    "manual": "Check the employer's instructions and complete the remaining steps yourself.",
    "held": "Resolve the hold before proceeding.",
    "deferred": "Recheck eligibility and the deadline before proceeding.",
    "skipped": "Review the reason before reconsidering this job.",
}
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")


def _text(value):
    if type(value) is not str or len(value) > 32767 or len(value.encode("utf-16-le", "surrogatepass")) > 65534:
        raise ValueError("Use plain text up to 32,767 UTF-16 units per cell.")
    return _ILLEGAL.sub("", value)


def _items(values):
    if type(values) is not list or len(values) > 1000:
        raise ValueError("Use a list of up to 1,000 entries.")
    return values.copy()


def _selected_versions(raw):
    # A fixed plan can have a filename identical to a generated version label.
    if raw.get("selected_documents") is not True:
        return ""
    cv, letter = raw.get("cv", ""), raw.get("letter", "")
    if not re.fullmatch(r"(?:Original CV|Tailored CV\.docx) \[[0-9a-f]{10}\]", cv):
        return ""
    if re.fullmatch(r"Cover letter\.(?:docx|txt) \[[0-9a-f]{10}\]", letter):
        return cv + " | " + letter
    return cv


def _profile_summary(match, *, document=False):
    """Explain a local choice without copying profile text from the report."""
    if type(match) is not dict:
        return ""
    key, family = match.get("key"), match.get("family")
    counts = [match.get(field) for field in ("duties", "skills", "signals")]
    if any(type(n) is not int or not 0 <= n <= 100000 for n in counts) or type(key) is not str:
        return ""
    if document:
        if not re.fullmatch(r"R[0-9]{3}", key) or not 1 <= int(key[1:]) <= 128:
            return ""
        label = f"Resume | {key}"
    else:
        if not re.fullmatch(r"P[0-9]{3}", key) or type(family) is not str or family not in resume.ROLE_TITLES:
            return ""
        label = f"Profile DNA | {key} | {family}"
    duties, skills, _ = counts
    return (f"{label} | {duties} shared {'duty' if duties == 1 else 'duties'}"
            f" | {skills} shared {'skill' if skills == 1 else 'skills'}")


def _snapshot(report, *, local=False):
    if type(report) is not dict:
        raise ValueError("Expected a JobHawk report.")
    info = {key: _text(report.get(key, "")) for key, _, _ in _COLUMNS[-3:]}
    jobs = []
    size = 0
    for raw in _items(report.get("jobs")):
        status = raw.get("status") if type(raw) is dict else None
        if type(status) is not str or len(status) > 16 or status not in _NEXT:
            raise ValueError("Each job needs a recorded JobHawk status.")
        job = {"status": status}
        job.update((key, _text(raw.get(key, ""))) for key, _, _ in _COLUMNS[1:-3])
        job.update(info)
        size += sum(map(len, job.values()))
        if size > 2_000_000:
            raise ValueError("Report exceeds two million characters.")
        # Only the local digest can see these additions. All spreadsheet formats
        # and the email digest share the fixed column projection above.
        if local is True:
            if "salary" in raw:
                job["salary"] = raw["salary"]
            if summary := _profile_summary(raw.get("profile_match")):
                job["profile_summary"] = summary
            if source := _profile_summary(raw.get("resume_match"), document=True):
                job["resume_summary"] = source
            if versions := _selected_versions(raw):
                job["versions"] = versions
        jobs.append(job)
    return info, jobs


def rows(report: dict) -> list[list[str]]:
    """Return a header and one text row per recorded job, in report order."""
    _, jobs = _snapshot(report)
    return [[label for _, label, _ in _COLUMNS]] + [list(job.values()) for job in jobs]


def sheet(account: str, spreadsheet_id: str, tab: str, report: dict, *, guard=None) -> bool:
    """Append one approved snapshot, including its header. False can mean unknown."""
    try:
        validate_sheet(account, spreadsheet_id, tab)
        table = rows(report)
    except ValueError:
        return False
    options = {} if guard is None else {"guard": guard}
    return _append(account, spreadsheet_id, tab, table, **options)


def _short(value, limit=140):
    line = " ".join("".join(c for c in value if unicodedata.category(c) != "Cf").split())
    return line if len(line) <= limit else line[:limit - 3].rstrip() + "..."


def _details(job):
    status = job["status"]
    heading = {"recommended": "Next eligible (recommended)", "manual": "Manual review"}.get(
        status, status.capitalize())
    lines = [" | ".join(filter(None, (heading, _short(job["company"], 55), _short(job["title"], 75),
                                      _short(job["location"], 40))))]
    facts = [f"{name} {_short(job[key], 28)}" for name, key in (("Fit", "fit"), ("Effort", "effort"))
             if job[key]]
    if job["approach"] and job["approach"] not in (job["next_step"], HIMALAYAS):
        facts.append(_short(job["approach"], 72))
    if facts:
        lines.append(" | ".join(facts))
    if "profile_summary" in job:
        lines.append(job["profile_summary"])
    if "resume_summary" in job:
        lines.append(job["resume_summary"])
    if "versions" in job:
        lines.append("Selected | " + job["versions"])
    if job["reason"]:
        lines.append(_short(job["reason"], 105))
    step = _short(job["next_step"])
    if status in ("uncertain", "sent") or not step:
        lines.append(_NEXT[status])
    if step:
        lines.append("Next | " + step)
    if job["url"]:
        # A shortened link can point somewhere else.
        url = job["url"]
        lines.append(url if len(url) <= 220 and _short(url, 220) == url else "See the full URL in the job row.")
    return "\n".join(lines)


def used_himalayas(parts):
    part = parts.get("himalayas")
    return type(part) is dict and part.get("status") not in (None, "skipped")


def directory_summary(selection):
    """Show selected board IDs only in local previews and reports."""
    if type(selection) is not dict or selection.keys() != {"eligible", "selected"}:
        raise ValueError
    eligible, selected = selection["eligible"], selection["selected"]
    if type(selected) is not list or type(eligible) is not int or not len(selected) <= eligible <= 10**9:
        raise ValueError
    if selected:
        routing.validate(["boards"], selected)
    return f"Directory | {eligible} eligible | Selected " + (", ".join(selected) or "none")


def _coverage(parts):
    if type(parts) is not dict or len(parts) > 100:
        raise ValueError("Use up to 100 coverage entries.")
    labels = []
    for name, part in parts.copy().items():
        accepted = None
        if type(part) is dict:
            accepted = part.get("accepted")
            part = part.get("status")
        if type(part) is str:
            value = _short(_text(part).replace("_", " "), 24)
        elif type(part) is int and 0 <= part <= 10**9:
            value = str(part)
        else:
            continue
        if name in routing.PROVIDERS and type(accepted) is int and 0 <= accepted <= 10**9:
            value += f" ({accepted} accepted)"
        labels.append(f"{_short(_text(name), 30)} {value}")
    limit = len(routing.PROVIDERS) if "directory" in parts else 4
    if len(labels) > limit:
        labels = labels[:limit] + [f"{len(labels) - limit} more sources"]
    return " | ".join(labels)


def render(report: dict, *, local=True) -> str:
    """Show recorded outcomes separately and prioritize unresolved actions."""
    info, jobs = _snapshot(report, local=local)
    counts = Counter(job["status"] for job in jobs)
    lines = [" | ".join(["JobHawk"] + [_short(v, 48) for v in info.values() if v]),
             " | ".join([f"{len(jobs)} job" + ("" if len(jobs) == 1 else "s")] +
                        [f"{counts[s]} {s}" for s in _NEXT if counts[s] or s in ("submitted", "sent")])]
    if coverage := _coverage(report.get("coverage", {})):
        lines.append("Coverage | " + coverage)
        if used_himalayas(report["coverage"]):
            lines.append(HIMALAYAS)
    if local and report.get("holds"):
        lines.append(f"On hold | {len(report['holds'])} across recent runs | jobhawk autopilot holds")
    if local and "directory" in report:
        lines.append(directory_summary(report["directory"]))
    if local and (research := report.get("research")):
        states = ("local-only", "pending", "done", "unavailable")
        if type(research) is not dict or any(research.get(k) not in states for k in ("past", "prospective")):
            raise ValueError("Expected research progress.")
        lines.append(f"Research | Past {research['past']} | Prospective {research['prospective']} | "
                     "See profile --review locally.")
    for key, label in (("errors", "Issue"), ("recommendations", "Recommendation")):
        items = _items(report.get(key, []))
        for value in items[:3]:
            lines.append(label + " | " + _short(_text(value), 95))
        if len(items) > 3:
            lines.append(f"{len(items) - 3} more {key} in the full report.")
    if not jobs:
        lines.append("Review source coverage and any errors before changing your search.")
    # Keep the parent's ranking within each status. Reserve space for each kind
    # of action before filling the digest with second and subsequent matches.
    order = ("uncertain", "recommended", "manual", "held", "deferred", "submitted", "sent", "skipped")
    groups = [[job for job in jobs if job["status"] == status] for status in order]
    ordered = [group[0] for group in groups if group]
    ordered.extend(job for group in groups for job in group[1:])
    digest = "\n".join(lines)
    entries = []
    budget = 3950 - len(digest)  # Leave room for an omission count.
    for job in ordered[:8]:
        entry = "\n\n" + _details(job)
        if len(entry) > budget:
            break
        entries.append(entry)
        budget -= len(entry)
    # Never displace action details to make space for an estimate.
    for index, entry in enumerate(entries):
        digest += entry
        if "salary" in ordered[index]:
            line = "\n" + pay.describe(ordered[index]["salary"])
            if len(line) <= budget:
                digest += line
                budget -= len(line)
    remaining = len(jobs) - len(entries)
    if remaining:
        noun = "job" if remaining == 1 else "jobs"
        digest += f"\n\n{remaining} more {noun} in the full report."
    return digest


def _csv_cell(value):
    # Quoting alone does not disable formulas when a CSV is opened in Excel.
    for char in value:
        if char in "=+-@\t\r\n＝＋－＠":
            return "'" + value
        if not char.isspace() and unicodedata.category(char) != "Cf":
            break
    return value


_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_PARTS = {
    "[Content_Types].xml": f"""<Types xmlns="{_PACKAGE}/content-types">
      <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
      <Default Extension="xml" ContentType="application/xml"/>
      <Override PartName="/xl/workbook.xml" ContentType="{_MIME}.sheet.main+xml"/>
      <Override PartName="/xl/worksheets/sheet1.xml" ContentType="{_MIME}.worksheet+xml"/>
      <Override PartName="/xl/styles.xml" ContentType="{_MIME}.styles+xml"/>
    </Types>""",
    "_rels/.rels": f"""<Relationships xmlns="{_PACKAGE}/relationships">
      <Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/>
    </Relationships>""",
    "xl/workbook.xml": f"""<workbook xmlns="{_MAIN}" xmlns:r="{_REL}">
      <bookViews><workbookView activeTab="0"/></bookViews>
      <sheets><sheet name="JobHawk" sheetId="1" r:id="rId1"/></sheets>
    </workbook>""",
    "xl/_rels/workbook.xml.rels": f"""<Relationships xmlns="{_PACKAGE}/relationships">
      <Relationship Id="rId1" Type="{_REL}/worksheet" Target="worksheets/sheet1.xml"/>
      <Relationship Id="rId2" Type="{_REL}/styles" Target="styles.xml"/>
    </Relationships>""",
    "xl/styles.xml": f"""<styleSheet xmlns="{_MAIN}">
      <fonts count="2">
        <font><sz val="11"/><color rgb="FF183347"/><name val="Calibri"/></font>
        <font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
      </fonts>
      <fills count="4">
        <fill><patternFill patternType="none"/></fill>
        <fill><patternFill patternType="gray125"/></fill>
        <fill><patternFill patternType="solid"><fgColor rgb="FF145669"/></patternFill></fill>
        <fill><patternFill patternType="solid"><fgColor rgb="FFEBF5F5"/></patternFill></fill>
      </fills>
      <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
      <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
      <cellXfs count="4">
        <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
        <xf numFmtId="49" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1"
            applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" indent="1"/></xf>
        <xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"
            applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
        <xf numFmtId="49" fontId="0" fillId="3" borderId="0" xfId="0" applyNumberFormat="1"
            applyFill="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
      </cellXfs>
      <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
    </styleSheet>""",
}


def _xlsx(stream, table):
    area = f"A1:O{len(table)}"
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as package:
        for name, xml in _PARTS.items():
            package.writestr(name, xml)
        with package.open("xl/worksheets/sheet1.xml", "w") as sheet:
            sheet.write(f"""<worksheet xmlns="{_MAIN}">
              <dimension ref="{area}"/>
              <sheetViews><sheetView showGridLines="0" workbookViewId="0">
                <pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>
                <selection pane="bottomLeft" activeCell="A2" sqref="A2"/>
              </sheetView></sheetViews>
              <sheetFormatPr defaultRowHeight="16"/>
              <cols>""".encode())
            for i, (_, _, width) in enumerate(_COLUMNS, 1):
                sheet.write(f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>'.encode())
            sheet.write(b"</cols><sheetData>")
            for number, row in enumerate(table, 1):
                style = 1 if number == 1 else 2 + number % 2
                height = ' ht="28" customHeight="1"' if number == 1 else ""
                sheet.write(f'<row r="{number}"{height}>'.encode())
                for i, value in enumerate(row):
                    ref = chr(65 + i) + str(number)
                    # Escape literal Excel character codes as well as XML markup.
                    text = re.sub(r"_(?=x[0-9A-Fa-f]{4}_)", "_x005F_", value)
                    text = escape(text, {"\r": "&#13;"})
                    sheet.write((f'<c r="{ref}" s="{style}" t="inlineStr"><is>'
                                 f'<t xml:space="preserve">{text}</t></is></c>').encode())
                sheet.write(b"</row>")
            sheet.write(f'</sheetData><autoFilter ref="{area}"/></worksheet>'.encode())


def _private(path, flags):
    if os.name != "nt":
        return os.open(path, flags, 0o600)

    # Windows ignores the Unix owner bits. Create with a protected owner and
    # SYSTEM DACL so the file never inherits a shared folder's read access.
    import ctypes as ct
    from ctypes import wintypes as win
    import msvcrt

    class SecurityAttributes(ct.Structure):
        _fields_ = [("size", win.DWORD), ("descriptor", win.LPVOID), ("inherit", win.BOOL)]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    convert = ct.WinDLL("advapi32", use_last_error=True).ConvertStringSecurityDescriptorToSecurityDescriptorW
    descriptor = win.LPVOID()
    if not convert("D:P(A;;FA;;;OW)(A;;FA;;;SY)", 1, ct.byref(descriptor), None):
        raise ct.WinError(ct.get_last_error())
    try:
        attrs = SecurityAttributes(ct.sizeof(SecurityAttributes), descriptor, False)
        kernel.CreateFileW.restype = win.HANDLE
        # GENERIC_WRITE, exclusive sharing, CREATE_NEW, FILE_ATTRIBUTE_NORMAL
        handle = kernel.CreateFileW(path, 0x40000000, 0, ct.byref(attrs), 1, 0x80, None)
        if handle == win.HANDLE(-1).value:
            raise ct.WinError(ct.get_last_error())
    finally:
        kernel.LocalFree(descriptor)
    try:
        return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(win.HANDLE(handle))
        raise


def export(report: dict, path: Path) -> None:
    """Publish a complete new file in an existing directory, never replacing a name."""
    if not isinstance(path, Path) or path.suffix.lower() not in (".csv", ".xlsx"):
        raise ValueError("Choose a new .csv or .xlsx file.")
    if os.name == "nt" and ":" in path.name:
        raise ValueError("Choose a regular report file.")
    table = rows(report)
    target = path.parent.resolve(strict=True) / path.name
    with TemporaryDirectory(dir=target.parent) as folder:
        fresh = Path(folder) / "report"
        csv_file = path.suffix.lower() == ".csv"
        with open(fresh, "x" if csv_file else "xb", opener=_private,
                  encoding="utf-8-sig" if csv_file else None, newline="" if csv_file else None) as stream:
            if csv_file:
                writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
                for row in table:
                    writer.writerow(map(_csv_cell, row))
            else:
                _xlsx(stream, table)
            stream.flush()
            os.fsync(stream.fileno())
        # A competing writer or even a dangling symlink makes this fail atomically.
        os.link(fresh, target)
