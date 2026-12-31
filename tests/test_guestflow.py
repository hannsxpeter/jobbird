"""Fictional guest applications through the real local gates, with intercepted I/O."""

from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import Mock, call, patch

from jobbird import apply, approval, boards, cli, engine, hunt, ledger, pilot, plans, review
from test_apply import Terminal
from test_submissions import BIO, BODY, CONTACT, GH, TITLE, URL, document, listing


ASH = URL.replace("jobs.lever.co", "jobs.ashbyhq.com").replace("fictional", "paper")
WORK = "https://apply.workable.com/paper-studio/j/ABC2/"
WD = "https://museum.wd1.myworkdayjobs.com/en-US/Careers/job/City/Analyst_R-123"
GUESTS = {"greenhouse": GH, "ashby": ASH, "workable": WORK, "workday": WD}
NAMES = "Alex\nExample\n"
VALUES = dict(name="Alex Example", email="alex@example.test", first_name="Alex", last_name="Example")
TEXT = TITLE + "\n" + BIO
LD = {"@context": "https://schema.org", "@type": "JobPosting", "title": TITLE, "url": WD,
      "identifier": {"@type": "PropertyValue", "value": "R-123"}, "description": "<p>" + BODY + "</p>",
      "jobLocationType": "TELECOMMUTE"}
CV = dict(label="Resume/CV", required=True, fields=[dict(name="resume", type="input_file")])
LETTER = dict(label="Cover Letter", required=True, fields=[dict(name="cover_letter", type="input_file")])


def html(data):
    return '<script type="application/ld+json">' + json.dumps(data) + '</script>'


class Reply(BytesIO):
    def __init__(self, body, status=200):
        super().__init__(body.encode())
        self.length = len(self.getvalue())
        self.status = status
        self.headers = {"Content-Type": "text/html; charset=utf-8"}


class GuestFlow(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.enterContext(patch("jobbird.apply.available", return_value=True))
        self.enterContext(patch("jobbird.plans._offer", return_value=False))
        self.enterContext(patch("jobbird.apply._key", side_effect=AssertionError("No credentials")))
        self.enterContext(patch("jobbird.hunt.find_spec", return_value=True))
        self.enterContext(patch("jobbird.sources.sleep"))
        self.enterContext(patch("jobbird.webindex._search", side_effect=AssertionError("Unexpected search")))
        self.cv = self.home / "cv.docx"
        self.cv.write_bytes(document())
        self.form = Mock()
        self.form.snapshot.return_value = dict(missing=[], fields=["sample"])
        self.form.submit.side_effect = lambda snapshot, *, still_authorized: still_authorized()
        hosted = ModuleType("jobbird.hosted")
        self.open = hosted.open_form = Mock(return_value=nullcontext(self.form))
        self.enterContext(patch.dict(sys.modules, {"jobbird.hosted": hosted}))
        self.http = self.enterContext(patch("http.client.HTTPSConnection"))
        self.response = self.http.return_value.getresponse
        self.response.side_effect = lambda: Reply(html(LD))
        self.green = dict(id=123, title=TITLE, location={"name": "Remote"}, absolute_url=GH, content=BODY)
        self.ash = dict(id=ASH.split("/")[-1], jobUrl=ASH, title=TITLE, location="Remote", descriptionPlain=BODY)
        self.work = dict(shortcode="ABC2", url="https://apply.workable.com/j/ABC2",
                         title=TITLE, telecommuting=True, description=BODY)
        self.fetch = self.enterContext(patch.object(boards, "_fetch_json", side_effect=self.feed))
        self.out = self.enterContext(redirect_stdout(Terminal()))
        self.enterContext(redirect_stderr(StringIO()))

    def feed(self, host, path):
        if host == "boards-api.greenhouse.io":
            return self.green if "questions" in path else {"jobs": [self.green]}
        if host == "api.ashbyhq.com":
            return {"jobs": [self.ash]}
        if host == "apply.workable.com":
            return {"jobs": [self.work], "name": "Paper Studio Inc."}
        if host == "api.lever.co":
            return [listing(URL)]
        raise AssertionError(host)

    def command(self, *args, answers="", expected=2):
        with patch("sys.stdin", Terminal(answers)):
            code = cli.main(list(args))
        self.assertEqual(code, expected, self.out.getvalue())

    def auto(self, *urls, expected=2, answers=CONTACT + NAMES + "City\nAUTO 1 sample\n"):
        with patch.object(approval.secrets, "token_hex", return_value="sample"):
            self.command("apply", str(self.cv), *urls, "--auto-submit", answers=answers, expected=expected)

    def setup_plan(self, *providers, expected=0):
        options = [item for provider in providers for item in ("--platform", provider)]
        self.command("autopilot", "setup", str(self.cv), "--location", "Remote", "--apply", *options,
                     answers=CONTACT + (NAMES if providers else "") + "City\n", expected=expected)

    def test_automatic_guest_forms_are_reserved_before_fill_and_never_replayed(self):
        for provider, url in GUESTS.items():
            with self.subTest(provider=provider), patch.object(apply, "_folder", return_value=self.home / provider):
                def during_fill(values, file):
                    self.assertEqual(values, VALUES | {"location": "City"})
                    self.assertEqual(file["buffer"], self.cv.read_bytes())
                    row, = ledger.recent(apply._folder())
                    self.assertEqual((row["provider"], row["mode"], row["status"]), (provider, "auto", "unconfirmed"))

                self.form.fill_auto.side_effect = during_fill
                self.auto(url, expected=0)
                self.auto(url)
                self.open.assert_called_once_with(url, TITLE, description=BODY)
                self.open.reset_mock()
                self.assertEqual(ledger.recent(apply._folder())[0]["status"], "confirmed")
        self.form.fill.assert_not_called()

    def test_review_cancel_after_fill_retains_unconfirmed_attempt(self):
        answers = CONTACT + NAMES + "FILL paper-studio\nREVIEW\ncancel\n"
        self.command("apply", str(self.cv), WORK, answers=answers, expected=1)
        self.form.fill.assert_called_once()
        self.assertEqual(self.form.fill.call_args.args[0], VALUES)
        self.form.submit.assert_not_called()
        self.auto(WORK)
        self.open.assert_called_once_with(WORK, TITLE, description=BODY)
        row, = ledger.recent(apply._folder())
        self.assertEqual((row["company"], row["status"], row["mode"]), ("paperstudio", "unconfirmed", "review"))

    def test_review_submit_requires_exact_prompt_and_current_authorization(self):
        answers = CONTACT + NAMES + "FILL fictional\nREVIEW\nSUBMIT fictional abc\n"
        with patch.object(approval.secrets, "token_hex", return_value="abc"):
            self.command("apply", str(self.cv), GH, answers=answers, expected=0)
        self.form.fill.assert_called_once()
        self.form.submit.assert_called_once()
        self.assertEqual(ledger.recent(apply._folder())[0]["status"], "confirmed")

    def test_mixed_grant_keeps_lever_contacts_and_stops_at_uncertain_guest(self):
        answers = CONTACT + NAMES + "City\nAUTO 2 sample\n"
        lever = Mock()
        lever.snapshot.return_value = self.form.snapshot.return_value
        lever.submit.return_value = True
        with patch.object(apply, "_open_form", return_value=nullcontext(lever)):
            self.form.fill_auto.side_effect = ValueError
            self.auto(WORK, URL, expected=1, answers=answers)
            lever.fill_auto.assert_not_called()
            self.auto(ASH, URL, answers=answers, expected=1)
            self.form.fill_auto.side_effect = None
            other = GH.replace("fictional", "north")
            self.green["absolute_url"] = other
            self.auto(other, URL, answers=answers, expected=0)
            self.assertEqual(lever.fill_auto.call_args.args[0],
                             dict(name="Alex Example", email="alex@example.test", location="City"))

    def test_identity_contact_and_gate_failures_before_open(self):
        self.auto(WORK, answers=CONTACT + "Al\nExample\nCity\nAUTO 1 sample\n")
        self.green["absolute_url"] = GH.replace("fictional", "other")
        self.auto(GH)
        self.green["absolute_url"] = GH
        self.green["content"] = BODY + " Kubernetes is required."
        self.auto(GH)
        self.ash["jobUrl"] += "?different=1"
        self.auto(ASH)
        self.work["url"] = WORK.replace("paper-studio", "another")
        self.auto(WORK)
        self.open.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_greenhouse_standard_fields_and_optional_letter_keep_the_exact_snapshot(self):
        from test_provider import greenhouse

        questions = greenhouse()["questions"] + [dict(LETTER, required=False)]
        self.green.update(questions=questions)
        info = apply._target(GH, False)
        reviewed = apply._verified(info)
        questions[-2]["fields"].pop()
        self.assertNotEqual(apply._verified(info), reviewed)
        self.auto(GH, expected=0)
        self.open.assert_called_once_with(GH, TITLE, description=BODY,
                                          required_fields={"first_name", "last_name", "email", "resume"})
        self.form.submit.assert_called_once()

    def test_greenhouse_public_requirements_stop_guest_before_open_without_changing_api(self):
        info = apply._target(GH, False)
        for index, changes in enumerate((
            dict(questions=[LETTER]),
            dict(questions=[dict(label="Phone", required=True, fields=[dict(name="phone", type="input_text")])]),
            dict(questions=[CV, CV]),
            dict(questions=[dict(CV, label="I certify the information is correct", required=False)]),
            dict(questions=[dict(CV, description="By applying, you agree to the terms.")]),
            dict(questions=[dict(CV, fields=CV["fields"] + [dict(name="sample", type="input_file")])]),
            dict(questions=[dict(CV, required="false")]),
            dict(questions=[dict(label="Portfolio", required=True, fields=[dict(name="url", type="input_text")])]),
            dict(location_questions=[dict(CV, label="Eligible to work in this country?")]),
            dict(compliance=[dict(questions=[dict(CV, label="I agree")])]),
            dict(data_compliance=[dict(requires_processing_consent=True)]),
            dict(demographic_questions=dict(questions=[dict(CV, label="Demographic survey")])),
        )):
            with self.subTest(changes=changes), patch.dict(self.green, changes), \
                    patch.object(apply, "_folder", return_value=self.home / str(index)):
                self.open.reset_mock()
                self.assertEqual(apply._verified(info, employer_api=True).url, GH)
                self.auto(GH)
                self.command("apply", str(self.cv), GH, answers=CONTACT + NAMES + "FILL fictional\n")
                self.open.assert_not_called()
                self.assertEqual(ledger.recent(apply._folder()), [])

    def test_greenhouse_changes_before_fill_and_after_fill_are_bound_to_review(self):
        for stage in ("before", "after"):
            for change in ("required", "letter", "consent"):
                with self.subTest(stage=stage, change=change), patch.object(
                        apply, "_folder", return_value=self.home / (stage + change)):
                    self.green["questions"] = [dict(CV)]
                    self.green.pop("data_compliance", None)

                    def mutate():
                        if change == "required":
                            self.green["questions"][0]["required"] = False
                        elif change == "letter":
                            self.green["questions"].append(LETTER)
                        else:
                            self.green["data_compliance"] = [dict(requires_retention_consent=True)]

                    def launch(*args, **kwargs):
                        if stage == "before":
                            mutate()
                        return nullcontext(self.form)

                    self.open.side_effect = launch
                    self.form.fill_auto.side_effect = lambda *_: mutate()
                    self.auto(GH, expected=2 if stage == "before" else 1)
                    self.open.assert_called_once_with(GH, TITLE, description=BODY, required_fields={"resume"})
                    self.open.reset_mock()
                    self.form.submit.assert_not_called()
                    self.assertEqual([row["status"] for row in ledger.recent(apply._folder())],
                                     [] if stage == "before" else ["unconfirmed"])
                    self.assertEqual(self.form.fill_auto.called, stage == "after")
                    self.form.reset_mock()

    def email_plan(self, provider, company, *, forms=False):
        import test_mailapply as mail

        self.cv.write_bytes(mail.document())
        config = self.home / "plan.json"
        plan = dict(mail=mail.MAIL, tracks=[dict(mail.TRACK, cv=self.cv.name)],
                    email_applications=[dict(mail.RULE, provider=provider, company=company)])
        if forms:
            plan.update(apply=True, platforms=[provider])
        config.write_text(json.dumps(plan), encoding="utf8")
        with patch.object(approval, "_ask", return_value=True):
            self.command("autopilot", "setup", "--plan", str(config),
                         answers=CONTACT + NAMES + "City\n" if forms else "", expected=0)

    def test_greenhouse_verified_email_held_for_published_letter_without_form_fallback(self):
        import test_mailapply as mail

        self.email_plan("greenhouse", "fictional", forms=True)
        self.green.update(content=BODY + mail.INVITE, questions=[CV, LETTER])
        with patch("jobbird.webindex.lookup", return_value=[dict(url=GH, title=TITLE)]), \
                patch("jobbird.webindex.lookup_provider", return_value=[]), \
                patch.object(hunt, "_verify", side_effect=self.fake_crawl), \
                patch("jobbird.delivery.email_application") as deliver:
            row, = pilot.once()["jobs"]
        self.assertEqual(row["status"], "held")
        self.assertIn(call("boards-api.greenhouse.io", "/v1/boards/fictional/jobs/123?questions=true"),
                      self.fetch.call_args_list)
        deliver.assert_not_called()
        self.open.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])

    def test_form_mutation_or_receipt_failure_stops_batch_and_blocks_retry(self):
        for failure in ("mutation", "receipt", "interrupt", "posting"):
            with self.subTest(failure=failure), patch.object(apply, "_folder", return_value=self.home / failure):
                snapshot = self.form.snapshot.return_value
                self.form.snapshot.side_effect = [snapshot, dict(snapshot, fields=["other"])] if failure == "mutation" else None
                self.form.submit.side_effect = [1] if failure == "receipt" else [True]
                self.form.fill_auto.side_effect = (KeyboardInterrupt if failure == "interrupt" else
                    lambda *a: self.green.update(location={"name": "Other"}) if failure == "posting" else None)
                self.auto(GH, ASH, expected=1, answers=CONTACT + NAMES + "City\nAUTO 2 sample\n")
                self.auto(GH)
                self.open.assert_called_once_with(GH, TITLE, description=BODY)
                self.open.reset_mock()
                self.assertEqual(self.form.submit.called, failure == "receipt")
                self.form.submit.reset_mock()
                self.assertEqual(ledger.recent(apply._folder())[0]["status"], "unconfirmed")

    def test_missing_reservation_after_fill_never_clicks(self):
        def interrupt_history(*_):
            path = apply._folder() / "ledger.sqlite3"
            path.rename(path.with_name("saved.sqlite3"))

        self.form.fill_auto.side_effect = interrupt_history
        self.auto(GH, expected=1)
        self.form.submit.assert_not_called()

    def test_guest_grant_cannot_authorize_employer_api(self):
        file = dict(name=self.cv.name, buffer=self.cv.read_bytes(), mimeType=apply._TYPES[".docx"])
        grant = approval._Run([(GH, TITLE)], VALUES, file, 7, None, guest=True)
        with patch("sys.stdin", Terminal()):
            approval.run(slug="fictional", title=TITLE, url=GH, contacts=VALUES, attachment=file,
                         open_form=self.open, recheck=lambda: True, history_dir=apply._folder(),
                         grant=grant, employer_api=True)
        self.open.assert_not_called()

    def test_setup_allowlist_pinned_names_and_confirmation_per_destination(self):
        with patch.object(approval, "_ask", return_value=True) as ask:
            self.setup_plan("greenhouse", "workable")
            plan = json.loads(plans.current()[1])
            self.assertEqual(plan["platforms"], ["greenhouse", "workable"])
            self.assertEqual(plan["tracks"][0]["contacts"], VALUES | {"location": "City"})
            self.assertEqual([c.args[1].rsplit(" ", 1)[0] for c in ask.call_args_list],
                             ["APPLY", "APPLY GREENHOUSE", "APPLY WORKABLE", "ENABLE"])
            ask.side_effect = [True, False]
            self.setup_plan("workday", expected=2)
            self.assertEqual(json.loads(plans.current()[1]), plan)

    def test_json_platforms_require_explicit_apply_and_valid_choices(self):
        config = self.home / "plan.json"
        track = {"cv": self.cv.name, "location": "Remote"}
        with patch.object(approval, "_ask", return_value=True) as ask:
            for values in ([], ["lever", "lever"], ["linkedin"], "ashby", None, [True], [["lever"]]):
                config.write_text(json.dumps(dict(tracks=[track], apply=True, platforms=values)), encoding="utf8")
                self.command("autopilot", "setup", "--plan", str(config))
            self.command("autopilot", "setup", str(self.cv), "--platform", "workday")
            ask.assert_not_called()
            config.write_text(json.dumps(dict(tracks=[track], apply=True, platforms=["ashby"])), encoding="utf8")
            self.command("autopilot", "setup", "--plan", str(config), answers=CONTACT + NAMES + "\n", expected=0)
            self.assertEqual(json.loads(plans.current()[1])["platforms"], ["ashby"])

    def test_recurring_uses_workable_url_slug_and_rechecks_revocation_before_click(self):
        with patch.object(approval, "_ask", return_value=True):
            self.setup_plan("workable")
        self.form.fill_auto.side_effect = lambda *_: plans.stop()
        hit = dict(url=WORK, title=TITLE, snippet=BODY)
        with patch("jobbird.webindex.lookup", return_value=[hit]), patch("jobbird.webindex.lookup_provider", return_value=[]), \
                patch.object(hunt, "_verify", side_effect=self.fake_crawl):
            report = pilot.once()
        row, = report["jobs"]
        self.assertEqual((row["company"], row["status"]), ("Paper Studio Inc.", "uncertain"))
        self.open.assert_called_once_with(WORK, TITLE, headless=True, description=BODY)
        self.form.submit.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder())[0]["status"], "unconfirmed")

    @staticmethod
    async def fake_crawl(queue):
        for provider, slug, wanted in queue.values():
            for link, job in hunt._matches(provider, slug, wanted).items():
                wanted[link].update(job, status="open")
        return {"checked": len(queue), "verified": len(queue), "failed": 0}

    def test_recurring_enrollment_exact_scope_and_legacy_default(self):
        hits = [dict(url=url, title=TITLE, snippet=BODY) for url in (WD, WORK, GH, URL)]
        with patch.object(approval, "_ask", return_value=True), patch("jobbird.webindex.lookup", return_value=hits), \
                patch("jobbird.webindex.lookup_provider", return_value=[]), patch.object(hunt, "_verify", side_effect=self.fake_crawl):
            for provider in ("", "workday", "greenhouse", "workable"):
                with self.subTest(provider=provider), patch.object(Path, "home", return_value=self.home / (provider or "old")):
                    Path.home().mkdir()
                    self.setup_plan(*([provider] if provider else []))
                    with patch("jobbird.engine.submit", return_value=("submitted", "Receipt.")) as submit:
                        report = pilot.once()
                    self.assertEqual([j["url"] for j in report["jobs"] if j["status"] == "submitted"],
                                     [GUESTS[provider] if provider else URL])
                    submit.assert_called_once()
                    self.assertEqual(self.http.called, provider == "workday")
                    self.http.reset_mock()

    def test_workday_public_lookup_rejects_noncanonical_redirects_ambiguous_and_expired(self):
        for bad in (WD + "?source=x", WD + "#a", WD + "/apply", WD.replace(".wd1", ""),
                    WD.replace(".wd1", ".wd1.extra"), WD.replace("City", "%2e%2e"),
                    WD.replace("/Careers/", "/wday/cxs/"), WD.replace("R-123", "other")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                apply._target(bad, False)
        self.http.assert_not_called()
        info = apply._target(WD, False)
        for data, code in [(html(LD), 302), (html(LD) * 2, 200), (html(dict(LD, url=WORK)), 200),
                           (html(dict(LD, identifier={"value": "R-999"})), 200),
                           (html(dict(LD, validThrough="2001-01-01")), 200), ("x" * 2100000, 200),
                           (html(dict(LD, **{"@context": "other"})), 200)]:
            self.response.side_effect = [Reply(data, code)]
            with self.subTest(code=code), self.assertRaises((boards.BoardError, ValueError)):
                apply._verified(info)
        self.response.side_effect = [Reply(html(LD))]
        self.assertEqual(apply._verified(info), boards.Posting(TITLE, "Remote", WD, BODY, "r-123"))
        self.http.assert_called_with("museum.wd1.myworkdayjobs.com", timeout=8)
        self.assertEqual(self.http.return_value.request.call_args.args, ("GET", WD.split(".com")[1]))

    def test_scout_explicit_workday_only_and_no_reads_from_ordinary_discovery(self):
        hit = dict(url=WD, title="Index title", snippet="Unverified")
        hunt.report(TEXT, hits={"workday": [hit]}, crawl=True)
        review.inspect_job(WD)
        self.http.assert_not_called()
        with patch("jobbird.webindex.lookup", return_value=[hit]), patch("jobbird.webindex.lookup_provider", return_value=[]):
            for reply in ("", "yes", "VERIFY WORKDAY museum stale", "VERIFY WORKDAY other sample"):
                self.auto("--scout", answers=reply + "\n")
                self.http.assert_not_called()
            self.auto("--scout", expected=0,
                      answers="VERIFY WORKDAY museum sample\n" + CONTACT + NAMES + "City\nAUTO 1 sample\n")
        self.assertIn(WD, self.out.getvalue().split("VERIFY WORKDAY museum sample")[0])
        self.open.assert_called_once_with(WD, TITLE, description=BODY)

    def test_scout_never_promotes_unapproved_workday_rows_to_followup_reads(self):
        result = dict(errors=[], jobs=[dict(provider="workday", url=WD, decision=dict(
            status="open", fit="strong", constraints="clear", route="form"))])
        with patch.object(hunt, "report", return_value=result):
            self.auto("--scout", answers="")
        self.http.assert_not_called()
        self.open.assert_not_called()

    def test_workday_email_read_scope_filters_before_budget_and_keeps_form_opt_in(self):
        tenants = ["other", "muse-um", "museum2", "museum"]
        urls = [WD.replace("museum", tenant) for tenant in tenants]
        hits = [dict(url=url, title=TITLE) for url in urls]
        for forms in (False, True):
            with self.subTest(forms=forms), patch.object(Path, "home", return_value=self.home / str(forms)), \
                    patch("jobbird.webindex.lookup", return_value=hits), \
                    patch("jobbird.webindex.lookup_provider", return_value=[]), \
                    patch("jobbird.workday._read", side_effect=boards.BoardError("Unavailable")) as read, \
                    patch("jobbird.delivery.email_application") as deliver:
                Path.home().mkdir()
                self.email_plan("workday", "museum", forms=forms)
                pilot.once()
                self.assertEqual(read.call_args_list, [call(url) for url in (urls[:3] if forms else [WD])])
                deliver.assert_not_called()
                self.open.assert_not_called()

    def test_workday_geographic_restrictions_never_become_unrestricted_remote(self):
        country = {"@type": "Country", "name": "Canada"}
        for restriction in (country, [country], "Canada", {"@type": "Country"}, None):
            with self.subTest(restriction=restriction):
                self.response.side_effect = [Reply(html(dict(LD, applicantLocationRequirements=restriction)))]
                with self.assertRaises(boards.BoardError):
                    apply._verified(apply._target(WD, False))

    def test_workday_expanded_prefixed_and_aliased_location_rules_stay_manual(self):
        country = {"@type": "Country", "name": "Canada"}
        term = "applicantLocationRequirements"
        alias = {"eligible": "https://schema.org/" + term}
        for extra in ({"https://schema.org/" + term: country}, {"http://schema.org/" + term: [country]},
                      {"schema:" + term: country}, {"s:" + term: country},
                      {"@context": alias, "eligible": country},
                      {"@context": ["https://schema.org", alias], "eligible": country},
                      {"@nest": {"@context": alias, "eligible": country}}):
            with self.subTest(extra=extra):
                self.response.side_effect = [Reply(html(LD | extra))]
                with self.assertRaises(boards.BoardError):
                    apply._verified(apply._target(WD, False))

    def test_workday_linked_and_nested_location_rules_stay_manual(self):
        job = LD | {"@id": WD}
        term = "https://schema.org/applicantLocationRequirements"
        rule = {term: {"@type": "Country", "name": "Canada"}}
        linked = {"@id": WD, **rule}
        cases = {
            "sibling": html([job, linked]),
            "separate scripts": html(job) + html(linked),
            "included": html(job | {"@included": [linked]}),
            "nested restriction": html(dict(LD, hiringOrganization={"details": [rule]})),
            "nested alias": html(dict(LD, details={"@context": {"eligible": term}, "eligible": "Canada"})),
            "nested context": html(dict(LD, details={"@context": "https://example.test/context"})),
            "nested graph": html(dict(LD, details={"@graph": []})),
            "nested include": html(dict(LD, details={"@included": []})),
            "nested nest": html(dict(LD, details={"@nest": {}})),
            "linked node": html(dict(LD, details={"@id": WD})),
            "nested posting": html(dict(LD, details=[LD])),
            "extra node": html([LD, {"@type": "Thing"}]),
            "extra script": html(LD) + html({"@type": "Thing"}),
        }
        for case, page in cases.items():
            with self.subTest(case=case), self.assertRaises(boards.BoardError):
                self.response.side_effect = [Reply(page)]
                apply._verified(apply._target(WD, False))

    def test_workday_ambiguous_json_ld_scripts_cannot_hide_restrictions(self):
        restricted = html({"@id": WD, "applicantLocationRequirements": "Canada"})
        for kind in ("application/ld+json; charset=utf-8", " application/ld+json ",
                     "text/ld+json", 'application/ld+json" type="text/plain'):
            with self.subTest(kind=kind), self.assertRaises(boards.BoardError):
                self.response.side_effect = [Reply(html(LD) + restricted.replace("application/ld+json", kind))]
                apply._verified(apply._target(WD, False))
        self.response.side_effect = [Reply('<script type="application/json">{}</script>' + html([LD]))]
        self.assertEqual(apply._verified(apply._target(WD, False)), boards.Posting(TITLE, "Remote", WD, BODY, "r-123"))

    def test_workday_new_remote_restriction_after_fill_prevents_dispatch(self):
        restricted = dict(LD, applicantLocationRequirements={"@type": "Country", "name": "Canada"})
        self.response.side_effect = [Reply(html(LD)), Reply(html(LD)), Reply(html(restricted))]
        self.auto(WD, expected=1)
        self.form.fill_auto.assert_called_once()
        self.form.submit.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder())[0]["status"], "unconfirmed")

    def test_recurring_guest_receipts_and_literal_authorization(self):
        with patch.object(approval, "_ask", return_value=True), patch("jobbird.webindex.lookup_provider", return_value=[]), \
                patch.object(hunt, "_verify", side_effect=self.fake_crawl):
            for provider, url in GUESTS.items():
                with self.subTest(provider=provider), patch.object(Path, "home", return_value=self.home / provider), \
                        patch("jobbird.webindex.lookup", return_value=[dict(url=url, title=TITLE)]):
                    Path.home().mkdir()
                    self.setup_plan(provider)
                    report = pilot.once()
                    self.assertEqual([(r["url"], r["status"]) for r in report["jobs"]], [(url, "submitted")])
                    self.open.assert_called_once_with(url, TITLE, headless=True, description=BODY)
                    self.open.reset_mock()
                    self.assertEqual(ledger.recent(apply._folder())[0]["status"], "confirmed")

    def test_tenant_specific_pacing_and_no_expansion_of_outreach_or_old_grants(self):
        folder = self.home / "pacing"
        engine.initialize(folder)
        with self.assertRaises(engine.Blocked):
            engine.reserve(folder, "application", WD, "museum")
        with self.assertRaises(engine.Blocked):
            engine.reserve(folder, "outreach", WD, "museum", platforms=["workday"], recipient="x@example.test")
        with patch("time.time", return_value=2_000_000_000) as clock:
            def reserve(url, company):
                return engine.reserve(folder, "application", url, company, platforms=["workday"])

            engine.finish(folder, reserve(WD, "museum"), "uncertain")
            clock.return_value += 400 * 86400
            with self.assertRaises(engine.Blocked):
                reserve(WD.replace("City", "Other"), "museum")
            engine.finish(folder, reserve(WD.replace("museum", "paper"), "paper"), "submitted")
