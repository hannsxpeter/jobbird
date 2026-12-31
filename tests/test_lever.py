"""Fictional applications only. Even unhandled browser requests are offline."""

from contextlib import contextmanager, nullcontext
import importlib.util
import sys
import unittest
from unittest.mock import Mock, patch

from jobhawk import lever


URL = "https://jobs.lever.co/example/aa000000-11bb-22cc-33dd-000000000000"
TARGET = URL + "/apply"
TITLE = "Fictional Designer"
CONTACT = {"name": "Example Person", "email": "example@example.invalid"}
FILE = {"name": "example.pdf", "mimeType": "application/pdf", "buffer": b"fictional"}
FORM = """
<h2>Fictional Designer</h2>
<form id="application-form" method="post" enctype="multipart/form-data">
  <input name="name" type="text" data-qa="name-input">
  <input name="email" type="email" data-qa="email-input">
  <input name="phone" type="text" data-qa="phone-input">
  <input name="location" type="text" data-qa="location-input" value="Example City">
  <input name="resume" type="file" id="resume-upload-input" data-qa="input-resume" hidden>
  <input name="resumeStorageId" type="hidden">
  <input name="h-captcha-response" type="hidden">
  <label>Answer <textarea name="note">fiction</textarea></label>
  <select name="choice"><option>A</option><option>B</option></select>
  <label><input name="terms" type="checkbox">Optional terms</label>
  <button type="submit" id="hcaptchaSubmitBtn" hidden></button>
  <button type="button" id="btn-submit" data-qa="btn-submit"
    onclick="window.clicks++; this.form.requestSubmit()">Submit application</button>
</form>
<script>window.clicks = 0</script>
"""


class GuardTests(unittest.TestCase):
    def test_reviewed_post_requires_current_authorization_at_dispatch(self):
        for check in (None, Mock(return_value=False), Mock(return_value=1), Mock(side_effect=ValueError)):
            with self.subTest(check=check):
                page, route = Mock(), Mock()
                gate = lever._Gate(page, TARGET)
                gate.ticket, gate.still_authorized = "once", check
                route.request.frame, route.request.method, route.request.url = page.main_frame, "POST", TARGET
                route.request.is_navigation_request.return_value = True
                with patch.object(gate, "_upload", return_value=b"checked"):
                    gate(route)
                route.abort.assert_called_once()
                route.fallback.assert_not_called()
                self.assertIsNone(gate.sent)
                if check is not None:
                    check.assert_called_once_with()

    def test_canonical_role_only_before_launch(self):
        with patch.object(lever, "_browser") as launch:
            for url in (TARGET, URL + "/", URL + "#a", URL + "?a", URL.upper(),
                        URL.replace("jobs.", "login."), URL.replace("example", "..")):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    with lever.open_form(url, TITLE):
                        self.fail("Unexpected browser")
            launch.assert_not_called()

    def test_delayed_request_cannot_use_the_click_permission(self):
        page = Mock()
        body = (b'--abc\r\n\r\nfictional\r\n--abc\r\nContent-Disposition: form-data; '
                b'name="jobhawk_ticket"\r\n\r\nonce\r\n--abc--\r\n')
        for method, url, navigation, frame, data in [
            ("POST", TARGET, True, page.main_frame, body.replace(b"once", b"old")),
            ("POST", TARGET, True, page.main_frame, body.replace(b"fictional", b"")),
            ("POST", TARGET, False, page.main_frame, body),
            ("POST", TARGET, True, Mock(), body),
            ("POST", TARGET + "?other", True, page.main_frame, body),
            ("PUT", TARGET, True, page.main_frame, body),
        ]:
            gate = lever._Gate(page, TARGET)
            gate.ticket, gate.attachment = "once", FILE["buffer"]
            route = Mock()
            request = route.request
            request.post_data_buffer = data
            request.method, request.url, request.frame = method, url, frame
            request.is_navigation_request.return_value = navigation
            request.headers = {"content-type": "multipart/form-data; boundary=abc"}
            gate(route)
            route.abort.assert_called_once()
            route.fallback.assert_not_called()

    def test_errors_hide_browser_details(self):
        with patch.object(lever, "_browser", side_effect=RuntimeError(CONTACT["email"])):
            with self.assertRaises(ValueError) as error:
                with lever.open_form(URL, TITLE):
                    self.fail("Unexpected browser")
            self.assertNotIn(CONTACT["email"], str(error.exception))
            self.assertTrue(error.exception.__suppress_context__)

    def test_cleanup_errors_hide_details(self):
        @contextmanager
        def fail_on_close():
            try:
                yield Mock()
            finally:
                raise RuntimeError(CONTACT["email"])

        with patch.object(lever, "_browser", fail_on_close), self.assertRaises(ValueError) as error:
            with lever.open_form(URL, TITLE):
                self.fail("Unexpected browser")
        self.assertNotIn(CONTACT["email"], str(error.exception))


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Optional Playwright")  # check-tests: allow optional browser
class ChromiumTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        cls.driver = cls.enterClassContext(sync_playwright())

    def setUp(self):
        self.authorized = Mock(return_value=True)
        self.requests = []
        self.body = FORM
        self.response = "<h2>Application submitted!</h2>"
        args = ["--host-resolver-rules=MAP * ~NOTFOUND"]
        if sys.platform == "darwin":
            # Sandboxed Mac runners have no Mach service for Chromium IPC.
            args.append("--single-process")
        browser = self.driver.chromium.launch(headless=True, args=args)
        self.addCleanup(browser.close)
        self.context = browser.new_context(offline=True, service_workers="block")
        self.addCleanup(self.context.close)
        self.context.set_default_timeout(3000)
        self.context.route("**/*", self.respond)
        self.enterContext(patch.object(lever, "_browser", return_value=nullcontext(self.context)))

    def respond(self, route):
        request = route.request
        self.requests.append((request.method, request.url))
        if request.method == "POST":
            data = request.post_data_buffer
            self.uploaded = FILE["buffer"] in data and b"jobhawk_ticket" not in data
        body = self.body if request.method == "GET" else self.response
        route.fulfill(content_type="text/html", body=body)

    def open(self):
        self.form = self.enterContext(lever.open_form(URL, TITLE))
        self.page, = self.context.pages
        self.form.fill(CONTACT, FILE)

    def test_confirmed_single_post(self):
        self.open()
        state = self.form.snapshot()
        self.assertEqual(state["missing"], [])
        self.assertTrue(state == self.form.snapshot())
        self.assertFalse(self.page.is_checked("[name=terms]"))
        self.assertEqual(self.page.input_value("[name=email]"), CONTACT["email"])
        self.assertEqual(self.page.input_value("[name=phone]"), "")
        self.assertTrue(self.form.submit(state, still_authorized=self.authorized))
        self.assertEqual(self.authorized.call_count, 2)
        self.assertTrue(self.uploaded)
        with self.assertRaises(ValueError):
            self.form.submit(state, still_authorized=self.authorized)
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_unknown_outcome_never_retried(self):
        self.response = """<h2>Application not submitted</h2><p>Application submitted!</p>
            <h3 style="visibility:hidden">Application submitted!</h3>"""
        self.body = FORM.replace("requestSubmit()", "submit()")
        self.open()
        state = self.form.snapshot()
        self.assertFalse(self.form.submit(state, still_authorized=self.authorized))
        with self.assertRaises(ValueError):
            self.form.submit(state, still_authorized=self.authorized)
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_conflicting_visible_outcomes_are_unconfirmed(self):
        self.response += "<h3>Application not submitted</h3>"
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_conflicting_lower_headings_are_unconfirmed(self):
        self.response += """<h4>Application not submitted</h4>
            <h5>Submission failed</h5><h6>Please try again</h6>"""
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_conflicting_aria_heading_is_unconfirmed(self):
        self.response += '<div role="heading" aria-level="4">Application not submitted</div>'
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_redirect_cannot_replay_upload(self):
        requests = []
        self.context.on("request", lambda r: requests.append((r.method, r.url)))

        def respond(route):
            if route.request.method == "POST":
                route.fulfill(status=307, headers={"location": TARGET + "/other"})
            else:
                self.respond(route)

        self.context.route("**/*", respond)
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(requests, [("GET", TARGET), ("POST", TARGET)])

    def test_preapproval_enter_click_scripts_and_cancellation(self):
        with lever.open_form(URL, TITLE) as form:
            page, = self.context.pages
            form.fill(CONTACT, FILE)
            page.press("[name=name]", "Enter")
            page.click("#btn-submit")
            page.evaluate("""async () => {
              document.forms[0].requestSubmit()
              document.forms[0].submit()
              await fetch(location.href, {method: 'POST'}).catch(() => {})
              await fetch('/other', {method: 'PUT'}).catch(() => {})
            }""")
            self.assertEqual(page.evaluate("window.clicks"), 0)
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_unknown_requirement_or_challenge(self):
        self.open()
        for html in ['<div role="listbox" aria-required="true"><input type="hidden"></div>',
                     '<div class="h-captcha" data-sitekey="example"></div>',
                     '<input name="hiring" type="password">',
                     '<input name="wrong" data-qa="location-input" type="text">',
                     '<div contenteditable role="textbox"></div>',
                     '<div contenteditable="plaintext-only"></div>',
                     '<input name="portfolio" type="file">']:
            with self.subTest(html=html):
                self.page.evaluate("html => document.forms[0].insertAdjacentHTML('beforeend', html)", html)
                with self.assertRaises(ValueError):
                    self.form.snapshot()
            self.page.evaluate("document.forms[0].lastElementChild.remove()")
        self.assertEqual(self.requests, [("GET", TARGET)])

    def assert_rejected_before_fill(self, html):
        self.body = FORM.replace("</form>", html + "</form>")
        form = self.enterContext(lever.open_form(URL, TITLE))
        page, = self.context.pages
        page.evaluate("""() => {
          window.changes = []
          for (const event of ['input', 'change'])
            addEventListener(event, e => changes.push(e.target.name))
        }""")
        with self.assertRaises(ValueError):
            form.fill({**CONTACT, "phone": "555-0100"}, FILE)
        self.assertEqual(page.eval_on_selector("form", """f => [
          f.elements.name.value, f.email.value, f.phone.value, f.resume.files.length, window.changes
        ]"""), ["", "", "", 0, []])
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_initial_unsupported_control_blocks_fill(self):
        self.assert_rejected_before_fill('<input type="password" name="unsupported">')

    def test_initial_captcha_blocks_fill(self):
        self.assert_rejected_before_fill('<div class="h-captcha" data-sitekey="example"></div>')

    def test_bare_contenteditable_blocks_fill(self):
        self.assert_rejected_before_fill('<div contenteditable role="textbox"></div>')

    def test_plaintext_contenteditable_blocks_fill(self):
        self.assert_rejected_before_fill('<div contenteditable="plaintext-only"></div>')

    def test_empty_optional_second_file_blocks_fill(self):
        self.assert_rejected_before_fill('<input name="portfolio" type="file">')

    def test_navigation_away_and_back_cancels_review(self):
        self.open()
        state = self.form.snapshot()
        self.page.evaluate("""() => {
          const url = location.href
          history.pushState(null, '', '/other')
          history.replaceState(null, '', url)
        }""")
        with self.assertRaises(ValueError):
            self.form.submit(state, still_authorized=self.authorized)
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_changed_answer_selection_terms_hidden_or_target_never_clicks(self):
        self.open()
        for change, undo in [
            ("f.note.value = 'changed'", "f.note.value = 'fiction'"),
            ("f.choice.selectedIndex = 1", "f.choice.selectedIndex = 0"),
            ("f.terms.checked = true", "f.terms.checked = false"),
            ("f.resumeStorageId.value = 'x'", "f.resumeStorageId.value = ''"),
            ("f.querySelector('label').firstChild.data = 'New '",
             "f.querySelector('label').firstChild.data = 'Answer '"),
            ("f.action = '/other'", "f.removeAttribute('action')"),
        ]:
            with self.subTest(change=change):
                state = self.form.snapshot()
                self.page.evaluate("f => { " + change + " }", self.page.query_selector("form"))
                with self.assertRaises(ValueError):
                    self.form.submit(state, still_authorized=self.authorized)
                self.page.evaluate("f => { " + undo + " }", self.page.query_selector("form"))
                self.assertEqual(self.page.evaluate("window.clicks"), 0)
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_same_file_metadata_different_identity(self):
        self.open()
        state = self.form.snapshot()
        self.page.evaluate("""() => {
          const el = document.querySelector('[type=file]'), old = el.files[0]
          const dt = new DataTransfer()
          dt.items.add(new File(['different'], old.name, {type:old.type, lastModified:old.lastModified}))
          el.files = dt.files
        }""")
        with self.assertRaises(ValueError):
            self.form.submit(state, still_authorized=self.authorized)
        self.assertEqual(self.page.evaluate("window.clicks"), 0)
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_manual_radio_answer_tampered_snapshot_and_double_submit(self):
        self.body = FORM.replace("this.form.requestSubmit()", "this.form.requestSubmit(); this.form.submit()")
        self.body = self.body.replace("</form>", """
          <div class="application-question">
            <div class="application-label">Choice <span class="required">*</span></div>
            <input type="radio" name="option" value="a">
            <input type="radio" name="option" value="b">
          </div></form>""")
        self.open()
        state = self.form.snapshot()
        self.assertEqual(state["missing"], ["option"])
        state["missing"].clear()
        with self.assertRaises(ValueError):
            self.form.submit(state, still_authorized=self.authorized)
        self.page.check('[name=option][value=b]')
        self.assertTrue(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_missing_required_answers_are_manual(self):
        self.body = FORM.replace('value="Example City"', '').replace(
            'name="terms"', 'name="terms" required').replace(
            'name="note">fiction', 'name="note" aria-required="true">')
        self.open()
        state = self.form.snapshot()
        self.assertCountEqual(state["missing"], ["location", "terms", "note"])
        with self.assertRaises(ValueError):
            self.form.submit(state, still_authorized=self.authorized)
        self.assertEqual(self.page.evaluate("window.clicks"), 0)
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_required_checkbox_leaves_sibling_opt_in_optional(self):
        self.body = FORM.replace("</form>", """
          <fieldset>
            <input type="checkbox" name="acknowledge" required>
            <input type="checkbox" name="updates">
          </fieldset></form>""")
        self.open()
        self.assertEqual(self.form.snapshot()["missing"], ["acknowledge"])
        self.page.check("[name=acknowledge]")
        state = self.form.snapshot()
        self.assertEqual(state["missing"], [])
        self.assertFalse(self.page.is_checked("[name=updates]"))
        self.assertTrue(self.form.submit(state, still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_explicit_required_label_leaves_sibling_opt_in_optional(self):
        self.body = FORM.replace("</form>", """
          <div class="application-question">
            <label class="application-label" for="ack">Acknowledge <span class="required">*</span></label>
            <input type="checkbox" name="acknowledge" id="ack">
            <label for="updates">Optional updates</label>
            <input type="checkbox" name="updates" id="updates">
          </div></form>""")
        self.open()
        self.assertEqual(self.form.snapshot()["missing"], ["acknowledge"])
        self.page.check("#ack")
        state = self.form.snapshot()
        self.assertEqual(state["missing"], [])
        self.assertFalse(self.page.is_checked("#updates"))
        self.assertTrue(self.form.submit(state, still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET), ("POST", TARGET)])

    def test_reject_wrong_role_duplicate_and_prefill_before_touching_controls(self):
        form = self.enterContext(lever.open_form(URL, TITLE))
        page, = self.context.pages
        for mutation, restore in [
            ("document.querySelector('h2').textContent = 'Other'",
             "document.querySelector('h2').textContent = 'Fictional Designer'"),
            ("f.append(f.email.cloneNode())", "f.lastElementChild.remove()"),
            ("f.append(f.querySelector('#btn-submit').cloneNode())", "f.lastElementChild.remove()"),
            ("f.email.value = 'other@example.invalid'", "f.email.value = ''"),
            ("f.action = '/other'", "f.removeAttribute('action')"),
            ("f.method = 'GET'", "f.method = 'post'"),
        ]:
            with self.subTest(mutation=mutation):
                page.eval_on_selector("form", "f => { " + mutation + " }")
                with self.assertRaises(ValueError):
                    form.fill(CONTACT, FILE)
                self.assertEqual(page.input_value("[name=name]"), "")
                page.eval_on_selector("form", "f => { " + restore + " }")
        form.fill({**CONTACT, "phone": "555-0100"}, FILE)
        self.assertEqual(page.input_value("[name=phone]"), "555-0100")
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_payload_changed_after_click_never_forwarded(self):
        self.body += """<script>
          document.forms[0].addEventListener('formdata', e => e.formData.set('note', 'changed'))
        </script>"""
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_reordered_duplicate_answers_restored_during_formdata_are_blocked(self):
        self.body = FORM.replace("</form>", """
          <input name="answer" value="first"><input name="answer" value="second">
          </form><script>
          const f = document.forms[0], [a, b] = f.elements.answer
          const swap = () => { [a.value, b.value] = [b.value, a.value] }
          f.addEventListener('submit', swap)
          f.addEventListener('formdata', swap)
          </script>""")
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_replaced_file_restored_during_formdata_is_blocked(self):
        self.body = FORM.replace("</form>", """
          <input type="hidden" name="description" value="fictional">
          </form><script>
          const f = document.forms[0]
          f.addEventListener('submit', () => {
            const original = f.resume.files, file = original[0], dt = new DataTransfer()
            dt.items.add(new File(['alternate'], file.name, {type:file.type, lastModified:file.lastModified}))
            f.resume.files = dt.files
            f.addEventListener('formdata', () => { f.resume.files = original })
          })
          </script>""")
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.requests, [("GET", TARGET)])

    def test_changed_inside_click_is_blocked(self):
        self.body = FORM.replace("window.clicks++;", "window.clicks++; this.form.note.value = 'changed';")
        self.open()
        self.assertFalse(self.form.submit(self.form.snapshot(), still_authorized=self.authorized))
        self.assertEqual(self.page.evaluate("window.clicks"), 1)
        self.assertEqual(self.requests, [("GET", TARGET)])
