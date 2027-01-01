"""An advisory list cannot initiate an application or authorize another attempt."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import holds, reports
from test_autopilot import URL


NOW = 1800000000
SECOND = URL.replace("museum", "paper").replace("aa00", "bb00")


def job(url=URL, status="held", **changes):
    return dict(dict(url=url, title="Systems Analyst", company="museum", status=status,
                     cv="private.docx", salary="private", contact="secret@example.test",
                     reason="untrusted text", next_step="untrusted text"), **changes)


def pass_with(previous, *rows, now=NOW):
    report = dict(jobs=list(rows), next_check=now + 3601)
    holds.update(report, previous, now)
    return report["holds"]


class HoldTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError))
        self.enterContext(patch("jobhawk.engine.reserve", side_effect=AssertionError))

    def test_revisit_only_current_recommended_jobs_with_backoff(self):
        current, clock = [], NOW
        for delay in (3600, 21600, 86400, 86400):
            current = pass_with(current, job(hold_kind="recheck"), now=clock)
            item, = current
            self.assertEqual(item["recheck_after"], clock + delay)
            clock += delay
            batch = dict(jobs=[job(status="recommended"), job(SECOND, "recommended"), job(status="manual")])
            holds.defer(batch, current, clock - 1)
            self.assertEqual([r["status"] for r in batch["jobs"]], ["held", "recommended", "manual"])
            self.assertEqual(pass_with(current, *batch["jobs"][:2], now=clock - 1), current)
            fresh = dict(jobs=[job(status="recommended")])
            holds.defer(fresh, current, clock)
            self.assertEqual(fresh["jobs"], [job(status="recommended")])
        self.assertEqual(pass_with(current, job(status="submitted"), now=clock), [])

    def test_other_search_tracks_cannot_shorten_a_wait(self):
        timed = job(hold_kind="recheck")
        first = pass_with([], timed)
        second = pass_with(first, timed, now=NOW + 3600)
        for status in ("manual", "skipped", "held", "deferred"):
            with self.subTest(status=status):
                interim = pass_with(second, job(status=status), now=NOW + 7200)
                self.assertEqual(interim, second)
                report = dict(jobs=[job(status="recommended")])
                holds.defer(report, interim, NOW + 10800)
                self.assertEqual(report["jobs"][0]["hold_kind"], "waiting")
                third = pass_with(interim, timed, now=NOW + 25200)
                self.assertEqual(third[0]["recheck_after"], NOW + 25200 + 86400)
        self.assertEqual(pass_with(second, job(status="uncertain"), now=NOW + 7200)[0]["kind"], "review")
        self.assertEqual(pass_with(second, job(status="submitted"), now=NOW + 7200), [])

    def test_retain_between_passes_expire_and_clear_on_resolution(self):
        current = pass_with([], job(hold_kind="recheck"), job(SECOND, "uncertain"))
        self.assertEqual([r["kind"] for r in current], ["recheck", "review"])
        self.assertIsNone(current[1]["recheck_after"])
        self.assertEqual(pass_with(current, now=NOW + 90000), current)
        self.assertEqual(pass_with(current, now=NOW + 31 * 86400), [])
        self.assertEqual(pass_with(current, job(status="sent"), job(SECOND, "submitted")), [])
        self.assertEqual(pass_with(current, job(SECOND, hold_kind="recheck"))[0]["kind"], "review")
        self.assertEqual(pass_with([], job(hold_kind="review"))[0]["kind"], "review")
        self.assertEqual(pass_with([], job())[0]["kind"], "screen")
        self.assertEqual(pass_with([], job(status="manual"), job(status="deferred")), [])

    def test_bounded_newest_unique_public_rows_only(self):
        rows = []
        for offset in range(0, 250, 50):
            batch = (job(URL[:-4] + f"{i:04d}") for i in range(offset, offset + 50))
            rows = pass_with(rows, *batch, now=NOW + offset)
        self.assertEqual(len(rows), 200)
        self.assertEqual({r["url"] for r in rows}, {URL[:-4] + f"{i:04d}" for i in range(50, 250)})
        rows = pass_with([], job(), job(), job("file:///private"), job(URL + "?token=private"),
                         job("https://unrelated.example/job"), job(SECOND, title="\x1b[1m"))
        self.assertEqual(len(rows), 1)
        self.assertNotRegex(json.dumps(rows), "private|secret|untrusted|docx")

    def test_read_only_counts_and_private_rendering(self):
        self.assertFalse((self.home / ".jobhawk").exists())
        with self.assertRaises(ValueError):
            holds.show(True)
        self.assertFalse((self.home / ".jobhawk").exists())
        report = dict(run_id="a" * 24, holds=pass_with([], job(hold_kind="recheck"), job(SECOND, "uncertain")),
                      jobs=[], errors=[], recommendations=[])
        from jobhawk import pilot, plans
        folder = plans.private(plans.root() / "reports")
        pilot._save(folder, report)
        path = folder / (report["run_id"] + ".json")
        original = path.read_bytes()
        self.assertIn("autopilot holds", reports.render(report))
        self.assertNotIn("autopilot holds", reports.render(report, local=False))
        self.assertNotIn(URL, str(reports.rows(report)))
        with patch.object(plans, "current", return_value=("token", None, 1, NOW, report["run_id"])):
            self.assertEqual(holds.previous("token"), report["holds"])
            self.assertEqual(holds.previous("other"), [])
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(holds.show(True, summary=True), 0)
            self.assertEqual(json.loads(out.getvalue()), dict(total=2, screen=0, review=1, recheck=1))
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(holds.show(False), 0)
            self.assertIn(URL, out.getvalue())
            self.assertIn("UTC", out.getvalue())
            self.assertEqual(path.read_bytes(), original)
            report["holds"][0]["title"] = "bad\nline"
            pilot._save(folder, report)
            self.assertEqual(holds.previous("token"), [])
            with self.assertRaises(ValueError):
                holds.show(True)

    def test_before_first_report_is_distinct_from_a_check_with_no_holds(self):
        from jobhawk import plans, pilot
        folder = plans.private(plans.root() / "reports")
        with patch.object(plans, "current", return_value=("token", None, 1, NOW, None)):
            self.assertEqual(holds.previous("token"), [])
            from jobhawk import cli
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as errors:
                self.assertEqual(cli.main(["autopilot", "holds", "--summary", "--json"]), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("No saved run report", errors.getvalue())
        report = dict(run_id="a" * 24, jobs=[], holds=[])
        pilot._save(folder, report)
        with patch.object(plans, "current", return_value=("token", None, 1, NOW, report["run_id"])):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(holds.show(True, summary=True), 0)
            self.assertEqual(json.loads(out.getvalue()), dict(total=0, review=0, recheck=0, screen=0))

    def test_old_or_missing_snapshot_is_not_required_for_discovery(self):
        from jobhawk import plans, pilot
        folder = plans.private(plans.root() / "reports")
        report = dict(run_id="a" * 24, jobs=[])
        pilot._save(folder, report)
        with patch.object(plans, "current", return_value=("token", None, 1, NOW, report["run_id"])):
            self.assertEqual(holds.previous("token"), [])
            path = folder / (report["run_id"] + ".json")
            path.unlink()
            self.assertEqual(holds.previous("token"), [])
            if hasattr(Path, "symlink_to"):
                try:
                    path.symlink_to(self.home / "absent")
                except OSError:
                    return
                with self.assertRaises(ValueError):
                    holds.show(True)
