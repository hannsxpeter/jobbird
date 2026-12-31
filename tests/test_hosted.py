"""Fictional public guest pages. Even unhandled Chromium requests are offline."""

from contextlib import contextmanager, nullcontext
from importlib.util import find_spec
import json
import sys
import unittest
from unittest.mock import Mock, call, patch

from jobbird import hosted


GREENHOUSE = "https://job-boards.greenhouse.io/example/jobs/12345"
ASHBY = "https://jobs.ashbyhq.com/example/aa000000-11bb-22cc-33dd-000000000000"
WORKABLE = "https://apply.workable.com/example/j/ABC123/"
WORKDAY = "https://example.wd5.myworkdayjobs.com/en-US/External/job/City/Designer_R-123"
TITLE = "Fictional Designer"
CONTACT = {"name": "Example Person", "email": "example@example.invalid", "phone": "+1 202 555 0100",
           "location": "Example City"}
DETAILS = {**CONTACT, "first_name": "Example", "last_name": "Person"}
FILE = {"name": "example.pdf", "mimeType": "application/pdf", "buffer": b"fictional\r\n\x00\xffresume"}
RECEIPT = "<h2>Application submitted!</h2>"
DESCRIPTION = "About the role Design accessible products for our customers. Prototype new features. Review usability tests."
POSTING = """<section class="job__description"><h2>About the role</h2>
<p>Design <strong>accessible</strong> products for our customers.</p>
<ul><li>Prototype new features.</li><li>Review usability tests.</li></ul></section>"""
CONFIRMATION = """<header>Example Careers</header>
<main class="confirmation"><h1>Thank you for applying!</h1>
<p>We have received your application.</p></main>
<footer><small>© 2026 Example</small></footer>"""
TARGETS = {GREENHOUSE: GREENHOUSE, ASHBY: ASHBY + "/application", WORKABLE: WORKABLE + "apply/",
           WORKDAY: WORKDAY}

SPLIT = """<label>First Name *<input name="first_name" required></label>
<label>Last Name *<input name="last_name" required></label>"""
FULL = '<label>Full name<input name="name" autocomplete="name" required></label>'
FIELDS = """<label>Email address *<input name="email" type="email" required></label>
<label>Phone number<input name="phone" type="tel"></label>
<label>Location<input name="location" type="text"></label>
<label>Resume/CV *<input name="resume" type="file" accept=".docx,.pdf" required></label>"""
FORM = """<form method="post" enctype="multipart/form-data">
<section class="fields">%s</section><button type="submit">Submit application</button>
</form>"""
# Client-rendered pages using standard labels, buttons and browser FormData.
FETCH = """document.addEventListener("submit", async event => {
  event.preventDefault()
  const response = await fetch(event.target.action, {method:"POST", body:new FormData(event.target)})
  document.body.innerHTML = await response.text()
})"""


def rendered(url, *, extra="", script="", fields=None):
    if fields is None:
        fields = (FULL if url == ASHBY else SPLIT) + FIELDS
        if url == ASHBY:
            fields = fields.replace('name="', 'name="_systemfield_')
        if url == WORKABLE:
            fields = fields.replace('first_name', 'firstname').replace('last_name', 'lastname')
        if url == WORKDAY:
            fields = fields.replace('first_name', 'firstName').replace('last_name', 'lastName')
    form = json.dumps(FORM % (fields + extra))
    apply_button = ""
    render = f"() => document.querySelector('main').innerHTML = {form}"
    if url == WORKDAY:
        apply_button = '<button type="button" data-automation-id="applyNowButton">Apply</button>'
        render = f"document.querySelector('button').onclick = {render}"
    else:
        render = f"requestAnimationFrame({render})"
    return f"""<!doctype html><html lang="en"><head><title>{TITLE}</title>
<style>.fields {{ display: grid; gap: 10px }}</style></head>
<body><h1>{TITLE}</h1><main>{apply_button}</main>
<script>window.clicks = 0
document.addEventListener('click', event => {{ if (event.target.type === 'submit') window.clicks++ }})
{render}
{script}</script></body></html>"""


class IdentityTests(unittest.TestCase):
    def test_refuse_noncanonical_and_unsupported_jobs_before_launch(self):
        with patch.object(hosted, "_browser") as launch:
            for url in (GREENHOUSE + "/", GREENHOUSE + "?tracking", GREENHOUSE.replace("job-", ""),
                        ASHBY + "/application", ASHBY.replace("https:", "http:"),
                        WORKABLE.replace("apply.", "other."), WORKABLE + "apply/",
                        WORKDAY + "/apply", WORKDAY + "#guest", WORKDAY.replace("R-123", "not-an-id"),
                        WORKDAY.replace("wd5.", "another."), WORKDAY.replace("City", "%43ity"),
                        ASHBY.replace("ashbyhq.com", "lever.co")):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    with hosted.open_form(url, TITLE):
                        self.fail("Unexpected browser")
            launch.assert_not_called()


@unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow optional browser
class HostedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        cls.driver = cls.enterClassContext(sync_playwright())

    @contextmanager
    def opened(self, url=GREENHOUSE, *, html=None, response=RECEIPT, status=200, headers=None,
               resources=None, description=None, **kwargs):
        html = html if html is not None else rendered(url, **kwargs)
        self.requests = []
        self.upload = None

        def respond(route):
            request = route.request
            self.requests.append((request.method, request.url))
            if request.method == "POST":
                self.upload = request.post_data_buffer
                route.fulfill(status=status, headers=headers, content_type="text/html; charset=utf-8", body=response)
            elif resources and request.url in resources:
                content_type, body = resources[request.url]
                route.fulfill(content_type=content_type, body=body)
            else:
                route.fulfill(content_type="text/html; charset=utf-8", body=html)

        args = ["--host-resolver-rules=MAP * ~NOTFOUND"]
        if sys.platform == "darwin":
            args.append("--single-process")
        browser = self.driver.chromium.launch(headless=True, args=args)
        try:
            with browser.new_context(offline=True, service_workers="block", accept_downloads=False) as context:
                context.set_default_timeout(3000)
                context.route("**/*", respond)
                with (patch.object(hosted, "_browser", return_value=nullcontext(context)),
                      patch.object(hosted, "_TIMEOUT", 2500),
                      hosted.open_form(url, TITLE, headless=True,
                                       **({} if description is None else {"description": description})) as form):
                    page, = context.pages
                    yield form, page
        finally:
            browser.close()

    def test_posting_shell_with_verified_description_and_associated_labels(self):
        labels = """<label for="first_name">First name *</label><input id="first_name" name="first_name" required>
        <label for="last_name">Last name *</label><input id="last_name" name="last_name" required>"""
        for url, doc_title, script, fields in (
                (GREENHOUSE, "Job Application for Fictional Designer at Example", "", labels + FIELDS),
                (ASHBY, "Fictional Designer | Example", FETCH, None),
                (WORKDAY, "Example Careers - Fictional Designer", "", None)):
            html = rendered(url, script=script, fields=fields).replace(f"<title>{TITLE}", f"<title>{doc_title}")
            html = html.replace("<body>", "<body><header><strong>Example Careers</strong></header>")
            html = html.replace("<main>", POSTING + "<main>").replace("</main>", "</main><footer>© 2026 Example</footer>")
            with self.subTest(url=url), self.opened(
                    url, html=html, description=DESCRIPTION, response=CONFIRMATION) as (form, page):
                form.fill_auto(DETAILS, FILE)
                self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
                self.assertEqual(self.requests, [("GET", TARGETS[url]), ("POST", TARGETS[url])])

    def test_posting_shell_rejects_unverified_or_unsafe_content(self):
        html = rendered(GREENHOUSE).replace("<main>", POSTING + "<main>")
        for page_html, description in (
                (html, ""), (html, DESCRIPTION.replace("products", "services")),
                (html.replace("</section>", "<span hidden>Agree</span></section>"), DESCRIPTION),
                (html.replace("<main>", "<footer>By applying you agree</footer><main>"), DESCRIPTION),
                (html.replace("<main>", "<header>Another Company</header><main>"), DESCRIPTION),
                (html.replace("<main>", "<p>I certify</p><main>"), DESCRIPTION),
                (html.replace("Prototype new features.", "By applying you accept the terms."),
                 DESCRIPTION.replace("Prototype new features.", "By applying you accept the terms.")),
                (html.replace("Prototype new features.", "Application submitted!"),
                 DESCRIPTION.replace("Prototype new features.", "Application submitted!"))):
            with self.subTest(description=description, html=page_html[:460]), self.assertRaises(ValueError):
                with self.opened(html=page_html, description=description) as (form, page):
                    form.fill_auto(DETAILS, FILE)
            self.assertFalse(any(method != "GET" for method, url in self.requests))

    def test_receipt_shell_requires_fresh_unambiguous_server_and_visible_success(self):
        full = '<!doctype html><html lang="en"><head><title>Application received</title></head><body>'
        with self.opened(response=full + CONFIRMATION + "</body></html>") as (form, page):
            form.fill(DETAILS, FILE)
            self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", GREENHOUSE), ("POST", GREENHOUSE)])
        for body, script in (
                (CONFIRMATION + "<p>Something went wrong</p>", ""),
                (CONFIRMATION + '<div role="alert">Please try again</div>', ""),
                (CONFIRMATION.replace("We have received", "We have already received"), ""),
                (CONFIRMATION.replace("<p>", "<p hidden>"), ""),
                ('<body class="application-error">' + CONFIRMATION + '</body>', ""),
                (CONFIRMATION, FETCH.replace("await response.text()", "await response.text(); "
                                             "document.body.setAttribute('role', 'alert')")),
                (CONFIRMATION + RECEIPT, ""),
                (CONFIRMATION, FETCH.replace("await response.text()", "await response.text() + '<p>Error</p>'")),
                (CONFIRMATION + "<p>Failed</p>", FETCH.replace("await response.text()", json.dumps(CONFIRMATION)))):
            with self.subTest(body=body, script=script), self.opened(response=body, script=script) as (form, page):
                form.fill(DETAILS, FILE)
                self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
                self.assertEqual(self.requests, [("GET", GREENHOUSE), ("POST", GREENHOUSE)])

    def test_four_client_rendered_forms_exact_single_upload(self):
        for url, target in TARGETS.items():
            ajax = url in (WORKABLE, ASHBY)
            with self.subTest(url=url), self.opened(url, script=FETCH if ajax else "") as (form, page):
                authorized = Mock(return_value=True)
                if ajax:
                    form.fill(CONTACT if url == ASHBY else DETAILS, FILE)
                else:
                    form.fill_auto(DETAILS, FILE)
                state = form.snapshot()
                self.assertEqual(state["missing"], [])
                self.assertEqual(form.snapshot(), state)
                self.assertEqual(self.requests, [("GET", target)])
                self.assertEqual(page.evaluate("window.clicks"), 0)
                self.assertTrue(form.submit(state, still_authorized=authorized))
                self.assertEqual(authorized.call_args_list, [call(), call()])
                with self.assertRaises(ValueError):
                    form.submit(state, still_authorized=authorized)
                self.assertEqual(self.requests, [("GET", target), ("POST", target)])
                names = {
                    GREENHOUSE: ["first_name", "last_name"], ASHBY: ["name"],
                    WORKABLE: ["firstname", "lastname"], WORKDAY: ["firstName", "lastName"]
                }[url] + ["email", "phone", "location", "resume"]
                values = ([CONTACT["name"]] if url == ASHBY else ["Example", "Person"]) + [
                    CONTACT["email"], CONTACT["phone"], CONTACT["location"], None]
                expected = []
                for name, value in zip(names, values, strict=True):
                    if url == ASHBY:
                        name = "_systemfield_" + name
                    header = f'Content-Disposition: form-data; name="{name}"'
                    if value is None:
                        header += '; filename="example.pdf"\r\nContent-Type: application/pdf'
                    expected.append(header.encode() + b"\r\n\r\n" + (value.encode() if value else FILE["buffer"]))
                boundary, parts = self.upload.split(b"\r\n", 1)
                self.assertEqual(parts, (b"\r\n" + boundary + b"\r\n").join(expected)
                                 + b"\r\n" + boundary + b"--\r\n")

    def test_split_names_are_never_derived_and_inputs_are_checked_before_fill(self):
        for contacts, file in [(CONTACT, FILE), ({**DETAILS, "email": "invalid"}, FILE),
                               ({**DETAILS, "salary": "unknown"}, FILE),
                               (DETAILS, {**FILE, "name": "../private.pdf"}), (DETAILS, {**FILE, "buffer": b""})]:
            with self.subTest(contacts=contacts, file=file), self.opened() as (form, page):
                with self.assertRaises(ValueError):
                    form.fill_auto(contacts, file)
                self.assertEqual(page.evaluate("Array.from(document.querySelectorAll('input'), e => e.value)"),
                                 ["", "", "", "", "", ""])
                self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_challenges_declarations_questions_and_extra_controls_hold(self):
        for extra in ('<label>Gender<input name="gender" required></label>',
                      '<input type="hidden" name="agree" value="yes">',
                      '<input name="letter" type="file">', '<input type="password">',
                      '<div class="g-recaptcha"></div>', '<button type="button">Next</button>',
                      '<p>By submitting you accept our terms</p>', '<p>Sign in first</p>',
                      '<p>Verify your identity</p>', '<span role="checkbox"></span>',
                      '<div></div>' * 1025):
            with self.subTest(extra=extra[:60]), self.assertRaises(ValueError):
                with self.opened(extra=extra) as (form, page):
                    form.fill(DETAILS, FILE)
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_wrong_title_destination_or_field_semantics_hold(self):
        for old, new in ((TITLE, "Another Designer"), ("<form ", "<form action='/example/jobs/555' "),
                         ("<button ", "<button formaction='https://other.invalid' "),
                         ("Submit application", "Continue"), ("Email address", "Signature"),
                         ("Phone number", "Salary"), ("Resume/CV", "Passport")):
            with self.subTest(change=new), self.assertRaises(ValueError):
                with self.opened(html=rendered(GREENHOUSE).replace(old, new)) as (form, page):
                    form.fill_auto(DETAILS, FILE)
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_workday_apply_cannot_move_to_another_tenant_or_requisition(self):
        for other in (WORKDAY.replace("example", "another"), WORKDAY.replace("123", "124"),
                      WORKDAY + "/login"):
            html = rendered(WORKDAY).replace("() => document.querySelector('main').innerHTML",
                                             f"() => location.href = '{other}' //")
            with self.subTest(other=other), self.assertRaises(ValueError):
                with self.opened(WORKDAY, html=html) as (form, page):
                    form.fill(DETAILS, FILE)
            self.assertEqual(self.requests, [("GET", WORKDAY)])

    def test_workday_follows_only_the_visible_same_posting_apply_link(self):
        target = WORKDAY + "/apply"
        job = f'<h2 data-automation-id="jobPostingHeader">{TITLE}</h2>'
        job += f'<a data-automation-id="applyNowButton" href="{target}">Apply</a>'
        resources = {target: ("text/html", rendered(GREENHOUSE))}
        with self.opened(WORKDAY, html=job, resources=resources) as (form, page):
            form.fill(DETAILS, FILE)
            self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", WORKDAY), ("GET", target), ("POST", target)])
        for other in (target.replace("123", "555"), target + "?source=x", target.replace("wd5", "wd1")):
            with self.subTest(other=other), self.assertRaises(ValueError):
                with self.opened(WORKDAY, html=job.replace(target, other)):
                    self.fail("Unexpected application")
            self.assertEqual(self.requests, [("GET", WORKDAY)])

    def test_public_static_script_and_omitted_optional_details(self):
        url = "https://job-boards.greenhouse.io/assets/guest.js"
        html = f'<h1>{TITLE}</h1><main></main><script src="{url}"></script>'
        js = "document.querySelector('main').innerHTML = " + json.dumps(FORM % (SPLIT + FIELDS))
        with self.opened(html=html, resources={url: ("text/javascript", js)}) as (form, page):
            form.fill_auto({k: v for k, v in DETAILS.items() if k not in ("phone", "location")}, FILE)
            self.assertEqual([field["value"] for field in form.snapshot()["fields"]],
                             ["Example", "Person", CONTACT["email"], "", "", FILE["name"]])
            self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", GREENHOUSE), ("GET", url), ("POST", GREENHOUSE)])

    def test_required_phone_and_ambiguous_field_are_held_before_fill(self):
        for change in ('<label class="required">Phone number', '<label>Phone number *',
                       '<label>Phone number<input type="hidden" name="signature">'):
            fields = SPLIT + FIELDS.replace("<label>Phone number", change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                with self.opened(fields=fields) as (form, page):
                    form.fill({k: v for k, v in DETAILS.items() if k != "phone"}, FILE)
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_unapproved_click_or_enter_cannot_start_submission(self):
        with self.opened() as (form, page):
            form.fill(DETAILS, FILE)
            page.locator("button").click()
            page.press("[name=email]", "Enter")
            page.evaluate("document.forms[0].requestSubmit()")
            self.assertEqual(page.evaluate("window.clicks"), 0)
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])
            self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", GREENHOUSE), ("POST", GREENHOUSE)])

    def test_a_review_is_bound_to_one_form_even_for_identical_fields(self):
        with self.opened() as (form, page):
            form.fill(DETAILS, FILE)
            state = form.snapshot()
        with self.opened() as (form, page):
            form.fill(DETAILS, {**FILE, "buffer": b"another fictional file"})
            form.snapshot()
            with self.assertRaises(ValueError):
                form.submit(state, still_authorized=lambda: True)
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_workday_submit_and_explicit_confirmation(self):
        html = rendered(WORKDAY).replace("Submit application", "Submit")
        with self.opened(WORKDAY, html=html, response="<h1>Your application has been submitted.</h1>") as (form, page):
            form.fill(DETAILS, FILE)
            self.assertTrue(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", WORKDAY), ("POST", WORKDAY)])

    def test_unrouted_network_apis_are_disabled_before_the_site_script(self):
        script = """window.transports = [typeof RTCPeerConnection, typeof webkitRTCPeerConnection,
            typeof WebTransport]"""
        with self.opened(script=script) as (form, page):
            self.assertEqual(page.evaluate("window.transports"), ["undefined"] * 3)
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_script_receipt_requires_corresponding_response(self):
        fake = FETCH.replace("await response.text()", json.dumps(RECEIPT))
        with self.opened(script=fake, response="<h2>Submission failed</h2>") as (form, page):
            form.fill_auto(DETAILS, FILE)
            self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", GREENHOUSE), ("POST", GREENHOUSE)])

    def test_no_cross_origin_form_or_private_js_endpoint(self):
        for target in ("https://other.invalid/collect", "/private", "/example/jobs/555"):
            script = FETCH.replace("event.target.action", json.dumps(target))
            with self.subTest(target=target), self.opened(script=script) as (form, page):
                form.fill(DETAILS, FILE)
                self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
                self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_new_tab_and_third_party_resource_never_load(self):
        with self.opened() as (form, page):
            form.fill(DETAILS, FILE)
            self.assertTrue(page.evaluate("window.open('https://other.invalid/') === null"))
            self.assertEqual(page.context.pages, [page])
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])
        with self.assertRaises(ValueError):
            with self.opened(html=rendered(GREENHOUSE).replace(
                    "<head>", '<head><script src="https://other.invalid/site.js"></script>')) as (form, page):
                form.fill(DETAILS, FILE)
        self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_preapproval_writes_and_third_party_reads_never_leave_context(self):
        for action in ("fetch(location.href, {method:'POST', body:'early'})",
                       "fetch('/other?private')", "fetch('https://other.invalid/')"):
            with self.subTest(action=action), self.opened() as (form, page):
                form.fill(DETAILS, FILE)
                page.evaluate("async () => { await " + action + ".catch(() => {}) }")
                with self.assertRaises(ValueError):
                    form.snapshot()
                self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_missing_or_revoked_authorization_never_dispatches(self):
        for authorization in (None, lambda: 1, Mock(side_effect=RuntimeError("private"))):
            with self.subTest(callback=authorization), self.opened() as (form, page):
                form.fill(DETAILS, FILE)
                state = form.snapshot()
                with self.assertRaises(ValueError):
                    form.submit(state, still_authorized=authorization)
                self.assertEqual(page.evaluate("window.clicks"), 0)
                self.assertEqual(self.requests, [("GET", GREENHOUSE)])
        with self.opened() as (form, page):
            form.fill_auto(DETAILS, FILE)
            authorized = Mock(return_value=True)

            def revoke(route):
                authorized.return_value = False
                route.fallback()

            page.route(GREENHOUSE, revoke)
            self.assertFalse(form.submit(form.snapshot(), still_authorized=authorized))
            self.assertEqual(authorized.call_args_list, [call(), call()])
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_changed_or_replaced_form_invalidates_review(self):
        for change in ("f.email.value = 'other@example.invalid'", "f.action = '/other'",
                       "f.append('I certify'); f.lastChild.remove()", "f.email.replaceWith(f.email.cloneNode())",
                       "document.styleSheets[0].cssRules[0].style.color = 'red'",
                       """document.querySelector('main').attachShadow({mode:'closed'}).innerHTML =
                            '<slot></slot><input type=checkbox>'""",
                       "const url = location.href; history.pushState(null, '', '/other'); history.back()"):
            with self.subTest(change=change), self.opened() as (form, page):
                form.fill(DETAILS, FILE)
                state = form.snapshot()
                page.eval_on_selector("form", "f => { " + change + " }")
                with self.assertRaises(ValueError):
                    form.submit(state, still_authorized=lambda: True)
                self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_closed_shadow_question_already_present_before_fill(self):
        script = """document.querySelector('main').attachShadow({mode:'closed'}).innerHTML =
            '<slot></slot><label>I agree<input type="checkbox"></label>'"""
        with self.assertRaises(ValueError):
            with self.opened(script=script) as (form, page):
                form.fill_auto(DETAILS, FILE)
        self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_unreviewed_post_header_is_not_forwarded(self):
        script = FETCH.replace('method:"POST"', 'method:"POST",headers:{"X-Answer":"yes"}')
        with self.opened(script=script) as (form, page):
            form.fill(DETAILS, FILE)
            self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_changed_snapshot_and_changed_wire_bytes_are_not_approved(self):
        with self.opened() as (form, page):
            form.fill(DETAILS, FILE)
            state = form.snapshot()
            state["fields"] = []
            with self.assertRaises(ValueError):
                form.submit(state, still_authorized=lambda: True)
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])
        with self.opened() as (form, page):
            form.fill(DETAILS, FILE)
            page.route(GREENHOUSE, lambda route: route.fallback(
                post_data=route.request.post_data_buffer.replace(b"example.pdf", b"other.pdf")))
            self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
            self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_changed_during_click_or_submission_is_not_sent(self):
        for event, change in (("input", "document.forms[0].email.value = 'other@example.invalid'"),
                              ("click", "document.forms[0].append('I accept')"),
                              ("submit", "document.forms[0].phone.value = 'changed'"),
                              ("formdata", "event.formData.append('agree','yes')")):
            script = f"document.addEventListener('{event}', event => {{ {change} }})"
            with self.subTest(event=event), self.opened(script=script) as (form, page):
                try:
                    form.fill_auto(DETAILS, FILE)
                    self.assertFalse(form.submit(form.snapshot(), still_authorized=lambda: True))
                except ValueError:
                    pass
                self.assertEqual(self.requests, [("GET", GREENHOUSE)])

    def test_redirect_never_replays_request_and_uncertain_outcome_never_retries(self):
        for status, body, headers in ((307, "", {"location": GREENHOUSE + "/other"}),
                                      (400, RECEIPT, None), (200, "<h2>Thanks!</h2>", None),
                                      (200, RECEIPT + "<p>Submission failed</p>", None),
                                      (200, '<h2 hidden>Application submitted</h2>', None)):
            with self.subTest(status=status, body=body), self.opened(
                    response=body, status=status, headers=headers) as (form, page):
                seen = []
                page.context.on("request", lambda r: seen.append((r.method, r.url)))
                form.fill(DETAILS, FILE)
                state = form.snapshot()
                self.assertFalse(form.submit(state, still_authorized=lambda: True))
                with self.assertRaises(ValueError):
                    form.submit(state, still_authorized=lambda: True)
                self.assertEqual(seen, [("POST", GREENHOUSE)])
                self.assertEqual(self.requests, [("GET", GREENHOUSE), ("POST", GREENHOUSE)])


@unittest.skipUnless(find_spec("playwright"), "Optional Playwright")  # check-tests: allow optional browser
class RecurringDispatchTests(unittest.TestCase):
    """Drive the real plan, pacing and application journals in a fictional home."""

    def setUp(self):
        import sqlite3
        from jobbird import approval, plans
        import test_engine
        import test_guestflow as flow

        self.browser = test_engine.BrowserTests()
        self.addCleanup(self.browser.doCleanups)
        self.browser.setUp()
        site = flow.GuestFlow()
        self.addCleanup(site.doCleanups)
        site.setUp()
        self.enterContext(patch.dict(sys.modules, {"jobbird.hosted": hosted}))
        self.enterContext(patch.object(hosted, "_TIMEOUT", 2500))
        self.enterContext(patch.object(approval, "_ask", return_value=True))
        self.browser.html = rendered(GREENHOUSE).replace(TITLE, flow.TITLE)
        site.setup_plan("greenhouse")
        self.token, self.plan, slot, self.due = plans.claim()
        self.track = self.plan["tracks"][slot]
        self.row = dict(url=flow.GH, company="fictional", title=flow.TITLE, location="Remote",
                        ats={"status": "ready"}, status="recommended")
        # A second settings transaction must fail immediately, including any
        # nested plans.allowed() call while the dispatch lock is held.
        connect = sqlite3.connect
        self.enterContext(patch.object(sqlite3, "connect", side_effect=lambda *a, **kw:
                                       connect(*a, **(kw | {"timeout": 0}))))

    def run_guest(self, guard, expected):
        from jobbird import apply, ledger, pilot, plans

        report = dict(jobs=[self.row], next_check=self.due, errors=[])
        pilot._actions(report, self.plan, self.track, *plans.read_cv(self.track),
                       lambda: plans.allowed(self.token, self.plan), guard, emails={})
        self.assertEqual(report["errors"], [])
        self.assertEqual(self.row["status"], expected, self.row["reason"])
        record, = ledger.recent(apply._folder())
        status = "confirmed" if expected == "submitted" else "unconfirmed"
        self.assertEqual((record["mode"], record["status"]), ("auto", status))
        methods = ["GET", "POST"] if expected == "submitted" else ["GET"]
        self.assertEqual([r[:2] for r in self.browser.requests], [(m, self.row["url"]) for m in methods])

    def test_stop_cannot_finish_at_intercepted_post_release(self):
        import sqlite3
        from playwright.sync_api import Route
        from jobbird import plans

        observed = []
        fulfill = Route.fulfill

        def intercept(route, **kwargs):
            if route.request.method == "POST":
                try:
                    observed.append(plans.stop())
                except sqlite3.OperationalError as error:
                    observed.append(error.sqlite_errorname)
            return fulfill(route, **kwargs)

        with patch.object(Route, "fulfill", intercept):
            self.run_guest(lambda: plans.dispatch(self.token, self.plan, self.due), "submitted")
        self.assertEqual(observed, ["SQLITE_BUSY"])
        self.assertEqual(plans.stop(), 0)
        self.assertFalse(plans.allowed(self.token, self.plan))

    def test_stop_wins_before_dispatch(self):
        from jobbird import plans

        def stop_first():
            plans.stop()
            return plans.dispatch(self.token, self.plan, self.due)

        self.run_guest(stop_first, "uncertain")
        self.assertFalse(plans.allowed(self.token, self.plan))

    def test_missing_dispatch_guard_holds_before_disclosure(self):
        from jobbird import apply, engine, ledger, plans

        status, _ = engine.submit(self.row["url"], *plans.read_cv(self.track), self.track["contacts"],
                                  role=self.track["title"], location=self.track["location"],
                                  platforms=["greenhouse"], allowed=lambda: True)
        self.assertEqual((status, self.browser.requests, ledger.recent(apply._folder())), ("held", [], []))

    def test_pacing_ticket_lost_while_acquiring_dispatch_lock(self):
        from jobbird import engine, plans

        @contextmanager
        def lost_ticket():
            with plans.dispatch(self.token, self.plan, self.due) as enabled:
                with patch.object(engine, "pending", return_value=False):
                    yield enabled

        self.run_guest(lost_ticket, "uncertain")

    def test_unavailable_journal_after_dispatch_lock_vetoes_post(self):
        from jobbird import ledger, plans

        @contextmanager
        def lost_journal():
            with plans.dispatch(self.token, self.plan, self.due) as enabled:
                with patch.object(ledger, "_journal", return_value=nullcontext(None)):
                    yield enabled

        self.run_guest(lost_journal, "uncertain")

    def test_plan_expiry_after_dispatch_lock_vetoes_post(self):
        from jobbird import plans

        @contextmanager
        def expire():
            with plans.dispatch(self.token, self.plan, self.due) as enabled:
                with patch("time.time", return_value=self.due):
                    yield enabled

        self.run_guest(expire, "uncertain")

    def test_grant_expiry_after_dispatch_lock_vetoes_post(self):
        from jobbird import approval, plans

        @contextmanager
        def expire():
            with plans.dispatch(self.token, self.plan, self.due) as enabled:
                with patch.object(approval, "monotonic", return_value=approval.monotonic() + 901):
                    yield enabled

        self.run_guest(expire, "uncertain")
