"""Read-only posting checks and LinkedIn research. Result links are never fetched."""

from . import boards, fit, forms, links, platforms, preparation, priority, resume, scout, workable
from .config import Board


def compare(text, skills):
    """Word overlap is evidence to review. It says nothing about screening outcomes."""
    if not text or not text.strip():
        return None
    terms = resume.skill_terms(" ".join(text.split()))
    if skills is None:
        return {"terms": list(terms)}
    return {"matched": [t for t in terms if t in skills],
            "not_seen": [t for t in terms if t not in skills]}


def review_url(board, posting):
    """Even custom career pages can be checked via their board's public ID."""
    if not posting.external_id:
        return None
    prefixes = {"greenhouse": f"job-boards.greenhouse.io/{board.slug}/jobs",
                "lever": f"jobs.lever.co/{board.slug}", "ashby": f"jobs.ashbyhq.com/{board.slug}"}
    if board.provider not in prefixes:
        return None
    url = f"https://{prefixes[board.provider]}/{posting.external_id}"
    try:
        parsed = links.identify(url)
    except ValueError:
        return None
    if (parsed["kind"] == "job" and parsed["provider"] == board.provider
            and parsed["id"] == posting.external_id and parsed["slug"] == board.slug):
        return parsed["url"]
    return None


def _public_job(info):
    """Only request fixed public endpoints, using validated board tokens and job IDs."""
    provider, slug, number = info["provider"], info["slug"], info["id"]
    if provider == "workday":
        from . import workday
        return workday.read(info["url"]), None
    if provider == "workable":
        url = info["url"]
        slug = workable.account(url)
        row = workable.matches(slug, {url: {}}).get(url) if slug else None
        if row is None:
            raise boards.BoardError("Could not confirm this Workable posting.")
        return boards.Posting(row["title"], row["location"], url, row["description"],
                              url.rstrip("/").rsplit("/", 1)[1]), None
    board = Board(provider, slug, slug)
    if provider == "greenhouse":
        if not number.isascii() or not number.isdecimal():
            raise ValueError("Expected a numeric Greenhouse posting ID.")
        row = boards._fetch_json("boards-api.greenhouse.io",
                                 f"/v1/boards/{slug}/jobs/{number}?questions=true")
        if not isinstance(row, dict) or str(row.get("id")) != number:
            raise boards.BoardError("Greenhouse did not return the requested posting.")
        job = boards._posting(provider, row)
        if not job.url or not 1 <= len(job.title) <= 500 or len(job.location) > 4096:
            raise boards.BoardError("Incomplete Greenhouse posting.")
        return job, row
    found = None
    for job in boards.read(board):
        if job.external_id.lower() == number.lower():
            if provider != "ashby":
                return job, None
            if found is not None:
                raise boards.BoardError("Ambiguous public posting.")
            found = job
    if found is not None:
        return found, None
    raise boards.BoardError("Posting ID absent from this public board. Check the employer page.")


def check_form(job):
    """Refresh effort only from a validated public Greenhouse listing ID."""
    info = links.identify(job["review_url"])
    if info["provider"] != "greenhouse" or info["slug"] != job["slug"]:
        raise ValueError("Invalid board for public form.")
    posting, row = _public_job(info)
    try:
        return posting, forms.from_greenhouse(row)
    except ValueError:
        return posting, None


def _form(source, questions):
    if not questions:
        return {"source": "unknown", "questions": [], "required": None, "optional": None,
                "unspecified": None}
    result = {"source": source, "questions": questions,
              "required": sum(q["required"] is True for q in questions),
              "optional": sum(q["required"] is False for q in questions),
              "unspecified": sum(q["required"] is None for q in questions)}
    if source == "supplied":
        result["guide"] = preparation.form_guide(questions)
    return result


def render_guide(report) -> list[str]:
    """Return label-free checklist lines for either offline review mode."""
    form = report.get("form", {})
    decision = report.get("decision", {})
    if (form.get("source") != "supplied" or report.get("preparation", {}).get("state") == "stop"
            or decision.get("status") == "closed" or decision.get("constraints") == "conflict"):
        return []
    # Derive all display text from the fixed vocabulary, never from supplied advice.
    guide = preparation.form_guide(form["questions"])
    lines = ["Form checklist | Supplied fields only. Verify every answer and check later pages."]
    for page in guide["pages"]:
        title = "Page unspecified" if page["page"] is None else f"Page {page['page']}"
        lines.append(f"{title} | {page['answered']} answered, {page['missing']} missing, "
                     f"{page['unknown']} unknown")
        for group in page["groups"]:
            title = group["section"].replace("_", " ").capitalize()
            if group["repeat"] is not None:
                title += f" {group['repeat']}"
            lines.append(title)
            for item in group["fields"]:
                flags = [item["requirement"], item["answer"]]
                if item["changed"]:
                    flags.append("changed")
                if item["manual"]:
                    flags.append("manual review")
                lines.append(f"  #{item['number']} {item['field'].replace('_', ' ')} | "
                             + ", ".join(flags) + " | " + item["guidance"])
    return lines


def _validate_text(text):
    if not isinstance(text, str) or len(text) > 100000 or not text.strip():
        raise ValueError("Use 1 to 100000 characters of public posting text.")


def inspect_job(url, *, resume_text=None, job_text=None, fields=None, prepare=False, letter_text=None):
    if prepare and (not isinstance(resume_text, str) or not resume_text.strip()):
        raise ValueError("Pass resume_text or start JobHawk with --resume.")
    if letter_text is not None and (not isinstance(letter_text, str) or not letter_text.strip()
                                    or len(letter_text) > 100000):
        raise ValueError("Use 1 to 100000 characters for the cover letter.")
    info = links.opening(url)
    skills = resume.resume_skills(resume_text) if resume_text is not None else None
    if job_text is not None:
        _validate_text(job_text)
    supplied = job_text is not None or fields is not None
    report = {
        "mode": "inspect", "link": info, "source": "supplied" if supplied else "link_only",
        "form": _form("supplied", forms.from_labels(fields, for_review=True) if fields is not None else []),
        "skills": compare(job_text, skills), "errors": [],
    }
    def finish(text):
        report["decision"] = priority.evaluate(
            fit.profile(resume_text) if resume_text is not None else None,
            report.get("title", ""), text, provider=info["provider"], location=report.get("location", ""),
            status="open" if report["source"] == "public_board" else "unverified",
            skills=report["skills"], questions=report["form"]["questions"] or None)
        if resume_text:
            from . import ats, suitability
            report["suitability"] = suitability.assess(resume_text, report.get("title", ""), text)
            report["ats"] = ats.assess(resume_text, text)
        if prepare:
            report["mode"] = "prepare"
            report["application"] = platforms.handoff(info["provider"], report["decision"])
            # Only the canonical employer board page may be offered for handoff.
            report.pop("posting_url", None)
            report["preparation"] = preparation.prepare(report, resume_text, letter_text=letter_text, job_text=text)
        return report

    supported = info["provider"] in ("greenhouse", "lever", "ashby") or workable.account(info["url"])
    if supplied or info["kind"] != "job" or not supported:
        return finish(job_text or "")

    try:
        job, row = _public_job(info)
    except (boards.BoardError, OSError) as exc:
        report["errors"].append(str(exc) if isinstance(exc, boards.BoardError) else "Board unavailable.")
        return finish("")
    report.update(source="public_board", title=job.title, location=job.location, posting_url=job.url,
                  skills=compare(job.title + "\n" + job.description, skills))
    if row is not None:
        try:
            report["form"] = _form("greenhouse", forms.from_greenhouse(row))
        except ValueError:
            report["errors"].append("Could not interpret Greenhouse questions. Check the employer form.")
    return finish(job.description)


def linkedin(resume_text, saved=None, *, offline=False, limit=5, index_hits=None, use_reach=False):
    """Use public search by default. Explicit inputs and offline mode never call a provider."""
    if use_reach and (offline or saved is not None or index_hits is not None):
        raise ValueError("Choose Agent Reach or an offline source.")
    if index_hits is not None and (saved is not None or offline):
        raise ValueError("Choose either assistant search results or offline review.")
    if saved is None and not offline:
        profile = resume.infer(resume_text)
        return scout.find(profile, resume.resume_skills(resume_text), person=fit.profile(resume_text),
                          limit=limit, index_hits=index_hits, use_reach=use_reach)
    if saved is None:
        saved = []
    if not isinstance(saved, list) or len(saved) > 25:
        raise ValueError("Supply a list of up to 25 LinkedIn job or post links.")
    profile = resume.infer(resume_text, require_title=not saved)
    skills = resume.resume_skills(resume_text)
    person = fit.profile(resume_text)
    leads = {}
    fragments = {}
    for item in saved:
        if not isinstance(item, dict) or set(item) not in ({"url"}, {"url", "text"}):
            raise ValueError("Each saved lead needs a public URL and optional public text only.")
        if not isinstance(item["url"], str):
            raise ValueError("Use public LinkedIn job or post links.")
        info = links.identify(item["url"])
        if info["provider"] != "linkedin" or info["kind"] not in ("job", "post"):
            raise ValueError("Use public LinkedIn job or post links.")
        if "text" in item:
            _validate_text(item["text"])
        evidence = compare(item.get("text"), skills)
        key = (info["kind"], info["id"] or info["url"])
        lead = leads.setdefault(key, {"url": info["url"], "kind": info["kind"],
                                      "skills": None, "matches": 0})
        if evidence is not None:
            fragments.setdefault(key, []).append(item["text"])
            if lead["skills"] is None:
                lead["skills"] = evidence
            else:
                for group, terms in evidence.items():
                    lead["skills"][group] = list(dict.fromkeys(lead["skills"][group] + terms))
            lead["matches"] = len(lead["skills"]["matched"])
    for key, lead in leads.items():
        lead["decision"] = priority.evaluate(
            person, "", " ".join(fragments.get(key, [])), provider="linkedin",
            status="unverified", skills=lead["skills"])
    ranked = sorted(leads.values(), key=lambda lead: (
        priority.key(lead["decision"]), -lead["matches"], not lead["skills"]))
    priority.numbered(ranked)
    return {"mode": "linkedin", "source": "offline", "searches": links.searches(profile.titles), "leads": ranked,
            "verified": False, "errors": []}
