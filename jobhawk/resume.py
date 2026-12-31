"""Read a local resume. Only vocabulary entries can enter the search profile."""

from contextlib import redirect_stdout
from importlib.util import find_spec
from io import BytesIO
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from . import occupations
from .config import Config


_MAX_FILE = 5 * 1024 * 1024
_MAX_XML = 2 * 1024 * 1024
_MAX_TEXT = 256 * 1024
_MAX_PAGES = 25
_TOO_LARGE = "Resume is too large. Export a shorter text resume."
_WORD_DOCUMENTS = (
    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document",
    "{http://purl.oclc.org/ooxml/wordprocessingml/main}document",
)


class _WordDocument(ElementTree.TreeBuilder):
    """Word documents need no DTD. Reject it before expanding any entities."""

    nodes = 0

    def doctype(self, name, pubid, system):
        raise ValueError

    def start(self, tag, attrs):
        self.nodes += 1
        if self.nodes > 50_000 or len(tag) > 256:
            raise ValueError
        return super().start(tag, attrs)


def _docx(data):
    try:
        with ZipFile(BytesIO(data)) as archive:
            names = archive.namelist()
            if len(names) > 512 or names.count("word/document.xml") != 1:
                raise ValueError
            info = archive.getinfo("word/document.xml")
            if (info.file_size > _MAX_XML or info.flag_bits & 1
                    or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                raise ValueError
            with archive.open(info) as member:
                xml = member.read(_MAX_XML + 1)
        if len(xml) != info.file_size:
            raise ValueError
        root = ElementTree.fromstring(xml, parser=ElementTree.XMLParser(target=_WordDocument()))
        if root.tag not in _WORD_DOCUMENTS:
            raise ValueError
    except Exception:
        # ZIP and XML diagnostics can contain private filenames or document text.
        raise ValueError("Cannot read DOCX. Export a small unencrypted DOCX or UTF-8 text.") from None

    # Style changes split words across runs. Only paragraph boundaries, tabs
    # and explicit line breaks add whitespace.
    namespace = root.tag.rpartition("}")[0]
    parts = []
    for node in root.iter():
        ns, _, tag = node.tag.rpartition("}")
        if ns != namespace:
            continue
        if tag == "t" and node.text:
            parts.append(node.text)
        elif tag in ("p", "br", "cr"):
            parts.append("\n")
        elif tag == "tab":
            parts.append("\t")
    return "".join(parts)


def _pdf_worker():
    """Parse in a short-lived interpreter so diagnostics never reach the caller."""
    with redirect_stdout(None):
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(sys.stdin.buffer.read(_MAX_FILE + 1)))
        if reader.is_encrypted:
            sys.exit(3)
        if len(reader.pages) > _MAX_PAGES:
            sys.exit(4)
        pages = []
        remaining = _MAX_TEXT
        for page in reader.pages:
            text = page.extract_text()
            remaining -= len(text)
            if remaining < 0:
                sys.exit(4)
            pages.append(text)
    sys.stdout.buffer.write("\n".join(pages).encode("utf-8"))


def _pdf(data):
    if find_spec("pypdf") is None:
        raise ValueError("For PDFs install '.[pdf]' in the JobHawk checkout or export UTF-8 text.")
    try:
        result = subprocess.run(
            [sys.executable, "-c", "from jobhawk.resume import _pdf_worker; _pdf_worker()"],
            cwd=Path(__file__).resolve().parent.parent, input=data, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Cannot process PDF. Export a shorter UTF-8 text resume.") from None
    if result.returncode == 3:
        raise ValueError("PDF is encrypted. Export an unlocked copy or UTF-8 text.")
    if result.returncode == 4:
        raise ValueError(_TOO_LARGE)
    if result.returncode:
        raise ValueError("Cannot read PDF. Export an unencrypted text PDF or UTF-8 text.")
    return result.stdout.decode("utf-8")


def read_resume(path: Path) -> str:
    """Read one regular file locally. Never expose the path or parser errors."""
    return read_document(path)[1]


def read_document(path: Path) -> tuple[bytes, str]:
    """Keep the exact reviewed bytes for an explicitly approved attachment."""
    suffix = path.suffix.lower()
    if suffix not in (".txt", ".md", ".docx", ".pdf"):
        raise ValueError("Use a UTF-8 .txt or .md file, a .docx file or a text PDF.")
    try:
        # Avoid blocking on a named pipe and check the same handle we read.
        def opener(name, flags):
            return os.open(name, flags | getattr(os, "O_NONBLOCK", 0))

        with open(path, "rb", opener=opener) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError
            data = stream.read(_MAX_FILE + 1)
    except (OSError, ValueError):
        raise ValueError("Cannot read resume. Choose a readable local file.") from None
    if len(data) > _MAX_FILE:
        raise ValueError(_TOO_LARGE)
    if suffix == ".docx":
        text = _docx(data)
    elif suffix == ".pdf":
        text = _pdf(data)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            raise ValueError("Save the resume as UTF-8 text.") from None
    if len(text) > _MAX_TEXT:
        raise ValueError(_TOO_LARGE)
    if re.search(r"[\x00-\x08\x0e-\x1f\x7f]", text) or not any(c.isalnum() for c in text):
        raise ValueError("No readable text. Export selectable text or use OCR for a scan.")
    return data, text.strip()


# Canonical title -> (alternate listing titles, skills for a missing headline).
# An alias is also a literal search term. Avoid broad fragments like "manager".
_ROLES = {
    "Software Engineer": (
        ("Software Developer", "Software Development Engineer", "Application Developer",
         "Web Developer", "Full Stack Developer", "Full-Stack Developer", "Fullstack Developer",
         "Full Stack Engineer", "Full-Stack Engineer", "Fullstack Engineer",
         "Backend Engineer", "Back End Engineer", "Back-End Engineer",
         "Backend Developer", "Back End Developer", "Back-End Developer",
         "Frontend Engineer", "Front End Engineer", "Front-End Engineer",
         "Frontend Developer", "Front End Developer", "Front-End Developer",
         "Python Developer", "Python Engineer", "Java Developer", "Java Engineer",
         "Mobile Developer", "iOS Developer", "Android Developer"),
        ("Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Golang", "Ruby", "React",
         "Node.js", "Django", "Git", "REST APIs", "Swift", "Kotlin", ".NET")),
    "DevOps Engineer": (("Site Reliability Engineer", "Cloud Engineer", "Platform Engineer"),
                        ("Kubernetes", "Terraform", "CI/CD", "Docker", "Ansible", "AWS")),
    "QA Engineer": (("Quality Assurance Engineer", "Software Tester", "QA Analyst", "Test Engineer"),
                    ("Selenium", "test automation", "Cypress", "regression testing")),
    "Security Analyst": (("Cybersecurity Analyst", "Information Security Analyst", "SOC Analyst"),
                         ("SIEM", "threat detection", "incident response")),
    "IT Support Specialist": (("Help Desk Technician", "Desktop Support Technician", "IT Technician",
                               "IT Support Analyst", "Desktop Support Analyst"),
                              ("Active Directory", "help desk", "troubleshooting")),
    # Require a title for these specialties. A tool name alone says little about the role.
    "Technology Lead": (("Technical Lead", "Tech Lead", "Software Engineering Lead"), ()),
    "IT Manager": (("Information Technology Manager",), ()),
    "IT Project Manager": (("IT Project Lead",), ()),
    "IT Service Manager": (("ITSM Manager", "IT Service Management Lead", "ITSM Lead",
                            "IT Service Delivery Manager"), ()),
    "IT Service Management Analyst": (("ITSM Analyst", "ITSM Process Analyst", "IT Service Analyst",
                                       "IT Service Management Specialist", "ITSM Specialist",
                                       "IT Service Request Management"), ()),
    "ServiceNow Analyst": (("ServiceNow Business Analyst", "ServiceNow Business Systems Analyst",
                            "ServiceNow Systems Analyst", "ServiceNow Functional Analyst",
                            "ServiceNow ITSM Analyst"), ()),
    "Solutions Architect": (("Solution Architect", "Integration Architect"), ()),
    "Network Administrator": (("Systems and Network Administrator",), ()),
    "Systems Administrator": (("System Administrator",), ("Linux", "VMware", "PowerShell")),
    "Data Analyst": (("Business Intelligence Analyst", "BI Analyst", "Reporting Analyst"),
                     ("SQL", "Excel", "Tableau", "Power BI", "Looker", "data analysis", "data visualization")),
    "Data Engineer": (("ETL Developer", "Analytics Engineer"),
                      ("ETL", "Airflow", "Spark", "dbt", "Snowflake", "data pipelines")),
    "Data Scientist": (("Applied Scientist",),
                       ("pandas", "statistics", "machine learning", "predictive modeling")),
    "Machine Learning Engineer": (("ML Engineer", "AI Engineer", "Artificial Intelligence Engineer",
                                   "Applied AI Engineer", "Generative AI Engineer", "AI Software Engineer",
                                   "AI/ML Engineer", "AI Engineering Lead"),
                                  ("PyTorch", "TensorFlow", "MLOps", "deep learning")),
    "Systems Analyst": (("Computer Systems Analyst", "System Analyst"),
                        ("systems analysis", "requirements analysis", "systems integration")),
    "Business Analyst": (("Business Systems Analyst", "IT Business Analyst"),
                         ("requirements gathering", "process mapping", "business analysis")),
    "Product Manager": (("Product Owner", "Product Lead", "Head of Product", "Director of Product"),
                        ("product strategy", "product roadmap", "roadmaps", "user stories",
                         "product management", "product discovery", "backlog prioritization")),
    "Product Designer": (("Digital Product Designer",),
                         ("Figma", "product design", "design systems", "interaction design")),
    "Web Designer": ((), ()),
    "UX Designer": (("User Experience Designer", "UX/UI Designer", "UI/UX Designer", "UI Designer"),
                    ("Figma", "wireframing", "wireframes", "prototyping", "user research", "usability testing")),
    "UX Researcher": (("User Researcher", "User Experience Researcher"),
                      ("user interviews", "qualitative research", "usability testing")),
    "Graphic Designer": (("Visual Designer", "Brand Designer"),
                         ("Photoshop", "Illustrator", "InDesign", "typography")),
    "Customer Success Manager": (("Customer Success Specialist", "Client Success Manager",
                                  "Customer Success Lead", "Customer Success Associate"),
                                 ("customer success", "onboarding", "renewals", "customer retention", "churn")),
    "Customer Support Specialist": (("Customer Service Representative", "Customer Support Representative",
                                     "Customer Service Agent", "Customer Service Specialist"),
                                    ("Zendesk", "customer service", "ticketing", "live chat")),
    "Account Executive": (("Sales Executive",), ("B2B sales", "closing deals", "enterprise sales")),
    "Account Manager": (("Client Relationship Manager",), ("account management", "upselling", "cross-selling")),
    "Sales Representative": (("Sales Development Representative", "Business Development Representative",
                              "Sales Associate", "Inside Sales Representative"),
                             ("Salesforce", "CRM", "lead generation", "prospecting", "cold calling")),
    "Sales Manager": (("Director of Sales", "Sales Director", "Head of Sales"),
                      ("sales management", "sales forecasting")),
    "Business Development Manager": (("Director of Business Development",),
                                     ("business development", "strategic partnerships")),
    "Growth Manager": (("Head of Growth", "Growth Lead", "Director of Growth"),
                       ("growth strategy", "experimentation", "conversion optimization")),
    "Growth Marketing Manager": (("Growth Marketer", "Performance Marketing Manager", "Growth Marketing Lead"),
                                 ("growth marketing", "paid acquisition", "A/B testing")),
    "Product Marketing Manager": (("Product Marketer",), ("go-to-market", "positioning", "product launches")),
    "Marketing Manager": (("Digital Marketing Manager", "Marketing Specialist", "Marketing Coordinator",
                           "Head of Marketing", "Director of Marketing", "Marketing Director", "Marketing Lead"),
                          ("SEO", "SEM", "Google Ads", "Google Analytics", "email marketing", "HubSpot")),
    "Content Manager": (("Content Marketing Manager", "Content Strategist"),
                        ("content strategy", "content marketing", "editorial calendar")),
    "Copywriter": (("Content Writer",), ("copywriting", "copy editing")),
    "Project Manager": (("Project Coordinator", "Project Lead"),
                        ("PMP", "project management", "Scrum", "Jira", "Agile", "risk management")),
    "Program Manager": (("Programme Manager", "Program Director"), ("program management", "program planning")),
    "Operations Manager": (("Operations Director", "Director of Operations", "Head of Operations"),
                           ("operations management", "process improvement", "Lean Six Sigma", "SOPs")),
    "Operations Analyst": (("Business Operations Analyst",), ("operational reporting", "process analysis")),
    "Supply Chain Manager": (("Logistics Manager",), ("supply chain", "procurement", "inventory management")),
    "Financial Analyst": (("Finance Analyst", "FP&A Analyst"),
                          ("financial modeling", "financial analysis", "budgeting", "forecasting", "FP&A")),
    "Finance Manager": (("Financial Controller", "Director of Finance"), ("financial planning", "treasury")),
    "Accountant": (("Staff Accountant", "Public Accountant"),
                   ("CPA", "GAAP", "financial reporting", "general ledger", "tax preparation")),
    "Bookkeeper": (("Accounting Clerk",), ("QuickBooks", "bookkeeping", "accounts payable", "accounts receivable")),
    "Engineering Manager": (("Software Engineering Manager", "Software Development Manager",
                             "Director of Engineering", "Head of Engineering"),
                            ("engineering management", "technical leadership")),
    "General Manager": (("Managing Director",), ("P&L", "business strategy", "team management")),
    "Office Manager": (("Office Administrator",), ("office management", "facilities management")),
    "Store Manager": (("Retail Manager",), ("merchandising", "retail operations")),
    "Administrative Assistant": (("Executive Assistant",), ("calendar management", "travel arrangements")),
    "Human Resources Manager": (("HR Manager", "HR Business Partner", "Human Resources Generalist"),
                                ("employee relations", "HRIS", "benefits administration")),
    "Recruiter": (("Talent Acquisition Specialist", "Talent Acquisition Partner", "Recruitment Consultant"),
                  ("recruiting", "talent acquisition", "candidate sourcing", "interviewing", "ATS")),
    "Registered Nurse": (("Staff Nurse", "RN"), ("patient care", "medication administration", "BLS", "triage")),
    "Nurse Practitioner": (("Advanced Practice Nurse",), ("primary care", "patient assessment")),
    "Licensed Practical Nurse": (("Licensed Vocational Nurse", "LPN"), ("wound care", "vital signs")),
    "Teacher": (("School Teacher", "Classroom Teacher", "Elementary Teacher", "Preschool Teacher"),
                ("lesson planning", "curriculum development", "classroom management", "student assessment")),
    "Electrician": (("Electrical Technician",), ("electrical wiring", "electrical systems", "circuit breakers")),
    "Plumber": (("Plumbing Technician",), ("plumbing", "pipefitting", "drain cleaning")),
    "Welder": (("Welder Fabricator",), ("MIG", "TIG", "welding")),
    "Carpenter": (("Finish Carpenter",), ("carpentry", "framing", "cabinetry")),
    "HVAC Technician": (("HVAC Mechanic",), ("HVAC", "refrigeration", "air conditioning")),
    "Mechanic": (("Automotive Technician", "Automotive Mechanic"), ("engine repair", "vehicle diagnostics")),
    "Truck Driver": (("Delivery Driver",), ("CDL", "commercial driving")),
    "Warehouse Associate": (("Warehouse Worker",), ("forklift", "order picking", "packing")),
    "Chef": (("Sous Chef", "Line Cook"), ("menu planning", "food preparation", "food safety")),
}

# Only the original literals participate in prose, skills and fit scoring.
# Build the extra whole-heading index once, before exposing any new roles.
_TITLE = {name.casefold(): role for role, (names, _) in _ROLES.items() for name in (role, *names)}
_OCCUPATIONS = occupations.index(_TITLE)
CATALOG_TITLES = occupations.catalog(_OCCUPATIONS)
_OCCUPATIONS.update({title.casefold(): title for title in CATALOG_TITLES})
_ALIASES = {role: names + occupations.LISTINGS.get(role, ()) for role, (names, _) in _ROLES.items()}
_ALIASES.update(occupations.FAMILIES)
_ALIASES.update(dict.fromkeys(CATALOG_TITLES, ()))
ROLE_TITLES = frozenset(_ALIASES)
MAX_SEARCH_TITLES = 3


def aliases(titles: tuple[str, ...]) -> tuple[str, ...]:
    """Expand canonical roles in rank order for search.match, once per phrase."""
    return tuple(dict.fromkeys(phrase for role in titles if role in _ALIASES
                               for phrase in (role, *_ALIASES[role])))


def _pattern(phrases):
    # Longest wins at the same position. Never count a nested, broader role.
    choices = sorted(phrases, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, choices)) + r")(?!\w)")


# Discovery and DNA use the same section boundaries.
_SECTIONS = {
    "work": ("experience", "work", "work experience", "professional experience", "employment",
             "career history", "employment history", "work history", "professional background",
             "relevant experience", "positions", "experience professionnelle"),
    "projects": ("projects", "project", "key projects", "selected projects", "personal projects",
                 "project experience", "professional projects", "portfolio"),
    "education": ("education", "degrees", "academic background", "education and training",
                  "academic qualifications", "education history", "academic history"),
    "certificates": ("certification", "certifications", "certificates", "certificate",
                     "licenses & certifications", "licences & certifications", "credentials",
                     "licenses and certifications", "professional certifications", "licenses"),
    "skills": ("skills", "top skills", "key skills", "technical skills", "competencies",
               "core skills", "core competencies", "skills & expertise", "tools", "technologies"),
    "volunteer": ("volunteer", "volunteering", "volunteer work", "volunteer experience",
                  "community service", "community involvement", "voluntary work"),
    "summary": ("about", "profile", "summary", "professional summary", "objective", "headline"),
    "contact": ("contact", "contact information"),
    "skip": ("personal information", "references", "personal details", "languages",
             "interests", "publications", "honors & awards"),
}
_HEADERS = {label: key for key, labels in _SECTIONS.items() for label in labels}


_SKILL = {skill.casefold(): skill for _, skills in _ROLES.values() for skill in skills}
_TITLES = _pattern(_TITLE)
_SKILLS = _pattern(_SKILL)
_MODIFIERS = re.compile(
    r"\b(?:(?:senior|sr\.?|junior|jr\.?|lead|staff|principal|associate|experienced|certified|licensed|"
    r"technical|digital|growth|b2b|enterprise|regional|construction|industrial|commercial|residential|"
    r"master|journeyman|journeyperson|apprentice|icu|er|pediatric|clinical|elementary|secondary|"
    r"high school|middle school|special education|english|math|science|esl|kindergarten) ){1,4}$"
)
_TARGET = re.compile(r"\b(?:target|desired|seeking|looking for)(?: (?:job )?(?:title|role|position))?(?: an?)?[: ]*$")
_HEADING = re.compile(r"(?:^|[|,:;/#*()\[\]>\-\u2013\u2014\u2022]|\b(?:as|i am|i'm)(?: an?)?) *$")
_INTRO = r"(?:target|desired|seeking|looking for)"
# Split off an explicit target before treating a dash as a department
# qualifier or removing the employer following "at".
_FIELDS = re.compile(r"[|;\u00b7\u2022\u2013\u2014]|(?: - |,? )(?=" + _INTRO + r"[: ])")
_WANTED = re.compile(r"^" + _INTRO + r"(?: (?:job )?(?:titles?|roles?|positions?))?"
                     r"(?: an?)?[: ]+")
_LABEL = re.compile(r"^(?:job title|title|role|position|headline|(?:work |professional )?experience|summary) *: *")

# Match an inline opener or a reference definition with its destination.
_MARKDOWN = re.compile(
    r"(?<=\])\(|^[ \t]*\[(?:\\[^\r\n]|[^\[\]\\\r\n])+\]:[ \t]*(?:\r?\n[ \t]*)?"
    r"(?:<(?:\\[^\r\n]|[^>\\\r\n])*>|\S+)", re.MULTILINE
)
_LINK = re.compile(r"(?<!\w)(?:https?://|www\.|mailto:)[^\s<>|]+")
_EMAIL = re.compile(r"(?:^|(?<=[\s<>|]))[^\s<>|]*@[^\s<>|]+")


def _strip_markdown_destinations(text):
    # Advance past every scanned character, even for an unterminated link.
    parts = []
    pos = 0
    while match := _MARKDOWN.search(text, pos):
        parts.append(text[pos:match.start()])
        pos = match.end()
        if match[0] == "(":
            depth = 1
            escaped = False
            while depth and pos < len(text) and text[pos] not in "\r\n":
                char = text[pos]
                pos += 1
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
            if depth:
                parts.append(text[match.start():pos])
                continue
        parts.append(" ")
    parts.append(text[pos:])
    return "".join(parts)


def _clean(text, *, contact=" "):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Supply readable resume text with a target job title.")
    if len(text) > _MAX_TEXT:
        raise ValueError(_TOO_LARGE)
    # Strip destinations before emails so a mailto link keeps its visible label.
    text = _strip_markdown_destinations(text.casefold())
    text = _LINK.sub(contact, text)
    text = _EMAIL.sub(contact, text)
    text = re.sub(r"[^\S\n]+", " ", text.replace("\r", "\n"))
    return text


def skill_terms(text: str) -> tuple[str, ...]:
    """Recognize only known terms, preserving the order of first mention."""
    return tuple(dict.fromkeys(_SKILL[m[0]] for m in _SKILLS.finditer(text.casefold())))


def resume_skills(text: str) -> tuple[str, ...]:
    return skill_terms(_clean(text))


def resolve_title(value: str) -> tuple[str, ...]:
    """Return search families for a complete title, never a statement of employment."""
    return occupations.resolve(value, _OCCUPATIONS)


def _headings(line, pattern=_TITLES, literals=_TITLE):
    """Yield priorities and families in reading order from a cleaned, folded line."""
    for field in _FIELDS.split(line):
        field = field.strip(" #*[]")
        if not field:
            continue
        wanted = _WANTED.match(field)
        heading = (re.sub(r" (?:roles?|positions?)$", "", field[wanted.end():]) if wanted
                   else _LABEL.sub("", field.removeprefix("- ")))
        if "@" not in heading:
            heading = heading.partition(" at ")[0]
        roles = resolve_title(heading)
        if not roles and " - " in heading:
            roles = tuple(role for part in heading.split(" - ") for role in resolve_title(part))
        if roles:
            for role in roles:
                yield (0 if wanted else 1), role
            continue
        # Preserve the narrower literal matcher in prose and long exports.
        for match in pattern.finditer(field):
            prefix = _MODIFIERS.sub("", field[max(0, match.start() - 80):match.start()])
            if _TARGET.search(prefix):
                yield 0, literals[match[0]]
            elif _HEADING.search(prefix):
                yield 1, literals[match[0]]


def _sidebar_ends(text):
    """Use DNA's three-item Contact sidebar boundary, including skipped lines."""
    if "top skills" not in text or "contact" not in text:
        return set()
    from . import dna

    # Discovery also accepts longer exports than the DNA record reader.
    if len(text) > _MAX_TEXT or sum(bool(line.strip()) for line in text.splitlines()) > 4096:
        return set()
    ends = set()
    previous = ""
    for line in dna._lines(text):
        if previous == "skills" and not line.section:
            ends.add(line.number)
        previous = line.section
    return ends


def infer(text: str, *, require_title=True) -> Config:
    """Prefer explicit targets, then titles in reading order, then distinct skills."""
    # A removed contact must not turn a fragment into a whole job heading.
    text = _clean(text, contact="@")
    keywords = dict.fromkeys(skill_terms(text))
    ranked = {}
    in_skills = False
    sidebar_ends = _sidebar_ends(text)
    for number, line in enumerate(text.splitlines(), 1):
        if number in sidebar_ends:
            in_skills = False
        label, _, rest = line.partition(":")
        section = _HEADERS.get(label.strip(" #*"))
        if section and (section != "skills" or not rest.strip(" *")):
            in_skills = section == "skills"
        for position, (priority, role) in enumerate(_headings(line)):
            if priority and (in_skills or section == "skills"):
                continue
            rank = priority, number, position
            ranked[role] = min(rank, ranked.get(role, rank))
    titles = sorted(ranked, key=ranked.get)[:MAX_SEARCH_TITLES]
    if not titles:
        scores = {role: len(keywords.keys() & set(skills)) for role, (_, skills) in _ROLES.items()}
        best = max(scores, key=scores.get)
        if scores[best] >= 2:
            titles = [best]
        elif require_title:
            raise ValueError("Add a target job title near the top of the resume and try again.")
    return Config(tuple(titles), boards=(), keywords=tuple(keywords)[:64])
