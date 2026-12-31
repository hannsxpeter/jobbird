"""Find LinkedIn leads and optional public openings using a web index only."""

from datetime import datetime, timezone
from time import sleep

from . import boards, fit, links, priority, reach, resume, signals, sources, webindex


_LINKEDIN = ("job", "post")


def _validate_hits(rows):
    if not isinstance(rows, list) or len(rows) > 30:
        raise ValueError("Use up to 30 public search results.")
    limits = {"url": 2048, "title": 500, "snippet": signals.SNIPPET_LIMIT, "published": 64}
    for row in rows:
        if (not isinstance(row, dict) or not {"url", "title"} <= row.keys()
                or any(k not in limits or not isinstance(v, str) or len(v) > limits[k]
                       for k, v in row.items())):
            raise ValueError("Use public result URL, title and optional snippet and publication date only.")
    return [{"snippet": "", "published": "", **row} for row in rows]


def _shared_jobs(batches, today):
    """Join evidence by listing ID without admitting a lead from a second heading."""
    if not batches.get("job"):
        return {}
    primary = {}
    for row in batches["job"]:
        hit = signals._read(row, "job", today)
        if hit and not hit.disqualified:
            primary.setdefault(hit.url, []).append(row)
    for row in batches.get("web", ()):
        listing = sources._listing("web", row["url"])
        if listing and listing["url"] in primary:
            primary[listing["url"]].append(row)

    def evidence(row):
        title = signals._clean(row["title"], signals._HEADING_LIMIT)
        snippet = signals._clean(row.get("snippet", ""), signals.SNIPPET_LIMIT)
        return " ".join(word for word in (title + " " + snippet).split() if not sources._QUERY.search(word))

    return {url: list(dict.fromkeys(evidence(row) for row in rows))
            for url, rows in primary.items() if len(rows) > 1}


def _conflict(person, parts):
    # An unrelated "optional" in one copy must not soften a requirement in another.
    if any(fit.assess(person, "", text)["constraints"] == "conflict" for text in parts):
        return "conflict"
    return None


def _rank(rows, title, kind, skills, today, excluded, person, shared):
    fragments = {}
    leads = {}
    for row in rows:
        signal = signals.assess(row, title, kind, today=today)
        if not signal or signal["url"] in excluded:
            continue
        fragments.setdefault(signal["url"], []).append(signal["text"])
        lead = leads.setdefault(signal["url"], {
            "url": signal["url"], "kind": kind, "headline": signal["headline"],
            "published": signal["published"], "skills": {"matched": [], "not_seen": []},
        })
        if not lead["published"]:
            lead["published"] = signal["published"]
    for url, lead in leads.items():
        parts = shared.get(url, fragments[url])
        for text in parts:
            for term in resume.skill_terms(" ".join(text.split())):
                group = lead["skills"]["matched" if term in skills else "not_seen"]
                if term not in group:
                    group.append(term)
        lead["matches"] = len(lead["skills"]["matched"])
        description = ". ".join(parts)
        lead["decision"] = priority.evaluate(
            person, lead["headline"], description[:100000],
            provider="linkedin", status="unverified", title_match=True, skills=lead["skills"],
            constraints=_conflict(person, parts) if len(parts) > 1 else None)
        if len(description) > 100000 and lead["decision"]["constraints"] != "conflict":
            lead["decision"].update(constraints="check",
                                    constraint_reason="Check requirements beyond the text limit.")
    # Stable sort retains newer dates ahead of ties.
    dated = sorted(leads.values(), key=lambda lead: lead["published"] or "", reverse=True)
    return sorted(dated, key=lambda lead: (priority.key(lead["decision"]), -lead["matches"]))


def find(profile, skills, *, person=None, limit=5, index_hits=None, use_reach=False, include_web=False):
    """Search for the primary role. Watch also needs public openings for local ranking."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Use an integer limit from 1 to 100.")
    if type(use_reach) is not bool:
        raise ValueError("Use a boolean for use_reach.")
    if type(include_web) is not bool or (include_web and index_hits is not None):
        raise ValueError("Use a boolean for include_web and enable it only for watch.")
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
    kinds = (*_LINKEDIN, "web") if include_web else _LINKEDIN
    for i, kind in enumerate(kinds):
        coverage = report["coverage"][kind] = {"status": "skipped", "accepted": 0}
        if stopped:
            continue
        if i and supplied is None:
            # Space searches on Exa's shared free service. Never retry.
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

    # A closed or stale LinkedIn result rules out copies in every response.
    evidence = supplied if supplied is not None else [row for batch in batches.values() for row in batch]
    excluded = {url for kind in _LINKEDIN for row in evidence
                if (url := signals.disqualified_url(row, kind, today=today))}
    openings = sources.web_openings(batches["web"], title, person=person) if "web" in batches else []
    shared = _shared_jobs(batches, today)
    for kind, rows in batches.items():
        if kind == "web":
            accepted = [job for job in openings if job["url"] not in excluded]
            # Only the web copy needs scoring if the targeted heading did not qualify.
            ranked = {lead["url"] for lead in report["leads"]}
            for job in accepted:
                if job["url"] not in ranked and (parts := shared.get(job["url"])):
                    job["description"] = ". ".join(parts)
                    job["constraints"] = _conflict(person, parts) or job.get("constraints")
            report["openings"] = accepted
        else:
            accepted = _rank(rows, title, kind, skills, today, excluded, person, shared)
            report["leads"].extend(priority.numbered(accepted[:limit]))
        report["coverage"][kind].update(status="ok", accepted=len(accepted))
    return report
