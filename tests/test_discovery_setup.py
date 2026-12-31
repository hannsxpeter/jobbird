"""Fictional directory previews, recurring grants and private research."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from jobhawk import cli, companies, dna, pilot, plans, reports, research_sources, routing
from test_autopilot import URL
from test_pilot_search import result
from test_webindex import response


TEXT = "Experience\nSystems Analyst | Paper Systems | 2019 - 2022\nBuilt SQL dashboards for private Canary."
CSV = "https://raw.githubusercontent.com/ConorsCode/open-jobs-data/main/data/jobs.csv"
WIKI = "https://en.wikipedia.org/w/rest.php/v1/search/page"
LOCAL = "http://127.0.0.1:8080/search"
DISCOVERY = ["directory", "himalayas", "boards"]
SELECTION = dict(eligible=1, selected=["lever:museum"])


class DiscoverySetupTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.cv = self.home / "fiction.txt"
        self.cv.write_text(TEXT, encoding="utf-8")
        self.path = self.home / "plan.json"
        self.track = dict(cv=self.cv.name, title="Systems Analyst")
        for name in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen",
                     "jobhawk.engine.submit", "jobhawk.webindex._search", "jobhawk.reports.email",
                     "jobhawk.reports.sheet", "http.client.HTTPConnection"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.enterContext(patch("jobhawk.apply._terminal", return_value=True))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.enterContext(patch("jobhawk.profiles.time.sleep"))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.prompts = {}
        self.decline = set()

        def confirm(prompt, token):
            scope = token.split()[0]
            self.prompts[scope] = self.out.getvalue()
            self.out.seek(0)
            self.out.truncate()
            return scope not in self.decline

        self.enterContext(patch("jobhawk.approval._ask", side_effect=confirm))

    def invoke(self, *args, code=0):
        self.prompts.clear()
        self.out.seek(0)
        self.out.truncate()
        try:
            status = cli.main(list(map(str, args)))
        except SystemExit as exc:
            status = exc.code
        self.assertEqual(status, code)
        return self.out.getvalue()

    def enroll(self, *args):
        self.invoke("autopilot", "setup", *args)
        self.https.assert_not_called()
        return json.loads(plans.current()[1])

    def test_preview_and_setup_have_the_same_explicit_order(self):
        for options, providers in ((["--discover-companies"], DISCOVERY),
                                   (["--no-exa", "--discover-companies"], DISCOVERY),
                                   (["--provider", "directory"], ["directory"])):
            with self.subTest(options=options):
                boards = list(routing.DEFAULT_BOARDS) if "boards" in providers else []
                preview = dict(result(**{p: "empty" for p in providers}), directory=SELECTION,
                               mode="scout", role="Systems Analyst", ranking="By fit")
                with patch("jobhawk.hunt.report", return_value=preview) as search:
                    output = self.invoke("scout", self.cv, *options)
                    search.assert_called_once_with(TEXT, hits=None, limit=10, crawl=False,
                                                   providers=providers, board_ids=boards)
                    self.assertIn("1 eligible", output)
                    self.assertIn("lever:museum", output)
                plan = self.enroll(self.cv, *options)
                self.assertEqual(list(self.prompts), ["SEARCH", "ENABLE"])
                self.assertEqual(plan["search_providers"], providers)
                self.assertEqual(plan["fallback_boards"], boards)
                self.assertNotIn("research_providers", plan)
                self.assertFalse(plan["apply"])
                disclosure = self.prompts["SEARCH"].split("Recurring discovery")[-1]
                for item in (CSV, "boards-api.greenhouse.io", "api.ashbyhq.com", "api.lever.co",
                             "up to 6", "rotate"):
                    self.assertIn(item, disclosure)
                self.assertNotIn("Canary", disclosure)
                self.assertNotIn("mcp.exa.ai", disclosure)

    def test_ambiguous_and_invalid_choices_fail_before_consent_or_reading_a_cv(self):
        with patch("jobhawk.resume.read_document", side_effect=AssertionError), \
                patch("jobhawk.resume.read_resume", side_effect=AssertionError):
            for flags in (["--provider", "directory"], ["--index", self.path]):
                self.invoke("scout", self.cv, *flags, "--discover-companies", code=2)
            for flags in ([self.cv, "--discover-companies", "--provider", "directory"],
                          [self.cv, "--discover-companies", "--research"], [self.cv, "--research-provider", "exa"],
                          [self.cv, "--research-provider", "wikipedia", "--research-provider", "wikipedia"],
                          [self.cv, "--no-exa", "--prospect-board", "museum"],
                          [self.cv, "--prospect-board", "bad.link"]):
                self.invoke("autopilot", "setup", *flags, code=2)
            self.path.write_text(json.dumps(dict(tracks=[self.track])), encoding="utf-8")
            for flags in (["--discover-companies"], ["--research-provider", "searxng"], ["--prospect-board", "museum"]):
                self.invoke("autopilot", "setup", "--plan", self.path, *flags, code=2)
            for providers in (None, [], "wikipedia", ["exa"], [True], ["searxng", "searxng"]):
                self.path.write_text(json.dumps(dict(tracks=[self.track], research_providers=providers)),
                                     encoding="utf-8")
                self.invoke("autopilot", "setup", "--plan", self.path, code=2)
        self.assertFalse((self.home / ".jobhawk").exists())
        self.https.assert_not_called()

    def test_exact_independent_grants_and_public_queries_before_each_prompt(self):
        providers = ["searxng", "wikipedia"]
        queries = dna.queries(dna.build(TEXT, roles=["Systems Analyst"]))
        proposed = companies.queries(["museum", "paper"])
        for decline in (set(), {"RESEARCH"}, {"PROSPECTS"}):
            self.decline = decline
            plan = self.enroll(self.cv, "--no-exa", "--research-provider", "searxng",
                               "--research-provider", "wikipedia", "--prospect-board", "Museum",
                               "--prospect-board", "paper")
            self.assertEqual(list(self.prompts), ["SEARCH", "RESEARCH", "PROSPECTS", "ENABLE"])
            self.assertEqual(plan["research_providers"], providers)
            self.assertEqual(plan["search_providers"], ["himalayas", "boards"])
            past = [research_sources.requests(q, providers) for q in queries]
            future = {k: research_sources.requests(q, providers) for k, q in proposed.items()}
            for scope, requests in (("RESEARCH", past), ("PROSPECTS", future.values())):
                prompt = self.prompts[scope]
                self.assertLess(prompt.index(LOCAL), prompt.index(WIKI))
                self.assertIn("upstream", prompt)
                self.assertNotIn("Canary", prompt)
                self.assertNotIn("Exa", prompt)
                for request in requests:
                    for query in request.values():
                        self.assertIn(query, prompt.splitlines())
            track, = plan["tracks"]
            self.assertEqual(track["queries"], [] if "RESEARCH" in decline else queries)
            self.assertEqual(track["research_grant"], dict(scope=research_sources.SCOPE, providers=providers,
                                                           requests=[] if "RESEARCH" in decline else past))
            self.assertEqual(plan["prospects"], None if "PROSPECTS" in decline else dict(
                scope=research_sources.SCOPE, providers=providers, requests=future, queries=proposed))

    def test_saved_grant_and_provider_changes_cannot_reuse_an_approval(self):
        self.enroll(self.cv, "--provider", "directory", "--research-provider", "wikipedia",
                    "--prospect-board", "museum")
        before = plans.current()
        with patch.object(research_sources, "SCOPE", "changed"), self.assertRaises(ValueError):
            pilot.once()
        with patch.object(companies, "TEMPLATE", '"{account}" different query'), self.assertRaises(ValueError):
            pilot.once()
        self.assertEqual(plans.current(), before)
        with plans._state() as db:
            db.execute("UPDATE plan SET settings=replace(settings, 'wikipedia', 'searxng')")
        with self.assertRaises(ValueError):
            pilot.once()
        self.https.assert_not_called()

    def test_legacy_cli_prospect_uses_only_the_legacy_grant(self):
        plan = self.enroll(self.cv, "--prospect-board", "museum")
        self.assertEqual(list(self.prompts), ["RESEARCH", "PROSPECTS", "ENABLE"])
        self.assertNotIn("research_providers", plan)
        self.assertNotIn("research_grant", plan["tracks"][0])
        self.assertEqual(plan["prospects"], dict(scope=companies.SCOPE, queries=companies.queries(["museum"])))
        for action in ("RESEARCH", "PROSPECTS"):
            self.assertIn("https://mcp.exa.ai", self.prompts[action])
            self.assertNotIn(WIKI, self.prompts[action])

    def feed(self):
        uid = URL.rsplit("/", 1)[1]
        csv = ("company,platform,jobId,title,department,locations,isRemote,employmentType,applyUrl,postedAt,scrapedAt\n"
               f"Untrusted,lever,{uid},Systems Analyst,SQL,Remote,true,FullTime,{URL},2030-01-01,2030-01-02\n")
        listing = dict(id=uid, hostedUrl=URL, text="Systems Analyst", categories={"location": "Remote"},
                       descriptionPlain="Build SQL dashboards and run acceptance tests.")
        return [response(csv.encode(), media="text/csv"), response(json.dumps([listing]).encode())]

    def test_saved_plan_reads_only_selected_hosts_and_keeps_research_private(self):
        self.path.write_text(json.dumps(dict(tracks=[self.track], search_providers=["directory"],
                                             research_providers=["wikipedia"], prospect_boards=["museum"])),
                             encoding="utf-8")
        plan = self.enroll("--plan", self.path)
        self.assertEqual(list(self.prompts), ["SEARCH", "RESEARCH", "PROSPECTS", "ENABLE"])
        self.assertEqual(plan["fallback_boards"], [])
        self.assertIn(CSV, self.prompts["SEARCH"])
        wiki = {"pages": [dict(key="Fictional_Archive", title="Fictional Archive",
                              excerpt="Private research result.", description="A fictional archive.")]}
        self.https.return_value.getresponse.side_effect = [
            *self.feed(), response(json.dumps(wiki).encode()), response(json.dumps(wiki).encode())]
        report = pilot.once()
        self.assertEqual(report["directory"], SELECTION)
        self.assertEqual(report["coverage"], {"directory": dict(status="ok", accepted=1)})
        self.assertEqual([job["url"] for job in report["jobs"]], [URL])
        self.assertEqual(pilot._latest(), report)
        hosts = [c.args[0] for c in self.https.call_args_list]
        calls = self.https.return_value.request.call_args_list
        self.assertEqual(hosts, ["raw.githubusercontent.com", "api.lever.co", "en.wikipedia.org", "en.wikipedia.org"])
        self.assertEqual([c.args[:2] for c in calls[:2]], [("GET", urlsplit(CSV).path),
                                                            ("GET", "/v0/postings/museum?mode=json")])
        for call, query, action in zip(calls[2:], ["Systems Analyst", "museum"], ["RESEARCH", "PROSPECTS"],
                                       strict=True):
            path = urlsplit(call.args[1])
            self.assertEqual((call.args[0], path.path, parse_qs(path.query)["q"]), ("GET", urlsplit(WIKI).path, [query]))
            self.assertIn(query, self.prompts[action].splitlines())
        snapshot = json.loads(next(self.home.rglob("dna.json")).read_text(encoding="utf-8"))
        self.assertEqual(snapshot["prospective"]["jobs"][0]["company"], "museum")
        self.assertIn("Fictional_Archive", str(snapshot["context"]))
        self.assertIn("Fictional_Archive", str(snapshot["prospective"]))
        for private in ("Canary", "Fictional_Archive", "Paper Systems", "Untrusted"):
            self.assertNotIn(private, str(report))
            self.assertNotIn(private, str(calls))
        self.assertNotIn("lever:museum", reports.render(report, local=False))
        plans.stop()
        with self.assertRaises(ValueError):
            pilot.once()
        self.assertEqual(self.https.call_count, 4)

    def test_directory_evidence_requires_crawl_and_never_enrolls_a_prospect(self):
        self.enroll(self.cv, "--discover-companies")
        self.https.return_value.getresponse.side_effect = self.feed()
        self.assertEqual(pilot.once()["research"], dict(past="local-only", prospective="local-only"))
        path = next(self.home.rglob("dna.json"))
        jobs = json.loads(path.read_text(encoding="utf-8"))["prospective"]["jobs"]
        self.assertEqual([(j["company"], j["status"]) for j in jobs], [("museum", "local-only")])
        self.assertEqual(self.https.call_count, 2)
        self.https.reset_mock()
        self.decline.add("RESEARCH")
        self.enroll(self.cv, "--provider", "directory", "--research-provider", "wikipedia",
                    "--prospect-board", "museum")
        self.https.return_value.getresponse.side_effect = self.feed()
        with patch("jobhawk.hunt.find_spec", return_value=None), patch("time.time", return_value=plans.current()[3] + 1):
            report = pilot.once()
        self.assertEqual([(j["url"], j["status"]) for j in report["jobs"]], [(URL, "manual")])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["prospective"]["jobs"], [])
        self.assertEqual(self.https.call_count, 2)

    def test_stop_after_discovery_blocks_both_approved_research_passes(self):
        self.enroll(self.cv, "--discover-companies", "--no-exa", "--research-provider", "wikipedia",
                    "--prospect-board", "museum")
        self.https.return_value.getresponse.side_effect = self.feed()
        with patch("jobhawk.profiles.time.sleep", side_effect=lambda delay: plans.stop()):
            report = pilot.once()
        self.assertIsNone(plans.current()[0])
        self.assertEqual(report["research"], dict(past="unavailable", prospective="unavailable"))
        self.assertEqual([c.args[0] for c in self.https.call_args_list], ["raw.githubusercontent.com", "api.lever.co"])
