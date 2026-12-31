"""Find public LinkedIn job and hiring-post leads using a web index only."""

from datetime import datetime, timezone
from time import sleep

from . import boards, links, priority, reach, resume, signals, webindex


_KINDS = ("job", "post")


def _validate_hits(rows):
    if not isinstance(rows, list) or len(rows) > 30:
        raise ValueError("Use up to 30 public search results.")
    limits = {"url": 2048, "title": 500, "snippet": 5000, "published": 64}
    for row in rows:
        if (not isinstance(row, dict) or not {"url", "title"} <= row.keys()
                or any(k not in limits or not isinstance(v, str) or len(v) > limits[k]
                       for k, v in row.items())):
            raise ValueError("Use public result URL, title and optional snippet and publication date only.")
    return [{"snippet": "", "published": "", **row} for row in rows]


def _rank(rows, title, kind, skills, today, excluded, person):
    fragments = {}
    leads = {}
    for row in rows:
        signal = signals.assess(row, title, kind, today=today)
        if not signal or signal["url"] in excluded:
            continue
        fragments.setdefault(signal["url"], []).append(signal["text"])
        terms = resume.skill_terms(" ".join(signal["text"].split()))
        lead = leads.setdefault(signal["url"], {
            "url": signal["url"], "kind": kind, "headline": signal["headline"],
            "published": signal["published"], "skills": {"matched": [], "not_seen": []},
        })
        if not lead["published"]:
            lead["published"] = signal["published"]
        for term in terms:
            group = lead["skills"]["matched" if term in skills else "not_seen"]
            if term not in group:
                group.append(term)
        lead["matches"] = len(lead["skills"]["matched"])
    for lead in leads.values():
        lead["decision"] = priority.evaluate(
            person, lead["headline"], " ".join(fragments[lead["url"]])[:100000],
            provider="linkedin", status="unverified", title_match=True, skills=lead["skills"])
    # Stable sort retains newer dates ahead of ties.
    dated = sorted(leads.values(), key=lambda lead: lead["published"] or "", reverse=True)
    return sorted(dated, key=lambda lead: (priority.key(lead["decision"]), -lead["matches"]))


def find(profile, skills, *, person=None, limit=5, index_hits=None, use_reach=False):
    """Check the two sources independently for the primary inferred role."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Use an integer limit from 1 to 100.")
    if type(use_reach) is not bool:
        raise ValueError("Use a boolean for use_reach.")
    if use_reach and index_hits is not None:
        raise ValueError("Choose either Agent Reach or supplied public search results.")
    title = profile.titles[0]
    if title not in resume.ROLE_TITLES:
        raise ValueError("Use a supported role.")
    today = datetime.now(timezone.utc).date()
    supplied = _validate_hits(index_hits) if index_hits is not None else None
    if use_reach:
        source, name, lookup = "agent_reach", "Agent Reach", reach.lookup
    else:
        source, name, lookup = "exa", "Exa", webindex.lookup
    report = {
        "mode": "linkedin", "role": title, "source": "assistant_index" if supplied is not None else source,
        "searches": links.searches(profile.titles), "verified": False, "coverage": {},
        "leads": [], "errors": [],
    }
    batches = {}
    stopped = False
    for kind in _KINDS:
        coverage = report["coverage"][kind] = {"status": "skipped", "accepted": 0}
        if stopped:
            continue
        if kind == "post" and supplied is None:
            # Space the two searches on Exa's shared free service. Never retry.
            sleep(7)
        try:
            batches[kind] = supplied if supplied is not None else lookup(title, kind)
        except webindex.RateLimited:
            report["errors"].append(f"{name} rate limit during {kind} search. Stopped public index requests.")
            coverage["status"] = "rate_limited"
            stopped = True
            continue
        except (boards.BoardError, OSError) as exc:
            reason = str(exc) if isinstance(exc, boards.BoardError) else "Search unavailable"
            report["errors"].append(f"{name} {kind} search | {reason}")
            coverage["status"] = "failed"
            stopped = isinstance(exc, reach.Stopped)
            continue

    # One query can surface a copy of a listing from the other. A closure
    # or old date in either response wins over an incomplete snippet.
    evidence = supplied if supplied is not None else [row for batch in batches.values() for row in batch]
    for kind, rows in batches.items():
        excluded = {url for row in evidence if (url := signals.disqualified_url(row, kind, today=today))}
        accepted = _rank(rows, title, kind, skills, today, excluded, person)
        report["coverage"][kind].update(status="ok", accepted=len(accepted))
        report["leads"].extend(priority.numbered(accepted[:limit]))
    return report
