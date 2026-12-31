"""Review up to 500 supplied stage snapshots without consulting application history."""

from datetime import date, datetime, timedelta, timezone
from importlib import resources
import json
import re


_LIMIT = 500
_FIELDS = {"id", "stage", "date", "channel"}
_STEPS = {
    "submitted": "Check application status in your records or the portal.",
    "sent": "Check Sent and any receipt. Do not resend.",
    "uncertain": "Check the portal or Sent for a receipt. Do not retry.",
    "interview": "Review the interview time and prepare questions.",
    "offer": "Review the written terms and decision deadline.",
}
_STAGES = (*_STEPS, "rejected", "withdrawn")
_CHANNELS = ("form", "email", "manual")
_SKIPPED = ("recommended", "manual", "held", "deferred", "skipped")
_PRIORITIES = ("overdue", "today", "review", "approaching", "later")
_GUIDANCE = ("Manual review only. No automatic follow-up. Sent mail and uncertain attempts do not "
             "confirm an application. Interviews and offers do not prove JobHawk submitted one.")
_INVALID = "Invalid pipeline snapshot."
_BAD_DATE = "Invalid pipeline date."
_BAD_SOURCE = "Invalid Autopilot report."
_BAD_REPORT = "Invalid pipeline report."


def _rows(value):
    if type(value) is not list or len(value) > _LIMIT:
        raise ValueError("Use a list of up to 500 records.")
    return value.copy()


def _day(value):
    if type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(_BAD_DATE)


def _channel(status, approach):
    # Only the runner's fixed route labels disambiguate an uncertain attempt.
    if status == "submitted":
        return "form"
    if status == "sent":
        return "email"
    if type(approach) is not str:
        raise ValueError(_BAD_SOURCE)
    if approach in ("Approved email only", "Email application with CV", "Cold email with CV"):
        return "email"
    if approach in ("Automatic Lever application", "Automatic Greenhouse application",
                    "Automatic Ashby application", "Automatic Workable application", "Automatic Workday application"):
        return "form"
    return "manual"


def _autopilot(report, today, skipped):
    """Project status and the UTC run date only. Positions include skipped rows."""
    mode, stamp = report.get("mode"), report.get("checked_at")
    if (type(mode) is not str or mode not in ("automatic", "review", "waiting", "fictional preview")
            or type(stamp) is not str or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-9]{2}:[0-9]{2}"
                r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)", stamp)):
        raise ValueError(_BAD_SOURCE)
    try:
        checked = datetime.fromisoformat(stamp).date()
    except ValueError:
        raise ValueError(_BAD_SOURCE) from None
    jobs = _rows(report.get("jobs"))
    # The shipped preview has a fixed future timestamp and no attempts.
    if (checked > today and mode != "fictional preview") or (mode == "waiting" and jobs):
        raise ValueError(_BAD_SOURCE)
    snapshots = []
    for index, job in enumerate(jobs, 1):
        status = job.get("status") if type(job) is dict else None
        if type(status) is not str:
            raise ValueError(_BAD_SOURCE)
        if status in _SKIPPED:
            skipped[status] += 1
        elif mode == "automatic" and status in ("submitted", "sent", "uncertain"):
            snapshots.append(dict(id=f"A{index}", stage=status, date=checked.isoformat(),
                                  channel=_channel(status, job.get("approach", ""))))
        else:
            raise ValueError(_BAD_SOURCE)
    return snapshots


def _priority(due, today):
    if due is None:
        return "review"
    days = (due - today).days
    if days < 0:
        return "overdue"
    if days == 0:
        return "today"
    return "approaching" if days <= 7 else "later"


def _snapshot(row, today, seen):
    if (type(row) is not dict or len(row) not in (4, 5)
            or not _FIELDS <= row.keys() <= _FIELDS | {"next_date"}):
        raise ValueError(_INVALID)
    label, stage, channel = row["id"], row["stage"], row["channel"]
    if (type(label) is not str or not re.fullmatch(r"[A-Z][0-9]{1,5}", label) or label in seen
            or type(stage) is not str or stage not in _STAGES
            or type(channel) is not str or channel not in _CHANNELS):
        raise ValueError(_INVALID)
    seen.add(label)
    started = _day(row["date"])
    due = _day(row["next_date"]) if "next_date" in row else None
    if started > today or (due is not None and due < started):
        raise ValueError(_BAD_DATE)
    if stage not in _STEPS:
        return stage, channel, None
    if stage == "submitted" and due is None:
        try:
            due = started + timedelta(days=7)
        except OverflowError:
            raise ValueError(_BAD_DATE) from None
    action = dict(id=label, stage=stage, channel=channel, date=started.isoformat(),
                  due_date=due.isoformat() if due else None, priority=_priority(due, today), next_step=_STEPS[stage])
    return stage, channel, action


def analyze(records, *, as_of=None) -> dict:
    """Default to the UTC day for Autopilot reports and the local day for snapshot lists.

    An explicit as_of applies to either input. Undated open stages need review today.
    An explicit next_date overrides the seven-day status check for a submission.
    Approaching dates are in the next seven days. Closed stages contribute counts only.
    """
    is_autopilot = type(records) is dict
    if as_of is None:
        today = datetime.now(timezone.utc).date() if is_autopilot else date.today()
    else:
        today = _day(as_of)
    skipped = dict.fromkeys(_SKIPPED, 0)
    rows = _autopilot(records, today, skipped) if is_autopilot else _rows(records)
    stages = dict.fromkeys(_STAGES, 0)
    channels = dict.fromkeys(_CHANNELS, 0)
    seen, due = set(), []
    for row in rows:
        stage, channel, action = _snapshot(row, today, seen)
        stages[stage] += 1
        channels[channel] += 1
        if action:
            due.append(action)
    due.sort(key=lambda a: (_PRIORITIES.index(a["priority"]), a["due_date"] or a["date"], a["id"]))
    return dict(mode="pipeline", as_of=today.isoformat(), total=len(rows), guidance=_GUIDANCE,
                skipped=sum(skipped.values()), skipped_by_status=skipped, stage_counts=stages,
                channel_counts=channels, due=due,
                attention_today=[a["id"] for a in due if a["priority"] in ("overdue", "today", "review")],
                missing_confirmations=[a["id"] for a in due if a["stage"] in ("sent", "uncertain")])


def demo() -> dict:
    """Load the fictional example from the installed package."""
    try:
        with resources.files("jobhawk.examples").joinpath("pipeline.json").open("rb") as stream:
            data = stream.read(65537)
        if len(data) <= 65536:
            rows = json.loads(data.decode("utf-8"))
            return analyze(_rows(rows), as_of="2030-04-12")
    except (OSError, ValueError, ImportError, RecursionError):
        pass
    raise ValueError("Cannot read the pipeline example.")


def _counts(values, names):
    if type(values) is not dict or len(values) != len(names):
        raise ValueError(_BAD_REPORT)
    counts = {key: values.get(key) for key in names}
    if any(type(n) is not int or not 0 <= n <= _LIMIT for n in counts.values()):
        raise ValueError(_BAD_REPORT)
    return counts


def _checked(report):
    """Rebuild open actions before rendering so supplied prose can never become advice."""
    if type(report) is not dict:
        raise ValueError(_BAD_REPORT)
    stages = _counts(report.get("stage_counts"), _STAGES)
    channels = _counts(report.get("channel_counts"), _CHANNELS)
    skipped = _counts(report.get("skipped_by_status"), _SKIPPED)
    total = sum(stages.values())
    if (total != sum(channels.values()) or total + sum(skipped.values()) > _LIMIT
            or type(report.get("total")) is not int or type(report.get("skipped")) is not int):
        raise ValueError(_BAD_REPORT)
    rows = []
    for item in _rows(report.get("due")):
        if type(item) is not dict:
            raise ValueError(_BAD_REPORT)
        row = {key: item.get(key) for key in _FIELDS}
        if item.get("due_date") is not None:
            row["next_date"] = item["due_date"]
        rows.append(row)
    clean = analyze(rows, as_of=_day(report.get("as_of")).isoformat())
    if (any(clean["stage_counts"][k] != stages[k] for k in _STEPS)
            or any(clean["channel_counts"][k] > channels[k] for k in _CHANNELS)):
        raise ValueError(_BAD_REPORT)
    clean.update(total=total, stage_counts=stages, channel_counts=channels,
                 skipped=sum(skipped.values()), skipped_by_status=skipped)
    if any(report.get(k) != v for k, v in clean.items()):
        raise ValueError(_BAD_REPORT)
    return clean


def render(report) -> str:
    """Return a plain-text review, with no output or actions of its own."""
    data = _checked(report)
    noun = "snapshot" if data["total"] == 1 else "snapshots"
    lines = [
        f"JobHawk pipeline | {data['as_of']} | {data['total']} {noun}", _GUIDANCE,
        "Attention today | " + (", ".join(data["attention_today"]) or "None"),
        "Missing confirmation | " + (", ".join(data["missing_confirmations"]) or "None"),
        "Stages | " + " | ".join(f"{n} {k}" for k, n in data["stage_counts"].items()),
        "Channels | " + " | ".join(f"{n} {k}" for k, n in data["channel_counts"].items()),
    ]
    if data["skipped"]:
        counts = (f"{n} {k}" for k, n in data["skipped_by_status"].items() if n)
        lines.append(f"Skipped {data['skipped']} | " + " | ".join(counts))
    if data["due"]:
        lines.append("")
    for item in data["due"]:
        lines.append(" | ".join((item["priority"].capitalize(), item["due_date"] or "No date set",
                                 item["id"], item["stage"], item["channel"], item["next_step"])))
    return "\n".join(lines)
