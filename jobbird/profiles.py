"""Profile DNA, public context and applicant-confirmed details stay separate."""

from contextlib import closing
from hashlib import sha256
import json
import re
import sqlite3
import time
from urllib.parse import urlsplit

from . import apply, ats, boards, context, dna, draft, plans, resume, suitability, webindex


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


def questions(profile, postings=()):
    """Return questions and their two sources. Never turn a match into a claim."""
    sources = [(r["summary"], r["url"]) for r in profile["context"]]
    sources.extend(postings)
    lines = [(n, line) for item in profile["timeline"]
             for n, line in zip(item["source_lines"], item["evidence"])]
    lines.extend((n, line) for role in profile["roles"]
                 for n, line in zip(role["source_lines"], role["evidence"]))
    found = []
    for anchor, signal, question in _CUES:
        example = next(((n, line) for n, line in lines if re.search(anchor, line, re.I)), None)
        source = next((url for desc, url in sources if re.search(signal, desc, re.I)), None)
        if example and source:
            found.append(dict(line=example[0], evidence=example[1], source=source, question=question))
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
            print("Public context |", ascii(item["source"]))
            answer = input(item["question"] + " ").strip()
            if not answer:
                continue
            if answer != "-":
                answer = plans._line(answer, 1000)
                if context.redact(answer) != " ".join(answer.split()):
                    raise ValueError("Omit contact details.")
            updates.append((item["question"], item["line"], answer))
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


def refresh(text, track, *, active=None, postings=(), gaps=(), review=False, errors=None):
    """Enrich one role, with at most one previously approved index query per pass."""
    folder = _folder(track["cv"]["sha256"])
    lock = folder / "snapshot.sqlite3"
    if not lock.exists() and not lock.is_symlink():
        lock.touch(mode=0o600, exist_ok=True)
    if not lock.is_file() or lock.is_symlink():
        raise ValueError
    with closing(sqlite3.connect(str(lock), timeout=45)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        profile = _update(folder, text, track, active, postings, gaps, errors)
    # Never hold the snapshot lock while waiting for a person. Answers have
    # their own transaction and cannot overwrite a later research update.
    profile["confirmed"] = _notes(folder, profile["questions"], review)
    return profile


def _update(folder, text, track, active, postings, gaps, errors):
    directory, prior = _snapshot(folder, track["title"])
    profile = dna.build(text, roles=[track["title"]], context=prior.get("context", []))
    done = profile["searched"] = prior.get("searched", [])
    approved = track.get("queries", [])
    if active and approved:
        if dna.queries(profile) != approved:
            errors.append("Research topics changed. Review them in setup.")
        elif query := next((q for q in approved if q not in done), None):
            time.sleep(7)
            if active():
                try:
                    profile["context"].extend(_lookup(query))
                    done.append(query)
                except (boards.BoardError, OSError):
                    errors.append("Profile research unavailable this pass.")
    prompts = {i["question"]: i for i in prior.get("questions", [])}
    prompts.update((i["question"], i) for i in questions(profile, postings))
    for gap, source in gaps:
        prompt = "What real example or credential, if any, shows " + gap["requirement"] + "?"
        prompts[prompt] = dict(question=prompt, line=0, evidence="Check this requirement against your CV.",
                               source=source)
    profile["questions"] = list(prompts.values())[-24:]
    dna.save(directory, profile)
    return profile


def command(args):
    raw, text = resume.read_document(args.resume)
    profile = dna.build(text, roles=args.role)
    title = args.role[0] if args.role else next((r["title"] for r in profile["roles"]), "")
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
    if args.json:
        print(json.dumps(profile))
    else:
        from .cli import _readiness
        print(*_readiness(profile), sep="\n")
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
