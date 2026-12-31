"""Fictional enrollment and run tests. No public requests or real messages."""
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import ANY, patch

from jobhawk import boards, cli, pilot, plans, webindex
from jobhawk.hunt import report as discover


TEXT = "Systems Analyst\nBuilt SQL dashboards. Led release planning and managed risks."
URL = "https://jobs.lever.co/museum/aa000000-11bb-22cc-33dd-000000000000"
HIT = dict(url=URL, provider="lever", company="museum", title="Systems Analyst", location="Remote",
           suitability=dict(ready=True, outlook="promising", explanation="Related duties.", gaps=[]),
           ats=dict(status="ready", fixes=[]),
           application=dict(mode="assisted", instructions="Inspect this form."),
           decision=dict(status="open", fit="strong", route="form", constraints="clear", effort="low",
                         minutes=12, next_step="Use the form.", fit_reason="Shared duties."))
CONTACT = {"name": "Pat Example", "email": "pat@example.test"}


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("pathlib.Path.home", return_value=self.home))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("Unexpected request")))
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch("jobhawk.apply._terminal", return_value=True))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.enterContext(patch("jobhawk.apply.available", return_value=True))
        self.consent = self.enterContext(patch("jobhawk.approval._ask", return_value=True))
        # Existing enrollment scenarios keep both new optional passes local.
        self.research = self.enterContext(patch("jobhawk.plans._offer", return_value=False))
        self.enterContext(patch("jobhawk.apply.contacts", return_value=CONTACT.copy()))
        self.enterContext(patch("jobhawk.apply._contact_field", return_value="Example City"))
        self.enterContext(patch("jobhawk.resume.read_document", side_effect=lambda p: (p.read_bytes(), TEXT)))
        self.doc = self.home / "analyst.docx"
        self.doc.write_bytes(b"fictional version 1")
        self.enterContext(patch("jobhawk.ats.assess", return_value=HIT["ats"]))
        self.enterContext(patch("jobhawk.suitability.assess", return_value=HIT["suitability"]))
        self.search = self.enterContext(patch("jobhawk.hunt.report", return_value={
            "source": "exa", "jobs": [HIT], "errors": [], "coverage": {"web": {"status": "ok"}}
        }))
        self.submit = self.enterContext(patch("jobhawk.engine.submit", return_value=("submitted", "Receipt.")))
        self.email = self.enterContext(patch("jobhawk.reports.email", return_value=True))
        self.sheet = self.enterContext(patch("jobhawk.reports.sheet", return_value=True))
        self.plan = self.home / "plan.json"
        self.track = {"title": "Systems Analyst", "location": "Remote", "cv": self.doc.name}

    def setup_plan(self, **options):
        self.plan.write_text(json.dumps(dict(tracks=[self.track], **options)), encoding="utf-8")
        return cli.main(["autopilot", "setup", "--plan", str(self.plan)])

    def test_manual_defaults_and_saved_report(self):
        self.assertEqual(self.setup_plan(), 0)
        report = pilot.once()
        self.assertEqual(report["jobs"][0]["status"], "recommended")
        self.assertIn("analyst.docx", report["jobs"][0]["cv"])
        self.submit.assert_not_called()
        self.email.assert_not_called()
        self.assertEqual(len(list(self.home.rglob("*.csv"))), 1)
        self.assertEqual(len(list(self.home.rglob("dna.json"))), 1)
        self.assertEqual(cli.main(["autopilot", "report", "--json"]), 0)

    def test_setup_does_not_act_and_only_the_approved_version_can_run(self):
        self.assertEqual(self.setup_plan(apply=True), 0)
        self.assertEqual(json.loads(plans.current()[1])["days"], 7)
        self.search.assert_not_called()
        self.submit.assert_not_called()
        report = pilot.once()
        self.assertEqual(report["jobs"][0]["status"], "submitted")
        self.assertEqual(self.submit.call_args.args[2]["buffer"], b"fictional version 1")
        self.assertEqual(self.submit.call_args.kwargs["days"], 7)
        self.assertTrue(self.submit.call_args.kwargs["allowed"]())
        self.assertEqual(pilot.once()["jobs"], [])
        self.submit.assert_called_once()
        self.assertEqual(cli.main(["autopilot", "stop"]), 0)
        self.assertFalse(self.submit.call_args.kwargs["allowed"]())
        self.assertNotEqual(cli.main(["autopilot", "run"]), 0)

    @unittest.skipUnless(find_spec("crawlee"), "Optional Crawlee")  # check-tests: allow crawl installed in full suite
    def test_rate_limits_fall_through_to_one_verified_application(self):
        self.search.side_effect = discover
        self.assertEqual(self.setup_plan(apply=True, search_providers=["exa", "himalayas", "boards"],
                                         fallback_boards=["greenhouse:press", "lever:museum"]), 0)
        posting = dict(id=URL.rsplit("/", 1)[1], hostedUrl=URL, text="Systems Analyst",
                       categories={"location": "Remote"}, descriptionPlain=TEXT.splitlines()[1])

        def fixed_feed(host, path):
            if host in ("himalayas.app", "boards-api.greenhouse.io"):
                raise boards.BoardError("HTTP 429")
            self.assertEqual((host, path), ("api.lever.co", "/v0/postings/museum?mode=json"))
            return [posting]

        with patch("jobhawk.webindex.lookup", side_effect=webindex.RateLimited) as exa, \
                patch("jobhawk.webindex.lookup_provider", side_effect=AssertionError("Exa paused")), \
                patch("jobhawk.boards._fetch_json", side_effect=fixed_feed) as feeds:
            report = pilot.once()
            self.assertEqual(pilot.once()["jobs"], [])
        exa.assert_called_once()
        self.assertEqual([call.args[0] for call in feeds.call_args_list],
                         ["himalayas.app", "boards-api.greenhouse.io", "api.lever.co"])
        for name in ("exa", "himalayas"):
            self.assertEqual(report["coverage"][name]["status"], "rate_limited")
        self.assertEqual([(row["url"], row["status"]) for row in report["jobs"]], [(URL, "submitted")])
        self.submit.assert_called_once()
        self.email.assert_not_called()

    def test_no_exa_resumes_next_pass_with_manual_leads_only(self):
        self.search.side_effect = discover
        self.assertEqual(self.setup_plan(apply=True, search_providers=["himalayas", "boards"],
                                         fallback_boards=["lever:museum"]), 0)
        url = "https://himalayas.app/companies/museum/jobs/analyst?utm_source=api"
        lead = dict(companySlug="museum", companyName="Paper Museum", applicationLink=url,
                    title="Systems Analyst", description=TEXT.splitlines()[1], expiryDate=4_000_000_000,
                    locationRestrictions=[], timezoneRestrictions=[])
        replies = [boards.BoardError("HTTP 429"), TimeoutError(), {"jobs": [lead]}, []]
        with patch("jobhawk.webindex._search", side_effect=AssertionError("Exa disabled")), \
                patch("jobhawk.boards._fetch_json", side_effect=replies) as feeds:
            outage = pilot.once()
            self.assertEqual(outage["jobs"], [])
            self.assertEqual(outage["coverage"]["himalayas"]["status"], "rate_limited")
            self.assertEqual(outage["coverage"]["boards"]["status"], "failed")
            with patch("time.time", return_value=outage["next_check"] + 1):
                recovered = pilot.once()
        self.assertEqual([call.args[0] for call in feeds.call_args_list], ["himalayas.app", "api.lever.co"] * 2)
        self.assertEqual([(r["url"], r["status"]) for r in recovered["jobs"]], [(url, "manual")])
        self.assertEqual(recovered["research"], {"past": "local-only", "prospective": "local-only"})
        self.submit.assert_not_called()
        self.email.assert_not_called()

    def test_replaced_resume_and_unapproved_changes_stop_before_search(self):
        self.assertEqual(self.setup_plan(apply=True), 0)
        self.doc.write_bytes(b"other CV")
        self.assertNotEqual(cli.main(["autopilot", "run"]), 0)
        self.search.assert_not_called()
        self.submit.assert_not_called()

    def test_setup_requires_human_and_strict_values(self):
        with patch("jobhawk.apply._terminal", return_value=False):
            self.assertEqual(self.setup_plan(apply=True), 2)
        self.consent.return_value = False
        self.assertEqual(self.setup_plan(apply=True), 2)
        self.consent.return_value = True
        for case in ({"apply": "yes"}, {"hours": 0}, {"hours": True}, {"typo": "y"},
                     *({"days": n} for n in (True, False, 0, -1, 366, 1.0, "1", None))):
            with self.subTest(case=case):
                self.assertEqual(self.setup_plan(**case), 2)
        self.assertNotEqual(cli.main(["autopilot", "run"]), 0)

    def test_cv_cooldown_is_disclosed_before_approval_and_saved(self):
        for args, days in (([str(self.doc), "--apply"], 7), (["--cv", str(self.doc), "--cooldown-days", "1"], 1),
                           ([str(self.doc), "--apply", "--cooldown-days", "365"], 365)):
            with self.subTest(days=days), redirect_stdout(StringIO()) as out:
                def approve(*_):
                    self.assertRegex(out.getvalue(), rf"(?i)company cooldown.*\b{days} days?\b")
                    return True

                self.consent.reset_mock()
                self.consent.side_effect = approve
                self.assertEqual(cli.main(["autopilot", "setup", *args, "--location", "Remote"]), 0)
                self.consent.assert_called()
                plan = json.loads(plans.current()[1])
                self.assertEqual((plan["days"], plan["apply"]), (days, "--apply" in args))
        self.search.assert_not_called()
        self.submit.assert_not_called()

    def test_invalid_or_mixed_cooldown_cannot_replace_an_approved_plan(self):
        self.assertEqual(self.setup_plan(apply=True, days=365), 0)
        before = plans.current()
        self.consent.reset_mock()
        with redirect_stderr(StringIO()), patch.object(plans, "_track", wraps=plans._track) as track:
            for value in ("0", "-1", "366", "1.5", "true"):
                with self.subTest(value=value), self.assertRaises(SystemExit) as stopped:
                    cli.main(["autopilot", "setup", str(self.doc), "--cooldown-days", value])
                self.assertEqual(stopped.exception.code, 2)
            self.assertEqual(self.setup_plan(apply=True, days=0), 2)
            track.assert_not_called()
        with patch.object(plans, "read_json", side_effect=AssertionError("Mixed options read a plan")):
            for value in ("1", "7"):
                self.assertEqual(cli.main(["autopilot", "setup", "--plan", str(self.plan),
                                           "--cooldown-days", value]), 2)
        self.consent.assert_not_called()
        self.assertEqual(plans.current(), before)

    def test_shorter_json_plan_preserves_the_previous_schedule_and_company_wait(self):
        start = 1_800_000_000
        clock = self.enterContext(patch("time.time", return_value=start))
        self.assertEqual(self.setup_plan(apply=True, days=10), 0)
        first = pilot.once()
        prior = self.submit.call_args.kwargs
        self.assertEqual(prior["days"], 10)
        clock.return_value += 60
        self.consent.return_value = False
        self.assertEqual(self.setup_plan(apply=True, days=1), 2)
        self.assertTrue(prior["allowed"]())
        self.consent.return_value = True
        self.assertEqual(self.setup_plan(apply=True, days=1), 0)
        self.assertFalse(prior["allowed"]())
        waiting = pilot.once()
        self.assertEqual((waiting["mode"], waiting["next_check"]), ("waiting", first["next_check"]))
        self.search.return_value["jobs"] = [dict(HIT, url=URL[:-1] + "1")]
        clock.return_value = start + 86400
        self.assertIn("cooldown", pilot.once()["jobs"][0]["reason"])
        self.submit.assert_called_once()
        clock.return_value = start + 10 * 86400
        self.assertEqual(pilot.once()["jobs"][0]["status"], "submitted")
        self.assertEqual(self.submit.call_args.kwargs["days"], 1)
        self.assertEqual(json.loads(plans.current()[1])["days"], 1)

    def test_unknown_routes_and_mismatched_titles_stay_manual(self):
        self.assertEqual(self.setup_plan(apply=True), 0)
        self.search.return_value["jobs"] = [dict(HIT, title="Systems Analyst Lead"),
                                           dict(HIT, provider="unknown", url="https://a.example/job/one"),
                                           dict(HIT, location="Halifax")]
        self.assertFalse(any(x["status"] == "submitted" for x in pilot.once()["jobs"]))
        self.submit.assert_not_called()

    def test_fictional_demo_is_offline_and_never_arms(self):
        self.assertEqual(cli.main(["autopilot", "demo", "--json"]), 0)
        self.search.assert_not_called()
        self.submit.assert_not_called()
        self.assertFalse((self.home / ".jobhawk").exists())

    def test_privacy_report_targets_approval_and_no_retry(self):
        mail = dict(service="outlook", account="paper_1", report_to="me@paper.test")
        sheet = dict(account="paper_2", spreadsheet_id="a" * 40, tab="Jobs")
        self.consent.side_effect = [True, False]
        self.assertEqual(self.setup_plan(mail=mail, sheet=sheet), 2)
        self.assertFalse((self.home / ".jobhawk").exists())
        self.consent.reset_mock(side_effect=True)
        self.assertEqual(self.setup_plan(mail=mail, sheet=sheet, files=["xlsx", "csv"]), 0)
        self.assertEqual([call.args[1].split()[0] for call in self.consent.call_args_list],
                         ["EMAIL", "SHEET", "ENABLE"])
        self.email.return_value = self.sheet.return_value = False
        report = pilot.once()
        self.assertEqual(pilot._latest(), report)
        self.assertEqual(len(report["errors"]), 2)
        self.assertNotIn(str(self.home), str(report))
        self.assertNotIn(CONTACT["email"], str(report))
        self.assertIn("analyst.docx", self.email.call_args.args[4])
        self.assertEqual(self.email.call_args.args[:3], ("paper_1", "outlook", "me@paper.test"))
        self.sheet.assert_called_once_with(**sheet, report=report, guard=ANY)
        self.assertEqual(pilot.once()["mode"], "waiting")
        self.email.assert_called_once()
        self.assertTrue(list(self.home.rglob("*.xlsx")))

    def test_repeated_or_ambiguous_outreach_rejected_at_setup(self):
        note = dict(company="museum", title="Systems Analyst", to="team@paper.test",
                    subject="Archive testing", body="Who checks the archive imports?")
        self.assertEqual(self.setup_plan(mail=dict(account="paper", service="gmail"),
                                         outreach=[note, dict(note, to="second@paper.test")]), 2)
        self.consent.assert_not_called()

    def test_unapproved_settings_and_expired_runner(self):
        self.assertEqual(self.setup_plan(), 0)
        original = plans.current()[0]
        self.assertEqual(self.setup_plan(apply=True), 0)
        with self.assertRaises(ValueError):
            pilot.once(original)
        with plans._state() as db:
            db.execute("UPDATE plan SET settings=replace(settings, 'Remote', 'Nowhere')")
        with self.assertRaises(ValueError):
            pilot.once()
        self.search.assert_not_called()
        self.submit.assert_not_called()

    def test_competing_jobs_exact_one_action_and_rotating_tracks(self):
        self.track["letter"] = "cover.md"
        (self.home / "cover.md").write_text("My letter", encoding="utf-8")
        other = dict(self.track, title="Project Manager")
        self.plan.write_text(json.dumps(dict(tracks=[self.track, other], apply=True)), encoding="utf-8")
        self.assertEqual(cli.main(["autopilot", "setup", "--plan", str(self.plan)]), 0)
        self.search.return_value["jobs"] = [HIT, dict(HIT, company="second", url=URL.replace("museum", "second"))]
        report = pilot.once()
        self.assertEqual([r["status"] for r in report["jobs"]], ["submitted", "deferred"])
        self.assertIn("cover.md", report["jobs"][0]["letter"])
        self.submit.assert_called_once()
        with patch("time.time", return_value=report["next_check"] + 3):
            self.assertEqual(pilot.once()["target"], "Project Manager")
        self.assertEqual(self.search.call_args.kwargs["role"], "Project Manager")
        self.submit.assert_called_once()

    def test_approved_outreach_only_and_blocked_repeat(self):
        from jobhawk.boards import Posting
        action = dict(company="museum", title="Systems Analyst", to="team@paper.test",
                      subject="Archive testing", body="Who checks the archive imports?")
        mail = dict(service="gmail", account="paper")
        self.assertEqual(self.setup_plan(mail=mail, outreach=[action], apply=True), 0)
        posting = Posting("Systems Analyst", "Remote", URL, "Build dashboards.", "001")
        with patch("jobhawk.apply._verified", return_value=posting), \
                patch("jobhawk.priority.evaluate", return_value=HIT["decision"]):
            report = pilot.once()
            self.assertEqual(report["jobs"][0]["status"], "sent")
            self.email.assert_called_once_with("paper", "gmail", action["to"], action["subject"], action["body"],
                                               guard=ANY)
            with patch("time.time", return_value=report["next_check"] + 4):
                self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.email.assert_called_once()
        self.submit.assert_not_called()

    def test_no_contact_or_revocation_never_sends(self):
        from jobhawk.boards import Posting
        action = dict(company="museum", title="Systems Analyst", to="team@paper.test",
                      subject="Archive testing", body="Who checks the archive imports?")
        mail = dict(service="gmail", account="paper", report_to="me@paper.test")
        self.assertEqual(self.setup_plan(mail=mail, outreach=[action]), 0)

        def revoke(info):
            plans.stop()
            return Posting("Systems Analyst", "Remote", URL, "No unsolicited emails.", "001")

        with patch("jobhawk.apply._verified", side_effect=revoke), \
                patch("jobhawk.priority.evaluate", return_value=HIT["decision"]):
            self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.email.assert_not_called()

    def test_interrupt_finalizing_a_receipt_cannot_recommend_the_job_again(self):
        mail = dict(service="gmail", account="paper", report_to="me@paper.test")
        self.assertEqual(self.setup_plan(apply=True, mail=mail), 0)
        with patch("jobhawk.pilot.time.sleep", side_effect=AssertionError("Loop did not exit")), \
                patch("jobhawk.engine.finish", side_effect=KeyboardInterrupt):
            self.assertEqual(cli.main(["autopilot", "run", "--loop"]), 2)
        report = pilot._latest()
        self.assertEqual(report["jobs"][0]["status"], "submitted")
        self.assertIn("Interrupted", str(report["errors"]))
        self.email.assert_not_called()
        self.submit.assert_called_once()

    def test_interrupt_during_submit_stops_loop_and_saves_only_a_local_report(self):
        mail = dict(service="gmail", account="paper", report_to="me@paper.test")
        self.assertEqual(self.setup_plan(apply=True, mail=mail), 0)
        self.submit.side_effect = KeyboardInterrupt
        with patch("jobhawk.pilot.time.sleep", side_effect=AssertionError("Loop did not exit")), \
                patch("jobhawk.engine.finish", wraps=pilot.engine.finish) as finish:
            self.assertEqual(cli.main(["autopilot", "run", "--loop"]), 2)
        self.assertEqual(finish.call_args.args[-1], "uncertain")
        self.assertEqual(pilot._latest()["jobs"][0]["status"], "uncertain")
        self.email.assert_not_called()
        self.submit.assert_called_once()

    def test_revocation_stops_sleeping_loop(self):
        self.assertEqual(self.setup_plan(), 0)
        with patch("jobhawk.pilot.time.sleep", side_effect=lambda _: plans.stop()):
            self.assertEqual(cli.main(["autopilot", "run", "--loop"]), 0)
        self.search.assert_called_once()

    def test_manual_review_cannot_lose_research_or_cause_repeated_queries(self):
        from jobhawk import profiles
        track = dict(cv=dict(sha256="c" * 64), title="Data Analyst")
        text = "Experience\nData Analyst\nSupported a rollout."
        query = profiles.dna.queries(profiles.dna.build(text, roles=["Data Analyst"]))[0]
        data = [dict(topic=query, url="https://example.org/careers", summary="Team roles.")]
        prompts = [("Acceptance testing", URL)]

        def refresh_while_answering(prompt):
            profiles.refresh(text, dict(track, queries=[query]), active=lambda: True, errors=[])
            return "I tested the rollout."

        with patch("jobhawk.profiles.time.sleep"), patch("jobhawk.profiles._lookup", return_value=data) as lookup, \
                patch("builtins.input", side_effect=refresh_while_answering):
            profiles.refresh(text, track, postings=prompts, review=True)
            later = profiles.refresh(text, dict(track, queries=[query]), active=lambda: True, errors=[])
        lookup.assert_called_once_with(query)
        self.assertEqual(later["context"], data)
        self.assertEqual(later["confirmed"][0]["answer"], "I tested the rollout.")

    def test_stop_during_connector_selection_blocks_report_dispatch(self):
        from jobhawk import delivery
        mail = dict(service="gmail", account="paper", report_to="me@paper.test")
        self.assertEqual(self.setup_plan(mail=mail), 0)

        def stop_while_resolving(_):
            plans.stop()
            return str(self.home / "composio")

        self.email.side_effect = delivery.email
        with patch("jobhawk.delivery.shutil.which", side_effect=stop_while_resolving) as lookup, \
                patch("jobhawk.delivery._exchange", return_value="") as exchange:
            report = pilot.once()
        lookup.assert_called_once()
        exchange.assert_not_called()
        self.assertIn("unconfirmed", str(report["errors"]))

    def test_report_recipient_must_differ_from_outreach(self):
        mail = dict(service="gmail", account="paper", report_to="Team@paper.test")
        note = dict(company="museum", title="Systems Analyst", to="team@paper.test",
                    subject="Archive testing", body="Who checks the archive imports?")
        self.assertEqual(self.setup_plan(mail=mail, outreach=[note]), 2)
        self.consent.assert_not_called()
        self.email.assert_not_called()

    def test_preapproved_public_context_only(self):
        self.research.side_effect = lambda action: action == "RESEARCH"
        self.assertEqual(self.setup_plan(research=True), 0)
        query = json.loads(plans.current()[1])["tracks"][0]["queries"][0]
        rows = [dict(url="https://example.org/careers", snippet="An analyst runs acceptance tests."),
                dict(url="https://www.linkedin.com/in/person", snippet="Personal profile")]
        with patch("jobhawk.profiles.time.sleep"), patch("jobhawk.webindex._search", return_value=rows) as lookup:
            pilot.once()
        args = json.loads(lookup.call_args.args[0])["params"]["arguments"]
        self.assertEqual(args["query"], query)
        self.assertNotIn("dashboards", str(args))
        saved = json.loads(next(self.home.rglob("dna.json")).read_text(encoding="utf-8"))
        self.assertEqual([row["url"] for row in saved["context"]], [rows[0]["url"]])
        self.assertNotIn("acceptance tests", str(saved["roles"]))

    def test_recall_questions_need_both_sources_and_applicant_confirmation(self):
        from jobhawk import profiles
        text = "Experience\nSystems Analyst | Paper Museum | 2019 - 2022\nSupported a software rollout."
        track = dict(cv=dict(sha256="a" * 64), title="Project Manager")
        profile = profiles.refresh(text, track)
        self.assertFalse(profile["questions"])
        post = ("This position involves acceptance testing.", URL)
        profile = profiles.refresh(text, track, postings=[post])
        self.assertIn("rollout", profile["questions"][0]["evidence"])
        self.assertEqual(profile["questions"][0]["source"], URL)
        self.assertEqual(profile["confirmed"], [])
        self.assertNotIn("testing", str(profile["work"]))
        with patch("builtins.input", return_value="I recorded test issues and assigned owners."):
            profiles.refresh(text, track, review=True)
        later = profiles.refresh(text, dict(track, title="Systems Analyst"))
        self.assertEqual(later["confirmed"][0]["answer"], "I recorded test issues and assigned owners.")
        self.assertNotIn("assigned owners", str(later["work"]))
        with patch("builtins.input", return_value="-"):
            self.assertEqual(profiles.refresh(text, track, review=True)["confirmed"], [])
