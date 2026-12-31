"""Exercise the only interactive entry point without visiting an employer."""

from contextlib import nullcontext, redirect_stdout
from importlib.util import find_spec
from io import BytesIO, StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from jobhawk import apply, boards, cli


URL = "https://jobs.lever.co/fictional/01234567-89ab-cdef-0123-456789abcdef"
ROW = dict(id=URL.split("/")[-1], hostedUrl=URL, text="Analyst",
           categories={"location": "Test City"}, descriptionPlain="Build SQL reports.")


def document():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("word/document.xml", """
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:p><w:t>Alex Example</w:t></w:p>
        <w:p><w:t>alex@example.test | +1 202 555 0100</w:t></w:p>
        <w:p><w:t>Data Analyst</w:t></w:p></w:document>""")
    return stream.getvalue()


class Terminal(StringIO):
    def isatty(self):
        return True


class AssistedApplyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "fictional.docx"
        self.enterContext(patch.object(Path, "home", return_value=self.path.parent))
        self.data = document()
        self.path.write_bytes(self.data)
        self.screen = self.enterContext(redirect_stdout(Terminal()))
        self.enterContext(patch("sys.stdin", Terminal("\n\n\n")))
        self.fetch = self.enterContext(patch.object(boards, "fetch", return_value=[ROW]))
        self.enterContext(patch.object(apply, "available", return_value=True))
        self.run_gate = self.enterContext(patch("jobhawk.approval.run", return_value=2))

    def test_immutable_document_and_verified_recheck(self):
        self.assertEqual(cli.main(["apply", str(self.path), URL + "/apply"]), 2)
        kwargs = self.run_gate.call_args.kwargs
        self.assertEqual(kwargs["url"], URL)
        self.assertEqual(kwargs["title"], "Analyst")
        self.assertEqual(kwargs["contacts"], dict(name="Alex Example", email="alex@example.test",
                                                 phone="+1 202 555 0100"))
        self.path.write_bytes(b"changed")
        self.assertEqual(kwargs["attachment"]["buffer"], self.data)
        self.assertEqual(kwargs["attachment"]["name"], self.path.name)
        self.assertTrue(kwargs["recheck"]())
        self.fetch.return_value = [dict(ROW, descriptionPlain="Different duties")]
        self.assertFalse(kwargs["recheck"]())
        self.fetch.return_value = []
        self.assertFalse(kwargs["recheck"]())

    def test_wrong_or_unavailable_target_never_reaches_gate(self):
        for rows in ([], [dict(ROW, hostedUrl=URL.replace("fictional", "other"))],
                     [dict(ROW, descriptionPlain="This job is closed.")]):
            with self.subTest(rows=rows):
                self.fetch.return_value = rows
                self.assertEqual(cli.main(["apply", str(self.path), URL]), 2)
                self.run_gate.assert_not_called()

    def test_respect_non_form_instructions(self):
        self.fetch.return_value = [dict(ROW, descriptionPlain="You must apply by email.")]
        self.assertEqual(cli.main(["apply", str(self.path), URL]), 2)
        self.run_gate.assert_not_called()

    def test_refuse_noncanonical_target_before_board_read(self):
        for url in ("https://example.test/jobs", URL.replace("jobs.", "jobs.eu."), URL + "/bad",
                    URL.replace("jobs.lever.co", "jobs.lever.co:8443"), URL + "?tracking=1",
                    "https://www.linkedin.com/jobs/view/123/"):
            with self.subTest(url=url):
                self.assertEqual(cli.main(["apply", str(self.path), url]), 2)
        self.fetch.assert_not_called()
        self.run_gate.assert_not_called()

    def test_no_pipes_callbacks_or_implicit_browser_install(self):
        for stream in ("sys.stdin", "sys.stdout"):
            with patch(stream, StringIO()):
                self.assertEqual(cli.main(["apply", str(self.path), URL]), 2)
        self.assertEqual(cli.main(["apply", str(self.path), URL], on_report=self.fail), 2)
        with patch.object(apply, "available", return_value=False):
            self.assertEqual(cli.main(["apply", str(self.path), URL]), 2)
        self.fetch.assert_not_called()
        self.run_gate.assert_not_called()

    def test_bad_file_and_cancelled_contact_never_open_form(self):
        self.assertEqual(cli.main(["apply", str(self.path.with_suffix(".txt")), URL]), 2)
        with patch("sys.stdin", Terminal("")):
            self.assertEqual(cli.main(["apply", str(self.path), URL]), 2)
        self.assertNotIn(str(self.path), self.screen.getvalue())
        self.run_gate.assert_not_called()

    def test_ambiguous_contacts_and_header_controls(self):
        with patch("sys.stdin", Terminal("A Person\nme@example.test\n\n")):
            result = apply.contacts("Data Analyst\none@example.test two@example.test\n+1 202 555 0100")
        self.assertEqual(result, dict(name="A Person", email="me@example.test", phone="+1 202 555 0100"))
        self.assertNotIn("one@example", self.screen.getvalue())
        self.assertNotIn("Data Analyst", self.screen.getvalue())
        with patch("sys.stdin", Terminal("Name\nother@example.test\n-\n")):
            result = apply.contacts("Title\u202eText\none@example.test\n+1 202 555 0100")
        self.assertEqual(result, dict(name="Name", email="other@example.test"))
        self.assertNotIn("\u202e", self.screen.getvalue())


@unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full suite installs Chromium
class ApplicationFlowTests(unittest.TestCase):
    """Exercise the real CLI, gate and browser together with no network access."""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        driver = cls.enterClassContext(sync_playwright())
        cls.browser = driver.chromium.launch(headless=True, args=["--host-resolver-rules=MAP * ~NOTFOUND"])
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        from test_lever import FORM, TITLE

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "fictional.docx"
        self.path.write_bytes(document())
        self.upload = b""
        self.enterContext(patch.object(Path, "home", return_value=self.path.parent))
        self.listing = dict(ROW, text=TITLE)
        self.fetch = self.enterContext(patch.object(boards, "fetch", return_value=[self.listing]))
        self.screen = self.enterContext(redirect_stdout(Terminal()))
        self.context = self.browser.new_context(offline=True, service_workers="block")
        self.addCleanup(self.context.close)
        self.requests = []
        self.before_approval = lambda: None
        self.response = "<h2>Application submitted!</h2>"

        def respond(route):
            method = route.request.method
            self.requests.append((method, route.request.url))
            if method == "POST":
                self.upload = route.request.post_data_buffer
            route.fulfill(content_type="text/html",
                          body=FORM if method == "GET" else self.response)

        self.context.route("**/*", respond)
        self.enterContext(patch("jobhawk.lever._browser", return_value=nullcontext(self.context)))

    def invoke(self, approve):
        class Applicant(Terminal):
            def readline(inner, *args):
                prompt = self.screen.getvalue().splitlines()[-1]
                if "SUBMIT fictional " in prompt:
                    self.before_approval()
                    return ("SUBMIT fictional " + prompt.split()[-1] if approve else "cancel") + "\n"
                return super().readline(*args)

        with patch("sys.stdin", Applicant("\n\n\nFILL fictional\nREVIEW\n")):
            return cli.main(["apply", str(self.path), URL])

    def test_changed_location_after_first_prompt_leaves_inputs_empty(self):
        self.fetch.side_effect = [[self.listing], [dict(self.listing, categories={"location": "Elsewhere"})]]
        self.assertEqual(self.invoke(False), 2, self.screen.getvalue())
        self.assertIn("FILL fictional", self.screen.getvalue())
        self.assertNotIn("REVIEW", self.screen.getvalue())
        page, = self.context.pages
        for name in ("name", "email", "phone", "resume"):
            self.assertEqual(page.input_value(f"[name={name}]"), "")
        self.assertEqual(self.requests, [("GET", URL + "/apply")])

    def test_cancel_after_review_sends_nothing(self):
        self.assertEqual(self.invoke(False), 2, self.screen.getvalue())
        self.assertIn("SUBMIT fictional ", self.screen.getvalue())
        self.assertEqual(self.requests, [("GET", URL + "/apply")])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_edit_while_reading_the_approval_prompt_blocks_click(self):
        self.before_approval = lambda: self.context.pages[0].fill("[name=note]", "Edited answer")
        self.assertEqual(self.invoke(True), 2, self.screen.getvalue())
        self.assertIn("unchanged", self.screen.getvalue())
        self.assertEqual(self.requests, [("GET", URL + "/apply")])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_unconfirmed_result_cannot_be_retried(self):
        self.response = "<h2>We could not verify the result</h2>"
        self.assertEqual(self.invoke(True), 1, self.screen.getvalue())
        self.assertIn("unconfirmed", self.screen.getvalue())
        self.screen.seek(0)
        self.screen.truncate()
        self.assertEqual(self.invoke(True), 2)
        self.assertIn("already recorded", self.screen.getvalue())
        self.assertEqual(self.requests, [("GET", URL + "/apply"), ("POST", URL + "/apply")])

    def test_approve_once_and_block_second_run(self):
        self.assertEqual(self.invoke(True), 0, self.screen.getvalue())
        self.assertIn("Submission confirmed", self.screen.getvalue())
        for content in (self.path.read_bytes(), b'filename="fictional.docx"', b"Alex Example",
                        b"alex@example.test", b"+1 202 555 0100"):
            self.assertIn(content, self.upload)
        self.assertNotIn(b"jobhawk_ticket", self.upload)
        self.assertNotIn(b'name="terms"', self.upload)
        self.screen.seek(0)
        self.screen.truncate()
        self.assertEqual(self.invoke(True), 2)
        self.assertIn("already recorded", self.screen.getvalue())
        self.assertEqual(self.requests, [("GET", URL + "/apply"), ("POST", URL + "/apply")])
