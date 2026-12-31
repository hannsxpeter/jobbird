"""Opted-in Lever fills on intercepted, fictional forms only."""

from contextlib import contextmanager, nullcontext
from importlib.util import find_spec
import sys
import unittest
from unittest.mock import Mock, call, patch

from jobbird import lever
from test_lever import CONTACT, FILE, FORM, TARGET, TITLE, URL


CORE = "\n".join(line for line in FORM.splitlines()
                 if "<label>" not in line and "<select " not in line).replace(' value="Example City"', '')
LABELED = CORE.replace('<input name="name"', '<label for="full">Name</label><input id="full" name="name"')
STYLED = """<!doctype html>
<html lang="en"><head>
  <meta charset="utf-8">
  <title>Fictional Designer</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <style>
    .application { max-width: 42rem; margin: auto; font-family: sans-serif }
    .application-question { padding: 8px }
    .application-label { display: block; color: #123456 }
  </style>
</head><body class="postings">
<main class="application">
  <h2 class="position">Fictional Designer</h2>
  <section class="content">
    <form class="apply" id="application-form" method="post" enctype="multipart/form-data">
      <div class="application-question">
        <label class="application-label" for="full">Full name *</label>
        <input class="field" id="full" name="name" type="text" data-qa="name-input" required>
      </div>
      <div class="application-question">
        <label for="mail">Email address</label>
        <input id="mail" name="email" type="email" data-qa="email-input" required autocomplete="email">
      </div>
      <div class="application-question">
        <label for="phone">Phone number</label>
        <input id="phone" name="phone" type="text" data-qa="phone-input">
      </div>
      <div class="application-question">
        <label for="city">Current location</label>
        <input id="city" name="location" type="text" data-qa="location-input" required>
      </div>
      <div class="application-question">
        <label for="resume-upload-input">Resume *</label>
        <input name="resume" type="file" id="resume-upload-input" data-qa="input-resume" hidden required>
        <input name="resumeStorageId" type="hidden">
        <input name="h-captcha-response" type="hidden">
      </div>
      <button type="submit" id="hcaptchaSubmitBtn" hidden></button>
      <button class="primary" type="button" id="btn-submit" data-qa="btn-submit"
        onclick="window.clicks++; this.form.requestSubmit()">Submit application</button>
    </form>
  </section>
</main>
<script>window.clicks = 0</script>
</body></html>
"""
DETAILS = {**CONTACT, "phone": "+1 202 555 0100", "location": "Fictional City"}
RESUME = {**FILE, "buffer": b"fictional\r\n\x00\xffresume"}
GENERATED_TEXT = """
    const sheet = new CSSStyleSheet()
    sheet.replaceSync('form::after { content: "By submitting, I agree" }')
    document.adoptedStyleSheets = [sheet]
"""


@unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow optional browser
class AutoFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        cls.driver = cls.enterClassContext(sync_playwright())

    @contextmanager
    def opened(self, html=CORE):
        requests = []

        def respond(route):
            request = route.request
            requests.append((request.method, request.url))
            if request.method == "POST":
                self.upload = request.post_data_buffer
            body = html if request.method == "GET" else "<h2>Application submitted!</h2>"
            route.fulfill(content_type="text/html; charset=utf-8", body=body)

        args = ["--host-resolver-rules=MAP * ~NOTFOUND"]
        if sys.platform == "darwin":
            args.append("--single-process")
        browser = self.driver.chromium.launch(headless=True, args=args)
        try:
            with browser.new_context(offline=True, service_workers="block") as context:
                context.set_default_timeout(3000)
                context.route("**/*", respond)
                with patch.object(lever, "_browser", return_value=nullcontext(context)):
                    with lever.open_form(URL, TITLE) as form:
                        page, = context.pages
                        yield form, page, requests
        finally:
            browser.close()

    def assert_upload(self, contacts):
        boundary, parts = self.upload.split(b"\r\n", 1)
        expected = []
        for name, value in contacts.items():
            expected.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}'.encode())
        expected.append(b'Content-Disposition: form-data; name="resume"; filename="example.pdf"\r\n'
                        b'Content-Type: application/pdf\r\n\r\n' + RESUME["buffer"])
        for name in ("resumeStorageId", "h-captcha-response"):
            expected.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        self.assertEqual(parts, (b"\r\n" + boundary + b"\r\n").join(expected)
                         + b"\r\n" + boundary + b"--\r\n")

    def test_auto_requires_current_authorization_before_click(self):
        for options in ({}, {"still_authorized": lambda: False}, {"still_authorized": lambda: 1},
                        {"still_authorized": Mock(side_effect=ValueError("Expired"))}):
            with self.subTest(options=options), self.opened() as (form, page, requests):
                form.fill_auto(DETAILS, RESUME)
                state = form.snapshot()
                with self.assertRaises(ValueError):
                    form.submit(state, **options)
                self.assertEqual(page.evaluate("window.clicks"), 0)
                self.assertEqual(requests, [("GET", TARGET)])

    def test_auto_rechecks_authorization_at_post(self):
        for refusal in (ValueError("Expired"), False, 1):
            with self.subTest(refusal=refusal), self.opened(STYLED) as (form, page, requests):
                form.fill_auto(DETAILS, RESUME)
                authorized = Mock(return_value=True)
                intercepted = []

                def intercept(route):
                    intercepted.append((route.request.method, authorized.call_args_list.copy()))
                    authorized.side_effect = [refusal]
                    route.fallback()

                page.route(TARGET, intercept)
                self.assertFalse(form.submit(form.snapshot(), still_authorized=authorized))
                self.assertEqual(intercepted, [("POST", [call()])])
                self.assertEqual(authorized.call_args_list, [call(), call()])
                self.assertEqual(requests, [("GET", TARGET)])

    def test_exact_single_post_requires_unchanged_review(self):
        html = CORE.replace("this.form.requestSubmit()", "this.form.requestSubmit(); this.form.submit()")
        with self.opened(html) as (form, page, requests):
            form.fill_auto(DETAILS, RESUME)
            page.click("#btn-submit")
            page.evaluate("fetch(location.href, {method:'POST', body:'fictional'}).catch(() => {})")
            with self.assertRaises(ValueError):
                form.submit({}, still_authorized=lambda: True)
            state = form.snapshot()
            self.assertEqual(state["missing"], [])
            self.assertEqual(form.snapshot(), state)
            with self.assertRaises(ValueError):
                form.submit({**state, "fields": []}, still_authorized=lambda: True)
            self.assertEqual(page.evaluate("window.clicks"), 0)
            self.assertEqual(requests, [("GET", TARGET)])
            self.assertTrue(form.submit(state, still_authorized=lambda: True))
            self.assert_upload(DETAILS)
            with self.assertRaises(ValueError):
                form.submit(state, still_authorized=lambda: True)
            self.assertEqual(requests, [("GET", TARGET), ("POST", TARGET)])

    def test_styled_contact_form_posts_only_approved_values(self):
        with self.opened(STYLED) as (form, page, requests):
            self.assertEqual(page.eval_on_selector("label", "el => getComputedStyle(el).color"),
                             "rgb(18, 52, 86)")
            form.fill_auto(DETAILS, RESUME)
            self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assert_upload(DETAILS)
            self.assertEqual(requests, [("GET", TARGET), ("POST", TARGET)])

    def test_no_location_control_omits_location_and_never_invents_phone(self):
        for phone in (True, False):
            html = "\n".join(line for line in CORE.splitlines() if 'name="location"' not in line
                             and (phone or 'name="phone"' not in line))
            with self.subTest(phone=phone), self.opened(html) as (form, page, requests):
                form.fill_auto({**CONTACT, "location": DETAILS["location"]}, RESUME)
                if phone:
                    self.assertEqual(page.input_value("[name=phone]"), "")
                self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
                self.assert_upload({**CONTACT, "phone": ""} if phone else CONTACT)
                self.assertEqual(requests, [("GET", TARGET), ("POST", TARGET)])

    def test_applicant_location_without_optional_phone(self):
        with self.opened(LABELED) as (form, page, requests):
            form.fill_auto({**CONTACT, "location": "Fictional Cité"}, RESUME)
            self.assertEqual(page.input_value("[name=phone]"), "")
            self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assert_upload({**CONTACT, "phone": "", "location": "Fictional Cité"})
            self.assertEqual(requests, [("GET", TARGET), ("POST", TARGET)])

    def assert_unfilled(self, html=CORE, contacts=DETAILS, attachment=RESUME, setup=""):
        with self.opened(html) as (form, page, requests):
            if setup:
                page.eval_on_selector("form", "f => { " + setup + " }")
            page.evaluate("""() => {
              window.changes = []
              for (const event of ['input', 'change'])
                addEventListener(event, e => changes.push(e.target.name))
            }""")
            read = """() => Array.from(document.forms[0].elements, e => [e.name, e.value, e.files?.length])"""
            original = page.evaluate(read)
            with self.assertRaises(ValueError):
                form.fill_auto(contacts, attachment)
            self.assertEqual(page.evaluate(read), original)
            self.assertEqual(page.evaluate("window.changes"), [])
            self.assertEqual(requests, [("GET", TARGET)])

    def test_missing_invalid_or_unapproved_data_is_rejected_before_fill(self):
        for contacts in (CONTACT, {**DETAILS, "location": " "}, {**DETAILS, "location": 1},
                         {**DETAILS, "email": "invalid"}, {**DETAILS, "name": "Example\nPerson"},
                         {**DETAILS, "note": "optional"}, {"location": DETAILS["location"]}):
            with self.subTest(contacts=contacts):
                self.assert_unfilled(contacts=contacts)
        for invalid in ({"buffer": b""}, {"name": " "}, {"mimeType": ""}):
            with self.subTest(invalid=invalid):
                self.assert_unfilled(attachment={**RESUME, **invalid})
        self.assert_unfilled(CORE.replace('name="phone"', 'name="phone" required'),
                             {**CONTACT, "location": DETAILS["location"]})
        self.assert_unfilled(CORE.replace('name="phone"', 'name="phone" aria-required="true"'),
                             {**CONTACT, "location": DETAILS["location"]})
        self.assert_unfilled(setup="f.phone.remove()")

    def test_defaults_hidden_answers_and_changed_action_are_rejected_before_fill(self):
        for setup in ("f.location.value = 'Fictional City'", "f.email.value = 'example@example.invalid'",
                      "f.phone.value = '555-0100'", "f.elements.name.defaultValue = 'Person'",
                      "f.resumeStorageId.value = 'cached'", "f.elements['h-captcha-response'].value = 'answer'",
                      "f.action = '/other'", "f.email.setAttribute('dirname', 'answer')"):
            with self.subTest(setup=setup):
                self.assert_unfilled(setup=setup)

    def test_even_optional_fields_and_unknown_controls_are_rejected_before_fill(self):
        for extra in ('<input name="company">', '<input type="checkbox" name="terms">',
                      '<textarea name="note"></textarea>', '<select name="choice"></select>',
                      '<button type="button">Continue</button>', '<div role="combobox"></div>',
                      '<input type="hidden" name="other">', '<input type="hidden" name="resumeStorageId">',
                      '<input type="hidden" name="consent" value="yes">', '<output name="custom"></output>',
                      '<input type="password">', '<div class="h-captcha" data-sitekey="example"></div>'):
            with self.subTest(extra=extra):
                self.assert_unfilled(CORE.replace("</form>", extra + "</form>"))
        for replacement in ('<input type="hidden" name="unknown">', '<input name="custom" type="text">',
                            '<button type="button"></button>', '<input type="checkbox" name="terms">'):
            with self.subTest(replacement=replacement):
                self.assert_unfilled(CORE.replace('<input name="resumeStorageId" type="hidden">', replacement))

    def test_unrecognized_instructions_labels_and_implicit_consent_block_fill(self):
        for html in (CORE + "By submitting, I agree", CORE.replace("</form>", "I certify</form>"),
                     CORE + "<p>Sign in to continue</p>", CORE + "<p>Verify you are human</p>",
                     CORE.replace("Submit application", "Submit and accept"),
                     CORE.replace('name="name"', 'name="name" aria-label="Signature"'),
                     CORE.replace('name="email"', 'name="email" placeholder="I consent"'),
                     CORE.replace("</form>", "<label>Optional question</label></form>")):
            with self.subTest(html=html):
                self.assert_unfilled(html)
        self.assert_unfilled(setup=GENERATED_TEXT)

    def test_styled_form_still_rejects_prompts_controls_and_unknown_metadata(self):
        for old, new in (
            ("</main>", "<div class='notice'>By submitting, I agree</div></main>"),
            ("</section>", "<div>Sign in to continue</div></section>"),
            ("</form>", "<div class='g-recaptcha'></div></form>"),
            ("</form>", "<div role='checkbox'></div></form>"),
            ("</form>", "<div><input name='company'></div></form>"),
            ("Full name *", "Signature"),
            ('autocomplete="email"', 'autocomplete="username"'),
            ("</title>", " - Create an account</title>"),
            ("</head>", "<meta http-equiv='refresh' content='600'></head>"),
            ("</style>", 'main::before { content: "I certify" }</style>'),
            ("</style>", 'section { display: list-item; list-style-type: "I accept" }</style>'),
            ("</style>", "label { color: green }" * 128 + "</style>"),
            ("</main>", "<div></div>" * 64 + "</main>"),
        ):
            with self.subTest(change=new):
                self.assert_unfilled(STYLED.replace(old, new))
        self.assert_unfilled(STYLED, setup="""f.querySelector('div').attachShadow({mode:'open'})
                             .innerHTML = '<slot></slot><input type=checkbox>'""")

    def test_stylesheet_changes_without_dom_mutations_stop_submission(self):
        change = """document.styleSheets[0].insertRule('section::after { content: "I agree" }')"""
        with self.opened(STYLED) as (form, page, requests):
            page.eval_on_selector("form", """f => f.addEventListener('input', () => {
                document.styleSheets[0].cssRules[0].style.color = 'red'
            })""")
            with self.assertRaises(ValueError):
                form.fill_auto(DETAILS, RESUME)
            self.assertEqual(requests, [("GET", TARGET)])
        with self.opened(STYLED) as (form, page, requests):
            form.fill_auto(DETAILS, RESUME)
            state = form.snapshot()
            page.evaluate(change)
            self.assertEqual(page.evaluate("document.documentElement.outerHTML"), state["html"])
            with self.assertRaises(ValueError):
                form.submit(state, still_authorized=lambda: True)
            self.assertEqual(page.evaluate("window.clicks"), 0)
            self.assertEqual(requests, [("GET", TARGET)])
        with self.opened(STYLED) as (form, page, requests):
            page.eval_on_selector("form", "f => f.addEventListener('submit', () => { " + change + " })")
            form.fill_auto(DETAILS, RESUME)
            self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(requests, [("GET", TARGET)])

    def test_synchronous_input_handlers_cannot_redefine_approved_form(self):
        for change in ("f.phone.value = '555-0101'", "f.resumeStorageId.value = 'cached'",
                       "f.append(document.createElement('input'))", "f.append('I certify')",
                       "f.querySelector('label').firstChild.data = 'Full name'",
                       "f.append('I agree'); f.lastChild.remove()", "f.email.value = 'other@example.invalid'"):
            with self.subTest(change=change), self.opened(LABELED) as (form, page, requests):
                page.eval_on_selector("form", "f => f.addEventListener('input', () => { " + change +
                                     " }, {once:true})")
                with self.assertRaises(ValueError):
                    form.fill_auto(DETAILS, RESUME)
                with self.assertRaises(ValueError):
                    form.snapshot()
                self.assertEqual(requests, [("GET", TARGET)])

    def test_changed_form_cannot_be_reviewed_again_or_submitted(self):
        for change in ("f.email.value = 'someone@example.invalid'", "f.phone.value = '555-0100'",
                       "f.location.value = 'Elsewhere'", "f.resumeStorageId.value = 'other'",
                       "f.elements['h-captcha-response'].value = 'answer'", "f.action = '/other'",
                       "f.append('By submitting, I agree')", "f.append(document.createElement('input'))",
                       "f.querySelector('label').firstChild.data = 'Full name'",
                       "Object.defineProperty(f.resume.files[0], 'name', {value:'other.pdf'})",
                       GENERATED_TEXT, "document.querySelector('h2').attachShadow({mode:'open'}).innerHTML = "
                       "'<slot></slot><input type=checkbox>'",
                       "f.email.replaceWith(f.email.cloneNode())", """
                         const dt = new DataTransfer(), old = f.resume.files[0]
                         dt.items.add(new File([old], old.name, {type:old.type, lastModified:old.lastModified}))
                         f.resume.files = dt.files
                       """):
            with self.subTest(change=change), self.opened(LABELED) as (form, page, requests):
                form.fill_auto(DETAILS, RESUME)
                state = form.snapshot()
                page.eval_on_selector("form", "f => { " + change + " }")
                with self.assertRaises(ValueError):
                    form.snapshot()
                with self.assertRaises(ValueError):
                    form.submit(state, still_authorized=lambda: True)
                self.assertEqual(page.evaluate("window.clicks"), 0)
                self.assertEqual(requests, [("GET", TARGET)])

    def test_click_submit_and_formdata_changes_never_forwarded(self):
        for event, change in (("click", "f.append('I certify')"), ("submit", "f.phone.value = '555-0101'"),
                              ("formdata", "e.formData.append('answer', 'yes')"),
                              ("formdata", "e.formData.set('location', 'Elsewhere')")):
            with self.subTest(event=event, change=change), self.opened() as (form, page, requests):
                page.eval_on_selector("form", f"f => f.addEventListener('{event}', e => {{ {change} }}, true)")
                form.fill_auto(DETAILS, RESUME)
                self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
                self.assertEqual(requests, [("GET", TARGET)])

    def test_gate_rejects_altered_multipart_even_with_original_ticket_and_file_bytes(self):
        for before, after in ((b"Fictional City", b"Somewhere Else"), (b"example.pdf", b"renamed.pdf"),
                              (b'name="resumeStorageId"', b'name="consent"')):
            with self.subTest(before=before), self.opened() as (form, page, requests):
                form.fill_auto(DETAILS, RESUME)
                intercepted = []

                def change(route):
                    data = route.request.post_data_buffer
                    intercepted.append((data.count(before), b"jobbird_ticket" in data, RESUME["buffer"] in data))
                    route.fallback(post_data=data.replace(before, after))

                page.route(TARGET, change)
                self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
                self.assertEqual(intercepted, [(1, True, True)])
                self.assertEqual(requests, [("GET", TARGET)])
