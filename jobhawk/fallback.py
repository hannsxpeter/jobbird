"""One ordered pass over the discovery destinations validated by hunt.report."""

from contextlib import closing
import http.client
from urllib.parse import urlencode, urlsplit

from . import boards, directory, discovery, fit, hunt, ledger, resume, search, sources, webindex, workable


_ERRORS = (boards.BoardError, OSError, http.client.HTTPException, ValueError, RecursionError)
_ATTRIBUTION = "Remote job data from Himalayas | https://himalayas.app"


def _failure(exc):
    if isinstance(exc, webindex.RateLimited) or (isinstance(exc, boards.BoardError) and str(exc) == "HTTP 429"):
        return "rate_limited"
    return "failed"


def _status(states):
    if "rate_limited" in states:
        return "rate_limited"
    if states == {"skipped"}:
        return "skipped"
    if "ok" not in states:
        return "failed"
    return "ok" if states == {"ok"} else "partial"


def _searxng(role):
    """Use the local operator's upstreams. No environment proxies, redirects or pagination."""
    path = "/search?" + urlencode({"q": f'"{role}" job opening', "format": "json"})
    deadline = webindex.monotonic() + 12
    with closing(http.client.HTTPConnection("127.0.0.1", 8080, timeout=8)) as connection:
        connection.request("GET", path, headers={"Accept": "application/json"})
        with connection.getresponse() as response:
            if response.status == 200 and response.headers.get_content_type() != "application/json":
                raise ValueError
            data = webindex._read(response, deadline)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise ValueError
    rows = []
    failed = bool(data.get("unresponsive_engines"))
    for item in results[:webindex.MAX_RESULTS]:
        if not isinstance(item, dict):
            failed = True
            continue
        row = dict(url=item.get("url"), title=item.get("title"), snippet=item.get("content", ""))
        try:
            sources._validate({"web": [row]})
        except ValueError:
            failed = True
            continue
        rows.append(row)
    if failed and not rows:
        raise ValueError
    return {"web": rows}, failed


def _key(url):
    host = urlsplit(url).hostname
    if host.endswith(".myworkdayjobs.com"):
        try:
            # Keep the exact tenant too. The ledger normalizes punctuation in employer names.
            return ledger.identity(url), host.partition(".")[0]
        except ValueError:
            pass  # Manual links can lack a stable requisition.
    return url.rstrip("/")


def _index(provider, role, person, reasons, closed, active):
    index_closed = set()
    options = dict(person=person, _check_reasons=reasons, _closed=index_closed)
    if provider == "exa":
        result = sources.find(role, _active=active, **options)
        status = _status({v["status"] for v in result["coverage"].values()})
    elif provider == "searxng":
        hits, partial = _searxng(role)
        result = sources.find(role, hits=hits, **options)
        status = "partial" if partial else "ok"
    else:
        raise ValueError("Unknown index.")
    # Include titleless and capped hits that never entered the shortlist.
    closed.update(_key(url) for url in index_closed)
    return result["openings"], status


def _veto(row, closed):
    key = _key(row["url"])
    if row["status"] == "closed" or fit.assess(None, row["title"], row["description"])["closed"]:
        closed.add(key)
    if key in closed:
        row["status"] = "closed"


def _himalayas(role, aliases, originals, closed):
    rows = {}
    for source, job in discovery.read_himalayas(role):
        if len(job.location) > 500 or len(job.description) > 100000:
            continue
        # Rank the stable listing path locally, then restore the feed's attribution link.
        url = job.url.partition("?")[0]
        if not discovery._LISTING.fullmatch(url):
            continue
        # The single bounded page can still contain closure evidence after the ranking cap.
        if url not in rows and (len(rows) == sources._RANK_LIMIT
                                or not any(search._matches(aliases, job.title.casefold()))):
            continue
        originals.setdefault(url, job.url)
        row = dict(url=url, company=source.company, title=job.title, location=job.location,
                   description=job.description, status="unverified")
        _veto(row, closed)
        rows.setdefault(url, row)
    return list(rows.values())


class _Checks:
    """Share fixed board reads, failures and throttles across verification and direct discovery."""

    def __init__(self, active):
        self.active = active
        self.cache = {}
        self.index_reads = 0
        self.limited = set()
        self.workday = set()
        self.blocked_tenants = set()
        self.summary = dict(checked=0, verified=0, failed=0)

    def read(self, provider, slug, stage):
        key = provider, slug
        if not self.active():
            return "skipped", {}
        if key in self.cache:
            return self.cache[key]
        if provider in self.limited:
            return "rate_limited", {}
        if stage == "index":
            self.index_reads += 1
        self.summary["checked"] += 1
        try:
            matches = workable.snapshot(slug) if provider == "workable" else hunt._matches(provider, slug, None)
            status = "ok"
        except _ERRORS as exc:
            self.summary["failed"] += 1
            status, matches = _failure(exc), {}
            if status == "rate_limited":
                self.limited.add(provider)
        if stage != "boards":  # Only pinned boards always run last.
            self.cache[key] = status, matches
        return status, matches

    def verify(self, rows, allowed):
        states = set()
        for provider, slug, wanted in hunt._targets(rows).values():
            if self.index_reads >= hunt._BOARD_LIMIT and (provider, slug) not in self.cache:
                continue
            status, matches = self.read(provider, slug, "index")
            states.add(status)
            if provider == "workable" and status == "ok":
                matches = workable.match_snapshot(matches, wanted)
            for url, row in wanted.items():
                if url in matches and matches[url]["description"]:
                    row.pop("constraints", None)
                    row.update(matches[url], status="open")
        if allowed is not None:
            def permit(tenant, url):
                key = _key(url)
                if len(self.workday) >= 3 or key in self.workday or not self.active():
                    return False
                try:
                    approved = allowed(tenant, url)
                except Exception:
                    self.blocked_tenants.add(tenant)
                    states.add("failed")
                    return False
                if approved is not True or not self.active():
                    return False
                self.workday.add(key)
                return True

            before = self.summary["failed"]
            hunt._workday(rows, permit, self.summary, blocked=self.blocked_tenants)
            if self.summary["failed"] > before:
                states.add("failed")
        return states

    def direct(self, stage, board_ids, aliases, crawl, closed):
        if not board_ids:
            return [], "empty"
        verified, other, states = [], [], set()
        limit = sources._RANK_LIMIT
        for board_id in board_ids:
            provider, slug = board_id.split(":")
            status, matches = self.read(provider, slug, stage)
            states.add(status)
            if status == "skipped":
                break
            for url, job in matches.items():
                if not any(search._matches(aliases, job["title"].casefold())):
                    continue
                state = "open" if crawl and job["description"] else "unverified"
                row = dict(job, url=url, company=slug, status=state)
                _veto(row, closed)
                if row["status"] == "open":
                    verified.append(row)
                elif len(other) < limit:
                    other.append(row)
                if len(verified) == limit or (not crawl and len(other) == limit):
                    return verified or other, _status(states)
        return (verified + other)[:limit], _status(states)


def _select(leads, coverage):
    """Keep verified jobs first and trim the largest remaining sources as in sources.find."""
    openings = []
    for verified in (True, False):
        groups = {p: [] for p in coverage}
        for provider, row in leads.values():
            if (row["status"] == "open") == verified:
                groups[provider].append(row)
        excess = len(openings) + sum(map(len, groups.values())) - sources._RANK_LIMIT
        for _ in range(excess):
            max(reversed(groups.values()), key=len).pop()
        for provider, rows in groups.items():
            coverage[provider]["accepted"] += len(rows)
            openings.extend(rows)
    return openings


def _find(role, providers, board_ids, *, crawl, active, person, reasons, originals, verify_workday,
          skills, directory_round):
    if type(role) is not str or role not in resume.ROLE_TITLES:
        raise ValueError("Use a supported role.")
    enabled = True

    def permitted():
        nonlocal enabled
        if enabled and active is not None:
            try:
                enabled = active() is True
            except Exception:
                enabled = False
                result["errors"].append("Could not confirm discovery authorization.")
        return enabled

    aliases = resume.aliases((role,))
    checks = _Checks(permitted)
    coverage = {p: dict(status="skipped", accepted=0) for p in providers}
    result = dict(coverage=coverage, errors=[])
    leads, closed = {}, set()
    for provider in providers:
        if not permitted():
            break
        try:
            if provider in ("directory", "boards"):
                ids = board_ids
                if provider == "directory":
                    result["directory"] = {"eligible": 0, "selected": []}
                    result["directory"] = directory.select(aliases, skills, directory_round)
                    ids = result["directory"]["selected"]
                rows, status = checks.direct(provider, ids, aliases, crawl, closed)
            elif provider == "himalayas":
                result["attribution"] = _ATTRIBUTION
                rows, status = _himalayas(role, aliases, originals, closed), "ok"
            else:
                rows, status = _index(provider, role, person, reasons, closed, permitted)
                for row in rows:
                    _veto(row, closed)
                if crawl:
                    outcomes = checks.verify(rows, verify_workday)
                    if outcomes - {"ok"} and status == "ok":
                        status = "partial"
        except _ERRORS as exc:
            status, rows = _failure(exc), []
        if status == "ok" and not rows:
            status = "empty"
        coverage[provider]["status"] = status
        if status in ("failed", "partial", "rate_limited"):
            result["errors"].append(f"{provider} discovery {status.replace('_', ' ')}.")

        verified = False
        for row in rows:
            key = _key(row["url"])
            if row["status"] == "open" and provider not in ("directory", "boards"):
                _veto(row, closed)
            verified |= row["status"] == "open"
            if key not in leads or (row["status"] == "open" and leads[key][1]["status"] == "unverified"):
                leads[key] = provider, row
            elif row.get("constraints") == "conflict" and leads[key][1]["status"] == "unverified":
                leads[key][1]["constraints"] = "conflict"
        if verified and status == "ok":
            break

    # A later index can veto an earlier match even with a titleless or capped hit.
    for key in closed.intersection(leads):
        leads[key][1]["status"] = "closed"
    openings = _select(leads, coverage)
    if crawl:
        checks.summary["verified"] = sum(row["status"] == "open" for row in openings)
        result["boards"] = checks.summary
    return dict(result, openings=openings)
