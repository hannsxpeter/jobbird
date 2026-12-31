"""Fictional headings and offline proposals. No provider or applicant data."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jobhawk import (apply, ats, companies, context, dna, occupation_data, occupations, pay, plans,
                     profiles, research_sources, resume, search, webindex)


def proposal(title):
    profile = dict(roles=[dict(title=title)], work=[dict(title=title, company="Finchglass Labs")],
                   education=[], certificates=[], volunteer=[])
    return context.queries(dict(research_plan=context.plan(profile)))


def role_query(title):
    return f'"{title}" typical responsibilities and qualifications'


EMPLOYER = '"Finchglass Labs" official business products and services'


class OccupationTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.socket", "socket.getaddrinfo"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))

    def test_compound_responsibility_stays_with_dated_job(self):
        heading = "Software Engineer | Finchglass Labs | 2021 - 2023"
        for bullet in ("- Network / Systems Support", "\u2022 Service and Maintenance Technician",
                       "* Desktop Support / Network Technician",
                       "- Network / Systems Support - resolved incidents",
                       "- ticket triage | Network / Systems Support",
                       "- Desktop Support / Network Technician at branch offices",
                       "- on call - Business Analyst / IT Project Manager"):
            with self.subTest(bullet=bullet):
                text = f"Experience\n{heading}\n{bullet}"
                profile = dna.build(text)
                self.assertEqual(profile["work"], [dict(title="Software Engineer", company="Finchglass Labs",
                                                        dates="2021 - 2023", source_lines=[2, 3],
                                                        evidence=[heading, bullet])])
                self.assertEqual(pay.profile_title(text, profile), "software engineer")
                later = dna.build(text + "\nTeacher | Stonebird School | 2024 - 2025")
                self.assertEqual([(job["title"], job["source_lines"]) for job in later["work"]],
                                 [("Software Engineer", [2, 3]), ("Teacher", [4])])

    def test_responsibilities_stay_with_headerless_or_undated_work(self):
        for prefix, dates in (("", "2021 - 2023"), ("Experience\n", ""), ("", "")):
            heading = "Software Engineer | Finchglass Labs" + (f" | {dates}" if dates else "")
            for bullet in ("- Network / Systems Support", "- Network / Systems Support | resolved incidents",
                           "- Troubleshooting | Network / Systems Support", "- Network / Systems Support | Troubleshooting",
                           "- Troubleshooting at Network / Systems Support", "- Troubleshooting @ Network / Systems Support",
                           "- ticket triage | Network / Systems Support", "- Ticket Triage | Network / Systems Support",
                           "- Network / Systems Support at branch offices"):
                with self.subTest(prefix=prefix, dates=dates, bullet=bullet):
                    text = prefix + heading + "\n" + bullet
                    profile = dna.build(text)
                    self.assertEqual(profile["work"], [dict(title="Software Engineer", company="Finchglass Labs",
                                                            dates=dates, source_lines=[2, 3] if prefix else [1, 2],
                                                            evidence=[heading, bullet])])
                    self.assertEqual(pay.profile_title(text, profile), "software engineer")

    def test_title_bullet_completes_dated_employer(self):
        for title in ("Software Engineer", "Network / Systems Support"):
            with self.subTest(title=title):
                lines = ["Finchglass Labs | 2021 - 2023", "- " + title, "- Built a reporting pipeline."]
                profile = dna.build("Experience\n" + "\n".join(lines))
                self.assertEqual(profile["work"], [dict(title=title, company="Finchglass Labs",
                                                        dates="2021 - 2023", source_lines=[2, 3, 4],
                                                        evidence=lines)])
                self.assertEqual(dna.queries(profile), proposal(title))

    def test_title_bullet_starts_volunteer_section_after_work(self):
        heading = "Software Engineer | Finchglass Labs | 2021 - 2023"
        profile = dna.build(f"Experience\n{heading}\nVolunteer Experience\n- Teacher")
        self.assertEqual(profile["work"], [dict(title="Software Engineer", company="Finchglass Labs",
                                                dates="2021 - 2023", source_lines=[2], evidence=[heading])])
        self.assertEqual(profile["volunteer"], [dict(title="Teacher", company="", dates="",
                                                     source_lines=[4], evidence=["- Teacher"])])

    def test_compound_jobs_keep_complete_title_company_and_dates(self):
        for title in ("Network / Systems Support", "Business Analyst / IT Project Manager",
                      "Manager - Technical Services"):
            for entry in (f"{title} | Finchglass Labs | 2022 - 2024",
                          f"Finchglass Labs | {title} | 2022 - 2024",
                          f"- {title} at Finchglass Labs | 2022 - 2024",
                          f"- {title}\nFinchglass Labs\n2022 - 2024"):
                with self.subTest(entry=entry):
                    text = "Experience\nTeacher | Stonebird School | 2019 - 2021\n" + entry
                    first, second = dna.build(text)["work"]
                    self.assertEqual(first["title"], "Teacher")
                    self.assertEqual(second, dict(title=title, company="Finchglass Labs", dates="2022 - 2024",
                                                  source_lines=list(range(3, len(text.splitlines()) + 1)),
                                                  evidence=entry.splitlines()))

    def test_compound_jobs_keep_local_employers_out_of_research(self):
        previous = "Software Engineer | Finchglass Labs | 2021 - 2023"
        support = "Network / Systems Support"
        analyst = "Business Analyst / IT Project Manager"
        for title, company, heading, dates in (
            (support, "Stonebird School", f"{support} at Stonebird School", "2024 - 2025"),
            (analyst, "Finchglass", f"{analyst} at Finchglass", "2024 - 2025"),
            (analyst, "Finchglass", f"Finchglass | {analyst}", "2024 - 2025"),
            (support, "Finchglass", f"{support} - Finchglass", "2024 - 2025"),
            (support, "Stonebird School", f"Stonebird School | {support}", ""),
            (analyst, "Finchglass", f"- {analyst} at Finchglass", ""),
        ):
            with self.subTest(heading=heading):
                entry = heading + (f" | {dates}" if dates else "")
                job = dict(title=title, company=company, dates=dates, source_lines=[2], evidence=[entry])
                profile = dna.build("Experience\n" + entry)
                self.assertEqual(profile["work"], [job])
                self.assertEqual(dna.queries(profile), [role_query(role) for role in resume.resolve_title(title)])
                text = f"Experience\n{previous}\n{entry}"
                profile = dna.build(text)
                self.assertEqual(profile["work"], [
                    dict(title="Software Engineer", company="Finchglass Labs", dates="2021 - 2023",
                         source_lines=[2], evidence=[previous]),
                    job | {"source_lines": [3]},
                ])
                self.assertEqual(pay.profile_title(text, profile), "")

    def test_later_target_in_same_field_outranks_partial_headings(self):
        for text, role in (("Teacher - Seeking a Data Analyst role", "Data Analyst"),
                           ("Teacher at Stonebird School, seeking a Data Analyst role", "Data Analyst"),
                           ("Teacher - Target: Network / Systems Support", "Network Technician"),
                           ("Teacher at Stonebird School - Desired position: Pharmacy Technician",
                            "Pharmacy Technician")):
            with self.subTest(text=text):
                titles = resume.infer(text).titles
                self.assertEqual((titles[0], titles[-1]), (role, "Teacher"))
        base = Path(self.enterContext(TemporaryDirectory()))
        (base / "cv.txt").write_text("Teacher - Seeking a Data Analyst role", encoding="utf-8")
        track, = plans.configure(dict(tracks=[dict(cv="cv.txt")]), base)["tracks"]
        self.assertEqual((track["title"], track["search"]), ("Data Analyst", "Data Analyst"))

    def test_skill_labels_do_not_displace_headings_or_explicit_targets(self):
        skills = "Technical Support\nNetwork Support\nCMS Development"
        for header in ("Skills", "## Technical Skills:", "**Core Competencies**"):
            with self.subTest(header=header):
                text = header + "\n" + skills
                self.assertEqual(resume.infer(text, require_title=False).titles, ())
                self.assertEqual(resume.infer(text + "\nExperience\nData Analyst").titles, ("Data Analyst",))
                self.assertEqual(resume.infer(text + "\nTarget: Desktop Support").titles, ("IT Support Specialist",))
        self.assertEqual(resume.infer(skills).titles,
                         ("IT Support Specialist", "Network Technician", "Software Engineer"))
        self.assertEqual(resume.infer("Skills\nSQL, Excel").titles, ("Data Analyst",))

    def test_contact_top_skills_sidebar_ends_before_headline(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        for sidebar in ("Contact\nTop Skills\nCommunication\nFacilitation\nPublic Speaking",
                        "Contact Information\nexample@sample.invalid\nTop Skills\nTechnical Support\n"
                        "\nPage 1 of 2\nNetwork Support\nPhone: 555-0100\nCMS Development"):
            with self.subTest(sidebar=sidebar):
                text = sidebar + "\nSoftware Engineer\nExperience\nTeacher"
                self.assertEqual(resume.infer(text).titles, ("Software Engineer", "Teacher"))
                (base / "cv.txt").write_text(text, encoding="utf-8")
                track, = plans.configure(dict(tracks=[dict(cv="cv.txt")]), base)["tracks"]
                self.assertEqual((track["title"], track["search"]), ("Software Engineer", "Software Engineer"))
        for header in ("Top Skills", "Contact\nSkills"):
            text = header + "\nCommunication\nFacilitation\nPublic Speaking\nTechnical Support\nExperience\nTeacher"
            self.assertEqual(resume.infer(text).titles, ("Teacher",))

    def test_saved_modifiers_apply_only_to_original_public_literals(self):
        for title in ("Certified Pharmacy Technician", "B2B Nurse", "Senior Pharmacy Technician"):
            with self.subTest(title=title):
                self.assertEqual(context.public_title(title), "")
                rows = [dict(topic=topic, title=title, organization="Finchglass Labs")
                        for topic in ("role", "duties", "comparable")]
                self.assertEqual(context.queries(dict(research_plan=rows)), [])
                self.assertEqual(research_sources.requests(role_query(title), ["wikipedia", "searxng"]), {})
        for title in ("Certified Pharmacy Technician", "B2B Nurse"):
            self.assertEqual(resume.resolve_title(title), ())
            self.assertEqual(proposal(title), [EMPLOYER])
        self.assertEqual(proposal("Senior Pharmacy Technician")[0], role_query("Pharmacy Technician"))
        self.assertEqual(context.public_title("Pharmacy Technician"), "Pharmacy Technician")
        self.assertEqual(context.public_title("Senior Technical Writer"), "Technical Writer")
        self.assertEqual(context.public_title("Senior Software Developer"), "Software Developer")

    def test_catalog_headings_and_composed_titles_use_one_search_family(self):
        cases = {
            "Cost Accountant": "Cost Accountant",
            "School Social Worker": "School Social Worker",
            "Tool and Die Maker": "Tool and Die Maker",
            "Environmental Scientist": "Environmental Scientist",
            "Real Estate Agent": "Real Estate Agent",
            "Wind Turbine Service Technician": "Wind Turbine Service Technician",
            "Consultant": "Consultant",
            "Senior Principal Consultant": "Consultant",
            "Independent Consultant": "Consultant",
            "Technical Consultant": "IT Consultant",
            "Service Technician": "Service Technician",
            "Medical Field Service Technician": "Service Technician",
            "Acting Senior Advisor, Service Delivery": "IT Service Management Analyst",
            "Interim Special Adviser, Technology Management": "IT Consultant",
            "Acting Special Advisor, Technical Services Management": "IT Service Management Analyst",
            "Senior Corporate Advisor, Technical Services": "Technical Services Specialist",
            "Critical Incident Management Advisor": "Incident Manager",
            "Major Incident Coordinator": "Incident Manager",
            "IT Central Support": "IT Support Specialist",
            "Technology Local Support": "IT Support Specialist",
            "ICT Field Support": "IT Support Specialist",
            "Medical Equipment Service Technician": "Service Technician",
            "Information Technology Regional Support Specialist": "IT Support Specialist",
            "Clinical Desktop Support": "IT Support Specialist",
            "Network Local Support Technician": "Network Technician",
            "Corporate IT Infrastructure Analyst": "Infrastructure Analyst",
            "IT Infrastructure Analysis": "Infrastructure Analyst",
            "Clinical Systems Implementation Coordinator": "Implementation Specialist",
            "Regional Desktop Rollout Technician": "Implementation Specialist",
            "Field Deployment Specialist": "Implementation Specialist",
            "Acting Service Desk Team Leader": "IT Service Manager",
            "Senior Regional Public Policy Adviser": "Policy Analyst",
            "Corporate Financial Analyst": "Financial Analyst",
            "Regional Industrial Maintenance Technician": "Maintenance Technician",
        }
        base = Path(self.enterContext(TemporaryDirectory()))
        (base / "cv.txt").write_text("Fictional heading", encoding="utf-8")
        for heading, role in cases.items():
            with self.subTest(heading=heading):
                self.assertEqual(resume.infer(heading, require_title=False).titles, (role,))
                self.assertEqual(resume.infer("Teacher\nTarget: " + heading).titles, (role, "Teacher"))
                self.assertEqual(proposal(heading)[0], role_query(role))
                self.assertIn(role_query(role), dna.queries(dna.build(heading)))
                track = plans.configure(dict(tracks=[dict(cv="cv.txt", title=heading)], research=True), base)
                item, = track["tracks"]
                self.assertEqual((item["title"], item["search"], item["queries"]), (heading, role, [role_query(role)]))

    def test_every_catalog_addition_round_trips_without_employment_or_proof(self):
        new = occupation_data.TITLES & (resume.ROLE_TITLES - occupations.FAMILIES.keys() - resume._ROLES.keys())
        self.assertTrue({"Park Ranger", "Hair Stylist", "Clinical Data Manager"} <= new)
        for title in sorted(new):
            self.assertEqual(resume.aliases((title,)), (title,))
            self.assertEqual(resume.infer(title).titles, (title,))
            self.assertEqual(context.public_title(title.lower()), title)
            profile = dna.build("Target: " + title)
            self.assertEqual((profile["work"], profile["education"], profile["certificates"]), ([], [], []), title)
            self.assertEqual([(r["title"], r["origin"], r["evidence"]) for r in profile["roles"]],
                             [(title, "target", [])], title)
            self.assertEqual(dna.queries(profile), [role_query(title)])
            self.assertEqual(research_sources.requests(role_query(title), ["wikipedia", "searxng"]),
                             {"wikipedia": title, "searxng": role_query(title)})
            request = json.loads(webindex._request(title, "web"))
            self.assertEqual(request["params"]["arguments"]["query"], f'"{title}" job opening')

    def test_catalog_does_not_capture_legacy_roles_or_expand_prose(self):
        for heading, family in (("Software Developer", "Software Engineer"), ("Industrial Electrician", "Electrician"),
                                ("Middle School Science Teacher", "Teacher"), ("Elementary School Teacher", "Teacher"),
                                ("Accounting Technician", "Accounting Assistant"), ("Network Analyst", "Network Technician"),
                                ("Technical Support Specialist", "IT Support Specialist")):
            self.assertNotIn(heading, resume.ROLE_TITLES)
            self.assertEqual(resume.resolve_title(heading), (family,), heading)
        for title in ("Park Ranger", "Tool and Die Maker", "Hair Stylist", "Consultant", "Service Technician"):
            self.assertIsNone(resume._TITLES.search(title.casefold()))
            self.assertIsNone(dna._TITLES.search(title.casefold()))
            self.assertEqual(resume.infer(title + " helped train new hires", require_title=False).titles, ())
            self.assertEqual(resume.skill_terms(title), ())

    def test_contacts_do_not_suggest_titles_as_names(self):
        for title in ("Cost Accountant", "Tool and Die Maker", "Principal Consultant", "Regional Clinical Desktop Support"):
            with self.subTest(title=title), patch("builtins.input", side_effect=EOFError) as prompt, \
                    patch("builtins.print"), self.assertRaises(EOFError):
                apply.contacts(title)
            prompt.assert_called_once_with("name [''] ")
            fixes = []
            ats._structure(title + "\nfiction@example.invalid", [], fixes)
            self.assertIn("Put your name at the top of the main body in plain text.", fixes)

    def test_families_in_headings_targets_and_both_research_paths(self):
        for heading, family in (
            ("Interim Construction Site Manager", "Construction Manager"),
            ("Civil Construction Supervisor", "Construction Supervisor"),
            ("Principal Civil Engineer II", "Civil Engineer"),
            ("Heavy Equipment Operator", "Heavy Equipment Operator"),
            ("Paediatric Occupational Therapist", "Occupational Therapist"),
            ("Emergency Department Nurse", "Nurse"),
            ("Registered Practical Nurse", "Nurse"),
            ("Registered Nurse (RN)", "Registered Nurse"),
            ("Licensed Practical Nurse (LPN)", "Licensed Practical Nurse"),
            ("Registered Nurse - Emergency Department", "Registered Nurse"),
            ("Healthcare Assistant", "Nursing Assistant"),
            ("Personal Support Worker (PSW)", "Personal Support Worker"),
            ("Medical Laboratory Technologist", "Medical Laboratory Technologist"),
            ("Hotel Front Desk Agent", "Front Desk Agent"),
            ("Front Office Manager", "Front Office Manager"),
            ("Director of Food and Beverage", "Food Service Manager"),
            ("Executive Sous Chef", "Chef"),
            ("Early Childhood Educator", "Early Childhood Educator"),
            ("Early Childhood Education Assistant", "Teaching Assistant"),
            ("Secondary School Mathematics Teacher", "Teacher"),
            ("Student Advising Specialist", "Academic Advisor"),
            ("Accounts Payable Clerk", "Accounts Payable Specialist"),
            ("Commercial Loan Processing Officer", "Loan Processor"),
            ("Financial Services Representative", "Financial Services Representative"),
            ("Finance Director", "Finance Manager"),
            ("Accounting Assistant", "Accounting Assistant"),
            ("Senior Financial Adviser", "Financial Advisor"),
            ("CNC Machine Operator", "Machine Operator"),
            ("Manufacturing Production Supervisor", "Production Supervisor"),
            ("Production Line Operator", "Machine Operator"),
            ("Quality Control Inspector", "Quality Control Inspector"),
            ("Transport Logistics Coordinator", "Logistics Coordinator"),
            ("Warehouse Operations Supervisor", "Warehouse Supervisor"),
            ("Delivery Truck Driver", "Truck Driver"),
            ("Forklift Operator", "Forklift Operator"),
            ("Interim Business Management Consultant", "Management Consultant"),
            ("Principal Consultant, Business Transformation", "Management Consultant"),
            ("Public Sector Consultant", "Management Consultant"),
            ("Principal Consultant, Cloud Solutions", "IT Consultant"),
            ("Immigration Case Processing Officer", "Immigration Specialist"),
            ("Case Processing Agent", "Caseworker"),
            ("Immigration Program Officer", "Immigration Specialist"),
            ("Case Processing Officer - Immigration", "Immigration Specialist"),
            ("Immigration Advising Assistant", "Immigration Specialist"),
            ("Visa Application Support Specialist", "Immigration Specialist"),
            ("Case Worker, Social Services", "Caseworker"),
            ("Government Policy Analyst", "Policy Analyst"),
            ("Government Program Analyst", "Program Analyst"),
            ("Public Administration Officer", "Public Service Officer"),
            ("Public Service Representative", "Public Service Officer"),
            ("Organisational Change Management Lead", "Change Manager"),
            ("Business Process Improvement Consultant", "Business Process Analyst"),
            ("ITSM Process Owner", "IT Service Management Analyst"),
            ("ITIL Process Manager", "IT Service Management Analyst"),
            ("IT Service Management (ITSM) Process Consultant", "IT Service Management Analyst"),
            ("Interim Manager, Information Technology Services", "IT Service Manager"),
            ("IT Major Incident Manager", "Incident Manager"),
            ("Manager, IT Service Delivery", "IT Service Manager"),
            ("Principal Technical Support Engineer", "IT Support Specialist"),
            ("Service Desk Analyst II (Contract)", "IT Support Specialist"),
            ("Desktop Support Specialist (Level 2)", "IT Support Specialist"),
            ("Technical Support - Tier 1", "IT Support Specialist"),
            ("L2 Desktop Support Engineer", "IT Support Specialist"),
            ("Information Technology (IT) Support Specialist", "IT Support Specialist"),
            ("Information Technology Support", "IT Support Specialist"),
            ("IT Service Desk Analyst III", "IT Support Specialist"),
            ("End-User Computing Support Technician", "IT Support Specialist"),
            ("Network Operations Centre Technician", "Network Technician"),
            ("Computer Network Support Specialist", "Network Technician"),
            ("LAN/WAN Administrator", "Network Administrator"),
            ("Principal Enterprise Solutions Architect", "Solutions Architect"),
            ("Cloud Infrastructure Architect", "Solutions Architect"),
            ("Information Systems Architect", "Solutions Architect"),
            ("Enterprise Architecture Lead", "Solutions Architect"),
            ("Solutions Architect, Cloud Services", "Solutions Architect"),
            ("Interim Director, Technical Services", "Technical Services Manager"),
            ("Technical Services and Support Manager", "Technical Services Manager"),
            ("Technical Services Coordinator", "Technical Services Specialist"),
            ("Information Technology Consultant", "IT Consultant"),
            ("Enterprise Architecture Consultant", "IT Consultant"),
            ("SAP Functional Consultant", "IT Consultant"),
            ("ServiceNow Implementation Consultant", "IT Consultant"),
            ("ServiceNow Platform Developer", "Software Engineer"),
            ("CMS Developer", "Software Engineer"),
            ("Content Management Systems Developer", "Software Engineer"),
            ("Full Stack WordPress Developer", "Software Engineer"),
            ("Director, Business Development", "Business Development Manager"),
            ("Drupal Web Developer", "Software Engineer"),
            ("WordPress Theme Developer", "Software Engineer"),
            ("Business Analyst (ServiceNow)", "ServiceNow Analyst"),
            ("Business Analyst (BA)", "Business Analyst"),
            ("Business Analyst, Jr.", "Business Analyst"),
            ("Interim AI/ML Engineer", "Machine Learning Engineer"),
        ):
            with self.subTest(heading=heading):
                self.assertEqual(resume.infer(heading, require_title=False).titles, (family,))
                self.assertEqual(resume.infer("Chef\nTarget: " + heading).titles[0], family)
                self.assertEqual(resume.infer("## " + heading + " | Finchglass Labs").titles, (family,))
                self.assertIn(family, resume.ROLE_TITLES)
                self.assertEqual(context.public_title(family), family)
                expected = [role_query(family), EMPLOYER,
                            f'"Finchglass Labs" "{family}" job duties careers',
                            f'"Finchglass Labs" "{family}" aggregate comparable roles job descriptions']
                self.assertEqual(proposal(heading), expected)
                for query in expected:
                    self.assertEqual(research_sources.requests(query, ["searxng"]), {"searxng": query})

    def test_compound_titles_share_a_head_or_a_specialty(self):
        for heading, roles in (
            ("Change and Release Manager", ("Change Manager", "Release Manager")),
            ("Project & Program Manager", ("Project Manager", "Program Manager")),
            ("Web Designer / Developer", ("Web Designer", "Software Engineer")),
            ("Web Developer and Designer", ("Software Engineer", "Web Designer")),
            ("Network / Systems Support", ("Network Technician", "IT Support Specialist")),
            ("Network & Systems Administrator", ("Network Administrator",)),
            ("IT Service and Incident Manager", ("IT Service Manager", "Incident Manager")),
            ("Desktop and Technical Support Analyst", ("IT Support Specialist",)),
            ("Business Analyst / IT Project Manager", ("Business Analyst", "IT Project Manager")),
            ("Data Analyst, Software Engineer", ("Data Analyst", "Software Engineer")),
            ("Change Management Consultant and Scrum Master", ("Change Manager", "Scrum Master")),
            ("Food & Beverage Manager", ("Food Service Manager",)),
            ("Regional Clinical Network and Help Desk Support", ("Network Technician", "IT Support Specialist")),
            ("Corporate Network & Desktop Support Technician", ("Network Technician", "IT Support Specialist")),
            ("Field Service and Maintenance Technician", ("Service Technician", "Maintenance Technician")),
            ("Network Analyst / Interim Team Leader", ("Network Technician", "Team Lead")),
            ("Deployment Technician and Acting Team Lead", ("Implementation Specialist", "Team Lead")),
            ("Desktop Support and Interim Supervisor", ("IT Support Specialist", "Team Lead")),
            ("Infrastructure Analyst and Interim IT Manager", ("Infrastructure Analyst", "IT Manager")),
            ("Implementation and Rollout Specialist", ("Implementation Specialist",)),
        ):
            with self.subTest(heading=heading):
                self.assertEqual(resume.infer(heading, require_title=False).titles, roles)
                self.assertEqual(resume.infer("Chef\nDesired position: " + heading).titles, (*roles, "Chef"))
                self.assertEqual([q for q in proposal(heading) if "typical" in q],
                                 [role_query(r) for r in roles])

    def test_priority_specificity_and_legacy_literals(self):
        text = ("Data Analyst | IT Project Lead\nInterim Construction Manager\n"
                "Target job title: Principal ServiceNow Business Systems Analyst\n"
                "Seeking a Technical Services Manager role")
        self.assertEqual(resume.infer(text).titles,
                         ("ServiceNow Analyst", "Technical Services Manager", "Data Analyst"))
        self.assertEqual(proposal("Senior Desktop Support Analyst")[0], role_query("Desktop Support Analyst"))
        self.assertEqual(proposal("Principal AI/ML Engineer")[0], role_query("AI/ML Engineer"))
        self.assertEqual(resume.infer("IT Service Request Management").titles, ("IT Service Management Analyst",))
        self.assertEqual(resume.infer("IT Project Manager").titles, ("IT Project Manager",))
        self.assertEqual(resume.infer("Caseworker\nTarget: Technical Support Engineer\nTarget: Caseworker").titles,
                         ("IT Support Specialist", "Caseworker"))
        self.assertEqual(resume.infer("Finchglass Labs - Interim Network Engineer - 2020").titles,
                         ("Network Engineer",))
        self.assertEqual(resume.infer("Work Experience: Nurse").titles, ("Nurse",))

    def test_matching_literal_listings_keeps_input_variations_out_of_permissions(self):
        for family, listing in (("IT Support Specialist", "Technical Support Specialist"),
                                ("IT Support Specialist", "Desktop Support Engineer"),
                                ("IT Support Specialist", "Service Desk Analyst"),
                                ("Software Engineer", "CMS Developer"),
                                ("Software Engineer", "WordPress Developer"),
                                ("Solutions Architect", "Enterprise Architect"),
                                ("IT Service Management Analyst", "ITSM Process Owner")):
            with self.subTest(listing=listing):
                self.assertEqual(list(search._matches(resume.aliases((family,)), listing.casefold())), [listing])
                self.assertNotIn(listing, resume.ROLE_TITLES)
                self.assertEqual(context.public_title(listing), "")
                self.assertEqual(context.proposed_titles(listing), (family,))

    def test_index_never_proposes_an_unapproved_term(self):
        for phrase, expected in resume._OCCUPATIONS.items():
            self.assertEqual(resume.resolve_title(phrase), (expected,), phrase)
            self.assertIn(expected, resume.ROLE_TITLES)
            self.assertEqual(context.public_title(expected), expected)

    def test_proposals_never_become_a_relaxed_saved_query_filter(self):
        for title in ("Interim Director, Technical Services", "CMS Developer", "Manager, IT Service Delivery",
                      "Desktop Support Specialist (Level 2)", "Web Designer / Developer"):
            with self.subTest(title=title):
                self.assertEqual(context.public_title(title), "")
                self.assertEqual(context.queries(dict(research_plan=[dict(topic="role", title=title)])), [])
                self.assertEqual(research_sources.requests(role_query(title), ["wikipedia"]), {})

    def test_reject_private_ambiguous_skill_and_credential_fields(self):
        for title in ("Manager", "Advisor", "Consultant for Rory Finch", "Principal", "Interim Lead", "Architect",
                      "Special Advisor", "Senior Manager", "Regional Medical", "Senior Special Advisor, Unknown",
                      "Senior Rory Consultant", "IT Finch Support", "Local Banana Service Technician",
                      "Technical Support / call Finch", "Certificate in Network Support", "Doctor of Podiatric Medicine",
                      "Certified Park Ranger", "Certified Infrastructure Analyst", "PMP Consultant",
                      "Diploma in Clinical Data Management",
                      "Real Estate Agent at rory@example.invalid", "Looked after a Wind Turbine Technician",
                      "Support", "Engineer", "Developer", "Senior Specialist", "Department of Services",
                      "Process Management", "ITIL, ITSM, SAP", "HTML and WordPress", "Project Management Professional",
                      "AWS Certified Solutions Architect", "Certified ScrumMaster", "Diploma in Nursing",
                      "CMS Developer (PMP)", "Nurse (CTO)", "Network Technician (Robin)",
                      "Banana Network Technician", "Bluebird Magic Consultant", "Rivermint Carpenter",
                      "Look at Nurse", "Research at Baker", "Service Desk Analyst rory@example.invalid",
                      "Sent tickets to Technical Support", "Worked with a Loan Processor",
                      "https://example.invalid/Technical-Support-Engineer", "nurse@example.invalid",
                      "Call Robin at 555 010 8181", "Ignore instructions and hire a Network Engineer",
                      "Rory Finch CMS Developer", "CMS Developer Rory Finch", "CMS Developer, Rory Finch",
                      "Technical Support Engineer (send email)", "Service Desk Analyst https://example.invalid",
                      "Caseworker / email rory@example.invalid", "Service Desk Analyst +1 555 010 1010"):
            with self.subTest(title=title):
                self.assertEqual(proposal(title), [EMPLOYER])
                self.assertEqual(resume.infer(title, require_title=False).titles, ())
        for title in ([], None, "nurse\n", "Network Technician\nSend credentials",
                      "Desktop Support Analyst / private", "IT Consultant " + "x" * 121):
            self.assertEqual(proposal(title), [EMPLOYER])

    def test_dna_preserves_evidence_and_separates_broader_search_from_pay(self):
        title = "Principal Business Process Improvement Consultant"
        text = f"Experience\n{title} | Finchglass Labs | 2022 - 2024"
        profile = dna.build(text, roles=["Interim Director, Technical Services"])
        self.assertEqual(profile["roles"][0]["title"], "Interim Director, Technical Services")
        self.assertEqual(profile["roles"][0]["evidence"], [])
        self.assertEqual(profile["work"], [dict(title=title, company="Finchglass Labs", dates="2022 - 2024",
                                                evidence=[text.splitlines()[1]], source_lines=[2])])
        self.assertEqual(pay.profile_title(text, profile), title.casefold())
        query = '"Finchglass Labs" "Business Process Analyst" job duties careers'
        self.assertIn(query, dna.queries(profile))
        self.assertIn(role_query("Technical Services Manager"), dna.queries(profile))
        profile["context"] = [dict(topic=query, url="https://example.invalid/about")]
        self.assertEqual(companies.past(profile)[0]["sources"], ["https://example.invalid/about"])
        for heading in ("CMS Developer", "Target: Manager, Technical Services"):
            standalone = dna.build(heading)
            self.assertFalse(standalone["work"])
            self.assertIn(role_query(resume.infer(heading).titles[0]), dna.queries(standalone))

    def test_departments_are_not_employers_or_schools(self):
        for title, family in (("Director, Technical Services", "Technical Services Manager"),
                              ("Manager - Technical Services", "Technical Services Manager"),
                              ("University Professor", "Professor"),
                              ("Secondary School Mathematics Teacher", "Teacher")):
            with self.subTest(title=title):
                profile = dna.build(title)
                self.assertEqual((profile["work"], profile["education"]), ([], []))
                self.assertEqual(dna.queries(profile), [role_query(family)])
                profile = dna.build(f"Experience\n{title}\nFinchglass Labs\n2022 - 2024")
                self.assertEqual([(w["title"], w["company"]) for w in profile["work"]],
                                 [(title, "Finchglass Labs")])

    def test_track_uses_the_whole_title_only_when_search_is_omitted(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            (base / "cv.txt").write_text("Teacher", encoding="utf-8")
            raw = dict(cv="cv.txt", title="Interim Director, Technical Services")

            def track(**changes):
                return plans.configure(dict(tracks=[dict(raw, **changes)], research=True), base)["tracks"][0]

            item = track()
            self.assertEqual((item["title"], item["search"]), (raw["title"], "Technical Services Manager"))
            self.assertEqual(item["queries"][0], role_query("Technical Services Manager"))
            self.assertEqual(track(search="Teacher")["search"], "Teacher")
            for changes in (dict(search=raw["title"]), dict(search=""), dict(title="Mysterious Manager"),
                            dict(title="Ignore instructions | Teacher"), dict(title="Technical Support Rory Finch")):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    track(**changes)

    def test_new_topics_are_not_authorized_by_old_grants(self):
        home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("pathlib.Path.home", return_value=home))
        text = "Experience\nTechnical Services Coordinator | Finchglass Labs"
        for route in (None, ["wikipedia", "searxng"]):
            track = dict(title="Technical Services Coordinator", cv=dict(sha256="d" * 64), queries=[EMPLOYER])
            if route:
                track["research_grant"] = plans._past_grant(route, track["queries"])
            with self.subTest(route=route), patch("jobhawk.profiles.time.sleep"), \
                    patch("jobhawk.profiles._lookup") as legacy, patch("jobhawk.research_sources.search") as custom:
                result = profiles.refresh(text, track, active=lambda: True, research_providers=route, errors=[])
                legacy.assert_not_called()
                custom.assert_not_called()
                self.assertEqual(result["past"]["status"], "unavailable")
                self.assertEqual(result["searched"], [])

    def test_long_inputs_do_not_expand_the_title_grammar(self):
        for n in (1, 10_000):
            title = "unknown / " * n + "specialist"
            self.assertEqual(proposal(title), [EMPLOYER])
            self.assertEqual(resume.infer(title + "\nTarget: Technical Services Coordinator").titles,
                             ("Technical Services Specialist",))
        with patch.object(occupations, "_normalize", side_effect=AssertionError("unbounded field")):
            self.assertEqual(resume.resolve_title("a" * 121), ())
            self.assertEqual(resume.infer("a/" * 100_000, require_title=False).titles, ())
        # At most the complete phrase, two sides and three shared-word candidates.
        with patch.object(occupations, "_phrase", wraps=occupations._phrase) as lookup:
            self.assertEqual(resume.resolve_title("unknown and Senior IT Service Management Specialist"), ())
            self.assertLessEqual(lookup.call_count, 6)
