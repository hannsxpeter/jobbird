"""Fictional, in-memory tests for the editable resume and its private preview."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from jobhawk import ats, cv, resume


NAME = "Robin Fiction"
WORK = ("Robin Fiction\n\nProfessional Experience\n"
        "Advisor | Red Orchard | 2024 to present\n"
        "- Handled requests.\n- Built SQL reports.\n- Used Excel for stock checks.\n"
        "Assistant | Blue Orchard | 2021 to 2023\n"
        "- Filed records.\n- Used SQL to track orders.\n"
        "Education\nExample School")


def both_versions(text):
    """Exercise the same operation on source text and an unmodified saved draft."""
    document, _ = cv.build(text)
    return text, json.loads(json.dumps(document))


class ResumeTests(unittest.TestCase):
    def test_inline_labels_cannot_detach_job_or_project_details(self):
        for heading, role, detail, first in (
                ("Experience", "Analyst | Example Supply | 2024", "Tools: SQL, Excel", "skills"),
                ("Experience", "Sample Group, Lead Analyst", "Projects: Dispatch review", "projects"),
                ("Projects", "Dispatch review", "Technologies: SQL", "skills"),
                ("Volunteer Experience", "Clerk at Example Depot", "Training: Records", "education")):
            rows = [NAME, heading, role, detail, "- Built reconciliation reports.", "References", "Available"]
            for source in both_versions("\n".join(rows)):
                with self.subTest(heading=heading, first=first, saved=isinstance(source, dict)):
                    document, report = cv.build(source, "SQL", first=first, tailor=True)
                    self.assertEqual(cv.lines(document), rows)
                    self.assertEqual(document["sections"][0], {"heading": heading, "lines": rows[2:5]})
                    self.assertEqual(report["source_lines"], list(range(1, 8)))
                    self.assertIsNone(report["section_move"])
                    self.assertEqual(report["moves"], [])

    def test_real_skills_section_can_move_while_role_local_tools_stay_put(self):
        for detail in ("Tools: SQL, Excel", "**Technical Skills:** SQL, Excel"):
            source = "\n".join([NAME, "Experience", "Analyst | Example Supply", "- Filed reports.",
                                detail, "- Prepared orders.", "- Used SQL to reconcile deliveries.",
                                "## Skills", "Bookkeeping", "Education", "Example College"])
            for version in both_versions(source):
                with self.subTest(saved=isinstance(version, dict)):
                    doc, report = cv.build(version, "SQL", first="skills", tailor=True)
                    self.assertEqual(report["section_order"], ["Skills", "Experience", "Education"])
                    self.assertEqual(report["section_move"], {"section": "Skills", "source_line": 8, "to_line": 2})
                    self.assertEqual(report["source_lines"], [1, 8, 9, 2, 3, 4, 5, 7, 6, 10, 11])
                    self.assertEqual(doc["sections"][0], {"heading": "Skills", "lines": ["Bookkeeping"]})
                    self.assertEqual(doc["sections"][1]["lines"], [
                        "Analyst | Example Supply", "- Filed reports.", "Tools: SQL, Excel"
                        if detail.startswith("Tools") else "Technical Skills: SQL, Excel",
                        "- Used SQL to reconcile deliveries.", "- Prepared orders."])
                    self.assertEqual(report["terms"], [{"term": "SQL", "mentions": [5, 7], "examples": [7]}])

    def test_role_context_survives_spacing_and_multiple_inline_labels(self):
        rows = [NAME, "Experience", "Clerk at North Depot", "Tools: SQL", "Project: Orders",
                "- Checked shipments.", "Analyst at South Depot", "- Reviewed payments."]
        text = "\n".join(rows).replace("Depot\nTools", "Depot\n\nTools")
        for source in both_versions(text):
            for target in ("skills", "projects"):
                with self.subTest(saved=isinstance(source, dict), first=target):
                    document, report = cv.build(source, first=target)
                    self.assertEqual(cv.lines(document), rows)
                    self.assertEqual(report["section_order"], ["Experience"])
                    self.assertIsNone(report["section_move"])

    def test_excerpt_starting_with_experience_keeps_entry_together(self):
        rows = ["Experience", "Analyst | Example Supply | 2024", "Tools: SQL, Excel",
                "- Built reconciliation reports.", "Education", "Example College"]
        for source in both_versions("\n".join(rows)):
            with self.subTest(saved=isinstance(source, dict)):
                document, report = cv.build(source, first="education")
                self.assertEqual(cv.lines(document), rows)
                self.assertIsNone(report["section_move"])

    def test_prior_split_editable_sections_cannot_move_apart(self):
        data = {"version": 1, "header": [NAME], "sections": [
            {"heading": "Education", "lines": ["Example College"]},
            {"heading": "Experience", "lines": ["Example Supply | Data Analyst | 2024"]},
            {"heading": "Tools", "lines": ["SQL, Excel", "- Built reconciliation reports."]}]}
        for target in ("experience", "skills"):
            with self.subTest(first=target):
                document, report = cv.build(deepcopy(data), first=target)
                self.assertEqual(document, data)
                self.assertIsNone(report["section_move"])
                self.assertIn("Review", " ".join(report["review"]))

    def test_reopened_v1_tools_after_an_accomplishment_stay_with_the_job(self):
        draft = {"version": 1, "header": [NAME], "sections": [
            {"heading": "Experience", "lines": ["Analyst | Example Supply", "- Filed reports."]},
            {"heading": "Tools", "lines": ["SQL, Excel", "- Prepared orders.",
                                           "- Used SQL to reconcile deliveries."]},
            {"heading": "Skills", "lines": ["Bookkeeping"]}]}
        document, report = cv.build(deepcopy(draft), first="skills")
        self.assertEqual(document, draft)
        self.assertEqual(report["source_lines"], list(range(1, 11)))
        self.assertIsNone(report["section_move"])
        self.assertIn("ambiguous", " ".join(report["review"]))

    def test_reopened_v1_intervening_details_protect_both_sides_of_a_split(self):
        for heading, target in (("Work History", "experience"), ("Selected Projects", "projects")):
            draft = {"version": 1, "header": [NAME], "sections": [
                {"heading": "Education", "lines": ["Example College"]},
                {"heading": heading, "lines": ["Dispatch review", "- Checked orders.", "Prepared weekly reports."]},
                {"heading": "Technologies", "lines": ["SQL", "- Reconciled missing orders."]}]}
            for first in (target, "skills"):
                with self.subTest(heading=heading, first=first):
                    document, report = cv.build(deepcopy(draft), first=first)
                    self.assertEqual(document, draft)
                    self.assertIsNone(report["section_move"])
                    self.assertIn("ambiguous", " ".join(report["review"]))

    def test_reopened_v1_independent_role_can_still_move(self):
        draft = {"version": 1, "header": [NAME], "sections": [
            {"heading": "Volunteer Experience", "lines": ["Garden", "- Sorted supplies."]},
            {"heading": "Experience", "lines": ["Analyst | Example Supply", "- Filed reports."]}]}
        document, report = cv.build(deepcopy(draft), first="experience")
        self.assertEqual(document, dict(draft, sections=draft["sections"][::-1]))
        self.assertEqual(report["section_move"], {"section": "Experience", "source_line": 5, "to_line": 2})

    def test_separate_skills_after_finished_entry_are_still_movable(self):
        for skills in ("Skills\nSQL, Excel", "Skills: SQL, Excel"):
            text = NAME + "\nExperience\nAnalyst at Example Supply\n- Checked invoices.\n\n" + skills
            for version in both_versions(text):
                with self.subTest(saved=isinstance(version, dict)):
                    document, report = cv.build(version, first="skills")
                    self.assertEqual(cv.lines(document), [NAME, "Skills", "SQL, Excel", "Experience",
                                                          "Analyst at Example Supply", "- Checked invoices."])
                    self.assertEqual(report["section_order"], ["Skills", "Experience"])

    def test_standalone_lists_after_completed_work_move_in_text_and_saved_drafts(self):
        work = {"heading": "Experience", "lines": ["Analyst | Example Supply", "- Used SQL."]}
        for heading, body, target in (
                ("Skills", ["- SQL", "- Excel"], "skills"),
                ("Technical Skills", ["Databases", "- SQL", "- PostgreSQL"], "skills"),
                ("Tools", ["- SQL", "- Excel"], "skills"),
                ("Projects", ["Garden", "- Built a small app."], "projects"),
                ("Education", ["Example College", "- Studied economics."], "education")):
            section = {"heading": heading, "lines": body}
            expected = {"version": 1, "header": [NAME], "sections": [section, work]}
            for gap in ("", "\n"):
                text = "\n".join([NAME, work["heading"], *work["lines"], gap + heading, *body])
                for source in both_versions(text):
                    saved = isinstance(source, dict)
                    with self.subTest(heading=heading, gap=bool(gap), saved=saved):
                        document, report = cv.build(source, first=target)
                        self.assertEqual(document, expected)
                        self.assertEqual(report["section_move"], {
                            "section": target.capitalize(), "source_line": 6 if gap and not saved else 5,
                            "to_line": 2})
                        self.assertNotIn("ambiguous", " ".join(report["review"]))

    def test_reopened_v1_mixed_skill_and_training_fields_keep_accomplishments_attached(self):
        for heading, detail, target in (("Technical Skills", "SQL, Excel", "skills"),
                                        ("Training", "Dispatch records", "education")):
            draft = {"version": 1, "header": [NAME], "sections": [
                {"heading": "Experience", "lines": ["Clerk | Example Depot", "- Filed receipts."]},
                {"heading": heading, "lines": [detail, "- Checked shipping records."]}]}
            with self.subTest(heading=heading):
                document, report = cv.build(deepcopy(draft), first=target)
                self.assertEqual(document, draft)
                self.assertIsNone(report["section_move"])
                self.assertIn("ambiguous", " ".join(report["review"]))

    def test_reopened_v1_mixed_skills_require_clear_list_items(self):
        work = {"heading": "Experience", "lines": ["Clerk | Example Depot", "- Filed receipts."]}
        for items in (["SQL, Excel", "- Independently checked 300 shipping records per week."],
                      ["SQL, Excel", "- Excel", "- SQL for weekly shipment reviews"],
                      ["SQL, Excel", "- SQL, Excel", "- Recounts"],
                      ["SQL, Excel", "- SQL", "for weekly shipment reviews"],
                      ["Weekly records checked using", "- SQL", "- Excel"]):
            draft = {"version": 1, "header": [NAME], "sections": [
                work, {"heading": "Technical Skills", "lines": items}]}
            with self.subTest(items=items):
                document, report = cv.build(deepcopy(draft), first="skills")
                self.assertEqual(document, draft)
                self.assertIsNone(report["section_move"])
                self.assertIn("ambiguous", " ".join(report["review"]))

        skills = {"heading": "Technical Skills", "lines": ["Databases", "- SQL, PostgreSQL", "- Power BI"]}
        draft = {"version": 1, "header": [NAME], "sections": [work, skills]}
        document, report = cv.build(deepcopy(draft), first="skills")
        self.assertEqual(document, dict(draft, sections=[skills, work]))
        self.assertEqual(report["section_move"], {"section": "Skills", "source_line": 5, "to_line": 2})

    def test_bulleted_employer_qualified_titles_freeze_the_whole_list(self):
        titles = ("Lead Analyst, Paperkite", "Lead SQL Analyst at Paperkite", "Support Engineer @ Paperkite",
                  "Lead Analyst (Paperkite)", "Lead Analyst: Paperkite", "Lead Analyst - Paperkite",
                  "Lead Analyst / Paperkite", "Lead Analyst \u00b7 Paperkite", "Lead Analyst; Paperkite",
                  "Lead Analyst \u2013 Paperkite", "Design Lead [Paperkite]", "Lead Analyst@Paperkite",
                  "Build House, Lead Analyst (Contract)", "Support Group / Lead SQL Analyst / Paperkite")
        for index, title in enumerate(titles + ("Lead Analyst with Paperkite", "Lead Analyst for Example Group",
                                                 "Support Group: Lead Analyst.")):
            rows = [NAME, "Experience", "Clerk | Example Supply", "- Filed records.", "- " + title,
                    "- Used SQL for reconciliation."]
            for source in both_versions("\n".join(rows)):
                with self.subTest(case=index, saved=isinstance(source, dict)):
                    document, report = cv.build(source, "SQL", tailor=True)
                    self.assertEqual(cv.lines(document), rows)
                    self.assertEqual(report["source_lines"], [1, 2, 3, 4, 5, 6])
                    self.assertEqual(report["moves"], [])
                    self.assertEqual(report["terms"][0]["examples"], [6])
                    self.assertIn("ambiguous", " ".join(report["review"]))

    def test_dates_and_separators_cannot_prove_a_new_role_after_a_wrap(self):
        for ending, continuation in (
                ("for", "North America in 2024."), ("covering", "North America in 2024."),
                ("covering", "2024"), ("covering", "March 2024"), ("covering", "East | West"),
                ("covering", "North Division | 2024"), ("for", "Store Manager, Example Supply"),
                ("covering", "North America in 2024 for the sales manager"),
                ("covering", "  Sales Manager | 2024")):
            rows = [NAME, "Experience", "Clerk | Example Supply", "- Filed invoices.",
                    "- Built SQL dashboards " + ending, continuation]
            for source in both_versions("\n".join(rows)):
                with self.subTest(continuation=continuation, saved=isinstance(source, dict)):
                    document, report = cv.build(source, "SQL", tailor=True)
                    self.assertEqual(cv.lines(document), rows)
                    self.assertEqual(report["moves"], [])
                    self.assertIn("ambiguous", " ".join(report["review"]))

    def test_clear_unbulleted_jobs_allow_independent_promotions(self):
        for title in ("Lead Analyst, Paperkite", "Paperkite, Lead Analyst", "Lead Analyst at Paperkite",
                      "Paperkite - Lead Analyst", "Clerk (North Depot)", "Assistant | North Depot | 2024"):
            rows = [NAME, "Experience", "Clerk | Example Supply", "- Filed invoices.",
                    "- Checked invoices using Excel.", title, "- Sorted records.", "- Used SQL for orders."]
            for source in both_versions("\n".join(rows)):
                with self.subTest(title=title, saved=isinstance(source, dict)):
                    document, report = cv.build(source, "SQL and Excel", tailor=True)
                    order = [1, 2, 3, 5, 4, 6, 8, 7]
                    self.assertEqual(cv.lines(document), [rows[i - 1] for i in order])
                    self.assertEqual(report["source_lines"], order)
                    self.assertEqual(report["terms"], [
                        {"term": "SQL", "mentions": [8], "examples": [8]},
                        {"term": "Excel", "mentions": [5], "examples": [5]}])
                    self.assertNotIn("ambiguous", " ".join(report["review"]))

    def test_demo_actions_keep_clear_groups_eligible_for_tailoring(self):
        header = [NAME, "Experience", "Dispatcher | Example Depot"]
        checked = "- Checked 300 invoices each month and flagged duplicate charges."
        compared = "- Compared 500 sample orders with shipping records and found 14 missing deliveries."
        mapped = "- Mapped warehouse routes in Excel."
        sql = "- Built SQL checks that caught missing dispatch records before month end."
        for group, target in (([checked, compared, mapped], "Excel"), ([checked, compared, sql], "SQL")):
            with self.subTest(target=target):
                source = "\n".join(header + group)
                plain, preview = cv.build(source, target)
                self.assertEqual(cv.lines(plain), header + group)
                self.assertNotIn("ambiguous", " ".join(preview["review"]))
                document, report = cv.build(source, target, tailor=True)
                self.assertEqual(cv.lines(document), header + [group[2], checked, compared])
                self.assertEqual(report["moves"], [
                    {"source_line": 6, "to_line": 4, "terms": [target], "shared_duty": False}])
                self.assertNotIn("ambiguous", " ".join(report["review"]))

    def test_audit_service_operations_and_clinical_actions(self):
        for tasks, target in (
                (["Audited vendor invoices.", "Verified payments.", "Reconciled accounts.",
                  "Compared purchase orders using Excel."], "Excel"),
                (["Greeted visitors.", "Responded to calls.", "Escalated urgent requests.",
                  "Logged tickets in Zendesk."], "Zendesk"),
                (["Picked orders.", "Packed parcels.", "Dispatched shipments.",
                  "Checked inventory using SQL."], "SQL"),
                (["Triaged patients.", "Administered medications.", "Assessed symptoms.",
                  "Documented patient care."], "patient care")):
            with self.subTest(target=target):
                bullets = ["- " + task for task in tasks]
                text = "\n".join([NAME, "Experience", "Team member"] + bullets)
                document, report = cv.build(text, target, tailor=True)
                self.assertEqual(document["sections"][0]["lines"],
                                 ["Team member", bullets[-1], *bullets[:-1]])
                self.assertEqual(report["terms"], [{"term": target, "mentions": [7], "examples": [7]}])
                self.assertNotIn("ambiguous", " ".join(report["review"]))

    def test_plans_and_training_are_mentions_only(self):
        for claim in ("Plan to use SQL.", "Planned to learn SQL.", "Planning to study SQL.",
                      "Training in SQL.", "Trained on SQL.", "Trained to use SQL.",
                      "Completed introductory SQL training.", "Completed SQL training.",
                      "Attended SQL workshops."):
            with self.subTest(claim=claim):
                source = NAME + "\nExperience\nClerk\n- Filed records.\n- " + claim
                document, report = cv.build(source, "SQL", tailor=True)
                self.assertEqual(cv.lines(document), source.splitlines())
                self.assertEqual(report["moves"], [])
                self.assertEqual(report["terms"], [{"term": "SQL", "mentions": [5], "examples": []}])

    def test_common_actions_still_respect_unknown_or_ordered_lines(self):
        for middle in ("Checked orders in 2021.", "Checked orders before sorting parcels.",
                       "Dispatch Manager", "Store opening duties", "Compared lists:", "Later checked stock."):
            with self.subTest(middle=middle):
                source = NAME + "\nExperience\nClerk\n- Filed records.\n- " + middle + "\n- Used SQL."
                document, report = cv.build(source, "SQL", tailor=True)
                self.assertEqual(cv.lines(document), source.splitlines())
                self.assertEqual(report["moves"], [])
                self.assertIn("ambiguous", " ".join(report["review"]))

    def test_multi_role_stable_order_and_original_line_map(self):
        posting = "SQL and Excel for UnseenEmployer. Python preferred."
        plain, preview = cv.build(WORK, posting)
        original = WORK.splitlines()
        self.assertEqual(cv.lines(plain), [line for line in original if line])
        self.assertEqual(preview["moves"], [])
        document, report = cv.build(WORK, posting, tailor=True, style="compact")
        order = [1, 3, 4, 6, 7, 5, 8, 10, 9, 11, 12]
        self.assertEqual(cv.lines(document), [original[i - 1] for i in order])
        self.assertEqual(report["source_lines"], order)
        self.assertEqual(report["moves"], [
            {"source_line": 6, "to_line": 4, "terms": ["SQL"], "shared_duty": False},
            {"source_line": 7, "to_line": 5, "terms": ["Excel"], "shared_duty": False},
            {"source_line": 10, "to_line": 8, "terms": ["SQL"], "shared_duty": False},
        ])
        self.assertEqual(report["terms"], [
            {"term": "SQL", "mentions": [6, 10], "examples": [6, 10]},
            {"term": "Excel", "mentions": [7], "examples": [7]},
            {"term": "Python", "mentions": [], "examples": []},
        ])
        self.assertEqual(report["section_order"], ["Experience", "Education"])
        self.assertEqual((report["mode"], report["errors"], report["style"]), ("resume", [], "compact"))
        self.assertEqual(report["ats"], ats.assess("\n".join(cv.lines(document)), posting))
        self.assertEqual(report["source_ats"], ats.assess(WORK, posting))
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.assertEqual(cv.build(document, posting, tailor=True)[0], document)

    def test_docx_like_text_preserves_dates_unfamiliar_content_and_checks_original_only(self):
        source = ("\nRobin Fiction\r\nAssistant\t| 2018 - 2021\r\n\r\nEmployment History\n"
                  "Kitchen helper, 2018 - 2021\nHelped with food preparation.\n"
                  "Something else\nEducation & Training\nLocal school")
        file = {"name": "PrivateFile.txt", "buffer": source.encode()}
        posting = "Food preparation"
        document, report = cv.build(source, posting, attachment=file)
        self.assertEqual(document, {
            "version": 1, "header": [NAME, "Assistant | 2018 - 2021"],
            "sections": [
                {"heading": "Employment History", "lines": [
                    "Kitchen helper, 2018 - 2021", "Helped with food preparation.", "Something else"]},
                {"heading": "Education & Training", "lines": ["Local school"]},
            ]})
        self.assertEqual(report["source_lines"], [2, 3, 5, 6, 7, 8, 9, 10])
        self.assertEqual(report["terms"], [{"term": "food preparation", "mentions": [7], "examples": [7]}])
        self.assertEqual(report["source_ats"], ats.assess(source, posting, attachment=file))
        self.assertEqual(report["ats"], ats.assess("\n".join(cv.lines(document)), posting))
        self.assertNotIn("PrivateFile", json.dumps(report))
        self.assertTrue(report["review_required"])

    def test_markdown_aliases_duplicate_sections_and_explicit_first(self):
        source = ("# Robin Fiction\n## About\nOrchard worker\n**Professional History**\n"
                  "### Assistant | 2023\n* Filed reports.\n## Community Outreach\nGarden\n"
                  "**Skills & Tools:** Excel\n__Skills__\nSQL\n## Selected Projects\nToolbox")
        document, report = cv.build(source, first="skills")
        self.assertEqual(document, {"version": 1, "header": [NAME], "sections": [
            {"heading": "About", "lines": ["Orchard worker"]},
            {"heading": "Skills & Tools", "lines": ["Excel"]},
            {"heading": "Professional History", "lines": ["Assistant | 2023", "* Filed reports."]},
            {"heading": "Community Outreach", "lines": ["Garden"]},
            {"heading": "Skills", "lines": ["SQL"]},
            {"heading": "Selected Projects", "lines": ["Toolbox"]},
        ]})
        self.assertEqual(report["section_order"],
                         ["Summary", "Skills", "Experience", "Custom", "Skills", "Projects"])
        self.assertEqual(report["source_lines"], [1, 2, 3, 9, 9, 4, 5, 6, 7, 8, 10, 11, 12, 13])
        self.assertEqual(report["section_move"], {"section": "Skills", "source_line": 9, "to_line": 4})
        self.assertTrue(report["review_required"])
        self.assertNotIn("Community Outreach", json.dumps(report))
        self.assertEqual(cv.build(document)[0], document)

    def test_all_ats_aliases_and_first_choices(self):
        for name, aliases in ats._SECTIONS.items():
            for alias in aliases:
                with self.subTest(alias=alias):
                    source = f"{NAME}\n## Projects\nShed\n{alias.upper()}:\nExample"
                    doc, report = cv.build(source, first=name.lower())
                    self.assertEqual(report["section_order"], [name, "Projects"])
                    self.assertEqual(cv.lines(doc), [NAME, alias.upper(), "Example", "Projects", "Shed"])

    def test_custom_bold_markdown_and_bullet_which_looks_like_a_heading(self):
        text = "# Robin Fiction\n**Community Garden**\n* Work\n* Skills: pruning\n## Skills\nHand tools"
        document, report = cv.build(text, first="education")
        self.assertEqual(document["sections"], [
            {"heading": "Community Garden", "lines": ["* Work", "* Skills: pruning"]},
            {"heading": "Skills", "lines": ["Hand tools"]},
        ])
        self.assertIsNone(report["section_move"])
        self.assertIn("absent", " ".join(cv.describe(report)))

    def test_wrapped_dates_and_action_like_titles_are_not_examples_to_move(self):
        for suffix in ("\n  for clients in 2023", "\nfor the store manager", "\n  for service | sales",
                       "\n  For clients in 2023"):
            source = NAME + "\nExperience\nClerk\n- Filed records.\n- Built SQL tools" + suffix
            document, report = cv.build(source, "SQL", tailor=True)
            self.assertEqual(document, cv.build(source)[0])
            self.assertIn("ambiguous", " ".join(report["review"]))
        source = NAME + "\nExperience\n- Lead Python Developer\n- Used SQL."
        document, report = cv.build(source, "Python and SQL", tailor=True)
        self.assertEqual(report["terms"][0], {"term": "Python", "mentions": [3], "examples": []})
        self.assertEqual(cv.lines(document), source.splitlines())

    def test_sublist_indent_survives_editing_and_second_review(self):
        source = NAME + "\nProjects\nGarden\n- Filed receipts.\n  - Used SQL."
        document, _ = cv.build(source)
        self.assertEqual(cv.lines(document), source.splitlines())
        self.assertEqual(cv.build(document, "SQL", tailor=True)[0], document)

    def test_nested_tabs_become_spaces_and_keep_list_unsafe_on_reopen(self):
        source = NAME + "\nProjects\nGarden\n- Filed receipts.\n\t- Sorted mail.\n\t\t-\tUsed SQL."
        document, _ = cv.build(source)
        expected = ["Garden", "- Filed receipts.", "    - Sorted mail.", "        - Used SQL."]
        self.assertEqual(document["sections"][0]["lines"], expected)
        reopened, report = cv.build(json.loads(json.dumps(document)), "SQL", tailor=True)
        self.assertEqual(reopened, document)
        self.assertEqual(report["moves"], [])
        self.assertIn("ambiguous", " ".join(report["review"]))

    def test_markdown_name_stays_in_header_with_custom_headings(self):
        for prefix in ("", "# Curriculum Vitae\n"):
            with self.subTest(prefix=prefix):
                source = (prefix + "## **Robin Fiction**\nrobin@example.test\n"
                          "## Community Garden\nPlanting\n## Skills\nPruning")
                document, report = cv.build(source, first="skills")
                expected = (["Curriculum Vitae"] if prefix else []) + [NAME, "robin@example.test"]
                self.assertEqual(document["header"], expected)
                self.assertEqual(document["sections"], [
                    {"heading": "Skills", "lines": ["Pruning"]},
                    {"heading": "Community Garden", "lines": ["Planting"]}])
                self.assertEqual(cv.build(document)[0], document)
                self.assertNotRegex(json.dumps(report), "Robin|Community Garden")

    def test_editable_custom_source_is_copied_without_reparsing(self):
        data = {"version": 1, "header": [NAME, "Skills"], "sections": [
            {"heading": "Secret Center / Routes", "lines": ["Work", "Education", "1978 - 1987"]},
            {"heading": "Projects", "lines": ["Window box", "- Filed receipts.", "- Used SQL."]},
        ]}
        before = deepcopy(data)
        self.assertEqual(cv.build(data)[0], before)
        document, report = cv.build(data, "SQL", first="projects", tailor=True)
        self.assertEqual(document["sections"][0]["lines"], ["Window box", "- Used SQL.", "- Filed receipts."])
        self.assertEqual(report["source_lines"], [1, 2, 7, 8, 10, 9, 3, 4, 5, 6])
        self.assertEqual(report["section_order"], ["Projects", "Custom"])
        self.assertEqual(report["source_ats"], ats.assess("\n".join(cv.lines(before)), "SQL"))
        self.assertNotIn("Secret", json.dumps(report))
        document["header"].clear()
        document["sections"][1]["lines"].clear()
        self.assertEqual(data, before)

    def test_brief_non_technical_and_header_only(self):
        for source in ("  Potter  ", {"version": 1, "header": ["Potter"]}):
            document, report = cv.build(source)
            self.assertEqual(document, {"version": 1, "header": ["Potter"], "sections": []})
            self.assertEqual(report["section_order"], [])
            self.assertTrue(report["review_required"])
            self.assertIn("review", " ".join(cv.describe(report)).lower())

    def test_transferable_duties_without_shared_title_or_tool(self):
        source = "Robin Fiction\nExperience\nCamp cook\n- Filed invoices.\n- Trained volunteers in safety."
        document, report = cv.build(source, "Library assistant. Train volunteers.", tailor=True)
        self.assertEqual(cv.lines(document)[-2:], ["- Trained volunteers in safety.", "- Filed invoices."])
        self.assertEqual(report["terms"], [])
        self.assertEqual(report["moves"], [
            {"source_line": 5, "to_line": 4, "terms": [], "shared_duty": True}])
        self.assertNotIn("volunteers", json.dumps(report))

    def test_mentions_are_not_work_examples(self):
        for claim in ("No Python experience", "Never used Python", "I haven't used Python",
                      "Wish to use Python", "Learning Python", "Built reports without Python",
                      "Used Python in a course", "Built Python examples in a tutorial",
                      "Used Python in a training class", "Built a Python demo as a student exercise",
                      "Used tools but only observed Python", "Python", "Used Excel. Python",
                      "Built reports for Python Labs", "Used Python-free tools"):
            with self.subTest(claim=claim):
                source = f"{NAME}\nExperience\nClerk\n- Filed records.\n- {claim}\nSkills: Python"
                document, report = cv.build(source, "Python", tailor=True)
                self.assertEqual(report["terms"], [{"term": "Python", "mentions": [5, 6], "examples": []}])
                self.assertEqual(report["moves"], [])
                self.assertEqual(cv.lines(document)[3:5], ["- Filed records.", "- " + claim])
                self.assertEqual(report["questions"][0]["kind"], "proof")
                self.assertEqual(report["questions"][0]["term"], "Python")

    def test_disclaimer_and_waived_requirement_do_not_promote(self):
        source = NAME + "\nExperience\nClerk\n- Filed records.\n- Used SQL for reports."
        for text, job in ((source + "\nSummary\nNo experience with\nSQL.", "SQL"),
                          (source, "No SQL required.")):
            self.assertEqual(cv.build(text, job, tailor=True)[1]["moves"], [])

    def test_never_detach_wraps_sublists_roles_or_chronology(self):
        for group in ("- Filed papers.\n- Used SQL\n  for reports",
                      "- Filed papers.\n- Used SQL\nfor reports",
                      "- Filed papers.\n- Used SQL\n  - Led reporting.",
                      "- Filed papers.\n  - Used SQL\n  - Used Python.",
                      "- Filed papers.\n- Used SQL:\n* Daily reports",
                      "- Filed papers.\n* Used SQL.",
                      "- Filed papers.\n\n- Used SQL.",
                      "- Filed papers.\n- Analyst | 2022\n- Used SQL.",
                      "- Filed papers.\n- Store Manager\n- Used SQL.",
                      "- Filed papers in 2021.\n- Used SQL in 2022.",
                      "- Filed papers in January.\n- Used SQL in February.",
                      "- First filed papers.\n- Then used SQL.",
                      "- Filed papers.\ncontinued here\n- Sorted mail.\n- Used SQL."):
            with self.subTest(group=group):
                source = NAME + "\nExperience\nClerk\n" + group
                document, report = cv.build(source, "SQL", tailor=True)
                self.assertEqual(document, cv.build(source)[0])
                self.assertEqual(report["moves"], [])
                self.assertTrue(report["review_required"])

    def test_separate_lists_can_move_independently_and_other_sections_stay_put(self):
        source = ("Robin Fiction\nWork History\nClerk\n- Filed records.\n- Used SQL.\n\n"
                  "- Sorted mail.\n- Used SQL again.\nEducation\n- Filed records.\n- Used SQL.")
        document, report = cv.build(source, "SQL", tailor=True)
        self.assertEqual(report["source_lines"], [1, 2, 3, 5, 4, 8, 7, 9, 10, 11])
        self.assertEqual(cv.lines(document)[-2:], ["- Filed records.", "- Used SQL."])
        self.assertEqual(report["terms"], [{"term": "SQL", "mentions": [5, 8, 11], "examples": [5, 8]}])

    def test_saved_separator_survives_tailoring_and_reopening(self):
        a, b = "- Filed records.", "- Used SQL."
        c, d = "- Used Excel.", "- Built SQL reports."
        source = "\n".join([NAME, "", "Experience", "", "Clerk", "", a, b, "", "  ", c, d, "", ""])
        plain, _ = cv.build(source)
        expected = {"version": 1, "header": [NAME], "sections": [
            {"heading": "Experience", "lines": ["Clerk", a, b, "", c, d]}]}
        self.assertEqual(plain, expected)
        self.assertEqual(cv.lines(plain), [NAME, "Experience", "Clerk", a, b, c, d])
        edited = json.loads(json.dumps(plain))
        tailored, report = cv.build(edited, "SQL", tailor=True)
        self.assertEqual(edited, expected)
        self.assertEqual(tailored["sections"][0]["lines"], ["Clerk", b, a, "", d, c])
        self.assertEqual(report["source_lines"], [1, 2, 3, 5, 4, 8, 7])
        self.assertEqual(report["moves"], [
            {"source_line": 5, "to_line": 4, "terms": ["SQL"], "shared_duty": False},
            {"source_line": 8, "to_line": 6, "terms": ["SQL"], "shared_duty": False}])
        self.assertEqual(report["ats"], ats.assess("\n".join(cv.lines(tailored)), "SQL"))
        self.assertEqual(cv.build(source, "SQL", tailor=True)[0], tailored)
        second, _ = cv.build(json.loads(json.dumps(tailored)), "Excel", tailor=True)
        self.assertEqual(second["sections"][0]["lines"], ["Clerk", b, a, "", c, d])
        self.assertEqual(cv.lines(second), [NAME, "Experience", "Clerk", b, a, c, d])

    def test_ranking_inside_one_list_never_creates_a_separator(self):
        source = NAME + "\nProjects\nGarden\n- Filed receipts.\n- Sorted mail.\n- Used SQL.\n- Used Excel."
        first, _ = cv.build(source, "SQL", tailor=True)
        self.assertEqual(first["sections"][0]["lines"], [
            "Garden", "- Used SQL.", "- Filed receipts.", "- Sorted mail.", "- Used Excel."])
        second, _ = cv.build(json.loads(json.dumps(first)), "Excel", tailor=True)
        self.assertEqual(second["sections"][0]["lines"], [
            "Garden", "- Used Excel.", "- Used SQL.", "- Filed receipts.", "- Sorted mail."])

    def test_prioritized_questions_use_original_lines_and_only_supported_details(self):
        source = NAME + "\nProjects\nGarden\n- Responsible for things\n- Trained helpers\n- Used SQL for records."
        _, report = cv.build(source, "SQL and Python", tailor=True)
        questions = report["questions"]
        self.assertEqual([(q["kind"], q["source_line"]) for q in questions],
                         [("proof", None), ("action", 4), ("scope", 5), ("outcome", 6)])
        self.assertEqual(questions[0]["term"], "Python")
        for question in questions:
            self.assertIn("?", question["question"])
            self.assertNotRegex(question["question"], r"\d")

    def test_report_and_description_do_not_repeat_private_values(self):
        source = ("# Robin Fiction\npython@private.test | +1 (202) 555-0100\n"
                  "## Hidden Orchard\n[Site](https://private.test/react)\n"
                  "## Experience\nClerk\n- Filed papers.\n- Built SQL reports.")
        job = "SecretOpening SQL Python React https://hidden.test/java"
        document, report = cv.build(source, job, tailor=True)
        self.assertNotIn("SecretOpening", json.dumps(document))
        self.assertEqual(report["terms"], [
            {"term": "SQL", "mentions": [8], "examples": [8]},
            {"term": "Python", "mentions": [], "examples": []},
            {"term": "React", "mentions": [], "examples": []}])
        output = cv.describe(report)
        self.assertIn("SQL", " ".join(output))
        self.assertIn("8", " ".join(output))
        self.assertNotRegex(json.dumps([report, output]), r"Robin|Orchard|Secret|private|555-|Clerk|https|papers")
        report["questions"][0]["question"] = "Private"
        report["ats"]["fixes"].append("Private")
        report["section_order"].append("Private")
        report["terms"][0]["term"] = "Private"
        self.assertNotIn("Private", " ".join(cv.describe(report)))

    def test_deterministic_body_version_excludes_contacts_and_input_path(self):
        def version(text, path):
            file = {"name": path, "buffer": text.encode()}
            return cv.build(text, attachment=file)[1]["content_version"]

        first = NAME + "\nfirst@fiction.test\nExperience\nFiled records."
        other = first.replace("first", "other").replace(NAME, "Example Name")
        self.assertEqual(version(first, "A.txt"), version(other, "B.txt"))
        self.assertNotEqual(version(first, "A.txt"), version(first + " Trained staff.", "A.txt"))

    def test_invalid_options_and_sources_fail_privately_before_assessment(self):
        data = {"version": 1, "header": [NAME]}
        for source in (None, 12, [], True, "", " ", "\x00Secret", "Secret\ud800", "!!!", {},
                       {"header": [NAME]}, dict(data, version=True), dict(data, version=1.0),
                       dict(data, header=[]), dict(data, header=[" ", NAME]), dict(data, header=NAME),
                       dict(data, header=["Secret\rline"]), dict(data, Secret="bad"),
                       dict(data, sections=None), dict(data, sections=[{}]),
                       dict(data, sections=[{"heading": "", "lines": []}]),
                       dict(data, sections=[{"heading": "Secret\u2028Title", "lines": []}]),
                       dict(data, sections=[{"heading": "Secret", "lines": ["X\nY"]}]),
                       dict(data, sections=[{"heading": "Secret", "lines": "text"}]),
                       dict(data, sections=[{"heading": "Secret", "lines": [None]}]),
                       dict(data, sections=[{"heading": "Secret", "lines": [], "order": 2}])):
            with patch.object(ats, "assess") as check:
                with self.assertRaises(ValueError) as error:
                    cv.build(source)
                self.assertNotIn("Secret", str(error.exception))
                check.assert_not_called()
        for options in ({"style": "Secret"}, {"first": "summary"}, {"style": []}, {"first": {}},
                        {"tailor": 1}, {"tailor": True}, {"tailor": True, "job_text": " "},
                        {"job_text": None}, {"job_text": "x\x00Secret"}, {"attachment": "Secret"}):
            with self.assertRaises(ValueError) as error:
                cv.build(NAME, **options)
            self.assertNotIn("Secret", str(error.exception))

    def test_processing_limits_include_total_editable_input_and_bounded_work(self):
        header = {"version": 1, "header": [NAME]}
        for source, job in (("X" * (resume._MAX_TEXT + 1), ""), (NAME, "x" * 100001),
                            ("x\n" * 4097, ""), ("x" * 4097, ""),
                            (dict(header, header=["x"] * 4097), ""),
                            (dict(header, header=["x" * 4096] * 65), ""),
                            (dict(header, sections=[{"heading": "Awards", "lines": []}] * 129), "")):
            with patch.object(ats, "assess") as check:
                with self.assertRaises(ValueError):
                    cv.build(source, job)
                check.assert_not_called()
        posting = ", ".join(resume._SKILL.values())
        source = NAME + "\nExperience\nAnalyst\n" + "- Built SQL reports.\n" * 512
        with patch.object(resume, "skill_terms", wraps=resume.skill_terms) as scan:
            _, report = cv.build(source, posting, tailor=True)
        self.assertLessEqual(scan.call_count, 2 * 515 + 8)
        self.assertEqual(next(t for t in report["terms"] if t["term"] == "SQL")["examples"],
                         list(range(4, 516)))
        self.assertLessEqual(len(report["questions"]), report["limits"]["questions"])
