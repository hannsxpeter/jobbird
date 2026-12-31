"""One local scout preview with fictional data and discovery intercepted."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobhawk import cli, hunt, routing, shortlist


CV = "Data Analyst\nBuilt dashboards with SQL."
BOARDS = ("greenhouse:museum", "ashby:sample", "lever:studio")
CREDIT = "Remote job data from Himalayas | https://himalayas.app"


class ScoutPreviewTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(self.home))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError))
        self.enterContext(patch.object(routing, "DEFAULT_BOARDS", BOARDS))
        self.discover = self.enterContext(patch.object(hunt, "report"))
        self.cv = self.home / "sample.txt"
        self.cv.write_bytes(CV.encode("utf-8"))

    def invoke(self, *flags, code=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            try:
                status = cli.main(["scout", str(self.cv), *flags])
            except SystemExit as exc:
                status = exc.code
        self.assertEqual(status, code, err.getvalue() + out.getvalue())
        return out.getvalue()

    def result(self, coverage, **fields):
        self.discover.return_value = dict(mode="scout", role="Data Analyst", ranking="Ranked by fit",
                                          source="fallback", coverage=coverage, errors=[], jobs=[]) | fields

    def test_no_exa_keeps_attribution_and_full_manual_link_without_writing_state(self):
        path = "https://himalayas.app/companies/museum/jobs/analyst"
        url = path + "?via=public-feed"
        job, = shortlist.rank(CV, [dict(company="Museum", title="Data Analyst", url=path)])
        job.update(provider="himalayas", url=url)
        coverage = {"himalayas": dict(status="ok", accepted=1), "boards": dict(status="empty", accepted=0)}
        self.result(coverage, jobs=[job], attribution=CREDIT)
        output = self.invoke("--no-exa")
        self.discover.assert_called_once_with(CV, hits=None, limit=10, crawl=False,
                                              providers=["himalayas", "boards"], board_ids=list(BOARDS))
        self.assertIn(CREDIT, output.splitlines())
        self.assertIn(url, output.splitlines())
        self.assertIn("Read-only preview", output)
        self.assertIn("himalayas | ok | 1 lead", output.splitlines())
        self.assertIn("boards | empty | 0 leads", output)
        report = json.loads(self.invoke("--no-exa", "--json"))
        self.assertEqual(report["coverage"], coverage)
        self.assertEqual(report["attribution"], CREDIT)
        self.assertEqual(report["jobs"][0]["url"], url)
        self.assertEqual(report["trends"]["unverified"], 1)
        self.assertEqual(list(self.home.iterdir()), [self.cv])

    def test_custom_order_and_crawl_pass_only_requested_providers(self):
        for providers in (["searxng", "himalayas", "boards"], ["exa"], ["boards"], ["himalayas", "searxng"]):
            with self.subTest(providers=providers):
                self.discover.reset_mock()
                self.result({p: dict(status="empty", accepted=0) for p in providers})
                flags = [arg for p in providers for arg in ("--provider", p)]
                self.invoke(*flags, "--crawlee", "--limit", "4")
                self.discover.assert_called_once_with(CV, hits=None, limit=4, crawl=True, providers=providers,
                                                      board_ids=list(BOARDS) if "boards" in providers else [],
                                                      evidence=[])

    def test_incomplete_search_with_leads_succeeds_and_displays_errors(self):
        url = "https://museum.example/jobs/analyst"
        jobs = shortlist.rank(CV, [dict(company="Museum", title="Data Analyst", url=url)])
        for status in ("partial", "rate_limited"):
            with self.subTest(status=status):
                self.result({"searxng": dict(status=status, accepted=1)}, jobs=jobs, errors=["Search incomplete."])
                output = self.invoke("--provider", "searxng")
                self.assertIn(f"searxng | {status} | 1 lead", output.splitlines())
                self.assertIn(url, output)
                self.assertIn("Search incomplete.", output)
                self.assertNotIn(CREDIT, output)

    def test_empty_response_succeeds_but_unavailable_preview_fails(self):
        for status, code in (("empty", 0), ("failed", 1), ("rate_limited", 1), ("partial", 1)):
            with self.subTest(status=status):
                self.result({"himalayas": dict(status=status, accepted=0),
                             "boards": dict(status="failed", accepted=0)}, attribution=CREDIT)
                output = self.invoke("--no-exa", code=code)
                self.assertIn(CREDIT, output)
                self.assertIn("No matches." if code == 0 else "All selected sources unavailable.", output)

    def test_invalid_sources_and_conflicts_stop_before_input_or_discovery(self):
        with patch("jobhawk.resume.read_resume", side_effect=AssertionError), \
                patch.object(cli, "_read_input", side_effect=AssertionError):
            for flags in (["--no-exa", "--index", "saved.json"], ["--index", "saved.json", "--provider", "exa"],
                          ["--no-exa", "--provider", "searxng"], ["--provider", "unknown"], ["--no-ex"],
                          ["--provider", "exa", "--provider", "exa"], ["--provider", "boards", "--provider", "exa"]):
                with self.subTest(flags=flags):
                    self.invoke(*flags, code=2)
            with patch.object(routing, "DEFAULT_BOARDS", ("lever:Bad",)):
                self.invoke("--no-exa", code=2)
            for supplied in ({"index": Path("saved.json")}, {"hits": {}}):
                with self.subTest(supplied=supplied):
                    report = {}
                    code = cli.scout_command(report.update, resume_path=self.cv, providers=["exa"], **supplied)
                    self.assertEqual(code, 2)
                    self.assertIn("saved results", report["errors"][0])
        self.discover.assert_not_called()

    def test_watch_and_apply_do_not_accept_preview_flags(self):
        for mode in ("watch", "apply"):
            for flags in (["--no-exa"], ["--provider", "himalayas"]):
                with self.subTest(mode=mode, flags=flags), redirect_stderr(StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        cli._arguments([mode, str(self.cv), *flags])
                    self.assertEqual(error.exception.code, 2)

    def test_default_and_index_never_pass_preview_arguments(self):
        self.result({"web": dict(status="ok", accepted=0)}, source="exa")
        self.invoke()
        self.discover.assert_called_once_with(CV, hits=None, limit=10, crawl=False)
        self.discover.reset_mock()
        Path("saved.json").write_text('{"web": []}', encoding="utf-8")
        self.result({"web": dict(status="ok", accepted=0)}, source="supplied")
        self.invoke("--index", "saved.json", "--crawlee")
        self.discover.assert_called_once_with(CV, hits={"web": []}, limit=10, crawl=True)

    def test_help_identifies_search_destinations(self):
        output = " ".join(self.invoke("--help").split())
        for phrase in ("--no-exa", "--provider", "Exa", "Himalayas", *BOARDS, "http://127.0.0.1:8080/search"):
            self.assertIn(phrase, output)
        self.discover.assert_not_called()
