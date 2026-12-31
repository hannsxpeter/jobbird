"""Public index discovery and optional local verification. No form access."""

import asyncio
from importlib.util import find_spec

from . import boards, fit, links, platforms, priority, resume, shortlist, sources, workable
from .config import Board, ENDPOINTS


_BOARD_LIMIT = 6


def _targets(openings):
    """Round-robin distinct boards. URLs from search never become crawl requests."""
    groups = {key: {} for key in (*ENDPOINTS, "workable")}
    for row in openings:
        if row["status"] == "closed":
            continue
        info = links.identify(row["url"])
        if info["provider"] in groups and info["kind"] == "job":
            slug = workable.account(info["url"]) if info["provider"] == "workable" else info["slug"]
            if not slug:
                continue
            group = groups[info["provider"]].setdefault(slug, {})
            group[info["url"]] = row
    queue = {}
    for offset in range(max(map(len, groups.values()))):
        for provider, by_slug in groups.items():
            if offset >= len(by_slug):
                continue
            slug = list(by_slug)[offset]
            if provider == "workable":
                host, path = workable.endpoint(slug)
            else:
                host, template = ENDPOINTS[provider]
                path = template.format(slug)
            queue["https://" + host + path] = (provider, slug, by_slug[slug])
            if len(queue) == _BOARD_LIMIT:
                return queue
    return queue


def _matches(provider, slug, wanted):
    if provider == "workable":
        return workable.matches(slug, wanted)
    board = Board(provider, slug, slug)
    rows = {}
    for posting in boards.read(board):
        try:
            info = links.identify(posting.url)
        except ValueError:
            continue
        if ((wanted is not None and info["url"] not in wanted)
                or info["slug"] != board.slug or info["provider"] != board.provider):
            continue
        if (info["id"] != posting.external_id.lower()
                or len(posting.location) > 500 or len(posting.description) > 100000):
            if wanted is None:  # In a shared board snapshot even a malformed duplicate vetoes the URL.
                rows[info["url"]] = None
            continue
        # A second occurrence is ambiguous even if both titles happen to agree.
        rows[info["url"]] = None if info["url"] in rows else posting
    return {url: dict(title=job.title, location=job.location, description=job.description)
            for url, job in rows.items() if job is not None}


async def _verify(queue):
    from crawlee import ConcurrencySettings
    from crawlee.crawlers import BasicCrawler
    from crawlee.request_loaders import RequestList
    from crawlee.storage_clients import MemoryStorageClient

    completed = {}

    async def handle(context):
        url = context.request.url
        try:
            completed[url] = _matches(*queue[url])
        except (boards.BoardError, OSError):
            pass

    # One bounded public feed at a time using JobHawk's fixed-host, no-redirect reader.
    crawler = BasicCrawler(
        storage_client=MemoryStorageClient(), request_manager=RequestList(list(queue)),
        request_handler=handle, configure_logging=False, use_session_pool=False,
        max_request_retries=0, retry_on_blocked=False, max_requests_per_crawl=len(queue),
        concurrency_settings=ConcurrencySettings(max_concurrency=1),
    )
    await crawler.run()
    count = 0
    for url, matches in completed.items():
        _, _, wanted = queue[url]
        for link, job in matches.items():
            wanted[link].pop("constraints", None)
            wanted[link].update(job, status="open")
            count += 1
    return {"checked": len(queue), "verified": count, "failed": len(queue) - len(completed)}


def _workday(openings, allowed, summary, *, blocked=None):
    """Only applicant commands opt in. Never use index text as posting evidence."""
    from . import workday

    remaining = 3
    for row in openings:
        if not remaining:
            break
        url = row["url"]
        if row["status"] != "unverified" or links.identify(url)["provider"] != "workday":
            continue
        try:
            tenant = workday.tenant(url)
        except ValueError:
            continue
        if (blocked is not None and tenant in blocked) or allowed(tenant, url) is not True:
            continue
        remaining -= 1
        summary["checked"] += 1
        try:
            job = workday.read(url)
        except (boards.BoardError, OSError, ValueError):
            summary["failed"] += 1
            if blocked is not None:
                # Workday hides the HTTP status, so a failure can be a throttle.
                blocked.add(tenant)
            continue
        row.pop("constraints", None)
        row.update(title=job.title, company=tenant, location=job.location, description=job.description, status="open")
        summary["verified"] += 1


def report(text, *, hits=None, crawl=False, limit=10, role=None, evidence=None, confirmed=(),
           verify_workday=None, providers=None, board_ids=None, active=None, directory_round=0):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Use a limit from 1 to 100.")
    if type(directory_round) is not int or directory_round < 0:
        raise ValueError("Use a nonnegative directory round.")
    if providers is not None:
        from . import routing

        board_ids = [] if board_ids is None else board_ids
        providers = providers.copy() if type(providers) is list else providers
        board_ids = board_ids.copy() if type(board_ids) is list else board_ids
        routing.validate(providers, board_ids)
        if type(crawl) is not bool or any(g is not None and not callable(g) for g in (active, verify_workday)):
            raise ValueError("Invalid discovery controls.")
        if hits is not None:
            crawl = False
    elif board_ids is not None or active is not None:
        raise ValueError("Select discovery providers first.")
    if crawl and find_spec("crawlee") is None:
        raise ValueError("Install '.[crawl]' before using --crawlee.")
    if role is None:
        role = resume.infer(text).titles[0]
    index_checks = {}
    originals = {}
    if providers is not None and hits is None:
        from . import fallback

        source = "fallback"
        skills = frozenset(resume.resume_skills(text)) if "directory" in providers and text else frozenset()
        result = fallback._find(role, providers, board_ids, crawl=crawl, active=active,
                                person=fit.profile(text), reasons=index_checks, originals=originals,
                                verify_workday=verify_workday, skills=skills, directory_round=directory_round)
    else:
        source = "supplied" if hits is not None else "exa"
        result = sources.find(role, hits=hits, person=fit.profile(text), _check_reasons=index_checks)
    openings = result.pop("openings")
    if crawl and providers is None:
        queue = _targets(openings)
        try:
            summary = asyncio.run(_verify(queue)) if queue else {"checked": 0, "verified": 0, "failed": 0}
        except Exception:
            raise ValueError("Could not run the optional board checks. Check your crawl installation.") from None
        if verify_workday is not None:
            _workday(openings, verify_workday, summary)
        result["boards"] = summary
        if summary["failed"]:
            result["errors"].append("Some boards were unavailable. Check unverified leads manually.")
    if evidence is not None:
        evidence.extend((row["description"], row["url"]) for row in openings if row["status"] == "open")
    jobs = shortlist.rank(text, openings, confirmed=confirmed) if openings else []
    verified = {row["url"]: row["description"] for row in openings if row["status"] == "open"}
    for job in jobs:
        decision = job["decision"]
        if job["url"] in originals:
            job.update(provider="himalayas", url=originals[job["url"]])
        if job["provider"] == "workday" and job["url"] in verified:
            platforms.verified_workday(decision, verified[job["url"]])
        if decision["status"] == "unverified" and decision["constraints"] == "check" and job["url"] in index_checks:
            decision["constraint_reason"] = index_checks[job["url"]]
        job["application"] = step = platforms.handoff(job["provider"], decision)
        if step["mode"] == "stop":
            decision.update(priority="skip", approach=step["instructions"], next_step=step["instructions"])
    # Reapply the same fit and effort rules after promoting conflicts to a firm skip.
    jobs.sort(key=lambda job: (shortlist._rank_key(job, {}), job["url"]))
    jobs = priority.numbered(jobs[:limit])
    return dict(result, mode="scout", role=role, source=source, jobs=jobs, ranking=priority.RANKING)
