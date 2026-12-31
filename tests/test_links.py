"""Synthetic URLs only. Neither recognition nor search generation needs a client."""

import unittest
from unittest.mock import patch

from jobbird import alerts, links
from jobbird.config import Board


UUID = "aa000000-11bb-22cc-33dd-000000000000"
LINKEDIN = "https://www.linkedin.com"


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected request")))

    def test_clean_board_links_round_trip_through_alerts(self):
        greenhouse = "https://job-boards.greenhouse.io/Sun_1/jobs/123"
        lever = f"https://jobs.lever.co/Sun_1/{UUID}"
        ashby = f"https://jobs.ashbyhq.com/Sun_1/{UUID}"
        for url, provider, number, clean in [
            (greenhouse + "/?gh_src=private#apply", "greenhouse", "123", greenhouse),
            ("https://boards.greenhouse.io/Sun_1/jobs/123", "greenhouse", "123", greenhouse),
            ("https://boards.greenhouse.io/embed/job_app?token=123&for=Sun_1&ref=private#top",
             "greenhouse", "123", greenhouse),
            (f"https://JOBS.LEVER.CO:443/Sun_1/{UUID.upper()}/apply/?lever-source=x", "lever", UUID, lever),
            (ashby + "/application?utm_source=private#top", "ashby", UUID, ashby),
            (ashby, "ashby", UUID, ashby),
            (lever, "lever", UUID, lever),
        ]:
            with self.subTest(url=url):
                result = links.identify(url)
                self.assertEqual(result, {"provider": provider, "url": clean, "slug": "Sun_1",
                                          "id": number, "kind": "job"})
                self.assertEqual(alerts.group([result["url"]]), {Board(provider, "Sun_1", "Sun_1"): {number}})

    def test_invalid_boards_and_ambiguous_identifiers_are_refused(self):
        for path in [
            "jobs.lever.co/Org/12", f"jobs.ashbyhq.com/_Org/{UUID}",
            f"jobs.lever.co/Org/{UUID}/apply/other", f"jobs.ashbyhq.com/{'a' * 101}/{UUID}",
            f"jobs.lever.co/Org/{UUID}//apply",
            "boards.greenhouse.io/org/jobs/12x", "boards.greenhouse.io/org/jobs/" + "1" * 26,
            "boards.greenhouse.io/embed/job_app?for=org&token=1&token=2",
            "boards.greenhouse.io/embed/job_app?for=org&for=x&token=1",
            "boards.greenhouse.io/embed/job_app?for=org&token=private",
            "boards.greenhouse.io/embed/job_app?for=org&token=1%2F",
            "boards.greenhouse.io/embed/job_app?for=org%2Fother&token=1",
            "boards.greenhouse.io/embed/job_app?token=1",
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                links.identify("https://" + path)

    def test_recognition_only_boards(self):
        for provider, path in [
            ("workday", "acme.wd5.myworkdayjobs.com/en-US/External/job/Toronto/Designer_R42"),
            ("smartrecruiters", "jobs.smartrecruiters.com/Acme/123-designer"),
            ("workable", "apply.workable.com/acme/j/ABC123/"),
            ("icims", "careers-acme.icims.com/jobs/123/designer/job"),
            ("lever-eu", f"jobs.eu.lever.co/acme/{UUID}"),
        ]:
            with self.subTest(provider=provider):
                clean = "https://" + path
                self.assertEqual(links.identify(clean + "?ref=private#part"), {
                    "provider": provider, "url": clean, "slug": "", "id": "", "kind": "job"})
        self.assertEqual(links.identify("https://careers.smartrecruiters.com/Acme?ref=x"), {
            "provider": "smartrecruiters", "url": "https://careers.smartrecruiters.com/Acme",
            "slug": "", "id": "", "kind": "page"})

    def test_unknown_and_spoofed_hosts_are_pages(self):
        for host in [
            "careers.example.org", "jobs.lever.co.example.org", "jobs.ashbyhq.com.example.org",
            "badboards.greenhouse.io", "badmyworkdayjobs.com", "smartrecruiters.com.example.org",
            "notworkable.com", "noticims.com", "jobs.eu.lever.co.example.org",
            "notlinkedin.com", "www.linkedin.com.example.org",
        ]:
            with self.subTest(host=host):
                clean = f"https://{host}/jobs/view/42"
                self.assertEqual(links.identify(clean + "?token=private#private"), {
                    "provider": "unknown", "url": clean, "slug": "", "id": "", "kind": "page"})

    def test_unknown_employer_keeps_only_one_public_gh_jid(self):
        page = "https://example.com/jobs"
        for number in ["0", "123", "0123456789012345678901234"]:
            with self.subTest(number=number):
                result = links.identify(f"{page}?gh_jid={number}&ref=private#top")
                self.assertEqual(result, {
                    "provider": "unknown", "url": f"{page}?gh_jid={number}",
                    "slug": "", "id": "", "kind": "page"})
                with self.assertRaises(ValueError):
                    alerts.group([result["url"]])

    def test_unknown_employer_strips_invalid_or_repeated_gh_jid(self):
        page = "https://example.com/jobs"
        for query in [
            "gh_jid", "gh_jid=", "gh_jid=123private", "gh_jid=+123", "gh_jid=\u0661",
            "gh_jid=" + "1" * 26, "gh_jid=123%26token%3Dprivate",
            "gh_jid=123&gh_jid=123", "gh_jid=123&gh_jid=456",
            "gh_jid=&gh_jid=123", "gh_jid=123&gh%5Fjid=private",
        ]:
            with self.subTest(query=query):
                self.assertEqual(links.identify(f"{page}?ref=private&{query}#top"), {
                    "provider": "unknown", "url": page, "slug": "", "id": "", "kind": "page"})

    def test_linkedin_jobs_keep_only_the_id(self):
        for path in [
            "linkedin.com/jobs/view/4242?trackingId=x#top",
            "ca.linkedin.com/jobs/view/engineer-at-sun-4242/?trk=private",
            "www.linkedin.com/jobs/search/?keywords=private&currentJobId=4242&refId=x",
            "www.linkedin.com/jobs/collections/recommended/?currentJobId=4242#top",
        ]:
            with self.subTest(path=path):
                self.assertEqual(links.identify("https://" + path), {
                    "provider": "linkedin", "url": LINKEDIN + "/jobs/view/4242/",
                    "slug": "", "id": "4242", "kind": "job"})

    def test_linkedin_posts_remove_author_when_activity_is_available(self):
        for path in ["/posts/author_hiring-activity-12345-XyZ1?trk=private#top",
                     "/feed/update/urn:li:activity:12345/?session=private",
                     "/feed/update/urn%3Ali%3Aactivity%3A12345/"]:
            with self.subTest(path=path):
                self.assertEqual(links.identify(LINKEDIN + path), {
                    "provider": "linkedin", "url": LINKEDIN + "/feed/update/urn:li:activity:12345/",
                    "slug": "", "id": "12345", "kind": "post"})
        self.assertEqual(links.identify(LINKEDIN + "/posts/hiring-now?trk=x"), {
            "provider": "linkedin", "url": LINKEDIN + "/posts/hiring-now",
            "slug": "", "id": "", "kind": "post"})

    def test_linkedin_posts_use_the_final_activity_id(self):
        for number in ["1234567890", "9876543210"]:
            with self.subTest(number=number):
                path = f"/posts/example_hiring-activity-2026-activity-{number}-XyZ1?trk=private#top"
                self.assertEqual(links.identify(LINKEDIN + path), {
                    "provider": "linkedin", "url": f"{LINKEDIN}/feed/update/urn:li:activity:{number}/",
                    "slug": "", "id": number, "kind": "post"})
        path = "/posts/example_hiring-activity-2026-activity-invalid"
        self.assertEqual(links.identify(LINKEDIN + path + "?trk=private"), {
            "provider": "linkedin", "url": LINKEDIN + path, "slug": "", "id": "", "kind": "post"})

    def test_private_and_non_posting_linkedin_links_are_refused(self):
        for path in ["/in/private", "/messaging/thread/private", "/feed/", "/login",
                     "/redir/redirect?url=private", "/jobs/view/no-id", "/jobs/search/?keywords=private",
                     "/jobs/search/?currentJobId=1&currentJobId=2", "/in/private?currentJobId=42",
                     "/posts/../in/private", "/posts/%2e%2e", "/feed/update/urn:li:person:123"]:
            with self.subTest(path=path), self.assertRaises(ValueError) as error:
                links.identify(LINKEDIN + path)
            self.assertNotIn("private", str(error.exception))

    def test_unsafe_urls_fail_with_one_generic_message(self):
        bare_posts = "https://linkedin.com/posts/"
        for url in [
            None, "", "http://example.org/private", "javascript:private", "https://localhost/private",
            "https://127.0.0.1/private", "https://private@jobs.lever.co/a/b",
            "https://private:pass@example.org/", "https://example.org:8443/private",
            "https://[private/", "https://example.org/" + "x" * 2048,
            bare_posts + "x" * (2048 - len(bare_posts)),  # Adding www exceeds the URL limit.
            *("https://example.org/private" + part for part in (
                " x", "\n", "\\x", "%00", "%1b", "%7F", "?x=%0d%0a", "#%C2%85", "%FF", "%xx", "%250a",
                "/%2E%2E/x", "%5cfoo", "%2Fbar")),
        ]:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, r"^Use a public HTTPS URL\.$"):
                links.identify(url)

    def test_searches_only_use_distinct_canonical_roles_in_rank_order(self):
        self.assertEqual(links.searches(("private@example.org", "Software Developer", "teacher")), [])
        self.assertEqual(links.searches(("invalid",) * 64 + ("Teacher",)), [])
        self.assertEqual(links.searches(("Data Analyst", "Data Analyst", "Name&ref=private",
                                         "QA Engineer", "Teacher", "Recruiter")), [
            {"title": title, "jobs": LINKEDIN + "/jobs/search/?keywords=" + term,
             "posts": LINKEDIN + "/search/results/content/?keywords=hiring%20" + term,
             "people": LINKEDIN + "/search/results/people/?keywords=recruiter%20" + term}
            for title, term in [("Data Analyst", "Data%20Analyst"), ("QA Engineer", "QA%20Engineer"),
                                ("Teacher", "Teacher")]
        ])
