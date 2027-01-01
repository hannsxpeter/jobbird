"""Local, interactive enrollment. Search results and prompts cannot edit a plan."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time

from . import (apply, approval, companies, directory, dna, engine, mailapply, pay, platforms, reports, research_sources,
               resume, routing, storage)
from .config import ENDPOINTS


TAILOR = "dna-v1"


class TailoringRequiresDocx(ValueError):
    """Safe setup guidance for an unsupported tailoring source."""


def _require_docx(path):
    if path.suffix.lower() != ".docx":
        raise TailoringRequiresDocx("Tailoring requires a DOCX master CV. Use 'jobhawk resume --out' "
                                    "to create a DOCX, then review and approve it in setup.")


def private(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or path.resolve() != path.absolute()
            or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
        raise ValueError("Choose a private local directory.")
    return path


def root():
    base = storage.directory(Path.home().resolve())
    base.mkdir(mode=0o700, exist_ok=True)
    info = base.lstat()
    if (not stat.S_ISDIR(info.st_mode) or (os.name == "posix"
            and (info.st_uid != os.getuid() or info.st_mode & 0o022))):
        raise ValueError
    return private(base / "autopilot")


def _unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError
    return obj


def read_json(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 128 * 1024:
        raise ValueError
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def _fields(obj, required, optional=()):
    if type(obj) is not dict or not set(required) <= obj.keys() <= set(required) | set(optional):
        raise ValueError


def _line(s, limit=120):
    if type(s) is not str or not 1 <= len(s) <= limit or not s.isprintable() or s.strip() != s:
        raise ValueError
    return s


def _bounded(n, low, high):
    if type(n) is not int or not low <= n <= high:
        raise ValueError
    return n


def _file(path, attach=False, *, tailor=False):
    path = path.expanduser().resolve(strict=True)
    if tailor:
        _require_docx(path)
    _line(path.name)
    if "\\" in path.name or (attach and path.suffix.lower() not in apply._TYPES):
        raise ValueError
    data, text = resume.read_document(path)
    return {"path": str(path), "sha256": sha256(data).hexdigest()}, text


def read_cv(track):
    item = track["cv"]
    path = Path(item["path"])
    data, text = resume.read_document(path)
    if sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("CV changed. Review the new file in setup.")
    if track["letter"] and _file(Path(track["letter"]["path"]))[0] != track["letter"]:
        raise ValueError("Letter changed. Review the new file in setup.")
    return text, {"name": path.name, "mimeType": apply._TYPES.get(path.suffix.lower()), "buffer": data}


def version(item):
    return Path(item["path"]).name + " [" + item["sha256"][:10] + "]"


def _profile_families(grant):
    _fields(grant, ("version", "count", "digest", "families"))
    _bounded(grant["count"], 1, 512)
    families = grant["families"]
    if (grant["version"] != "profiles-v1" or type(grant["digest"]) is not str
            or not re.fullmatch("[0-9a-f]{64}", grant["digest"])
            or type(families) is not list or not 1 <= len(families) <= len(resume.ROLE_TITLES)
            or any(type(role) is not str or role not in resume.ROLE_TITLES for role in families)
            or len(set(families)) != len(families)):
        raise ValueError
    return families


def _load_profile_grant(expected=None):
    from . import profile_library

    try:
        catalog = profile_library.load() if expected is None else profile_library.load(expected)
    except ValueError:
        raise ValueError("Check the approved profile library and repeat setup.") from None
    families = _profile_families(catalog.grant)
    if expected is not None and catalog.grant != expected:
        raise ValueError
    return dict(catalog.grant, families=families.copy())


@contextmanager
def _resume_errors():
    try:
        yield
    except (ValueError, OSError) as error:
        approval._propagate_interrupt(error)
        raise ValueError("Check the approved resume files and contact details, then repeat setup.") from None


def _check_resumes(track):
    if "resume_library" in track:
        from . import resume_library

        with _resume_errors():
            resume_library.check(track["resume_library"])


def _profile_track(plan):
    """Only the enrolled track has the fixed internal title and search anchor."""
    tracks = plan.get("tracks")
    if ("auto_profile" in plan or "resume_library" in plan or type(tracks) is not list or not 1 <= len(tracks) <= 8
            or any(type(t) is not dict for t in tracks)):
        raise ValueError
    if not any("auto_profile" in t or "resume_library" in t for t in tracks):
        return None
    if len(tracks) != 1 or plan.get("outreach") != [] or "auto_profile" not in tracks[0]:
        raise ValueError
    track = tracks[0]
    anchor = _profile_families(track["auto_profile"])[0]
    if track.get("title") != anchor or track.get("search") != anchor:
        raise ValueError
    if "resume_library" in track:
        from . import resume_library

        grant = track["resume_library"]
        with _resume_errors():
            resume_library.validate(grant)
        if (track.get("cv") != grant["files"][0] or track.get("letter") is not None
                or track.get("queries") != [] or "research_grant" in track
                or plan.get("research") is not False or "research_providers" in plan
                or plan.get("prospects") is not None or plan.get("prospect_queries")):
            raise ValueError
    return track


def _track(raw, base, auto, acting, research, guest, *, pool=None):
    if pool is None:
        _fields(raw, ("cv",), ("title", "location", "letter", "search", "salary", "tailor", "auto_profile"))
    if type(raw.get("tailor", False)) is not bool:
        raise ValueError("Use true or false for per-track tailoring.")
    automatic = pool is not None or "auto_profile" in raw
    if automatic and (raw.get("auto_profile", True) is not True or "title" in raw or "search" in raw):
        raise ValueError
    tailor = raw.get("tailor", False) or (automatic and acting)
    salary = pay.validate(raw["salary"]) if "salary" in raw else None
    if pool is None:
        cv, text = _file(base / _line(raw["cv"], 1024), auto, tailor=tailor)
    else:
        cv, text = pool.entries[0].pin, pool.entries[0].text
    if automatic:
        grant = _load_profile_grant()
        title = search = grant["families"][0]
    else:
        default = resume.infer(text, require_title=False).titles
        title = _line(raw.get("title") or (default[0] if default else ""))
        search = raw.get("search")
        if "search" not in raw:
            search = next(iter(resume.resolve_title(title)), None)
    if type(search) is not str or search not in resume.ROLE_TITLES:
        raise ValueError("Choose a known search role.")
    location = raw.get("location", "")
    if acting or location != "":
        _line(location, 240)
    letter = _file(base / _line(raw["letter"], 1024))[0] if "letter" in raw else None
    result = dict(cv=cv, title=title, location=location, search=search, letter=letter)
    if automatic:
        result["auto_profile"] = grant
    if pool is not None:
        result["resume_library"] = pool.grant
    if tailor:
        result["tailor"] = True  # Proposal only, never a stored grant.
    if salary is not None:
        result["salary"] = salary
    result["queries"] = []
    if pool is None:
        profile = dna.build(text, roles=[title])
        if research:
            result["queries"] = list(dna.queries(profile))
    if auto or (pool is not None and acting):
        contacts = apply.contacts(text)
        if pool is not None:
            from . import resume_library

            with _resume_errors():
                resume_library.validate_contacts(pool, contacts)
    if auto:
        result["contacts"] = contacts
        if guest:
            apply.split_name(result["contacts"])
        current_city = apply._contact_field("Current location if asked (Enter skips forms needing it): ",
                                            optional=True)
        if current_city:
            result["contacts"]["location"] = current_city
    return result


def _destinations(raw, plan):
    mail = raw.get("mail")
    sheet = raw.get("sheet")
    outreach = raw.get("outreach", [])
    if mail is not None:
        _fields(mail, ("service", "account"), ("report_to",))
        if "report_to" in mail:
            reports.validate_email(mail["account"], mail["service"], mail["report_to"])
        elif not outreach and not raw.get("email_applications"):
            raise ValueError
    if sheet is not None:
        _fields(sheet, ("account", "spreadsheet_id", "tab"))
        reports.validate_sheet(sheet["account"], sheet["spreadsheet_id"], sheet["tab"])
    if type(outreach) is not list or len(outreach) > 30 or (outreach and not mail):
        raise ValueError
    seen = set()
    for item in outreach:
        _fields(item, ("company", "title", "to", "subject", "body"))
        reports.validate_email(mail["account"], mail["service"], item["to"])
        if item["to"].casefold() == mail.get("report_to", "").casefold():
            raise ValueError("Use a separate personal report inbox.")
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", item["company"])
                or item["title"] not in {track["title"] for track in plan["tracks"]}):
            raise ValueError
        key = item["company"].casefold(), item["title"].casefold()
        if key in seen:
            raise ValueError("Choose one message per employer and role.")
        seen.add(key)
        _line(item["subject"], 150)
        _line(item["body"].replace("\n", " "), 2000)
    plan.update(mail=mail, sheet=sheet, outreach=outreach)
    if "email_applications" in raw:
        mailapply.enroll(raw["email_applications"], plan)


def _search(raw):
    if "search_providers" not in raw:
        if "fallback_boards" in raw:
            raise ValueError("Set search_providers before selecting fallback boards.")
        return {}
    providers = raw["search_providers"]
    defaults = routing.DEFAULT_BOARDS if type(providers) is list and "boards" in providers else ()
    ids = raw.get("fallback_boards", list(defaults))
    routing.validate(providers, ids)
    return dict(search_providers=providers.copy(), fallback_boards=ids.copy())


def _check_files(files):
    if (type(files) is not list or len(files) > 2 or any(f not in ("csv", "xlsx") for f in files)
            or len(set(files)) != len(files)):
        raise ValueError


def _check_profile_settings(plan, track):
    """Reject malformed stored scopes before reserving a search or reading a library."""
    _fields(plan, ("apply", "platforms", "research", "tracks", "files", "hours", "days", "mail", "sheet",
                   "outreach", "prospects"),
            ("email_applications", "search_providers", "fallback_boards", "research_providers"))
    _fields(track, ("cv", "title", "search", "location", "letter", "queries", "auto_profile"),
            ("tailor", "contacts", "salary", "research_grant", "resume_library"))
    _bounded(plan["hours"], 1, 168)
    _bounded(plan["days"], 1, 365)
    _check_files(plan["files"])
    if (type(plan["research"]) is not bool or type(track["queries"]) is not list
            or len(track["queries"]) > 12 or (track["queries"] and not plan["research"])
            or any(type(q) is not str or not q for q in track["queries"])
            or ("contacts" in track) != plan["apply"] or (not plan["apply"] and plan["platforms"] != [])):
        raise ValueError
    providers = plan.get("research_providers")
    if providers is None and "exa" not in plan.get("search_providers", ["exa"]):
        if plan["research"] or plan["prospects"] is not None:
            raise ValueError
    if plan["prospects"] is not None and not companies._approved(plan["prospects"], providers):
        raise ValueError
    if plan["apply"]:
        contacts = track["contacts"]
        _fields(contacts, ("name", "email"), ("phone", "location", "first_name", "last_name"))
        for value in contacts.values():
            _line(value, 254)
    if track["location"] != "":
        _line(track["location"], 240)
    if "salary" in track:
        pay.validate(track["salary"])
    for key in ("cv", "letter"):
        item = track[key]
        if key == "letter" and item is None:
            continue
        _fields(item, ("path", "sha256"))
        if (type(item["path"]) is not str or not Path(item["path"]).is_absolute()
                or type(item["sha256"]) is not str or not re.fullmatch("[0-9a-f]{64}", item["sha256"])):
            raise ValueError
    _destinations(plan, plan.copy())


def _check_tailoring(plan, *, proposal=False):
    if "tailor" in plan:
        raise ValueError
    automatic = _profile_track(plan)
    if automatic is not None:
        acting = bool(plan.get("apply") or plan.get("email_applications"))
        if type(plan.get("apply")) is not bool or ("tailor" in automatic) != acting:
            raise ValueError
        if not proposal:
            _check_profile_settings(plan, automatic)
    selected = [track for track in plan["tracks"] if "tailor" in track]
    if not selected:
        return
    if type(plan["apply"]) is not bool:
        raise ValueError
    if plan["apply"]:
        platforms.enrollment(plan.get("platforms"))
    if not proposal and automatic is None and "email_applications" in plan:
        # Revalidate the exact recipients and their unique track bindings.
        mailapply.enroll(plan["email_applications"], plan.copy())
    for track in selected:
        if not proposal and track["tailor"] != TAILOR:
            raise ValueError
        _require_docx(Path(track["cv"]["path"]))
        _line(track["title"])
        _line(track["location"], 240)
        if not plan["apply"] and automatic is None and not mailapply.for_track(plan, track):
            raise ValueError("Tailoring requires an approved application route for this track.")


def configure(raw, base, *, offer_research=False):
    plan, _ = _proposal(raw, base, offer_research=offer_research)
    return plan


def _proposal(raw, base, *, offer_research):
    """Keep the source preview in memory and out of the settings and reports."""
    _fields(raw, ("tracks",), ("apply", "platforms", "research", "hours", "days", "files", "mail",
                               "sheet", "outreach", "email_applications", "prospect_boards",
                               "search_providers", "fallback_boards", "research_providers"))
    if (type(raw["tracks"]) is not list or not 1 <= len(raw["tracks"]) <= 8
            or any(type(t) is not dict for t in raw["tracks"])):
        raise ValueError
    library = any("resume_library" in t for t in raw["tracks"])
    automatic = library or any("auto_profile" in t for t in raw["tracks"])
    if automatic and (len(raw["tracks"]) != 1 or raw.get("outreach", []) != []):
        raise ValueError
    if library:
        source = raw["tracks"][0]
        _fields(source, ("resume_library",), ("location", "auto_profile", "salary", "tailor"))
        if (source.get("auto_profile", True) is not True
                or raw.keys() & {"outreach", "research", "research_providers", "prospect_boards"}):
            raise ValueError("Use one resume library without outreach or online research.")
        offer_research = False
    days = _bounded(raw.get("days", 7), 1, 365)
    search = _search(raw)
    if "research_providers" in raw:
        research_sources.validate(raw["research_providers"])
        search["research_providers"] = raw["research_providers"].copy()
    online = "research_providers" in search or "exa" in search.get("search_providers", ["exa"])
    auto, research = raw.get("apply", False), raw.get("research", offer_research and online)
    if not online and (research or raw.get("prospect_boards")):
        raise ValueError("Select research providers to review online research without Exa.")
    proposed = companies.queries(raw.get("prospect_boards", []))
    if type(auto) is not bool or type(research) is not bool or (auto and not apply.available()):
        raise ValueError
    if "platforms" in raw and not auto:
        raise ValueError("Platforms require application enrollment.")
    destinations = platforms.enrollment(raw.get("platforms", ["lever"])) if auto else []
    files = raw.get("files", ["csv"])
    _check_files(files)
    if auto or raw.get("outreach") or raw.get("email_applications"):
        from .hunt import find_spec
        if find_spec("crawlee") is None:
            raise ValueError("Install the crawl extra.")
    pool = None
    if library:
        from . import resume_library

        with _resume_errors():
            pool = resume_library.scan(base / _line(source["resume_library"], 1024))
            resume_library.validate(pool.grant)
            if [entry.pin for entry in pool.entries] != pool.grant["files"]:
                raise ValueError
    acting = bool(auto or raw.get("outreach") or (automatic and raw.get("email_applications")))
    tracks = [_track(t, base, auto, acting, research, bool(set(destinations) - {"lever"}), pool=pool)
              for t in raw["tracks"]]
    if len({(t["title"].casefold(), t["location"].casefold()) for t in tracks}) != len(tracks):
        raise ValueError
    plan = dict(apply=auto, platforms=destinations, research=research, tracks=tracks, files=files,
                prospect_queries=proposed, **search,
                hours=_bounded(raw.get("hours", 1), 1, 168), days=days)
    _destinations(raw, plan)
    _check_tailoring(plan, proposal=True)
    return plan, pool


def confirm(action):
    token = action + " " + secrets.token_hex(5)
    if not approval._ask(f"To approve, type {token}", token):
        raise ValueError("Cancelled.")


def _offer(action):
    token = action + " " + secrets.token_hex(5)
    return approval._ask(f"Type {token} to approve. Press Enter to keep this pass local.", token)


def _past_grant(providers, queries):
    return dict(scope=research_sources.SCOPE, providers=providers,
                requests=[research_sources.requests(q, providers) for q in queries])


def _prospect_grant(providers, proposed):
    return dict(scope=research_sources.SCOPE, providers=providers, queries=proposed,
                requests={k: research_sources.requests(q, providers) for k, q in proposed.items()})


def _show_requests(providers, requests):
    shown = False
    for provider in providers:
        terms = dict.fromkeys(row[provider] for row in requests if row.get(provider))
        if not terms:
            continue
        if provider == "wikipedia":
            print("Wikipedia | https://en.wikipedia.org/w/rest.php/v1/search/page")
        elif provider == "searxng":
            print("SearXNG | http://127.0.0.1:8080/search | The operator chooses the upstream engines "
                  "that receive these queries. Check those settings before approval.")
        else:
            raise ValueError
        print(*terms, sep="\n")
        shown = True
    return shown


def _custom_research(plan):
    providers = plan["research_providers"]
    print("Research stays local unless approved below. Each approved pass may send one topic per run "
          "to the listed providers in order until stopped. Results stay private and never count as experience.")
    past = []
    for track in plan["tracks"]:
        grant = track["research_grant"] = _past_grant(providers, track["queries"])
        past.extend(grant["requests"])
    print("Past employers and roles | These exact queries may reveal your work or education history.")
    plan["research"] = _show_requests(providers, past) and _offer("RESEARCH") is True
    if not plan["research"]:
        for track in plan["tracks"]:
            track["queries"] = []
            track["research_grant"]["requests"] = []

    print("Prospective employers | Analyze verified postings locally. Send only the exact queries below "
          "when a verified open posting matches the approved board account. This may reveal employer interest.")
    grant = _prospect_grant(providers, plan.pop("prospect_queries"))
    plan["prospects"] = None
    if _show_requests(providers, grant["requests"].values()) and _offer("PROSPECTS") is True:
        plan["prospects"] = grant
    print("Research | Past", "approved" if plan["research"] else "local-only",
          "| Prospective", "approved" if plan["prospects"] else "local-only")


def _research(plan):
    if "research_providers" in plan:
        return _custom_research(plan)
    if "exa" not in plan.get("search_providers", ["exa"]):
        plan.pop("prospect_queries")
        plan["prospects"] = None
        print("Both research passes stay local.")
        return
    print("Both research passes run locally. Optional Exa searches recur until stopped. "
          "Results stay in your private profile and never count as your experience.")
    if plan["research"] and any(t["queries"] for t in plan["tracks"]):
        print("Past employers and roles | Send only these exact queries to Exa at https://mcp.exa.ai, "
              "at most one per run. They may reveal your work and education history.")
        for query in dict.fromkeys(q for t in plan["tracks"] for q in t["queries"]):
            print(query)
        plan["research"] = _offer("RESEARCH")
    else:
        plan["research"] = False
    if not plan["research"]:
        for track in plan["tracks"]:
            track["queries"] = []
    proposed = plan.pop("prospect_queries")
    plan["prospects"] = None
    if proposed:
        print("Prospective employers | Send only these exact queries to Exa at https://mcp.exa.ai, "
              "at most one per run, "
              "when a verified open posting matches the board identifier. This may reveal employer interest.")
        for query in proposed.values():
            print(query)
        if _offer("PROSPECTS") is True:
            plan["prospects"] = dict(scope=companies.SCOPE, queries=proposed)
    else:
        print("Prospective employers | Check verified postings locally. To review exact Exa queries later, "
              "add public board identifiers to prospect_boards in your plan and run setup again.")
    print("Exa research | Past", "approved" if plan["research"] else "local-only",
          "| Prospective", "approved" if plan["prospects"] else "local-only")


def _disclose_search(plan):
    print("Recurring discovery runs in this order until stopped. Each pass uses one generic role.")
    track = _profile_track(plan)
    roles = track["auto_profile"]["families"] if track else dict.fromkeys(t["search"] for t in plan["tracks"])
    print("Generic roles |", ", ".join(roles))
    for provider in plan["search_providers"]:
        if provider == "exa":
            print("Exa | Send the generic role to https://mcp.exa.ai for public searches.")
        elif provider == "searxng":
            print("SearXNG | Send the generic role to http://127.0.0.1:8080/search. "
                  "Enable JSON locally. The operator chooses which upstream engines receive the search.")
        elif provider == "himalayas":
            print("Himalayas | Send the generic role to https://himalayas.app for manual leads.")
        elif provider == "directory":
            print("Directory | Download the same public CSV for everyone without search terms from", directory.URL)
            print("Match board IDs locally using the role and CV skills. Employers can change on every pass. "
                  "We rotate through up to 6 matching boards per pass, separately from pinned boards. "
                  "Request listings by board ID only. SEARCH grants discovery only.")
            for name in ("greenhouse", "ashby", "lever"):
                print(name, "| https://" + ENDPOINTS[name][0])
        elif provider == "boards":
            print("Public boards | Request listings by board ID only. Match the role locally.")
            for item in plan["fallback_boards"]:
                print(item, "|", ENDPOINTS[item.partition(":")[0]][0])
    print("Separate checks can verify individual listings on supported employer sites. "
          "Discovery does not send your CV or contact details.")


def _resume_filenames(plan):
    if not plan["apply"] and not plan.get("email_applications"):
        return "This plan is for review only. No Resume.docx will be sent."
    names = "Form uploads use Resume.docx." if plan["apply"] else "The local file is named Resume.docx."
    if plan.get("email_applications"):
        names += " Email attachments use CV.docx."
    return names


def _disclose_resumes(pool, plan):
    print(f"Resume sources | {len(pool.entries)} eligible | {pool.skipped} skipped")
    for entry in pool.entries:
        relative = Path(entry.pin["path"]).relative_to(pool.grant["root"])
        print(entry.key, "|", json.dumps(str(relative)), "|", entry.pin["sha256"])
    print("Any listed file may be selected for a verified opening. Only that file supplies applicant facts. "
          "New or changed files need fresh approval. With separate application and tailoring approval, "
          "only a regenerated DOCX can be sent as your CV. Source files stay local.")
    print(_resume_filenames(plan))
    confirm("RESUMES")


@contextmanager
def _state(*, create=False):
    folder = root()
    path = folder / "settings.sqlite3"
    if create and not path.exists():
        path.touch(mode=0o600, exist_ok=False)
    if (not path.is_file() or path.is_symlink() or path.stat().st_size > 2_000_000
            or (os.name == "posix" and path.stat().st_mode & 0o077)):
        raise ValueError
    db = sqlite3.connect(str(path), timeout=45)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute("CREATE TABLE IF NOT EXISTS plan (id INTEGER PRIMARY KEY, token TEXT, "
                           "settings TEXT, slot INTEGER, next_run INTEGER, last TEXT)")
            yield db
    finally:
        db.close()


def setup(args):
    if not apply._terminal():
        raise ValueError("Use your own interactive terminal.")
    storage.directory(Path.home().resolve())
    cv = args.cv or args.cv_path
    automatic = getattr(args, "auto_profile", False)
    library = getattr(args, "resume_library", None)
    if library is not None and (cv or args.plan or args.title is not None or args.research
                                or args.research_provider or args.prospect_board):
        raise ValueError("Use a resume library without a CV, title, plan or online research.")
    if type(automatic) is not bool or (automatic and (args.plan or args.title is not None)):
        raise ValueError
    defaults = not (args.plan or args.provider)
    if args.plan:
        if (cv or args.apply or args.tailor or args.platform or args.research or args.title is not None or args.location
                or args.research_provider or args.prospect_board or args.cooldown_days is not None):
            raise ValueError
        raw = read_json(args.plan)
        base = args.plan.resolve().parent
    else:
        base = Path.cwd()
        providers = args.provider or ["exa", "himalayas", "boards"]
        if (not cv and library is None) or ((args.platform or args.tailor) and not args.apply):
            raise ValueError
        location = args.location or ""
        if args.apply and not location:
            location = input("Exact job location to allow, such as Remote: ").strip()
        if library is not None:
            target = dict(resume_library=str(library))
        else:
            target = dict(cv=str(cv), auto_profile=True) if automatic else dict(cv=str(cv), title=args.title)
        raw = dict(tracks=[dict(location=location, tailor=args.tailor, **target)],
                   apply=args.apply, search_providers=providers)
        if args.prospect_board:
            raw["prospect_boards"] = args.prospect_board
        if args.cooldown_days is not None:
            raw["days"] = args.cooldown_days
        if args.platform:
            raw["platforms"] = args.platform
        if args.research:
            raw["research"] = True
        if args.research_provider:
            raw["research_providers"] = args.research_provider
    plan, pool = _proposal(raw, base, offer_research=True)
    profile_track = _profile_track(plan)
    print("Proposed recurring plan. The runner can act until stopped. Local files include private information.")
    preview = plan
    if pool is not None:
        visible = {key: value for key, value in profile_track.items()
                   if key not in ("resume_library", "cv", "title", "search")}
        preview = dict(plan, tracks=[visible])
    print(json.dumps(preview, indent=2, ensure_ascii=True))
    days = plan["days"]
    print(f"Company cooldown after each attempt is {days} day{'s' if days != 1 else ''}. "
          "Longer existing waits still apply.")
    print("This replaces any active local plan.")
    if pool is not None:
        _disclose_resumes(pool, plan)
    if profile_track is not None:
        grant = profile_track["auto_profile"]
        count = grant["count"]
        print(f"Profile DNA | {count} profile{'s' if count != 1 else ''} |", ", ".join(grant["families"]))
        print("Search rotates through one family per pass. The first family is only a setup reference. "
              "Compare each verified opening with all approved profiles by duties.")
        if pool is None:
            print("Only the approved master CV supplies applicant facts.")
        print("With separate application approval, an eligible verified job in any approved family can receive "
              "your CV at the approved location. Email still requires an exact approved rule.")
        confirm("PROFILES")
    if "search_providers" not in plan:
        print("Searches send a generic role to the public index.")
    elif not defaults:
        _disclose_search(plan)
        confirm("SEARCH")
    print("Run 'jobhawk autopilot stop' to revoke. Data already shared cannot be recalled.")
    if plan["apply"]:
        names = ", ".join(platforms.BROWSER[p] for p in plan["platforms"])
        scope = "any approved family and the exact location" if profile_track else "these titles and locations"
        document = "a regenerated Resume.docx" if pool is not None else "your approved CV"
        print(f"Any employer matching {scope} on verified {names} forms can receive {document} "
              "and contact data without further prompts. Filling can share data immediately.")
        confirm("APPLY")
        for provider in plan["platforms"]:
            if provider != "lever":
                print(f"Allow recurring guest applications on {platforms.BROWSER[provider]}.")
                if provider == "workday":
                    print("This includes checking public job pages on Workday tenant sites.")
                confirm("APPLY " + provider.upper())
    if plan["outreach"]:
        print("Send these exact messages once to these recipients on matching Lever postings.")
        confirm("OUTREACH")
    mailapply.confirm(plan, confirm)
    for number, track in enumerate(plan["tracks"], 1):
        if track.get("tailor") is True:
            scope = "All approved families" if profile_track else f"Role {track['title']!r}"
            selection = ("select one approved source and regenerate the CV locally. "
                         "Use only that source for the CV and any cover letter. " + _resume_filenames(plan)
                         if pool is not None else
                         "select the original master CV or a tailored DOCX. All generated CVs and cover letters "
                         "use only facts from the approved CV.")
            guest_letter = ("Supported guest forms may also receive a generated DOCX "
                            "cover letter in a dedicated upload field. " if pool is None or plan["apply"] else "")
            print(f"Track {number} | {scope} | Location {track['location']!r} | "
                  f"For future verified openings, use local Profile DNA to {selection} {guest_letter}"
                  "Only an approved email application with the exact body {{cover_letter}} may use "
                  "a generated plain text letter. Other messages stay unchanged. Saved letters are manual only.")
            confirm("TAILOR")
    if pool is None:
        _research(plan)
    else:
        plan.pop("prospect_queries")
        plan["prospects"] = None
        print("Resume selection stays local. Online research and profile updates are off.")
    if plan["mail"] and plan["mail"].get("report_to"):
        versions = "document fingerprints" if pool is not None else "document version names"
        print(f"Send every run report including job links and {versions} to the address above.")
        confirm("EMAIL")
    if plan["sheet"]:
        print("Append each report to the specified spreadsheet. Other people may have access.")
        confirm("SHEET")
    if defaults:
        _disclose_search(plan)
        print("ENABLE approves these recurring searches and the plan above.")
    confirm("ENABLE")
    # Release the preview before reloading just the approved files.
    del pool
    from . import profiles
    research = dict(research_providers=plan["research_providers"]) if "research_providers" in plan else {}
    for track in plan["tracks"]:
        if track.get("tailor") is True:
            track["tailor"] = TAILOR
        if "resume_library" not in track:
            text, _ = read_cv(track)
            if "auto_profile" not in track:
                profiles.refresh(text, pay.without_salary(track), jobs=[], prospects=plan["prospects"], **research)
                continue
        _load_profile_grant(track["auto_profile"])
        if "resume_library" in track:
            from . import resume_library

            with _resume_errors():
                expected = track["resume_library"]
                if resume_library.load(expected).grant != expected:
                    raise ValueError
    folder = root()
    if plan["apply"] or plan["outreach"] or plan.get("email_applications"):
        engine.initialize(private(folder / "pacing"))
    nonce = secrets.token_hex(16)
    token = nonce + "." + sha256((nonce + json.dumps(plan)).encode()).hexdigest()
    with _state(create=True) as db:
        if profile_track is not None:
            _check_resumes(profile_track)
        db.execute("INSERT INTO plan VALUES(1,?,?,0,0,NULL) ON CONFLICT(id) DO UPDATE SET "
                   "token=excluded.token, settings=excluded.settings, slot=0, last=NULL",
                   (token, json.dumps(plan)))
    print("Configured. Run jobhawk autopilot run --loop to keep checking, or schedule jobhawk autopilot run.")
    return 0


def stop():
    with _state() as db:
        db.execute("UPDATE plan SET token=NULL, settings=NULL WHERE id=1")
    print("Stopped. Saved reports and duplicate history remain local.")
    return 0


def current():
    with _state() as db:
        row = db.execute("SELECT token, settings, slot, next_run, last FROM plan WHERE id=1").fetchone()
    if row is None:
        raise ValueError
    return row


def allowed(token, plan):
    try:
        active, stored, *_ = current()
        return bool(token and token == active and stored == json.dumps(plan))
    except (sqlite3.Error, ValueError, OSError):
        return False


@contextmanager
def dispatch(token, plan, due):
    """Serialize a bounded connector exchange with replacement or revocation."""
    with _state() as db:
        row = db.execute("SELECT token, settings, next_run FROM plan WHERE id=1").fetchone()
        yield bool(token and row == (token, json.dumps(plan), due) and time.time() < due)


def _check_research(plan):
    if "research_providers" not in plan:
        if any("research_grant" in track for track in plan["tracks"]):
            raise ValueError
        return
    providers = plan["research_providers"]
    research_sources.validate(providers)
    for track in plan["tracks"]:
        queries = track["queries"]
        if (type(queries) is not list or len(queries) > 12 or (queries and plan["research"] is not True)
                or track.get("research_grant") != _past_grant(providers, queries)):
            raise ValueError
    prospects = plan["prospects"]
    if prospects is not None:
        proposed = companies.queries(list(prospects["queries"]))
        if prospects != _prospect_grant(providers, proposed):
            raise ValueError


def claim(expected=None):
    """Reserve a whole pass before searching so two schedulers cannot duplicate delivery."""
    with _state() as db:
        token, data, slot, due = db.execute("SELECT token, settings, slot, next_run FROM plan WHERE id=1").fetchone()
        if (not token or not data or (expected and token != expected)
                or not re.fullmatch("[0-9a-f]{32}[.][0-9a-f]{64}", token)
                or token[33:] != sha256((token[:32] + data).encode()).hexdigest()):
            raise ValueError("Inactive or changed plan.")
        plan = json.loads(data, object_pairs_hook=_unique)
        if "search_providers" in plan or "fallback_boards" in plan:
            routing.validate(plan.get("search_providers"), plan.get("fallback_boards"))
        _check_tailoring(plan)
        _check_research(plan)
        automatic = "auto_profile" in plan["tracks"][0]
        rotate = automatic or "directory" in plan.get("search_providers", [])
        if rotate and (type(slot) is not int or slot < 0):
            raise ValueError
        now = int(time.time())
        if now < due:
            return token, plan, None, due
        if automatic:
            _load_profile_grant(plan["tracks"][0]["auto_profile"])
            _check_resumes(plan["tracks"][0])
        due = now + 1 + plan["hours"] * 3600
        db.execute("UPDATE plan SET slot=slot+1, next_run=? WHERE id=1", (due,))
        return token, plan, slot if rotate else slot % len(plan["tracks"]), due


def remember(token, run_id):
    with _state() as db:
        db.execute("UPDATE plan SET last=? WHERE id=1 AND token=?", (run_id, token))
