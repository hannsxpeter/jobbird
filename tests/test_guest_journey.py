"""Fictional local plan through provider verification, Chromium and the ledger."""

from contextlib import ExitStack
from importlib.util import find_spec
import json
import sys
import unittest
from unittest.mock import patch

from jobbird import apply, approval, ledger, pilot
import test_engine
import test_guestflow as flow
import test_hosted as pages
from test_provider import greenhouse


@unittest.skipUnless(find_spec("playwright") and find_spec("crawlee"), "Install apply and crawl extras")  # check-tests: allow full CI installs both extras
class GuestJourney(unittest.TestCase):
    def test_greenhouse_name_mismatch_stops_before_reservation_or_fill(self):
        browser = test_engine.BrowserTests()
        self.addCleanup(browser.doCleanups)
        browser.setUp()
        site = flow.GuestFlow()
        self.addCleanup(site.doCleanups)
        site.setUp()
        self.enterContext(patch.dict(sys.modules, {"jobbird.hosted": pages.hosted}))
        self.enterContext(patch.object(approval, "_ask", return_value=True))
        self.enterContext(patch("jobbird.webindex.lookup", return_value=[dict(url=flow.GH, title=flow.TITLE)]))
        self.enterContext(patch("jobbird.webindex.lookup_provider", return_value=[]))
        full = dict(label="Full name", required=True, fields=[dict(name="name", type="input_text")])
        for mode in ("review", "automatic", "recurring"):
            with self.subTest(mode=mode), patch.object(apply, "_folder", return_value=site.home / mode), \
                    patch.object(ledger, "reserve", wraps=ledger.reserve) as reserve, \
                    patch.object(pages.hosted.HostedForm, "fill", side_effect=AssertionError("Unexpected fill")) as fill:
                browser.requests.clear()
                site.green["questions"] = [full] if mode == "automatic" else greenhouse()["questions"]
                names = pages.SPLIT if mode == "automatic" else pages.FULL
                browser.html = pages.rendered(pages.GREENHOUSE, fields=names + pages.FIELDS).replace(
                    pages.TITLE, flow.TITLE)
                if mode == "recurring":
                    site.setup_plan("greenhouse")
                    row, = pilot.once()["jobs"]
                    self.assertEqual(row["status"], "held")
                elif mode == "automatic":
                    site.auto(flow.GH)
                else:
                    site.command("apply", str(site.cv), flow.GH, answers=flow.CONTACT + flow.NAMES)
                self.assertEqual(browser.requests, [("GET", flow.GH, None)])
                reserve.assert_not_called()
                fill.assert_not_called()
                self.assertEqual(ledger.recent(apply._folder()), [])

    def test_authorized_guest_passes_use_the_pinned_cv_once(self):
        for provider, url in flow.GUESTS.items():
            with self.subTest(provider=provider), ExitStack() as stack:
                browser = test_engine.BrowserTests()
                stack.callback(browser.doCleanups)
                browser.setUp()
                site = flow.GuestFlow()
                stack.callback(site.doCleanups)
                site.setUp()
                if provider == "greenhouse":
                    site.green["questions"] = greenhouse()["questions"]
                stack.enter_context(patch.dict(sys.modules, {"jobbird.hosted": pages.hosted}))
                stack.enter_context(patch.object(approval, "_ask", side_effect=lambda prompt, token:
                                             token.split()[0] in ("APPLY", "ENABLE")))
                hit = dict(url=url, title=flow.TITLE, snippet=flow.BODY)
                stack.enter_context(patch("jobbird.webindex.lookup", return_value=[hit]))
                stack.enter_context(patch("jobbird.webindex.lookup_provider", return_value=[]))
                sample = getattr(pages, provider.upper())
                target = pages.TARGETS[sample].replace(sample, url)
                posting = f'<section class="job__description"><p>{flow.BODY}</p></section>'
                browser.html = (pages.rendered(sample).replace(pages.TITLE, flow.TITLE)
                                .replace("<main>", posting + "<main>"))
                site.setup_plan(provider)
                self.assertEqual(browser.requests, [])
                report = pilot.once()
                self.assertEqual(report["errors"], [])
                profile = json.loads(next(site.home.rglob("dna.json")).read_text(encoding="utf-8"))
                self.assertEqual(report["research"], {"past": "local-only", "prospective": "local-only"})
                self.assertEqual([note["url"] for note in profile["prospective"]["jobs"]], [url])
                row, = report["jobs"]
                self.assertEqual((row["url"], row["status"]), (url, "submitted"), row["reason"])
                self.assertEqual([req[:2] for req in browser.requests], [("GET", target), ("POST", target)])
                self.assertIn(site.cv.read_bytes(), browser.requests[-1][2])
                record, = ledger.recent(apply._folder())
                self.assertEqual((record["provider"], record["status"]), (provider, "confirmed"))
                with patch("time.time", return_value=report["next_check"] + 1):
                    held, = pilot.once()["jobs"]
                self.assertEqual(held["status"], "held")
                self.assertEqual([req[:2] for req in browser.requests], [("GET", target), ("POST", target)])


@unittest.skipUnless(find_spec("crawlee"), "Install crawl extra")  # check-tests: allow full CI installs Crawlee
class EmailJourney(unittest.TestCase):
    def test_verified_email_instructions_override_the_browser_once(self):
        from pathlib import Path
        from jobbird import delivery
        import test_mailapply as mail

        site = flow.GuestFlow()
        self.addCleanup(site.doCleanups)
        site.setUp()
        site.cv.write_bytes(mail.document())
        site.green["content"] = flow.BODY + mail.INVITE
        hit = dict(url=flow.GH, title=flow.TITLE, snippet="Use the form instead.")
        self.enterContext(patch("jobbird.webindex.lookup", return_value=[hit]))
        self.enterContext(patch("jobbird.webindex.lookup_provider", return_value=[]))
        self.enterContext(patch.object(approval, "_ask", return_value=True))
        self.enterContext(patch("jobbird.engine.submit", side_effect=AssertionError("Unexpected form")))
        rule = dict(mail.RULE, provider="greenhouse", company="fictional")
        plan = dict(apply=True, platforms=["greenhouse"], mail=mail.MAIL,
                    tracks=[dict(mail.TRACK, cv=site.cv.name)], email_applications=[rule])
        config = site.home / "plan.json"
        config.write_text(json.dumps(plan), encoding="utf-8")
        site.command("autopilot", "setup", "--plan", str(config),
                     answers=flow.CONTACT + flow.NAMES + "City\n", expected=0)
        sent = []

        def exchange(argv, payload, env):
            fields = json.loads(payload)
            sent.append((fields["recipient_email"], Path(fields["attachment"]).read_bytes()))
            return json.dumps(dict(successful=True, data=dict(id="message", labelIds=["SENT"])))

        self.enterContext(patch.object(delivery.shutil, "which", return_value=str(site.home / "composio")))
        self.enterContext(patch.object(delivery, "_exchange", side_effect=exchange))
        report = pilot.once()
        row, = report["jobs"]
        self.assertEqual(row["status"], "sent", row)
        self.assertIn("CV", row["approach"])
        with patch("time.time", return_value=report["next_check"] + 1):
            repeat, = pilot.once()["jobs"]
        self.assertEqual(repeat["status"], "held")
        self.assertEqual(sent, [(rule["to"], site.cv.read_bytes())])
        site.open.assert_not_called()
