"""Profile DNA, public context and applicant-confirmed details stay separate."""

from contextlib import closing, nullcontext
from hashlib import sha256
import json
import re
import sqlite3
import time
from urllib.parse import urlsplit

from . import (apply, ats, boards, companies, context, dna, draft, pay, plans, research_sources,
               resume, suitability, webindex)


# An anchor in the person's own record is required. The second pattern
# looks for related responsibilities in public descriptions or job text.
_CUES = (
    (r"rollout|deploy|implementation|migration|launch|release", r"acceptance test|\buat\b|test plan|sign.off",
     "What part, if any, did you play in acceptance testing, tracking issues or getting sign-off?"),
    (r"project|rollout|planning|deliver|coordinat|migration", r"milestone|dependenc|scheduling|project plan",
     "Did you manage a deadline or dependency? Which one, and who relied on your update?"),
    (r"analys|requirements|process|workshop", r"stakeholder|interview|requirements|workflow",
     "Whose needs did you clarify, how did you record them, and what changed as a result?"),
    (r"report|dashboard|data|sql|excel", r"validat|data quality|reconcil|automati",
     "Did you check the data or automate a step? What error or repeated work did that prevent?"),
    (r"support|mentor|volunteer|instruct|train", r"onboard|train|documentation|facilitat",
     "Did you show others how to do this or write instructions? What could they do afterwards?"),
    (r"degree|university|college|certificate|certified|diploma|bachelor|master", r"course|lab|capstone|project",
     "Did you complete a relevant lab or project? Describe your own contribution and mark it as coursework."),
)


def _anchors(profile):
    lines = [(n, line) for item in profile["timeline"]
             for n, line in zip(item["source_lines"], item["evidence"])]
    lines.extend((n, line) for role in profile["roles"]
                 for n, line in zip(role["source_lines"], role["evidence"]))
    for anchor, signal, question in _CUES:
        for n, line in lines:
            if re.search(anchor, line, re.I):
                yield n, line, signal, question
                break


def questions(profile, postings=()):
    """Return questions and their two sources. Never turn a match into a claim."""
    sources = [(r["summary"], r["url"]) for r in profile["context"]]
    sources.extend(postings)
    found = []
    for n, line, signal, question in _anchors(profile):
        source = next((url for desc, url in sources if re.search(signal, desc, re.I)), None)
        if source:
            found.append(dict(line=n, evidence=line, source=source, question=question))
    return found


def _lookup(query):
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "web_search_exa", "arguments": {
                   "query": query, "numResults": 3,
                   "objective": "Public employer, occupation, program or team descriptions. Exclude personal profiles."
               }}}
    result = []
    for hit in webindex._search(json.dumps(payload).encode())[:3]:
        try:
            if (urlsplit(hit["url"]).hostname or "").lower().endswith("linkedin.com"):
                continue
            text = context.redact(" ".join(hit.get("snippet", "").split()))[:650]
            if not any(row["url"] == hit["url"] for row in result):
                result.extend(context.vetted([dict(topic=query[:160], url=hit["url"], summary=text)]))
        except ValueError:
            continue
    return result


def _folder(digest):
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError
    return plans.private(plans.private(plans.root() / "profiles") / digest)


def _snapshot(folder, title):
    key = sha256(title.casefold().encode()).hexdigest()[:16]
    directory = plans.private(folder / key)
    path = directory / "dna.json"
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_size > 32_000_000)):
        raise ValueError
    return directory, json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _notes(folder, questions, review):
    path = folder / "details.sqlite3"
    if not path.exists() and not review:
        return []
    if review and not apply._terminal():
        raise ValueError
    if not path.exists():
        path.touch(mode=0o600, exist_ok=False)
    if not path.is_file() or path.is_symlink():
        raise ValueError
    updates = []
    if review:
        print("Public examples are prompts only. Describe what you did in your own words.")
        print("Enter skips a question. Type - to remove a previous answer.")
        for item in questions:
            if item["line"]:
                print(f"CV line {item['line']} | {ascii(item['evidence'])}")
            print("Source |", ascii(item["source"]))
            answer = input(item["question"] + " ").strip()
            if not answer:
                continue
            if answer != "-":
                answer = plans._line(answer, 1000)
                if context.redact(answer) != " ".join(answer.split()):
                    raise ValueError("Omit contact details.")
            updates.append((item.get("key", item["question"]), item["line"], answer))
    with closing(sqlite3.connect(str(path))) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS details "
                   "(question TEXT, line INTEGER, answer TEXT, PRIMARY KEY(question, line))")
        for question, line, answer in updates:
            if answer == "-":
                db.execute("DELETE FROM details WHERE question=? AND line=?", (question, line))
            else:
                db.execute("INSERT OR REPLACE INTO details VALUES(?,?,?)", (question, line, answer))
        return [dict(question=q, line=n, answer=a, source="applicant")
                for q, n, a in db.execute("SELECT * FROM details ORDER BY line, question")]


def confirmed(track):
    return [x["answer"] for x in _notes(_folder(track["cv"]["sha256"]), [], False)]


def refresh(text, track, *, active=None, postings=(), gaps=(), review=False, errors=None,
            jobs=None, prospects=None, guard=None, limited=False, research_providers=None, unavailable=(),
            refresh_library=True):
    """Save private notes. A run may spend one approved topic on each separate stream."""
    if review and not apply._terminal():
        raise ValueError
    if research_providers is not None:
        research_sources.validate(research_providers)
        research_providers = research_providers.copy()
    if type(unavailable) not in (list, tuple) or len(unavailable) > len(research_sources.PROVIDERS):
        raise ValueError
    if unavailable:
        research_sources.validate(list(unavailable))
    folder = _folder(track["cv"]["sha256"])
    lock = folder / "snapshot.sqlite3"
    if not lock.exists() and not lock.is_symlink():
        lock.touch(mode=0o600, exist_ok=True)
    if not lock.is_file() or lock.is_symlink():
        raise ValueError
    with closing(sqlite3.connect(str(lock), timeout=45)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        profile = _update(folder, text, track, active, postings, gaps, errors if errors is not None else [],
                          jobs, prospects, guard, limited, research_providers, set(unavailable))
    # Never hold the snapshot lock while waiting for a person. Answers have
    # their own transaction and cannot overwrite a later research update.
    prompts = profile["questions"].copy()
    if review:
        _show_research(profile)
        for role in profile["past"]["roles"][:12]:
            line = role["source_lines"][0]
            prompts.append(dict(line=line, question=role["prompt"], evidence=role["title"],
                                source=role["sources"][0] if role["sources"] else "CV timeline"))
        for job in profile["prospective"]["jobs"][:12]:
            if not any(p["question"] == job["prompt"] and p["source"] == job["url"] for p in prompts):
                # The same skill question can have a different example for each posting.
                prompts.append(dict(line=0, question=job["prompt"], source=job["url"],
                                    key=job["prompt"] + " | " + job["url"]))
    profile["confirmed"] = _notes(folder, prompts, review)
    if refresh_library:
        from . import profile_refresh
        profile_refresh.automatic()
    return profile


def _history(track, providers):
    """Validate the saved grant separately from changes to the current topic list."""
    approved = track.get("queries", [])
    if (type(approved) is not list or len(approved) > 12
            or any(type(q) is not str or not 1 <= len(q) <= 256 for q in approved)
            or len(set(approved)) != len(approved)):
        return None
    if providers is None:
        return None if "research_grant" in track else dict.fromkeys(approved)
    requests = [research_sources.requests(q, providers) for q in approved]
    expected = dict(scope=research_sources.SCOPE, providers=providers, requests=requests)
    if "queries" in track and all(requests) and track.get("research_grant") == expected:
        return dict(zip(approved, requests))
    return None


def _update(folder, text, track, active, postings, gaps, errors, jobs, prospects, guard, limited,
            providers, unavailable):
    directory, prior = _snapshot(folder, track["title"])
    offline = jobs is None and active is None and "queries" not in track
    route = dict(scope=research_sources.SCOPE, providers=providers) if providers is not None else None
    if offline:
        route = prior.get("research_route")
    elif route != prior.get("research_route"):
        prior = {"questions": prior.get("questions", [])}
    profile = dna.build(text, roles=[track["title"]], context=prior.get("context", []))
    if route is not None:
        profile["research_route"] = route
    done = profile["searched"] = prior.get("searched", [])
    approved = _history(track, providers)
    dispatched = False

    def dispatch(exchange, *args):
        nonlocal limited, dispatched
        if not limited and active() is True:
            time.sleep(7)
            if active() is True:
                # The plan lock covers the last authorization check through each bounded request.
                permit = guard() if guard is not None else nullcontext(jobs is None and providers is None)
                with permit as allowed:
                    if allowed is True:
                        dispatched = True
                        return exchange(*args)
        limited = True
        return None

    def lookup(query, *, cache_failure=False, attempts=None):
        nonlocal limited
        if providers is not None:
            try:
                return research_sources.search(query, attempts, dispatch, unavailable, errors)
            except (OSError, ValueError, sqlite3.Error):
                limited = True
                errors.append("Could not confirm public research authorization.")
                return None
        try:
            return dispatch(_lookup, query)
        except webindex.RateLimited:
            limited = True
            errors.append("Exa rate limited. Stopped public research for this pass.")
        except (boards.BoardError, OSError):
            errors.append("Public research unavailable this pass.")
            return [] if cache_failure else None

    def custom_prospect(query, *, attempts):
        nonlocal dispatched
        dispatched = False
        hits = lookup(query, attempts=attempts)
        return hits, dispatched

    past = profile["past"] = dict(status="local-only")
    if offline:
        past.update(prior.get("past", {}))
    elif approved is None or (approved and list(approved) != dna.queries(profile)):
        errors.append("Research topics or providers changed. Review them in setup.")
        past["status"] = "unavailable"
        if approved is None:
            limited = True
            prospects = None
    elif approved:
        pending = [q for q in approved if q not in done]
        failed = limited
        if pending and active and not limited:
            hits = lookup(pending[0], attempts=approved[pending[0]])
            failed = hits is None
            if hits is not None:
                profile["context"].extend(hits)
                done.append(pending.pop(0))
        past.update(completed=len(approved) - len(pending), total=len(approved))
        if pending:
            past["status"] = "unavailable" if failed else "pending"
        else:
            past["status"] = "done" if profile["context"] else "unavailable"
    past["roles"] = companies.past(profile)
    cache = profile["employer_cache"] = prior.get("employer_cache", {})
    if jobs is None:
        profile["prospective"] = prior.get("prospective", dict(status="local-only", jobs=[]))
    else:
        rows = companies.verified(jobs, postings)
        postings = [(body, job["url"]) for job, body, account in rows]
        urls = {url for body, url in postings}
        gaps = [(gap, url) for gap, url in gaps if url in urls]
        prospect_lookup = lookup if providers is None else custom_prospect
        profile["prospective"] = companies.prospective(
            rows, cache, prospects, prospect_lookup if active and not limited else None,
            anchors=list(_anchors(profile)), waiting=active is None and not limited,
            research_providers=providers, cursor=prior.get("prospective", {}).get("cursor", 0))
    prompts = {i["question"]: i for i in prior.get("questions", [])}
    prompts.update((i["question"], i) for i in questions(profile, postings))
    for gap, source in gaps:
        prompt = "What real example or credential, if any, shows " + gap["requirement"] + "?"
        prompts[prompt] = dict(question=prompt, line=0, evidence="Check this requirement against your CV.",
                               source=source)
    profile["questions"] = list(prompts.values())[-24:]
    dna.save(directory, profile)
    return profile


def _show_research(profile):
    print("Private research. Verify each source before using it. Public descriptions are prompts only.")
    past = profile["past"]
    print("Past employers and roles |", past["status"])
    for role in past["roles"]:
        print(ascii(role["company"]), "|", ascii(role["title"]), "| CV lines", *role["source_lines"])
        print(role["prompt"])
    for hit in profile["context"]:
        print(ascii(hit["topic"]), "|", ascii(hit["url"]), "|", ascii(hit["summary"]))
    print("Prospective employers |", profile["prospective"]["status"])
    if any(job["status"] == "local-only" for job in profile["prospective"]["jobs"]):
        print("For optional public research, add selected board identifiers (2 to 40 ASCII letters) "
              "to prospect_boards in your private plan and review the exact queries in setup.")
    for job in profile["prospective"]["jobs"]:
        print(ascii(job["company"]), "|", ascii(job["title"]), "|", ascii(job["url"]), "|", job["status"])
        for key, label in (("mentioned", "Posting mentions"), ("matched", "CV overlap"), ("check", "Check")):
            if job[key]:
                print(label, "|", ", ".join(job[key]))
        if job["source_lines"]:
            print("Related CV lines to check |", *job["source_lines"])
        print(job["prompt"])
        for hit in job["sources"]:
            print(ascii(hit["url"]), "|", ascii(hit["summary"]))


def command(args):
    if args.refresh_saved is not None:
        if (args.resume is not None or args.role or args.location is not None or args.salary_profile
                or args.job or args.draft or args.save or args.review):
            raise ValueError
        from . import profile_refresh
        return profile_refresh.command(args)
    if args.dry_run or args.auto_refresh is not None:
        raise ValueError
    salary = pay.load(args.salary_profile)
    location = plans._line(args.location, 240) if args.location is not None else ""
    raw, text = resume.read_document(args.resume)
    profile = dna.build(text, roles=args.role)
    title = args.role[0] if args.role else next((r["title"] for r in profile["roles"]), "")
    salary_title = title if args.role else pay.profile_title(text, profile)
    if args.draft and (not args.review or args.draft.exists() or args.draft.is_symlink()):
        raise ValueError
    if args.review and args.json:
        raise ValueError
    body = ""
    if args.job:
        body = resume.read_resume(args.job)
        if len(body) > 100000:
            raise ValueError
    if args.save or args.review:
        if len(args.role) > 1:
            raise ValueError
        track = {"cv": {"sha256": sha256(raw).hexdigest()}, "title": title}
        check = suitability.assess(text, title, body) if body else None
        gaps = [(g, "Supplied posting") for g in check["gaps"][:8]] if check else []
        profile = refresh(text, track, review=args.review, gaps=gaps,
                          postings=[(body, "Supplied posting")] if body else [])
    profile["ats"] = ats.assess(text, body, attachment={"name": args.resume.name, "buffer": raw,
                                                       "mimeType": apply._TYPES.get(args.resume.suffix.lower())})
    if body:
        facts = [x["answer"] for x in profile.get("confirmed", [])]
        profile["suitability"] = suitability.assess(text, title, body, confirmed=facts)
    if args.draft:
        draft.write(args.draft, text, profile["confirmed"])
    # The local display is assembled only after saving DNA and writing any draft.
    profile = dict(profile, salary=pay.estimate(salary_title, location, text=text, profile=salary, supplied=body))
    if args.json:
        print(json.dumps(profile))
    else:
        from .cli import _readiness
        print(*_readiness(profile), sep="\n")
        print(pay.describe(profile["salary"]))
        if args.save and not args.review:
            _show_research(profile)
        for key in ("checks", "fixes", "matched", "missing"):
            if profile["ats"][key]:
                print(key.capitalize(), "|", " ".join(profile["ats"][key]))
        for role in profile["roles"]:
            print(ascii(role["title"]), "|", role["origin"])
            print("Transferable skills |", ", ".join(role["transferable"]) or "Check the evidence")
            print(*role["focus"], *role["gaps"], sep="\n")
        for name in ("linkedin", "github"):
            print(name.title(), *profile[name], sep="\n")
        for q in profile.get("questions", []):
            print("CV line", q["line"], "|", q["question"])
        for answer in profile.get("confirmed", []):
            print("Confirmed detail |", ascii(answer["answer"]))
    return 0
