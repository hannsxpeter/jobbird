"""Fictional, offline snapshots. Never read a plan or run a scheduled action."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from datetime import date, datetime, timezone
from importlib import resources
from io import BytesIO, StringIO
import json
import unittest
from unittest.mock import patch

from jobhawk import cli, pipeline


TODAY = "2030-04-12"
ROW = dict(id="A1", stage="submitted", date="2030-04-05", channel="form")
PRIVATE = "private@example.test /hidden/letter.pdf Private job prose"
GUIDANCE = ("Manual review only. No automatic follow-up. Sent mail and uncertain attempts do not "
            "confirm an application. Interviews and offers do not prove JobHawk submitted one.")
CHECK = "Check application status in your records or the portal."
MAIL = "Check Sent and any receipt. Do not resend."
VERIFY = "Check the portal or Sent for a receipt. Do not retry."
PREPARE = "Review the interview time and prepare questions."
OFFER = "Review the written terms and decision deadline."


def action(label, stage, channel, started, due, priority, step):
    return dict(id=label, stage=stage, channel=channel, date=started, due_date=due,
                priority=priority, next_step=step)


def recurring(jobs):
    return dict(run_id="a" * 24, checked_at="2030-04-05T10:25:30.123456+00:00",
                mode="automatic", jobs=jobs, target=PRIVATE, next_check=1901630000,
                research=dict(past="done", prospective="local-only"),
                errors=[PRIVATE], coverage={"web": {"status": "ok"}}, recommendations=[PRIVATE])


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        for name in ("socket.getaddrinfo", "socket.socket", "subprocess.Popen", "pathlib.Path.home",
                     "jobhawk.pilot.once", "jobhawk.pilot._latest", "jobhawk.plans.current", "builtins.input"):
            self.enterContext(patch(name, side_effect=AssertionError("Unexpected external access")))

    def tearDown(self):
        self.assertEqual(self.out.getvalue() + self.err.getvalue(), "")

    def refuse(self, value, as_of=TODAY, *, render=False):
        with self.assertRaises(ValueError) as caught:
            if render:
                pipeline.render(value)
            else:
                pipeline.analyze(value, as_of=as_of)
        self.assertIn(str(caught.exception), {
            "Invalid pipeline snapshot.", "Invalid pipeline date.", "Invalid Autopilot report.",
            "Use a list of up to 500 records.", "Invalid pipeline report.",
        })
        self.assertNotIn(PRIVATE, str(caught.exception))

    def test_demo_matches_packaged_input_and_full_review(self):
        data = resources.files("jobhawk.examples").joinpath("pipeline.json").read_text(encoding="utf-8")
        report = pipeline.demo()
        self.assertEqual(report, pipeline.analyze(json.loads(data), as_of=TODAY))
        expected = dict(
            mode="pipeline", as_of=TODAY, total=9, skipped=0, guidance=GUIDANCE,
            skipped_by_status=dict(recommended=0, manual=0, held=0, deferred=0, skipped=0),
            stage_counts=dict(submitted=2, sent=1, uncertain=1, interview=2, offer=1, rejected=1, withdrawn=1),
            channel_counts=dict(form=4, email=2, manual=3),
            attention_today=["A5", "A1", "A9", "A3", "A2"], missing_confirmations=["A3", "A2"],
            due=[
                action("A5", "offer", "manual", "2030-04-08", "2030-04-11", "overdue", OFFER),
                action("A1", "submitted", "form", "2030-04-05", TODAY, "today", CHECK),
                action("A9", "interview", "manual", TODAY, TODAY, "today", PREPARE),
                action("A3", "uncertain", "form", "2030-04-10", None, "review", VERIFY),
                action("A2", "sent", "email", "2030-04-11", None, "review", MAIL),
                action("A4", "interview", "manual", "2030-04-09", "2030-04-14", "approaching", PREPARE),
                action("A8", "submitted", "form", "2030-04-01", "2030-04-23", "later", CHECK),
            ],
        )
        self.assertEqual(json.loads(json.dumps(report)), expected)
        self.assertEqual(pipeline.render(report), "\n".join([
            "JobHawk pipeline | 2030-04-12 | 9 snapshots", GUIDANCE,
            "Attention today | A5, A1, A9, A3, A2", "Missing confirmation | A3, A2",
            "Stages | 2 submitted | 1 sent | 1 uncertain | 2 interview | 1 offer | 1 rejected | 1 withdrawn",
            "Channels | 4 form | 2 email | 3 manual",
            "", "Overdue | 2030-04-11 | A5 | offer | manual | " + OFFER,
            "Today | 2030-04-12 | A1 | submitted | form | " + CHECK,
            "Today | 2030-04-12 | A9 | interview | manual | " + PREPARE,
            "Review | No date set | A3 | uncertain | form | " + VERIFY,
            "Review | No date set | A2 | sent | email | " + MAIL,
            "Approaching | 2030-04-14 | A4 | interview | manual | " + PREPARE,
            "Later | 2030-04-23 | A8 | submitted | form | " + CHECK,
        ]))

    def test_local_default_leap_day_and_seven_day_window(self):
        with patch("jobhawk.pipeline.date", wraps=date) as clock:
            clock.today.return_value = date(2032, 2, 29)
            report = pipeline.analyze([
                dict(ROW, id="Z99999", date="2032-02-29"),
                dict(ROW, id="A0", date="2032-02-22"),
                dict(ROW, id="A02", date="2032-02-20", next_date="2032-03-08"),
                dict(ROW, id="A2", date="2032-02-19", next_date="2032-02-20"),
                dict(ROW, id="B4", date="2032-02-12"),
            ])
        self.assertEqual(report["as_of"], "2032-02-29")
        self.assertEqual(report["attention_today"], ["B4", "A2", "A0"])
        self.assertEqual(report["due"], [
            action("B4", "submitted", "form", "2032-02-12", "2032-02-19", "overdue", CHECK),
            action("A2", "submitted", "form", "2032-02-19", "2032-02-20", "overdue", CHECK),
            action("A0", "submitted", "form", "2032-02-22", "2032-02-29", "today", CHECK),
            action("Z99999", "submitted", "form", "2032-02-29", "2032-03-07", "approaching", CHECK),
            action("A02", "submitted", "form", "2032-02-20", "2032-03-08", "later", CHECK),
        ])

    def test_undated_review_and_explicit_dates_do_not_imply_confirmation(self):
        rows = [dict(ROW, id="B3", stage="sent", channel="email", next_date="2030-04-14"),
                dict(ROW, id="B2", stage="uncertain", channel="email", next_date=TODAY),
                dict(ROW, id="A2", stage="offer"), dict(ROW, stage="interview")]
        report = pipeline.analyze(rows, as_of=TODAY)
        self.assertEqual(report, pipeline.analyze(rows[::-1], as_of=TODAY))
        self.assertEqual(report["stage_counts"]["submitted"], 0)
        self.assertEqual(report["missing_confirmations"], ["B2", "B3"])
        self.assertEqual(report["attention_today"], ["B2", "A1", "A2"])
        self.assertEqual(report["due"], [
            action("B2", "uncertain", "email", "2030-04-05", TODAY, "today", VERIFY),
            action("A1", "interview", "form", "2030-04-05", None, "review", PREPARE),
            action("A2", "offer", "form", "2030-04-05", None, "review", OFFER),
            action("B3", "sent", "email", "2030-04-05", "2030-04-14", "approaching", MAIL),
        ])

    def test_zero_and_terminal_only_keep_counts_without_identifiers(self):
        empty = pipeline.analyze([], as_of=TODAY)
        self.assertEqual(empty["total"], 0)
        self.assertEqual(empty["due"], [])
        self.assertIn("Attention today | None", pipeline.render(empty))
        self.assertIn("Missing confirmation | None", pipeline.render(empty))
        terminal = pipeline.analyze([dict(ROW, id="Z101", stage="rejected", next_date=TODAY),
                                     dict(ROW, id="Z102", stage="withdrawn")], as_of=TODAY)
        self.assertEqual(terminal, dict(empty, total=2, channel_counts=dict(form=2, email=0, manual=0),
                                        stage_counts=dict(empty["stage_counts"], rejected=1, withdrawn=1)))
        self.assertNotIn("Z10", pipeline.render(terminal))

    def test_autopilot_uses_utc_day_while_snapshots_use_local_day(self):
        previous = recurring([dict(status="submitted")])
        recent = dict(previous, checked_at="2030-04-12T02:29:00Z")
        with (patch("jobhawk.pipeline.date", wraps=date) as local,
              patch("jobhawk.pipeline.datetime", wraps=datetime) as utc):
            local.today.return_value = date(2030, 4, 11)
            utc.now.return_value = datetime(2030, 4, 12, 2, 30, tzinfo=timezone.utc)
            report = pipeline.analyze(recent)
            utc.now.assert_called_once_with(timezone.utc)
            self.assertEqual(report, pipeline.analyze([dict(ROW, date=TODAY)], as_of=TODAY))
            self.assertNotIn(PRIVATE, json.dumps(report) + pipeline.render(report))
            self.assertEqual(pipeline.analyze(previous)["due"], [
                action("A1", "submitted", "form", "2030-04-05", TODAY, "today", CHECK)])
            self.assertEqual(pipeline.analyze([ROW]), pipeline.analyze([ROW], as_of="2030-04-11"))
            self.refuse(recent, as_of="2030-04-11")
            self.refuse(dict(recent, checked_at="2030-04-13T00:00:00Z"), as_of=None)

    def test_autopilot_demo_json_before_preview_date_skips_both_rows(self):
        with redirect_stdout(StringIO()) as stream:
            self.assertEqual(cli.main(["autopilot", "demo", "--json"]), 0)
        preview = json.loads(stream.getvalue())
        with patch("jobhawk.pipeline.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 31, tzinfo=timezone.utc)
            report = pipeline.analyze(preview)
        empty = pipeline.analyze([], as_of="2026-12-31")
        self.assertEqual(report, dict(empty, skipped=2,
                                      skipped_by_status=dict(empty["skipped_by_status"], recommended=1, manual=1)))
        text = pipeline.render(report)
        self.assertIn("Skipped 2 | 1 recommended | 1 manual", text)
        for value in ("Paper Museum", "North Studio", "example.org", "CV", "docx", "Analyst"):
            self.assertNotIn(value, text + json.dumps(report))

    def test_recurring_report_projects_only_attempts_by_original_position(self):
        jobs = [dict(status=status, approach=route, id="X100", date=PRIVATE, next_date=PRIVATE,
                     company=PRIVATE, title=PRIVATE, cv=PRIVATE, letter=PRIVATE, url=PRIVATE,
                     next_step=PRIVATE, reason=PRIVATE, ats={"status": "submitted"}, suitability={"gaps": [PRIVATE]})
                for status, route in (
                    ("recommended", PRIVATE), ("submitted", "Automatic Lever application"),
                    ("manual", PRIVATE), ("held", "Email application with CV"), ("deferred", PRIVATE),
                    ("sent", "Approved email only"), ("skipped", PRIVATE), ("uncertain", "Cold email with CV"),
                    ("uncertain", "Automatic Workday application"), ("uncertain", PRIVATE),
                )]
        raw = recurring(jobs)
        original = deepcopy(raw)
        report = pipeline.analyze(raw, as_of=TODAY)
        self.assertEqual(raw, original)
        expected = pipeline.analyze([
            dict(ROW, id="A2"), dict(ROW, id="A6", stage="sent", channel="email"),
            dict(ROW, id="A8", stage="uncertain", channel="email"), dict(ROW, id="A9", stage="uncertain"),
            dict(ROW, id="A10", stage="uncertain", channel="manual"),
        ], as_of=TODAY)
        self.assertEqual(report, dict(expected, skipped=5,
                                      skipped_by_status=dict(recommended=1, manual=1, held=1, deferred=1, skipped=1)))
        result = pipeline.render(report) + json.dumps(report)
        for value in ("private", "example.test", "hidden", "letter.pdf", "Private job prose", "X100",
                      "Lever", "Workday", raw["run_id"], "prospective"):
            self.assertNotIn(value, result)
        self.assertIn("1 held", result)

    def test_all_autopilot_routes_use_fixed_labels_only(self):
        routes = ["Approved email only", "Email application with CV", "Cold email with CV"]
        forms = [f"Automatic {board} application" for board in ("Lever", "Greenhouse", "Ashby", "Workable", "Workday")]
        for label, channel in [(s, "email") for s in routes] + [(s, "form") for s in forms] + [
                ("Cold email with CV " + PRIVATE, "manual"), ("", "manual")]:
            with self.subTest(route=label):
                raw = recurring([dict(status="uncertain", approach=label)])
                self.assertEqual(pipeline.analyze(raw, as_of=TODAY),
                                 pipeline.analyze([dict(ROW, stage="uncertain", channel=channel)], as_of=TODAY))
        for mode in ("waiting", "review"):
            self.assertEqual(pipeline.analyze(dict(recurring([]), mode=mode), as_of=TODAY),
                             pipeline.analyze([], as_of=TODAY))

    def test_500_rows_and_refusal_before_filtering(self):
        rows = [dict(ROW, id=f"A{i}") for i in range(1, 501)]
        snapshot = deepcopy(rows)
        report = pipeline.analyze(rows, as_of=TODAY)
        self.assertEqual(rows, snapshot)
        self.assertEqual(report["due"], [action(row["id"], "submitted", "form", row["date"], TODAY, "today", CHECK)
                                         for row in sorted(rows, key=lambda row: row["id"])])
        self.assertEqual(report, pipeline.analyze(recurring([{"status": "submitted"}] * 500), as_of=TODAY))
        self.refuse(rows + [dict(ROW, id="A501")])
        self.refuse(recurring([{"status": "held"}] * 501))

    def test_invalid_snapshots_and_duplicates_refuse_without_echo(self):
        for value in (None, False, (), iter([]), PRIVATE, {}, [None], [1], [[]], [PRIVATE],
                      [ROW, dict(ROW, stage="rejected")], [dict(ROW, **{PRIVATE: PRIVATE})]):
            self.refuse(value)
        for key in ROW:
            self.refuse([{k: v for k, v in ROW.items() if k != key}])
        for key, bad in {
            "id": ["", "a1", "AA1", "A", "A000000", "A1\n", "A١", "Ａ1", "X" * 10000],
            "stage": ["Submitted", "held", "unconfirmed", "manual", "sent ", "SENT", "recommended"],
            "channel": ["Email", "mail", "form ", "FORM", "unknown"],
        }.items():
            for value in bad + [False, None, 1, [], {}, PRIVATE]:
                self.refuse([dict(ROW, **{key: value})])

    def test_strict_dates_chronology_and_calendar_limits(self):
        for value in (None, [], {}, True, 1, "", PRIVATE, "2030-02-29", "2030-04-31", "0000-01-01",
                      "2030-4-01", "2030-W13-1", "20300401", TODAY + "\n", TODAY + "T12:00:00Z"):
            self.refuse([dict(ROW, date=value)])
            self.refuse([dict(ROW, next_date=value)])
            if value is not None:
                self.refuse([ROW], value)
        self.refuse([dict(ROW, date="2030-04-13", stage="withdrawn")])
        self.refuse([dict(ROW, next_date="2030-04-04")])
        last = "9999-12-31"
        self.refuse([dict(ROW, date=last)], last)
        report = pipeline.analyze([dict(ROW, date=last, next_date=last)], as_of=last)
        self.assertEqual(report["due"], [action("A1", "submitted", "form", last, last, "today", CHECK)])

    def test_reject_malformed_or_future_autopilot_reports(self):
        raw = recurring([dict(status="submitted")])
        for key in ("mode", "jobs", "checked_at"):
            self.refuse({k: v for k, v in raw.items() if k != key})
        for key, bad in {
            "jobs": [True, None, {}, PRIVATE, [None], [{}], [dict(status=[])], [dict(status=PRIVATE)],
                     [dict(status="Submitted")], [dict(status="interview")], [dict(status="unconfirmed")]],
            "checked_at": [None, 1, [], PRIVATE, TODAY, "2030-04-05X10:25:30Z", "2030-02-29T10:25:30Z",
                           "2030-04-13T10:25:30Z", "2030-04-05T24:00:00Z", "2030-04-05T10:25:30",
                           "2030-04-05T10:25:30Z" + PRIVATE],
            "mode": [None, [], "Automatic", "waiting", "review", "fictional preview", PRIVATE],
        }.items():
            for value in bad:
                self.refuse(dict(raw, **{key: value}))

    def test_render_never_prints_injected_fields(self):
        report = pipeline.analyze([ROW], as_of=TODAY)
        self.assertEqual(pipeline.render(report).splitlines()[0], "JobHawk pipeline | 2030-04-12 | 1 snapshot")
        for key in ("mode", "as_of", "total", "attention_today", "missing_confirmations", "due"):
            self.refuse(dict(report, **{key: PRIVATE}), render=True)
        for key in report["due"][0]:
            self.refuse(dict(report, due=[dict(report["due"][0], **{key: PRIVATE})]), render=True)
        self.refuse(dict(report, channel_counts={"form": PRIVATE}), render=True)
        self.refuse(None, render=True)

    def test_missing_or_corrupt_example_has_no_path_or_decoder_details(self):
        with patch("jobhawk.pipeline.resources.files") as files:
            stream = files.return_value.joinpath.return_value.open
            for failure in (OSError(PRIVATE), BytesIO(PRIVATE.encode()), BytesIO(b"[" * 10000)):
                stream.side_effect = [failure]
                with self.assertRaisesRegex(ValueError, "^Cannot read the pipeline example[.]$"):
                    pipeline.demo()
