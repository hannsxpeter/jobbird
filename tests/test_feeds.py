"""Fictional feed pages. Intercept the transport even for input refusals."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

from jobbird import boards, feeds, shortlist


NOW = datetime(2026, 2, 4, 12, tzinfo=timezone.utc)
CV = "Data Analyst\nBuilt dashboards. Automated reports. SQL, Excel.\nprivate@example.invalid"
ARBEIT = {
    "url": "https://www.arbeitnow.com/jobs/companies/moon-paper/bi-analyst-42",
    "company_name": "Moon Paper", "title": "BI Analyst", "description": "<p>Excel</p>",
    "location": "Berlin", "remote": True, "created_at": int((NOW - timedelta(days=3)).timestamp()),
}
REMOTE = {
    "url": "https://remotive.com/remote-jobs/data/data-analyst-93",
    "company_name": "Copper Kite", "title": "Data Analyst",
    "description": '<p class="Python">Build dashboards. Automate reports. SQL &amp; Excel.</p>',
    "candidate_required_location": "Canada", "publication_date": "2026-02-04T01:30:00+03:00",
}
BOTH = ("--source", "arbeitnow", "--source", "remotive")


def response(body, status=200):
    reply = MagicMock(status=status, length=None)
    reply.__enter__.return_value = reply
    reply.read1.side_effect = io.BytesIO(json.dumps(body).encode()).read1
    return reply


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected network")))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.connection = self.https.return_value
        self.enterContext(patch.object(feeds, "_now", return_value=NOW))
        self.parser = argparse.ArgumentParser(prog="jobbird", allow_abbrev=False)
        feeds.arguments(self.parser.add_subparsers(dest="mode", required=True))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cv = root / "private-name.txt"
        self.cv.write_text(CV, encoding="utf-8")

    def invoke(self, *options, as_json=True):
        args = self.parser.parse_args(["feeds", str(self.cv), *options, *(["--json"] if as_json else [])])
        return self.command(args)

    def command(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = feeds.command(args)
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("private", out.getvalue())
        return code, json.loads(out.getvalue()) if args.json else out.getvalue()

    def test_only_fixed_gets_and_local_alias_matching_then_ranking(self):
        self.connection.getresponse.side_effect = [
            response({"data": [dict(ARBEIT, url=ARBEIT["url"] + "?ref=private#private"),
                               dict(ARBEIT, title="Data Analysts", description="Data Analyst")],
                      "links": {"next": "https://next.invalid"}}),
            response({"jobs": [dict(REMOTE, status="open", routes=[{"kind": "form"}],
                                    apply_url="https://apply.invalid")]}),
        ]
        with patch.object(shortlist, "rank", wraps=shortlist.rank) as rank:
            code, doc = self.invoke(*BOTH, "--source", "arbeitnow")
        self.assertEqual(self.https.call_args_list, [
            call("www.arbeitnow.com", timeout=8), call("remotive.com", timeout=8),
        ])
        self.assertEqual(self.connection.request.call_args_list, [
            call("GET", "/api/job-board-api", headers={"Accept": "application/json"}),
            call("GET", "/api/remote-jobs?limit=100", headers={"Accept": "application/json"}),
        ])
        self.assertEqual(self.connection.close.call_count, 2)
        rank.assert_called_once_with(CV, [
            {"url": ARBEIT["url"], "company": "Moon Paper", "title": "BI Analyst",
             "location": "Berlin / Remote", "description": "Excel", "status": "unverified"},
            {"url": REMOTE["url"], "company": "Copper Kite", "title": "Data Analyst",
             "location": "Remote / Canada", "description": "Build dashboards. Automate reports. SQL & Excel.",
             "status": "unverified"},
        ])
        self.assertEqual((code, doc["mode"], doc["errors"]), (0, "feeds", []))
        self.assertEqual(doc["checked_at"], NOW.isoformat())
        self.assertEqual([(job["rank"], job["source"], job["provider"], job["url"],
                           job["published"], job["age_days"], job["skills"]) for job in doc["jobs"]], [
            (1, "Remotive", "remotive", REMOTE["url"], "2026-02-03T22:30:00+00:00", 1,
             {"matched": ["SQL", "Excel"], "not_seen": []}),
            (2, "Arbeitnow", "arbeitnow", ARBEIT["url"], "2026-02-01T12:00:00+00:00", 3,
             {"matched": ["Excel"], "not_seen": []}),
        ])
        for job in doc["jobs"]:
            self.assertEqual(job["decision"]["status"], "unverified")
            self.assertEqual(job["decision"]["priority"], "verify_opening")
            self.assertFalse(job["verified"])
            self.assertNotIn("application", job)
        self.assertIn("24", str(doc["attribution"]))
        self.assertIn("4 calls", str(doc["attribution"]))

    def test_argument_errors_precede_reads_and_requests(self):
        invalid = [(), ("--source", "other"), ("--sou", "remotive"), (*BOTH, "--source", "other")]
        for name, high in [("--limit", "51"), ("--max-age", "366")]:
            invalid.extend((*BOTH, name, value) for value in ("0", "-1", "no", "1.5", high))
        with patch.object(feeds.resume, "read_resume") as read:
            for options in invalid:
                with self.subTest(options=options), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self.invoke(*options)
            read.assert_not_called()
        self.https.assert_not_called()

    def test_command_rejects_invalid_options_before_any_source(self):
        args = self.parser.parse_args(["feeds", str(self.cv), *BOTH, "--json"])
        self.assertEqual((args.limit, args.max_age), (10, None))
        invalid = ({"source": []}, {"source": ["arbeitnow", "private"]}, {"source": [None]},
                   {"limit": False}, {"limit": 51}, {"max_age": 0}, {"max_age": "private"})
        with patch.object(feeds.resume, "read_resume", return_value=CV) as read:
            for update in invalid:
                with self.subTest(update=update):
                    code, doc = self.command(argparse.Namespace(**{**vars(args), **update}))
                    self.assertEqual((code, doc["mode"]), (2, "feeds"))
                    self.assertTrue(doc["errors"])
            read.assert_not_called()
        self.https.assert_not_called()

    def test_bad_resume_or_missing_role_never_contacts_a_feed(self):
        for data in (b"", b"private\xff", b"private note without a role"):
            self.cv.write_bytes(data)
            code, doc = self.invoke(*BOTH)
            self.assertEqual((code, doc["mode"]), (2, "feeds"))
            self.assertTrue(doc["errors"])
        with patch.object(feeds.resume, "read_resume", side_effect=OSError("private file")):
            code, text = self.invoke(*BOTH, as_json=False)
            self.assertEqual(code, 2)
            self.assertIn("resume", text)
        self.https.assert_not_called()

    def test_age_filter_uses_utc_dates_and_excludes_unknowns_and_duplicates(self):
        rows = [REMOTE, dict(REMOTE, url=REMOTE["url"] + "/?utm_source=private"),
                dict(REMOTE, url=REMOTE["url"] + "1", publication_date="2026-02-02T23:59:59Z"),
                dict(REMOTE, url=REMOTE["url"] + "2", publication_date="2026-02-04T02:00:00"),
                dict(REMOTE, url=REMOTE["url"] + "3", publication_date=None),
                dict(REMOTE, url=REMOTE["url"] + "4", publication_date="2026-02-05"),
                dict(REMOTE, url=REMOTE["url"] + "5", publication_date="2026-02-31"),
                dict(REMOTE, title="Accountant"), None]
        self.connection.getresponse.return_value = response({"jobs": rows})
        code, doc = self.invoke("--source", "remotive", "--max-age", "1")
        self.assertEqual(code, 0)
        self.assertEqual(doc["coverage"], {"remotive": {
            "status": "ok", "received": 9, "invalid": 1, "unmatched": 1, "stale": 1,
            "undated": 3, "duplicates": 1, "accepted": 2, "ranked": 2, "shown": 2,
        }})
        self.assertEqual([(j["url"], j["published"], j["age_days"]) for j in doc["jobs"]], [
            (REMOTE["url"], "2026-02-03T22:30:00+00:00", 1),
            (REMOTE["url"] + "2", "2026-02-04T02:00:00+00:00", 0),
        ])
        self.https.assert_called_once_with("remotive.com", timeout=8)

    def test_invalid_dates_are_unknown_unless_filtered(self):
        jobs = [dict(ARBEIT, created_at=value, url=ARBEIT["url"] + str(i))
                for i, value in enumerate([True, None, [], "private", 10**100, int(NOW.timestamp()) + 1])]
        self.connection.getresponse.side_effect = [response({"data": jobs}), response({"data": [*jobs, ARBEIT]})]
        code, doc = self.invoke("--source", "arbeitnow")
        self.assertEqual(code, 0)
        self.assertEqual([(job["url"], job["published"], job["age_days"], job["freshness"])
                          for job in doc["jobs"]], [(row["url"], None, None, "unknown") for row in jobs])
        code, doc = self.invoke("--source", "arbeitnow", "--max-age", "2")
        self.assertEqual((code, doc["jobs"]), (0, []))
        self.assertEqual(doc["coverage"]["arbeitnow"]["undated"], len(jobs))
        self.assertEqual(doc["coverage"]["arbeitnow"]["stale"], 1)

    def test_malformed_offsets_never_become_recent_and_today_is_explicit(self):
        rows = [dict(REMOTE, publication_date="2026-02-03T23:00:00+01:90"),
                dict(REMOTE, publication_date="2026-02-04T05:00:00.500Z", url=REMOTE["url"] + "0")]
        self.connection.getresponse.return_value = response({"jobs": rows})
        code, doc = self.invoke("--source", "remotive", "--max-age", "365", "--limit", "50")
        self.assertEqual(code, 0)
        self.assertEqual([(j["url"], j["published"], j["freshness"]) for j in doc["jobs"]],
                         [(rows[1]["url"], "2026-02-04T05:00:00.500000+00:00", "today")])

    def test_unsafe_links_and_malformed_labels_do_not_poison_other_rows(self):
        base = "https://www.arbeitnow.com"
        bad = [dict(ARBEIT, url=url) for url in (
            None, 1, "http://www.arbeitnow.com/jobs/test", REMOTE["url"], base + ".invalid/jobs/example",
            "https://user@www.arbeitnow.com/jobs/test", base + ":8443/jobs/test", base + "/api/job-board-api",
            base + "/jobs/", base + "/jobs/../test", base + "/jobs/foo%2Fbar", base + "/jobs/%252e%252e",
            base + "/jobs/a\\b", base + "/jobs/a\n", base + "/jobs/x%00", "https://[", base + "/jobs/" + "x" * 2048,
        )]
        bad.extend([{}, [], dict(ARBEIT, title=42), dict(ARBEIT, company_name="x" * 121),
                    dict(ARBEIT, company_name=" "), dict(ARBEIT, title="Data Analyst" + "x" * 500),
                    dict(ARBEIT, location=["Berlin"]), dict(ARBEIT, description={}),
                    dict(ARBEIT, description="x" * 100001), dict(ARBEIT, remote="false")])
        good = dict(ARBEIT, title="<b>BI</b> Analyst\u202e ?token=private",
                    company_name="\x1b[32mMoon &amp; Paper\x1b[0m",
                    location="Berlin\nhttps://private.invalid private@example.invalid", remote=False)
        self.connection.getresponse.return_value = response({"data": [*bad, good]})
        code, doc = self.invoke("--source", "arbeitnow")
        self.assertEqual((code, doc["coverage"]["arbeitnow"]["invalid"]), (0, len(bad)))
        job, = doc["jobs"]
        self.assertEqual((job["company"], job["title"], job["location"], job["url"]),
                         ("Moon & Paper", "BI Analyst", "Berlin", ARBEIT["url"]))
        self.assertNotIn("Remotive", str(doc))

    def test_remotive_rejects_cross_source_and_off_site_links(self):
        bad = [ARBEIT["url"], "https://remotive.com.invalid/remote-jobs/data/role",
               "https://remotive.com/redirect?url=private", "https://remotive.com/remote-jobs/../job"]
        self.connection.getresponse.return_value = response({"jobs": [dict(REMOTE, url=url) for url in bad]})
        code, text = self.invoke("--source", "remotive", as_json=False)
        self.assertEqual(code, 1)
        self.assertIn("Remotive | failed", text)
        self.assertIn("4 invalid", text)
        self.assertIn("All selected feeds unavailable", text)

    def test_partial_failure_keeps_other_source_and_renders_manual_review(self):
        redirect = response({"private": True}, 302)
        self.connection.getresponse.side_effect = [redirect, response({"jobs": [REMOTE]})]
        code, text = self.invoke(*BOTH, as_json=False)
        self.assertEqual(code, 0)
        for detail in ("Arbeitnow | failed", "Remotive | ok", "24 hours", "4 calls", "1 shown",
                       "Data Analyst at Copper Kite", "Remote / Canada", REMOTE["url"], "2026-02-03",
                       "1 day ago", "UTC", "Unverified", "Verify the opening", "Fit |", "Effort |"):
            self.assertIn(detail, text)
        redirect.read1.assert_not_called()
        self.assertEqual(self.https.call_count, 2)

    def test_bad_responses_are_safe_failures_and_no_retries(self):
        for reply in (response(None), response({"data": {}}), response({"data": [None]}),
                      response({"data": [None] * (boards.MAX_JOBS + 1)}),
                      response([], 429), OSError("private"), boards.BoardError("private")):
            self.https.reset_mock()
            self.connection.getresponse.side_effect = [reply]
            code, doc = self.invoke("--source", "arbeitnow")
            self.assertEqual((code, doc["jobs"], doc["coverage"]["arbeitnow"]["status"]), (1, [], "failed"))
            self.assertEqual(doc["errors"], ["Could not read the Arbeitnow feed."])
            self.https.assert_called_once_with("www.arbeitnow.com", timeout=8)
            self.connection.request.assert_called_once()
            self.connection.close.assert_called_once()

    def test_empty_feed_and_byte_limit_are_distinct(self):
        self.connection.getresponse.side_effect = [response({"data": [ARBEIT]}), response({"jobs": []})]
        with patch.object(boards, "MAX_BYTES", 20), patch.object(shortlist, "rank") as rank:
            code, text = self.invoke(*BOTH, as_json=False)
        self.assertEqual(code, 0)
        self.assertIn("Arbeitnow | failed", text)
        self.assertIn("Remotive | ok", text)
        self.assertIn("No matches", text)
        rank.assert_not_called()

    def test_ranking_failure_never_quotes_inputs_or_repeats_the_fetch(self):
        self.connection.getresponse.return_value = response({"jobs": [REMOTE]})
        with patch.object(shortlist, "rank", side_effect=ValueError(CV)):
            code, doc = self.invoke("--source", "remotive")
        self.assertEqual((code, doc), (2, {"mode": "feeds", "errors": ["Could not rank the feed results."]}))
        self.https.assert_called_once_with("remotive.com", timeout=8)

    def test_one_source_can_fill_the_cap_with_newest_matches(self):
        older = [dict(ARBEIT, url=ARBEIT["url"] + f"-{i}") for i in range(50)]
        unknown = dict(ARBEIT, url=ARBEIT["url"] + "-unknown", created_at=None)
        latest = dict(ARBEIT, created_at=int(NOW.timestamp()))
        self.connection.getresponse.return_value = response({"data": [unknown, *older, latest]})
        with patch.object(shortlist, "rank", wraps=shortlist.rank) as rank:
            code, doc = self.invoke("--source", "arbeitnow")
        self.assertEqual(code, 0)
        expected = [row["url"] for row in [latest, *older[:49]]]
        self.assertEqual([row["url"] for row in rank.call_args.args[1]], expected)
        self.assertEqual([row["url"] for row in doc["jobs"]], sorted(expected)[:10])

    def test_newest_dated_duplicate_wins_before_the_rank_cap(self):
        others = [dict(ARBEIT, url=ARBEIT["url"] + f"-{i}") for i in range(50)]
        latest = dict(ARBEIT, created_at=int(NOW.timestamp()), location="Linden")
        second = dict(ARBEIT, url=ARBEIT["url"] + "-b", created_at=int(NOW.timestamp()) - 1)
        undated = dict(ARBEIT, url=latest["url"] + "/?ref=private", created_at=None)
        older = dict(second, created_at=ARBEIT["created_at"] - 1)
        rows = [undated, older, *others, second, latest, dict(latest, location="Tied"), undated, older]
        self.connection.getresponse.return_value = response({"data": rows})
        with patch.object(shortlist, "rank", wraps=shortlist.rank) as rank:
            code, doc = self.invoke("--source", "arbeitnow", "--limit", "50")
        self.assertEqual(code, 0)
        self.assertEqual([row["url"] for row in rank.call_args.args[1]],
                         [row["url"] for row in [latest, second, *others[:48]]])
        jobs = {job["url"]: job for job in doc["jobs"]}
        self.assertEqual((jobs[latest["url"]]["location"], jobs[latest["url"]]["published"]),
                         ("Linden / Remote", NOW.isoformat()))
        self.assertEqual(jobs[second["url"]]["published"], (NOW - timedelta(seconds=1)).isoformat())
        self.assertEqual(doc["coverage"]["arbeitnow"], {
            "status": "ok", "received": 57, "invalid": 0, "unmatched": 0, "stale": 0,
            "undated": 0, "duplicates": 5, "accepted": 52, "ranked": 50, "shown": 50,
        })

    def test_bound_both_sources_before_rank_and_limit_only_after_rank(self):
        first = [dict(ARBEIT, url=ARBEIT["url"] + f"-{i}") for i in range(100)]
        second = [dict(REMOTE, url=REMOTE["url"] + f"-{i}") for i in range(100)]
        self.connection.getresponse.side_effect = [response({"data": first}), response({"jobs": second})]
        with patch.object(shortlist, "rank", wraps=shortlist.rank) as rank:
            code, doc = self.invoke(*BOTH, "--limit", "1")
        self.assertEqual(code, 0)
        rank.assert_called_once()
        self.assertEqual([row["url"] for row in rank.call_args.args[1]],
                         [row["url"] for pair in zip(first[:25], second[:25]) for row in pair])
        best, = doc["jobs"]
        self.assertEqual((best["url"], best["rank"], best["source"]), (second[0]["url"], 1, "Remotive"))
        self.assertEqual([(c["accepted"], c["ranked"], c["shown"]) for c in doc["coverage"].values()],
                         [(100, 25, 0), (100, 25, 1)])
