"""Fictional directory and board exchanges, with no applicant actions."""

from contextlib import chdir
import csv
from io import StringIO
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from jobhawk import boards, directory, hunt, routing
from test_boards import response
from test_fallback import CV, GH, ID, LEVER, ROLE, greenhouse, hit, jobs, reply


HEADER = "company,platform,jobId,title,department,locations,isRemote,employmentType,applyUrl,postedAt,scrapedAt"
ASHBY = "https://jobs.ashbyhq.com/star/" + ID
SUN = call("boards-api.greenhouse.io", "/v1/boards/sun/jobs?content=true")
MOON = call("api.lever.co", "/v0/postings/moon?mode=json")


def hint(slug="sun", *, title=ROLE, department="", platform="greenhouse", number="1", url=None):
    if url is None:
        url = f"https://job-boards.greenhouse.io/{slug}/jobs/1"
    return ['Private, "hint"\r\nonly', platform, number, title, department,
            "Remote", "true", "full-time", url, "", ""]


def data(*rows):
    out = StringIO(newline="")
    csv.writer(out).writerows([HEADER.split(","), *rows])
    return out.getvalue().encode()


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(home))
        self.enterContext(patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Network disabled")))
        self.extra = self.enterContext(patch.object(hunt, "find_spec", return_value=object()))
        self.http = self.enterContext(patch("http.client.HTTPConnection"))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.fetch = self.enterContext(patch.object(boards, "_fetch_json", side_effect=AssertionError))
        self.evidence = []

    def report(self, *rows, providers=None, **kwargs):
        self.https.return_value.getresponse.return_value = response(data(*rows))
        return hunt.report(CV, providers=providers or ["directory"], evidence=self.evidence, **kwargs)

    def test_fixed_request_manual_results_only_from_current_board(self):
        self.extra.return_value = None
        self.fetch.side_effect = [{"jobs": [greenhouse(title="Accountant"), greenhouse(2, title="BI Analyst")]}]
        result = self.report(hint(title="Senior Reporting Analyst", department="Private SQL"))
        self.assertEqual(result["directory"], {"eligible": 1, "selected": ["greenhouse:sun"]})
        self.assertEqual(result["coverage"], {"directory": {"status": "ok", "accepted": 1}})
        self.assertEqual(jobs(result), {GH + "2": ("BI Analyst", "unverified")})
        self.assertEqual(result["jobs"][0]["application"]["mode"], "verify")
        self.assertEqual(self.evidence, [])
        self.assertNotIn("private", json.dumps(result).lower())
        self.https.assert_called_once_with("raw.githubusercontent.com", timeout=8)
        self.https.return_value.request.assert_called_once_with(
            "GET", "/ConorsCode/open-jobs-data/main/data/jobs.csv", headers={"Accept": "text/csv"})
        self.https.return_value.close.assert_called_once_with()
        self.fetch.assert_called_once_with(*SUN.args)
        self.http.assert_not_called()

    def test_three_official_apis_and_only_verified_descriptions(self):
        self.fetch.side_effect = [
            {"jobs": [dict(jobUrl=ASHBY, id=ID, title=ROLE, descriptionPlain="Employer text.")]},
            {"jobs": [greenhouse(1, id=2), greenhouse(2), greenhouse(2), greenhouse(3, content=""),
                      greenhouse(4, content="Job closed."),
                      greenhouse(5, absolute_url=GH.replace("sun", "sky") + "5")]},
            [dict(hostedUrl=LEVER, id=ID, text=ROLE, descriptionPlain="SQL")]]
        result = self.report(hint(), hint(platform="lever", number=ID, url=LEVER + "/apply"),
                             hint(platform="ashby", number=ASHBY, url=ASHBY + "/application"), crawl=True)
        self.assertEqual(result["directory"], {"eligible": 3, "selected": [
            "ashby:star", "greenhouse:sun", "lever:moon"]})
        self.assertEqual(self.fetch.call_args_list, [
            call("api.ashbyhq.com", "/posting-api/job-board/star"), SUN, MOON])
        self.assertEqual(jobs(result), {ASHBY: (ROLE, "open"), LEVER: (ROLE, "open"),
                                        GH + "3": (ROLE, "unverified"), GH + "4": (ROLE, "closed")})
        self.assertEqual(result["boards"], {"checked": 3, "verified": 2, "failed": 0})
        self.assertEqual(self.evidence, [("Employer text.", ASHBY), ("SQL", LEVER)])

    def test_unknown_unsafe_or_mismatched_hints_never_select_a_board(self):
        result = self.report(
            hint(title="Data Analysts", department="Data Analyst SQL"), hint("Upper"), hint("-bad"),
            hint("a" * 101), hint("sun%2Fother"), hint("../x"), hint(platform="workable"),
            hint(platform="lever"), hint(number="01"), hint(number=""), hint(number=GH + "1"),
            hint(url=GH.replace("https:", "http:") + "1"), hint(url=GH.replace(".io", ".io.invalid") + "1"),
            hint(url=GH.replace("https://", "https://user@") + "1"), hint(url="https://localhost/jobs/1"),
            hint(url="https://www.linkedin.com/jobs/view/1/"), hint(url=GH + "1%0A"),
            hint(platform="ashby", number=ID, url=LEVER),
            hint(platform="lever", number=LEVER, url=LEVER),
            hint(platform="ashby", number=ASHBY.replace("star", "other"), url=ASHBY),
            hint(platform="ashby", number=ASHBY + "?token=private", url=ASHBY),
            hint(platform="ashby", number=ID, url=ASHBY[:-1] + "d"))
        self.assertEqual(result["directory"], {"eligible": 0, "selected": []})
        self.assertEqual(result["coverage"], {"directory": {"status": "empty", "accepted": 0}})
        self.assertEqual((result["jobs"], self.evidence), ([], []))
        self.fetch.assert_not_called()

    def test_local_skill_ranking_deduplicates_and_rotates_through_tail(self):
        rows = [hint(f"org{n}") for n in range(7)]
        rows += [hint("org6", title="BI Analyst", department="SQL"), hint("org5", title="SQL Data Analyst")]
        self.fetch.side_effect = lambda *args: {"jobs": []}
        for turn, order in [(0, (5, 6, 0, 1, 2, 3)), (1, (4, 5, 6, 0, 1, 2)), (7, (5, 6, 0, 1, 2, 3))]:
            self.fetch.reset_mock()
            result = self.report(*reversed(rows), directory_round=turn)
            self.assertEqual(result["directory"], {
                "eligible": 7, "selected": [f"greenhouse:org{n}" for n in order]})
            self.assertEqual(self.fetch.call_args_list, [
                call("boards-api.greenhouse.io", f"/v1/boards/org{n}/jobs?content=true") for n in order])
            self.assertEqual(result["jobs"], [])

    def test_invalid_round_scope_and_offline_inputs_never_dispatch(self):
        guard = Mock(side_effect=AssertionError)
        self.assertEqual(routing.PROVIDERS, ("exa", "searxng", "himalayas", "directory", "boards"))
        for turn in (-1, True, 0.0, None, "2"):
            with self.subTest(turn=turn), self.assertRaises(ValueError):
                self.report(directory_round=turn, active=guard)
        for providers, ids in [(["directory"], ["lever:moon"]), (["directory", "directory"], []),
                               (["boards", "directory"], ["lever:moon"])]:
            with self.assertRaises(ValueError):
                self.report(providers=providers, board_ids=ids, active=guard)
        result = self.report(hits={"web": [hit(GH + "1")]}, active=guard, crawl=True)
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "unverified")})
        self.assertNotIn("directory", result)
        self.https.assert_not_called()
        self.fetch.assert_not_called()
        guard.assert_not_called()

    def test_bad_downloads_fail_closed_and_continue_to_pinned_boards(self):
        for raw, status in [
            (response(b"", 302, b"Location: https://private.invalid\r\n"), "failed"),
            (response(b"", 429), "rate_limited"), (TimeoutError("private"), "failed"),
            (response(b"", headers=b"Content-Length: 16777217\r\n"), "failed"),
            (response(data(hint()), headers=b"Content-Length: 4096\r\n"), "failed"),
            (response(b"private"), "failed"), (response(data(hint()) + b"\xff"), "failed"),
            (response(data(hint()) + b'"private'), "failed"),
            (response(data(hint(), ["private"])), "failed"),
            (response(data(hint(), hint(department="\x00"))), "failed"),
            (response(data(hint(), hint(title="x" * 4097))), "failed"),
            (response(data(hint()) + b"," * 16385), "failed"),
        ]:
            with self.subTest(raw=raw):
                self.https.reset_mock()
                self.https.return_value.getresponse.side_effect = [raw]
                self.fetch.reset_mock()
                self.fetch.side_effect = [{"jobs": [greenhouse()]}]
                result = self.report(providers=["directory", "boards"], board_ids=["greenhouse:sun"])
                self.assertEqual(result["coverage"], {"directory": {"status": status, "accepted": 0},
                                                      "boards": {"status": "ok", "accepted": 1}})
                self.assertEqual(result["directory"], {"eligible": 0, "selected": []})
                self.assertEqual(jobs(result), {GH + "1": (ROLE, "unverified")})
                self.assertNotIn("private", json.dumps(result).lower())
                self.https.assert_called_once()
                self.https.return_value.close.assert_called_once_with()
                self.fetch.assert_called_once_with(*SUN.args)

    def test_deadline_unannounced_bytes_and_logical_row_limit(self):
        for budget in (patch.object(boards, "monotonic", side_effect=[0, 16]),
                       patch.object(boards, "MAX_BYTES", len(data(hint()))),
                       patch.object(directory, "_MAX_ROWS", 1)):
            with budget:
                result = self.report(hint(), hint("sky"))
                self.assertEqual(result["coverage"], {"directory": {"status": "failed", "accepted": 0}})
                self.assertEqual(result["directory"], {"eligible": 0, "selected": []})
                self.fetch.assert_not_called()

    def test_revocation_before_directory_or_between_exchanges_cannot_resume(self):
        for allowed in (0, 1, 2):
            with self.subTest(allowed=allowed):
                self.https.reset_mock()
                self.fetch.reset_mock()
                self.fetch.side_effect = [{"jobs": []}]
                guard = Mock(side_effect=[True] * allowed + [False, True])
                result = self.report(hint(), hint("wave"), providers=["directory", "searxng", "boards"],
                                     board_ids=["lever:moon"], active=guard)
                self.assertEqual("directory" in result, allowed > 0)
                self.assertEqual(self.https.call_args_list,
                                 [call("raw.githubusercontent.com", timeout=8)] if allowed else [])
                self.assertEqual(self.fetch.call_args_list, [SUN] if allowed == 2 else [])
                self.assertEqual(result["coverage"]["boards"], {"status": "skipped", "accepted": 0})
                self.assertEqual((result["jobs"], self.evidence), ([], []))
                self.http.assert_not_called()

    def test_shared_board_snapshot_across_all_stages_and_late_closure(self):
        self.http.return_value.getresponse.return_value = reply({
            "results": [hit(GH + "1", "", content="Job closed."), hit(GH + "2")],
            "unresponsive_engines": [["example", "error"]]})
        self.fetch.side_effect = [{"jobs": [greenhouse(), greenhouse(2)]}, TimeoutError("private")]
        result = self.report(hint(), hint(platform="lever", number=ID, url=LEVER),
                             providers=["directory", "searxng", "boards"],
                             board_ids=["greenhouse:sun", "lever:moon"], crawl=True)
        self.assertEqual(self.fetch.call_args_list, [SUN, MOON])
        self.assertEqual(result["boards"], {"checked": 2, "verified": 1, "failed": 1})
        self.assertEqual(result["coverage"], {"directory": {"status": "partial", "accepted": 2},
                                              "searxng": {"status": "partial", "accepted": 0},
                                              "boards": {"status": "partial", "accepted": 0}})
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "closed"), GH + "2": (ROLE, "open")})
        self.assertEqual(self.evidence, [("Build reports with SQL.", GH + "2")])

    def test_index_throttle_blocks_only_that_board_provider_for_the_pass(self):
        self.http.return_value.getresponse.return_value = reply({"results": [hit(GH + "1")]})
        self.fetch.side_effect = [boards.BoardError("HTTP 429"), {"jobs": []}, []]
        result = self.report(hint(), hint("sky"), hint(platform="ashby", number=ID, url=ASHBY),
                             providers=["searxng", "directory", "boards"],
                             board_ids=["greenhouse:ice", "lever:moon"], crawl=True)
        self.assertEqual(self.fetch.call_args_list, [SUN, call("api.ashbyhq.com", "/posting-api/job-board/star"), MOON])
        self.assertEqual(result["coverage"], {"searxng": {"status": "partial", "accepted": 1},
                                              "directory": {"status": "rate_limited", "accepted": 0},
                                              "boards": {"status": "rate_limited", "accepted": 0}})
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "unverified")})
        self.assertEqual(self.evidence, [])

    def test_directory_does_not_spend_index_budget_and_verified_index_stops_fallback(self):
        self.http.return_value.getresponse.return_value = reply({"results": [hit(GH + "1")]})
        self.fetch.side_effect = [{"jobs": []}] * 6 + [{"jobs": [greenhouse()]}]
        result = self.report(*(hint(f"sample{i}") for i in range(6)),
                             providers=["directory", "searxng", "boards"], board_ids=["lever:moon"], crawl=True)
        self.assertEqual(self.fetch.call_args_list, [
            *(call("boards-api.greenhouse.io", f"/v1/boards/sample{i}/jobs?content=true") for i in range(6)), SUN])
        self.assertEqual(result["coverage"], {"directory": {"status": "empty", "accepted": 0},
                                              "searxng": {"status": "ok", "accepted": 1},
                                              "boards": {"status": "skipped", "accepted": 0}})
        self.assertEqual(self.evidence, [("Build reports with SQL.", GH + "1")])

    def test_first_verified_stage_stops_and_skipped_directory_has_no_selection(self):
        heading = "ServiceNow Business Analyst"
        self.fetch.side_effect = [{"jobs": [greenhouse(title=heading)]}, {"jobs": [greenhouse(title=heading)]}]
        self.https.return_value.getresponse.return_value = response(data(hint(title="ServiceNow ITSM Analyst")))
        result = hunt.report("ServiceNow Analyst", providers=["directory", "searxng"], crawl=True)
        self.assertEqual(jobs(result), {GH + "1": (heading, "open")})
        self.assertEqual(result["coverage"], {"directory": {"status": "ok", "accepted": 1},
                                              "searxng": {"status": "skipped", "accepted": 0}})
        self.http.assert_not_called()
        self.https.reset_mock()
        self.http.return_value.getresponse.return_value = reply({"results": [hit(GH + "1", heading)]})
        result = self.report(providers=["searxng", "directory"], crawl=True, role="ServiceNow Analyst")
        self.assertEqual(jobs(result), {GH + "1": (heading, "open")})
        self.assertEqual(result["coverage"]["directory"], {"status": "skipped", "accepted": 0})
        self.assertNotIn("directory", result)
        self.https.assert_not_called()
