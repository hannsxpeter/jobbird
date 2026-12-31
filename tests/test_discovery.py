from dataclasses import FrozenInstanceError
import io
import json
import unittest
from unittest.mock import patch

from jobhawk import boards, config, discovery, search


NOW = 1_800_000_000
GUID = "https://himalayas.app/companies/example-works/jobs/software-engineer"
LINK = GUID + "?utm_source=api"
ROW = {
    "companySlug": "example-works", "companyName": "Example Works",
    "title": "Senior Software Engineer", "description": '<p class="SQL">Python &amp; C++</p>',
    "applicationLink": LINK, "guid": GUID, "expiryDate": NOW + 1,
    "locationRestrictions": ["Canada", "United States"], "timezoneRestrictions": [-5, -3.5],
}
LOCATION = "Remote / Canada / United States / UTC-5, UTC-3:30"


class HimalayasTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(discovery, "time", return_value=NOW))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.connection = self.https.return_value
        self.response = self.connection.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.length = None

    def read(self, payload, title="Software Engineer"):
        self.response.read1.side_effect = io.BytesIO(json.dumps(payload).encode()).read1
        return list(discovery.read_himalayas(title))

    def test_single_page_contains_distinct_employers_and_matchable_postings(self):
        other = "https://himalayas.app/companies/second/jobs/software-engineer-42"
        row = dict(ROW, companySlug="second", companyName="Second", guid=other,
                   applicationLink=other + "?utm_source=api&ref=abc",
                   locationRestrictions=[], timezoneRestrictions=[], description="")
        pairs = self.read({"jobs": [ROW, row], "totalCount": 5000, "nextCursor": "unused"})
        self.https.assert_called_once_with("himalayas.app", timeout=8)
        self.connection.request.assert_called_once_with(
            "GET", "/jobs/api/search?q=Software%20Engineer", headers={"Accept": "application/json"})
        self.connection.close.assert_called_once_with()
        self.assertEqual(pairs, [
            (discovery.Source("himalayas", "example-works", "Example Works"),
             boards.Posting("Senior Software Engineer", LOCATION, LINK, "Python & C++", GUID)),
            (discovery.Source("himalayas", "second", "Second"),
             boards.Posting("Senior Software Engineer", "Remote / Worldwide",
                            row["applicationLink"], "", other)),
        ])
        source, job = pairs[0]
        with self.assertRaises(FrozenInstanceError):
            source.slug = "changed"
        settings = config.Config(("Engineer",), (), ("Canada",), keywords=("SQL", "Python"))
        self.assertEqual(search.match(settings, source, job), (
            [LINK, "himalayas/example-works/" + GUID],
            {"company": "Example Works", "provider": "himalayas", "slug": "example-works",
             "title": "Senior Software Engineer", "location": LOCATION, "url": LINK, "score": 1,
             "reasons": ["Title matches Engineer", "Location matches Canada", "Keywords match Python"]},
        ))

    def test_title_is_one_encoded_parameter(self):
        self.assertEqual(self.read({"jobs": []}, "C++ / R&D Engineer"), [])
        self.connection.request.assert_called_once_with(
            "GET", "/jobs/api/search?q=C%2B%2B%20%2F%20R%26D%20Engineer",
            headers={"Accept": "application/json"})

    def test_rate_limit_and_redirect_do_not_read_body_or_retry(self):
        for status in (429, 302):
            with self.subTest(status=status):
                self.https.reset_mock()
                self.response.status = status
                with self.assertRaisesRegex(boards.BoardError, f"^HTTP {status}$"):
                    self.read({"jobs": [ROW]})
                self.response.read1.assert_not_called()
                self.https.assert_called_once()
                self.connection.request.assert_called_once()
                self.connection.close.assert_called_once()

    def test_shared_size_limit_deadline_and_safe_errors(self):
        with patch.object(boards, "MAX_BYTES", 8), self.assertRaisesRegex(boards.BoardError, "exceeds"):
            self.read({"jobs": []})
        with patch.object(boards, "monotonic", side_effect=[0, 16]):
            with self.assertRaisesRegex(boards.BoardError, "^Request timed out$"):
                self.read({"jobs": []})
        self.response.read1.side_effect = [b"not json", b""]
        with self.assertRaisesRegex(boards.BoardError, "^Invalid JSON response$"):
            list(discovery.read_himalayas("Software Engineer"))
        self.connection.getresponse.side_effect = OSError("private diagnostic")
        with self.assertRaisesRegex(boards.BoardError, "^Could not read board$"):
            self.read({"jobs": []})

    def test_expired_jobs_are_skipped_even_at_the_boundary(self):
        expired = [dict(ROW, expiryDate=NOW - 1), dict(ROW, expiryDate=NOW)]
        self.assertEqual(self.read({"jobs": expired}), [])
        self.assertEqual(self.read({"jobs": [*expired, ROW]}), [
            (discovery.Source("himalayas", "example-works", "Example Works"),
             boards.Posting("Senior Software Engineer", LOCATION, LINK, "Python & C++", GUID)),
        ])

    def test_shape_and_job_budget(self):
        for payload in [None, [], {}, {"jobs": True}, {"jobs": [None] * (boards.MAX_JOBS + 1)}]:
            with self.subTest(payload_type=type(payload)), self.assertRaisesRegex(
                    boards.BoardError, f"Expected an array of up to {boards.MAX_JOBS} jobs"):
                self.read(payload)

    def test_unusable_rows_fail_only_when_no_usable_listing_remains(self):
        bad = [None, {}, dict(ROW, companySlug="other"), dict(ROW, companyName=" \n"),
               dict(ROW, companyName="x" * 121), dict(ROW, title=None), dict(ROW, title="x" * 501),
               dict(ROW, expiryDate=True), dict(ROW, expiryDate=str(NOW + 1)),
               dict(ROW, locationRestrictions="Canada"), dict(ROW, locationRestrictions=[{}]),
               dict(ROW, locationRestrictions=["x" * 4096]), dict(ROW, locationRestrictions=["x"] * 257),
               dict(ROW, timezoneRestrictions=[0] * 65), dict(ROW, timezoneRestrictions=None)]
        bad.extend(dict(ROW, timezoneRestrictions=[zone]) for zone in ([], False, "0", -13, 15, 0.001))
        with self.assertRaisesRegex(boards.BoardError, "^No usable listings in response$"):
            self.read({"jobs": bad})
        self.assertEqual(self.read({"jobs": [*bad, ROW]}), [
            (discovery.Source("himalayas", "example-works", "Example Works"),
             boards.Posting("Senior Software Engineer", LOCATION, LINK, "Python & C++", GUID)),
        ])

    def test_rejects_non_listing_links_without_falling_back_to_guid(self):
        base = "https://himalayas.app/companies/example-works/jobs/"
        for link in [
            None, "", "http://himalayas.app/companies/example-works/jobs/role", "javascript:alert(1)",
            "https://himalayas.app/jobs/role", "https://himalayas.app/companies/example-works",
            base, base + "..", base + "%2e%2e", base + "a%2Fb", base + "role/apply",
            base + "role?ref=\x1b", base + "a b", base + "a\\b", base + "x" * 2048,
            *(LINK.replace("himalayas.app", host) for host in (
                "user@himalayas.app", "himalayas.app@example.com", "himalayas.app.example.com",
                "www.himalayas.app", "himalayas.app:8443", "example.com")),
        ]:
            with self.subTest(link=link), self.assertRaisesRegex(boards.BoardError, "No usable listings"):
                self.read({"jobs": [dict(ROW, applicationLink=link)]})

    def test_control_characters_and_unrelated_guid_do_not_reach_matching(self):
        row = dict(ROW, title="\x1b[31mEngineer\x1b[0m\nII", companyName="Example\u202e Works",
                   description="<p>SQL&#10;Python</p>", guid="https://example.com/unrelated",
                   locationRestrictions=["  New\nZealand "], timezoneRestrictions=[0, 5.75])
        self.assertEqual(self.read({"jobs": [row]}), [
            (discovery.Source("himalayas", "example-works", "Example Works"),
             boards.Posting("Engineer II", "Remote / New Zealand / UTC+0, UTC+5:45",
                            LINK, "SQL Python", GUID)),
        ])

    def test_tracking_changes_keep_history_key_with_missing_or_inconsistent_guid(self):
        missing = ROW.copy()
        del missing["guid"]
        changed = dict(ROW, applicationLink=GUID + "?utm_source=feed&ref=abc", guid=GUID + "-other")
        settings = config.Config(("Engineer",), ())
        for row in (missing, changed):
            link = row["applicationLink"]
            with self.subTest(link=link):
                (source, job), = self.read({"jobs": [row]})
                keys, report = search.match(settings, source, job)
                self.assertEqual(keys, [link, "himalayas/example-works/" + GUID])
                self.assertEqual(report["url"], link)

    def test_long_country_list_and_unrestricted_timezone_set(self):
        # The feed can enumerate 195 countries or supply all 37 offsets for unrestricted hours.
        countries = [f"Country {i}" for i in range(194)] + ["Canada"]
        all_zones = [-11, -10, -9.5, -9, -8, -7, -6, -5, -4, -3.5, -3, -2, -1, 0, 1, 2, 3, 3.5,
                     4, 4.5, 5, 5.5, 5.75, 6, 6.5, 7, 8, 8.75, 9, 9.5, 10, 10.5, 11, 12, 12.75, 13, 14]
        row = dict(ROW, locationRestrictions=countries, timezoneRestrictions=all_zones)
        (_, job), = self.read({"jobs": [row]})
        self.assertEqual(job.location, "Remote / " + " / ".join(countries))
        row = dict(ROW, locationRestrictions=[], timezoneRestrictions=all_zones[:-1])
        (_, job), = self.read({"jobs": [row]})
        self.assertTrue(job.location.startswith("Remote / Worldwide / UTC-11, UTC-10, UTC-9:30, "))
        self.assertTrue(job.location.endswith("UTC+12:45, UTC+13"))
