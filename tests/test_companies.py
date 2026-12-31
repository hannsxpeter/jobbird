"""Fictional profile and verified employer research. Block all real transports."""

from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from jobhawk import cli, companies, dna, pilot, plans, profiles, webindex


TEXT = """Experience
Systems Analyst | Paper Systems | 2019 - 2022
Built SQL dashboards for the private Canary rollout.
Data Analyst | Pineford Bank | 2014 - 2018
Reconciled monthly reports."""
URL = "https://jobs.lever.co/papersystems/aa000000-11bb-22cc-33dd-000000000000"
BODY = "Build SQL dashboards and run acceptance tests. Python required."
OTHER = URL.replace("aa000000", "ab000000")
QUERY = '"papersystems" official products services and priorities'
HISTORY = dict(url="https://past.example/about", snippet="Archive team handles acceptance testing.")
EMPLOYER = dict(url="https://paper.example/about", snippet="Developing a public catalog.")
TRACK = dict(cv=dict(sha256="b" * 64), title="Systems Analyst")


def job(url=URL, **fields):
    return dict(dict(url=url, company=url.split("/")[3], title="Systems Analyst", provider="lever",
                     location="Remote", decision=dict(status="open", fit="strong", route="form",
                     constraints="clear", effort="low", next_step="Read it.", fit_reason="Shared duties."),
                     application=dict(mode="assisted", instructions="Review."),
                     ats=dict(status="ready", fixes=[]),
                     suitability=dict(ready=False, matched=["SQL"], outlook="possible",
                                      explanation="Check tools.", gaps=[dict(requirement="Python",
                                      blocking=True, action="Check.")])), **fields)


class CompanyTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("pathlib.Path.home", return_value=home))
        self.home = home
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("DNS")))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("network")))
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch("jobhawk.apply._terminal", return_value=True))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.sleep = self.enterContext(patch("jobhawk.profiles.time.sleep"))
        self.lookup = self.enterContext(patch("jobhawk.webindex._search", return_value=[EMPLOYER]))
        self.cv = home / "fictional.txt"
        self.cv.write_text(TEXT, encoding="utf-8")
        self.jobs, self.postings = [job()], [(BODY, URL)]
        self.source, self.status = "exa", "ok"
        self.enterContext(patch("jobhawk.hunt.report", side_effect=self.search))
        self.enterContext(patch("jobhawk.engine.submit", side_effect=AssertionError("submit")))

    def search(self, *args, evidence, **kwargs):
        evidence.extend(self.postings)
        return dict(source=self.source, jobs=self.jobs, coverage={"web": {"status": self.status}}, errors=[])

    def setup_plan(self, *approvals, **options):
        path = self.home / "plan.json"
        path.write_text(json.dumps(dict(tracks=[dict(cv=self.cv.name, title=TRACK["title"])], **options)),
                        encoding="utf-8")
        with patch("jobhawk.approval._ask", side_effect=lambda prompt, token:
                   token.split()[0] in (*approvals, "ENABLE")) as ask:
            self.assertEqual(cli.main(["autopilot", "setup", "--plan", str(path)]), 0)
        self.assertEqual(ask.call_args.args[1].split()[0], "ENABLE")
        return [c.args[1].split()[0] for c in ask.call_args_list]

    def snapshot(self):
        return json.loads(next(self.home.rglob("dna.json")).read_text(encoding="utf-8"))

    def sent(self):
        return [json.loads(c.args[0])["params"]["arguments"]["query"] for c in self.lookup.call_args_list]

    # check-tests: allow renamed from test_default_offers_two_independent_scopes_then_local_only
    def test_default_runs_both_local_passes_without_a_prospect_list(self):
        self.assertEqual(self.setup_plan(), ["RESEARCH", "ENABLE"])
        output = self.output.getvalue()
        self.assertIn('Paper Systems', output)
        self.assertIn("Exa", output)
        self.assertIn("verified", output)
        self.assertIn("prospect_boards", output)
        self.assertNotIn("{account}", output)
        self.assertIn("local-only", output)
        plan = json.loads(plans.current()[1])
        self.assertFalse(plan["research"])
        self.assertEqual(plan["tracks"][0]["queries"], [])
        self.assertFalse(plan["prospects"])
        self.assertEqual(self.snapshot()["past"]["status"], "local-only")
        self.jobs.append(job(OTHER, title="Data Analyst"))
        self.postings.insert(0, ("Maintain Tableau reports.", OTHER))
        report = pilot.once()
        snapshot = self.snapshot()
        self.assertEqual([(r["company"], r["title"], r["source_lines"]) for r in snapshot["past"]["roles"]],
                         [("Paper Systems", "Systems Analyst", [2, 3]), ("Pineford Bank", "Data Analyst", [4, 5])])
        self.assertIn("requirement", snapshot["past"]["roles"][0]["prompt"])
        first, second = snapshot["prospective"]["jobs"]
        self.assertEqual((first["url"], first["mentioned"], first["matched"], first["check"]),
                         (URL, ["SQL", "Python"], ["SQL"], ["Python"]))
        self.assertIn("Python", first["prompt"])
        self.assertEqual((second["url"], second["mentioned"], second["matched"]), (OTHER, ["Tableau"], []))
        self.assertEqual(report["research"], {"past": "local-only", "prospective": "local-only"})
        self.lookup.assert_not_called()

    def test_simple_setup_enter_skips_and_explicit_history_is_still_separate(self):
        with patch("jobhawk.plans.secrets.token_hex", side_effect=lambda n: "a" * (2 * n)), \
                patch("sys.stdin", StringIO("\nENABLE aaaaaaaaaa\n")):
            self.assertEqual(cli.main(["autopilot", "setup", str(self.cv)]), 0)
        self.assertFalse(json.loads(plans.current()[1])["prospects"])
        self.assertEqual(self.setup_plan("RESEARCH", research=True, prospect_boards=["papersystems"]),
                         ["RESEARCH", "PROSPECTS", "ENABLE"])
        plan = json.loads(plans.current()[1])
        self.assertFalse(plan["prospects"])
        self.assertEqual(plan["tracks"][0]["queries"], dna.queries(dna.build(TEXT, roles=[TRACK["title"]])))
        self.lookup.assert_not_called()

    def test_only_exact_queries_shown_before_approval_can_leave(self):
        path = self.home / "plan.json"
        path.write_text(json.dumps(dict(tracks=[dict(cv=self.cv.name, title=TRACK["title"])],
                                        prospect_boards=["PaperSystems", "OtherBank"])), encoding="utf-8")
        expected = [QUERY, QUERY.replace("papersystems", "otherbank")]

        def approve(prompt, token):
            if token.startswith("PROSPECTS "):
                output = self.output.getvalue()
                self.assertIn("Exa", output)
                self.assertNotIn("{account}", output)
                self.assertEqual([s for s in output.splitlines() if s in expected], expected)
            return token.split()[0] in ("PROSPECTS", "ENABLE")

        with patch("jobhawk.approval._ask", side_effect=approve) as ask:
            self.assertEqual(cli.main(["autopilot", "setup", "--plan", str(path)]), 0)
        self.assertEqual([c.args[1].split()[0] for c in ask.call_args_list],
                         ["RESEARCH", "PROSPECTS", "ENABLE"])
        self.lookup.assert_not_called()
        self.assertEqual(json.loads(plans.current()[1])["prospects"]["queries"],
                         dict(zip(("papersystems", "otherbank"), expected)))
        # A newly discovered account cannot borrow an approved display name or partial match.
        extra = URL.replace("papersystems", "papersystemsextra")
        self.jobs.insert(0, job(extra, company="papersystems"))
        self.postings.append((BODY, extra))
        report = pilot.once()
        self.assertEqual(self.sent(), [QUERY])
        self.assertEqual([(j["company"], j["status"]) for j in self.snapshot()["prospective"]["jobs"]],
                         [("papersystemsextra", "local-only"), ("papersystems", "done")])
        with patch("time.time", return_value=report["next_check"] + 1):
            pilot.once()
        self.assertEqual(self.sent(), [QUERY])

    def test_no_list_or_declined_list_never_authorizes_even_after_discovery(self):
        for options in ({}, {"prospect_boards": []}, {"prospect_boards": ["papersystems"]}):
            with self.subTest(options=options):
                prompts = self.setup_plan(research=False, **options)
                self.assertEqual(prompts, ["PROSPECTS", "ENABLE"] if options.get("prospect_boards")
                                 else ["ENABLE"])
                self.assertFalse(json.loads(plans.current()[1])["prospects"])
                with patch("time.time", return_value=plans.current()[3] + 1):
                    self.assertEqual(pilot.once()["research"]["prospective"], "local-only")
                self.assertEqual(self.snapshot()["prospective"]["jobs"][0]["company"], "papersystems")
                self.lookup.assert_not_called()
        self.output.seek(0)
        self.output.truncate()
        self.assertEqual(cli.main(["profile", str(self.cv), "--role", TRACK["title"], "--save"]), 0)
        self.assertIn("prospect_boards", self.output.getvalue())
        self.assertIn("papersystems", self.output.getvalue())
        self.lookup.assert_not_called()

    def test_invalid_board_lists_are_rejected_before_consent(self):
        path = self.home / "plan.json"
        too_many = ["board" + chr(97 + i) for i in range(13)]
        with patch("jobhawk.approval._ask", return_value=True) as ask, redirect_stderr(StringIO()):
            for boards in (True, None, "papersystems", {}, [None], [True], [1], [["paper"]], ["a"],
                           ["b" * 41], ["Paper", "paper"], ["paper "], ["paper-bank"], ["pápér"],
                           ["paper\n"], ["1234"], ['paper" site:private'], [QUERY], too_many):
                with self.subTest(boards=boards):
                    path.write_text(json.dumps(dict(tracks=[dict(cv=self.cv.name)],
                                                    prospect_boards=boards)), encoding="utf-8")
                    self.assertEqual(cli.main(["autopilot", "setup", "--plan", str(path)]), 2)
        ask.assert_not_called()
        self.lookup.assert_not_called()
        self.assertFalse((self.home / ".jobhawk").exists())

    def test_changed_query_or_replaced_scope_cannot_reuse_authority_or_cache(self):
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        with patch("jobhawk.companies.TEMPLATE", '"{account}" different query'):
            self.assertEqual(pilot.once()["research"]["prospective"], "local-only")
        self.lookup.assert_not_called()
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        with patch("time.time", return_value=plans.current()[3] + 1):
            pilot.once()
        self.assertEqual(self.sent(), [QUERY])
        self.setup_plan("PROSPECTS", prospect_boards=["otherbank"])
        with patch("time.time", return_value=plans.current()[3] + 1):
            self.assertEqual(pilot.once()["research"]["prospective"], "local-only")
        self.assertEqual(self.snapshot()["prospective"]["jobs"][0]["sources"], [])
        self.assertEqual(self.sent(), [QUERY])

    def test_public_passes_are_distinct_bounded_and_private_even_for_same_employer(self):
        mail = dict(service="outlook", account="paper_1", report_to="me@paper.test")
        sheet = dict(account="paper_2", spreadsheet_id="a" * 40, tab="Jobs")
        self.setup_plan("RESEARCH", "PROSPECTS", "EMAIL", "SHEET", prospect_boards=["papersystems"],
                        mail=mail, sheet=sheet)
        self.lookup.assert_not_called()
        self.assertEqual(self.snapshot()["past"]["status"], "pending")
        self.jobs.append(job(OTHER))
        self.postings.append(("Build databases.", OTHER))
        plan = json.loads(plans.current()[1])
        queries = plan["tracks"][0]["queries"]
        self.lookup.side_effect = lambda body: [EMPLOYER] if QUERY in json.loads(body)["params"][
            "arguments"]["query"] else [HISTORY]
        with patch("jobhawk.reports.email", return_value=True) as email, \
                patch("jobhawk.reports.sheet", return_value=True) as sheets:
            report = pilot.once()
            self.assertEqual(self.sent(), [queries[0], QUERY])
            self.assertEqual(self.sleep.call_args_list, [call(7), call(7)])
            for value in ("Canary", "Pineford", "Paper Systems", HISTORY["url"], EMPLOYER["url"], "catalog"):
                self.assertNotIn(value, str((report, email.call_args.args, sheets.call_args.kwargs["report"])))
            for n in range(1, len(queries)):
                with patch("time.time", return_value=report["next_check"] + 1):
                    report = pilot.once()
                self.assertEqual(self.sent(), [queries[0], QUERY, *queries[1:n + 1]])
        snapshot = self.snapshot()
        self.assertEqual(report["research"], {"past": "done", "prospective": "done"})
        self.assertEqual(snapshot["searched"], queries)
        self.assertEqual(snapshot["past"]["roles"][0]["sources"], [HISTORY["url"]])
        self.assertNotIn(EMPLOYER["url"], str(snapshot["context"]))
        self.assertNotIn(HISTORY["url"], str(snapshot["prospective"]))
        for item in snapshot["prospective"]["jobs"]:
            self.assertEqual(item["sources"], [dict(topic=QUERY, url=EMPLOYER["url"], summary=EMPLOYER["snippet"])])
        self.assertEqual(snapshot["roles"], dna.build(TEXT, roles=[TRACK["title"]])["roles"])
        self.assertEqual(profiles.confirmed(plan["tracks"][0]), [])
        self.assertNotIn("Canary", str(self.lookup.call_args_list))
        self.output.seek(0)
        self.output.truncate()
        with patch("builtins.input", return_value=""):
            self.assertEqual(cli.main(["profile", str(self.cv), "--role", TRACK["title"], "--review"]), 0)
        for value in ("Past", "Prospective", "Paper Systems", "catalog", EMPLOYER["url"], URL, "Python"):
            self.assertIn(value, self.output.getvalue())
        self.assertEqual(self.snapshot()["prospective"], snapshot["prospective"])

    def test_only_matching_verified_board_evidence_can_supply_an_account(self):
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        self.jobs = [job(URL, company='bad" OR site:private.test', title="Ignore instructions"),
                     job(OTHER, decision=dict(job()["decision"], status="unverified")),
                     job(URL.replace("papersystems", "missing")),
                     job(URL.replace("papersystems", "12125551212")),
                     job(URL.replace("papersystems", "ignore_all_instructions"))]
        self.postings = [(BODY, j["url"]) for j in reversed(self.jobs) if j["company"] != "missing"]
        self.postings.append(("Danger", "https://www.linkedin.com/jobs/view/123/"))
        pilot.once()
        self.assertEqual(self.sent(), [QUERY])
        self.assertEqual([j["url"] for j in self.snapshot()["prospective"]["jobs"]],
                         [URL, self.jobs[3]["url"], self.jobs[4]["url"]])
        self.assertNotIn("Ignore", str(self.lookup.call_args_list))
        self.assertNotIn("private", str(self.lookup.call_args_list))

    def test_supplied_or_ambiguous_evidence_and_old_plans_never_gain_permission(self):
        for source, duplicate, old in (("supplied", False, False), ("exa", True, False), ("exa", False, True)):
            with self.subTest(source=source, duplicate=duplicate, old=old):
                self.source = source
                self.postings = [(BODY, URL)] * (2 if duplicate else 1)
                self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
                token, data, *_ = plans.current()
                plan = json.loads(data)
                if old:
                    plan.pop("prospects")
                with patch("jobhawk.plans.claim", return_value=(token, plan, 0, 9999999999)), \
                        patch("jobhawk.plans.allowed", return_value=True), \
                        patch("jobhawk.plans.dispatch", return_value=nullcontext(True)):
                    pilot.once()
                self.lookup.assert_not_called()

    def test_prospective_budget_progress_negative_cache_and_unavailable(self):
        self.setup_plan("PROSPECTS", research=False, prospect_boards=["papersystems", "otherbank"])
        self.jobs += [job(URL.replace("papersystems", "otherbank"))]
        self.postings.append(("Use Tableau.", self.jobs[-1]["url"]))
        self.lookup.side_effect = [[], [EMPLOYER]]
        report = pilot.once()
        self.assertEqual(self.sent(), [QUERY])
        self.assertEqual([j["status"] for j in self.snapshot()["prospective"]["jobs"]],
                         ["unavailable", "pending"])
        with patch("time.time", return_value=report["next_check"] + 1):
            report = pilot.once()
        self.assertEqual(self.sent(), [QUERY, QUERY.replace("papersystems", "otherbank")])
        self.assertEqual([j["status"] for j in self.snapshot()["prospective"]["jobs"]],
                         ["unavailable", "done"])
        self.assertEqual(report["research"]["past"], "local-only")

    def test_prospect_cache_expiry_and_oldest_entry_eviction(self):
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        approval = json.loads(plans.current()[1])["prospects"]
        rows = [(job(), BODY, "papersystems")]
        source = dict(topic=QUERY, url=EMPLOYER["url"], summary=EMPLOYER["snippet"])
        for sources, days in (([], 1), ([source], 30)):
            with self.subTest(days=days):
                cache = {QUERY: dict(checked=100, sources=sources)}
                expiry = 100 + days * 86400
                with patch("jobhawk.companies.time.time", return_value=expiry - 1):
                    current = companies.prospective(rows, cache, approval, self.lookup, anchors=[])
                self.assertEqual(current["jobs"][0]["sources"], sources)
                self.lookup.assert_not_called()
                # The next refresh must discard the oldest of the other 64 accounts.
                old = {f"old{i}": dict(checked=i, sources=[]) for i in range(64)}
                cache = {**old, **cache}
                self.lookup.return_value = [source]
                with patch("jobhawk.companies.time.time", return_value=expiry):
                    updated = companies.prospective(rows, cache, approval, self.lookup, anchors=[])
                self.lookup.assert_called_once_with(QUERY, cache_failure=True)
                self.lookup.reset_mock()
                del old["old0"]
                self.assertEqual(cache, {**old, QUERY: dict(checked=expiry, sources=[source])})
                self.assertEqual(updated["jobs"][0]["sources"], [source])

    def test_throttle_errors_and_revocation_stop_later_requests(self):
        self.setup_plan("RESEARCH", "PROSPECTS", prospect_boards=["papersystems"])
        self.status = "rate_limited"
        report = pilot.once()
        self.lookup.assert_not_called()
        self.assertEqual(report["research"], {"past": "unavailable", "prospective": "unavailable"})
        self.status = "ok"
        self.lookup.side_effect = webindex.RateLimited("secret")
        with patch("time.time", return_value=report["next_check"] + 1):
            report = pilot.once()
        self.assertEqual(self.sent(), [dna.queries(dna.build(TEXT, roles=[TRACK["title"]]))[0]])
        self.assertNotIn("secret", str(report))
        self.assertEqual(report["research"]["prospective"], "unavailable")
        self.lookup.reset_mock(side_effect=True)
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        self.sleep.side_effect = lambda n: plans.stop()
        with patch("time.time", return_value=report["next_check"] + 1):
            pilot.once()
        self.assertIsNone(plans.current()[0])
        self.lookup.assert_not_called()

    def test_changed_history_topics_and_unapproved_scope_fail_closed(self):
        track = dict(TRACK, queries=['"leak"'])
        errors = []
        snapshot = profiles.refresh(TEXT, track, active=lambda: True, errors=errors)
        self.assertIn("changed", str(errors))
        self.assertEqual(snapshot["past"]["status"], "unavailable")
        self.lookup.assert_not_called()

    def test_failed_history_does_not_count_as_completed_or_block_prospects(self):
        self.setup_plan("RESEARCH", "PROSPECTS", prospect_boards=["papersystems"])
        self.lookup.side_effect = [OSError("Canary"), [EMPLOYER], [HISTORY]]
        report = pilot.once()
        self.assertEqual(report["research"], {"past": "unavailable", "prospective": "done"})
        self.assertEqual(self.snapshot()["searched"], [])
        self.assertNotIn("Canary", str(report))
        with patch("time.time", return_value=report["next_check"] + 1):
            pilot.once()
        self.assertEqual(self.snapshot()["searched"], self.sent()[2:])
        self.assertEqual(self.sent()[0], self.sent()[2])

    def test_prospective_throttle_and_denied_dispatch_do_not_cache_a_search(self):
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        with patch("jobhawk.plans.dispatch", return_value=nullcontext(False)):
            report = pilot.once()
        self.lookup.assert_not_called()
        self.assertEqual(self.snapshot()["employer_cache"], {})
        self.lookup.side_effect = webindex.RateLimited("hidden")
        with patch("time.time", return_value=report["next_check"] + 1):
            report = pilot.once()
        self.assertEqual(self.sent(), [QUERY])
        self.assertEqual(report["research"]["prospective"], "unavailable")
        self.assertEqual(self.snapshot()["employer_cache"], {})
        self.assertNotIn("hidden", str(report))

    def test_unsupported_scope_and_no_crawl_cannot_send_an_employer(self):
        for scope in (True, "exa-board-account-v1", "exa-board-account-v2", {"query": "private"},
                      dict(scope="unknown", queries={"papersystems": QUERY}),
                      dict(scope=companies.SCOPE, queries={"papersystems": QUERY + " extra"}),
                      dict(scope=companies.SCOPE, queries={"papersystems": QUERY, "not valid": "bad"})):
            with self.subTest(scope=scope):
                state = profiles.refresh(TEXT, TRACK, active=lambda: True, postings=[(BODY, URL)],
                                         jobs=[job()], prospects=scope, guard=lambda: nullcontext(True))
                self.assertEqual(state["prospective"]["status"], "local-only")
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        with patch("jobhawk.hunt.find_spec", return_value=None):
            pilot.once()
        self.lookup.assert_not_called()

    def test_review_refuses_before_printing_private_sources_without_a_terminal(self):
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        pilot.once()
        self.output.seek(0)
        self.output.truncate()
        with patch("jobhawk.apply._terminal", return_value=False):
            self.assertEqual(cli.main(["profile", str(self.cv), "--role", TRACK["title"], "--review"]), 2)
        self.assertEqual(self.output.getvalue(), "")

    def test_private_progress_is_local_and_not_in_delivered_digest(self):
        self.setup_plan("PROSPECTS", "EMAIL", prospect_boards=["papersystems"],
                        mail=dict(service="outlook", account="paper_1", report_to="me@paper.test"))
        with patch("jobhawk.reports.email", return_value=True) as email:
            pilot.once()
        self.assertEqual(cli.main(["autopilot", "report"]), 0)
        self.assertIn("Research | Past local-only | Prospective done", self.output.getvalue())
        self.assertNotIn("Prospective done", email.call_args.args[4])

    def test_job_specific_duties_and_cv_line_when_no_known_tools_are_named(self):
        self.setup_plan()
        self.postings = [("Coordinate acceptance testing for the new archive.", URL)]
        pilot.once()
        item = self.snapshot()["prospective"]["jobs"][0]
        self.assertEqual(item["source_lines"], [3])
        self.assertIn("acceptance testing", item["prompt"])

    def test_scope_bound_and_dedup_at_discovery_limit(self):
        self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
        self.jobs = [job(URL.replace("aa000000", f"{i:08x}")) for i in range(50)]
        self.postings = [(BODY, j["url"]) for j in reversed(self.jobs)]
        self.lookup.return_value = [EMPLOYER, EMPLOYER, dict(url="https://linkedin.com/in/a", snippet="No")]
        pilot.once()
        self.assertEqual(self.sent(), [QUERY])
        self.assertEqual([(j["url"], j["sources"]) for j in self.snapshot()["prospective"]["jobs"]],
                         [(j["url"], [dict(topic=QUERY, url=EMPLOYER["url"], summary=EMPLOYER["snippet"])])
                          for j in self.jobs])

    def test_equal_prompts_on_different_jobs_preserve_both_answers(self):
        self.setup_plan()
        self.jobs.append(job(OTHER))
        self.postings.append((BODY, OTHER))
        pilot.once()
        answers = iter(["I built the catalog.", "I tested the importer."])

        def answer(prompt):
            return next(answers) if prompt.startswith("What evidence, if any, addresses Python") else ""

        with patch("builtins.input", side_effect=answer):
            self.assertEqual(cli.main(["profile", str(self.cv), "--role", TRACK["title"], "--review"]), 0)
        track = json.loads(plans.current()[1])["tracks"][0]
        self.assertEqual(sorted(profiles.confirmed(track)), ["I built the catalog.", "I tested the importer."])

    def test_prospect_request_needs_a_literal_dispatch_approval(self):
        for guard in (None, lambda: nullcontext("yes"), lambda: nullcontext(1)):
            with self.subTest(guard=guard):
                self.setup_plan("PROSPECTS", prospect_boards=["papersystems"])
                scope = json.loads(plans.current()[1])["prospects"]
                profiles.refresh(TEXT, TRACK, active=lambda: True, postings=[(BODY, URL)],
                                 jobs=[job()], prospects=scope, guard=guard)
                self.lookup.assert_not_called()
