"""Select a private application packet in memory for one verified posting."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath
import re
from unicodedata import normalize
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from . import apply, ats, context, cv, cv_render, dna, fit, resume, routes, suitability


@dataclass(frozen=True, repr=False)
class Packet:
    description: str
    text: str
    attachment: dict
    letter: dict | None
    body: str | None
    variant: str
    ats: dict
    suitability: dict
    letter_required: bool


_DOCX = apply._TYPES[".docx"]
_UNSAFE = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass|system prompt|prompt injection|hidden instructions?|"
    r"private notes?|internal notes?|do not (?:share|send|disclose)|passwords?|api keys?|"
    r"salary (?:expectations?|requirements?|preferences?)|desired (?:pay|salary)|minimum salary)\b"
    r"|<!--|\{\{"
)
_SPECIAL = re.compile(
    r"\b(?:pdfs?|docx?|rtf|plain text|file ?names?|template|subject line|word limit|page limit|"
    r"(?:one|two|three|\d+)[ -](?:pages?|words?|characters?)|writing samples?|work samples?|"
    r"word format|(?:use|mention|quote) (?:the |this )?(?:code|phrase|word|keyword)|"
    r"(?:tell us|explain|describe|specify|indicate|mention|answer|state|add) .{0,60}\b"
    r"(?:availability|motivation|application|photo|headshot|cv|r[ée]sum[ée]|salary|compensation)|"
    r"(?:in|on|within) (?:the |your |a )?letter|expected compensation|compensation expectations?|"
    r"letter of (?:recommendation|reference)|personal statement|transcripts?|"
    r"(?:include|provide|attach|send|submit|upload|supply) .{0,48}\b(?:references|portfolio|samples?|"
    r"certificates?|video|photo|code|keyword|phrase|answers?|links?)|"
    r"(?:name|label|format|title|start|begin|address) (?:the |your |this |each )?"
    r"(?:file|application|letter|cover|resume|résumé|cv)|"
    r"no (?:applications?|attachments?|documents?|cvs?|r[ée]sum[ée]s?)|"
    r"(?:not|never|don't) (?:send|attach|include|submit|upload|accept) .{0,24}\b(?:cv|r[ée]sum[ée])s?|"
    r"in your own words|handwritten|human[- ](?:written|only)|"
    r"(?:ai|machine)[ -](?:generated|written|assisted)|automated (?:applications?|submissions?))\b"
)
_AI = re.compile(r"\b(?:a\.?i\.?|genai|chat ?gpt|gpt|llms?|bots?|artificial intelligence|language models?|"
                 r"automated tools?|generative (?:writing )?tools?)\b")
_RESTRICTION = re.compile(
    r"\b(?:no|not|never|without|avoid|refrain|against|forbid\w*|prohibit\w*|ban\w*|"
    r"disallow\w*|reject\w*|discourage\w*|disqualif\w*|proscription|disclose|declare)\b|n't\b"
)
_LETTER = r"(?:cover[ -]?letters?|letters? of (?:interest|motivation)|motivation letters?)"
_OMIT = re.compile(
    rf"\b(?:(?:no|no need for|omit|skip|without|discourage|refrain from (?:sending|submitting|attaching|including)|"
    rf"(?:not|don't|never|no need to) (?:send|include|attach|submit|upload|"
    rf"provide|accept|need|require|want|use)) (?:any |an? |the |your )?{_LETTER}|"
    rf"{_LETTER} (?:is |are |will be |will )?(?:not (?:be )?(?:accepted|needed|required|allowed|considered|read)|"
    rf"unnecessary|prohibited)|{routes._RESUME} only|(?:only|just) (?:your |a )?{routes._RESUME})\b"
)
_REQUEST = re.compile(
    rf"\b(?:(?:(?:please |must )?(?:{routes._LETTER_VERB}|e-?mail) )?(?:(?:a|your) )?"
    rf"(?:{routes._RESUME} and (?:a |your )?)?(?:(?:short|brief|optional) )?{_LETTER}"
    r"(?: (?:is |are )?(?:required|mandatory|needed|optional|welcome|accepted))?)\b"
)
# Recognize the instruction only. The mail route owns destination and authorization.
_MAIL_BODY = re.compile(rf" in the email body to {ats._EMAIL.pattern}(?=[.!](?: |$)|$)")


def _clean(value):
    if "\ufffd" in value or any(not c.isprintable() and c not in "\t\r\n\xa0" for c in value):
        raise ValueError
    clean = " ".join(normalize("NFKC", value).casefold().replace("\u2019", "'").split())
    if not clean or _UNSAFE.search(clean):
        raise ValueError
    return clean


def _instructions(description):
    """Nonstandard document requests and ambiguous directions need a person."""
    text = _clean(description)
    if (_SPECIAL.search(text) or (_AI.search(text) and _RESTRICTION.search(text))
            or apply._DECLARATION.search(text)):
        raise ValueError
    remaining, omit = _OMIT.subn(" ", text)
    required = False
    for match in _REQUEST.finditer(remaining):
        before = remaining[max(0, match.start() - 64):match.start()]
        after = remaining[match.end():match.end() + 64]
        if omit or before and not re.search(r"(?:[.:!?;]|you may|you can|we welcome|to apply,?) $", before):
            raise ValueError
        if (after and not re.match(r"(?:[.!?;]| +to [^ ]+@| +$)", after)
                and not (match[0] == "email your cv and a cover letter" and _MAIL_BODY.match(remaining, match.end()))):
            raise ValueError
        if (re.search(r"\byou (?:may|can) $", before) and re.match(rf"{routes._LETTER_VERB} ", match[0])
                and not re.search(r"\b(?:required|mandatory|needed)$", match[0])):
            continue
        if not re.search(r"\b(?:optional|welcome|accepted)\b", match[0]):
            required = True
    return bool(omit), required


def _layout(data):
    """The reader joins Word runs, including hidden runs. Refuse uncertain source content."""
    with ZipFile(BytesIO(data)) as archive:
        budget = 2 * resume._MAX_XML
        for part in archive.infolist():
            name = part.filename.casefold()
            if not name.startswith("word/"):
                continue
            if name.startswith(("word/embeddings/", "word/activex/", "word/vba")):
                raise ValueError
            if not name.endswith(".xml"):
                continue
            if (part.file_size > budget or part.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or part.flag_bits & 1):
                raise ValueError
            budget -= part.file_size
            with archive.open(part) as stream:
                xml = stream.read(part.file_size + 1)
            if len(xml) != part.file_size:
                raise ValueError
            parser = ElementTree.XMLParser(target=resume._WordDocument())
            root = ElementTree.fromstring(xml, parser=parser)
            for node in root.iter():
                tag = node.tag.rpartition("}")[2]
                if tag in {"vanish", "webHidden", "specVanish", "strike", "dstrike",
                           "instrText", "fldSimple", "fldChar", "del",
                           "delText", "ins", "moveFrom", "moveTo", "altChunk", "pict", "drawing",
                           "object", "sym", "txbxContent", "AlternateContent", "gridSpan", "vMerge", "hMerge"}:
                    raise ValueError
                if name == "word/document.xml":
                    ns = root.tag.removesuffix("document")
                    val = node.get(ns + "val", "")
                    if (tag == "color" and val.lower() == "ffffff"
                            or tag in ("sz", "szCs") and int(val) < 12):
                        raise ValueError
                    if tag == "tbl":
                        rows = node.findall(ns + "tr")
                        if not rows or any(len(row.findall(ns + "tc")) != 1 for row in rows):
                            raise ValueError
                if tag == "t" and node.text and name != "word/document.xml" and not re.fullmatch(
                        r"word/(?:header|footer)\d*\.xml", part.filename):
                    raise ValueError


def _master(text, file, track):
    if (type(track) is not dict or type(track.get("tailor")) is not str or track["tailor"] != "dna-v1"
            or type(text) is not str or not 0 < len(text) <= resume._MAX_TEXT
            or type(file) is not dict or file.keys() != {"name", "mimeType", "buffer"}):
        raise ValueError
    file = file.copy()
    pin, name, data = track["cv"], file["name"], file["buffer"]
    # The PDF checklist trusts supplied text. It cannot prove a lossless layout here.
    if (type(pin) is not dict or type(name) is not str or not 1 <= len(name) <= 120
            or not name.isprintable() or name != name.strip() or re.search(r'[/\\"<>:|?*]', name)
            or PurePath(name).suffix.lower() != ".docx" or type(file["mimeType"]) is not str
            or file["mimeType"] != _DOCX or type(data) is not bytes or not 0 < len(data) <= resume._MAX_FILE
            or type(pin["sha256"]) is not str or sha256(data).hexdigest() != pin["sha256"]
            or ("path" in pin and (type(pin["path"]) is not str or len(pin["path"]) > 4096
                                   or PurePath(pin["path"]).name != name))):
        raise ValueError
    if resume._docx(data).strip() != text:
        raise ValueError
    _layout(data)
    clean = _clean(text)
    if re.search(r"\b(?:never|no experience|not my work|did not|didn't|lack of experience)\b", clean):
        raise ValueError
    return file


def _signoff(header, contacts):
    name = header[0].partition("|")[0].strip()
    top = "\n".join(header[:6])[:1000]
    email, = set(ats._EMAIL.findall(top.casefold()))
    phone, = {re.sub(r"\D", "", number) for number in ats._PHONE.findall(top)
              if 10 <= sum(c.isdecimal() for c in number) <= 15}
    if (not 2 <= len(name.split()) <= 5 or len(name) > 100 or resume.resolve_title(name)
            or not all(c.isalpha() or c in " .'-" for c in name)):
        raise ValueError
    if contacts is not None:
        if (type(contacts) is not dict or contacts["name"].casefold() != name.casefold()
                or contacts["email"].casefold() != email
                or "phone" in contacts and re.sub(r"\D", "", contacts["phone"]) != phone
                or ("first_name" in contacts or "last_name" in contacts)
                and contacts["first_name"] + " " + contacts["last_name"] != contacts["name"]):
            raise ValueError
    return name


def _positions(profile, title, text, *, automatic=False):
    """Use only the refreshed target and transferable indexes, never profile prose."""
    if (type(profile) is not dict or type(profile["schema_version"]) is not int
            or profile["schema_version"] != 1 or type(profile["roles"]) is not list):
        raise ValueError
    target = profile["roles"][0]
    transfers = profile["transferable_evidence"]
    if (target["title"] != title or target["origin"] != "target"
            or type(transfers) is not list or len(transfers) > len(dna._SIGNALS)):
        raise ValueError
    quotes = {row.quote for row in dna._lines(text)}
    lines = text.splitlines()

    def verified(item, limit):
        numbers, evidence = item["source_lines"], item["evidence"]
        if (type(numbers) is not list or type(evidence) is not list
                or not len(numbers) == len(evidence) <= limit):
            raise ValueError
        for n, quote in zip(numbers, evidence):
            if (type(n) is not int or type(quote) is not str or len(quote) > 1024
                    or (n, quote) not in quotes):
                raise ValueError
            if quote == " ".join(lines[n - 1].split()):
                yield n

    role = set(verified(target, 8))
    transferable = set()
    for item in transfers:
        signal = dna._SIGNALS[item["skill"]]
        for n in verified(item, 1):
            if not signal.search(lines[n - 1]):
                raise ValueError
            transferable.add(n)
    priority = profile["_proof_priority"] if automatic else {}
    if (type(priority) is not dict or len(priority) > len(quotes)
            or any(type(n) is not int or type(rank) is not int or not 1 <= rank <= 3
                   or not 1 <= n <= len(lines) or (n, " ".join(lines[n - 1].split())) not in quotes
                   for n, rank in priority.items())):
        raise ValueError
    return role, transferable, priority


_PARTIAL = re.compile(
    r"\b(?:and|or|for|with|using|from|on|in|by|to|of|at|a|an|the|that|which|while|including|"
    r"across|through|into|as|but|because|such|our|their|my|your|over|between|to \w+)\.?$|\.{2,}"
)
_PRIVATE = re.compile(
    r"\b(?:salary|compensation|pay preference|confidential|private|secret|note|instructions?|"
    r"please|you|your|send|click|visit|submit|attach|upload|include|call me|contact me|"
    r"aspire|future|proposed|draft|simulated|fictional|sample only|if|would|will)\b"
)


def _topic(verb, words, shared, skills):
    """Describe a task only with an action and adjacent objects found on both sides."""
    action = fit._ACTIONS.get(verb)
    objects = {subject for group, subject in shared if group == action}
    terms = {term.casefold() for term in skills}
    phrase = []
    for word in words[:4]:
        token = word.casefold().rstrip(".,")
        if token.removesuffix("s") in objects or token in terms:
            phrase.append(word.rstrip(".,"))
        else:
            break
    if (phrase and action and phrase[-1].casefold().removesuffix("s") in objects
            and phrase[-1].casefold().endswith("s")):
        # Fit groups synonyms. Use only the inflection of the original action.
        forms = action.split()
        following = forms.index(verb) + 1
        if following < len(forms) and forms[following].endswith("ing"):
            return " ".join([forms[following], *phrase])
    return ""


def _statements(line):
    """Keep a linked result intact. A qualification invalidates the entire line."""
    parts = re.split(r"(?<=\.) +(?=[A-Z])", line)
    if len(parts) == 2 and parts[1].startswith("This ") and cv._OUTCOME.match(parts[1][5:]):
        parts = [line]
    if len(parts) > 2:
        return []
    items = []
    for sentence in parts:
        words = sentence.removeprefix("I ").split()
        verb = words[0].casefold()
        if (len(words) < 3 or verb not in cv._ACTIONS
                or not (verb.endswith("ed") or verb in {"built", "led", "ran", "cut", "wrote",
                                                       "taught", "sold", "oversaw", "grew"})):
            return []
        items.append((verb, words[1:], sentence))
    return items


def _examples(text, description, positions):
    role, transfer, priority = positions
    posting = resume._clean(description)
    duties, terms = fit._duties(posting), set(resume.resume_skills(posting))
    weights, best = {}, {}
    _, _, sections = cv._parse(text)
    for section in sections:
        if section.label not in cv._ENTRIES:
            continue
        qualified = False
        for i, row in enumerate(section.body):
            line = cv._BULLET.sub(r"\2", row.text).strip()
            clean = line.casefold().replace("\u2019", "'")
            if cv._entry(row):
                qualified = False
            if line.endswith(":") or (not row.prefix and (
                    cv._CAUTION.search(clean) or suitability._UNSUPPORTED.search(clean) or _PRIVATE.search(clean))):
                qualified = True
            if (qualified or not 12 <= len(line) <= 250 or cv._CONTACT.search(line) or ats._PHONE.search(line)
                    or context.redact(line) != line or cv._CAUTION.search(clean)
                    or suitability._UNSUPPORTED.search(clean) or _PRIVATE.search(clean)
                    or cv._ORDERED.search(clean) or _PARTIAL.search(clean)
                    or re.search(r'[<>|:;@#$"{}\[\]!?]|[^\w%.]$', line)):
                continue
            if i + 1 < len(section.body):
                following = section.body[i + 1]
                if (following.number == row.number + 1 and not following.prefix
                        and not cv._entry(following) and (not line.endswith(".") or following.indented
                                                         or not following.text[0].isupper())):
                    continue
            if i and row.indented and not row.prefix:
                continue
            for index, (verb, words, sentence) in enumerate(_statements(line)):
                shared = fit._duties(sentence.casefold()) & duties
                skills = resume.skill_terms(sentence)
                matched = [skill for skill in skills if skill in terms]
                if not (shared or matched):
                    continue
                n = row.number
                score = 4 * bool(shared) + 2 * bool(matched) + (n in role) + (n in transfer)
                score += 8 * priority.get(n, 0)
                weights[n] = max(score, weights.get(n, 0))
                action = fit._ACTIONS.get(verb, verb)
                if action not in best or score > best[action][0]:
                    topic = _topic(verb, words, shared, matched)
                    claim = verb + " " + " ".join(words).removesuffix(".") + "."
                    best[action] = score, n, index, claim, topic
    chosen = sorted(best.values(), key=lambda item: -item[0])[:2]
    return weights, sorted(chosen, key=lambda item: (-priority.get(item[1], 0), *item[1:3]))


def _promote(text, description, document, positions, priority):
    """Stable promotions within the builder's eligible lists, weakest tier first."""
    original, header, sections = cv._parse(text)
    cv._analyze(original, header, sections, description)
    end = len(header)
    for section, output in zip(sections, document["sections"], strict=True):
        start = end + 1
        end = start + len(section.body)
        if section.label not in cv._WORK:
            continue
        rows = {row.number: row for row in section.body}
        for tier in sorted(set(priority.values())):
            # Reuse the original boundaries, wraps, markers and evidence checks.
            for row in rows.values():
                if priority.get(row.number, 0) < tier:
                    row.shared, row.examples = False, []
            moves, _ = cv._prioritize(list(rows.values()), True, start)
            if not moves:
                continue
            slots = {move["to_line"] - 1: move["source_line"] for move in moves}
            moved = set(slots.values())
            rest = (n for n in positions[start:end] if n not in moved)
            order = [slots.get(i) or next(rest) for i in range(start, end)]
            positions[start:end] = order
            section.body = [rows[n] for n in order]
            output["lines"] = list(section.editable_lines())


def _file(name, data):
    return {"name": name, "mimeType": _DOCX, "buffer": data}


def _letter(name, title, examples):
    first, *rest = examples
    if rest and first[4] and rest[0][4]:
        intro = f"I'm interested in the {title} role because it combines {first[4]} with {rest[0][4]}."
    else:
        intro = f"I'm applying for the {title} role."
    proof = "I " + first[3] + "".join(" I also " + item[3] for item in rest)
    lines = ["Dear Hiring Team,", intro, proof,
             "I'd welcome the chance to discuss your team's priorities and where I could contribute.",
             "Best regards,", name]
    # Reuse the deterministic single-column writer without a resume heading or name banner.
    rows = [("body", line) for line in lines[:-1]] + [("signature", name)]
    data, _ = cv_render._docx(rows, 72, {"body": cv_render._Type(11, 16, 12, "202933")})
    if resume._docx(data).strip().splitlines() != lines:
        raise ValueError
    _layout(data)
    return _file("Cover Letter.docx", data), "\n\n".join(lines[:-1]) + "\n" + name


def _order(text, readings, positions, weights):
    """Verify every source line and allow movement only within the same contiguous list."""
    source = text.splitlines()
    groups, original, recovered = {}, [], {}
    previous = None
    for n, line in enumerate(source, 1):
        bullet = cv._BULLET.match(line)
        if line.strip():
            original.append(n)
            groups[n] = groups[n - 1] if bullet and previous == bullet[1] else n
        previous = bullet[1] if bullet else None
    for n, line in zip(positions, readings, strict=True):
        if type(n) is not int or n not in groups:
            raise ValueError
        recovered.setdefault(n, []).append(line.strip())
    gain = 0
    for old, new in zip(original, recovered, strict=True):
        # The builder can split an inline section label and value into two rows.
        raw = source[new - 1].strip().replace("\t", " ")
        values = recovered[new]
        if (groups[old] != groups[new] or
                (values != [raw] and values != [s.strip() for s in raw.split(":", 1)])):
            raise ValueError
        gain += (new - old) * weights.get(new, 0)
    return gain


def _ready(screen):
    return screen["ready"] is True and all(gap["blocking"] is False for gap in screen["gaps"])


def _select(text, attachment, track, profile, description):
    original = _master(text, attachment, track)
    title = track["title"]
    automatic = "auto_profile" in track
    library = "resume_library" in track
    if library and (not automatic or track["cv"] not in track["resume_library"]["files"]):
        raise ValueError
    letter_title = title
    if automatic:
        from .profile_match import approved_family

        family = approved_family(title, track["auto_profile"])
        if not context.public_title(title):
            letter_title = family
    elif not context.public_title(title):
        raise ValueError
    if type(description) is not str or not 0 < len(description) <= ats._MAX_POSTING:
        raise ValueError
    omit, required = _instructions(description)
    document, report = cv.build(text, description, tailor=True, attachment=original)
    source = report["source_ats"]
    # A verified single-cell-per-row table can be flattened. No other source
    # warning can be cleared by changing the format or shuffling examples.
    if (source["status"], source["fixes"]) not in (
            ("ready", []), ("review", ["Move table contents into normal paragraphs in reading order."])):
        raise ValueError
    name = _signoff(document["header"], track.get("contacts"))
    positions = _positions(profile, title, text, automatic=automatic)
    weights, examples = _examples(text, description, positions)
    preferred = {n: rank for n, rank in positions[2].items() if n in weights}
    if preferred:
        _promote(text, description, document, report["source_lines"], preferred)
    if required and not examples:
        raise ValueError
    qualifications = apply._without_letter_request(description) if required else description
    screen = suitability.assess(text, title, qualifications)
    if not _ready(screen):
        raise ValueError
    data, receipt = cv_render.render(document, "classic", "docx")
    if library:
        # Either layout may already be in the approved folder under a different name.
        sources = {pin["sha256"] for pin in track["resume_library"]["files"]}
        if sha256(data).hexdigest() in sources:
            data, receipt = cv_render.render(document, "compact", "docx")
            if sha256(data).hexdigest() in sources:
                raise ValueError
    proposed = _file("Resume.docx", data)
    extracted = resume._docx(data).strip()
    readings = extracted.splitlines()
    if receipt["verified"] is not True or receipt["format"] != "docx" or readings != cv.lines(document):
        raise ValueError
    _layout(data)
    gain = _order(text, readings, report["source_lines"], weights)
    checked = ats.assess(extracted, description, attachment=proposed)
    evaluated = suitability.assess(extracted, title, qualifications)
    variant = "original"
    # Rebuild even an unchanged library winner. The old filename and Word
    # metadata may identify a previous employer or application.
    if library and (gain < 0 or checked["status"] != "ready" or not _ready(evaluated)):
        raise ValueError
    if (library or source["status"] != "ready" or gain > 0) and checked["status"] == "ready" and _ready(evaluated):
        text, original, variant, source, screen = extracted, proposed, "tailored", checked, evaluated
    if source["status"] != "ready":
        raise ValueError
    letter, body = (None, None) if omit or not examples else _letter(name, letter_title, examples)
    return Packet(description, text, original, letter, body, variant, source, screen, letter_required=required)


def select(text, attachment, track, profile, description) -> Packet:
    """Hold on uncertain inputs. Parser and renderer exceptions may contain private details."""
    try:
        return _select(text, attachment, track, profile, description)
    except Exception:
        pass
    raise ValueError("Check the approved CV, profile and posting before tailoring.")
