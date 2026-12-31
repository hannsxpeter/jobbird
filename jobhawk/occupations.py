"""Offline vocabulary for whole job headings, separate from employment and pay evidence."""

import re

from .occupation_data import TITLES


# Additional listing phrases for established families. These do not enter
# the substring matcher shared with evidence extraction and fit scoring.
LISTINGS = {
    "Software Engineer": ("CMS Developer", "WordPress Developer", "Drupal Developer"),
    "IT Support Specialist": ("Technical Support Specialist", "Technical Support Engineer",
                              "Technical Support Analyst", "Technical Support Technician",
                              "Desktop Support Specialist", "Desktop Support Engineer",
                              "Service Desk Analyst", "Service Desk Technician", "Help Desk Analyst"),
    "IT Service Management Analyst": ("ITSM Process Owner", "IT Service Management Consultant"),
    "IT Service Manager": ("IT Services Manager",),
    "Solutions Architect": ("Enterprise Architect", "Cloud Architect", "Technical Architect"),
}


# Additional public search families and literal listing synonyms. Keep broader
# interpretations below out of literal matching, credential and wage tables.
FAMILIES = {
    "Construction Manager": ("Construction Site Manager", "Construction Superintendent"),
    "Construction Supervisor": ("Construction Foreman", "Site Supervisor"),
    "Construction Worker": ("Construction Labourer", "Construction Laborer"),
    "Construction Estimator": ("Cost Estimator", "Quantity Surveyor"),
    "Heavy Equipment Operator": ("Excavator Operator", "Heavy Machinery Operator"),
    "Crane Operator": (),
    "Building Inspector": ("Construction Inspector",),
    "Surveyor": ("Land Surveyor",),
    "Architectural Technologist": ("Architectural Technician",),
    "Civil Engineer": (),
    "Structural Engineer": (),
    "Mechanical Engineer": (),
    "Electrical Engineer": (),
    "Chemical Engineer": (),
    "Environmental Engineer": (),
    "Industrial Engineer": (),
    "Manufacturing Engineer": (),
    "Process Engineer": (),
    "Quality Engineer": (),
    "Safety Officer": ("Health and Safety Officer", "Safety Coordinator"),
    "Maintenance Technician": ("Maintenance Mechanic",),
    "Millwright": ("Industrial Mechanic",),
    "Machinist": ("CNC Machinist",),
    "Machine Operator": ("CNC Operator", "Production Operator", "CNC Machine Operator"),
    "Production Supervisor": ("Manufacturing Supervisor", "Production Team Leader"),
    "Production Manager": ("Plant Manager", "Manufacturing Manager"),
    "Production Worker": ("Assembly Line Worker", "Production Assembler"),
    "Quality Control Inspector": ("Quality Inspector", "Quality Assurance Inspector"),
    "Forklift Operator": ("Forklift Driver",),
    "Material Handler": ("Freight Handler",),
    "Warehouse Supervisor": ("Warehouse Manager", "Warehouse Operations Supervisor"),
    "Shipping Clerk": ("Receiving Clerk", "Shipping and Receiving Clerk"),
    "Inventory Clerk": ("Inventory Control Clerk", "Inventory Specialist"),
    "Dispatcher": ("Truck Dispatcher", "Transport Dispatcher"),
    "Logistics Coordinator": ("Logistics Specialist", "Transportation Coordinator", "Freight Coordinator"),
    "Supply Chain Analyst": ("Logistics Analyst", "Inventory Analyst"),
    "Procurement Specialist": ("Purchasing Agent", "Procurement Officer", "Purchasing Coordinator"),
    "Procurement Manager": ("Purchasing Manager",),
    "Bus Driver": ("Transit Operator",),
    "Nurse": ("School Nurse", "Community Nurse", "Clinical Nurse"),
    "Nursing Assistant": ("Nursing Aide", "Nurse Aide", "Health Care Aide", "Healthcare Assistant"),
    "Personal Support Worker": ("Home Support Worker", "Care Assistant", "Home Health Aide"),
    "Medical Assistant": ("Clinical Assistant",),
    "Medical Administrative Assistant": ("Medical Receptionist", "Medical Secretary"),
    "Medical Laboratory Technologist": ("Medical Laboratory Scientist",),
    "Laboratory Technician": ("Lab Technician", "Laboratory Assistant"),
    "Radiologic Technologist": ("Radiographer", "Medical Radiation Technologist"),
    "Physician": ("Medical Doctor", "General Practitioner", "Family Doctor"),
    "Physician Assistant": ("Physician Associate",),
    "Pharmacist": (),
    "Pharmacy Technician": (),
    "Pharmacy Assistant": (),
    "Dental Assistant": (),
    "Dental Hygienist": (),
    "Dentist": (),
    "Paramedic": ("Emergency Medical Technician",),
    "Physical Therapist": ("Physiotherapist",),
    "Occupational Therapist": (),
    "Respiratory Therapist": (),
    "Speech Language Pathologist": ("Speech Therapist",),
    "Dietitian": ("Dietician",),
    "Psychologist": (),
    "Mental Health Counselor": ("Mental Health Counsellor",),
    "Social Worker": (),
    "Caseworker": ("Case Worker", "Social Services Worker", "Community Support Worker"),
    "Case Manager": ("Case Coordinator", "Case Management Specialist"),
    "Immigration Specialist": ("Immigration Officer", "Immigration Consultant", "Immigration Advisor",
                               "Immigration Caseworker", "Visa Officer"),
    "Settlement Worker": ("Settlement Counsellor", "Settlement Coordinator"),
    "Public Service Officer": ("Public Service Representative", "Government Services Officer"),
    "Policy Analyst": ("Policy Advisor", "Policy Officer"),
    "Program Officer": ("Programme Officer", "Program Coordinator"),
    "Program Analyst": ("Programme Analyst",),
    "Volunteer Coordinator": (),
    "Community Outreach Coordinator": ("Outreach Worker",),
    "Police Officer": (),
    "Firefighter": (),
    "Security Guard": ("Security Officer",),
    "Legal Assistant": ("Legal Secretary",),
    "Paralegal": (),
    "Lawyer": ("Attorney", "Solicitor"),
    "Early Childhood Educator": ("Childcare Educator",),
    "Teaching Assistant": ("Teacher Assistant", "Educational Assistant", "Classroom Assistant",
                           "Early Childhood Education Assistant"),
    "Tutor": (),
    "Academic Advisor": ("Academic Adviser", "Student Advisor", "Academic Counselor"),
    "School Counselor": ("Guidance Counselor", "School Counsellor"),
    "School Principal": ("Head Teacher",),
    "Professor": ("University Professor",),
    "Lecturer": ("College Instructor",),
    "Instructional Designer": ("Curriculum Designer",),
    "Research Assistant": ("Research Associate",),
    "Librarian": (),
    "Museum Conservator": (),
    "Technical Writer": ("Documentation Specialist",),
    "Translator": (),
    "Interpreter": (),
    "Journalist": ("News Reporter",),
    "Hotel Manager": ("Hotel General Manager", "Hospitality Manager"),
    "Front Office Manager": ("Front Desk Manager", "Front Office Supervisor"),
    "Front Desk Agent": ("Front Desk Clerk", "Guest Services Agent", "Front Office Agent"),
    "Housekeeper": ("Room Attendant", "Housekeeping Attendant"),
    "Restaurant Manager": (),
    "Food Service Manager": ("Food and Beverage Manager", "Catering Manager", "Food Service Supervisor"),
    "Food Service Worker": ("Food Service Attendant", "Kitchen Assistant"),
    "Restaurant Server": ("Food and Beverage Server", "Waiter", "Waitress"),
    "Cook": ("Prep Cook",),
    "Baker": (),
    "Barista": (),
    "Bartender": (),
    "Event Coordinator": ("Event Planner",),
    "Travel Agent": ("Travel Consultant",),
    "Flight Attendant": (),
    "Receptionist": ("Front Desk Receptionist",),
    "Administrative Officer": ("Administrative Coordinator", "Administrative Clerk"),
    "Data Entry Clerk": ("Data Entry Operator",),
    "Cashier": (),
    "Bank Teller": ("Banking Representative",),
    "Financial Services Representative": ("Financial Services Associate",),
    "Accounting Assistant": ("Accounting Technician",),
    "Financial Advisor": ("Financial Adviser", "Financial Planner", "Wealth Advisor"),
    "Investment Analyst": (),
    "Credit Analyst": (),
    "Risk Analyst": (),
    "Compliance Officer": ("Compliance Analyst",),
    "Auditor": ("Internal Auditor", "Financial Auditor"),
    "Tax Specialist": ("Tax Advisor", "Tax Preparer"),
    "Accounts Payable Specialist": ("Accounts Payable Clerk",),
    "Accounts Receivable Specialist": ("Accounts Receivable Clerk",),
    "Payroll Specialist": ("Payroll Administrator", "Payroll Clerk"),
    "Loan Officer": ("Mortgage Officer", "Lending Advisor"),
    "Loan Processor": ("Mortgage Processor", "Loan Processing Clerk"),
    "Insurance Agent": ("Insurance Broker",),
    "Underwriter": (),
    "Claims Adjuster": ("Claims Examiner", "Claims Processor"),
    "Human Resources Specialist": ("HR Specialist", "HR Coordinator", "Human Resources Coordinator"),
    "Training Specialist": ("Training Coordinator", "Learning and Development Specialist"),
    "Communications Specialist": ("Communications Officer", "Public Relations Specialist"),
    "Consultant": (),
    "Management Consultant": ("Business Consultant", "Management Analyst", "Strategy Consultant"),
    "Business Process Analyst": ("Process Analyst", "Process Improvement Specialist", "Process Consultant"),
    "Change Manager": ("Change Management Consultant", "Change Management Specialist", "Change Analyst"),
    "Operations Coordinator": (),
    "Project Administrator": (),
    "Scrum Master": (),
    "Implementation Specialist": ("Implementation Analyst",),
    "IT Consultant": ("Technology Consultant", "Technical Consultant", "Information Technology Consultant"),
    "IT Specialist": ("Information Technology Specialist",),
    "Technical Services Manager": ("Technical Services Director",),
    "Technical Services Specialist": ("Technical Services Coordinator", "Technical Services Technician"),
    "Service Technician": (),
    "Infrastructure Analyst": ("Infrastructure Specialist",),
    "Team Lead": ("Team Leader", "Team Supervisor"),
    "Support Technician": (),
    "Network Engineer": ("Network Systems Engineer",),
    "Network Technician": ("Network Support Technician", "Network Operations Technician"),
    "Network Architect": (),
    "Systems Engineer": ("System Engineer", "Infrastructure Engineer"),
    "Database Administrator": ("Database Analyst",),
    "Security Engineer": ("Cybersecurity Engineer", "Information Security Engineer"),
    "Incident Manager": ("Major Incident Manager", "Incident Management Specialist"),
    "Release Manager": ("Release Coordinator",),
    "Problem Manager": ("Problem Management Analyst",),
    "Service Delivery Manager": (),
}

# A specialty must pair with one of its own endings. These are local
# search hints only. Never build a query by copying words from the input.
_GROUPS = (
    ("Construction Manager", "construction|building construction|construction site", "manager|director|superintendent"),
    ("Construction Supervisor", "building|site|construction site", "supervisor|foreman|superintendent"),
    ("Safety Officer", "occupational health and safety|health and safety|workplace safety|ehs|hse",
     "officer|advisor|specialist|coordinator|inspector"),
    ("Machine Operator", "cnc|cnc machine|lathe|press|packaging|production machine|production line|assembly machine",
     "operator"),
    ("Quality Control Inspector", "quality control|qc|quality assurance", "inspector|technician|specialist"),
    ("Logistics Coordinator", "logistics|transport|transportation|supply chain|distribution|shipping|freight",
     "coordinator|planner|officer|clerk|administrator|specialist"),
    ("Supply Chain Manager", "logistics|supply chain|distribution|transportation", "director|manager|lead"),
    ("Nurse", "registered practical|enrolled|licensed|emergency department|emergency room|intensive care|"
     "critical care|operating room|public health|"
     "mental health|oncology|pediatric|surgical|charge|triage|icu|er", "nurse"),
    ("Teacher", "primary|primary school|secondary school|elementary school|middle school|high school|"
     "mathematics|biology|chemistry|physics|music|art|history|french|language|substitute|special education", "teacher"),
    ("Academic Advisor", "academic|academic advising|student|student services|student advising|admissions|"
     "international student|education|career", "advisor|counselor|counsellor|coordinator|specialist|officer"),
    ("Food Service Manager", "food and beverage|food services|food service|catering|dining services",
     "supervisor|manager|director|lead"),
    ("Front Desk Agent", "front desk|front office|guest services|guest relations", "agent|clerk|associate|attendant"),
    ("Accounts Payable Specialist", "accounts payable|ap", "administrator|assistant|analyst|coordinator|officer"),
    ("Accounts Receivable Specialist", "accounts receivable|ar", "administrator|assistant|analyst|coordinator|officer"),
    ("Payroll Specialist", "payroll", "coordinator|analyst|officer|assistant|technician"),
    ("Loan Processor", "loan|mortgage|loan processing|mortgage processing", "processor|officer|clerk|specialist|assistant"),
    ("Human Resources Specialist", "hr|human resources", "administrator|assistant|advisor|officer|consultant"),
    ("Caseworker", "social services|community services|family services|social|welfare|housing|eligibility",
     "case worker|caseworker|worker|officer|assistant|support worker"),
    ("Caseworker", "case|case processing|case management|case support|casework",
     "officer|agent|assistant|clerk|specialist|support officer|processor"),
    ("Immigration Specialist", "immigration|immigration services|immigration case|immigration case processing|"
     "immigration advising|immigration support|immigration processing|immigration application|visa|visa processing|"
     "visa application|visa application support|visa and immigration|immigration and citizenship|citizenship",
     "agent|assistant|officer|administrator|advisor|adviser|consultant|counsellor|specialist|caseworker|case worker|"
     "case officer|case manager|coordinator|processor|processing officer|support officer|support specialist|"
     "program officer|clerk"),
    ("Public Service Officer", "public service|public services|government services|citizen services|"
     "citizen service|municipal services|client services|client service|public administration|government program",
     "representative|agent|advisor|assistant|officer|specialist|coordinator"),
    ("Policy Analyst", "public policy|social policy|economic policy|health policy|government policy|policy",
     "analyst|advisor|consultant|officer|researcher"),
    ("Management Consultant", "management|business|business management|business strategy|business transformation|"
     "digital transformation|organizational development|strategy|operations|strategic management|management consulting|"
     "public sector",
     "consultant|advisor|consulting analyst|consulting manager"),
    ("Change Manager", "change|change management|organizational change|organizational change management|"
     "business change|business change management|ocm|change enablement",
     "manager|analyst|specialist|advisor|practitioner|consultant|coordinator|lead|director|process owner"),
    ("Business Process Analyst", "process|business process|process improvement|process management|process mapping|"
     "business process management|business process improvement|business process reengineering|continuous improvement|bpm",
     "analyst|specialist|consultant|advisor|manager|lead|owner|coordinator|designer"),
    ("Project Manager", "project management|project delivery|pmo", "manager|specialist|lead|director|coordinator"),
    ("Infrastructure Analyst", "infrastructure|systems infrastructure|network infrastructure",
     "analyst|specialist|advisor|support analyst"),
    ("Team Lead", "acting|interim|relief", "supervisor"),
    ("Implementation Specialist", "implementation|deployment|rollout|roll out",
     "specialist|technician|coordinator|analyst|engineer|advisor|lead|supervisor|support|support technician"),
    ("IT Manager", "information systems|information technology|it operations|technology|it infrastructure|it",
     "manager|director|head"),
    ("IT Service Manager", "it services|information technology services|it service|it service delivery|"
     "service management|it service management|itsm|"
     "it support|technical support|service desk|help desk|desktop support",
     "manager|lead|team lead|team leader|supervisor|director"),
    ("IT Service Management Analyst", "itsm|itil|it service|service management|it service management|service delivery|"
     "technical services management|technology services management|"
     "service request|service request management|it service delivery|it service request|it service request management",
     "analyst|coordinator|specialist|consultant|advisor|process analyst|process owner|process manager|"
     "process consultant|business analyst|administrator"),
    ("Incident Manager", "incident|major incident|incident management|major incident management",
     "manager|analyst|coordinator|lead|specialist|advisor|process owner"),
    ("Problem Manager", "problem|problem management", "manager|analyst|coordinator|lead|specialist|process owner"),
    ("Release Manager", "release|release management", "manager|analyst|coordinator|lead|specialist|process owner"),
    ("IT Support Specialist", "technical support|tech support|it support|computer support|user support|"
     "desktop support|desktop services|desktop|helpdesk|help desk|service desk|end user support|end user computing|"
     "end user services|information technology support|technology support|"
     "end user computing support|application support|systems support|ict support|it technical support|pc support",
     "analyst|technician|tech|engineer|officer|specialist|consultant|advisor|representative|associate|agent|"
     "assistant|coordinator|administrator|professional|support specialist|support analyst|support technician"),
    ("Network Technician", "network|network support|network operations|network operations center|noc|network services|"
     "computer network support",
     "technician|tech|analyst|specialist|support analyst|support specialist|coordinator"),
    ("Network Administrator", "network|lan|wan|lan and wan|networks|network and systems|system and network|"
     "networks and systems|computer network", "admin|administrator|manager"),
    ("Network Engineer", "network support|network infrastructure|network operations|network security|lan and wan|"
     "network systems|wireless network|noc", "engineer"),
    ("Systems Administrator", "systems|system|linux|windows|windows server|unix|server", "admin|administrator"),
    ("Technical Services Manager", "technical service|technical services|technical services and support|technology services",
     "manager|director|supervisor|lead|team lead|team leader|head"),
    ("Technical Services Specialist", "technical service|technical services|technology services",
     "analyst|advisor|consultant|technician|coordinator|officer|engineer|specialist|assistant"),
    ("IT Consultant", "it|information technology|technology|technical|ict|systems|information systems|"
     "business systems|it management|it strategy|digital|technology consulting|implementation|functional|"
     "technical implementation|erp|software|solutions|solution|infrastructure|it infrastructure|cloud|cybersecurity|"
     "enterprise architecture|it services|web development|cloud solutions|technical management|technology management",
     "consultant|advisor|consulting analyst|consulting manager"),
    ("Solutions Architect", "enterprise|it|information technology|cloud|cloud infrastructure|infrastructure|"
     "application|applications|systems|system|software|technical|technology|data|security|business|enterprise solution|"
     "enterprise solutions|cloud solutions|platform|digital|integration|solution|solutions|information systems",
     "architect"),
    ("Software Engineer", "cms|content management system|content management systems|web application|"
     "web applications|applications|platform|"
     "application software|theme|plugin|software|web|php|javascript|react|dotnet|c#|.net|c++|sql|frontend|backend",
     "developer|programmer|software developer|web developer"),
    ("ServiceNow Analyst", "servicenow", "analyst|business analyst|business systems analyst|systems analyst|"
     "itsm analyst|itsm business analyst|functional analyst|technical analyst|platform analyst"),
    ("Customer Support Specialist", "customer support|customer service|client support|client service|customer care",
     "agent|specialist|representative|associate|advisor|officer|assistant"),
)

# Local shorthand and functional labels. Do not treat an acronym or a
# qualification in isolation as evidence of a professional licence.
_VARIANTS = {
    "IT Support Specialist": "technical support|tech support|it support|desktop support|help desk support|"
                             "service desk support|computer support|end user support|systems support|"
                             "information technology support|technology support|ict support",
    "Infrastructure Analyst": "infrastructure analysis",
    "Network Technician": "network support",
    "Software Engineer": "software programmer|computer programmer|web programmer|cms development|"
                         "web development specialist",
    "IT Consultant": "it consulting|technology consulting|technical consulting|information technology consulting",
    "Management Consultant": "management consulting|business consulting|strategy consulting",
    "Immigration Specialist": "immigration advising|immigration processing|immigration case processing|"
                              "immigration support|immigration case support|immigration casework|visa processing|"
                              "immigration case processing support",
    "Caseworker": "case processing officer|case support worker|case support officer",
    "Academic Advisor": "academic advising|student advising",
    "Change Manager": "change management officer|change management practitioner",
    "Service Delivery Manager": "service delivery lead|service delivery director",
    "IT Manager": "cio|chief information officer|chief technology officer|cto",
    "IT Project Manager": "information technology project manager|technology project manager|it project director|"
                          "it infrastructure project manager",
    "IT Specialist": "ict specialist|information systems specialist",
    "Systems Analyst": "information systems analyst|it systems analyst|systems analysis specialist",
    "Business Analyst": "business analysis consultant|business analysis specialist|business system analyst",
    "Solutions Architect": "enterprise architecture lead|solution architecture lead|solutions architecture lead",
    "Project Manager": "technical project manager|project director",
    "Personal Support Worker": "psw",
    "Licensed Practical Nurse": "lvn",
    "Early Childhood Educator": "ece",
    "Database Administrator": "dba",
    "DevOps Engineer": "sre|cloud infrastructure engineer",
    "Security Analyst": "cyber security analyst|cybersecurity specialist",
    "Financial Analyst": "financial planning and analysis analyst",
    "Financial Advisor": "investment advisor|wealth management advisor",
    "Teacher": "secondary school teacher|primary school teacher",
    "Truck Driver": "long haul truck driver|transport truck driver|tractor trailer driver|delivery truck driver",
    "Welder": "mig welder|tig welder",
    "HVAC Technician": "refrigeration mechanic",
    "Chef": "head chef|executive chef|executive sous chef|pastry chef",
    "Hotel Manager": "hotel general manager",
    "Marketing Manager": "digital marketing coordinator|digital marketing specialist",
}

# Restrict functional modifiers to relevant families. Removing an arbitrary
# leading word could turn a person's surname or a skill into a job.
_TECH = ("IT Support Specialist|IT Manager|IT Consultant|IT Specialist|Network Administrator|Infrastructure Analyst|"
         "Network Technician|Network Engineer|Network Architect|Systems Administrator|Systems Engineer|"
         "Systems Analyst|Business Analyst|IT Service Manager|IT Service Management Analyst|Incident Manager|"
         "Problem Manager|Release Manager|Change Manager|Technical Services Manager|Technical Services Specialist|"
         "Solutions Architect|Service Delivery Manager|Implementation Specialist|Security Analyst|Security Engineer")
_PLATFORMS = ("servicenow|salesforce|sap|oracle|microsoft|dynamics|dynamics 365|microsoft dynamics 365|"
              "sharepoint|workday|peoplesoft|jira|atlassian|azure|aws|google cloud|gcp|erp|crm|saas|"
              "wordpress|word press|drupal|joomla|shopify|magento|sitecore|cms|aem|adobe experience manager")
_QUALIFIERS = (
    ("central|regional|local|clinical|medical|field|corporate", _TECH + "|Service Technician|Maintenance Technician"),
    ("critical|major", "Incident Manager|Problem Manager|Infrastructure Analyst"),
    ("special", "IT Consultant|IT Service Management Analyst|Technical Services Specialist|Policy Analyst|"
     "Change Manager|Management Consultant|Public Service Officer|Financial Advisor"),
    ("independent|external|internal", "Consultant"),
    ("systems|system|desktop|network|software|hardware|technology|application|technical|it|infrastructure",
     "Implementation Specialist|Team Lead"),
    ("industrial|equipment|electrical|mechanical|automotive", "Service Technician|Maintenance Technician"),
    ("it|ict|information technology|information systems|enterprise|technical|technology|digital|global|"
     "infrastructure|it infrastructure|application|business|corporate|managed services|field|itsm", _TECH),
    (_PLATFORMS, _TECH + "|Software Engineer|Web Designer|DevOps Engineer|Data Engineer|Data Analyst|Product Manager"),
    ("cloud|cloud services|enterprise|technical|software|security|data|solution|solutions", "Solutions Architect"),
    ("full stack|fullstack|front end|back end|frontend|backend", "Software Engineer"),
    ("technical|digital|enterprise|business|construction|commercial|residential|industrial|software|"
     "agile|transformation|change management|implementation|infrastructure|capital|engineering",
     "Project Manager|Program Manager|Project Administrator"),
    ("civil|construction|residential|commercial|industrial|maintenance|master|journeyman|journeyperson|apprentice",
     "Electrician|Plumber|Welder|Carpenter|Mechanic|HVAC Technician|Millwright|Construction Manager|"
     "Construction Supervisor|Construction Worker|Construction Estimator|Heavy Equipment Operator"),
    ("pediatric|clinical|hospital|community|icu|er|surgical|emergency|emergency department|critical care|"
     "mental health|public health",
     "Nurse|Registered Nurse|Nurse Practitioner|Licensed Practical Nurse|Occupational Therapist|"
     "Physical Therapist|Social Worker|Pharmacist|Psychologist|Case Manager|Laboratory Technician"),
    ("primary|secondary|elementary|middle school|high school|primary school|secondary school|elementary school|"
     "kindergarten|special education|english|math|science|esl|college|university|adjunct",
     "Teacher|Teaching Assistant|Lecturer|Professor|Tutor|Academic Advisor"),
    ("hotel|hospitality|resort", "Front Desk Agent|Housekeeper|Receptionist|Restaurant Manager|Food Service Manager"),
    ("manufacturing|industrial|automotive|food processing", "Production Supervisor|Production Manager|"
     "Production Worker|Machine Operator|Maintenance Technician|Quality Control Inspector|Process Engineer"),
    ("transport|transportation|warehouse|international|distribution|supply chain|freight|global",
     "Logistics Coordinator|Supply Chain Analyst|Dispatcher|Warehouse Supervisor"),
    ("commercial|corporate|retail|personal|investment|banking|consumer|mortgage|insurance",
     "Loan Processor|Loan Officer|Financial Advisor|Financial Analyst|Credit Analyst|Risk Analyst|Underwriter|Auditor"),
    ("government|public sector|municipal|federal|regional|community|social services|international",
     "Policy Analyst|Program Officer|Program Analyst|Caseworker|Case Manager|Public Service Officer|Immigration Specialist"),
    ("business|organizational|strategic|enterprise|digital|independent|internal|external",
     "Change Manager|Business Process Analyst|Management Consultant"),
    ("technical|digital|enterprise|regional|commercial|b2b|growth|global|inside|outside|field",
     "Recruiter|Sales Manager|Sales Representative|Account Executive|Account Manager|Marketing Manager|"
     "Customer Success Manager|Customer Support Specialist|Product Manager|Operations Manager"),
)
_ALLOWED = {(modifier, role) for group, roles in _QUALIFIERS
            for modifier in group.split("|") for role in roles.split("|")}
_RANKS = frozenset("senior sr sr. junior jr jr. lead staff principal associate experienced interim acting "
                   "deputy assistant executive chief head contract temporary freelance".split())
_LEVEL = re.compile(r"(?:^|,? )(?:(?:level|tier|grade|band|l) ?)?(?:[1-5]|i{1,3}|iv|v)$")
_TIER = re.compile(r"^(?:level|tier|grade|band|l) ?(?:[1-5]|i{1,3}|iv|v) ")
_STATUS = re.compile(r",? (?:contract|interim|temporary|permanent|full time|part time|fixed term)$")
_CONNECTOR = re.compile(r" */ *| *& *| \+ ")
_AREA = re.compile(r"\b(information technology|technology|it|ict|desktop|network|technical|computer|systems) "
                   r"(central|regional|local|field)(?= support\b)")
_SPELLING = {"organisational": "organizational", "paediatric": "pediatric", "centre": "center",
             "programme": "program", "adviser": "advisor", "i.t.": "it", "i.t": "it",
             "mgr": "manager", "mgr.": "manager", "sr.": "senior", "jr.": "junior"}


def _normalize(text):
    text = _CONNECTOR.sub(" and ", text.casefold().replace(" - ", ", ").replace("-", " "))
    text = text.replace("information technology (it)", "it").replace("it service management (itsm)", "itsm")
    text = _AREA.sub(r"\2 \1", text)
    return ", ".join(" ".join(_SPELLING.get(word, word) for word in part.split()) for part in text.split(","))


def index(literals):
    """Build once from public terms. Existing precise aliases always win."""
    names = {f"{field} {head}": role for role, fields, heads in _GROUPS
             for field in fields.split("|") for head in heads.split("|")}
    names.update({name: role for role, variants in _VARIANTS.items() for name in variants.split("|")})
    names.update({_normalize(name): role for role, aliases in LISTINGS.items() for name in aliases})
    names.update({_normalize(name): role for role, aliases in FAMILIES.items() for name in (role, *aliases)})
    names.update({_normalize(name): role for name, role in literals.items()})
    for platform in _PLATFORMS.split("|"):
        names.setdefault(platform + " consultant", "IT Consultant")
        names.setdefault(platform + " developer", "Software Engineer")
    return names


def catalog(names):
    """Reserve existing aliases, qualified titles and compounds before adding literals."""
    return frozenset(title for title in TITLES
                     if not re.search(r"\b(?:Certified|Licensed|Doctor of)\b", title)
                     and not resolve(title, names))


def _modifiers(words, role):
    # At most four modifiers of up to four words apiece. Keep each reachable
    # boundary once, so overlapping phrases cannot multiply the work.
    starts = {0}
    for _ in range(4):
        starts = {end for start in starts for end in range(start + 1, min(start + 4, len(words)) + 1)
                  if (end == start + 1 and words[start] in _RANKS)
                  or (" ".join(words[start:end]), role) in _ALLOWED}
        if len(words) in starts:
            return True
        if not starts:
            return False
    return False


def _single(title, names):
    # Prefer a complete literal, then the longest recognized specialization.
    if role := names.get(title):
        return role
    words = title.split()
    for start in range(len(words)):
        role = names.get(" ".join(words[start:]))
        if not role and words[-1] in ("manager", "director", "head"):
            role = names.get(words[-1] + " of " + " ".join(words[start:-1]))
        if role and (not start or _modifiers(words[:start], role)):
            return role
    return None


def _phrase(title, names):
    if role := _single(title, names):
        return role
    # Invert a department and its head only if the result is itself known.
    for separator in (",", " of ", " for "):
        if separator in title:
            head, _, field = title.partition(separator)
            head, field = head.strip(), field.strip()
            if not head or not field:
                return None
            if role := _single(head + " of " + field, names):
                return role
            # Keep the qualifiers attached when moving a department in
            # front of a job head. The same family checks still apply.
            words = head.split()
            if words[-1] == "head":
                words[-1] = "director"
            for i in range(min(5, len(words))):
                if role := _single(" ".join((*words[:i], field, *words[i:])), names):
                    return role
            return None
    return None


def resolve(value, names):
    """Resolve one complete field. Never scan prose or drop an unknown clause."""
    if type(value) is not str or not 1 <= len(value) <= 120 or not value.isprintable():
        return ()
    title = _normalize(value)
    if not title or len(title.split()) > 18:
        return ()
    if role := names.get(title):
        return (role,)
    if title.endswith(")") and title.count("(") == title.count(")") == 1:
        base, _, qualifier = title[:-1].partition("(")
        base = base.strip()
        # Allow a repeated initialism only when it spells this heading.
        # An unrelated name or credential must not be dropped as a suffix.
        if 2 <= len(qualifier) <= 6 and qualifier == "".join(w[0] for w in base.split()[-len(qualifier):]):
            if role := _single(base, names):
                return (role,)
        title = base + " " + qualifier
        if role := _single(title, names):
            return (role,)
        if not _LEVEL.fullmatch(qualifier) and not _STATUS.search(title):
            title = base + ", " + qualifier
    title = _TIER.sub("", _LEVEL.sub("", _STATUS.sub("", title))).strip()
    if role := _phrase(title, names):
        return (role,)
    # One compound, with at most three words shared across either side.
    # Try the complete phrase first (AI/ML, food and beverage, LAN/WAN).
    left, sep, right = title.partition(" and ")
    if not sep:
        left, sep, right = title.partition(", ")
        if " " not in left or " " not in right:
            return ()
    if not sep or not left or not right:
        return ()
    first, second = _phrase(left, names), _phrase(right, names)
    if sep == " and " and not first and second:
        words = right.split()
        for width in range(min(3, len(words) - 1), 0, -1):
            if first := _phrase(left + " " + " ".join(words[-width:]), names):
                break
    if sep == " and " and first and not second:
        words = left.split()
        for width in range(min(3, len(words) - 1), 0, -1):
            if second := _phrase(" ".join(words[:width]) + " " + right, names):
                break
    return tuple(dict.fromkeys((first, second))) if first and second else ()
