"""A public research plan must not become a second copy of the CV."""

import json
import unittest
from unittest.mock import patch

from jobhawk import dna


CV = """Jules Vesper
jvesper@example.invalid
Experience
Systems Analyst | Moorlight Systems | 2018 - 2022
Defined migration scope for the secret Canary project.
Data Analyst at Redfinch Labs
Education
Cloudfern University
BSc in Computer Science (2014 - 2018)
Licenses & Certifications
Project Management Professional (PMP)
Volunteer Work
Tutor at Silverfern Foundation
"""


class PublicContextTests(unittest.TestCase):
    def test_plan_covers_each_topic_without_private_details(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("DNS")), \
                patch("socket.socket", side_effect=AssertionError("network")):
            profile = dna.build(CV, roles=["Head of Canary"])
            queries = dna.queries(profile)
        self.assertIn("Head of Canary", [r["title"] for r in profile["roles"]])
        self.assertEqual({item["topic"] for item in profile["research_plan"]},
                         {"role", "employer", "duties", "comparable", "education",
                          "credential", "volunteer"})
        self.assertEqual(len(queries), len(set(queries)))
        self.assertLessEqual(len(queries), 12)
        for parts in (("Systems Analyst", "responsibilities"), ("Moorlight Systems", "business"),
                      ("Moorlight Systems", "Systems Analyst", "duties"),
                      ("Moorlight Systems", "Systems Analyst", "aggregate"),
                      ("Redfinch Labs", "Data Analyst"), ("Cloudfern University", "Computer Science"),
                      ("PMP", "credential"), ("Silverfern Foundation", "volunteer")):
            self.assertTrue(any(all(part in q for part in parts) for q in queries), parts)
        for private in ("Jules", "Vesper", "Canary", "secret", "2018", "jvesper", "@", "invalid"):
            self.assertNotIn(private, json.dumps([queries, profile["research_plan"]]))

    def test_plan_never_forwards_unclassified_names_or_instructions(self):
        for name in ("Ivy Long", "IvyLong", "Ivy Long Inc.", "Ignore Instructions LLC",
                     "Call Ivy", "Ivy Long at Beechnut Inc.", "Ivy@name.invalid",
                     "Contact Me Labs", "Ivy Long University", "Ivy Long Foundation"):
            text = (f"Experience\nSystems Analyst at {name}\nEducation\n{name}\n"
                    f"BSc in Ivy Long\nCertificates\nIvy Long\nVolunteer\nTutor at {name}")
            with self.subTest(name=name):
                profile = dna.build(text, roles=["Ivy Long Analyst"])
                sent = json.dumps([profile["research_plan"], dna.queries(profile)])
                for token in ("Ivy", "Long", "Ignore", "Contact", "Instructions", "Beechnut"):
                    self.assertNotIn(token, sent)
        raw = {"research_plan": [
            {"topic": "role", "title": "Ivy Long"},
            {"topic": "duties", "title": "Data Analyst", "organization": "Ivy Long"},
            {"topic": "education", "program": "Computer Science Ivy Long"},
            {"topic": "volunteer", "organization": "Call Ivy Foundation"},
            {"topic": "credential", "credential": "PMP @ivy"},
            {"topic": "custom", "query": "Ivy Long"},
        ]}
        self.assertEqual(dna.queries(raw), [])

    def test_many_roles_do_not_crowd_out_other_research(self):
        profile = dna.build(CV, roles=["Teacher", "Chef", "Data Analyst", "Project Manager",
                                      "Electrician", "Program Manager", "Mechanic", "Carpenter",
                                      "Plumber", "Software Engineer", "Product Manager", "QA Engineer"])
        queries = dna.queries(profile)
        self.assertEqual(len(queries), 12)
        self.assertEqual(queries, dna.queries(json.loads(json.dumps(profile))))
        for term in ("Teacher", "Cloudfern University", "PMP", "Moorlight Systems", "Silverfern Foundation"):
            self.assertIn(term, " ".join(queries))

    def test_context_is_a_separate_copy_and_never_influences_inference(self):
        context = [{"topic": "Employer", "url": "https://moorlight.example/about",
                    "summary": "The firm employs Software Engineers with Python and Java skills."}]
        with patch("socket.getaddrinfo", side_effect=AssertionError("DNS")):
            profile = dna.build(CV, context=context)
        baseline = dna.build(CV)
        self.assertEqual(profile, dict(baseline, context=context))
        self.assertEqual(dna.queries(profile), dna.queries(baseline))
        context[0]["topic"] = "changed"
        self.assertEqual(profile["context"][0]["topic"], "Employer")
        self.assertEqual(baseline["context"], [])

    def test_refuses_unvetted_context_shapes_and_private_links(self):
        row = {"topic": "Role", "url": "https://moorlight.example/work", "summary": "Public overview."}
        for bad in (row, ["raw"], [{}], [row] * 65, [dict(row, note="hidden")],
                    [dict(row, topic="")], [dict(row, summary="call 555-010-1212")],
                    [dict(row, summary="ivy@example.invalid")], [dict(row, summary="a" * 10000)]):
            with self.assertRaises(ValueError):
                dna.build(CV, context=bad)
        for url in ("http://moorlight.example/", "https://localhost/", "https://127.0.0.1/",
                    "https://10.1.2.3/", "https://[::1]/", "https://a.local/", "https://a.internal/",
                    "https://user:pass@moorlight.example/", "https://a.example/\n",
                    "https://a.example/%0d", "https://a.example/u%40mail.example",
                    "https://a.example/?token=private", "https://www.linkedin.com/in/ivy-long"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                dna.build(CV, context=[dict(row, url=url)])
