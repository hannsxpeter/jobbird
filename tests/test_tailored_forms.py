"""Fictional per-posting packets through the recurring form gates, entirely offline."""

from contextlib import contextmanager, nullcontext, redirect_stdout
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
import tempfile
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jobhawk import apply, approval, boards, engine, hosted, ledger, lever, review
import test_ats
import test_engine
import test_guestflow as flow
import test_hosted as pages


TEXT = test_ats.HEADER + "\nExperience\n" + flow.BIO + "\nSkills\nSQL, Excel, Power BI\nEducation\nExample College"
BODY = "Dear hiring team,\n" + flow.BIO + "\nAlex Example"
REQUIRED = flow.BODY + " Cover letter required."
MOTIVATION = flow.BODY + " Please attach a motivation letter."
CONTROL = '<label>Cover Letter<input type="file" name="cover_letter" accept=".docx"></label>'


def doc(name, text):
    return dict(name=name, mimeType=apply._TYPES[".docx"], buffer=test_ats.word(text=text))


def packet(**changes):
    return SimpleNamespace(**(dict(description=flow.BODY, text=TEXT, attachment=doc("cv.docx", TEXT),
                                   letter=doc("letter.docx", BODY), body=BODY, variant="tailored",
                                   ats={"status": "ready"}, suitability={"ready": True}) | changes))


class FormCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.public = self.enterContext(patch.object(review, "_public_job"))
        self.questions = []
        self.posting = flow.BODY
        self.public.side_effect = lambda info: (boards.Posting(flow.TITLE, "Remote", info["url"], self.posting),
                                                {"questions": self.questions})
        self.letter = Mock(return_value=None)
        self.events = []
        self.ask = self.enterContext(patch.object(approval, "_ask", side_effect=AssertionError))

    @contextmanager
    def dispatch(self, check):
        self.events.append("lock")
        try:
            yield check()
        finally:
            self.events.append("unlock")

    def submit(self, item, expected="held", provider="greenhouse", **changes):
        options = dict(url=flow.GUESTS.get(provider, flow.URL), text=TEXT, attachment=item.attachment,
                       contacts=flow.VALUES if provider != "lever" else test_engine.DETAILS,
                       allowed=lambda: True, role=flow.TITLE, location="Remote", platforms=[provider],
                       dispatch=self.dispatch, package=item, on_letter=self.letter)
        with redirect_stdout(StringIO()) as out:
            status, reason = engine.submit(**(options | changes))
        self.assertEqual(status, expected)
        self.assertFalse(out.getvalue())
        self.assertFalse(any(value in reason for value in (TEXT, BODY, flow.BODY, "private", str(self.home),
                                                          "letter.docx", "cv.docx", flow.VALUES["email"])))
        self.ask.assert_not_called()


class PacketTests(FormCase):
    def test_tailored_lever_requires_dispatch_and_cannot_offer_required_letters(self):
        with patch.object(lever, "open_form") as browser:
            self.submit(packet(), provider="lever", dispatch=None)
            self.posting = MOTIVATION
            self.submit(packet(description=MOTIVATION, letter_required=True), provider="lever")
            browser.assert_not_called()
        self.public.assert_not_called()
        self.letter.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_strict_letter_requirement_needs_a_generated_file_and_observer(self):
        self.posting = MOTIVATION
        with patch.object(hosted, "_browser") as browser:
            for flag in (1, 0, "yes", None):
                with self.subTest(flag=flag):
                    self.submit(packet(description=MOTIVATION, letter_required=flag))
            item = packet(description=MOTIVATION, letter_required=True)
            self.submit(item, on_letter=None)
            self.submit(packet(description=MOTIVATION, letter_required=True, letter=None, body=None))
            self.submit(packet(description=MOTIVATION, letter_required=True,
                               letter=dict(item.letter, buffer=b"invalid")))
            browser.assert_not_called()
        self.public.assert_not_called()
        self.letter.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_required_letter_needs_explicit_acceptance_before_dispatch(self):
        self.posting = MOTIVATION
        form = Mock()
        form.fill_auto.return_value = None
        form.snapshot.return_value = dict(fields=["resume"], missing=[])
        form.submit.return_value = True
        item = packet(description=MOTIVATION, letter_required=True)
        with patch.object(hosted, "open_form", return_value=nullcontext(form)):
            self.submit(item, "uncertain")
            self.submit(item)
        form.fill_auto.assert_called_once()
        form.submit.assert_not_called()
        self.letter.assert_not_called()
        row, = ledger.recent(apply._folder())
        self.assertEqual(row["status"], "unconfirmed")

    def test_unbound_or_unready_packets_hold_before_open(self):
        item = packet()
        with patch.object(hosted, "_browser") as launch:
            for change in (dict(text=TEXT + " "), dict(attachment=dict(item.attachment, name="other.docx")),
                           dict(role="Other"), dict(location="Elsewhere"), dict(platforms=["ashby"]),
                           dict(allowed=lambda: 1), dict(dispatch=None)):
                with self.subTest(keys=list(change)):
                    self.submit(item, **change)
            for change in (dict(description=flow.BODY + " "), dict(variant="unknown"),
                           dict(ats={"status": "review"}), dict(suitability={"ready": 1}),
                           dict(attachment=doc("cv.docx", TEXT + " changed")),
                           dict(letter=dict(item.letter, name="CV.DOCX")),
                           dict(letter=dict(item.letter, buffer=item.attachment["buffer"]), body=TEXT),
                           dict(letter=dict(item.letter, name="../private.docx")),
                           dict(letter=dict(item.letter, buffer=b"private")),
                           dict(letter=dict(item.letter, mimeType="application/pdf", name="letter.pdf")),
                           dict(body="Different letter")):
                with self.subTest(keys=list(change)):
                    self.submit(packet(**change))
            for detail in (" Kubernetes.", " Degree required.", " Include a cover letter about sales.",
                           " Cover letter required. Local permit required.",
                           " Cover letter and local permit required.",
                           " No cover letter please.", " Cover letter optional. Cover letter required."):
                self.posting = flow.BODY + detail
                self.submit(packet(description=self.posting))
            launch.assert_not_called()
        self.letter.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_no_letter_permission_or_conflicting_metadata_holds_before_open(self):
        with patch.object(hosted, "_browser") as launch, patch.object(lever, "open_form") as browser:
            self.posting = REQUIRED
            self.submit(packet(description=REQUIRED), provider="lever")
            self.submit(packet(description=REQUIRED, letter=None, body=None))
            self.questions = [flow.CV, dict(flow.LETTER, required=False)]
            self.submit(packet(description=REQUIRED))
            self.posting = flow.BODY
            self.questions = [flow.CV, flow.LETTER]
            self.submit(packet(letter=None, body=None))
            self.submit(packet(), package=None, on_letter=None)
            self.questions = [flow.CV, dict(flow.LETTER, label="Additional document")]
            self.submit(packet())
            self.questions = [flow.CV, dict(flow.LETTER, fields=[dict(name="cover_letter_text", type="textarea")])]
            self.submit(packet())
            launch.assert_not_called()
            browser.assert_not_called()
        self.letter.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])


@unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow full CI installs Chromium
class TailoredBrowserTests(FormCase):
    def setUp(self):
        self.browser = test_engine.BrowserTests()
        self.addCleanup(self.browser.doCleanups)
        self.browser.setUp()
        super().setUp()
        self.enterContext(patch.object(hosted, "_TIMEOUT", 2500))

    def render(self, provider="greenhouse", *, control=CONTROL, fields=None, script=""):
        sample = getattr(pages, provider.upper())
        self.browser.html = pages.rendered(sample, fields=fields, extra=control, script=script).replace(
            pages.TITLE, flow.TITLE)
        self.browser.requests.clear()
        return pages.TARGETS[sample].replace(sample, flow.GUESTS[provider])

    def test_lever_final_post_checks_before_lock_and_releases_under_lock(self):
        from playwright.sync_api import Route

        self.browser.html = test_engine.HTML
        self.enterContext(patch.object(lever, "_TIMEOUT", 2500))
        original, fallback, fulfill = lever._Gate.__call__, Route.fallback, Route.fulfill
        lock = Lock()

        def intercept(gate, route):
            if route.request.method == "POST":
                self.events.append("intercept")
            return original(gate, route)

        def active():
            if self.events:
                self.events.append(("authorization", lock.locked()))
            return True

        @contextmanager
        def dispatch(check):
            if not lock.acquire(blocking=False):
                raise AssertionError("Reentered the dispatch guard")
            try:
                self.events.append(("guard", check()))
                yield granted
            finally:
                lock.release()
                self.events.append("released")

        def handoff(route, **kwargs):
            if route.request.method == "POST":
                self.events.append(("fallback", lock.locked()))
            return fallback(route, **kwargs)

        def receive(route, **kwargs):
            if route.request.method == "POST":
                self.events.append(("received", lock.locked()))
            return fulfill(route, **kwargs)

        self.enterContext(patch.object(lever._Gate, "__call__", intercept))
        self.enterContext(patch.object(Route, "fallback", handoff))
        self.enterContext(patch.object(Route, "fulfill", receive))
        for granted in (False, True):
            with self.subTest(granted=granted), patch.object(apply, "_folder", return_value=self.home / str(granted)):
                self.events.clear()
                self.browser.requests.clear()
                item = packet()
                self.submit(item, "submitted" if granted else "uncertain", "lever", allowed=active, dispatch=dispatch)
                self.assertFalse(lock.locked())
                expected = ["intercept", ("authorization", False), ("guard", True)]
                if granted:
                    expected.extend([("fallback", True), ("received", True)])
                self.assertEqual(self.events, expected + ["released"])
                self.submit(item, provider="lever")
                methods = ["GET", "POST"] if granted else ["GET"]
                self.assertEqual([r[:2] for r in self.browser.requests], [(m, test_engine.TARGET) for m in methods])
                row, = ledger.recent(apply._folder())
                self.assertEqual((row["mode"], row["status"]), ("auto", "confirmed" if granted else "unconfirmed"))
                self.letter.assert_not_called()

    def test_motivation_letter_cannot_be_omitted_or_contradicted(self):
        for case, control, detail in (
                ("missing", "", ""), ("unsupported", CONTROL.replace(".docx", ".pdf"), ""),
                ("conflict", CONTROL, " Cover letter optional."), ("omit", CONTROL, " No cover letter please.")):
            with self.subTest(case=case), patch.object(apply, "_folder", return_value=self.home / case):
                self.events.clear()
                self.letter.reset_mock()
                self.posting = MOTIVATION + detail
                self.render(control=control)
                self.submit(packet(description=self.posting, letter_required=True))
                self.assertFalse(any(req[0] != "GET" for req in self.browser.requests))
                self.assertEqual(self.events, [])
                self.letter.assert_not_called()
                self.assertEqual(ledger.recent(apply._folder()), [])

    def test_required_motivation_letter_uses_the_optional_file_control(self):
        self.posting = MOTIVATION
        self.questions = [flow.CV, dict(flow.LETTER, required=False)]
        self.render(control=CONTROL.replace('type="file"', 'type="file" aria-required="false"'))
        item = packet(description=self.posting, letter_required=True)
        self.submit(item, "submitted")
        self.letter.assert_called_once_with()
        get, post = self.browser.requests
        self.assertEqual((get[:2], post[:2]), (("GET", flow.GH), ("POST", flow.GH)))
        header = (b'Content-Disposition: form-data; name="cover_letter"; filename="letter.docx"\r\n'
                  b'Content-Type: ' + item.letter["mimeType"].encode() + b"\r\n\r\n")
        self.assertTrue(header + item.letter["buffer"] + b"\r\n--" in post[2])
        row, = ledger.recent(apply._folder())
        self.assertEqual(row["status"], "confirmed")

    def test_exact_two_file_upload_receipt_and_single_locked_release(self):
        from playwright.sync_api import Route

        fulfill = Route.fulfill

        def intercept(route, **kwargs):
            if route.request.method == "POST":
                self.events.append("post")
            return fulfill(route, **kwargs)

        self.enterContext(patch.object(Route, "fulfill", intercept))
        self.letter.side_effect = lambda: self.events.append("accepted")
        self.questions = [flow.CV, flow.LETTER]
        for provider, alias, cv in (("greenhouse", "cover_letter", "resume"),
                                    ("ashby", "_systemfield_cover_letter", "_systemfield_resume"),
                                    ("workable", "coverletter", "resume"),
                                    ("workday", "coverLetter", "resume")):
            with self.subTest(provider=provider), patch.object(apply, "_folder", return_value=self.home / provider):
                self.events.clear()
                self.letter.reset_mock()
                self.posting = REQUIRED if provider == "workday" else flow.BODY
                item = packet(description=self.posting)
                target = self.render(provider, control=CONTROL.replace("cover_letter", alias),
                                     script=pages.FETCH if provider == "ashby" else "")
                self.submit(item, "submitted", provider)
                self.submit(item, provider=provider)
                self.assertEqual(self.events, ["accepted", "lock", "post", "unlock"])
                self.letter.assert_called_once_with()
                get, post = self.browser.requests
                self.assertEqual(get, ("GET", target, None))
                self.assertEqual(post[:2], ("POST", target))
                boundary, data = post[2].split(b"\r\n", 1)
                parts = data.removesuffix(b"\r\n" + boundary + b"--\r\n").split(b"\r\n" + boundary + b"\r\n")
                expected = [(f'Content-Disposition: form-data; name="{key}"; filename="{file["name"]}"\r\n'
                             f'Content-Type: {file["mimeType"]}\r\n\r\n').encode() + file["buffer"]
                            for key, file in ((cv, item.attachment), (alias, item.letter))]
                self.assertTrue([part for part in parts if b"; filename=" in part] == expected)
                self.assertFalse(b"jobhawk_ticket" in post[2])
                row, = ledger.recent(apply._folder())
                self.assertEqual((row["provider"], row["mode"], row["status"]), (provider, "auto", "confirmed"))

    def test_cv_only_without_letter_control_and_lever(self):
        for provider in ("greenhouse", "lever"):
            with self.subTest(provider=provider), patch.object(apply, "_folder", return_value=self.home / provider):
                if provider == "greenhouse":
                    self.render(control="")
                else:
                    self.browser.html = test_engine.HTML
                    self.browser.requests.clear()
                item = packet(variant="original")
                self.submit(item, "submitted", provider)
                get, post = self.browser.requests
                self.assertEqual((get[0], post[0]), ("GET", "POST"))
                self.assertTrue(item.attachment["buffer"] in post[2] and item.letter["buffer"] not in post[2])
                self.letter.assert_not_called()

    def test_cv_only_needs_no_letter_callback_when_no_upload_was_offered(self):
        self.render(control="")
        self.submit(packet(), "submitted", on_letter=None)
        self.letter.assert_not_called()
        self.assertEqual([r[:2] for r in self.browser.requests], [("GET", flow.GH), ("POST", flow.GH)])

    def test_no_manual_or_single_run_grant_can_fill_a_letter(self):
        item = packet()
        self.render(fields=pages.FULL + pages.FIELDS)
        grant = approval._Run([(flow.GH, flow.TITLE)], flow.VALUES, item.attachment, 7, None, guest=True)
        with self.assertRaises(ValueError):
            with hosted.open_form(flow.GH, flow.TITLE, headless=True, letter_scope=grant):
                self.fail("Unexpected grant")
        self.assertEqual(self.browser.requests, [])
        for method in ("fill", "fill_auto"):
            with self.subTest(method=method), hosted.open_form(flow.GH, flow.TITLE, headless=True) as form:
                with self.assertRaises(ValueError):
                    getattr(form, method)(flow.VALUES, item.attachment)
                empty = "Array.from(document.querySelectorAll('input')).every(e => !e.value)"
                self.assertTrue(form._gate.page.evaluate(empty))
        self.assertEqual(self.browser.requests, [("GET", flow.GH, None)] * 2)

    def test_no_observer_or_conflicting_required_flag_blocks_before_reservation(self):
        self.render()
        self.submit(packet(), on_letter=None)
        self.questions = [flow.CV, dict(flow.LETTER, required=False)]
        self.render(control=CONTROL.replace('type="file"', 'type="file" required'))
        self.submit(packet())
        self.assertEqual(self.browser.requests, [("GET", flow.GH, None)])
        self.assertEqual(ledger.recent(apply._folder()), [])
        self.letter.assert_not_called()

    def test_missing_required_control_and_unenrolled_letter_never_fill(self):
        for source in ("posting", "metadata", "legacy"):
            with self.subTest(source=source), patch.object(apply, "_folder", return_value=self.home / source):
                self.posting = REQUIRED if source == "posting" else flow.BODY
                self.questions = [flow.CV, flow.LETTER] if source == "metadata" else []
                self.render(control=CONTROL if source == "legacy" else "")
                changes = dict(package=None, on_letter=None) if source == "legacy" else {}
                self.submit(packet(description=self.posting), **changes)
                self.assertEqual(self.browser.requests, [("GET", flow.GH, None)])
                self.letter.assert_not_called()
                self.assertEqual(ledger.recent(apply._folder()), [])

    def test_ambiguous_swapped_or_incompatible_controls_never_receive_values(self):
        fields = pages.SPLIT + pages.FIELDS
        for index, (base, extra) in enumerate((
                (fields.replace("Resume/CV", "Cover Letter"), CONTROL.replace("Cover Letter", "Resume/CV")),
                (fields, CONTROL.replace("Cover Letter", "Portfolio")),
                (fields, CONTROL.replace("cover_letter", "attachment")),
                (fields, CONTROL.replace("cover_letter", "coverLetter")),
                (fields, CONTROL.replace('type="file"', 'type="text"')),
                (fields, CONTROL.replace(".docx", ".pdf")),
                (fields.replace(".docx,", ""), CONTROL),
                (fields.split("<label>Resume")[0], CONTROL),
                (fields, CONTROL + CONTROL))):
            with self.subTest(case=index), patch.object(apply, "_folder", return_value=self.home / str(index)):
                self.render(fields=base, control=extra)
                self.submit(packet())
                self.assertEqual(self.browser.requests, [("GET", flow.GH, None)])
                self.letter.assert_not_called()
                self.assertEqual(ledger.recent(apply._folder()), [])

    def test_changed_posting_or_questions_after_acceptance_prevent_dispatch_and_retry(self):
        for source in ("posting", "metadata", "callback"):
            with self.subTest(source=source), patch.object(apply, "_folder", return_value=self.home / source):
                self.render()
                self.posting = flow.BODY
                self.questions = [flow.CV, flow.LETTER]

                def change():
                    if source == "posting":
                        self.posting += " Changed."
                    elif source == "metadata":
                        self.questions[-1] = dict(flow.LETTER, required=False)
                    else:
                        raise ValueError("private")

                self.letter.reset_mock()
                self.letter.side_effect = change
                self.submit(packet(), "uncertain")
                self.submit(packet())
                self.letter.assert_called_once_with()
                self.assertEqual(self.events, [])
                self.assertEqual(self.browser.requests, [("GET", flow.GH, None)])
                row, = ledger.recent(apply._folder())
                self.assertEqual(row["status"], "unconfirmed")

    def test_wire_swap_and_unverified_receipt_never_confirm_or_retry(self):
        swap = """document.addEventListener('formdata', e => {
          const cv = e.formData.get('resume'), letter = e.formData.get('cover_letter')
          e.formData.set('resume', letter)
          e.formData.set('cover_letter', cv)
        })"""
        for source in ("swap", "receipt"):
            with self.subTest(source=source), patch.object(apply, "_folder", return_value=self.home / source):
                self.render(script=swap if source == "swap" else "")
                self.browser.receipt = pages.RECEIPT if source == "swap" else "<h2>Thanks</h2>"
                self.letter.reset_mock()
                self.submit(packet(), "uncertain")
                self.submit(packet())
                self.letter.assert_called_once_with()
                methods = ["GET"] if source == "swap" else ["GET", "POST"]
                self.assertEqual([r[:2] for r in self.browser.requests], [(m, flow.GH) for m in methods])
                row, = ledger.recent(apply._folder())
                self.assertEqual(row["status"], "unconfirmed")
