"""Fictional host assertions. The journal and all external actions stay offline."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import jobhawk
from jobhawk import cli, inbox_match, ledger, mail_receipts


NOW = datetime(2026, 3, 10, 12)
TODAY = NOW.date()
START = NOW.replace(hour=0) - timedelta(days=6)
SNAPSHOT = "a" * 64


def row(line=7, **changes):
    return dict(line=line, company="Café & Co.", role="Systems Analyst", aliases=[],
                day=TODAY.isoformat(), status="unconfirmed", used="") | changes


def event(message="M_1", when=NOW, **changes):
    return dict(id=message, company="Cafe\u0301 and Co", role="Systems Analyst", kind="application_received",
                received_at=when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")) | changes


def change(item, line=7, provider="gmail"):
    digest = sha256(f"{provider}\n{item['id']}".encode()).hexdigest()
    return dict(line=line, kind=item["kind"], digest=digest,
                at=int(datetime.fromisoformat(item["received_at"]).timestamp()))


class Offline(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("time.time", return_value=NOW.timestamp()))
        for target in ("socket.socket", "socket.getaddrinfo", "sqlite3.connect", "pathlib.Path.home",
                       "jobhawk.plans.current", "jobhawk.plans.claim", "jobhawk.hunt.report",
                       "jobhawk.engine.submit", "jobhawk.reports.email"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))


class InboxMatch(Offline):
    def test_fixed_week_queries_separate_from_safe_candidates(self):
        rows = [row(1, aliases=["Analyst"]), row(2, status="confirmed", used="f" * 64),
                row(3, status="sent", day=(TODAY - timedelta(days=186)).isoformat()),
                row(4, status="ineligible"), row(5, day=(TODAY - timedelta(days=187)).isoformat()),
                row(6, day=(TODAY + timedelta(days=1)).isoformat()), row(7, aliases=["private.pdf"])]
        candidates = [{k: v for k, v in r.items() if k != "used"} for r in rows[:3]]
        end = NOW.replace(hour=0) + timedelta(days=1)
        terms = (*mail_receipts._WORDS, '"interview"', '"availability"', '"unfortunately"', '"not selected"',
                 '"rejected"', '"rejection"', '"not moving forward"', '"other candidates"', '"not to proceed"')
        for provider, tool in (("gmail", "search_emails"), ("outlook", "search_messages")):
            plan = inbox_match.plan(rows, provider)
            query, = plan["queries"]
            self.assertEqual(json.loads(json.dumps(plan)),
                             dict(provider=provider, tool=tool, queries=[query], candidates=candidates))
            self.assertEqual(inbox_match.plan([row(company="Other", role="Planner")], provider)["queries"], [query])
            self.assertEqual(inbox_match.plan(rows[3:], provider),
                             dict(provider=provider, tool=tool, queries=[], candidates=[]))
            if provider == "gmail":
                self.assertEqual(query, "in:anywhere -in:sent -in:draft -in:spam "
                                 f"after:{int(START.timestamp()) - 1} before:{int(end.timestamp())} "
                                 + "{subject:application " + " ".join(terms) + "}")
                self.assertNotIn("-in:trash", query)
            else:
                self.assertEqual(query, "(" + " OR ".join(terms) + f") received>={START.date()} received<{end.date()}")
            plan["candidates"][0]["aliases"].clear()
            self.assertEqual(rows[0]["aliases"], ["Analyst"])

    def test_precise_labels_and_aliases_on_each_eligible_status_in_time_order(self):
        rows = [row(1, day=START.date().isoformat()), row(2, role="Planner", status="sent"),
                row(3, role="Operations", aliases=["C++ Lead", "C++ Lead."], status="confirmed", used="a" * 64)]
        items = [event("a", START), event("b", NOW - timedelta(hours=1), role="PLANNER.", kind="rejected"),
                 event("AA-b_C+1==", role="C++ Lead", kind="interview_requested")]
        for provider in ("gmail", "outlook"):
            self.assertEqual(inbox_match.match(rows[::-1], provider, items[::-1]),
                             [change(item, i, provider) for i, item in enumerate(items, 1)])
        for extra in (dict(role="Analyst"), dict(role="Lead C++"), dict(role="C# Lead"),
                      dict(role="Head of Operations"), dict(company="Cafe"), dict(company="Café & Co Inc")):
            self.assertEqual(inbox_match.match(rows, "gmail", [event(**extra)]), [])

    def test_local_window_at_midnight_future_and_application_day_boundaries(self):
        first = START.date() - timedelta(days=180)
        offset = timezone(timedelta(hours=14))
        item = event(received_at=START.astimezone(offset).isoformat())
        self.assertEqual(inbox_match.match([row(day=str(first))], "gmail", [item]), [change(item)])
        for day, when in ((first - timedelta(days=1), START), (first, START - timedelta(seconds=1)),
                          (TODAY, NOW.replace(hour=0) - timedelta(seconds=1)), (TODAY, NOW + timedelta(seconds=1))):
            self.assertEqual(inbox_match.match([row(day=str(day))], "gmail", [event(when=when)]), [])

    def test_competitors_include_hidden_aliases_and_all_dates_without_tiebreaking(self):
        for status in ("confirmed", "sent", "ineligible", "unconfirmed"):
            for other in (row(8, status=status), row(8, role="private.pdf", status=status, aliases=["Systems Analyst"]),
                          row(8, status=status, day="2001-01-01")):
                for rows in ([row(), other], [other, row()]):
                    self.assertEqual(inbox_match.match(rows, "gmail", [event()]), [])
        self.assertEqual(inbox_match.match([row(status="ineligible")], "gmail", [event()]), [])

    def test_scoped_replay_and_same_id_conflicts_before_date_or_target_filters(self):
        item = event("A" * 512)
        rows = [row(), row(8, role="Other", status="confirmed", used=change(item)["digest"])]
        self.assertEqual(inbox_match.match(rows, "gmail", [item]), [])
        self.assertEqual(inbox_match.match(rows, "outlook", [item, item]), [change(item, provider="outlook")])
        for bad in (event(company="Elsewhere"), event(role="Other"), event(kind="rejected"),
                    event(when=NOW - timedelta(seconds=1)), event(when=NOW + timedelta(seconds=1)),
                    event(when=NOW - timedelta(days=7))):
            items = [event(), bad, event(), event("new")]
            for batch in (items, items[::-1]):
                self.assertEqual(inbox_match.match(rows, "gmail", batch), [change(event("new"))])

    def test_distinct_updates_for_one_line_survive_for_journal_resolution(self):
        first = event(when=NOW - timedelta(hours=1))
        second = event("M_2", kind="interview_requested")
        self.assertEqual(inbox_match.match([row()], "gmail", [second, first, second]), [change(first), change(second)])

    def test_refuse_sensitive_or_generic_labels_and_malformed_items_as_a_whole(self):
        for value in ("https://private.example", "private@email.test", "private.pdf", "Click here", "unfortunately",
                      "Application received", "Interview invitation", "Your application", "Employer", "Position",
                      "interview_requested", "application_received", "Not moving forward",
                      "Your application for Analyst"):
            for field in ("company", "role"):
                fields = {field: value}
                self.assertEqual(inbox_match.plan([row(**fields)], "gmail")["candidates"], [])
                with self.assertRaises(ValueError):
                    inbox_match.match([row()], "gmail", [event(**fields)])
        for bad in (None, (), {}, [event()] * 101, [None], [{}], [event(body="private")], [event(id=1)],
                    [event(id="x" * 513)], [event(id="<private>")], [event(id="x\n")], [event(id="")],
                    [event(kind=True)], [event(kind="sent")], [event(kind="Rejected")], [event(role=None)]):
            with self.assertRaises(ValueError):
                inbox_match.match([row()], "gmail", bad)
        for stamp in (None, True, "2026-03-10", "2026-03-10T01:02:03", "2026-03-10 01:02:03Z", "2026-03-10T01:02Z",
                      "2026-03-10T12:00:00.1Z", "2026-02-31T12:00:00Z", "2026-03-10T01:02:03+01:60",
                      "2026-03-10T01:02:03+24:00", "2026-03-10T01:02:03Z\n"):
            with self.assertRaises(ValueError):
                inbox_match.match([row()], "outlook", [event(), event("bad", received_at=stamp)])

    def test_bound_plans_and_index_all_attempts_once(self):
        for rows, provider in (([], "imap"), ([], None), ([row(), row()], "gmail"), ([row(0)], "outlook"),
                               ([row(status="unknown")], "gmail"), ([row(aliases=["A"] * 9)], "gmail")):
            with self.assertRaises(ValueError):
                inbox_match.plan(rows, provider)
            with self.assertRaises(ValueError):
                inbox_match.match(rows, provider, [])
        rows = [row(i, role=f"Planner {i}") for i in range(1, 502)]
        with self.assertRaises(ValueError):
            inbox_match.plan(rows, "gmail")
        items = [event(f"m{i}", NOW - timedelta(seconds=100 - i), role=f"Planner {i}") for i in range(1, 101)]
        with patch.object(mail_receipts, "_words", wraps=mail_receipts._words) as words:
            self.assertEqual(inbox_match.match(rows, "gmail", items), [change(e, i) for i, e in enumerate(items, 1)])
            self.assertLessEqual(words.call_count, 4 * (len(rows) + len(items)))


class InboxCLI(Offline):
    def setUp(self):
        super().setUp()
        self.folder = self.enterContext(patch("jobhawk.apply._folder", return_value=Path("fictional")))
        self.sync = Mock(spec=["run"])
        self.enterContext(patch.object(jobhawk, "inbox_sync", self.sync, create=True))
        self.payload = dict(snapshot=SNAPSHOT, events=[event()])

    def invoke(self, *args, data=None, code=0, **kwargs):
        with patch("sys.stdin", data), redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            try:
                actual = cli.main(["autopilot", "inbox", *args], **kwargs)
            except SystemExit as exc:
                actual = exc.code
        self.assertEqual(actual, code)
        for private in ("fictional", "M_1", "Systems Analyst"):
            self.assertNotIn(private, out.getvalue() + err.getvalue())
        if not code:
            self.assertEqual(err.getvalue(), "")
            return json.loads(out.getvalue())

    def test_plan_never_reads_input_and_sync_forwards_exact_payload(self):
        for provider in ("gmail", "outlook"):
            plan = dict(provider=provider, queries=[], candidates=[], snapshot=SNAPSHOT,
                        tool=mail_receipts._TOOLS[provider])
            self.sync.run.return_value = plan
            self.assertEqual(self.invoke("--plan", provider, "--json", data=Mock(read=self.fail)), plan)
            self.sync.run.assert_called_once_with(Path("fictional"), provider, None, dry_run=False)
            self.sync.run.reset_mock()
            for dry in (True, False):
                report = dict(provider=provider, dry_run=dry, changes=[])
                self.sync.run.return_value = report
                raw = json.dumps(self.payload).encode().ljust(512 * 1024)
                stream = BytesIO(raw)
                with patch.object(stream, "read", wraps=stream.read) as read:
                    result = self.invoke("--sync", provider, "--json", *(["--dry-run"] if dry else []), data=stream)
                    read.assert_called_once_with(512 * 1024 + 1)
                self.assertEqual(result, report)
                self.sync.run.assert_called_once_with(Path("fictional"), provider, self.payload, dry_run=dry)
                self.sync.run.reset_mock()

    def test_refuse_invalid_options_and_nonlocal_dispatch_before_stdin_or_history(self):
        stream = Mock(isatty=lambda: False, read=self.fail)
        for flags in ("", "--json", "--sync gmail", "--plan outlook", "--plan gmail --dry-run --json",
                      "--sync gmail --plan gmail --json", "--sync gmail --sync outlook --json",
                      "--plan gmail --plan gmail --json", "--sync gmail --json --json",
                      "--sync gmail --dry-run --dry-run --json", "--sync gmail --json --apply",
                      "--sync gmail --json fictional", "--plan fictional --json", "--sync fictional --json",
                      "--sy gmail --json", "--plan gmail --j", "--sync outlook --dry --json"):
            with self.subTest(flags=flags):
                self.invoke(*flags.split(), data=stream, code=2)
        for flag in ("--sync", "--plan"):
            self.invoke(flag, "gmail", "--json", data=stream, on_report=self.fail, code=2)
        self.sync.run.assert_not_called()
        self.folder.assert_not_called()

    def test_bad_input_cannot_become_a_plan_or_reach_the_journal(self):
        valid = json.dumps(self.payload)
        for data in (None, Mock(isatty=lambda: True, read=self.fail), BytesIO(b"\xff"), BytesIO(b""),
                     BytesIO(valid.encode().ljust(512 * 1024 + 1)), StringIO(valid + " fictional"),
                     StringIO("null"), StringIO("[]"), StringIO("{}"), StringIO("[" * 2000 + "]" * 2000),
                     StringIO('{"events":[],' + valid[1:]), StringIO(valid.replace('"M_1"', '"M_1", "id":"M_1"')),
                     *(StringIO(valid.replace('"M_1"', value)) for value in ("null", "NaN", "Infinity", "1e309", "2")),
                     *(StringIO(json.dumps(self.payload | bad)) for bad in
                       (dict(snapshot=None), dict(snapshot="A" * 64), dict(snapshot="a" * 63), dict(events=None),
                        dict(events=[event()] * 101), dict(events=[event(body="fictional")]),
                        dict(events=[event(kind="offer")]), dict(account="fictional")))):
            self.invoke("--sync", "gmail", "--json", data=data, code=2)
        self.sync.run.assert_not_called()
        self.folder.assert_not_called()

    def test_journal_errors_are_private(self):
        for error in (ValueError, ledger.Blocked, OSError):
            self.sync.run.side_effect = error("fictional M_1")
            self.invoke("--sync", "outlook", "--json", data=StringIO(json.dumps(self.payload)), code=2)
            self.sync.run.assert_called_once()
            self.sync.run.reset_mock()

    def test_inbox_words_as_arguments_do_not_change_receipt_errors(self):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["applications", "--sync-receipts", "gmail", "--company", "inbox",
                      "--check", "autopilot", "--json"])
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(json.loads(out.getvalue()), {"error": "Check the applications options.", "rows": []})
        self.sync.run.assert_not_called()
