"""Opted-in discovery against fictional, intercepted feeds only."""

from contextlib import chdir
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, call, patch
from urllib.parse import parse_qs, urlsplit

from jobhawk import boards, hunt, sources, webindex, workday
from test_boards import response


ROLE = "Data Analyst"
CV = "Casey Example\nprivate@example.invalid\nData Analyst\nBuilt dashboards in SQL. Testville."
GH = "https://job-boards.greenhouse.io/sun/jobs/"
ID = "ab123456-7890-abcd-ef00-123456789abc"
LEVER = "https://jobs.lever.co/moon/" + ID
LINK = "https://himalayas.app/companies/rain/jobs/analyst?utm_source=api&ref=sample"
HIMALAYAS = dict(companySlug="rain", companyName="Rain Example", applicationLink=LINK,
                 title=ROLE, description="<p>SQL</p>", expiryDate=2000000000,
                 locationRestrictions=["Exampleland"], timezoneRestrictions=[])
WEB = "https://sample.invalid/careers/analyst"
LI = "https://www.linkedin.com/jobs/view/321/"
WORKDAY = "https://sun.wd1.myworkdayjobs.com/en-US/Careers/job/Example/Analyst_R123"


def greenhouse(n=1, **fields):
    return dict({"title": ROLE, "id": n, "absolute_url": GH + str(n),
                 "location": {"name": "Remote"}, "content": "&lt;p&gt;Build reports with SQL.&lt;/p&gt;"}, **fields)


def hit(url, title=ROLE, **fields):
    return dict(url=url, title=title, **fields)


def reply(data, status=200):
    return response(json.dumps(data).encode(), status, b"Content-Type: application/json\r\n")


def jobs(result):
    return {j["url"]: (j["title"], j["decision"]["status"]) for j in result["jobs"]}


class FallbackTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(home))
        self.enterContext(patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Network disabled")))
        self.enterContext(patch("jobhawk.discovery.time", return_value=1800000000))
        self.extra = self.enterContext(patch.object(hunt, "find_spec", return_value=object()))
        self.http = self.enterContext(patch("http.client.HTTPConnection"))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.fetch_original = boards._fetch_json
        self.web_original, self.site_original = webindex.lookup, webindex.lookup_provider
        self.fetch = self.enterContext(patch.object(boards, "_fetch_json", side_effect=AssertionError))
        self.web = self.enterContext(patch.object(webindex, "lookup", side_effect=AssertionError))
        self.site = self.enterContext(patch.object(webindex, "lookup_provider", side_effect=AssertionError))
        self.wait = self.enterContext(patch.object(sources, "sleep"))
        self.evidence = []

    def report(self, providers, ids=None, **kwargs):
        return hunt.report(CV, providers=providers, board_ids=[] if ids is None else ids,
                           evidence=self.evidence, **kwargs)

    def searx(self, *rows, **data):
        self.http.return_value.getresponse.return_value = reply(dict(results=list(rows), **data))

    def test_scope_and_role_checked_before_access_and_supplied_is_offline(self):
        guard = Mock(side_effect=AssertionError)
        for providers, ids in [([], []), (["other"], []), (["boards"], []), (["exa"], ["lever:moon"]),
                               (["boards", "exa"], ["lever:moon"]), (["boards"], ["lever:https://bad.invalid"])]:
            with self.subTest(providers=providers), self.assertRaises(ValueError):
                self.report(providers, ids, crawl=True, active=guard)
        self.extra.assert_not_called()
        for role in ("private@example.invalid", type("Forged", (str,), {})(ROLE)):
            with self.assertRaises(ValueError):
                self.report(["searxng", "himalayas"], role=role)
        with self.assertRaises(ValueError):
            self.report(["searxng"], crawl=1)
        with self.assertRaises(ValueError):
            self.report(["searxng"], crawl=True, verify_workday=True)
        result = self.report(["exa", "searxng"], hits={"web": [hit(GH + "1")]}, crawl=True, active=guard)
        self.assertEqual((result["source"], jobs(result)), ("supplied", {GH + "1": (ROLE, "unverified")}))
        guard.assert_not_called()
        self.http.assert_not_called()
        self.https.assert_not_called()
        self.fetch.assert_not_called()

    def test_no_exa_manual_links_and_pinned_board_without_extra(self):
        self.extra.return_value = None
        self.searx(hit(LI), hit(WEB + "?token=private"), hit("http://127.0.0.1/"), hit(GH + "1"))
        self.fetch.side_effect = [{"jobs": [HIMALAYAS, dict(HIMALAYAS, applicationLink=LEVER)]},
                                  {"jobs": [greenhouse(), greenhouse(2, title="BI Analyst")]}]
        result = self.report(["searxng", "himalayas", "boards"], ["greenhouse:sun"])
        self.assertEqual(result["source"], "fallback")
        self.assertEqual(jobs(result), {url: (title, "unverified") for url, title in
                                        [(LI, ROLE), (WEB, ROLE), (LINK, ROLE), (GH + "1", ROLE),
                                         (GH + "2", "BI Analyst")]})
        self.assertEqual(self.evidence, [])
        self.assertIn("https://himalayas.app", result["attribution"])
        self.assertTrue(all(j["application"]["mode"] == "verify" for j in result["jobs"]))
        self.assertNotIn("private", json.dumps(result))
        self.http.assert_called_once_with("127.0.0.1", 8080, timeout=8)
        method, path = self.http.return_value.request.call_args.args
        self.assertEqual((method, path.split("?")[0]), ("GET", "/search"))
        self.assertEqual(parse_qs(urlsplit(path).query), {"format": ["json"], "q": ['"Data Analyst" job opening']})
        self.assertEqual(self.fetch.call_args_list, [
            call("himalayas.app", "/jobs/api/search?q=Data%20Analyst"),
            call("boards-api.greenhouse.io", "/v1/boards/sun/jobs?content=true")])
        self.http.return_value.close.assert_called_once()
        self.https.assert_not_called()
        self.web.assert_not_called()
        self.site.assert_not_called()

    def test_partial_exa_429_preserves_leads_and_healthy_verification_stops(self):
        self.web.side_effect = [[hit(WEB)]]
        self.site.side_effect = [[hit(GH + "1")], webindex.RateLimited("private")]
        self.searx(hit(GH + "2", content="Index text"), hit(WEB))
        self.fetch.side_effect = [{"jobs": [greenhouse(), greenhouse(2, title="Senior Data Analyst")]}]
        result = self.report(["exa", "searxng", "himalayas", "boards"], ["lever:moon"], crawl=True)
        self.assertEqual(list(result["coverage"].items()), [
            ("exa", {"status": "rate_limited", "accepted": 2}),
            ("searxng", {"status": "ok", "accepted": 1}),
            ("himalayas", {"status": "skipped", "accepted": 0}),
            ("boards", {"status": "skipped", "accepted": 0})])
        self.assertEqual(jobs(result), {WEB: (ROLE, "unverified"), GH + "1": (ROLE, "open"),
                                       GH + "2": ("Senior Data Analyst", "open")})
        self.assertEqual(self.evidence, [("Build reports with SQL.", GH + str(i)) for i in (1, 2)])
        self.assertEqual(self.site.call_args_list, [call(ROLE, "greenhouse"), call(ROLE, "ashby")])
        self.assertEqual(self.wait.call_args_list, [call(7), call(7)])
        self.fetch.assert_called_once()
        self.assertNotIn("private", json.dumps(result))

    def test_partial_exa_and_empty_index_continue_despite_one_verified_job(self):
        self.web.side_effect = [[hit(GH + "1")]]
        self.site.side_effect = [TimeoutError("private"), [], [], [], [], []]
        self.searx()
        self.fetch.side_effect = [{"jobs": [greenhouse()]}, {"jobs": [HIMALAYAS]}]
        result = self.report(["exa", "searxng", "himalayas"], crawl=True)
        self.assertEqual(result["coverage"], {"exa": {"status": "partial", "accepted": 1},
                                              "searxng": {"status": "empty", "accepted": 0},
                                              "himalayas": {"status": "ok", "accepted": 1}})
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "open"), LINK: (ROLE, "unverified")})
        self.assertNotIn("private", json.dumps(result))

    def test_raw_exa_throttle_and_ashby_snapshot_keep_first_credit_and_reject_missing_id(self):
        ashby = "https://jobs.ashbyhq.com/star/" + ID
        listing = dict(jobUrl=ashby, id=ID, title=ROLE, isListed=True, isRemote=True, descriptionPlain="SQL")
        missing = dict(listing, jobUrl=ashby[:-1] + "d")
        del missing["id"]
        text = f"Title: {ROLE}\nURL: {ashby}\nHighlights: Private index claims"
        self.https.return_value.getresponse.side_effect = [
            reply(dict(jsonrpc="2.0", id=1, result=dict(content=[dict(type="text", text=text)]))),
            reply({}, 429), reply({"jobs": [listing, missing, dict(listing, isListed=False)]})]
        self.web.side_effect = self.web_original
        self.site.side_effect = self.site_original
        self.fetch.side_effect = self.fetch_original
        result = self.report(["exa", "boards"], ["ashby:star"], crawl=True)
        self.assertEqual(self.https.call_args_list, [call("mcp.exa.ai", timeout=8)] * 2 +
                         [call("api.ashbyhq.com", timeout=8)])
        self.assertEqual(result["coverage"]["exa"], {"status": "rate_limited", "accepted": 1})
        self.assertEqual(jobs(result), {ashby: (ROLE, "open")})
        self.assertEqual(self.evidence, [("SQL", ashby)])

    def test_partial_local_index_malformed_rows_and_clashing_evidence(self):
        self.web.side_effect = [[hit(WEB)]]
        self.site.side_effect = webindex.RateLimited()
        self.searx(None, hit(WEB, content="Must work on-site."), hit(GH + "1"),
                   unresponsive_engines=[["private", "error"]])
        self.fetch.side_effect = [{"jobs": [greenhouse()]}, {"jobs": []}]
        result = hunt.report(CV + "\nRemote only", providers=["exa", "searxng", "himalayas"], crawl=True)
        self.assertEqual(result["coverage"]["searxng"], {"status": "partial", "accepted": 1})
        self.assertEqual(result["coverage"]["himalayas"]["status"], "empty")
        self.assertEqual({j["url"]: j["decision"]["constraints"] for j in result["jobs"]},
                         {WEB: "conflict", GH + "1": "clear"})
        self.assertNotIn("private", json.dumps(result))

    def test_pinned_boards_independent_and_employer_evidence_only(self):
        self.searx(hit(GH + "1", content="Index text"), hit(GH + "7"), hit(LI))
        self.fetch.side_effect = [{"jobs": [
            greenhouse(1, id=None), greenhouse(2, id="3"), greenhouse(3, title="Data Engineer"),
            greenhouse(4, absolute_url=GH.replace("sun", "other") + "4"), greenhouse(5, absolute_url=LEVER),
            greenhouse(6, location="a" * 501), greenhouse(7), greenhouse(7, title="Data Engineer"),
            greenhouse(8, content="x" * 100001), greenhouse(9, content="Job is closed."), greenhouse(10)]},
            TimeoutError("private"), [{"text": ROLE, "hostedUrl": LEVER, "id": ID, "categories": {"location": "Remote"},
                                       "descriptionPlain": "Develop reports.", "lists": [{"content": "<b>SQL</b>"}]}]]
        result = self.report(["searxng", "boards"], ["greenhouse:sun", "ashby:star", "lever:moon"], crawl=True)
        self.assertEqual([c.args[0] for c in self.fetch.call_args_list],
                         ["boards-api.greenhouse.io", "api.ashbyhq.com", "api.lever.co"])
        self.assertEqual(result["coverage"]["boards"]["status"], "partial")
        self.assertEqual(result["boards"], {"checked": 3, "verified": 2, "failed": 1})
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "unverified"), GH + "7": (ROLE, "unverified"),
                                       LI: (ROLE, "unverified"), GH + "9": (ROLE, "closed"),
                                       GH + "10": (ROLE, "open"), LEVER: (ROLE, "open")})
        self.assertCountEqual(self.evidence, [("Build reports with SQL.", GH + "10"), ("Develop reports. SQL", LEVER)])
        self.assertNotIn("private", json.dumps(result))

    def test_late_titleless_closure_vetoes_earlier_verified_and_direct_results(self):
        self.web.side_effect = [[hit(GH + "1")]]
        self.site.side_effect = webindex.RateLimited()
        self.searx(hit(GH + "1", "", content="Position filled."), hit(GH + "2", "", content="Job closed."))
        self.fetch.side_effect = [{"jobs": [greenhouse(), greenhouse(2)]}]
        result = self.report(["exa", "searxng", "boards"], ["greenhouse:sun"], crawl=True)
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "closed"), GH + "2": (ROLE, "closed")})
        self.assertEqual(self.evidence, [])
        self.fetch.assert_called_once()

    def test_board_throttle_and_failure_persist_into_direct_pass(self):
        self.searx(hit(GH + "1"), hit(LEVER))
        self.fetch.side_effect = [boards.BoardError("HTTP 429"), TimeoutError(), {"jobs": []}]
        result = self.report(["searxng", "boards"],
                             ["greenhouse:sun", "greenhouse:rain", "lever:moon", "ashby:star"], crawl=True)
        self.assertEqual(self.fetch.call_args_list, [
            call("boards-api.greenhouse.io", "/v1/boards/sun/jobs?content=true"),
            call("api.lever.co", "/v0/postings/moon?mode=json"),
            call("api.ashbyhq.com", "/posting-api/job-board/star")])
        self.assertEqual(result["coverage"]["boards"], {"status": "rate_limited", "accepted": 0})
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "unverified"), LEVER: (ROLE, "unverified")})

    def test_all_unavailable_safe_ordered_diagnostics(self):
        self.web.side_effect = webindex.RateLimited("private")
        self.http.return_value.getresponse.side_effect = TimeoutError("private")
        self.fetch.side_effect = [boards.BoardError("HTTP 429"), {"jobs": "private"}]
        result = self.report(["exa", "searxng", "himalayas", "boards"], ["greenhouse:sun"])
        self.assertEqual(result["coverage"], {key: {"status": status, "accepted": 0} for key, status in
                                              [("exa", "rate_limited"), ("searxng", "failed"),
                                               ("himalayas", "rate_limited"), ("boards", "failed")]})
        self.assertEqual((result["jobs"], self.evidence), ([], []))
        self.assertTrue(result["errors"])
        self.assertNotIn("private", json.dumps(result))
        self.site.assert_not_called()
        self.http.return_value.close.assert_called_once()

    def test_loopback_rejects_redirects_errors_wrong_type_size_invalid_json_and_deadline(self):
        for raw, expected in [
            (response(b"", 302, b"Location: https://private.invalid\r\n"), "failed"),
            (reply({}, 429), "rate_limited"), (reply({"results": "private"}), "failed"),
            (response(b'{"results":[]}', headers=b"Content-Type: text/html\r\n"), "failed"),
            (response(b"bad", headers=b"Content-Type: application/json\r\n"), "failed"),
            (response(b"", headers=b"Content-Type: application/json\r\nContent-Length: 1048577\r\n"), "failed"),
            (reply({"results": [None]}), "failed")]:
            with self.subTest(raw=raw):
                self.http.reset_mock()
                self.http.return_value.getresponse.return_value = raw
                result = self.report(["searxng"])
                self.assertEqual(result["coverage"]["searxng"], {"status": expected, "accepted": 0})
                self.assertNotIn("private", json.dumps(result))
                self.http.assert_called_once()
                self.http.return_value.close.assert_called_once()
        self.searx(hit(WEB))
        with patch.object(webindex, "monotonic", side_effect=[0, 20]):
            self.assertEqual(self.report(["searxng"])["coverage"]["searxng"]["status"], "failed")
        self.https.assert_not_called()

    def test_revocation_during_spacing_and_between_boards(self):
        enabled = [True]

        def revoke(*args):
            enabled[0] = False
            return {"jobs": [greenhouse()]}

        self.web.side_effect = [[hit(WEB)]]
        self.wait.side_effect = revoke
        result = self.report(["exa", "searxng"], active=lambda: enabled[0])
        self.assertEqual(result["coverage"]["searxng"], {"status": "skipped", "accepted": 0})
        self.site.assert_not_called()
        self.http.assert_not_called()
        enabled[0] = True
        self.fetch.side_effect = revoke
        self.report(["boards"], ["greenhouse:sun", "lever:moon"], active=lambda: enabled[0], crawl=True)
        self.fetch.assert_called_once_with("boards-api.greenhouse.io", "/v1/boards/sun/jobs?content=true")

    def test_scope_snapshot_and_revocation_during_verification(self):
        enabled, order, ids = [True], ["searxng", "boards"], ["lever:moon"]

        def read(*args):
            enabled[0] = False
            return {"jobs": []}

        self.searx(hit(GH + "1"), hit(LEVER))
        self.fetch.side_effect = read
        self.report(order, ids, crawl=True, active=lambda: enabled[0])
        self.fetch.assert_called_once()
        self.fetch.reset_mock()
        self.fetch.side_effect = [[]]

        def change_inputs():
            order[:] = ["exa"]
            ids[:] = ["lever:other"]
            return True

        self.searx()
        self.report(order, ids, active=change_inputs)
        self.fetch.assert_called_once_with("api.lever.co", "/v0/postings/moon?mode=json")

    def test_unavailable_authorization_cannot_resume_or_send_later_queries(self):
        self.searx(hit(GH + "1"))
        guard = Mock(side_effect=[True, OSError("private"), True])
        result = self.report(["searxng", "exa"], active=guard, crawl=True)
        self.assertEqual(jobs(result), {GH + "1": (ROLE, "unverified")})
        self.assertEqual(result["coverage"]["exa"], {"status": "skipped", "accepted": 0})
        self.assertNotIn("private", json.dumps(result))
        self.fetch.assert_not_called()
        self.web.assert_not_called()

    def test_six_checks_across_indexes_leave_a_separate_pinned_board_budget(self):
        urls = [GH.replace("sun", "rain" + str(n)) + "1" for n in range(8)]
        self.web.side_effect = [[hit(url) for url in urls[:4]]]
        self.site.side_effect = webindex.RateLimited()
        self.searx(*(hit(url) for url in urls[4:]))
        self.fetch.side_effect = [{"jobs": []}] * 6 + [{"jobs": [greenhouse()]}]
        result = self.report(["exa", "searxng", "boards"], ["greenhouse:sun"], crawl=True)
        self.assertEqual(self.fetch.call_args_list, [
            call("boards-api.greenhouse.io", f"/v1/boards/{slug}/jobs?content=true")
            for slug in [*(f"rain{n}" for n in range(6)), "sun"]])
        self.assertEqual(jobs(result), {**{url: (ROLE, "unverified") for url in urls}, GH + "1": (ROLE, "open")})

    def test_workday_locale_closure_vetoes_verified_job_even_without_heading(self):
        other = WORKDAY.replace("sun.", "rain.")
        localized = WORKDAY.replace("en-US", "fr-CA").replace("Analyst_", "Analyste_")
        for title in (ROLE, ""):
            with self.subTest(title=title):
                self.evidence.clear()
                self.web.side_effect = [[hit(WORKDAY + "?source=web"), hit(other)]]
                self.site.side_effect = webindex.RateLimited()
                self.searx(hit(localized + "?source=search", title, content="Position filled."))
                with patch.object(workday, "read", side_effect=lambda url:
                                  boards.Posting(ROLE, "Remote", url, "Employer SQL", "r123")) as read:
                    result = self.report(["exa", "searxng"], crawl=True, verify_workday=lambda *args: True)
                self.assertEqual(jobs(result), {WORKDAY: (ROLE, "closed"), other: (ROLE, "open")})
                self.assertEqual(next(j for j in result["jobs"] if j["url"] == WORKDAY)["application"]["mode"], "stop")
                self.assertEqual(self.evidence, [("Employer SQL", other)])
                self.assertEqual(read.call_args_list, [call(WORKDAY), call(other)])
                self.assertEqual(result["boards"], {"checked": 2, "verified": 1, "failed": 0})

    def test_workday_locales_share_one_read_and_capped_closure_prevents_it(self):
        localized = WORKDAY.replace("en-US", "fr-CA")
        self.searx(hit(WORKDAY), hit(localized))
        with patch.object(workday, "read", return_value=boards.Posting(ROLE, "Remote", WORKDAY, "SQL", "r123")) as read:
            result = self.report(["searxng"], crawl=True, verify_workday=lambda *args: True)
            read.assert_called_once_with(WORKDAY)
            self.assertEqual(jobs(result), {WORKDAY: (ROLE, "open")})
            self.evidence.clear()
            self.searx(hit(WORKDAY), *(hit(WEB + str(n)) for n in range(7)), hit(localized, content="Job closed."))
            result = self.report(["searxng"], crawl=True, verify_workday=lambda *args: True)
            read.assert_called_once_with(WORKDAY)
            self.assertEqual(jobs(result)[WORKDAY], (ROLE, "closed"))
            self.assertEqual(self.evidence, [])

    def test_workable_later_index_checks_new_codes_against_one_snapshot(self):
        base = "https://apply.workable.com/sun/j/"
        first, later, ambiguous = base + "A1/", base + "B2", base + "C3/"
        self.web.side_effect = [[hit(first)]]
        self.site.side_effect = webindex.RateLimited()
        self.searx(hit(later), hit(ambiguous))
        bad = dict(shortcode="C3", url=ambiguous, title=ROLE, description="Ambiguous")
        self.fetch.side_effect = [{"name": "Sun Example", "jobs": [
            dict(shortcode="A1", url=first, title=ROLE, description="Reports"),
            dict(shortcode="B2", url="https://apply.workable.com/j/B2/", title=ROLE, description="SQL"),
            bad, dict(bad, description="Conflicting details")]}]
        result = self.report(["exa", "searxng"], crawl=True)
        self.fetch.assert_called_once_with("apply.workable.com", "/api/v1/widget/accounts/sun?details=true")
        self.assertEqual(jobs(result), {first: (ROLE, "open"), later: (ROLE, "open"), ambiguous: (ROLE, "unverified")})
        self.assertEqual(self.evidence, [("Reports", first), ("SQL", later)])
        self.assertEqual(result["boards"], {"checked": 1, "verified": 2, "failed": 0})

    def test_workday_requires_approved_tenant_and_crawl(self):
        gate = Mock(return_value=False)
        posting = boards.Posting(ROLE, "Remote", WORKDAY, "Employer evidence", "r123")
        with patch.object(workday, "read", return_value=posting) as read:
            for crawl, approved in ((False, True), (True, False), (True, True)):
                self.searx(hit(WORKDAY), hit(WORKDAY.replace("wd1", "bad")))
                gate.return_value = approved
                result = self.report(["searxng"], verify_workday=gate, crawl=crawl)
                expected = "open" if crawl and approved else "unverified"
                self.assertEqual(jobs(result)[WORKDAY], (ROLE, expected))
            self.assertEqual(gate.call_args_list, [call("sun", WORKDAY)] * 2)
            read.assert_called_once_with(WORKDAY)
            self.assertEqual(self.evidence, [("Employer evidence", WORKDAY)])

    def test_workday_failure_stops_that_tenant_for_the_pass(self):
        self.searx(hit(WORKDAY), hit(WORKDAY + "4"), hit(WORKDAY.replace("sun.", "rain.")))
        with patch.object(workday, "read", side_effect=boards.BoardError("HTTP 429")) as read:
            result = self.report(["searxng"], verify_workday=lambda *args: True, crawl=True)
        self.assertEqual(read.call_args_list, [call(WORKDAY), call(WORKDAY.replace("sun.", "rain."))])
        self.assertEqual(result["boards"], {"checked": 2, "verified": 0, "failed": 2})
        self.assertEqual(self.evidence, [])

    def test_workday_gate_failure_preserves_prior_exa_throttle_and_leads(self):
        self.web.side_effect = [[hit(WORKDAY), hit(GH + "1")]]
        self.site.side_effect = webindex.RateLimited()
        self.fetch.side_effect = [{"jobs": [greenhouse()]}]
        with patch.object(workday, "read", side_effect=AssertionError):
            result = self.report(["exa"], crawl=True, verify_workday=Mock(side_effect=OSError("private")))
        self.assertEqual(result["coverage"]["exa"], {"status": "rate_limited", "accepted": 2})
        self.assertEqual(jobs(result), {WORKDAY: (ROLE, "unverified"), GH + "1": (ROLE, "open")})
        self.assertEqual(self.evidence, [("Build reports with SQL.", GH + "1")])
        self.assertNotIn("private", json.dumps(result))

    def test_manual_board_rows_cannot_displace_later_verified_matches(self):
        self.fetch.side_effect = [{"jobs": [greenhouse(n, content="") for n in range(50)]},
                                  [{"text": ROLE, "hostedUrl": LEVER, "id": ID, "descriptionPlain": "SQL"}]]
        result = self.report(["boards"], ["greenhouse:sun", "lever:moon"], crawl=True, limit=50)
        self.assertEqual(self.evidence, [("SQL", LEVER)])
        self.assertEqual(jobs(result), {**{GH + str(n): (ROLE, "unverified") for n in range(49)},
                                        LEVER: (ROLE, "open")})

    def test_rank_budget_keeps_verified_over_first_fifty_manual_leads(self):
        self.fetch.side_effect = [
            {"jobs": [dict(HIMALAYAS, applicationLink=LINK.replace("analyst", f"role-{n}")) for n in range(90)]},
            {"jobs": [greenhouse(1)]}]
        result = self.report(["himalayas", "boards"], ["greenhouse:sun"], crawl=True, limit=100)
        self.assertEqual(jobs(result), {**{LINK.replace("analyst", f"role-{n}"): (ROLE, "unverified")
                                          for n in range(49)}, GH + "1": (ROLE, "open")})
        self.assertEqual(self.evidence, [("Build reports with SQL.", GH + "1")])

    def test_himalayas_keeps_duplicate_closure_after_fifty_distinct_listings(self):
        links = [LINK.replace("analyst", f"role-{n}") for n in range(50)]
        self.fetch.side_effect = [{"jobs": [
            *(dict(HIMALAYAS, applicationLink=url) for url in links), HIMALAYAS,
            dict(HIMALAYAS, applicationLink=links[0] + "&ref=late", description="Position filled.")]}]
        result = self.report(["himalayas"], limit=50)
        self.assertEqual(jobs(result), {url: (ROLE, "closed" if url == links[0] else "unverified") for url in links})
        self.assertEqual(result["coverage"]["himalayas"], {"status": "ok", "accepted": 50})
        self.fetch.assert_called_once_with("himalayas.app", "/jobs/api/search?q=Data%20Analyst")

    def test_full_manual_page_shares_space_with_direct_discovery_and_keeps_closure(self):
        self.fetch.side_effect = [
            {"jobs": [HIMALAYAS, dict(HIMALAYAS, description="Position filled."),
                      *(dict(HIMALAYAS, applicationLink=LINK.replace("analyst", f"role-{n}")) for n in range(60))]},
            {"jobs": [greenhouse()]}]
        result = self.report(["himalayas", "boards"], ["greenhouse:sun"], limit=50)
        self.assertEqual(jobs(result), {**{LINK.replace("analyst", f"role-{n}"): (ROLE, "unverified")
                                          for n in range(48)}, LINK: (ROLE, "closed"), GH + "1": (ROLE, "unverified")})
        self.assertEqual(self.evidence, [])
