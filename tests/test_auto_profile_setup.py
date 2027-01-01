"""Fictional automatic profile enrollment with a local catalog double and intercepted mail."""

from argparse import Namespace
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import jobhawk
from jobhawk import apply, delivery, dna, engine, ledger, mailapply, pay, plans, shortlist
from test_mailapply import MAIL, NOTE, RULE, TITLE, URL, document, opening, posting


ANCHOR = "Systems Analyst"
GRANT = dict(version="profiles-v1", count=2, digest="a" * 64, families=[ANCHOR, TITLE])
SALARY = dict(currency="CAD", minimum=60000)
TOKEN = "{{cover_letter}}"


class AutoProfileSetup(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for name in ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen"):
            self.enterContext(patch(name, side_effect=AssertionError("Unexpected external call")))
        self.clock = self.enterContext(patch("time.time", return_value=1_800_000_000))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.object(apply, "_terminal", return_value=True))
        self.enterContext(patch.object(apply, "available", return_value=True))
        self.enterContext(patch.object(apply, "contacts", side_effect=lambda _: dict(
            name="Faye Example", email="faye@example.test")))
        self.enterContext(patch.object(apply, "_contact_field", return_value=""))
        self.enterContext(patch("jobhawk.hunt.find_spec", return_value=True))
        self.refresh = self.enterContext(patch("jobhawk.profiles.refresh"))
        self.ask = self.enterContext(patch.object(plans, "confirm"))
        self.offer = self.enterContext(patch.object(plans, "_offer", return_value=False))
        self.catalog = SimpleNamespace(grant=deepcopy(GRANT), profiles=(
            SimpleNamespace(key="P001", duties={("private", "evidence")}),
            SimpleNamespace(key="P002", duties={("hidden", "proof")})))
        self.load = Mock(return_value=self.catalog)
        self.enterContext(patch.object(jobhawk, "profile_library", SimpleNamespace(load=self.load), create=True))
        self.cv = self.home / "sample.docx"
        self.cv.write_bytes(document())
        self.track = dict(cv=self.cv.name, auto_profile=True, location="Remote")
        self.path = self.home / "settings.json"
        self.args = Namespace(cv=None, cv_path=self.cv, auto_profile=True, plan=None, provider=None,
                              title=None, apply=False, tailor=False, platform=None, location="Remote",
                              research=False, research_provider=None, prospect_board=[], cooldown_days=None)

    def setup(self, **options):
        return plans.setup(Namespace(**(vars(self.args) | options)))

    def enroll(self, **options):
        self.path.write_text(json.dumps(dict(tracks=[self.track]) | options), encoding="utf-8")
        return self.setup(plan=self.path, cv_path=None, auto_profile=False, location=None)

    def test_review_only_pins_public_grant_and_rotates_without_directory(self):
        source = self.home / "review.txt"
        source.write_text("Built SQL dashboards.", encoding="utf-8")
        self.assertEqual(self.setup(cv_path=source), 0)
        self.assertEqual(self.ask.call_args_list, [call("PROFILES"), call("ENABLE")])
        self.assertEqual(self.load.call_args_list, [call(), call(GRANT)])
        self.refresh.assert_not_called()
        self.assertEqual([p.name for p in plans.root().iterdir()], ["settings.sqlite3"])
        token, settings, *_ = plans.current()
        plan = json.loads(settings)
        self.assertFalse(plan["apply"])
        self.assertEqual(plan["tracks"], [dict(cv=plans._file(source)[0], title=ANCHOR, search=ANCHOR,
                                               location="Remote", letter=None, auto_profile=GRANT, queries=[])])
        disclosure = self.out.getvalue()
        for phrase in ("2 profiles", "rotat", "duties", "verified", "any approved family", ANCHOR, TITLE):
            self.assertIn(phrase.lower(), disclosure.lower())
        for private in ("P001", "evidence", "hidden", "Built SQL dashboards."):
            self.assertNotIn(private, disclosure + settings)
        for index in range(4):
            active, claimed, slot, due = plans.claim(token)
            self.assertEqual((active, claimed, slot), (token, plan, index))
            self.assertEqual(plans.claim(token), (token, plan, None, due))
            self.clock.return_value = due

    def test_apply_includes_tailoring_and_preserves_independent_consents(self):
        def split(contacts):
            contacts.update(first_name="Faye", last_name="Example")

        with patch.object(apply, "split_name", side_effect=split):
            self.assertEqual(self.setup(apply=True, platform=["workday"], provider=["himalayas"],
                                        cooldown_days=19), 0)
        prompts = [c.args[0] for c in self.ask.call_args_list]
        self.assertCountEqual(prompts, ["SEARCH", "PROFILES", "APPLY", "APPLY WORKDAY", "TAILOR", "ENABLE"])
        self.assertEqual(prompts[-1], "ENABLE")
        _, plan, slot, _ = plans.claim()
        self.assertEqual(slot, 0)
        self.assertEqual((plan["platforms"], plan["days"], plan["search_providers"]),
                         (["workday"], 19, ["himalayas"]))
        track, = plan["tracks"]
        self.assertEqual((track["tailor"], track["auto_profile"], track["location"]), ("dna-v1", GRANT, "Remote"))
        self.refresh.assert_not_called()

    def test_master_only_research_and_report_settings_survive(self):
        letter = self.home / "letter.txt"
        letter.write_text("Fictional saved letter.", encoding="utf-8")
        mail = dict(MAIL, report_to="report@example.test")
        sheet = dict(account="fictional_1", spreadsheet_id="a" * 32, tab="Results")
        self.offer.return_value = True
        self.assertEqual(self.enroll(tracks=[dict(self.track, salary=SALARY, letter=letter.name)],
                                     files=["xlsx"], mail=mail, sheet=sheet, research=True,
                                     search_providers=["boards"], fallback_boards=["lever:museum"],
                                     research_providers=["wikipedia"]), 0)
        _, plan, *_ = plans.claim()
        track, = plan["tracks"]
        queries = dna.queries(dna.build(plans.read_cv(track)[0], roles=[ANCHOR]))
        self.assertTrue(queries)
        self.assertEqual(track["queries"], queries)
        self.assertEqual(track["research_grant"], plans._past_grant(["wikipedia"], queries))
        self.assertEqual((track["letter"], track["salary"]), (plans._file(letter)[0], SALARY))
        self.assertEqual((plan["files"], plan["mail"], plan["sheet"], plan["fallback_boards"]),
                         (["xlsx"], mail, sheet, ["lever:museum"]))
        self.assertCountEqual(self.ask.call_args_list, [call(s) for s in ("SEARCH", "PROFILES", "EMAIL",
                                                                         "SHEET", "ENABLE")])
        self.offer.assert_called_once_with("RESEARCH")
        self.refresh.assert_not_called()

    def test_only_explicit_single_track_without_title_search_or_outreach_can_load(self):
        for value in (False, 1, "true", None, [], GRANT):
            with self.assertRaises(ValueError):
                self.enroll(tracks=[dict(self.track, auto_profile=value)])
        ordinary = dict(cv=self.cv.name, title=TITLE)
        for options in (dict(tracks=[ordinary, self.track]), dict(tracks=[self.track, ordinary]),
                        dict(tracks=[dict(self.track, title=None)]), dict(tracks=[dict(self.track, search=TITLE)]),
                        dict(tracks=[dict(self.track, title=ANCHOR)]),
                        dict(mail=MAIL, outreach=[dict(NOTE, title=ANCHOR)]),
                        dict(tracks=[ordinary], auto_profile=True)):
            with self.assertRaises(ValueError):
                self.enroll(**options)
        for options in (dict(title=TITLE), dict(title=""), dict(cv_path=None, plan=self.path, location=None)):
            with self.assertRaises(ValueError):
                self.setup(**options)
        self.load.assert_not_called()
        self.ask.assert_not_called()
        self.assertEqual(self.enroll(tracks=[ordinary]), 0)
        _, plan, *_ = plans.claim()
        self.assertNotIn("auto_profile", plan["tracks"][0])
        self.refresh.assert_called_once()
        self.load.assert_not_called()

    def test_declines_and_catalog_changes_cannot_replace_a_plan(self):
        self.assertEqual(self.setup(auto_profile=False), 0)
        before = plans.current()
        for declined in ("PROFILES", "APPLY", "TAILOR", "ENABLE"):
            def ask(action):
                if action == declined:
                    raise ValueError

            self.ask.side_effect = ask
            with self.assertRaises(ValueError):
                self.setup(apply=True)
            self.assertEqual(self.ask.call_args, call(declined))
            self.assertEqual(plans.current(), before)
        self.ask.side_effect = None
        self.load.side_effect = [self.catalog, ValueError("private source")]
        with self.assertRaises(ValueError) as error:
            self.setup()
        self.assertNotIn("private source", str(error.exception) + self.out.getvalue())
        self.assertEqual(self.load.call_args, call(GRANT))
        self.assertEqual(plans.current(), before)

    def test_forms_and_mail_require_a_docx_and_location(self):
        text = self.home / "cv.txt"
        text.write_text("Data Analyst", encoding="utf-8")
        for options in (dict(apply=True), dict(mail=MAIL, email_applications=[RULE])):
            with self.assertRaises(plans.TailoringRequiresDocx):
                self.enroll(tracks=[dict(self.track, cv=text.name)], **options)
            with self.assertRaises(ValueError):
                self.enroll(tracks=[dict(self.track, location="")], **options)
        with self.assertRaises(ValueError):
            self.enroll(tracks=[dict(self.track, tailor=True)])
        self.ask.assert_not_called()

    def refuse_claim(self, plan, slot=0):
        data = json.dumps(plan)
        nonce = "1" * 32
        token = nonce + "." + sha256((nonce + data).encode()).hexdigest()
        with plans._state() as db:
            db.execute("UPDATE plan SET token=?, settings=?, slot=?", (token, data, slot))
        before = plans.current()
        with self.assertRaises(ValueError):
            plans.claim()
        self.assertEqual(plans.current(), before)

    def test_signed_invalid_grants_and_routes_never_advance(self):
        self.assertEqual(self.enroll(apply=True), 0)
        plan = json.loads(plans.current()[1])
        track, = plan["tracks"]
        invalid = [None, False, True, {}, dict(GRANT, extra="text"), dict(GRANT, version="profiles-v2"),
                   dict(GRANT, digest="A" * 64), dict(GRANT, digest="b" * 63),
                   *(dict(GRANT, count=n) for n in (0, True, 513, 1.5, "1")),
                   *(dict(GRANT, families=f) for f in ([], ANCHOR, [ANCHOR, ANCHOR], [ANCHOR, {}],
                                                        [ANCHOR, "Private notes"], [TITLE, ANCHOR]))]
        for grant in invalid:
            self.refuse_claim(dict(plan, tracks=[dict(track, auto_profile=grant)]))
        for change in (dict(title=TITLE), dict(search=TITLE), dict(location=""), dict(tailor=True),
                       dict(tailor="dna-v2"), dict(cv=dict(track["cv"], path="other.pdf"))):
            self.refuse_claim(dict(plan, tracks=[track | change]))
        self.refuse_claim(dict(plan, tracks=[{k: v for k, v in track.items() if k != "tailor"}]))
        self.refuse_claim(dict(plan, tracks=[track, track]))
        self.refuse_claim(dict(plan, outreach=[dict(NOTE, title=ANCHOR)]))
        self.refuse_claim(dict(plan, auto_profile=GRANT))
        self.refuse_claim(plan, slot=-1)

    def test_due_claim_checks_the_pinned_corpus_before_advancing(self):
        self.assertEqual(self.enroll(), 0)
        before = plans.current()
        self.load.reset_mock()
        self.load.return_value = SimpleNamespace(grant=dict(GRANT, digest="b" * 64))
        with self.assertRaises(ValueError):
            plans.claim()
        self.load.assert_called_once_with(GRANT)
        self.assertEqual(plans.current(), before)
        self.load.return_value = self.catalog
        token, plan, slot, due = plans.claim()
        self.assertEqual(slot, 0)
        self.load.reset_mock()
        self.assertEqual(plans.claim(), (token, plan, None, due))
        self.load.assert_not_called()

    def test_invalid_stored_settings_fail_before_catalog_access(self):
        self.assertEqual(self.enroll(apply=True), 0)
        plan = json.loads(plans.current()[1])
        track, = plan["tracks"]
        self.load.reset_mock()
        for change in (dict(files=["unknown"]), dict(prospects={"scope": "unknown"}),
                       dict(tracks=[dict(track, contacts=None)]),
                       dict(research=True, tracks=[dict(track, queries=[{}])])):
            with self.subTest(field=next(iter(change))):
                self.refuse_claim(plan | change)
        self.load.assert_not_called()

    def test_exact_email_approvals_for_other_family_and_alias_only(self):
        second = dict(RULE, title="Senior Data Analyst", kind="cold", to="team@museum.test", body=TOKEN)
        self.assertEqual(self.enroll(mail=MAIL, email_applications=[RULE, second]), 0)
        self.assertCountEqual(self.ask.call_args_list, [call(s) for s in (
            "PROFILES", "EMAIL APPLICATION", "COLD EMAIL", "TAILOR", "ENABLE")])
        self.assertIn("Only a body of " + TOKEN, self.out.getvalue())
        _, plan, *_ = plans.claim()
        track, = plan["tracks"]
        self.assertEqual(track["tailor"], "dna-v1")
        self.assertEqual(plan["email_applications"], [RULE, second])
        self.assertNotIn("auto_profile", mailapply.report_track(track))
        for rule in (RULE, second):
            self.assertEqual(mailapply.for_track(plan, dict(track, title=rule["title"])),
                             {("lever", "museum"): rule})
        for title in (ANCHOR, TITLE.lower(), "Junior Data Analyst", "Teacher"):
            self.assertEqual(mailapply.for_track(plan, dict(track, title=title)), {})
        for change in (dict(title="Teacher"), dict(subject=TOKEN), dict(body="Pitch " + TOKEN)):
            self.refuse_claim(dict(plan, email_applications=[RULE | change]))

    def test_out_of_family_duplicate_and_unapproved_templates_fail_before_consent(self):
        for rules in ([dict(RULE, title="Teacher")], [dict(RULE, title="Unknown role")],
                      [dict(RULE, body="Pitch " + TOKEN)], [dict(RULE, subject=TOKEN)],
                      [RULE, dict(RULE, title=ANCHOR)], [RULE, dict(RULE, to="other@museum.test")]):
            with self.assertRaises(ValueError):
                self.enroll(mail=MAIL, email_applications=rules)
        self.ask.assert_not_called()

    def send_with_library_change_during_staging(self, source):
        self.assertEqual(self.enroll(tracks=[source], mail=MAIL, email_applications=[RULE]), 0)
        token, plan, _, due = plans.claim()
        track = dict(plan["tracks"][0], title=TITLE)
        text, attachment = plans.read_cv(track)
        row = opening()
        package = SimpleNamespace(description=row["description"], variant="original", text=text,
                                  attachment=attachment, ats={"status": "ready"}, suitability={"ready": True})
        folder = plans.root() / "pacing"
        ticket = engine.reserve(folder, "email_application", URL, "museum", recipient=RULE["to"], platforms=["lever"])
        staging = TemporaryDirectory(dir=self.home)
        self.addCleanup(staging.cleanup)
        path = Path(staging.name) / "CV.docx"
        checks = []

        def load(expected):
            staged = path.read_bytes() if path.exists() else None
            checks.append((expected, staged))
            if staged is not None:
                raise ValueError("Fictional library revoked")
            return self.catalog

        self.load.side_effect = load
        reentry = Mock(side_effect=AssertionError("Settings lock already held"))

        @contextmanager
        def pinned_guard():
            with plans.dispatch(token, plan, due) as enabled, patch.object(plans, "_state", reentry):
                if "auto_profile" in track:
                    plans._load_profile_grant(track["auto_profile"])
                yield enabled

        self.enterContext(patch.object(apply, "_verified", return_value=posting(row)))
        self.enterContext(patch.object(delivery, "TemporaryDirectory", return_value=staging))
        self.enterContext(patch("jobhawk.delivery.shutil.which", return_value=str(self.home / "composio")))
        receipt = json.dumps(dict(successful=True, data=dict(id="fictional", labelIds=["SENT"])))
        exchange = self.enterContext(patch.object(delivery, "_exchange", return_value=receipt))
        status, _ = mailapply.send(row, apply._target(URL, False), RULE, plan, track, text, attachment,
                                   active=lambda: plans.allowed(token, plan), guard=pinned_guard,
                                   folder=folder, ticket=ticket, due=due, package=package)
        reentry.assert_not_called()
        self.assertFalse(path.parent.exists())
        return status, exchange, checks

    def test_library_revoked_after_staging_holds_before_exchange(self):
        status, exchange, checks = self.send_with_library_change_during_staging(self.track)
        self.assertEqual(status, "held")
        exchange.assert_not_called()
        self.assertEqual(checks, [(GRANT, None), (GRANT, self.cv.read_bytes())])
        with self.assertRaises(ledger.Blocked):
            ledger.check(apply._folder(), URL)

    def test_fixed_track_never_reads_library_during_dispatch(self):
        source = dict(cv=self.cv.name, title=TITLE, location="Remote", tailor=True)
        status, exchange, checks = self.send_with_library_change_during_staging(source)
        self.assertEqual(status, "sent")
        exchange.assert_called_once()
        self.assertEqual(checks, [])
        self.load.assert_not_called()

    def test_dynamic_email_binds_exact_action_and_only_title_can_change(self):
        self.assertEqual(self.enroll(tracks=[dict(self.track, salary=SALARY)], mail=MAIL,
                                     email_applications=[RULE]), 0)
        token, plan, _, due = plans.claim()
        original = deepcopy(plan)
        track = dict(pay.without_salary(plan["tracks"][0]), title=TITLE)
        text, attachment = plans.read_cv(track)
        row = opening()
        job, = shortlist.rank(text, [row])
        status = dict(status="manual", ats=job["ats"])
        rules = mailapply.for_track(plan, track)
        self.assertEqual(mailapply.prepare(rules, track, [job], [status], [(row["description"], URL)]), {URL: RULE})
        folder = plans.root() / "pacing"
        ticket = engine.reserve(folder, "email_application", URL, "museum", recipient=RULE["to"], platforms=["lever"])
        package = SimpleNamespace(description=row["description"], variant="original", text=text,
                                  attachment=attachment, ats={"status": "ready"}, suitability={"ready": True})
        verify = self.enterContext(patch.object(apply, "_verified", return_value=posting(row)))

        def intercept(*args, guard, recheck):
            with guard() as enabled:
                return enabled and recheck()

        exchange = self.enterContext(patch.object(delivery, "email_application", side_effect=intercept))

        def send(candidate=track, action=RULE, packet=package):
            return mailapply.send(row, apply._target(URL, False), action, plan, candidate, text, attachment,
                                  active=lambda: plans.allowed(token, plan),
                                  guard=lambda: plans.dispatch(token, plan, due),
                                  folder=folder, ticket=ticket, due=due, package=packet)[0]

        for change in (dict(search=TITLE), dict(location="Other"), dict(title=ANCHOR), dict(tailor=True),
                       dict(auto_profile=dict(GRANT, digest="b" * 64)), dict(queries=["changed"]),
                       dict(auto_profile=dict(GRANT, count=2.0)),
                       dict(cv=dict(track["cv"], sha256="1" * 64)), dict(extra=True)):
            self.assertEqual(send(track | change), "held")
        for change in (dict(body=TOKEN), dict(subject="Other"), dict(to="other@museum.test"), dict(title=ANCHOR)):
            self.assertEqual(send(action=RULE | change), "held")
        self.assertEqual(send(packet=None), "held")
        verify.assert_not_called()
        exchange.assert_not_called()
        self.assertEqual(ledger.recent(apply._folder()), [])
        self.assertEqual(send(), "sent")
        self.assertEqual(exchange.call_args.args, (MAIL["account"], MAIL["service"], RULE["to"], RULE["subject"],
                                                    RULE["body"], attachment))
        self.assertEqual(plan, original)
        self.assertTrue(plans.allowed(token, plan))
