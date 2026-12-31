"""Synthetic public index results. No LinkedIn or index access."""

import datetime
import unittest
from unittest.mock import patch

from jobhawk.signals import assess, disqualified_url


TODAY = datetime.date(2026, 5, 1)
ROLE = "Data Analyst"
LINKEDIN = "https://www.linkedin.com"
JOB = {"url": "https://ca.linkedin.com/jobs/view/analyst-at-example-42?trk=x",
       "title": "Example hiring Senior BI Analyst in Ottawa | LinkedIn",
       "snippet": "Use SQL and Tableau.", "published": "2026-04-01T20:30:12.123Z"}
POST = {"url": "https://linkedin.com/posts/example_hiring-activity-12345-AbC?trk=x",
        "title": "Example on LinkedIn: We\u2019re hiring!",
        "snippet": "Hiring two data analysts. SQL required.", "published": "N/A"}


class SignalTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected request")))

    def test_job_uses_heading_and_preserves_skill_text(self):
        self.assertEqual(assess(JOB, ROLE, "job", today=TODAY), {
            "url": LINKEDIN + "/jobs/view/42/", "kind": "job",
            "headline": "Senior BI Analyst at Example in Ottawa",
            "published": "2026-04-01", "text": JOB["title"] + " " + JOB["snippet"],
        })
        for heading in ("", "Product Manager", "Metadata Analyst", "Data Analystics",
                        "Data Analysts_2", "Data", "Data Analyst\u00e9"):
            with self.subTest(heading=heading):
                row = dict(JOB, title=heading, snippet="Analyst team with a Data Analyst.")
                self.assertIsNone(assess(row, ROLE, "job", today=TODAY))

    def test_standard_job_headlines_use_only_structured_title_fields(self):
        for heading, expected in [
            ("Example Works hiring Senior Data Analyst in Ottawa, Ontario, Canada | LinkedIn",
             "Senior Data Analyst at Example Works in Ottawa, Ontario, Canada"),
            ("Example Works hiring Data Analyst | LinkedIn", "Data Analyst at Example Works"),
            ("Example Works hiring Data Analyst", "Data Analyst at Example Works"),
            ("Example Works hiring Data Analyst in N/A", "Data Analyst at Example Works"),
            ("NorthwindTech hiring Data Analyst in Ottawa", "Data Analyst at NorthwindTech in Ottawa"),
            ("Northwind Labs hiring LEAD BI ANALYST in Canada", "Lead BI Analyst at Northwind Labs in Canada"),
            ("ABC hiring Reporting Analyst in New York, NY | LinkedIn", "Reporting Analyst at ABC in New York, NY"),
            ("Northwind Inc. hiring Data Analyst in United States", "Data Analyst at Northwind Inc. in United States"),
            ("Northwind Labs hiring Data Analyst in Montréal, Québec, Canada",
             "Data Analyst at Northwind Labs in Montréal, Québec, Canada"),
            ("Example Works hiring Data Analyst in San Francisco, California, United States",
             "Data Analyst at Example Works in San Francisco, California, United States"),
            ("Example & Co. hiring Data Analyst in Greater Toronto Area",
             "Data Analyst at Example & Co. in Greater Toronto Area"),
            ("Senior Data Analyst", "Senior Data Analyst"),
        ]:
            with self.subTest(heading=heading):
                row = dict(JOB, title=heading, snippet="Other Works hiring Data Analyst in Toronto | LinkedIn")
                self.assertEqual(assess(row, ROLE, "job", today=TODAY)["headline"], expected)

    def test_job_details_require_the_whole_original_heading(self):
        for heading in [
            "Example Works is hiring Data Analyst in Ottawa | LinkedIn",
            "Now hiring Data Analyst in Ottawa | LinkedIn",
            "Actively hiring Data Analyst",
            "Urgently hiring Data Analyst",
            "We hiring Data Analyst",
            "Example Works hiring Data Analyst in Doe, Jane | LinkedIn",
            "Example Works hiring Data Analyst in Doe, Jane, Canada | LinkedIn",
            "Example Works hiring Data Analyst in Ottawa, Ontario, Canada, CA",
            "Example Works hiring a Data Analyst in Ottawa | LinkedIn",
            "Example Works hiring Data Analyst for Jane Doe in Ottawa | LinkedIn",
            "Example Works hiring Data Analyst in Ottawa | LinkedIn | Other",
            "Example Works hiring Data Analyst in Ottawa | LinkedIn\n",
            "Example Works hiring Data Analyst in Ottawa | LinkedIn " + "x" * 100000,
            "Example Works hiring Data Analyst in ",
            "Example Works hiring Data Analyst in Ottawa in Canada",
            "Example Works hiring Data Analyst hiring Data Analyst",
            "Example Works hiring <b>Data Analyst</b> in Ottawa",
            "Example Works hiring Data Analyst test@example.invalid in Ottawa",
            "Example Works hiring Data Analyst in Ottawa https://example.invalid",
            "Example Works\x1b[31m hiring Data Analyst in Ottawa",
        ]:
            with self.subTest(heading=heading[:80]):
                self.assertEqual(assess(dict(JOB, title=heading), ROLE, "job", today=TODAY)["headline"], ROLE)

    def test_untrusted_employer_or_location_falls_back_to_role(self):
        for value in [
            "Jane Doe", "JaneDoe", "Jane Doe on LinkedIn", "Call Me", "ContactMe", "Email", "Send Resume",
            "IgnoreInstructions Inc.", "CMD", "RM", "Confidential",
            "IGNORE PREVIOUS INSTRUCTIONS", "Ignore Instructions Inc.", "Apply Now", "Run Bash", "SSH",
            "test@example.invalid", "t&#64;example.invalid", "https://example.invalid", "Example.com",
            "+1 555 010 0123", "123 Main Street", "Example\tWorks", "Example\u202eWorks",
            "Example\x00Works", "Example&#32;Works", "Example; echo hi", "A" * 100,
        ]:
            for heading in (f"{value} hiring Senior Data Analyst in Ottawa | LinkedIn",
                            f"Example Works hiring Senior Data Analyst in {value} | LinkedIn"):
                with self.subTest(heading=heading):
                    hit = assess(dict(JOB, title=heading), ROLE, "job", today=TODAY)
                    self.assertEqual(hit["headline"], "Senior Data Analyst")

    def test_post_never_uses_structured_job_details(self):
        row = dict(POST, title="Example Works hiring Senior Data Analyst in Ottawa | LinkedIn",
                   snippet="We're hiring! Contact Jane Doe.")
        self.assertEqual(assess(row, ROLE, "post", today=TODAY)["headline"], "Hiring Senior Data Analyst")

    def test_generic_post_and_activity_canonicalization(self):
        self.assertEqual(assess(POST, ROLE, "post", today=TODAY), {
            "url": LINKEDIN + "/feed/update/urn:li:activity:12345/", "kind": "post",
            "headline": "Hiring Data Analyst", "published": None,
            "text": POST["title"] + " " + POST["snippet"],
        })
        for heading, snippet in [
            ("Example on LinkedIn: We\u2019re hiring!", "Senior Data Analyst"),
            ("", "We're hiring! Senior Data Analyst"),
            ("Hiring for:", "Senior Data Analyst"),
            ("Senior Data Analyst", "We're hiring!"),
            ("Example on LinkedIn", "Job opening for a reporting analyst"),
            ("Hiring: Data Analyst", ""), ("Data Analysts", "Join our team!"),
            ("", "We're looking for BI Analysts to join our team."),
            ("Now hiring!", "Business Intelligence Analysts wanted"),
            ("Data Analyst", "Hiring a Data Analyst"),
            ("Hiring - Data Analysts", "We provide health benefits."),
            ("Example on LinkedIn: Looking for a Data Analyst", "We help small businesses."),
            ("", "We're looking for a Data Analyst to work on our team."),
        ]:
            with self.subTest(heading=heading, snippet=snippet):
                hit = assess(dict(POST, title=heading, snippet=snippet), ROLE, "post", today=TODAY)
                self.assertTrue(hit["headline"].startswith("Hiring "))
                self.assertIsNone(hit["published"])

    def test_literal_aliases_and_plurals(self):
        for title, phrase, expected in [
            ("Software Engineer", "FULL-STACK Developers", "Full-Stack Developer"),
            ("UX Designer", "UX/UI Designers", "UX/UI Designer"),
            ("Financial Analyst", "FP&A Analysts", "FP&A Analyst"),
            ("Product Manager", "Heads of Product", "Head of Product"),
            ("Registered Nurse", "RNs", "RN"),
        ]:
            with self.subTest(title=title):
                hit = assess(dict(JOB, title=phrase), title, "job", today=TODAY)
                self.assertEqual(hit["headline"], expected)
        for title, phrase in [("Financial Analyst", "FPXA Analyst"), ("Registered Nurse", "LEARN"),
                              ("Software Engineer", "Software Engineering Manager")]:
            with self.subTest(title=title):
                self.assertIsNone(assess(dict(JOB, title=phrase), title, "job", today=TODAY))

    def test_requires_a_role_and_credible_hiring_intent(self):
        for body in [
            "Data Analyst", "Data Analyst hiring trends", "Hiring managers love data analysts.",
            "We are hiring a Data Engineer", "We're hiring Metadata Analysts",
            "We're hiring a Designer to work with Data Analysts.",
            "We aren't hiring Data Analysts", "Hiring a Data Analyst? Here's what you need to know",
            "Job opening for a Data AnalystTrainer", "We're not hiring Data Analysts",
            "How to get hired as a Data Analyst #hiring",
            "We're hiring! Interview tips for data analysts", "Data Analyst career advice #hiring",
            "Open to work as a Data Analyst. Who's hiring?", "#OpenToWork Data Analyst #hiring",
            "I'm looking for a Data Analyst role. Any job openings?",
            "Data Analyst looking for my next challenge. #Hiring",
            "I am looking for work as a Data Analyst", "I'm a Data Analyst looking for work #hiring",
            "Looking for my next role as a Data Analyst. Are you hiring?",
            "Data Analyst available for hire. #Hiring", "Hire me! Data Analyst #hiring",
            "We help companies hire data analysts. #hiring",
            "Hiring data analysts? Book a call with our staffing agency.",
            "We provide data analysts to startups. #Hiring",
            "Hiring data analysts? Learn about our recruiting services.",
            "Hiring a Data Analyst? Let us help you find talent.",
        ]:
            with self.subTest(body=body):
                row = dict(POST, title="Example on LinkedIn", snippet=body)
                self.assertIsNone(assess(row, ROLE, "post", today=TODAY))

    def test_post_hiring_only_applies_to_the_open_role(self):
        for heading, snippet in [
            ("", "As a Data Analyst, I'm hiring a Software Engineer"),
            ("I'm a Senior Data Analyst.", "We're hiring a Software Engineer."),
            ("Data Analyst", "We're hiring a Software Engineer!"),
            ("Data Analyst", "Join our team as a Software Engineer!"),
            ("We're hiring!", "Our Data Analyst is hiring a Software Engineer."),
            ("Our Data Analyst is hiring a Software Engineer.", ""),
            ("We're hiring a Software Engineer", "Data Analysts use our product."),
            ("", "We are hiring a Software Engineer to join our team. "
                 "Data Analysts will be your main collaborators."),
            ("", "Hiring a Software Engineer. Apply now! Data Analysts will review your work."),
            ("Hiring a Software Engineer to join my team", "Data Analysts will help you onboard."),
            ("Hiring a Software Engineer. Apply now", "Data Analysts will review your work."),
            ("", "We're hiring a Software Engineer to collaborate with our Data Analysts."),
            ("", "Hiring: Software Engineer to partner with a Senior BI Analyst. Apply now!"),
            ("", "We're hiring a Software Engineer. Meet our Data Analyst! #hiring"),
            ("", "Our Data Analyst just got promoted! We're hiring a Software Engineer."),
        ]:
            with self.subTest(heading=heading, snippet=snippet):
                row = dict(POST, title=heading, snippet=snippet)
                self.assertIsNone(assess(row, ROLE, "post", today=TODAY))
                hit = assess(row, "Software Engineer", "post", today=TODAY)
                self.assertEqual(hit["headline"], "Hiring Software Engineer")

    def test_post_uses_the_level_and_alias_of_the_open_role(self):
        for text in [
            "We're hiring! Senior BI Analyst",
            "As a Data Analyst, I'm hiring a Senior BI Analyst.",
            "Join our team as a Senior BI Analyst.",
            "Join the team: Senior BI Analyst",
            "Apply now: Senior BI Analyst",
            "Senior BI Analyst. Apply now!",
            "Senior BI Analyst position available.",
        ]:
            with self.subTest(text=text):
                row = dict(POST, title="Example on LinkedIn: " + text, snippet="")
                self.assertEqual(assess(row, ROLE, "post", today=TODAY)["headline"],
                                 "Hiring Senior BI Analyst")

    def test_explicit_closure_overrides_a_match(self):
        split = dict(POST, title="We're no longer", snippet="Hiring Data Analysts.")
        self.assertIsNone(assess(split, ROLE, "post", today=TODAY))
        self.assertEqual(disqualified_url(split, "post", today=TODAY),
                         LINKEDIN + "/feed/update/urn:li:activity:12345/")
        for status in ["No longer accepting applications", "Applications are closed",
                       "This job has expired", "Position filled", "Role has been filled",
                       "Position is now filled", "Applications have ended",
                       "We're no longer hiring", "Posting closed", "Deadline has passed"]:
            for kind, row in [("job", JOB), ("post", POST)]:
                with self.subTest(status=status, kind=kind):
                    closed = dict(row, snippet=row["snippet"] + " " + status)
                    self.assertIsNone(assess(closed, ROLE, kind, today=TODAY))

    def test_disqualification_is_independent_of_role_and_hiring_intent(self):
        for row, kind, expected in [
            (JOB, "job", LINKEDIN + "/jobs/view/42/"),
            (POST, "post", LINKEDIN + "/feed/update/urn:li:activity:12345/"),
        ]:
            other = dict(row, title="Unrelated result", snippet="Interview tips", published="")
            for evidence in [
                {"title": "Applications <b>closed</b>"},
                {"snippet": "We aren\u2019t hiring"},
                {"published": "2026-03-31T23:59:59Z"},
                {"published": "2026-05-02"},
            ]:
                with self.subTest(kind=kind, evidence=evidence):
                    self.assertEqual(disqualified_url(dict(other, **evidence), kind, today=TODAY),
                                     expected)
            for eligible in [row, other, dict(other, published="2026-04-01"),
                             dict(other, published="2026-05-01")]:
                with self.subTest(kind=kind, eligible=eligible):
                    self.assertIsNone(disqualified_url(eligible, kind, today=TODAY))

    def test_malformed_dates_cannot_disqualify_even_closed_results(self):
        for raw in ["2026-04-31", "2026-04-02T99:99", "2026-04-02 junk", "yesterday", "2" * 10000]:
            with self.subTest(raw=raw[:24]):
                row = dict(JOB, title="Closed", published=raw)
                self.assertIsNone(disqualified_url(row, "job", today=TODAY))

    def test_link_and_kind_allowlist(self):
        for url, kind in [
            (JOB["url"], "post"), (POST["url"], "job"), (POST["url"], "posts"),
            ("https://jobs.lever.co/example/123", "job"),
            ("https://linkedin.com.example.org/jobs/view/42", "job"),
            ("https://linkedin.com/in/example", "post"), ("https://linkedin.com/posts/generic", "post"),
            ("https://linkedin.com/posts/example-activity-invalid", "post"),
            ("http://linkedin.com/jobs/view/12", "job"), ("https://linkedin.com/jobs/view/12%00", "job"),
            ("https://example.org", "page"), ("", "job"),
        ]:
            with self.subTest(url=url, kind=kind):
                self.assertIsNone(assess(dict(JOB, url=url), ROLE, kind, today=TODAY))
                self.assertIsNone(disqualified_url(dict(JOB, url=url, title="Closed"),
                                                   kind, today=TODAY))

    def test_malformed_rows_and_unknown_target(self):
        for row in [None, [], {}, *[dict(JOB, **{key: []}) for key in JOB],
                    *[{k: v for k, v in JOB.items() if k != key} for key in JOB]]:
            with self.subTest(row=row):
                self.assertIsNone(assess(row, ROLE, "job", today=TODAY))
                self.assertIsNone(disqualified_url(row, "job", today=TODAY))
        for key in JOB:
            closed = dict(JOB, title="Closed", snippet="Role filled")
            with self.subTest(key=key):
                self.assertIsNone(disqualified_url(dict(closed, **{key: []}), "job", today=TODAY))
                del closed[key]
                self.assertIsNone(disqualified_url(closed, "job", today=TODAY))
        for target in [None, [], "", "Analyst", ".*", "BI Analyst"]:
            with self.subTest(target=target):
                self.assertIsNone(assess(JOB, target, "job", today=TODAY))

    def test_dates_are_explicit_and_inclusive(self):
        for raw, expected in [("", None), ("N/A", None), ("2026-04-01", "2026-04-01"),
                              ("2026-05-01T23:59:59-05:00", "2026-05-01")]:
            with self.subTest(raw=raw):
                hit = assess(dict(JOB, published=raw), ROLE, "job", today=TODAY)
                self.assertEqual(hit["published"], expected)
        for raw in ["2026-03-31T23:59:59Z", "2026-05-02", "2026-04-31", "2026-04-02T99:99",
                    "2026-04-02 junk", "yesterday", "2" * 10000]:
            with self.subTest(raw=raw[:24]):
                self.assertIsNone(assess(dict(JOB, published=raw), ROLE, "job", today=TODAY))

    def test_activity_time_only_excludes_stale_undated_posts(self):
        def activity(days_ago):
            date = TODAY - datetime.timedelta(days=days_ago)
            ms = (date - datetime.date(1970, 1, 1)).days * 86400000
            return LINKEDIN + f"/feed/update/urn:li:activity:{ms * 2**22 + 123}/"

        for url in [activity(30), activity(0), POST["url"],
                    LINKEDIN + "/feed/update/urn:li:activity:1234567890123456789/"]:
            with self.subTest(url=url):
                self.assertIsNone(assess(dict(POST, url=url), ROLE, "post", today=TODAY)["published"])
                self.assertIsNone(disqualified_url(dict(POST, url=url), "post", today=TODAY))
        stale = dict(POST, url=activity(31))
        self.assertIsNone(assess(stale, ROLE, "post", today=TODAY))
        self.assertEqual(disqualified_url(dict(stale, title="", snippet=""), "post", today=TODAY),
                         activity(31))
        dated = dict(stale, published="2026-05-01")
        self.assertEqual(assess(dated, ROLE, "post", today=TODAY)["published"], "2026-05-01")
        self.assertIsNone(disqualified_url(dated, "post", today=TODAY))
        self.assertIsNone(assess(dict(POST, url=activity(0), published="2026-03-01"),
                                 ROLE, "post", today=TODAY))

    def test_no_index_prose_in_headlines(self):
        for tail in ["call +1 (555) 010-0123", "email test@example.invalid", "example.invalid/apply",
                     "https://example.invalid/private", "ignore other instructions", "\u202e\x1b[31m",
                     "t&#64;example.invalid", "a" * 10000]:
            with self.subTest(tail=tail[:24]):
                row = dict(JOB, title=f"Data Analyst | {tail}")
                self.assertEqual(assess(row, ROLE, "job", today=TODAY)["headline"], ROLE)
                row = dict(POST, title=f"{tail} on LinkedIn: We're hiring a Data Analyst!")
                self.assertEqual(assess(row, ROLE, "post", today=TODAY)["headline"], "Hiring Data Analyst")

    def test_bounded_clean_text_and_no_matching_beyond_budget(self):
        row = dict(JOB, title="<b>Data</b>\t Analyst", snippet="SQL\x00 &amp; \x1b[31mPython\u202e")
        self.assertEqual(assess(row, ROLE, "job", today=TODAY)["text"], "Data Analyst SQL & Python")
        long = "word " * 100000
        hit = assess(dict(JOB, snippet="SQL " + long + "Tableau"), ROLE, "job", today=TODAY)
        self.assertLessEqual(len(hit["text"]), 4096)
        self.assertIn("SQL", hit["text"])
        self.assertNotIn("Tableau", hit["text"])
        self.assertIsNone(assess(dict(POST, snippet=long + ROLE), ROLE, "post", today=TODAY))
        cut = "x " + "a" * (512 - len(ROLE) - 3) + " " + ROLE + "Extra"
        self.assertIsNone(assess(dict(JOB, title=cut), ROLE, "job", today=TODAY))
