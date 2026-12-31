"""Fictional CVs only. No account, browser, DNS or provider is needed."""

import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jobhawk import dna, resume


EXPORT = """Contact
river.quill@example.invalid (Work)
+1 (555) 010-3210 (Mobile)
www.linkedin.com/in/river-quill (LinkedIn)
Top Skills
Process Mapping
SQL
Facilitation
Certifications
Project Management Professional (PMP)
River Quill
Summary
I help warehouses replace paper forms.
Experience
Copperleaf Logistics
Business Analyst
January 2022 - Present (3 years)
Mapped receiving workflows and gathered requirements from dispatchers.
Coordinated releases and tracked project milestones for three depots.
Cut reconciliation time by 18% using SQL.
Page 1 of 2
Finchline Systems
IT Support Specialist
May 2018 - December 2021
Resolved help desk tickets and documented integration tests.
Education
Westmere University
Bachelor of Science, Computer Science · (2014 - 2018)
Volunteer Experience
Larkspur Foundation
Volunteer Mentor
2020 - 2021
Coached five new volunteers.
Projects
Parcel ledger | 2023
Built a dashboard for dispatch errors with synthetic data.
"""


def by_title(profile):
    return {role["title"]: role for role in profile["roles"]}


class ProfileTests(unittest.TestCase):
    def test_linkedin_export_grouping_and_auditable_sources(self):
        profile = dna.build(EXPORT)
        self.assertEqual(json.loads(json.dumps(profile)), profile)
        self.assertEqual(profile["schema_version"], 1)
        self.assertEqual([(r["company"], r["title"], r["dates"]) for r in profile["work"]], [
            ("Copperleaf Logistics", "Business Analyst", "January 2022 - Present"),
            ("Finchline Systems", "IT Support Specialist", "May 2018 - December 2021"),
        ])
        self.assertEqual(profile["work"][0]["source_lines"], [15, 16, 17, 18, 19, 20])
        self.assertEqual(profile["work"][1]["evidence"], EXPORT.splitlines()[21:25])
        self.assertEqual(profile["projects"][0]["name"], "Parcel ledger")
        self.assertIn("Built a dashboard", profile["projects"][0]["evidence"][1])
        self.assertEqual(profile["education"][0]["institution"], "Westmere University")
        self.assertEqual(profile["education"][0]["degree"], "Bachelor of Science, Computer Science")
        self.assertEqual(profile["education"][0]["dates"], "2014 - 2018")
        self.assertEqual([r["name"] for r in profile["certificates"]], [
            "Project Management Professional (PMP)"])
        self.assertEqual(profile["volunteer"][0]["company"], "Larkspur Foundation")
        self.assertEqual(profile["volunteer"][0]["title"], "Volunteer Mentor")
        self.assertIn("Facilitation", profile["skills"])
        self.assertIn("SQL", profile["skills"])
        records = {}
        for section in ("work", "projects", "education", "certificates", "skills", "volunteer"):
            for index, item in enumerate(profile[section]):
                if section != "skills":
                    records[section, index] = {k: item[k] for k in ("dates", "source_lines", "evidence")}
        timeline = profile["timeline"]
        self.assertEqual([row["source_lines"][0] for row in timeline],
                         sorted(row["source_lines"][0] for row in timeline))
        self.assertEqual({(r["section"], r["index"]): {k: r[k] for k in ("dates", "source_lines", "evidence")}
                          for r in timeline if r["section"] != "skills"}, records)
        self.assertEqual({profile["skills"][r["index"]] for r in timeline if r["section"] == "skills"},
                         set(profile["skills"]))
        for row in timeline + profile["roles"]:
            self.assertEqual(len(row["source_lines"]), len(row["evidence"]))
            for line, quote in zip(row["source_lines"], row["evidence"]):
                self.assertIn(quote, EXPORT.splitlines()[line - 1])
        for private in ("river", "quill", "example.invalid", "555", "linkedin.com", "Page 1"):
            self.assertNotIn(private.lower(), json.dumps(profile).lower())

    def test_targets_are_not_employment_or_proof(self):
        profile = dna.build("Skills: Woodturning, carving",
                            roles=("Systems Analyst", "Project Manager", "Museum Conservator",
                                   "museum conservator"))
        self.assertEqual(profile["work"], [])
        self.assertEqual([r["title"] for r in profile["roles"]],
                         ["Systems Analyst", "Project Manager", "Museum Conservator"])
        for role in profile["roles"]:
            self.assertEqual(role["origin"], "target")
            self.assertEqual(role["evidence"], [])
            self.assertEqual(role["source_lines"], [])
            self.assertTrue(role["gaps"])
            self.assertTrue(role["focus"])
        self.assertEqual(dna.build("Skills: Woodturning")["roles"], [])
        desired = dna.build("Target role: Systems Analyst\nSeeking a Project Manager role")
        self.assertFalse(desired["work"])
        self.assertEqual({k: v["evidence"] for k, v in by_title(desired).items()},
                         {"Systems Analyst": [], "Project Manager": []})

    def test_all_roles_and_exact_work_titles_survive_search_cap(self):
        text = """## Professional Experience
Software Developer | Opalfen Software Inc. | 2021 - present
Product Manager at Marbleton Works (2019-2021)
2017 - 2019 | Windroot Labs | Data Engineer
Systems Analyst, Gorsewood Bank, 2015 to 2017
Sablepath Analytics - Senior Data Analyst - 2012-2015
"""
        profile = dna.build(text, roles=["Project Manager"])
        titles = set(by_title(profile))
        self.assertTrue(set(resume.infer(text).titles) <= titles)
        self.assertTrue({"Software Engineer", "Product Manager", "Systems Analyst", "Data Engineer",
                         "Data Analyst", "Project Manager"} <= titles)
        self.assertEqual([(r["title"], r["company"]) for r in profile["work"]], [
            ("Software Developer", "Opalfen Software Inc."), ("Product Manager", "Marbleton Works"),
            ("Data Engineer", "Windroot Labs"), ("Systems Analyst", "Gorsewood Bank"),
            ("Senior Data Analyst", "Sablepath Analytics"),
        ])
        self.assertEqual(by_title(profile)["Software Engineer"]["source_lines"], [2])
        self.assertNotIn("Software Engineer", json.dumps(profile["work"]))

    def test_labelled_records_and_unknown_occupation(self):
        text = """Employment History
Employer: Sparrowglass Atelier
Job Title: Glass Conservator
Dates: 2019 - 2024
Restored 16 lamps.
Company: Palehaven Glassworks
Title: Studio Assistant
2015 - 2019
Education: Diploma in Conservation | Mossfern College | 2015
Certifications: First Aid, CPR
Skills: Glass blowing, Kiln maintenance
Volunteer: Workshop Tutor at Lunefield Community Centre
"""
        profile = dna.build(text, roles=("Glass Conservator",))
        self.assertEqual(profile["work"][0]["evidence"], text.splitlines()[1:5])
        self.assertEqual(profile["work"][1]["title"], "Studio Assistant")
        self.assertEqual(profile["work"][1]["company"], "Palehaven Glassworks")
        self.assertEqual(profile["education"][0]["institution"], "Mossfern College")
        self.assertEqual(profile["education"][0]["degree"], "Diploma in Conservation")
        self.assertEqual([r["name"] for r in profile["certificates"]], ["First Aid", "CPR"])
        self.assertEqual(profile["skills"], ["Glass blowing", "Kiln maintenance"])
        self.assertEqual(profile["volunteer"][0]["title"], "Workshop Tutor")
        self.assertEqual(by_title(profile)["Glass Conservator"]["source_lines"], [3, 5])
        self.assertNotIn("Workshop Tutor", by_title(profile))

    def test_adjacent_roles_need_independent_transfer_signals(self):
        text = """Support Technician at Elmwick Services
Gathered requirements and mapped workflows for a ticketing upgrade.
Coordinated releases, milestones and budgets across two teams.
Reported to the Product Manager.
"""
        profile = dna.build(text)
        roles = by_title(profile)
        for title, line in (("Systems Analyst", 2), ("Project Manager", 3)):
            role = roles[title]
            self.assertEqual(role["origin"], "adjacent")
            self.assertIn(line, role["source_lines"])
            self.assertIn(text.splitlines()[line - 1], role["evidence"])
            self.assertTrue(role["transferable"])
            self.assertTrue(role["gaps"])
            self.assertNotIn(title, json.dumps(profile["work"]))
        self.assertNotIn("Product Manager", roles)
        self.assertTrue(profile["transferable"])
        self.assertTrue(profile["focus"])
        self.assertTrue(profile["gaps"])
        for key in ("linkedin", "github"):
            self.assertTrue(all(isinstance(x, str) and x.strip() for x in profile[key]))
            self.assertIn("Support Technician", " ".join(profile[key]))
        for text in ("SQL SQL SQL", "No experience with SQL or Excel.", "References\nData Analyst"):
            self.assertFalse(dna.build(text)["roles"])
        self.assertEqual(by_title(dna.build("SQL, Excel"))["Data Analyst"]["origin"], "adjacent")

    def test_plain_prose_and_inline_contact_details(self):
        text = """I worked as a Systems Analyst at Lindenbay Systems from 2018 to 2021.
Designed interfaces for dispatch staff. Contact me at ivy@sample.invalid
References available from (555) 010-2123
Skills: SQL, Excel | https://sample.invalid/ivy
Projects: Field kits | 2020
Find me at 42 Fern Street, Suite 19
@ivyprivate
"""
        profile = dna.build(text)
        self.assertEqual(profile["work"][0]["company"], "Lindenbay Systems")
        self.assertEqual(profile["work"][0]["dates"], "2018 to 2021")
        self.assertIn("Systems Analyst", by_title(profile))
        self.assertIn("SQL", profile["skills"])
        for private in ("ivy", "sample.invalid", "555", "Fern Street", "Suite 19"):
            self.assertNotIn(private, json.dumps(profile))

    def test_bounded_inputs_and_repeated_terms(self):
        for bad in ("", "  ", "x" * (256 * 1024 + 1), None):
            with self.assertRaises(ValueError):
                dna.build(bad)
        for bad in ("Data Analyst", ["x"] * 65, [" "], ["a@b.invalid"], [None], ["x\nSQL"]):
            with self.assertRaises(ValueError):
                dna.build("SQL", roles=bad)
        repeated = "Skills\n" + "SQL, Excel\n" * 1500
        profile = dna.build(repeated)
        self.assertEqual(profile["skills"], ["SQL", "Excel"])
        self.assertEqual(list(by_title(profile)), ["Data Analyst"])
        self.assertLess(len(json.dumps(profile)), 10000)

    def test_role_aliases_are_not_contact_fields_or_job_claims(self):
        for title in sorted(resume.ROLE_TITLES):
            for alias in resume.aliases((title,)):
                with self.subTest(alias=alias):
                    profile = dna.build(alias)
                    self.assertIn(title, by_title(profile))
                    self.assertFalse(profile["work"])
        self.assertEqual(dna.build("Skills: C#, .NET")["skills"], ["C#", ".NET"])

    def test_stacked_linkedin_positions_keep_the_group_heading_as_evidence(self):
        text = """Experience
Morningbell Labs
5 yrs 4 mos
Senior Data Analyst
Jan 2022 - Mar 2024 (2 yrs 3 mos)
Built sales dashboards.
Data Analyst
Feb 2019 - Dec 2021
Measured inventory variance.
Project Manager
Copperleaf Logistics
2016 - 2018 (2 years)
"""
        profile = dna.build(text)
        self.assertEqual([(r["company"], r["title"], r["source_lines"]) for r in profile["work"]], [
            ("Morningbell Labs", "Senior Data Analyst", [2, 3, 4, 5, 6]),
            ("Morningbell Labs", "Data Analyst", [2, 7, 8, 9]),
            ("Copperleaf Logistics", "Project Manager", [10, 11, 12]),
        ])
        self.assertEqual(list(by_title(profile)), ["Data Analyst", "Project Manager"])
        self.assertIn("Built sales dashboards.", by_title(profile)["Data Analyst"]["evidence"])
        self.assertIn("Measured inventory variance.", by_title(profile)["Data Analyst"]["evidence"])
        self.assertIn("Morningbell Labs", " ".join(dna.queries(profile)))
        self.assertEqual(profile["work"][-1]["dates"], "2016 - 2018")

    def test_flattened_text_and_contact_noise(self):
        text = """Contact: profile@demo.invalid
Systems Analyst @ Snowfield Systems (2019-2024)
Ran workshops at client sites.
Worked with a Data Analyst to update the models.
Certifications: Certified ScrumMaster
Education: Birchmere College | Diploma in Analytics; Skills: C#, Python
Volunteer at Daylight Foundation
"""
        profile = dna.build(text)
        self.assertEqual([(r["company"], r["title"]) for r in profile["work"]],
                         [("Snowfield Systems", "Systems Analyst")])
        self.assertNotIn("Data Analyst", by_title(profile))
        self.assertEqual(profile["volunteer"][0]["company"], "Daylight Foundation")
        self.assertEqual(profile["education"][0]["degree"], "Diploma in Analytics")
        self.assertIn("C#", profile["skills"])
        self.assertNotIn("Volunteer at Daylight Foundation", profile["skills"])

    def test_unlabelled_education_credential_and_volunteering(self):
        profile = dna.build("""Project Coordinator at Mosswick Digital
B.A. in Economics, Knollwood University (2018)
Certified ScrumMaster
Volunteer at Meadowvale Foundation
""")
        self.assertEqual(profile["education"][0]["institution"], "Knollwood University")
        self.assertEqual(profile["certificates"][0]["name"], "Certified ScrumMaster")
        self.assertEqual(profile["volunteer"][0]["company"], "Meadowvale Foundation")
        self.assertEqual(profile["work"][0]["evidence"], ["Project Coordinator at Mosswick Digital"])
        self.assertEqual(by_title(profile)["Project Manager"]["source_lines"], [1])
        self.assertTrue(by_title(profile)["Project Manager"]["gaps"])

    def test_unsafe_fragments_and_evidence_amplification(self):
        text = """Experience
Data Analyst at Copperleaf Logistics
Consult my cv at privatefolio.xyz/reader
E-mail: ivy @ inkquill.test
Reach me on +44 20 7946 0000
Address: 45 Main St, X0X 0X0
Contact me via @inkquill.
Skills: SQL, C#
"""
        profile = dna.build(text)
        for token in ("privatefolio", "inkquill", "7946", "Main St", "X0X", "ivy"):
            self.assertNotIn(token, json.dumps(profile))
        self.assertNotIn("Team Leader", str(dna.build("Skills: SQL\nReferences\nTeam Leader")))
        with self.assertRaises(ValueError):
            dna.build("x\n" * 4097)
        with self.assertRaises(ValueError):
            dna.build("Certificates: " + "A," * 20000)

    def test_plain_paired_lines_and_explicit_targets_outside_vocabulary(self):
        text = """Juniperline Bank
Senior Systems Analyst
2017 - 2021
Designed interfaces and wrote integration tests.
Glass Conservator
Frostvine Atelier
2022 - present
Restored fragile glass panels.
"""
        profile = dna.build(text, roles=["glass conservator"])
        self.assertEqual([(r["company"], r["title"], r["dates"]) for r in profile["work"]], [
            ("Juniperline Bank", "Senior Systems Analyst", "2017 - 2021"),
            ("Frostvine Atelier", "Glass Conservator", "2022 - present")])
        self.assertEqual(by_title(profile)["glass conservator"]["source_lines"], [5, 8])
        self.assertTrue(any("Juniperline Bank" in q and "Systems Analyst" in q
                            for q in dna.queries(profile)))
        profile = dna.build("Experience\nFlintbarrow\nMobile Developer\n2022 - Present")
        self.assertEqual(profile["work"][0]["company"], "Flintbarrow")
        self.assertNotIn("Flintbarrow", str(dna.queries(profile)))

    def test_plain_headlines_are_not_employers(self):
        profile = dna.build("River Quill | Data Analyst\nSQL, Excel")
        self.assertEqual(profile["work"], [])
        self.assertIn("Data Analyst", by_title(profile))
        profile = dna.build("Experience\nResearch Assistant at Birchmere University\n2018 to 2019")
        self.assertEqual(profile["work"][0]["company"], "Birchmere University")
        self.assertEqual(profile["education"], [])

    def test_transferable_labels_point_to_text_even_without_a_title(self):
        text = "I coached a new team.\nWrote integration tests for three services."
        profile = dna.build(text)
        self.assertEqual(profile["transferable_evidence"], [
            {"skill": "mentoring", "source_lines": [1], "evidence": [text.splitlines()[0]]},
            {"skill": "systems integration", "source_lines": [2], "evidence": [text.splitlines()[1]]},
            {"skill": "testing", "source_lines": [2], "evidence": [text.splitlines()[1]]},
        ])
        role = by_title(profile)["Systems Analyst"]
        self.assertEqual(role["origin"], "adjacent")
        self.assertEqual(role["source_lines"], [2])
        self.assertEqual(profile["work"], [])
        self.assertNotIn("Customer Success Manager",
                         by_title(dna.build("Coached volunteers and facilitated stakeholder workshops.")))

    def test_negation_and_inline_labels_do_not_invent_experience(self):
        profile = dna.build("""Experience
Company: Windrush Labs | Title: Technical Writer | 2020-2024
Never worked as Project Manager
Updated the service guide.
Target roles: Systems Analyst and Project Manager
""")
        self.assertEqual([(w["company"], w["title"]) for w in profile["work"]],
                         [("Windrush Labs", "Technical Writer")])
        roles = by_title(profile)
        self.assertEqual({k: v["origin"] for k, v in roles.items()},
                         {"Systems Analyst": "target", "Project Manager": "target",
                          "Technical Writer": "inferred"})
        self.assertEqual(roles["Project Manager"]["evidence"], [])
        self.assertEqual(roles["Technical Writer"]["source_lines"], [2, 4])

    def test_target_aliases_do_not_supply_proof_for_canonical_roles(self):
        text = "Target job title: Senior Software Developer\nDesired role: Business Systems Analyst"
        roles = by_title(dna.build(text))
        self.assertTrue(set(resume.infer(text).titles) <= roles.keys())
        self.assertEqual({k: v["evidence"] for k, v in roles.items()}, {
            "Senior Software Developer": [], "Software Engineer": [],
            "Business Systems Analyst": [], "Business Analyst": [],
        })

    def test_sidebar_ends_before_main_profile_and_dates_can_lead(self):
        text = """Contact
river@sample.invalid
Top Skills
Communication
Facilitation
Public Speaking
River Quill
Systems Analyst
Experience
2019 - 2022
Cloudfern Labs
Systems Analyst
Education
2014 - 2018
Westvale University
B.A., Economics
"""
        profile = dna.build(text)
        self.assertEqual(profile["skills"], ["Communication", "Facilitation", "Public Speaking"])
        self.assertNotIn("River Quill", json.dumps(profile))
        self.assertEqual(profile["work"][0]["dates"], "2019 - 2022")
        self.assertEqual(profile["education"][0]["dates"], "2014 - 2018")
        self.assertEqual(profile["education"][0]["source_lines"], [14, 15, 16])
        short = dna.build("Contact\nprofile@demo.invalid\nProject Manager\nPineford Bank\n2017 - 2019")
        self.assertEqual(short["work"][0]["title"], "Project Manager")
        self.assertEqual(short["work"][0]["company"], "Pineford Bank")

    def test_equivalent_organizations_are_not_transferable_skills(self):
        text = "Experience\nGlentide Analytics\nSystems Analyst\n2019-2024"
        self.assertFalse(dna.build(text)["transferable"])
        profile = dna.build("Experience\nScrum Master at Cloudfern Labs\n2021 - 2022")
        self.assertIn("Scrum Master", by_title(profile))
        self.assertEqual(profile["education"], [])


class SaveTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.profile = dna.build(EXPORT)

    def test_local_atomic_replacement_and_modes(self):
        path = dna.save(self.folder, self.profile)
        self.assertEqual(path, self.folder / "dna.json")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), self.profile)
        path.chmod(0o644)
        other = dna.build("Skills: Marqueterie, Ébénisterie")
        self.assertEqual(dna.save(self.folder, other), path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), other)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(list(self.folder.iterdir()), [path])

    def test_failures_leave_the_last_good_snapshot(self):
        path = dna.save(self.folder, self.profile)
        for name in ("fsync", "replace"):
            with patch.object(os, name, side_effect=OSError("unwritable")), self.assertRaises(OSError):
                dna.save(self.folder, dna.build("Chef"))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), self.profile)
            self.assertEqual(list(self.folder.iterdir()), [path])
        with self.assertRaises((ValueError, OSError)):
            dna.save(self.folder / "missing", self.profile)
        self.assertFalse((self.folder / "missing").exists())

    def test_hard_link_inserted_during_write_is_not_replaced(self):
        elsewhere = self.folder / "original"
        elsewhere.write_bytes(b"unrelated")
        path = self.folder / "dna.json"
        sync = os.fsync

        def link_before_rename(fd):
            os.link(elsewhere, path)
            sync(fd)

        with patch.object(os, "fsync", side_effect=link_before_rename), self.assertRaises((ValueError, OSError)):
            dna.save(self.folder, self.profile)
        self.assertTrue(path.samefile(elsewhere))
        self.assertEqual(path.read_bytes(), b"unrelated")
        self.assertEqual(set(self.folder.iterdir()), {elsewhere, path})

    def test_refuse_linked_file_directory_and_ancestor(self):
        real = self.folder / "owned"
        real.mkdir(mode=0o700)
        nested = real / "nested"
        nested.mkdir(mode=0o700)
        link = self.folder / "alias"
        try:
            link.symlink_to(real, target_is_directory=True)
        except OSError as exc:
            if os.name == "nt":
                self.skipTest(f"Symlinks unavailable on this Windows host. {exc}")  # check-tests: allow no Windows symlink capability
            raise
        target = real / "untouched"
        target.write_text("original", encoding="utf-8")
        (real / "dna.json").symlink_to(target)
        for path in (link / "nested", link, real):
            with self.assertRaises((ValueError, OSError)):
                dna.save(path, self.profile)
        self.assertEqual(target.read_text(encoding="utf-8"), "original")
        self.assertTrue((real / "dna.json").is_symlink())
        self.assertEqual(list(nested.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "Uses POSIX directory descriptors")  # check-tests: allow POSIX descriptor API only
    def test_directory_swap_during_write_cannot_publish_elsewhere(self):
        folder = self.folder / "profile"
        folder.mkdir(mode=0o700)
        moved = self.folder / "moved"
        elsewhere = self.folder / "elsewhere"
        elsewhere.mkdir(mode=0o700)
        sync = os.fsync

        def swap(fd):
            folder.rename(moved)
            folder.symlink_to(elsewhere, target_is_directory=True)
            sync(fd)

        with patch.object(os, "fsync", side_effect=swap), self.assertRaises((ValueError, OSError)):
            dna.save(folder, self.profile)
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertEqual(list(moved.iterdir()), [])
