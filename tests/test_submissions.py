"""Exercise one-time authorization, duplicate handling and application history offline."""

from contextlib import nullcontext, redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from jobhawk import apply, boards, cli
from test_apply import ROW, URL, Terminal

OTHER = URL.replace("fictional", "second").replace("-89ab", "-89ac")
GH = "https://job-boards.greenhouse.io/fictional/jobs/123"
LINKEDIN = "https://www.linkedin.com/jobs/view/123/"
TITLE = "Data Analyst"
BODY = "Build SQL dashboards with Power BI and Excel and analyze sales trends."
BIO = "Built SQL dashboards with Power BI and Excel for store managers. Analyzed sales trends."
CONTACT = "Alex Example\nalex@example.test\n-\n"
ANSWERS = CONTACT + "Test City\nAUTO 1 abc123\n"


def document():
    data = BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr("word/document.xml", f"""
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:p><w:t>Alex Example</w:t></w:p><w:p><w:t>alex@example.test</w:t></w:p>
        <w:p><w:t>{TITLE}</w:t></w:p><w:p><w:t>{BIO}</w:t></w:p></w:document>""")
    return data.getvalue()


def listing(url):
    return dict(ROW, hostedUrl=url, id=url.split("/")[-1], text=TITLE,
                descriptionPlain=BODY, categories={"location": "Remote"})


class Commands(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.path = self.root / "sample.docx"
        self.path.write_bytes(document())
        self.fetch = self.enterContext(patch.object(boards, "fetch", side_effect=lambda board:
            [listing(URL if board.slug == "fictional" else OTHER)]))
        self.api = self.enterContext(patch.object(boards, "_fetch_json", side_effect=AssertionError))
        self.enterContext(patch.object(apply, "available", return_value=True))
        self.enterContext(patch("jobhawk.approval.secrets.token_hex", return_value="abc123"))
        self.form = Mock()
        self.form.snapshot.return_value = {"missing": [], "fields": [1]}
        self.form.submit.return_value = True
        self.launch = self.enterContext(patch.object(apply, "_open_form", return_value=nullcontext(self.form)))

    def run_cli(self, args, answers="", expected=2):
        out = Terminal()
        with patch("sys.stdin", Terminal(answers)), redirect_stdout(out), redirect_stderr(StringIO()):
            result = cli.main(list(args))
        self.assertEqual(result, expected, out.getvalue())
        return out.getvalue()

    def auto(self, *urls, answers=ANSWERS, expected=2, extra=()):
        return self.run_cli(["apply", str(self.path), *urls, "--auto-submit", *extra], answers, expected)

    def test_confirmation_is_explicit_exact_and_one_run_only(self):
        for reply in ("", "yes", "auto 1 abc123", "AUTO 2 abc123", "AUTO 1 old", "AUTO 1 abc123 "):
            self.auto(URL, answers=CONTACT + "City\n" + reply + "\n")
        self.run_cli(["apply", str(self.path), URL], ANSWERS)
        self.run_cli(["apply", str(self.path), URL, OTHER], ANSWERS)
        self.launch.assert_not_called()
        self.assertFalse((self.root / ".jobhawk").exists())
        self.auto(URL, expected=0)
        self.form.fill_auto.assert_called_once()
        self.form.fill.assert_not_called()
        self.form.submit.assert_called_once()
        self.run_cli(["apply", str(self.path), OTHER], ANSWERS)
        self.launch.assert_called_once()

    def test_batch_no_per_job_prompt_and_durable_history(self):
        text = self.auto(URL, OTHER, answers=ANSWERS.replace("AUTO 1", "AUTO 2"), expected=0,
                         extra=["--cooldown-days", "14"])
        self.assertIn(URL, text)
        self.assertIn(OTHER, text)
        self.assertNotIn("type SUBMIT", text)
        self.assertEqual(self.form.submit.call_count, 2)
        data = self.run_cli(["applications", "--json"], expected=0)
        rows = json.loads(data)
        self.assertEqual({(r["company"], r["mode"], r["status"]) for r in rows},
                         {("fictional", "auto", "confirmed"), ("second", "auto", "confirmed")})
        for value in ("Alex", "City", "sample.docx", "example.test", "https://"):
            self.assertNotIn(value, data)
        self.assertIn("already recorded", self.auto(URL))
        self.assertIn("cooldown", self.auto(URL[:-1] + "a"))
        self.assertEqual(self.form.submit.call_count, 2)

    def test_uncertain_send_stops_the_entire_run_and_blocks_review(self):
        self.form.submit.return_value = False
        output = self.auto(URL, OTHER, answers=ANSWERS.replace("AUTO 1", "AUTO 2"), expected=1)
        self.assertIn("unconfirmed", output)
        self.assertIn("already recorded", self.run_cli(["apply", str(self.path), URL], CONTACT))
        self.assertEqual(self.launch.call_count, 1)
        self.form.submit.assert_called_once()
        self.assertIn("unconfirmed", self.run_cli(["applications"], expected=0))

    def test_unavailable_or_unsuitable_jobs_are_held(self):
        self.fetch.side_effect = None
        for update in (dict(descriptionPlain="Job is closed."), dict(descriptionPlain=BODY+" Degree required."),
                       dict(descriptionPlain=BODY+" Cover letter required."), dict(text="Software Developer",
                       descriptionPlain="Other responsibilities."), dict(descriptionPlain=BODY+" Apply by email.")):
            with self.subTest(update=update):
                self.fetch.return_value = [listing(URL) | update]
                self.auto(URL)
        self.launch.assert_not_called()

    def test_auto_holds_implicit_declarations_in_public_description(self):
        self.fetch.side_effect = None
        for phrase in ("By applying, you agree to our terms.", "By submitting your application you certify eligibility.",
                       "I consent to the processing of my personal information.",
                       "Submitting this application constitutes acceptance of our terms.",
                       "Submission of your application implies consent.",
                       "Your application signifies agreement to the data policy.",
                       "Applicants must certify their eligibility.",
                       "Submitting this application authorizes us to contact your current employer.",
                       "Submission of your application constitutes authorization to contact your current employer.",
                       "Your application gives us permission to contact references.",
                       "Submitting a CV authorises a background check."):
            self.fetch.return_value = [listing(URL) | {"descriptionPlain": BODY + " " + phrase}]
            self.auto(URL)
        self.launch.assert_not_called()

    def test_automatic_run_keeps_one_job_per_company_and_rechecks_aliases(self):
        second = URL.replace("-89ab", "-88ac")
        self.fetch.side_effect = None
        self.fetch.return_value = [listing(URL), listing(second)]
        result = self.auto(URL, second, expected=0)
        preview = result.split("One automatic run.")[1].split("Processing")[0]
        self.assertIn(URL, preview)
        self.assertNotIn(second, preview)
        self.assertIn("same company", result)
        self.launch.assert_called_once_with(URL, TITLE)
        self.form.submit.assert_called_once()
        self.assertIn("cooldown", self.auto(OTHER, extra=["--company", "Fiction-al"]))
        self.launch.assert_called_once()

    def test_hold_changed_listing_missing_answers_and_expired_authorization(self):
        self.fetch.side_effect = [[listing(URL)], [listing(URL) | {"descriptionPlain": "Other"}]]
        self.auto(URL)
        self.form.fill_auto.assert_not_called()
        self.fetch.side_effect = None
        self.fetch.return_value = [listing(URL)]
        self.form.snapshot.return_value = {"missing": ["name"], "fields": []}
        self.auto(URL)
        self.form.snapshot.side_effect = [{"missing": [], "fields": [1]}, {"missing": [], "fields": [2]}]
        self.auto(URL)
        self.form.snapshot.side_effect = None
        self.form.snapshot.return_value = {"missing": [], "fields": [1]}
        with patch("jobhawk.approval.monotonic", side_effect=[0] + [901] * 12):
            self.assertIn("expired", self.auto(URL))
        self.form.submit.assert_not_called()
        self.assertFalse((self.root / ".jobhawk").exists())

    def test_no_pipes_callbacks_abbreviations_or_unsupported_targets(self):
        args = ["apply", str(self.path), URL, "--auto-submit"]
        with patch("sys.stdin", StringIO(ANSWERS)), redirect_stdout(Terminal()):
            self.assertEqual(cli.main(args), 2)
        self.assertEqual(cli.main(args, on_report=self.fail), 2)
        for bad in (["--auto"], ["--cooldown-days", "0"], ["--cooldown-days", "366"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                cli.main(args[:3] + bad)
        for invalid in (LINKEDIN, GH + "?private=1", "https://example.test/job", URL + "?track=1"):
            self.auto(invalid)
        self.auto(URL, OTHER, GH + "/apply")
        self.auto(*([URL] * 11))
        self.fetch.assert_not_called()
        self.api.assert_not_called()
        self.launch.assert_not_called()

    def test_manual_record_links_cooldown_across_providers(self):
        args = ["applications", "--record", LINKEDIN, "--company", "fictional"]
        self.run_cli(args, "cancel\n")
        self.assertFalse((self.root / ".jobhawk").exists())
        self.run_cli(args, "RECORD\n", 0)
        self.assertIn("already recorded", self.run_cli(["applications", "--check", LINKEDIN,
                                                       "--company", "fictional"]))
        self.assertIn("cooldown", self.run_cli(["applications", "--check", GH]))
        self.assertIn("cooldown", self.auto(URL))
        self.run_cli(["applications", "--check", OTHER], expected=0)
        self.fetch.assert_not_called()
        self.launch.assert_not_called()

    def test_scout_only_passes_verified_lever_matches_to_new_public_checks(self):
        def hit(url, verified=True):
            return {"provider": "lever", "url": url, "decision": {"fit": "strong", "constraints": "clear",
                    "route": "form", "status": "open" if verified else "unverified"}}
        report = {"errors": [], "jobs": [hit(OTHER, False), hit(URL), hit(URL)]}
        with patch("jobhawk.hunt.report", return_value=report) as scout:
            self.auto(extra=["--scout"], expected=0)
        self.assertTrue(scout.call_args.kwargs["crawl"])
        self.launch.assert_called_once_with(URL, TITLE)
        self.form.submit.assert_called_once()

    def test_employer_modes_send_one_authorized_payload_per_provider(self):
        import test_provider as fixture

        self.api.side_effect = None
        self.fetch.side_effect = None
        for url, metadata, response, status in [
                (fixture.GH, fixture.greenhouse(), fixture.GH_OK, 200),
                (fixture.ASH, fixture.ashby(), fixture.ASH_OK, 200),
                (fixture.WORK, fixture.workable(), fixture.WORK_OK, 201)]:
            with self.subTest(job=url), tempfile.TemporaryDirectory() as folder, \
                    patch.object(Path, "home", return_value=Path(folder)), \
                    patch("jobhawk.apply._key", return_value=fixture.KEY), \
                    patch("http.client.HTTPSConnection") as transport:
                names = ""
                if url == fixture.GH:
                    names = "Alex\nExample\n"
                    metadata.update(title=TITLE, content=BODY, location={"name": "Remote"})
                    self.api.return_value = metadata
                elif url == fixture.ASH:
                    metadata["results"]["title"] = TITLE
                    self.fetch.return_value = {"jobs": [dict(id=fixture.POSTING, jobUrl=url, title=TITLE,
                                                    location="Remote", descriptionPlain=BODY)]}
                else:
                    self.api.return_value = {"jobs": [dict(shortcode="ABC2", url=url, title=TITLE,
                                                     telecommuting=True, description=BODY)]}
                connection = transport.return_value
                connection.getresponse.side_effect = [
                    fixture.Response(metadata), fixture.Response(metadata), fixture.Response(metadata),
                    fixture.Response(response, status)]
                answers = CONTACT + names + fixture.BOARD + "\nAUTO 1 abc123\n"
                text = self.auto(url, answers=answers, extra=["--employer-api"], expected=0)
                self.assertNotIn(fixture.KEY, text)
                self.assertIn("confirmed", text.lower())
                calls = connection.request.call_args_list
                self.assertEqual(len(calls), 4)
                self.assertEqual(calls[-1].args[0], "POST")
                self.assertIn(b"alex@example.test", calls[-1].kwargs["body"])
                for read in calls[:-1]:
                    self.assertNotIn(b"alex@example.test", read.kwargs["body"] or b"")
                self.assertIn("already recorded", self.auto(url, answers=answers, extra=["--employer-api"]))
                self.assertEqual(connection.request.call_count, 4)

    def test_changed_api_form_before_dispatch_does_not_claim_job_or_employer(self):
        import test_provider as fixture

        metadata = fixture.greenhouse()
        metadata.update(title=TITLE, content=BODY, location={"name": "Remote"})
        self.api.side_effect = None
        self.api.return_value = metadata
        with patch("jobhawk.apply._key", return_value=fixture.KEY), \
                patch("http.client.HTTPSConnection") as transport:
            connection = transport.return_value
            connection.getresponse.side_effect = [
                fixture.Response(metadata), fixture.Response(metadata),
                fixture.Response(dict(metadata, questions=[]))]
            answers = CONTACT + "Alex\nExample\n" + fixture.BOARD + "\nAUTO 1 abc123\n"
            self.auto(fixture.GH, answers=answers, extra=["--employer-api"])
            self.assertEqual([call.args[0] for call in connection.request.call_args_list], ["GET"] * 3)
            self.run_cli(["applications", "--check", fixture.GH], expected=0)
            self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_expiry_during_final_metadata_read_prevents_transmission(self):
        import test_provider as fixture

        metadata = fixture.greenhouse()
        metadata.update(title=TITLE, content=BODY, location={"name": "Remote"})
        self.api.side_effect = None
        self.api.return_value = metadata
        with patch("jobhawk.apply._key", return_value=fixture.KEY), \
                patch("jobhawk.approval.monotonic", return_value=10) as clock, \
                patch("http.client.HTTPSConnection") as transport:
            connection = transport.return_value

            def metadata_read():
                if connection.request.call_count == 3:
                    clock.return_value = 911
                return fixture.Response(metadata)

            connection.getresponse.side_effect = metadata_read
            answers = CONTACT + "Alex\nExample\n" + fixture.BOARD + "\nAUTO 1 abc123\n"
            self.auto(fixture.GH, answers=answers, extra=["--employer-api"])
            self.assertEqual([call.args[0] for call in connection.request.call_args_list], ["GET"] * 3)
            self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_grant_expires_during_final_connection_without_reserving_or_sending(self):
        import test_provider as fixture

        metadata = fixture.greenhouse()
        metadata.update(title=TITLE, content=BODY, location={"name": "Remote"})
        self.api.side_effect = None
        self.api.return_value = metadata
        with patch("jobhawk.apply._key", return_value=fixture.KEY), \
                patch("jobhawk.approval.monotonic", return_value=10) as clock, \
                patch("http.client.HTTPSConnection") as transport:
            connection = transport.return_value
            connection.getresponse.side_effect = lambda: fixture.Response(metadata)

            def slow_connect():
                if connection.request.call_count == 3:
                    clock.return_value = 911

            connection.connect.side_effect = slow_connect
            answers = CONTACT + "Alex\nExample\n" + fixture.BOARD + "\nAUTO 1 abc123\n"
            self.auto(fixture.GH, answers=answers, extra=["--employer-api"])
            self.assertEqual(clock.return_value, 911)
            self.assertEqual([call.args[0] for call in connection.request.call_args_list], ["GET"] * 3)
            self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_reviewed_api_does_not_submit_if_last_confirmation_is_missing(self):
        self.api.side_effect = None
        self.api.return_value = {"id": 123, "absolute_url": GH, "title": TITLE,
                                 "location": {"name": "Remote"}, "content": BODY}
        self.form.submit.side_effect = lambda state, *, before_send: before_send()
        args = ["apply", str(self.path), GH, "--employer-api"]
        answers = CONTACT + "Alex\nExample\nfictional\nFILL fictional\n"
        with patch("jobhawk.apply._key", return_value="fictional-test-key"), \
                patch("jobhawk.provider.open_form", return_value=nullcontext(self.form)):
            self.run_cli(args, answers + "cancel\n")
            self.form.submit.assert_not_called()
            self.run_cli(args, answers + "SUBMIT fictional abc123\n", 0)
            self.form.submit.assert_called_once()
            self.assertIn("review", self.run_cli(["applications"], expected=0))

    def test_authorized_api_still_requires_a_separate_opt_in(self):
        self.api.side_effect = None
        self.api.return_value = {"id": 123, "absolute_url": GH, "title": TITLE,
                                 "location": {"name": "Remote"}, "content": BODY}
        self.form.submit.side_effect = lambda state, *, before_send: before_send()
        answers = CONTACT + "Alex\nExample\nfictional\n"
        with patch("jobhawk.apply._key", return_value="fictional-test-key"), \
                patch("jobhawk.provider.open_form", return_value=nullcontext(self.form)) as start:
            self.run_cli(["apply", str(self.path), GH, "--employer-api"], answers + "cancel\n")
            self.form.submit.assert_not_called()
            output = self.auto(GH, answers=answers + "AUTO 1 abc123\n", extra=["--employer-api"], expected=0)
            self.assertEqual(start.call_args.kwargs, {"board": "fictional", "key": "fictional-test-key",
                                                          "public_description": BODY})
            self.assertNotIn("fictional-test-key", output)
            self.form.submit.assert_called_once()


@unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full CI installs Chromium
class BrowserRun(unittest.TestCase):
    def test_explicit_auto_run_posts_once_through_the_real_gate(self):
        from playwright.sync_api import sync_playwright
        from test_lever import FORM

        with tempfile.TemporaryDirectory() as temp, sync_playwright() as driver:
            root = Path(temp)
            path = root / "sample.docx"
            path.write_bytes(document())
            browser = driver.chromium.launch(headless=True, args=["--host-resolver-rules=MAP * ~NOTFOUND"])
            ctx = browser.new_context(offline=True, service_workers="block")
            form = FORM.replace("Fictional Designer", TITLE).replace('value="Example City"', "")
            form = form[:form.index("  <label>Answer")] + form[form.index('  <button type="submit"'):]
            requests = []

            def respond(route):
                requests.append((route.request.method, route.request.url, route.request.post_data_buffer))
                route.fulfill(content_type="text/html",
                              body=form if route.request.method == "GET" else "<h2>Application submitted!</h2>")

            ctx.route("**/*", respond)
            screen = Terminal()
            with patch.object(boards, "fetch", return_value=[listing(URL)]), \
                    patch("jobhawk.lever._browser", return_value=nullcontext(ctx)), \
                    patch.object(Path, "home", return_value=root), patch("sys.stdin", Terminal(ANSWERS * 2)), \
                    patch("jobhawk.approval.secrets.token_hex", return_value="abc123"), redirect_stdout(screen):
                args = ["apply", str(path), URL, "--auto-submit"]
                self.assertEqual(cli.main(args), 0, screen.getvalue())
                self.assertEqual(cli.main(args), 2)
            self.assertEqual([(m, url) for m, url, _ in requests], [("GET", URL + "/apply"), ("POST", URL + "/apply")])
            upload = requests[-1][2]
            for value in (path.read_bytes(), b"alex@example.test", b"Test City", b"Alex Example"):
                self.assertIn(value, upload)
            self.assertNotIn(b"jobhawk_ticket", upload)
            browser.close()
