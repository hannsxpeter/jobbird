"""Fictional research grants and intercepted responses only."""

from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch
from urllib.parse import urlencode

from jobhawk import companies, dna, profiles, research_sources as sources, webindex
from test_companies import BODY, EMPLOYER, QUERY, TEXT, TRACK, URL, job
from test_webindex import response


ROUTE = ["wikipedia", "searxng"]
ROLE = '"Systems Analyst" typical responsibilities and qualifications'
ARTICLE = b'{"pages":[{"key":"Systems_analyst","excerpt":"<span>Systems</span> &amp; testing"}]}'
RESULT = b'{"results":[{"url":"https://paper.example/about","content":"A <b>catalog</b>."}]}'


def track(providers=ROUTE, *, research=True):
    queries = dna.queries(dna.build(TEXT, roles=[TRACK["title"]])) if research else []
    grant = dict(scope=sources.SCOPE, providers=providers,
                 requests=[sources.requests(q, providers) for q in queries])
    return dict(TRACK, queries=queries, research_grant=grant)


def prospects(providers=ROUTE):
    queries = companies.queries(["papersystems", "otherbank"])
    return dict(scope=sources.SCOPE, providers=providers, queries=queries,
                requests={k: sources.requests(q, providers) for k, q in queries.items()})


class ResearchTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("pathlib.Path.home", return_value=home))
        for name in ("socket.getaddrinfo", "socket.socket", "jobhawk.webindex._search"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.enterContext(patch("jobhawk.profiles.time.sleep"))
        self.wiki = self.enterContext(patch("http.client.HTTPSConnection"))
        self.local = self.enterContext(patch("http.client.HTTPConnection"))
        self.errors = []

    def refresh(self, current=None, **changes):
        args = dict(active=lambda: True, guard=lambda: nullcontext(True), jobs=[job()],
                    postings=[(BODY, URL)], research_providers=ROUTE, errors=self.errors)
        return profiles.refresh(TEXT, track() if current is None else current, **dict(args, **changes))

    def test_exact_requests_and_public_terms(self):
        self.assertEqual(sources.PROVIDERS, tuple(ROUTE))
        for query, term in (
            (ROLE, "Systems Analyst"),
            ('"Paper Systems" official business products and services', "Paper Systems"),
            ('"Paper Systems" "Systems Analyst" job duties careers', "Paper Systems Systems Analyst"),
            ('"Paper Systems" "Systems Analyst" aggregate comparable roles job descriptions', "Systems Analyst"),
            ('"Finch College" Computer Science academic program curriculum', "Finch College"),
            ('"Finch College" academic program curriculum', "Finch College"),
            ("Computer Science academic program curriculum", "Computer Science"),
            ('"CompTIA A+" credential issuer requirements', "CompTIA A+"),
            ('"Paper Foundation" volunteer programs and mission', "Paper Foundation"),
            (QUERY, "papersystems"),
        ):
            with self.subTest(query=query):
                self.assertEqual(list(sources.requests(query, ROUTE[::-1]).items()),
                                 [("searxng", query), ("wikipedia", term)])
        for bad in (None, "", ROLE + " private", '"Pat Example" typical responsibilities and qualifications',
                    '"Pat Example Inc" official business products and services',
                    "Canary academic program curriculum", '"name@paper.test" credential issuer requirements',
                    "https://example.org/in/person", "x" * 10000):
            self.assertEqual(sources.requests(bad, ROUTE), {})

    def test_strict_provider_validation(self):
        for bad in (None, [], "wikipedia", tuple(ROUTE), [None], [[]], ["exa"], ["Wikipedia"],
                    ["searxng", "searxng"], [*ROUTE, "custom"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sources.validate(bad)
            with self.assertRaises(ValueError):
                sources.requests(ROLE, bad)
            if bad is not None:
                with self.assertRaises(ValueError):
                    self.refresh(research_providers=bad)
        self.wiki.assert_not_called()
        self.local.assert_not_called()

    def test_bounded_separate_streams_and_vetted_sources(self):
        self.wiki.return_value.getresponse.side_effect = [response(ARTICLE), response(b'{"pages":[]}')]
        self.local.return_value.getresponse.return_value = response(RESULT)
        state = self.refresh(prospects=prospects())
        self.assertEqual(self.wiki.call_args_list, [call("en.wikipedia.org", timeout=8)] * 2)
        self.assertEqual([c.args for c in self.wiki.return_value.request.call_args_list], [
            ("GET", "/w/rest.php/v1/search/page?q=Systems+Analyst&limit=3"),
            ("GET", "/w/rest.php/v1/search/page?q=papersystems&limit=3")])
        self.assertIn("https://github.com/hannsxpeter/jobhawk",
                      self.wiki.return_value.request.call_args.kwargs["headers"]["User-Agent"])
        self.local.assert_called_once_with("127.0.0.1", 8080, timeout=8)
        self.assertEqual(self.local.return_value.request.call_args.args,
                         ("GET", "/search?" + urlencode({"q": QUERY, "format": "json"})))
        self.assertEqual(state["searched"], [ROLE])
        self.assertEqual(state["context"], [dict(topic=ROLE, url="https://en.wikipedia.org/wiki/Systems_analyst",
                                                 summary="Systems & testing")])
        self.assertEqual(state["prospective"]["jobs"][0]["sources"],
                         [dict(topic=QUERY, url="https://paper.example/about", summary="A catalog.")])
        self.assertEqual(state["roles"], dna.build(TEXT, roles=[TRACK["title"]])["roles"])
        self.assertEqual(state["confirmed"], [])
        self.assertEqual(self.errors, [])

    def test_invalid_past_grant_blocks_even_the_first_topic(self):
        current = track()
        grant = current["research_grant"]
        requests = grant["requests"]
        for bad in (None, {}, dict(grant, scope="old"), dict(grant, providers=ROUTE[::-1]),
                    dict(grant, requests=requests[:-1]), dict(grant, extra="yes"),
                    dict(grant, requests=[*requests[:-1], dict(requests[-1], searxng="other")])):
            state = self.refresh(dict(current, research_grant=bad))
            self.assertEqual(state["past"]["status"], "unavailable")
        self.refresh(dict(current, queries=[ROLE]))
        self.refresh(dict(TRACK, queries=current["queries"]))
        self.refresh(current, research_providers=None)
        self.wiki.assert_not_called()
        self.local.assert_not_called()

    def test_stale_history_preserves_exact_legacy_prospect_approval(self):
        stale = dict(TRACK, queries=[ROLE])
        self.assertNotEqual(stale["queries"], track()["queries"])
        approval = dict(scope=companies.SCOPE, queries={"papersystems": QUERY})
        with patch("jobhawk.webindex._search", return_value=[EMPLOYER]) as search:
            for options in (dict(limited=True), dict(guard=lambda: nullcontext(False))):
                self.refresh(stale, research_providers=None, prospects=approval, **options)
            search.assert_not_called()
            state = self.refresh(stale, research_providers=None, prospects=approval)
        self.assertEqual([json.loads(c.args[0])["params"]["arguments"]["query"]
                          for c in search.call_args_list], [QUERY])
        self.assertEqual(state["past"]["status"], "unavailable")
        self.assertEqual(state["searched"], [])
        self.assertEqual(state["prospective"]["status"], "done")

    def test_stale_history_requires_intact_custom_grants(self):
        current = track()
        current["queries"] = [ROLE]
        self.refresh(current, prospects=prospects())
        self.wiki.assert_not_called()
        current["research_grant"]["requests"] = [sources.requests(ROLE, ROUTE)]
        self.wiki.return_value.getresponse.return_value = response(ARTICLE)
        state = self.refresh(current, prospects=prospects())
        self.assertEqual([c.args for c in self.wiki.return_value.request.call_args_list],
                         [("GET", "/w/rest.php/v1/search/page?q=papersystems&limit=3")])
        self.local.assert_not_called()
        self.assertEqual(state["past"]["status"], "unavailable")
        self.assertEqual(state["searched"], [])
        self.assertEqual(state["prospective"]["status"], "done")

    def test_partial_prospect_grants_and_legacy_grants_do_not_authorize(self):
        approval = prospects()
        for bad in (dict(approval, scope="old"), dict(approval, providers=ROUTE[::-1]),
                    dict(approval, queries={"papersystems": QUERY}),
                    dict(approval, requests={"papersystems": approval["requests"]["papersystems"]}),
                    dict(approval, requests=dict(approval["requests"], otherbank={"searxng": QUERY})),
                    dict(scope=companies.SCOPE, queries=approval["queries"])):
            state = self.refresh(track(research=False), prospects=bad)
            self.assertEqual(state["prospective"]["jobs"][0]["sources"], [])
        self.wiki.assert_not_called()
        self.local.assert_not_called()

    def test_opt_out_and_unverified_or_different_board(self):
        current = track(research=False)
        state = self.refresh(current)
        self.assertEqual(state["past"]["status"], "local-only")
        self.assertEqual(state["prospective"]["jobs"][0]["status"], "local-only")
        other = URL.replace("papersystems", "papersystemsextra")
        state = self.refresh(current, prospects=prospects(), jobs=[job(other, company="papersystems"),
                             job(decision={"status": "unverified"})], postings=[(BODY, URL), (BODY, other)])
        self.assertEqual([(j["url"], j["status"]) for j in state["prospective"]["jobs"]],
                         [(other, "local-only")])
        self.wiki.assert_not_called()
        self.local.assert_not_called()

    def test_rate_limit_skips_same_service_for_prospects(self):
        self.wiki.return_value.getresponse.return_value = response(b"private", 429)
        self.local.return_value.getresponse.side_effect = [response(RESULT), response(RESULT)]
        state = self.refresh(prospects=prospects())
        self.wiki.assert_called_once()
        self.assertEqual([c.args for c in self.local.return_value.request.call_args_list],
                         [("GET", "/search?" + urlencode({"q": q, "format": "json"})) for q in (ROLE, QUERY)])
        self.assertEqual(state["searched"], [ROLE])
        self.assertEqual(state["prospective"]["status"], "done")
        self.assertIn("rate limited", str(self.errors))
        self.assertNotIn("private", str(self.errors))

    def test_disabled_services_and_failed_discovery(self):
        for options in (dict(limited=True), dict(unavailable=ROUTE), dict(unavailable=tuple(ROUTE))):
            state = self.refresh(prospects=prospects(), **options)
            self.assertEqual([state[k]["status"] for k in ("past", "prospective")], ["unavailable"] * 2)
        self.wiki.return_value.getresponse.return_value = response(ARTICLE)
        state = self.refresh(track(ROUTE[::-1]), unavailable=("searxng",), research_providers=ROUTE[::-1])
        self.assertEqual(state["searched"], [ROLE])
        self.wiki.assert_called_once()
        self.local.assert_not_called()

    def test_denied_dispatch_stops_fallback_and_prospects(self):
        events = []

        @contextmanager
        def dispatch():
            events.append("enter")
            yield len(events) == 1
            events.append("exit")

        def reply():
            self.assertEqual(events, ["enter"])
            return response(b'{"pages":[]}')

        self.wiki.return_value.getresponse.side_effect = reply
        state = self.refresh(guard=dispatch, prospects=prospects())
        self.assertEqual(events, ["enter", "exit", "enter", "exit"])
        self.assertEqual(state["searched"], [])
        self.assertEqual(state["employer_cache"], {})
        for guard in (None, lambda: nullcontext(1), lambda: nullcontext("yes")):
            self.refresh(guard=guard, jobs=None)
        self.wiki.assert_called_once()
        self.local.assert_not_called()

    def test_unavailable_guard_cannot_authorize_fallback(self):
        self.wiki.return_value.getresponse.return_value = response(b'{"pages":[]}')
        guard = Mock(side_effect=[nullcontext(True), OSError("private")])
        state = self.refresh(guard=guard, prospects=prospects())
        self.assertEqual(state["searched"], [])
        self.assertEqual(state["employer_cache"], {})
        self.assertEqual(state["prospective"]["jobs"][0]["matched"], ["SQL"])
        self.assertIn("authorization", str(self.errors))
        self.assertNotIn("private", str(self.errors))
        self.wiki.assert_called_once()
        self.local.assert_not_called()

    def test_failures_are_private_and_not_cached(self):
        self.wiki.return_value.getresponse.side_effect = OSError("private")
        self.local.return_value.getresponse.side_effect = TimeoutError("private")
        state = self.refresh(prospects=prospects())
        self.assertEqual(state["searched"], [])
        self.assertEqual(state["employer_cache"], {})
        self.assertNotIn("private", str(self.errors))
        self.assertEqual([state[k]["status"] for k in ("past", "prospective")], ["unavailable"] * 2)
        self.wiki.return_value.getresponse.side_effect = [response(ARTICLE), response(ARTICLE)]
        state = self.refresh(prospects=prospects())
        self.assertEqual(state["searched"], [ROLE])
        self.assertEqual(state["prospective"]["status"], "done")

    def test_failed_prospects_take_turns_and_remain_retryable(self):
        route = ["wikipedia"]
        current = track(route, research=False)
        other = URL.replace("papersystems", "otherbank")
        options = dict(research_providers=route, prospects=prospects(route), jobs=[job(), job(other)],
                       postings=[(BODY, URL), (BODY, other)])
        self.wiki.return_value.getresponse.side_effect = [
            response(b"", 503), response(b"", 429), response(b"", 503), response(ARTICLE), response(ARTICLE)]
        with patch("jobhawk.companies.time.time", return_value=100):
            for _ in range(3):
                state = self.refresh(current, **options)
                self.assertEqual(state["employer_cache"], {})
                self.assertEqual(state["prospective"]["status"], "unavailable")
            recovered = self.refresh(current, **options)
            final = self.refresh(current, **options)
        self.assertEqual([c.args for c in self.wiki.return_value.request.call_args_list], [
            ("GET", f"/w/rest.php/v1/search/page?q={name}&limit=3")
            for name in ("papersystems", "otherbank", "papersystems", "otherbank", "papersystems")])
        self.assertEqual(list(recovered["employer_cache"]), [QUERY.replace("papersystems", "otherbank")])
        self.assertEqual(final["prospective"]["status"], "done")
        self.local.assert_not_called()

    def test_outage_and_denied_dispatch_do_not_skip_prospect_turns(self):
        route = ["wikipedia"]
        current = track(route, research=False)
        other = URL.replace("papersystems", "otherbank")
        options = dict(research_providers=route, prospects=prospects(route), jobs=[job(), job(other)],
                       postings=[(BODY, URL), (BODY, other)])
        self.wiki.return_value.getresponse.side_effect = [
            response(b"", 503), response(b"", 429), response(ARTICLE), response(ARTICLE)]
        self.refresh(current, **options)
        outage = self.refresh(current, **options, unavailable=route)
        self.refresh(current, **options)
        # A dispatched history request cannot count for a denied prospect.
        guard = Mock(side_effect=[nullcontext(True), nullcontext(False)])
        denied = self.refresh(track(route), **options, guard=guard)
        recovered = self.refresh(current, **options)
        self.assertEqual([c.args for c in self.wiki.return_value.request.call_args_list], [
            ("GET", f"/w/rest.php/v1/search/page?q={name}&limit=3")
            for name in ("papersystems", "otherbank", "Systems+Analyst", "papersystems")])
        self.assertEqual(outage["employer_cache"], {})
        self.assertEqual(denied["employer_cache"], {})
        self.assertEqual(denied["searched"], [ROLE])
        self.assertEqual(list(recovered["employer_cache"]), [QUERY])
        self.local.assert_not_called()

    def test_route_changes_preserve_supplied_posting_questions_without_consent(self):
        saved = profiles.refresh(TEXT, TRACK, postings=[("Acceptance testing", "Supplied posting")])
        self.assertEqual([q["source"] for q in saved["questions"]], ["Supplied posting"])
        for route in (ROUTE, ROUTE[::-1]):
            state = self.refresh(track(route, research=False), research_providers=route, jobs=[], postings=[])
            self.assertEqual(state["questions"], saved["questions"])
            self.assertEqual(state["context"], [])
            self.assertEqual(state["employer_cache"], {})
        self.wiki.assert_not_called()
        self.local.assert_not_called()

    def test_cache_is_scoped_to_the_approved_route_even_after_offline_review(self):
        self.wiki.return_value.getresponse.side_effect = [response(ARTICLE), response(ARTICLE)]
        state = self.refresh(prospects=prospects())
        local = profiles.refresh(TEXT, TRACK)
        self.assertEqual(local["context"], state["context"])
        self.refresh(prospects=prospects(), active=None)
        self.assertEqual(self.wiki.call_args_list, [call("en.wikipedia.org", timeout=8)] * 2)
        self.local.return_value.getresponse.side_effect = [response(RESULT), response(RESULT)]
        route = ["searxng"]
        updated = self.refresh(track(route), research_providers=route, prospects=prospects(route))
        self.assertEqual(updated["searched"], [ROLE])
        self.assertEqual(updated["context"][0]["url"], "https://paper.example/about")
        self.assertEqual(updated["prospective"]["jobs"][0]["sources"][0]["url"], "https://paper.example/about")
        self.assertEqual(self.local.call_args_list, [call("127.0.0.1", 8080, timeout=8)] * 2)

    def test_invalid_responses_fall_back_without_following_links(self):
        replies = (response(b"", 302, headers=b"Location: https://redirect.example/\r\n"),
                   response(b"{}", media="text/html"), response(b'{"results":"bad"}'),
                   response(b'{"results":[],"unresponsive_engines":["hidden"]}'),
                   response(b"x" * (webindex.MAX_BYTES + 1)),
                   response(b'{"results":[{"url":"https://www.linkedin.com/jobs","content":"bad"},'
                            b'{"url":"https://bad.internal/","content":"private"},'
                            b'{"url":"https://paper.example/?token=private","content":"bad"}]}'))
        for n, reply in enumerate(replies):
            self.local.return_value.getresponse.return_value = reply
            self.wiki.return_value.getresponse.return_value = response(ARTICLE)
            route = ROUTE[::-1]
            state = self.refresh(dict(track(route), cv=dict(sha256=f"{n:064x}")), research_providers=route)
            self.assertEqual(state["context"][-1]["url"], "https://en.wikipedia.org/wiki/Systems_analyst")
            self.wiki.assert_called_once_with("en.wikipedia.org", timeout=8)
            self.local.assert_called_once_with("127.0.0.1", 8080, timeout=8)
            self.wiki.reset_mock()
            self.local.reset_mock()

    def test_only_three_wikipedia_articles_are_considered(self):
        self.wiki.return_value.getresponse.return_value = response(
            b'{"pages":[{"key":"../redirect","excerpt":"ignored"},'
            b'{"key":"User:Example","excerpt":"private"},'
            b'{"key":"Paper_College","description":"Public school. pat@paper.test"},'
            b'{"key":"Fourth","excerpt":"beyond the limit"}]}')
        state = self.refresh()
        self.assertEqual(state["context"], [dict(topic=ROLE, url="https://en.wikipedia.org/wiki/Paper_College",
                                                 summary="Public school.")])
        self.local.assert_not_called()
