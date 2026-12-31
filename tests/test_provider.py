"""Fictional employer APIs. No application or metadata request leaves this test."""

from base64 import b64encode
from copy import copy, deepcopy
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
import ssl
from threading import Event, Thread
import unittest
from unittest.mock import Mock, call, patch

from jobhawk import provider


BOARD = "fictional-co"
TITLE = "Example Analyst"
DESCRIPTION = "Analyze data & report trends."
KEY = "fictional-only"
BASIC = "Basic " + b64encode((KEY + ":").encode()).decode()
POSTING = "12345678-1234-4567-8abc-123456789abc"
GH = f"https://job-boards.greenhouse.io/{BOARD}/jobs/123"
ASH = f"https://jobs.ashbyhq.com/{BOARD}/{POSTING}"
WORK = f"https://apply.workable.com/{BOARD}/j/ABC2/"
CONTACTS = dict(name="Test Example", email="test@example.test")
SPLIT = dict(CONTACTS, first_name="Test", last_name="Example")
PHONE = "+1 202 555 0100"
FILE = dict(name="Example CV.pdf", mimeType="application/pdf", buffer=b"fictional\x00\xff\r\n")
ENCODED = b64encode(FILE["buffer"]).decode()
NO_SEND = object()


def greenhouse():
    questions = [
        dict(label=label, required=name != "phone", fields=[dict(name=name, type="input_text")])
        for name, label in (("first_name", "First Name"), ("last_name", "Last Name"),
                            ("email", "Email"), ("phone", "Phone"))
    ]
    questions.append(dict(label="Resume/CV", required=True, fields=[
        dict(name="resume", type="input_file"), dict(name="resume_text", type="textarea")]))
    return dict(id=123, title=TITLE, absolute_url=GH, questions=questions, compliance=[],
                demographic_questions=None, data_compliance=[], location_questions=[])


def ashby():
    fields = []
    for i, (name, label, kind) in enumerate([("name", "Name", "String"), ("email", "Email", "Email"),
                                             ("phone", "Phone", "Phone"), ("resume", "Resume", "File")]):
        field = dict(id=f"1000000{i}-1234-4567-8abc-123456789abc", path="_systemfield_" + name,
                     title=label, humanReadablePath=label, type=kind, isNullable=name == "phone")
        fields.append(dict(isRequired=name != "phone", field=field))
    return dict(success=True, results=dict(id=POSTING, title=TITLE, status="Published", isListed=True,
                externalLink=ASH, applyLink=ASH, surveyFormDefinitions=[],
                applicationFormDefinition=dict(sections=[dict(fields=fields)])))


def workable():
    return dict(form_fields=[
        dict(key="phone", label="Phone", type="string", required=False),
        dict(key="resume", label="Resume", type="file", required=False,
             supported_file_types=["pdf", "docx"], max_file_size=5242880),
    ], questions=[])


GH_OK = {"message": "Thank you for applying."}
ASH_OK = dict(success=True, results=dict(formMessages=dict(blocked=False),
              submittedFormInstance=dict(id="87654321-1234-4567-8abc-123456789abc")))
WORK_OK = dict(status="created", candidate=dict(id="abc123", sourced=False,
               account=dict(subdomain=BOARD), job=dict(shortcode="ABC2")))


class Response(BytesIO):
    def __init__(self, value, status=200, mime="application/json", length=None):
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        super().__init__(data)
        self.status = status
        self.mime = mime
        self.length = len(data) if length is None else length
        self.sizes = []

    def getheader(self, header, default=None):
        return {"content-type": self.mime, "location": "https://elsewhere.test/"}.get(header.lower(), default)

    def read1(self, size):
        self.sizes.append(size)
        return super().read1(size)


def opened(url, **changes):
    return provider.open_form(**(dict(url=url, title=TITLE, key=KEY, board=BOARD,
                                     public_description=DESCRIPTION) | changes))


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Unexpected socket")))
        self.https = self.enterContext(patch("http.client.HTTPSConnection", side_effect=self.connect))
        self.tls_connect = Mock()
        self.responses = []
        self.requests = []
        self.unsent = 0

    def tearDown(self):
        self.assertFalse(self.responses)
        self.assertEqual(self.https.call_count, len(self.requests) + self.unsent)

    def connect(self, host, *, timeout, context):
        connection = Mock()
        connection.connect.side_effect = self.tls_connect
        self.connection = connection
        response = self.responses.pop(0)
        if response is NO_SEND:
            self.unsent += 1
            self.addCleanup(connection.request.assert_not_called)
            self.addCleanup(connection.getresponse.assert_not_called)
        connection.getresponse.side_effect = response if callable(response) else lambda: response
        connection.request.side_effect = lambda method, path, body=None, headers=None: self.requests.append(
            (host, method, path, headers, body))
        self.addCleanup(connection.close.assert_called_once_with)
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 15)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        return connection

    def queue(self, *values):
        for value in values:
            if value is not NO_SEND and not isinstance(value, Response) and not callable(value):
                value = Response(value)
            self.responses.append(value)

    def submit(self, url, metadata, receipt, contacts=CONTACTS):
        self.queue(metadata, metadata, receipt)
        with opened(url) as form:
            form.fill(contacts, FILE)
            state = form.snapshot()
            result = form.submit(state, before_send=lambda: True)
            self.assertIs(form.submit(state, before_send=lambda: True), False)
        self.assertFalse(self.responses)
        return result

    def test_greenhouse_local_fill_and_three_independent_reads_before_single_send(self):
        self.queue(greenhouse(), greenhouse(), greenhouse(), GH_OK)
        contacts, file = dict(SPLIT, phone=PHONE), FILE.copy()
        with opened(GH) as form:
            form.fill(contacts, file)
            self.https.assert_not_called()
            state = deepcopy(form.snapshot())
            contacts["email"] = "changed@example.test"
            file.update(buffer=b"changed", name="changed.pdf")
            self.assertEqual(form.snapshot(), state)
            self.assertEqual(state["missing"], [])
            self.assertEqual(state["fields"], dict(SPLIT, phone=PHONE, resume=dict(
                name=FILE["name"], mimeType=FILE["mimeType"], sha256=sha256(FILE["buffer"]).hexdigest())))
            self.assertNotIn(KEY, repr((form, state)))
            self.assertNotIn(BASIC, repr((form, state)))
            self.assertNotIn(ENCODED, repr(state))
            self.assertIs(form.submit(state, before_send=lambda: True), True)
            self.assertIs(form.submit(state, before_send=lambda: True), False)
        host = "boards-api.greenhouse.io"
        path = "/v1/boards/fictional-co/jobs/123"
        self.assertEqual(self.requests[:-1], [
            (host, "GET", path + "?questions=true", {"Accept": "application/json"}, None)] * 3)
        self.assertEqual(self.requests[-1][:4], (host, "POST", path, {
            "Accept": "application/json", "Content-Type": "application/json", "Authorization": BASIC}))
        self.assertEqual(json.loads(self.requests[-1][4]), dict(
            first_name="Test", last_name="Example", email=CONTACTS["email"], phone=PHONE,
            resume_content=ENCODED, resume_content_filename=FILE["name"]))

    def test_ashby_only_posting_id_before_multipart_with_exact_paths_and_file(self):
        self.assertIs(self.submit(ASH, ashby(), ASH_OK), True)
        host = "api.ashbyhq.com"
        headers = {"Accept": "application/json", "Authorization": BASIC}
        self.assertEqual([(h, m, p, hdr, json.loads(b)) for h, m, p, hdr, b in self.requests[:-1]], [
            (host, "POST", "/jobPosting.info", headers | {"Content-Type": "application/json"},
             {"jobPostingId": POSTING})] * 2)
        h, method, path, hdr, body = self.requests[-1]
        self.assertEqual((h, method, path), (host, "POST", "/applicationForm.submit"))
        mime = hdr["Content-Type"]
        self.assertRegex(mime, r"^multipart/form-data; boundary=[A-Za-z0-9-]{1,70}$")
        self.assertEqual(hdr, headers | {"Content-Type": mime})
        message = BytesParser(policy=policy.default).parsebytes(f"Content-Type: {mime}\r\n\r\n".encode() + body)
        parts = list(message.iter_parts())
        self.assertEqual([p.get_param("name", header="content-disposition") for p in parts],
                         ["jobPostingId", "allowSubmissionForUnpublishedJobPosting", "applicationForm", "resume_1"])
        self.assertEqual([p.get_payload(decode=True) for p in parts[:2]], [POSTING.encode(), b"false"])
        self.assertEqual(json.loads(parts[2].get_payload(decode=True)), {"fieldSubmissions": [
            {"path": "_systemfield_name", "value": CONTACTS["name"]},
            {"path": "_systemfield_email", "value": CONTACTS["email"]},
            {"path": "_systemfield_resume", "value": "resume_1"}]})
        self.assertEqual((parts[3].get_filename(), parts[3].get_content_type(), parts[3].get_payload(decode=True)),
                         (FILE["name"], FILE["mimeType"], FILE["buffer"]))

    def test_workable_applied_candidate_bound_to_exact_subdomain_and_shortcode(self):
        self.assertIs(self.submit(WORK, workable(), Response(WORK_OK, 201), dict(CONTACTS, phone=PHONE)), True)
        host, path = "fictional-co.workable.com", "/spi/v3/jobs/ABC2/"
        headers = {"Authorization": "Bearer " + KEY, "Accept": "application/json"}
        self.assertEqual(self.requests[:-1], [(host, "GET", path + "application_form", headers, None)] * 2)
        self.assertEqual(self.requests[-1][:4], (host, "POST", path + "candidates",
                                                headers | {"Content-Type": "application/json"}))
        self.assertEqual(json.loads(self.requests[-1][4]), dict(
            sourced=False, candidate=dict(CONTACTS, phone=PHONE, resume=dict(name=FILE["name"], data=ENCODED))))

    def test_canonical_target_and_operator_authorization_are_mandatory_before_io(self):
        for url in (GH, ASH, WORK):
            for bad in (url + "?a=1", url + "#", url + "apply", url.replace(BOARD, "other"),
                        url.replace("https:", "http:"), url.replace(".com/", ".com.evil.test/") if url != GH
                        else url.replace(".io/", ".io.evil.test/")):
                with self.subTest(bad=bad), self.assertRaises(ValueError), opened(bad):
                    pass
            for changes in (dict(board=BOARD.upper()), dict(board=""), dict(title=" "), dict(key=None),
                            dict(key=""), dict(key="evil:part"), dict(key="x\r\ny"), dict(key="x" * 9000)):
                with self.subTest(url=url, changes=changes), self.assertRaises(ValueError), opened(url, **changes):
                    pass
        for bad in ("a.b", "Invalid", "trailing-", "under_score", "a" * 64, "-start", "other:443"):
            with self.subTest(bad=bad), self.assertRaises(ValueError), opened(WORK.replace(BOARD, bad), board=bad):
                pass
        for bad in (GH.replace("job-boards", "boards"), GH + "/", ASH.upper(),
                    ASH.replace("ashbyhq.com", "lever.co"), WORK.replace("apply.", "api.")):
            with self.assertRaises(ValueError), opened(bad):
                pass
        self.https.assert_not_called()

    def test_contacts_and_attachment_have_no_implicit_fields_or_mutable_values(self):
        for url, values in ((GH, SPLIT), (ASH, CONTACTS), (WORK, CONTACTS)):
            for bad in ([{k: v for k, v in values.items() if k != field} for field in values]
                        + [dict(values, phone=""), dict(values, email="no"), dict(values, name=1),
                           dict(values, email="x\r\n@example.test"), dict(values, consent=True),
                           dict(values, phone=["x"])] + ([SPLIT] if url != GH else [])):
                with self.subTest(url=url, bad=bad), opened(url) as form, self.assertRaises(ValueError):
                    form.fill(bad, FILE)
        for file in (dict(FILE, buffer=b""), dict(FILE, buffer=bytearray(b"cv")),
                     dict(FILE, buffer=b"x" * (5242880 + 1)), dict(FILE, mimeType="text/plain"),
                     dict(FILE, extra="x"), *(dict(FILE, name=n) for n in
                         ("../cv.pdf", 'cv".pdf', "cv\r\n.pdf", "cv\\bad.pdf", "cv.docx", "cv.html", "pdf", ".pdf"))):
            with self.subTest(filename=file["name"]), opened(ASH) as form, self.assertRaises(ValueError):
                form.fill(CONTACTS, file)
        self.https.assert_not_called()

    def refused(self, url, metadata, contacts=CONTACTS):
        self.queue(metadata)
        before = len(self.requests)
        with opened(url) as form:
            form.fill(contacts, FILE)
            with self.assertRaises(ValueError) as caught:
                form.snapshot()
            self.assertIs(form.submit({}, before_send=lambda: True), False)
        self.assertEqual(len(self.requests), before + 1)
        self.assertNotIn(KEY, str(caught.exception))

    def test_greenhouse_rejects_identity_consent_missing_alternatives_and_custom_answers(self):
        data = greenhouse()
        rows = data["questions"]
        for change in [dict(id=124), dict(title="Other"), dict(absolute_url=GH + "/apply"),
                       dict(compliance=[{"type": "eeoc"}]), dict(data_compliance=[{"requires_consent": True}]),
                       dict(demographic_questions={"questions": []}), dict(privacyPolicy="required"),
                       dict(location_questions=[{"required": True}]), dict(questions=rows[1:]),
                       dict(questions=rows + [rows[0]]), dict(questions=rows[:-1]),
                       dict(questions=rows[:-1] + [dict(rows[-1], fields=rows[-1]["fields"][1:])]),
                       dict(questions=rows + [dict(label="Custom", required=True, fields=[
                           dict(type="input_text", name="question_1")])])]:
            with self.subTest(change=change):
                self.refused(GH, data | change, SPLIT)
        for change in (dict(label="I consent"), dict(required=1), dict(hidden=True),
                       dict(fields=[dict(name="first_name", type="input_hidden")])):
            self.refused(GH, dict(data, questions=[rows[0] | change] + rows[1:]), SPLIT)
        rows[3]["required"] = True
        self.refused(GH, data, SPLIT)

    def test_public_description_is_mandatory_and_keyword_only(self):
        with self.assertRaises(TypeError), provider.open_form(ASH, TITLE, key=KEY, board=BOARD):
            pass
        with self.assertRaises(TypeError), provider.open_form(ASH, TITLE, DESCRIPTION, key=KEY, board=BOARD):
            pass
        with self.assertRaises(ValueError), opened(ASH, public_description=None):
            pass
        self.https.assert_not_called()

    def test_greenhouse_content_must_match_the_public_description(self):
        for content in ("<p>Other duties.</p>", ["Other duties."],
                        "&lt;p&gt;Analyze data &amp; report trends. I agree to the terms.&lt;/p&gt;"):
            with self.subTest(content=content):
                self.refused(GH, dict(greenhouse(), content=content), SPLIT)
        for content in ("<p>Analyze data &amp; report trends.</p>",
                        "&lt;p&gt;Analyze data &amp;amp; report trends.&lt;/p&gt;"):
            with self.subTest(content=content):
                self.assertIs(self.submit(GH, dict(greenhouse(), content=content), GH_OK, SPLIT), True)

    def test_each_ashby_description_must_match_the_public_description_independently(self):
        html = "<p>Analyze data &amp; <b>report</b> trends.</p>"
        extra = " I certify that I accept these terms."
        for change in (dict(descriptionPlain="Other duties."), dict(descriptionHtml="<p>Other duties.</p>"),
                       dict(descriptionPlain=DESCRIPTION, descriptionHtml=html + extra),
                       dict(descriptionPlain=DESCRIPTION + extra, descriptionHtml=html),
                       dict(descriptionPlain=DESCRIPTION + extra, descriptionHtml=html + extra),
                       dict(descriptionHtml=[html]), dict(descriptionPlain=False)):
            with self.subTest(change=change):
                data = ashby()
                data["results"].update(change)
                self.refused(ASH, data)
        for change in (dict(descriptionPlain=DESCRIPTION), dict(descriptionHtml=html),
                       dict(descriptionPlain="Analyze\n data & report trends. ", descriptionHtml=html,
                            descriptionParts=[], descriptionSocial=None)):
            with self.subTest(change=change):
                data = ashby()
                data["results"].update(change)
                self.assertIs(self.submit(ASH, data, ASH_OK), True)

    def test_ashby_supplementary_descriptions_and_terms_are_refused(self):
        extra = "I agree to the terms."
        for change in (dict(descriptionParts=[dict(descriptionHtml=extra)]),
                       dict(descriptionParts={"closing": extra}), dict(descriptionSocial=extra),
                       dict(linkedData={"description": extra}), dict(applicationLimitCalloutHtml=extra),
                       dict(terms=extra)):
            with self.subTest(change=change):
                data = ashby()
                data["results"].update(descriptionPlain=DESCRIPTION, **change)
                self.refused(ASH, data)
        for key in ("descriptionHtml", "descriptionPlain"):
            for level in ("section", "entry"):
                with self.subTest(key=key, level=level):
                    data = ashby()
                    section = data["results"]["applicationFormDefinition"]["sections"][0]
                    target = section if level == "section" else section["fields"][0]
                    target[key] = extra
                    self.refused(ASH, data)

    def test_ashby_rejects_other_postings_surveys_conditional_or_unrecognized_fields(self):
        for change in (dict(id="other"), dict(status="Draft"), dict(isListed=1), dict(title="Other"),
                       dict(externalLink=WORK), dict(applyLink=WORK), dict(surveyFormDefinitions=[{}]),
                       dict(privacyPolicy=True), dict(applicationFormDefinition={"sections": []})):
            data = ashby()
            data["results"].update(change)
            self.refused(ASH, data)
        self.refused(ASH, dict(ashby(), success=1))
        for change in (dict(visibilityCondition={}), dict(descriptionPlain="I consent"),
                       dict(isRequired="true"), dict(isRequired=True)):
            data = ashby()
            data["results"]["applicationFormDefinition"]["sections"][0]["fields"][2].update(change)
            self.refused(ASH, data)
        for change in (dict(title="Agree to terms"), dict(path="custom"), dict(path="_systemfield_name"),
                       dict(type="Boolean"), dict(isNullable="false"), dict(selectableValues=[{}])):
            data = ashby()
            data["results"]["applicationFormDefinition"]["sections"][0]["fields"][1]["field"].update(change)
            self.refused(ASH, data)

    def test_workable_rejects_unsatisfied_fields_unsupported_files_and_unadvertised_phone(self):
        data = workable()
        phone, resume = data["form_fields"]
        for change in (dict(questions=[{"required": True}]), dict(questions=None), dict(consent=False),
                       dict(form_fields=[phone]), dict(form_fields=[phone, resume, resume]),
                       dict(form_fields=[dict(phone, required=True), resume]),
                       dict(form_fields=[dict(phone, key="other", required=True), resume]),
                       dict(form_fields=[dict(phone, label="Accept privacy policy"), resume])):
            self.refused(WORK, data | change)
        for change in (dict(supported_file_types=["docx"]), dict(supported_file_types="pdf"),
                       dict(type="string"), dict(max_file_size=True), dict(max_file_size=len(FILE["buffer"]) - 1),
                       dict(key="avatar"), dict(required=0), dict(label="Consent")):
            self.refused(WORK, dict(data, form_fields=[resume | change]))
        self.refused(WORK, dict(data, form_fields=[resume]), dict(CONTACTS, phone=PHONE))

    def test_snapshot_cannot_be_forged_reused_after_close_or_transferred(self):
        with opened(GH) as form:
            with self.assertRaises(ValueError):
                form.snapshot()
            form.fill(SPLIT, FILE)
            self.assertIs(form.submit({"missing": [], "fields": SPLIT}, before_send=lambda: True), False)
        self.https.assert_not_called()
        self.queue(greenhouse(), greenhouse(), greenhouse())
        with opened(GH) as form:
            form.fill(SPLIT, FILE)
            state = form.snapshot()
        self.assertIs(form.submit(state, before_send=lambda: True), False)
        with opened(GH, key="other") as form:
            form.fill(SPLIT, FILE)
            form.snapshot()
            self.assertIs(form.submit(state, before_send=lambda: True), False)
        with opened(GH) as form:
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            with self.assertRaises(ValueError):
                form.fill(dict(SPLIT, phone=PHONE), FILE)
            state["fields"]["email"] = "changed@example.test"
            self.assertIs(form.submit(state, before_send=lambda: True), False)
        self.assertEqual([method for _, method, *_ in self.requests], ["GET"] * 3)

    def test_definition_reloaded_even_when_only_metadata_changes(self):
        changed = greenhouse()
        changed["questions"][-1]["required"] = False
        self.queue(greenhouse(), changed)
        with opened(GH) as form:
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            self.assertNotEqual(form.snapshot(), state)
            self.assertIs(form.submit(state, before_send=lambda: True), False)
        self.assertEqual([method for _, method, *_ in self.requests], ["GET", "GET"])
        for url, data, new, values in (
                (GH, greenhouse(), changed, SPLIT),
                (ASH, ashby(), dict(ashby(), results=dict(ashby()["results"], updatedAt="changed")), CONTACTS),
                (WORK, workable(), workable(), CONTACTS)):
            if url == WORK:
                new["form_fields"][1]["max_file_size"] -= 1
            self.queue(data, data, new)
            with opened(url) as form:
                form.fill(values, FILE)
                state = form.snapshot()
                self.assertEqual(form.snapshot(), state)
                self.assertIs(form.submit(state, before_send=lambda: True), False)
                self.assertIs(form.submit(state, before_send=lambda: True), False)
            self.assertFalse(self.responses)
        self.assertEqual(self.https.call_count, 11)
        self.assertTrue(all(p.endswith(("questions=true", "application_form", "jobPosting.info"))
                            for _, _, p, _, _ in self.requests))

    def test_copy_cannot_duplicate_an_attempt_or_change_reviewed_types(self):
        self.queue(greenhouse())
        with opened(GH) as form:
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            with self.subTest(attempt="copy"), self.assertRaises(TypeError):
                copy(form)
            self.assertIs(form.submit(dict(state, missing=()), before_send=lambda: True), False)
        self.assertEqual(self.https.call_count, 1)

    def test_before_send_is_mandatory_and_keyword_only(self):
        self.queue(greenhouse())
        with opened(GH) as form:
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            with self.assertRaises(TypeError):
                form.submit(state)
            with self.assertRaises(TypeError):
                form.submit(state, lambda: True)
            self.assertIs(form.submit(state, before_send=None), False)
            self.assertIs(form.submit(state, before_send=lambda: True), False)
        self.assertEqual([method for _, method, *_ in self.requests], ["GET"])

    def test_before_send_once_after_setup_and_before_only_application_request(self):
        self.queue(ashby(), ashby(), ashby(), ASH_OK)
        observed = []
        with opened(ASH) as form, patch.object(provider, "_application", wraps=provider._application) as body:
            form.fill(CONTACTS, FILE)
            state = form.snapshot()
            self.assertEqual(form.snapshot(), state)

            def reserve():
                observed.append((body.call_count, [r[2] for r in self.requests], self.https.call_count,
                                 list(self.connection.method_calls)))
                return True

            self.assertIs(form.submit(state, before_send=reserve), True)
            self.assertIs(form.submit(state, before_send=reserve), False)
        self.assertEqual(observed, [(1, ["/jobPosting.info"] * 3, 4, [call.set_debuglevel(0), call.connect()])])
        self.tls_connect.assert_called_once_with()
        self.assertIs(self.connection.auto_open, False)
        self.assertEqual([r[2] for r in self.requests], ["/jobPosting.info"] * 3 + ["/applicationForm.submit"])

    def test_before_send_requires_literal_true_and_consumes_denied_attempt(self):
        for outcome in (None, False, 1, "yes", RuntimeError("reservation failed")):
            with self.subTest(outcome=outcome), opened(GH) as form:
                self.queue(greenhouse(), greenhouse(), NO_SEND)
                form.fill(SPLIT, FILE)
                state = form.snapshot()
                reserve = Mock(side_effect=[outcome, True])
                self.assertIs(form.submit(state, before_send=reserve), False)
                self.assertIs(form.submit(state, before_send=reserve), False)
                reserve.assert_called_once_with()
        self.assertEqual([method for _, method, *_ in self.requests], ["GET"] * 10)

    def test_before_send_observes_expiry_during_third_metadata_read(self):
        now = 9

        def expire():
            nonlocal now
            now = 10
            return Response(greenhouse())

        self.queue(greenhouse(), greenhouse(), expire, NO_SEND)
        with opened(GH) as form:
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            self.assertEqual(form.snapshot(), state)
            reserve = Mock(side_effect=lambda: now < 10)
            self.assertIs(form.submit(state, before_send=reserve), False)
            reserve.assert_called_once_with()
        self.assertEqual([method for _, method, *_ in self.requests], ["GET"] * 3)

    def test_before_send_observes_grant_expiry_during_tls_setup(self):
        now = 899

        def connect():
            nonlocal now
            now = 901

        self.tls_connect.side_effect = connect
        self.queue(greenhouse(), greenhouse(), NO_SEND)
        with opened(GH) as form, patch.object(provider, "monotonic", side_effect=lambda: now):
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            reserve = Mock(side_effect=lambda: now < 900)
            self.assertIs(form.submit(state, before_send=reserve), False)
            self.assertIs(form.submit(state, before_send=reserve), False)
            reserve.assert_called_once_with()
        self.tls_connect.assert_called_once_with()
        self.assertEqual([method for _, method, *_ in self.requests], ["GET", "GET"])

    def test_before_send_skipped_on_tls_error_or_timeout(self):
        for error in (ssl.SSLError(), TimeoutError()):
            with self.subTest(error=error), opened(GH) as form:
                self.tls_connect.side_effect = error
                self.queue(greenhouse(), greenhouse(), NO_SEND)
                form.fill(SPLIT, FILE)
                state = form.snapshot()
                reserve = Mock(return_value=True)
                self.assertIs(form.submit(state, before_send=reserve), False)
                self.assertIs(form.submit(state, before_send=reserve), False)
                self.connection.connect.assert_called_once_with()
                reserve.assert_not_called()
        self.assertEqual([method for _, method, *_ in self.requests], ["GET"] * 4)

    def test_before_send_skipped_when_tls_setup_exceeds_request_deadline(self):
        with opened(GH) as form, patch.object(provider, "monotonic", return_value=0) as clock:
            self.tls_connect.side_effect = lambda: setattr(clock, "return_value", 16)
            self.queue(greenhouse(), greenhouse(), NO_SEND)
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            reserve = Mock(return_value=True)
            self.assertIs(form.submit(state, before_send=reserve), False)
            self.tls_connect.assert_called_once_with()
            reserve.assert_not_called()
        self.assertEqual([method for _, method, *_ in self.requests], ["GET", "GET"])

    def test_before_send_skipped_on_changed_or_failed_final_metadata(self):
        for final in (dict(greenhouse(), updated_at="changed"), dict(greenhouse(), content="New terms"),
                      Response(greenhouse(), 503), Mock(side_effect=TimeoutError())):
            with self.subTest(final=final), opened(GH) as form:
                self.queue(greenhouse(), greenhouse(), final)
                form.fill(SPLIT, FILE)
                state = form.snapshot()
                self.assertEqual(form.snapshot(), state)
                reserve = Mock(return_value=True)
                self.assertIs(form.submit(state, before_send=reserve), False)
                self.assertIs(form.submit(state, before_send=reserve), False)
                reserve.assert_not_called()
        self.assertEqual([method for _, method, *_ in self.requests], ["GET"] * 12)

    def test_recheck_revalidates_consent_and_transient_failure_consumes_attempt(self):
        for changed in (dict(greenhouse(), data_compliance=[dict(requires_consent=True)]),
                        Response(greenhouse(), 307), Mock(side_effect=TimeoutError(KEY))):
            self.queue(greenhouse(), changed)
            with opened(GH) as form:
                form.fill(SPLIT, FILE)
                state = form.snapshot()
                self.assertIs(form.submit(state, before_send=lambda: True), False)
                self.assertIs(form.submit(state, before_send=lambda: True), False)
        self.assertEqual([method for _, method, *_ in self.requests], ["GET"] * 6)

    def test_simultaneous_submit_cannot_recheck_or_send_twice(self):
        entered, release = Event(), Event()

        def hold_recheck():
            entered.set()
            if not release.wait(5):
                raise AssertionError("Timed out waiting for competing submit")
            return Response(greenhouse())

        self.queue(greenhouse(), hold_recheck, GH_OK)
        with opened(GH) as form:
            form.fill(SPLIT, FILE)
            state = form.snapshot()
            results = []
            thread = Thread(target=lambda: results.append(form.submit(state, before_send=lambda: True)), daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(5), "Timed out waiting for form recheck")
                self.assertIs(form.submit(state, before_send=lambda: True), False)
            finally:
                release.set()
                thread.join(5)
            self.assertFalse(thread.is_alive(), "Timed out waiting for first submit")
            self.assertEqual(results, [True])
            self.assertEqual([method for _, method, *_ in self.requests], ["GET", "GET", "POST"])

    def test_only_explicit_unambiguous_receipts_succeed_and_no_request_is_retried(self):
        for value in ({}, {"message": "Thanks"}, dict(GH_OK, errors=["failed"]),
                      Response(GH_OK, 307), Response(GH_OK, 500), b'{"message":"Thank you for applying.",'
                      b'"message":"Thank you for applying."}', Response(GH_OK, mime="text/html"),
                      Mock(side_effect=TimeoutError(KEY))):
            self.assertIs(self.submit(GH, greenhouse(), value, SPLIT), False)
        for value in (dict(ASH_OK, success=1), dict(ASH_OK, errors=["rejected"]),
                      dict(ASH_OK, results=dict(ASH_OK["results"], submittedFormInstance={})),
                      dict(ASH_OK, results=dict(ASH_OK["results"], submittedFormInstance=dict(id="not a UUID"))),
                      *(dict(ASH_OK, results=dict(ASH_OK["results"], formMessages=msg))
                        for msg in ({}, dict(blocked=True), dict(blocked=0)))):
            with self.subTest(receipt=value):
                self.assertIs(self.submit(ASH, ashby(), value), False)
        self.assertIs(self.submit(WORK, workable(), WORK_OK), False)
        for change in (dict(sourced=0), dict(sourced=True), dict(id=""), dict(id="not an ID"),
                       dict(account=dict(subdomain="other")),
                       dict(job=dict(shortcode="abc2"))):
            result = dict(WORK_OK, candidate=WORK_OK["candidate"] | change)
            with self.subTest(receipt=result):
                self.assertIs(self.submit(WORK, workable(), Response(result, 201)), False)
        self.assertEqual(self.https.call_count, len(self.requests))

    def test_bounded_metadata_reads_and_safe_errors_stop_before_sending(self):
        for response in (Response(ashby(), 302), Response(ashby(), length=2000000),
                         Response(ashby(), length=42), Response(b"\xff"), Response(b"{"),
                         Response(b'{"success":true,"success":false}'), Response([KEY]),
                         Mock(side_effect=OSError(KEY))):
            self.refused(ASH, response)
        large = Response(b"x" * 1100000)
        large.length = None
        self.refused(ASH, large)
        self.assertEqual(sum(large.sizes), 1048577)
        self.assertTrue(large.closed)
        with patch("jobhawk.provider.monotonic", side_effect=[0, 31]):
            self.refused(ASH, ashby())
        self.assertEqual(self.https.call_count, len(self.requests))
        self.assertTrue(all(path == "/jobPosting.info" for _, _, path, _, _ in self.requests))
