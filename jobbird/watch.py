"""Combine public leads with discovery and schedule foreground passes."""

import sys
import time

from . import scout


def available(report):
    return report["boards_succeeded"] > 0 or any(
        part["status"] == "ok" for part in report.get("coverage", {}).values())


class Candidates:
    """Recheck eligibility on each traversal, including after public form updates."""

    def __init__(self, rows):
        self.rows = rows

    def sort(self, *, key):
        self.rows.sort(key=key)

    def __iter__(self):
        for row in self.rows:
            decision = row[1]["decision"]
            if (decision["status"] != "closed" and decision["fit"] != "weak"
                    and decision["constraints"] != "conflict"
                    and decision["priority"] not in ("skip", "skip_for_now")):
                yield row


def combine(report, candidates, profile, terms, person, *, use_reach=False):
    # Leave the display limit to search.select after the shared history check.
    indexed = scout.find(profile, terms, person=person, limit=100, use_reach=use_reach)
    if use_reach:
        report["linkedin_source"] = indexed["source"]
    report["coverage"] = indexed["coverage"]
    report["errors"].extend(indexed["errors"])
    for lead in indexed["leads"]:
        kind = lead["kind"]
        job = {
            "provider": "linkedin", "kind": kind, "slug": kind, "title": lead["headline"],
            "company": "Employer unverified", "location": "", "url": lead["url"],
            "published": lead["published"], "skills": lead["skills"], "score": lead["matches"],
            "reasons": [f"Public LinkedIn {kind} for {indexed['role']}"], "decision": lead["decision"],
        }
        candidates.append(([job["url"]], job, ""))
    return Candidates(candidates)


def repeat(run, output, *, once, interval_hours, **kwargs):
    """Wait after a delivered pass, including a temporary outage, never a failed write."""
    def deliver(report):
        nonlocal outage
        output(report)
        outage = not available(report)

    try:
        while True:
            outage = False
            code = run("watch", deliver, terminal=True, **kwargs)
            if once or code == 2 or (code and not outage):
                return code
            time.sleep(interval_hours * 3600)
    except KeyboardInterrupt:
        return 130 if once else 0
    except (OSError, UnicodeEncodeError):
        # Input and source errors can be reported before the history transaction.
        print("Could not write the watch report.", file=sys.stderr)
        return 1
