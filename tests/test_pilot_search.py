"""Recurring discovery with fictional jobs, isolated state and intercepted I/O."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jobhawk import cli, pilot, plans, profiles, reports, research_sources, routing
from jobhawk.hunt import report as real_report
from test_autopilot import HIT


TEXT = "Experience\nSystems Analyst | Paper Museum | 2019 - 2022\nBuilt SQL dashboards for Canary."
IDS = ["lever:museum", "greenhouse:paper-studio"]


def result(source="fallback", jobs=(), **statuses):
    return dict(source=source, jobs=list(jobs), errors=[],
                coverage={p: dict(status=s, accepted=int(s == "ok")) for p, s in statuses.items()})


class PilotSearchTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for name in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.enterContext(patch("jobhawk.apply._terminal", return_value=True))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.enterContext(patch("jobhawk.apply.available", return_value=True))
        self.enterContext(patch("jobhawk.apply.contacts", return_value={"name": "Pat Example"}))
        self.enterContext(patch("jobhawk.apply._contact_field", return_value=""))
        self.enterContext(patch("jobhawk.resume.read_document", side_effect=lambda p: (p.read_bytes(), TEXT)))
        self.enterContext(patch("jobhawk.ats.assess", return_value=HIT["ats"]))
        self.enterContext(patch("jobhawk.profiles.time.sleep"))
        self.search = self.enterContext(patch("jobhawk.hunt.report"))
        self.lookup = self.enterContext(patch("jobhawk.webindex._search", return_value=[]))
        self.submit = self.enterContext(patch("jobhawk.engine.submit", return_value=("submitted", "Receipt.")))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.prompts = []
        self.decline = set()

        def ask(prompt, token):
            action = token.rsplit(" ", 1)[0]
            self.prompts.append((action, self.out.getvalue()))
            return action not in self.decline

        self.enterContext(patch("jobhawk.approval._ask", side_effect=ask))
        self.cv = self.home / "fiction.docx"
        self.cv.write_bytes(b"sample")
        self.path = self.home / "plan.json"
        self.track = dict(cv=self.cv.name, title="Systems Analyst", location="Remote")

    def setup(self, *args):
        self.prompts.clear()
        self.out.seek(0)
        self.out.truncate()
        try:
            return cli.main(["autopilot", "setup", *map(str, args)])
        except SystemExit as exc:
            return exc.code

    def enroll(self, **options):
        self.path.write_text(json.dumps(dict(tracks=[self.track], **options)), encoding="utf-8")
        self.assertEqual(self.setup("--plan", self.path), 0)
        return json.loads(plans.current()[1])

    def test_legacy_json_keeps_prompts_and_search_signature(self):
        plan = self.enroll()
        self.assertEqual([name for name, _ in self.prompts], ["RESEARCH", "ENABLE"])
        self.assertNotIn("search_providers", plan)
        self.assertNotIn("fallback_boards", plan)
        self.search.return_value = result("exa", web="ok")
        pilot.once()
        self.assertEqual(self.search.call_args.kwargs, dict(role="Systems Analyst", crawl=True, limit=50,
                                                           evidence=[], confirmed=[], verify_workday=None))
        self.lookup.assert_called_once()

    def test_cv_defaults_disclosed_at_enable_and_pinned(self):
        self.decline.add("RESEARCH")
        for args in ((self.cv,), ("--cv", self.cv)):
            with self.subTest(args=args):
                self.assertEqual(self.setup(*args), 0)
                self.assertEqual([name for name, _ in self.prompts], ["RESEARCH", "ENABLE"])
                disclosure = self.prompts[-1][1].split("Recurring discovery")[-1]
                for value in ("mcp.exa.ai", "https://himalayas.app", "Systems Analyst", *routing.DEFAULT_BOARDS):
                    self.assertIn(value, disclosure)
                plan = json.loads(plans.current()[1])
                self.assertEqual(plan["search_providers"], ["exa", "himalayas", "boards"])
                self.assertEqual(plan["fallback_boards"], list(routing.DEFAULT_BOARDS))
        self.search.assert_not_called()
        self.lookup.assert_not_called()

    def test_no_exa_preserves_both_local_passes_and_revocation(self):
        with patch("jobhawk.dna.queries", side_effect=AssertionError("Unexpected profile queries")):
            self.assertEqual(self.setup(self.cv, "--no-exa"), 0)
            self.assertEqual([name for name, _ in self.prompts], ["SEARCH", "ENABLE"])
            plan = json.loads(plans.current()[1])
            self.assertFalse(plan["research"])
            self.assertIsNone(plan["prospects"])
            self.assertEqual(plan["tracks"][0]["queries"], [])
            self.assertNotIn("mcp.exa.ai", self.out.getvalue())

            def discover(text, *, evidence, active, **kwargs):
                self.assertIs(active(), True)
                evidence.append(("Build SQL dashboards.", HIT["url"]))
                return result(jobs=[HIT], himalayas="empty", boards="ok")

            self.search.side_effect = discover
            with patch.object(routing, "DEFAULT_BOARDS", ("lever:other",)):
                report = pilot.once()
        args = self.search.call_args.kwargs
        self.assertEqual(args["providers"], ["himalayas", "boards"])
        self.assertEqual(args["board_ids"], list(routing.DEFAULT_BOARDS))
        self.assertEqual(args["role"], "Systems Analyst")
        self.assertEqual(report["research"], dict(past="local-only", prospective="local-only"))
        profile = json.loads(next(self.home.rglob("dna.json")).read_text(encoding="utf-8"))
        self.assertEqual([r["company"] for r in profile["past"]["roles"]], ["Paper Museum"])
        self.assertEqual([j["url"] for j in profile["prospective"]["jobs"]], [HIT["url"]])
        plans.stop()
        self.assertIs(args["active"](), False)
        self.lookup.assert_not_called()

    def test_cli_order_and_json_board_scope_before_consent(self):
        self.assertEqual(self.setup(self.cv, "--provider", "searxng", "--provider", "himalayas",
                                    "--provider", "boards"), 0)
        self.assertEqual([name for name, _ in self.prompts], ["SEARCH", "ENABLE"])
        first = self.prompts[0][1].split("Recurring discovery")[-1]
        self.assertIn("http://127.0.0.1:8080/search", first)
        self.assertIn("JSON", first)
        self.assertIn("upstream", first)
        self.assertIn("Systems Analyst", first)
        self.assertIn("https://himalayas.app", first)
        self.assertEqual(json.loads(plans.current()[1])["search_providers"], ["searxng", "himalayas", "boards"])
        self.track.update(title="Private role", search="Systems Analyst")
        plan = self.enroll(search_providers=["searxng", "boards"], fallback_boards=IDS)
        self.assertEqual([name for name, _ in self.prompts], ["SEARCH", "ENABLE"])
        disclosure = self.prompts[0][1].split("Recurring discovery")[-1]
        for label in ("api.lever.co", "boards-api.greenhouse.io", *IDS, "Systems Analyst"):
            self.assertIn(label, disclosure)
        self.assertNotIn("Private role", disclosure)
        self.assertNotIn("Canary", disclosure)
        self.assertEqual(plan["fallback_boards"], IDS)
        self.search.return_value = result(searxng="failed", boards="empty")
        pilot.once()
        self.assertEqual(self.search.call_args.kwargs["providers"], ["searxng", "boards"])
        self.assertEqual(self.search.call_args.kwargs["board_ids"], IDS)
        self.assertEqual(self.search.call_args.kwargs["role"], "Systems Analyst")
        self.lookup.assert_not_called()

    def test_cancel_leaves_the_original_plan_intact(self):
        self.enroll(research=False)
        original = plans.current()
        for prompt in ("SEARCH", "ENABLE"):
            self.decline = {prompt}
            self.assertEqual(self.setup(self.cv, "--no-exa"), 2)
            self.assertEqual(self.prompts[-1][0], prompt)
            self.assertEqual(plans.current(), original)
        self.search.assert_not_called()
        self.lookup.assert_not_called()

    def test_directory_round_counts_claims_per_track_and_waiting_does_not_advance(self):
        tracks = [self.track, dict(self.track, title="Project Manager")]
        self.path.write_text(json.dumps(dict(tracks=tracks, search_providers=["directory"])), encoding="utf-8")
        self.assertEqual(self.setup("--plan", self.path), 0)
        self.search.return_value = dict(result(directory="empty"), directory=dict(eligible=0, selected=[]))
        for n in range(4):
            with patch("time.time", return_value=plans.current()[3] + 1):
                self.assertEqual(pilot.once()["target"], tracks[n % 2]["title"])
                self.assertEqual(pilot.once()["mode"], "waiting")
        self.assertEqual([(c.kwargs["role"], c.kwargs["directory_round"], c.kwargs["board_ids"])
                          for c in self.search.call_args_list],
                         [(t["title"], n, []) for n in (0, 1) for t in tracks])
        with plans._state() as db:
            db.execute("UPDATE plan SET slot=-1")
        with self.assertRaises(ValueError):
            pilot.once()
        self.assertEqual(plans.current()[2], -1)
        self.lookup.assert_not_called()
        self.submit.assert_not_called()

    def test_custom_research_respects_discovery_failures_without_requiring_exa(self):
        providers = ["searxng", "wikipedia"]
        self.enroll(search_providers=["searxng", "exa", "boards"], fallback_boards=IDS,
                    research_providers=providers, research=False)
        with patch.object(profiles, "refresh", wraps=profiles.refresh) as refresh:
            for status in ("rate_limited", "failed", "skipped", "ok", "unexpected"):
                self.search.return_value = result(searxng=status, exa="skipped", boards="empty")
                with patch("time.time", return_value=plans.current()[3] + 1):
                    pilot.once()
                kwargs = refresh.call_args.kwargs
                self.assertIs(kwargs["limited"], status == "unexpected")
                self.assertEqual(kwargs["research_providers"], providers)
                blocked = ["searxng"] if status in ("rate_limited", "failed") else []
                self.assertEqual(list(kwargs["unavailable"]), blocked)
            self.search.side_effect = [result(searxng="failed", exa="rate_limited", boards="failed"), OSError]
            for _ in range(2):
                with patch("time.time", return_value=plans.current()[3] + 1):
                    pilot.once()
                self.assertIs(refresh.call_args.kwargs["limited"], True)
        self.lookup.assert_not_called()

    def test_saved_scope_is_rechecked_before_claiming_the_pass(self):
        self.enroll(search_providers=["boards"], fallback_boards=IDS)
        before = plans.current()
        with patch.object(routing, "PROVIDERS", ("exa",)), self.assertRaises(ValueError):
            pilot.once()
        self.assertEqual(plans.current(), before)
        self.search.assert_not_called()

    def test_conflicts_refused_before_approval(self):
        self.path.write_text(json.dumps(dict(tracks=[self.track])), encoding="utf-8")
        for args in ((self.cv, "--no-exa", "--research"), (self.cv, "--provider", "boards", "--research"),
                     (self.cv, "--no-exa", "--provider", "exa"), (self.cv, "--provider", "bad"),
                     (self.cv, "--provider", "exa", "--provider", "exa"),
                     (self.cv, "--provider", "boards", "--provider", "searxng"),
                     ("--plan", self.path, "--no-exa"), ("--plan", self.path, "--provider", "exa"),
                     ("--plan", self.path, "--cv", self.cv), (self.cv, "--cv", self.cv)):
            with self.subTest(args=args):
                self.assertEqual(self.setup(*args), 2)
                self.assertEqual(self.prompts, [])
        for options in (dict(fallback_boards=IDS), dict(search_providers=["himalayas"], research=True),
                        dict(search_providers=["boards"], prospect_boards=["museum"]),
                        dict(search_providers=["searxng"], fallback_boards=IDS),
                        *(dict(search_providers=p) for p in ([], None, "exa", [False], ["EXA"], ["unknown"],
                                                             ["boards", "exa"], ["exa", "exa"])),
                        *(dict(search_providers=["boards"], fallback_boards=b) for b in
                          ([], None, "lever:museum", ["ashby:Museum"], IDS * 2, ["https://example.org"]))):
            with self.subTest(options=options):
                self.path.write_text(json.dumps(dict(tracks=[self.track], **options)), encoding="utf-8")
                self.assertEqual(self.setup("--plan", self.path), 2)
                self.assertEqual(self.prompts, [])
        self.assertFalse((self.home / ".jobhawk").exists())
        self.search.assert_not_called()
        self.lookup.assert_not_called()

    def test_only_exa_availability_controls_approved_research(self):
        providers = ["exa", "himalayas"]
        plan = self.enroll(search_providers=providers, prospect_boards=["museum"])
        self.assertEqual(plan["fallback_boards"], [])
        self.assertEqual([name for name, _ in self.prompts], ["SEARCH", "RESEARCH", "PROSPECTS", "ENABLE"])
        expected = [plan["tracks"][0]["queries"][0], plan["prospects"]["queries"]["museum"]]

        def discover(text, *, evidence, **kwargs):
            evidence.append(("Build SQL dashboards.", HIT["url"]))
            return result(jobs=[HIT], exa=status, himalayas="rate_limited")

        for status in ("rate_limited", "failed", "skipped", "error"):
            self.search.side_effect = OSError("Private failure") if status == "error" else discover
            with patch("time.time", return_value=plans.current()[3] + 1):
                report = pilot.once()
            self.assertEqual(report["research"], dict(past="unavailable", prospective="unavailable"))
            self.assertNotIn("Private failure", str(report))
            self.lookup.assert_not_called()
        self.assertIn("Could not complete discovery", str(report["errors"]))
        status = "ok"
        self.search.side_effect = discover
        with patch("time.time", return_value=plans.current()[3] + 1):
            report = pilot.once()
        self.assertEqual([json.loads(call.args[0])["params"]["arguments"]["query"]
                          for call in self.lookup.call_args_list], expected)
        self.assertEqual(self.search.call_args.kwargs["board_ids"], [])
        self.assertIn("himalayas rate limited", reports.render(report))

    def test_no_crawl_direct_board_is_manual_only(self):
        self.enroll(search_providers=["boards"], fallback_boards=["lever:museum"], apply=True)
        self.search.side_effect = real_report
        listing = dict(id=HIT["url"].rsplit("/", 1)[1], hostedUrl=HIT["url"], text=HIT["title"],
                       categories={"location": "Remote"}, descriptionPlain="Build SQL dashboards.")
        with patch("jobhawk.hunt.find_spec", return_value=None), \
                patch("jobhawk.boards._fetch_json", return_value=[listing]) as fetch:
            report = pilot.once()
        fetch.assert_called_once_with("api.lever.co", "/v0/postings/museum?mode=json")
        self.assertIs(self.search.call_args.kwargs["crawl"], False)
        self.assertEqual(self.search.call_args.kwargs["evidence"], [])
        self.assertEqual([(j["url"], j["status"]) for j in report["jobs"]], [(HIT["url"], "manual")])
        profile = json.loads(next(self.home.rglob("dna.json")).read_text(encoding="utf-8"))
        self.assertEqual(profile["prospective"], dict(status="local-only", jobs=[]))
        self.lookup.assert_not_called()
        self.submit.assert_not_called()

    # check-tests: allow renamed from test_no_crawl_keeps_direct_board_evidence_local
    def test_no_crawl_holds_an_injected_open_job_without_verified_evidence(self):
        self.enroll(search_providers=["exa", "boards"], fallback_boards=IDS, research=False,
                    apply=True, prospect_boards=["museum"])

        def discover(text, *, evidence, **kwargs):
            evidence.append(("Build SQL dashboards.", HIT["url"]))
            return result(jobs=[HIT], exa="empty", boards="ok")

        self.search.side_effect = discover
        with patch("jobhawk.hunt.find_spec", return_value=None):
            report = pilot.once()
        self.assertIs(self.search.call_args.kwargs["crawl"], False)
        profile = json.loads(next(self.home.rglob("dna.json")).read_text(encoding="utf-8"))
        self.assertEqual(profile["prospective"]["jobs"], [])
        self.assertEqual(report["research"]["prospective"], "unavailable")
        self.assertEqual(report["jobs"][0]["status"], "held")
        self.lookup.assert_not_called()
        self.submit.assert_not_called()

    def test_missing_source_or_wrong_coverage_cannot_authorize_a_new_plan(self):
        self.enroll(apply=True, search_providers=["exa"])
        missing = result(jobs=[HIT], exa="ok")
        del missing["source"]
        for response in (missing, result(jobs=[HIT], boards="ok"), result(jobs=[HIT], exa="ok", boards="ok"),
                         result(jobs=[HIT], exa="unknown"), dict(result(jobs=[HIT]), coverage={"exa": None})):
            self.search.return_value = response
            with patch("time.time", return_value=plans.current()[3] + 1):
                report = pilot.once()
            self.assertTrue(report["errors"])
            self.lookup.assert_not_called()
            self.submit.assert_not_called()

    def test_untrusted_results_cannot_trigger_research_or_applications(self):
        for providers, wrong in ((["exa"], "exa"), (None, "fallback")):
            self.enroll(apply=True, **({"search_providers": providers} if providers else {}))
            for source in ("supplied", "unknown", None, wrong):
                with self.subTest(providers=providers, source=source):
                    self.search.return_value = result(source, [HIT], exa="ok")
                    with patch("time.time", return_value=plans.current()[3] + 1):
                        report = pilot.once()
                    self.assertTrue(report["errors"])
                    self.lookup.assert_not_called()
                    self.submit.assert_not_called()

    def test_fallback_only_uses_approved_application_scope(self):
        self.enroll(search_providers=["boards"], fallback_boards=IDS, apply=True)
        self.search.return_value = result(jobs=[HIT], boards="ok")
        report = pilot.once()
        self.assertEqual([(j["url"], j["status"]) for j in report["jobs"]], [(HIT["url"], "submitted")])
        self.submit.assert_called_once()
        self.assertEqual(self.submit.call_args.kwargs["platforms"], ["lever"])
        self.lookup.assert_not_called()

    def test_coverage_credit_and_manual_link_in_saved_and_delivered_reports(self):
        self.enroll(search_providers=list(routing.PROVIDERS), fallback_boards=IDS, research=False)
        url = "https://himalayas.app/companies/museum/jobs/analyst"
        job = dict(HIT, provider="himalayas", url=url, application=dict(mode="manual", instructions="Review."))
        response = result(jobs=[job], exa="rate_limited", searxng="failed", himalayas="ok",
                          directory="empty", boards="partial")
        response["directory"] = dict(eligible=18, selected=["lever:unlisted"])
        self.search.return_value = response
        report = pilot.once()
        self.assertEqual(report["coverage"], response["coverage"])
        self.assertEqual(pilot._latest(), report)
        self.assertIn("https://himalayas.app", report["attribution"])
        self.assertEqual([(j["url"], j["status"]) for j in report["jobs"]], [(url, "manual")])
        self.assertIn(report["attribution"], reports.rows(report)[1])
        for local in (True, False):
            rendered = reports.render(report, local=local)
            self.assertEqual(rendered.count(report["attribution"]), 1)
            for value in ("exa rate limited", "searxng failed", "himalayas ok", "1 accepted",
                          "directory empty", "boards partial", "Himalayas | https://himalayas.app", url):
                self.assertIn(value, rendered)
            for value in ("18 eligible", "lever:unlisted"):
                self.assertEqual(value in rendered, local)
                self.assertNotIn(value, str(reports.rows(report)))
        self.assertNotIn("Himalayas |", reports.render(result(himalayas="skipped")))
        legacy = result(web="ok", lever="ok", ashby="ok", greenhouse="ok", linkedin="ok", workable="ok")
        self.assertIn("2 more sources", reports.render(legacy))

    def test_setup_help_and_example(self):
        self.assertEqual(self.setup("--help"), 0)
        for option in ("--cv", "--no-exa", "--provider", "searxng", "himalayas", "boards",
                       "--discover-companies", "directory", "--research-provider", "wikipedia", "--prospect-board"):
            self.assertIn(option, self.out.getvalue())
        example = plans.read_json(Path(__file__).resolve().parents[1] / "autopilot.example.json")
        routing.validate(example["search_providers"], example["fallback_boards"])
        self.assertEqual(example["search_providers"], ["directory", "himalayas", "boards"])
        research_sources.validate(example["research_providers"])
        self.assertEqual(example["fallback_boards"], list(routing.DEFAULT_BOARDS))
