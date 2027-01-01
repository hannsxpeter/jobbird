"""Offline automatic profile passes with fictional grants and intercepted actions."""

from contextlib import nullcontext, redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import jobhawk
from jobhawk import cli, engine, mailapply, pilot, plans, profiles, reports, suitability
from test_autopilot import CONTACT, HIT, TEXT, URL
from test_mailapply import INVITE, RULE, URLS
from test_suitability import CV, WORK
from test_tailored_pilot import DESCRIPTION, MASTER, SECOND, document, packet


ANCHOR = HIT["title"]
OTHER = "Reporting Analyst"
FAMILY = "Data Analyst"
SECOND_JOB = dict(HIT, company="second", url=SECOND, title=OTHER)
PRIVATE = "private-library-token"


def entry(key, *families, skills=()):
    return SimpleNamespace(key=key, families=families, skills=frozenset(skills),
                           duties=frozenset({("build", PRIVATE)}), signals=frozenset({"analysis"}))


def choice(profile, family):
    return SimpleNamespace(key=profile.key, family=family, skills=profile.skills,
                           duties=profile.duties, signals=profile.signals)


class AutoProfileRunner(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=home))
        for name in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.enterContext(patch("time.time", return_value=1_800_000_000))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        first = entry("P001", ANCHOR)
        second = entry("P002", FAMILY, ANCHOR, skills=["SQL", "Excel"])
        self.grant = dict(version="profiles-v1", count=2, digest="b" * 64, families=[ANCHOR, FAMILY])
        self.catalog = SimpleNamespace(grant=deepcopy(self.grant), profiles=(first, second))
        self.load = Mock(return_value=self.catalog)
        self.first = choice(first, ANCHOR)
        self.second = choice(second, FAMILY)
        self.choose = Mock(side_effect=lambda catalog, title, body: self.first if title == ANCHOR else self.second)
        self.focus = Mock(side_effect=lambda text, title, match: {"roles": [{"title": title}]})
        self.select = Mock(side_effect=lambda text, file, track, dna, body: packet(description=body))
        for name, module in (("profile_library", SimpleNamespace(load=self.load)),
                             ("profile_match", SimpleNamespace(choose=self.choose, focus=self.focus)),
                             ("tailor", SimpleNamespace(select=self.select))):
            self.enterContext(patch.object(jobhawk, name, module, create=True))
        self.file = document("private-master.docx", MASTER)
        self.track = dict(title=ANCHOR, search=ANCHOR, location="Remote", contacts=CONTACT.copy(),
                          queries=["approved topic"], salary={}, auto_profile=self.grant, tailor=plans.TAILOR,
                          cv=dict(path=str(home / self.file["name"]), sha256="a" * 64), letter=None)
        self.plan = dict(tracks=[self.track], apply=True, outreach=[], platforms=["lever"], hours=2, days=9)
        self.slot = 0
        self.claim = self.enterContext(patch.object(plans, "claim", side_effect=lambda expected: (
            "fiction", self.plan, self.slot, 1_800_001_000)))
        self.current = self.enterContext(patch.object(plans, "current", return_value=("fiction",)))
        self.allowed = self.enterContext(patch.object(plans, "allowed", return_value=True))
        self.guard = self.enterContext(patch.object(plans, "dispatch", side_effect=lambda *a: nullcontext(True)))
        self.read = self.enterContext(patch.object(plans, "read_cv", return_value=(TEXT, self.file)))
        self.deliver = self.enterContext(patch.object(pilot, "_deliver"))
        self.confirmed = self.enterContext(patch.object(profiles, "confirmed", return_value=[PRIVATE]))
        self.refresh = self.enterContext(patch.object(profiles, "refresh", return_value=dict(
            past=dict(status="local-only"), prospective=dict(status="local-only"), focus=[],
            questions=[], confirmed=[PRIVATE], context=[PRIVATE])))
        self.jobs = [HIT]
        self.evidence = [(DESCRIPTION, URL)]
        self.search = self.enterContext(patch("jobhawk.hunt.report", side_effect=self.discover))
        self.enterContext(patch("jobhawk.ats.assess", return_value=HIT["ats"]))
        self.history = self.enterContext(patch("jobhawk.ledger.check"))
        self.reserve = self.enterContext(patch.object(engine, "reserve", return_value="ticket"))
        self.finish = self.enterContext(patch.object(engine, "finish"))
        self.enterContext(patch.object(engine, "pending", return_value=True))
        self.form = self.enterContext(patch.object(engine, "submit", return_value=("submitted", "Receipt.")))
        self.send = self.enterContext(patch.object(mailapply, "send", return_value=("sent", "Sent.")))
        self.outreach = self.enterContext(patch.object(pilot, "_outreach"))

    def discover(self, text, *, evidence, providers=None, **kwargs):
        evidence.extend(self.evidence)
        return dict(jobs=self.jobs, errors=[], source="fallback" if providers else "exa",
                    coverage={name: dict(status="ok") for name in providers or ["web"]})

    def invoke(self, *args, code=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            try:
                result = cli.main(["autopilot", *args])
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, code)
        output = out.getvalue() + err.getvalue()
        self.assert_private(output)
        return output

    def assert_private(self, output):
        for secret in (PRIVATE, self.grant["digest"], "private-master", str(Path.home()), TEXT, DESCRIPTION,
                       RULE["to"], RULE["body"], "approved topic", "Selected private evidence"):
            self.assertNotIn(secret, output)

    def test_setup_flag_forwarded_without_a_title(self):
        with patch.object(plans, "setup", return_value=0) as setup:
            self.invoke("setup", "fiction.docx", "--auto-profile", "--apply")
            args, = setup.call_args.args
            self.assertIs(args.auto_profile, True)
            self.assertIsNone(args.title)
            self.assertTrue(args.apply)
            self.invoke("setup", "fiction.docx", "--auto-profile", "--title", PRIVATE, code=2)
            setup.assert_called_once()
        self.load.assert_not_called()

    def test_read_only_inventory_exact_fields_without_plan(self):
        expected = dict(count=2, families=[ANCHOR, FAMILY], profiles=[
            dict(key="P001", families=[ANCHOR]), dict(key="P002", families=[FAMILY, ANCHOR])])
        self.assertEqual(json.loads(self.invoke("profiles", "--json")), expected)
        output = self.invoke("profiles")
        for value in ("2", "P001", "P002", ANCHOR, FAMILY):
            self.assertIn(value, output)
        self.assertEqual(self.load.call_args_list, [call(), call()])
        self.current.assert_not_called()
        self.claim.assert_not_called()
        self.refresh.assert_not_called()
        self.search.assert_not_called()
        self.deliver.assert_not_called()

    def test_missing_or_changed_library_stops_privately_before_discovery(self):
        self.load.side_effect = ValueError(PRIVATE)
        self.assertIn("setup", self.invoke("profiles", "--json", code=2).lower())
        self.assertIn("setup", self.invoke("run", "--json", code=2).lower())
        self.load.side_effect = None
        self.catalog.grant["digest"] = "c" * 64
        self.invoke("run", code=2)
        self.claim.side_effect = ValueError(PRIVATE)
        self.assertIn("setup", self.invoke("run", code=2).lower())
        self.search.assert_not_called()
        self.refresh.assert_not_called()
        self.deliver.assert_not_called()
        self.reserve.assert_not_called()

    def test_absolute_rotation_one_search_and_unchanged_research_anchor(self):
        self.plan.update(apply=False, search_providers=["directory", "boards"], fallback_boards=["lever:museum"])
        del self.track["tailor"]
        original = deepcopy(self.plan)
        self.jobs.append(SECOND_JOB)
        self.evidence.append((WORK, SECOND))
        for slot, expected, round_number in ((0, ANCHOR, 0), (5, FAMILY, 2), (6, ANCHOR, 3)):
            self.slot = slot
            report = pilot.once()
            self.assert_private(json.dumps(report))
            self.assertEqual((report["target"], report["mode"]), (expected, "review"))
            self.assertEqual([row["status"] for row in report["jobs"]], ["recommended", "recommended"])
            args, kwargs = self.search.call_args
            self.assertEqual(args, (TEXT,))
            self.assertEqual((kwargs["role"], kwargs["directory_round"], kwargs["limit"]),
                             (expected, round_number, 50))
            self.assertFalse(kwargs.get("confirmed"))
            self.assertEqual(kwargs["providers"], self.plan["search_providers"])
            self.assertEqual(kwargs["board_ids"], self.plan["fallback_boards"])
            base = {k: v for k, v in self.track.items() if k != "salary"}
            self.assertEqual(self.refresh.call_args.args, (TEXT, base))
            self.assertIs(self.refresh.call_args.kwargs["refresh_library"], False)
            self.assertEqual(self.plan, original)
        self.assertEqual(self.search.call_count, 3)
        self.assertEqual(self.load.call_args_list, [call(self.grant)] * 3)
        self.confirmed.assert_not_called()
        self.focus.assert_not_called()
        self.reserve.assert_not_called()

    def test_anchor_focus_appears_only_in_fixed_plan_reports(self):
        marker = f"Fictional focus for {ANCHOR}."
        self.refresh.return_value.update(focus=[marker], confirmed=[])
        self.slot = 1
        self.jobs = [SECOND_JOB]
        self.evidence = [(WORK, SECOND)]
        automatic = pilot.once()
        self.assertEqual(automatic["target"], FAMILY)
        self.assertEqual(automatic["jobs"][0]["profile_match"]["family"], FAMILY)
        self.assertNotIn(marker, reports.render(automatic, local=False))
        self.assertNotIn(marker, reports.render(automatic))
        self.assertNotIn(marker, json.dumps(automatic))

        del self.track["auto_profile"]
        self.slot = 0
        fixed = pilot.once()
        self.assertEqual(fixed["recommendations"], automatic["recommendations"] + [marker])
        self.assertIn(marker, reports.render(fixed, local=False))
        self.assertIn(marker, reports.render(fixed))

    def test_waiting_and_fixed_plans_never_open_the_library(self):
        self.slot = None
        self.assertEqual(pilot.once()["mode"], "waiting")
        self.search.assert_not_called()
        self.slot = 0
        del self.track["auto_profile"]
        self.assertEqual(pilot.once()["jobs"][0]["status"], "submitted")
        self.assertEqual(self.search.call_args.kwargs["confirmed"], [PRIVATE])
        self.assertNotIn("refresh_library", self.refresh.call_args.kwargs)
        self.assertIs(self.select.call_args.args[3], self.refresh.return_value)
        self.load.assert_not_called()
        self.choose.assert_not_called()
        self.focus.assert_not_called()

    def test_all_families_scored_independently_one_action_and_private_summary(self):
        self.jobs = [SECOND_JOB, HIT]
        self.evidence.append((WORK, SECOND))
        original = deepcopy(self.plan)
        report = pilot.once()
        self.assertEqual(self.choose.call_args_list, [call(self.catalog, OTHER, WORK),
                                                      call(self.catalog, ANCHOR, DESCRIPTION)])
        self.assertEqual([row["profile_match"] for row in report["jobs"]], [
            dict(key="P002", family=FAMILY, duties=1, skills=2, signals=1),
            dict(key="P001", family=ANCHOR, duties=1, skills=0, signals=1)])
        self.assertEqual([row["status"] for row in report["jobs"]], ["submitted", "deferred"])
        self.focus.assert_called_once_with(TEXT, OTHER, self.second)
        expected = {k: v for k, v in self.track.items() if k != "salary"}
        self.select.assert_called_once_with(TEXT, self.file, dict(expected, title=OTHER),
                                            {"roles": [{"title": OTHER}]}, WORK)
        self.assertEqual(self.form.call_args.kwargs["role"], OTHER)
        self.assertEqual(self.reserve.call_args.args[1:], ("application", SECOND, "second"))
        self.assertEqual(self.reserve.call_args.kwargs, dict(hours=2, days=9, recipient="", platforms=["lever"]))
        self.reserve.assert_called_once()
        self.assertEqual(self.plan, original)
        self.assert_private(json.dumps(report))

    def test_cooldown_does_not_reuse_first_track_or_proof(self):
        self.jobs.append(SECOND_JOB)
        self.evidence.append((WORK, SECOND))
        self.reserve.side_effect = [engine.Blocked("Company cooldown."), "ticket"]
        report = pilot.once()
        self.assertEqual([row["status"] for row in report["jobs"]], ["held", "submitted"])
        self.assertEqual(self.focus.call_args_list, [call(TEXT, ANCHOR, self.first), call(TEXT, OTHER, self.second)])
        self.assertEqual([(c.args[2]["title"], c.args[3], c.args[4]) for c in self.select.call_args_list],
                         [(ANCHOR, {"roles": [{"title": ANCHOR}]}, DESCRIPTION),
                          (OTHER, {"roles": [{"title": OTHER}]}, WORK)])
        self.assertEqual((self.form.call_args.args[0], self.form.call_args.kwargs["role"]), (SECOND, OTHER))
        self.finish.assert_called_once()

    def test_mismatches_and_matcher_failure_are_local_and_never_disclosed(self):
        cases = [(ANCHOR, None), (ANCHOR, ValueError(PRIVATE)), (ANCHOR, self.second),
                 (ANCHOR, choice(entry("P500", ANCHOR), ANCHOR)), (OTHER, choice(self.catalog.profiles[0], FAMILY)),
                 ("Systems Analyst and Data Analyst", self.first), ("Project Manager", self.first),
                 (OTHER, self.second)]
        self.jobs = [dict(HIT, title=title, url=URL[:-1] + str(i)) for i, (title, _) in enumerate(cases)]
        self.evidence = [(DESCRIPTION, job["url"]) for job in self.jobs]
        self.choose.side_effect = [match for _, match in cases]
        report = pilot.once()
        self.assertEqual(self.choose.call_count, len(cases))
        self.assertEqual([row["status"] for row in report["jobs"]], ["held"] * 7 + ["submitted"])
        self.assertTrue(all("profile_match" not in row for row in report["jobs"][:-1]))
        self.reserve.assert_called_once()
        self.assertEqual(self.reserve.call_args.args[2], self.jobs[-1]["url"])
        self.assert_private(json.dumps(report))

    def test_unverified_ambiguous_or_missing_postings_cannot_act_even_with_mail(self):
        self.plan["email_applications"] = [dict(RULE, title=ANCHOR, kind="cold")]
        for jobs, evidence in (([HIT], []), ([HIT], self.evidence * 2), ([HIT, HIT], self.evidence),
                               ([dict(HIT, provider="greenhouse")], self.evidence),
                               ([dict(HIT, decision=dict(HIT["decision"], status="unverified"))], self.evidence)):
            self.jobs, self.evidence = jobs, evidence
            for row in pilot.once()["jobs"]:
                self.assertIn(row["status"], ("held", "manual"))
                self.assertNotIn("profile_match", row)
        with patch("jobhawk.hunt.find_spec", return_value=None):
            self.jobs = [HIT]
            self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.choose.assert_not_called()
        self.send.assert_not_called()
        self.reserve.assert_not_called()

    def test_selection_cannot_lift_fit_location_history_screening_or_route_holds(self):
        for changes in (dict(location="Elsewhere"), dict(decision=dict(HIT["decision"], fit="weak")),
                        dict(decision=dict(HIT["decision"], constraints="check")),
                        dict(decision=dict(HIT["decision"], route="unknown")),
                        dict(suitability=dict(HIT["suitability"], ready=False)),
                        dict(ats=dict(status="blocked", fixes=[]))):
            self.jobs = [SECOND_JOB | changes]
            self.evidence = [(WORK, SECOND)]
            row, = pilot.once()["jobs"]
            self.assertIn(row["status"], ("manual", "held"))
            self.assertEqual(row["profile_match"]["key"], "P002")
        self.jobs = [SECOND_JOB]
        self.history.side_effect = pilot.ledger.Blocked("History.")
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.focus.assert_not_called()
        self.reserve.assert_not_called()

    def test_guest_letter_screen_remains_bound_to_exact_matched_job(self):
        self.plan["platforms"] = ["greenhouse"]
        self.read.return_value = (CV, self.file)
        body = WORK + " Cover letter required."
        url = URLS["greenhouse"]
        self.jobs = [dict(HIT, title=FAMILY, url=url, provider="greenhouse",
                          suitability=suitability.assess(CV, FAMILY, body))]
        self.evidence = [(body, url)]
        self.select.side_effect = [packet(description=body, letter=None), packet(description=body)]
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.reserve.assert_not_called()
        self.assertEqual(pilot.once()["jobs"][0]["status"], "submitted")
        self.assertEqual(self.form.call_args.kwargs["role"], FAMILY)
        self.assertEqual(self.select.call_args.args[-1], body)

    def test_dynamic_mail_rule_owns_route_and_guard_checks_library(self):
        email = dict(RULE, title=OTHER)
        self.plan["email_applications"] = [email, dict(RULE, title=OTHER, provider="workday", company="paper")]
        self.jobs = [dict(HIT, title=OTHER)]
        self.evidence = [(WORK, URL)]
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.reserve.assert_not_called()
        verify = self.search.call_args.kwargs["verify_workday"]
        self.assertTrue(verify("paper", ""))
        self.assertFalse(verify("another", ""))
        self.jobs = [dict(HIT, title=OTHER, decision=dict(HIT["decision"], route="email"))]
        self.evidence = [(WORK + INVITE, URL)]
        observations = []

        def send(*args, active, guard, **kwargs):
            observations.append(active())
            self.load.side_effect = ValueError(PRIVATE)
            with guard() as enabled:
                observations.append(enabled)
            return "held", "Stopped."

        self.send.side_effect = send
        report = pilot.once()
        self.assertEqual(observations, [True, False])
        self.assertEqual(self.send.call_args.args[2], email)
        working, track, text, file = self.send.call_args.args[3:]
        self.assertEqual((track["title"], working["tracks"][0]["title"], text, file), (OTHER, ANCHOR, TEXT, self.file))
        self.assertNotIn("salary", track)
        self.assertEqual(self.reserve.call_args.args[1], "email_application")
        self.assertEqual(self.reserve.call_args.kwargs["recipient"], email["to"])
        self.form.assert_not_called()
        self.assert_private(json.dumps(report))

    def test_no_outreach_or_unapproved_tailoring(self):
        self.plan["outreach"] = [dict(RULE, title=ANCHOR)]
        self.invoke("run", code=2)
        self.plan["outreach"] = []
        del self.track["tailor"]
        self.invoke("run", code=2)
        self.search.assert_not_called()
        self.outreach.assert_not_called()
        self.reserve.assert_not_called()

    def test_changed_library_or_revocation_during_selection_prevents_reservation(self):
        def change(*args):
            self.load.side_effect = ValueError(PRIVATE)
            return packet()

        def revoke(*args):
            self.allowed.return_value = False
            return packet()

        for effect in (change, revoke):
            self.load.side_effect = None
            self.select.side_effect = effect
            report = pilot.once()
            self.assertEqual(report["jobs"][0]["status"], "held")
            self.assert_private(json.dumps(report))
        self.reserve.assert_not_called()
        self.form.assert_not_called()

    def test_library_pinned_after_reservation_and_inside_serialized_dispatch(self):
        def reserve(*args, **kwargs):
            self.load.side_effect = ValueError(PRIVATE)
            return "ticket"

        self.reserve.side_effect = reserve
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.form.assert_not_called()
        self.finish.assert_called_once_with(plans.root() / "pacing", "ticket", "held")
        self.load.side_effect = self.reserve.side_effect = None
        results = []

        def submit(*args, allowed, dispatch, **kwargs):
            results.append(allowed())

            def change():
                self.load.side_effect = ValueError(PRIVATE)
                return True

            with dispatch(change) as enabled:
                results.append(enabled)
            return "held", "Stopped."

        self.form.side_effect = submit
        self.assertEqual(pilot.once()["jobs"][0]["status"], "held")
        self.assertEqual(results, [True, False])
        self.assertTrue(all(c == call(self.grant) for c in self.load.call_args_list))
        self.guard.assert_called_once_with("fiction", self.plan, 1_800_001_000)


class RefreshTests(unittest.TestCase):
    def test_skip_library_write_only_when_requested(self):
        with TemporaryDirectory() as folder, patch.object(profiles, "_folder", return_value=Path(folder)), \
                patch.object(profiles, "_update", return_value=dict(questions=[])), \
                patch("jobhawk.profile_refresh.automatic") as automatic:
            track = dict(cv=dict(sha256="a" * 64))
            profiles.refresh(TEXT, track, refresh_library=False)
            automatic.assert_not_called()
            profiles.refresh(TEXT, track)
            automatic.assert_called_once_with()
