"""Fictional resume pools, board evidence and intercepted dispatches."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import jobhawk
from jobhawk import engine, mailapply, pay, pilot, plans, reports
import test_auto_profile_runner as auto
from test_autopilot import HIT, TEXT, URL
from test_mailapply import INVITE, RULE
from test_suitability import WORK
from test_tailored_pilot import DESCRIPTION, SECOND, document, packet


def source(root, number, name, text):
    data = f"fictional bytes {number}".encode()
    pin = dict(path=str(root / name), sha256=sha256(data).hexdigest())
    return SimpleNamespace(key=f"R{number:03}", pin=pin, text=text,
                           attachment=document(Path(name).name, data))


def choice(entry, job, *, priority="quick_win", **changes):
    reassessed = dict(job, score=4, decision=dict(job["decision"], priority=priority)) | changes
    return SimpleNamespace(entry=entry, job=reassessed, file_check=dict(status="ready", fixes=[]),
                           summary=dict(key=entry.key, duties=2, skills=3, signals=1))


def tailored(body):
    return packet(description=body, attachment=document("Resume.docx", b"regenerated"),
                  letter=document("Cover Letter.docx", b"generated letter"))


class ResumeRunner(unittest.TestCase):
    def setUp(self):
        # Reuse the isolated profile runner's clock, network blocks and intercepted actions.
        runner = self.runner = auto.AutoProfileRunner()
        self.addCleanup(runner.doCleanups)
        runner.setUp()
        self.root = Path.home() / "private-folder"
        self.first = source(self.root, 1, "alpha.docx", TEXT)
        self.second = source(self.root, 2, 'sub "private"/beta.docx', "Fictional reporting evidence")
        entries = (self.first, self.second)
        self.grant = dict(version="resumes-v1", root=str(self.root), files=[e.pin.copy() for e in entries])
        self.pool = SimpleNamespace(grant=deepcopy(self.grant), entries=entries, skipped=3)
        self.scan = Mock(return_value=self.pool)
        self.load = Mock(return_value=self.pool)
        self.check = Mock(return_value=None)
        self.pick = Mock(return_value=choice(self.second, HIT))
        library = SimpleNamespace(scan=self.scan, load=self.load, check=self.check)
        self.enterContext(patch.object(jobhawk, "resume_library", library, create=True))
        self.enterContext(patch.object(jobhawk, "resume_choice", SimpleNamespace(choose=self.pick), create=True))
        runner.track.update(resume_library=self.grant, cv=self.first.pin.copy(), queries=[])
        runner.plan.update(research=False, prospects=None)
        runner.read.side_effect = self.read
        runner.select.side_effect = lambda text, file, track, profile, body: tailored(body)
        self.estimate = self.enterContext(patch.object(pay, "estimate", return_value=None))

    def read(self, track):
        entry, = (e for e in self.pool.entries if e.pin == track["cv"])
        return entry.text, entry.attachment.copy()

    def report(self):
        report = pilot.once()
        output = json.dumps(report)
        self.runner.assert_private(output)
        for value in ("private-folder", "alpha.docx", "beta", self.second.text, "fictional bytes"):
            self.assertNotIn(value, output)
        self.runner.refresh.assert_not_called()
        self.runner.confirmed.assert_not_called()
        return report

    def test_preview_is_standalone_and_json_contains_only_keys_and_digests(self):
        runner = self.runner
        preview = json.loads(runner.invoke("resumes", "fiction", "--json"))
        self.assertEqual(preview, dict(count=2, skipped=3, resumes=[
            dict(key=e.key, sha256=e.pin["sha256"]) for e in self.pool.entries]))
        output = runner.invoke("resumes", "fiction")
        for entry in self.pool.entries:
            self.assertIn(entry.key, output)
            self.assertIn(json.dumps(str(Path(entry.pin["path"]).relative_to(self.root))), output)
        self.assertNotIn("private-folder", output)
        self.assertEqual(self.scan.call_args_list, [call(Path("fiction"))] * 2)
        self.scan.side_effect = ValueError(auto.PRIVATE)
        self.assertIn("setup", runner.invoke("resumes", "fiction", "--json", code=2).lower())
        for mock in (self.load, runner.load, runner.current, runner.claim, runner.search, runner.refresh,
                     runner.deliver, runner.reserve):
            mock.assert_not_called()

    def test_setup_implies_automatic_profiles_and_excludes_title_and_both_cv_flags(self):
        options = ("setup", "--resume-library", "fiction", "--location", "Remote", "--apply")
        with patch.object(plans, "setup", return_value=0) as setup:
            self.runner.invoke(*options)
            args, = setup.call_args.args
            self.assertEqual((args.resume_library, args.location, args.auto_profile, args.apply,
                              args.title, args.cv, args.cv_path),
                             (Path("fiction"), "Remote", True, True, None, None, None))
            for extra in (("--title", auto.PRIVATE), ("--cv", "other.docx"), ("other.docx",)):
                self.runner.invoke(*options, *extra, code=2)
            setup.assert_called_once()
        self.scan.assert_not_called()

    def test_fixed_and_profile_only_plans_keep_their_original_cv_and_do_not_open_pool(self):
        runner = self.runner
        del runner.track["resume_library"]
        for automatic in (True, False):
            if not automatic:
                del runner.track["auto_profile"]
            report = pilot.once()
            row, = report["jobs"]
            self.assertEqual(row["status"], "submitted")
            self.assertEqual("profile_match" in row, automatic)
            self.assertNotIn("resume_match", row)
            self.assertEqual(runner.select.call_args.args[:2], (TEXT, self.first.attachment))
        self.assertEqual(runner.refresh.call_count, 2)
        for mock in (self.load, self.pick, self.check):
            mock.assert_not_called()

    def test_scoring_uses_each_verified_source_and_reserves_by_reassessed_priority(self):
        runner = self.runner
        weak = dict(auto.SECOND_JOB, decision=dict(HIT["decision"], priority="skip", fit="weak"),
                    application=dict(mode="stop", instructions="Weak overlap."))
        runner.jobs = [HIT, weak]
        runner.evidence.append((WORK, SECOND))
        slow = choice(self.first, HIT, priority="worth_investing")
        slow.file_check = dict(status="review", fixes=["Check formatting."])
        fast = choice(self.second, auto.SECOND_JOB,
                      suitability=dict(HIT["suitability"], explanation="Reassessed duties."))
        self.pick.side_effect = [slow, fast]
        original = deepcopy(runner.plan)
        report = self.report()
        self.load.assert_called_once_with(self.grant)
        self.assertEqual(runner.search.call_args.args, (TEXT,))
        self.assertFalse(runner.search.call_args.kwargs["confirmed"])
        self.assertEqual(self.pick.call_args_list, [call(self.pool, runner.first, HIT, DESCRIPTION),
                                                    call(self.pool, runner.second, weak, WORK)])
        selected, deferred = report["jobs"]
        self.assertEqual([(r["url"], r["status"], r["profile_match"]["key"], r["resume_match"])
                          for r in report["jobs"]], [(SECOND, "submitted", "P002", fast.summary),
                                                    (URL, "deferred", "P001", slow.summary)])
        self.assertEqual(selected["suitability"], fast.job["suitability"])
        self.assertEqual(deferred["ats"], slow.file_check)
        self.assertEqual(deferred["cv"], plans.version(dict(self.first.pin, path="CV")))
        self.assertNotIn(self.first.pin["sha256"][:10], str(report["recommendations"]))
        self.assertNotIn("R002", reports.render(report, local=False))
        self.assertNotIn("R002", str(reports.rows(report)))
        self.assertEqual([(c.args[0], c.kwargs["text"], c.kwargs["verified"]) for c in self.estimate.call_args_list],
                         [(auto.OTHER, self.second.text, WORK), (auto.ANCHOR, TEXT, DESCRIPTION)])
        expected = dict(pay.without_salary(runner.track), title=auto.OTHER, cv=self.second.pin)
        runner.focus.assert_called_once_with(self.second.text, auto.OTHER, runner.second)
        runner.select.assert_called_once_with(self.second.text, self.second.attachment, expected,
                                              {"roles": [{"title": auto.OTHER}]}, WORK)
        self.assertEqual(runner.form.call_args.args[:3], (SECOND, tailored(WORK).text, tailored(WORK).attachment))
        self.assertEqual(runner.reserve.call_args.args[1:], ("application", SECOND, "second"))
        runner.reserve.assert_called_once()
        self.assertTrue(runner.read.call_args_list)
        self.assertTrue(all(c == call(expected) for c in runner.read.call_args_list))
        self.assertTrue(self.check.call_args_list)
        self.assertTrue(all(c == call(self.grant) for c in self.check.call_args_list))
        self.assertEqual(runner.plan, original)

    def test_cooldown_cannot_carry_one_openings_evidence_into_the_next(self):
        runner = self.runner
        runner.jobs.append(auto.SECOND_JOB)
        runner.evidence.append((WORK, SECOND))
        self.pick.side_effect = [choice(self.second, HIT),
                                 choice(self.first, auto.SECOND_JOB, priority="worth_investing")]
        runner.reserve.side_effect = [engine.Blocked(auto.PRIVATE), "ticket"]
        rows = self.report()["jobs"]
        self.assertEqual([(r["status"], r["resume_match"]["key"]) for r in rows],
                         [("held", "R002"), ("submitted", "R001")])
        self.assertEqual([(c.args[0], c.args[1], c.args[2]["cv"], c.args[4]) for c in runner.select.call_args_list],
                         [(self.second.text, self.second.attachment, self.second.pin, DESCRIPTION),
                          (TEXT, self.first.attachment, self.first.pin, WORK)])
        self.assertEqual(runner.form.call_args.args[0], SECOND)

    def test_review_only_pass_uses_selected_file_checks_and_never_dispatches(self):
        runner = self.runner
        runner.plan["apply"] = False
        del runner.track["tailor"]
        self.pick.return_value.file_check = dict(status="blocked", fixes=["Review this file."])
        row, = self.report()["jobs"]
        self.assertEqual((row["status"], row["cv"], row["ats"]),
                         ("held", plans.version(dict(self.second.pin, path="CV")), self.pick.return_value.file_check))
        runner.select.assert_not_called()
        runner.reserve.assert_not_called()

    def test_invalid_grants_stop_privately_before_discovery(self):
        runner = self.runner
        self.load.side_effect = ValueError(auto.PRIVATE)
        self.assertIn("reapprove", runner.invoke("run", "--json", code=2).lower())
        self.load.side_effect = None
        self.pool.grant["files"].reverse()
        runner.invoke("run", code=2)
        self.pool.grant = deepcopy(self.grant)
        self.pool.entries = (self.second, self.first)
        runner.invoke("run", code=2)
        self.pool.entries = (self.first, self.second)
        runner.track["cv"] = self.second.pin
        runner.invoke("run", code=2)
        runner.track["cv"] = self.first.pin
        for change in (dict(research=True), dict(prospects={"queries": {}}), dict(outreach=[RULE])):
            with patch.dict(runner.plan, change):
                runner.invoke("run", code=2)
        del runner.track["auto_profile"]
        runner.invoke("run", code=2)
        for mock in (runner.search, runner.refresh, runner.reserve, runner.send, runner.form):
            mock.assert_not_called()

    def test_ambiguous_stale_and_unmatched_postings_never_reach_resume_selection(self):
        runner = self.runner
        for jobs, evidence in (([HIT, HIT], runner.evidence), ([HIT], runner.evidence * 2), ([HIT], []),
                               ([dict(HIT, decision=dict(HIT["decision"], status="unverified"))], runner.evidence)):
            runner.jobs, runner.evidence = jobs, evidence
            for row in self.report()["jobs"]:
                self.assertEqual(row["status"], "held")
                self.assertNotIn(self.first.pin["sha256"][:10], str(row))
        runner.jobs, runner.evidence = [HIT], [(DESCRIPTION, URL)]
        runner.choose.side_effect = [None, runner.second]
        for _ in range(2):
            self.assertEqual(self.report()["jobs"][0]["status"], "held")
        for mock in (self.pick, self.estimate, runner.select, runner.reserve):
            mock.assert_not_called()

    def test_no_choice_unenrolled_source_or_mismatched_opening_never_uses_seed(self):
        outsider = source(self.root, 3, "unknown.docx", TEXT)
        changed = deepcopy(self.second)
        changed.pin["sha256"] = self.first.pin["sha256"]
        forged = deepcopy(self.second)
        forged.text = TEXT
        wrong = choice(self.second, HIT)
        wrong.summary["key"] = self.first.key
        cases = [None, ValueError(auto.PRIVATE), choice(outsider, HIT), choice(changed, HIT), choice(forged, HIT),
                 wrong, choice(self.second, auto.SECOND_JOB), choice(self.second, HIT, location="Elsewhere")]
        self.pick.side_effect = cases
        for _ in cases:
            row, = self.report()["jobs"]
            self.assertEqual(row["status"], "held")
            self.assertNotIn("resume_match", row)
            self.assertNotIn(self.first.pin["sha256"][:10], str(row))
        for mock in (self.estimate, self.runner.focus, self.runner.reserve, self.runner.form, self.runner.send):
            mock.assert_not_called()

    def test_conflicts_screening_and_history_hold_the_selected_cv(self):
        runner = self.runner
        for changes in (dict(decision=dict(HIT["decision"], constraints="conflict", priority="skip")),
                        dict(suitability=dict(HIT["suitability"], ready=False)),
                        dict(ats=dict(status="blocked", fixes=[]))):
            self.pick.return_value = choice(self.second, HIT, **changes)
            row, = self.report()["jobs"]
            self.assertIn(row["status"], ("held", "skipped"))
            self.assertEqual(row["resume_match"]["key"], self.second.key)
        self.pick.return_value = choice(self.second, HIT)
        runner.jobs = [dict(HIT, decision=dict(HIT["decision"], constraints="conflict", priority="skip"))]
        self.assertIn(self.report()["jobs"][0]["status"], ("held", "skipped"))
        runner.jobs = [HIT]
        runner.history.side_effect = pilot.ledger.Blocked(auto.PRIVATE)
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        runner.reserve.assert_not_called()

    def test_original_bytes_and_non_neutral_packets_are_held_before_reserving(self):
        runner = self.runner
        bad = [packet(variant="original", text=self.second.text, attachment=self.second.attachment, letter=None),
               packet(attachment=document("Resume.docx", self.second.attachment["buffer"]), letter=None),
               packet(attachment=document("private.docx", b"new"), letter=None),
               packet(attachment=tailored(DESCRIPTION).attachment, letter=document("private.docx", b"letter"))]
        runner.select.side_effect = bad
        for _ in bad:
            self.assertEqual(self.report()["jobs"][0]["status"], "held")
        runner.reserve.assert_not_called()
        runner.form.assert_not_called()

    def assert_other_member_held(self, body):
        runner = self.runner
        other = source(self.root, 3, "third.docx", "Fictional third source")
        self.grant["files"].append(other.pin.copy())
        self.pool.grant = deepcopy(self.grant)
        self.pool.entries += (other,)
        runner.select.side_effect = [packet(description=body, text=other.text, letter=None,
                                            attachment=document("Resume.docx", other.attachment["buffer"]))]
        row, = self.report()["jobs"]
        runner.select.assert_called_once()
        self.assertEqual(runner.select.call_args.args[2]["cv"], self.second.pin)
        self.assertEqual(row["status"], "held")
        runner.reserve.assert_not_called()
        runner.form.assert_not_called()
        runner.send.assert_not_called()

    def test_form_holds_packet_matching_another_enrolled_resume_before_reserving(self):
        self.assert_other_member_held(DESCRIPTION)

    def test_mail_holds_packet_matching_another_enrolled_resume_before_reserving(self):
        runner = self.runner
        runner.plan["email_applications"] = [dict(RULE, title=auto.ANCHOR)]
        runner.evidence = [(WORK + INVITE, URL)]
        self.pick.return_value = choice(self.second, HIT, decision=dict(HIT["decision"], route="email",
                                                                        priority="quick_win"))
        expected = dict(pay.without_salary(runner.track), cv=self.second.pin)
        with patch.object(mailapply, "_bound", side_effect=lambda plan, track: track == expected):
            self.assert_other_member_held(WORK + INVITE)

    def test_changed_selected_data_or_other_library_file_blocks_before_and_after_reservation(self):
        runner = self.runner
        runner.read.side_effect = None
        runner.read.return_value = (TEXT, self.first.attachment)
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        runner.read.side_effect = self.read
        self.check.side_effect = ValueError(auto.PRIVATE)
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        runner.reserve.assert_not_called()

        def reserve(*args, **kwargs):
            self.check.side_effect = ValueError(auto.PRIVATE)
            return "ticket"

        self.check.side_effect = None
        runner.reserve.side_effect = reserve
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        runner.form.assert_not_called()
        runner.finish.assert_called_once_with(plans.root() / "pacing", "ticket", "held")

    def test_serialized_form_guard_rechecks_whole_library_after_form_checks(self):
        observed = []

        def submit(*args, allowed, dispatch, **kwargs):
            observed.append(allowed())

            def change():
                self.check.side_effect = ValueError(auto.PRIVATE)
                return True

            with dispatch(change) as enabled:
                observed.append(enabled)
            return "held", "Stopped."

        self.runner.form.side_effect = submit
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        self.assertEqual(observed, [True, False])
        self.runner.guard.assert_called_once_with("fiction", self.runner.plan, 1_800_001_000)

    def test_exact_mail_owns_route_and_guard_rechecks_selected_source(self):
        runner = self.runner
        email = dict(RULE, title=auto.OTHER)
        runner.plan["email_applications"] = [email]
        job = dict(HIT, title=auto.OTHER)
        runner.jobs = [job]
        runner.evidence = [(WORK, URL)]
        expected = dict(pay.without_salary(runner.track), title=auto.OTHER, cv=self.second.pin)
        # The mail builder owns the enrolled-pin extension to _bound.
        bound = self.enterContext(patch.object(mailapply, "_bound", side_effect=lambda plan, track: track == expected))
        self.pick.return_value = choice(self.second, job)
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        runner.reserve.assert_not_called()
        bound.side_effect = None
        bound.return_value = False
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        runner.reserve.assert_not_called()
        bound.return_value = True
        runner.evidence = [(WORK + INVITE, URL)]
        self.pick.return_value = choice(self.second, job, decision=dict(HIT["decision"], route="email",
                                                                       priority="quick_win"))
        observed = []

        def send(*args, active, guard, **kwargs):
            observed.append(active())
            self.check.side_effect = ValueError(auto.PRIVATE)
            with guard() as enabled:
                observed.append(enabled)
            return "held", "Stopped."

        runner.send.side_effect = send
        self.assertEqual(self.report()["jobs"][0]["status"], "held")
        self.assertEqual(observed, [True, False])
        working = dict(runner.plan, tracks=[pay.without_salary(runner.track)])
        self.assertEqual(runner.send.call_args.args[2:], (email, working, expected,
                                                         self.second.text, self.second.attachment))
        self.assertEqual(runner.send.call_args.kwargs["package"], tailored(WORK + INVITE))
        self.assertEqual(runner.reserve.call_args.args[1:], ("email_application", URL, "museum"))
        runner.form.assert_not_called()
