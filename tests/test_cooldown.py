"""Fictional recurring applications through the guarded form and mail paths."""

import unittest
from unittest.mock import patch

from jobhawk import apply, approval, hunt, ledger, pilot
import test_guestflow as guest
import test_mailapply as mail


class CooldownTests(unittest.TestCase):
    def check_wait(self, start, days, url):
        other = url[:-1] + "1"
        end = start + days * 86400
        with patch("time.time", return_value=end - 1), self.assertRaisesRegex(ledger.Blocked, "cooldown"):
            ledger.check(apply._folder(), other)
        with patch("time.time", return_value=end):
            ledger.check(apply._folder(), other)
            with self.assertRaises(ledger.Blocked):
                ledger.check(apply._folder(), url)

    def test_guest_dispatch_uses_the_cv_cooldown(self):
        site = guest.GuestFlow()
        self.addCleanup(site.doCleanups)
        site.setUp()
        start = 1_800_000_000
        self.enterContext(patch("time.time", return_value=start))
        with patch.object(approval, "_ask", return_value=True):
            site.command("autopilot", "setup", str(site.cv), "--location", "Remote", "--apply",
                         "--platform", "ashby", "--cooldown-days", "1",
                         answers=guest.CONTACT + guest.NAMES + "City\n", expected=0)

        def submit(snapshot, *, still_authorized):
            with still_authorized.dispatch() as enabled:
                return enabled

        site.form.submit.side_effect = submit
        hit = dict(url=guest.ASH, title=guest.TITLE, snippet=guest.BODY)
        with patch("jobhawk.webindex.lookup", return_value=[hit]), \
                patch("jobhawk.webindex.lookup_provider", return_value=[]), \
                patch.object(hunt, "_verify", side_effect=site.fake_crawl):
            row, = pilot.once()["jobs"]
        self.assertEqual((row["url"], row["status"]), (guest.ASH, "submitted"), row["reason"])
        self.check_wait(start, 1, guest.ASH)

    def test_cv_email_uses_the_json_cooldown(self):
        site = mail.MailApply()
        self.addCleanup(site.doCleanups)
        site.setUp()
        self.assertEqual(site.enroll(mail.RULE, days=6), 0)
        report = pilot.once()
        site.check_sent(report, "gmail", "lever", mail.RULE)
        self.check_wait(site.start, 6, mail.URL)
