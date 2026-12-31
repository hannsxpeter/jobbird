"""Private research notes. Verified board accounts can select only exact approved queries."""

from itertools import islice
import re
import time

from . import context, dna, links, platforms, research_sources, resume


# Changing the provider, permitted inputs, template or budget requires fresh setup.
SCOPE = "exa-board-queries-v2"
TEMPLATE = '"{account}" official products services and priorities'
_ACCOUNT = re.compile("[A-Za-z]{2,40}")
_MAX_QUERIES = 12
_CACHE_LIMIT = 64


def queries(accounts):
    """Prepare the exact text for approval from a private plan, never a listing."""
    if type(accounts) is not list or len(accounts) > _MAX_QUERIES:
        raise ValueError("List up to 12 public prospect board identifiers.")
    result = {}
    for account in accounts:
        if type(account) is not str or not _ACCOUNT.fullmatch(account) or account.lower() in result:
            raise ValueError("Use distinct board identifiers of 2 to 40 ASCII letters.")
        key = account.lower()
        result[key] = TEMPLATE.format(account=key)
    return result


def _approved(approval, providers=None):
    """Reject old template permissions, malformed grants and changed query text."""
    if (type(approval) is not dict or type(approval.get("queries")) is not dict
            or len(approval["queries"]) > _MAX_QUERIES):
        return {}
    try:
        saved = queries(list(approval["queries"]))
        expected = dict(scope=SCOPE, queries=saved)
        if providers is not None:
            expected.update(scope=research_sources.SCOPE, providers=providers,
                            requests={k: research_sources.requests(q, providers) for k, q in saved.items()})
        return expected if approval == expected else {}
    except ValueError:
        return {}


def past(profile):
    """Keep each position anchored to its own timeline entry, including repeat employers."""
    roles = []
    for item in profile["timeline"]:
        if item["section"] != "work":
            continue
        work = profile["work"][item["index"]]
        title, company = work["title"], work["company"]
        name = context.organization(company, "employer")
        topics = {context._TEMPLATES["employer"].format(organization=name)}
        for role in context.proposed_titles(title):
            topics.update(context._TEMPLATES[key].format(organization=name, title=role)[:160]
                          for key in ("duties", "comparable"))
        sources = dict.fromkeys(hit["url"] for hit in profile["context"] if hit["topic"] in topics)
        example = dna._EXAMPLE.get(dna._canonical(title), "a task you owned and its outcome")
        roles.append(dict(company=company, title=title, dates=item["dates"],
                          source_lines=item["source_lines"], sources=list(sources),
                          prompt=f"What evidence from this position, if any, shows {example}?"))
    return roles


def _account(job):
    try:
        info = links.identify(job["url"])
    except ValueError:
        return ""
    if (info["url"] != job["url"] or info["kind"] != "job" or info["provider"] != job["provider"]
            or job["decision"]["status"] != "open"):
        return ""
    try:
        return platforms.board(info) if info["provider"] in platforms.BROWSER else ""
    except ValueError:
        return ""


def verified(jobs, postings):
    """Join only unique, canonical board URLs from this discovery pass. Never use index labels."""
    evidence = {}
    for text, url in islice(postings, 50):
        evidence[url] = None if url in evidence else text
    results = []
    for job in islice(jobs, 50):
        body = evidence.pop(job["url"], None)
        if body and len(body) <= 100000 and body.strip() and (account := _account(job)):
            results.append((job, body, account))
    return results


def _needs(job, body, account, anchors):
    # Reuse the existing screening result. A mention alone is not a requirement or a match.
    terms = list(resume.skill_terms(body))[:16]
    check = job["suitability"]
    matched = [term for term in terms if term in check.get("matched", [])]
    gaps = [g["requirement"] for g in check["gaps"] if g["blocking"] and g["requirement"] in terms]
    related = [(n, question) for n, _, signal, question in anchors if re.search(signal, body, re.I)]
    if gaps:
        prompt = f"What evidence, if any, addresses {gaps[0]} in this posting?"
    elif matched:
        prompt = f"Which result can you document from using {matched[0]} for a similar task?"
    elif related:
        prompt = related[0][1]
    elif terms:
        prompt = f"How does the team use {terms[0]}, and what relevant experience can you verify?"
    else:
        example = dna._EXAMPLE.get(dna._canonical(job["title"]), "a comparable task and its outcome")
        prompt = f"Which duty in this posting could you address with {example}?"
    return dict(url=job["url"], company=account, title=job["title"], mentioned=terms,
                matched=matched, check=gaps, prompt=prompt,
                source_lines=list(dict.fromkeys(n for n, _ in related)))


def prospective(rows, cache, approval, lookup, *, anchors, waiting=False, research_providers=None, cursor=0):
    """One topic per pass. Cache successes for 30 days and empty searches for one day."""
    now = int(time.time())
    jobs = [_needs(*row, anchors) for row in rows]
    grant = _approved(approval, research_providers)
    approved = grant.get("queries", {})
    if type(cursor) is not int or not 0 <= cursor < len(approved):
        cursor = 0
    pending = {}
    for job in jobs:
        account = job["company"]
        # Select the reviewed string before reading the cache or scheduling a request.
        if _ACCOUNT.fullmatch(account) and (query := approved.get(account.lower())):
            pending.setdefault(query, []).append(job)
        else:
            job.update(status="local-only", sources=[])

    missing = []
    for query in pending:
        entry = cache.get(query)
        if not entry or now - entry["checked"] >= (30 if entry["sources"] else 1) * 86400:
            missing.append(query)
    if missing and lookup:
        if research_providers is None:
            query = min(missing, key=lambda q: cache.get(q, {}).get("checked", -1))
            sources = lookup(query, cache_failure=True)
        else:
            # Rotate over the approved list even when a failed lookup leaves no cache entry.
            order = list(approved)
            account = next(a for a in order[cursor:] + order[:cursor] if approved[a] in missing)
            query = approved[account]
            sources, dispatched = lookup(query, attempts=grant["requests"][account])
            if dispatched:
                cursor = (order.index(account) + 1) % len(order)
        if sources is not None:
            cache[query] = dict(checked=now, sources=sources)
            missing.remove(query)
        else:
            lookup = None
    for query, group in pending.items():
        if query in missing:
            sources = []
            status = "pending" if lookup else "unavailable"
        else:
            sources = context.vetted(cache[query]["sources"])
            status = "done" if sources else "unavailable"
        for job in group:
            job.update(status=status, sources=sources)
    for key in sorted(cache, key=lambda q: cache[q]["checked"])[:-_CACHE_LIMIT]:
        del cache[key]
    statuses = {job["status"] for job in jobs}
    status = "local-only"
    if approved:
        if not jobs:
            status = "pending" if waiting else "unavailable"
        else:
            status = next(s for s in ("pending", "unavailable", "done", "local-only") if s in statuses)
    result = dict(status=status, jobs=jobs)
    if research_providers is not None and cursor:
        result["cursor"] = cursor
    return result
