"""Fictional Hunter replies only. Never resolve or run a real CLI."""

from io import BytesIO, StringIO
import json
import os
import subprocess
import unittest
from unittest.mock import Mock, patch

from jobbird import hunter


EXE = os.path.abspath("fictional tools/composio")
ACCOUNT = "work_hunter-2"
DOMAIN = {"domain": "orchard.test"}
PERSON = dict(DOMAIN, first_name="Renée", last_name="D'Arcy")
ADDRESS = {"email": "renee.darcy@orchard.test"}
UPPER_ADDRESS = {"email": "RENEE.DARCY@orchard.test"}


def reply(data, **extra):
    return json.dumps({"success": True, "data": data, **extra}).encode()


class HunterTests(unittest.TestCase):
    def setUp(self):
        self.which = self.enterContext(patch("shutil.which", return_value=EXE))
        self.launch = self.enterContext(patch("subprocess.Popen"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected request")))
        self.enterContext(patch("secrets.token_hex", return_value="abc12345"))
        self.stdin = self.enterContext(patch("sys.stdin"))
        self.stdin.isatty.return_value = True
        self.stdout = self.enterContext(patch("sys.stdout", StringIO()))
        self.stderr = self.enterContext(patch("sys.stderr", StringIO()))
        self.stderr.isatty = Mock(return_value=True)

    def call(self, action, data, output, code=0):
        self.stdin.readline.return_value = f"HUNTER {action} abc12345\n"
        self.launch.reset_mock()
        self.child = Mock(stdout=BytesIO(output))
        self.child.stdin.write.side_effect = len
        self.child.wait.return_value = code
        self.launch.return_value = self.child
        return hunter.lookup(action, data, account=ACCOUNT)

    def test_preview_and_examples_are_offline(self):
        expected = {"find": "inferred", "verify": "valid", "pattern": "pattern", "count": "count"}
        self.assertEqual(hunter.DEMO.keys(), expected.keys())
        for action, status in expected.items():
            with self.subTest(action=action):
                data = hunter.DEMO[action].copy()
                preview = hunter.preview(action, data)
                self.assertEqual(preview["status"], "preview")
                self.assertEqual(preview["request"], dict(data, limit=1) if action == "pattern" else data)
                self.assertIn("No request sent", hunter.render(preview))
                demo = hunter.example(action)
                self.assertTrue(demo["sample"])
                self.assertEqual(demo["status"], status)
                if action == "find":
                    self.assertEqual(demo["provenance"], "inferred")
                self.assertIn("Fictional", hunter.render(demo))
                for report in (preview, demo):
                    self.assertEqual((report["mode"], report["action"], report["errors"]), ("hunter", action, []))
                    self.assertIn(report["next_step"], hunter.render(report))
        for action in (None, [], "bulk", "find\n"):
            with self.assertRaises(ValueError):
                hunter.example(action)
        self.which.assert_not_called()
        self.launch.assert_not_called()
        self.stdin.readline.assert_not_called()
        self.assertEqual(self.stderr.getvalue() + self.stdout.getvalue(), "")

    def test_invalid_requests_rejected_before_disclosure(self):
        invalid = [("find", None), ("find", [PERSON]), ("find", DOMAIN), ("verify", PERSON),
                   ("find", dict(PERSON, api_key="private")), ("verify", dict(ADDRESS, guess=True)),
                   ("pattern", dict(DOMAIN, limit=1)), ("count", dict(DOMAIN, type="personal")),
                   ("count", {}), ("find\n", PERSON), ([], DOMAIN), ("bulk", DOMAIN)]
        for domain in (None, [], "", "a", "127.0.0.1", "a.b", "a.local", "a.internal", "a..test",
                       "https://private.test", "a.test:123", "x@a.test", "a.test/path", "a.test.",
                       "-a.test", "a-.test", "a_test.org", "a.123", "a.test\n", "A.Kom", "a.\x1btest",
                       "x" * 64 + ".test", "a." * 128 + "test", "GMAIL.COM", "sub.outlook.com"):
            for action in ("find", "count", "pattern"):
                invalid.append((action, dict(PERSON if action == "find" else DOMAIN, domain=domain)))
        for name in (0, [], "", " ", " Ana", "Ana ", "A  B", "'A", "A--B", "A1", "A\nB", "A\x1bB",
                     "A\u202eB", "A\u200bB", "A;B", "a@example.test", "a" * 81, "$(private)", "a/b"):
            for key in ("first_name", "last_name"):
                invalid.append(("find", {**PERSON, key: name}))
        for email in (None, [ADDRESS], "a", " mail@orchard.test", "a@b", "a@127.0.0.1", "a@Gmail.com",
                      "a@b.test,c@b.test", ".a@b.test", "a.@b.test", "a..b@c.test", "a@@b.test", "a@b.test\n",
                      "a" * 65 + "@b.test", "K@b.test", "a\x00b@c.test", "$(private)@b.test"):
            invalid.append(("verify", {"email": email}))
        for action, data in invalid:
            for run in (hunter.preview, lambda a, d: hunter.lookup(a, d, account=ACCOUNT)):
                with self.subTest(action=action, data=data), self.assertRaisesRegex(ValueError, "^Invalid Hunter request"):
                    run(action, data)
        self.which.assert_not_called()
        self.launch.assert_not_called()
        self.stdin.readline.assert_not_called()
        self.assertEqual(self.stderr.getvalue(), "")

    def test_only_named_accounts_and_visible_interactive_consent(self):
        for alias in (None, [], "", "instant_account", "INSTANT_ACCOUNT", " --help", "-x", "a b",
                      "alias\n", "alias\x1b", "foo/bar", "a@b.test", "foo;private", "x" * 65):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                hunter.lookup("count", DOMAIN, account=alias)
        for stdin, stderr in ((False, False), (False, True), (True, False)):
            self.stdin.isatty.return_value = stdin
            self.stderr.isatty.return_value = stderr
            with self.subTest(stdin=stdin, stderr=stderr), self.assertRaisesRegex(ValueError, "terminal"):
                hunter.lookup("count", DOMAIN, account=ACCOUNT)
        self.which.assert_not_called()
        self.launch.assert_not_called()
        self.stdin.readline.assert_not_called()
        self.assertEqual(self.stderr.getvalue(), "")

    def test_unavailable_or_unsafe_executable(self):
        for exe in (None, EXE + ".cMd", EXE + ".bat", "./composio"):
            self.which.return_value = exe
            with self.subTest(exe=exe), self.assertRaisesRegex(ValueError, "unavailable"):
                hunter.lookup("count", DOMAIN, account=ACCOUNT)
        self.which.side_effect = OSError("private")
        with self.assertRaisesRegex(ValueError, "^Composio CLI unavailable"):
            hunter.lookup("count", DOMAIN, account=ACCOUNT)
        self.stdin.readline.assert_not_called()
        self.launch.assert_not_called()

    def test_confirmation_requires_exact_action_nonce_and_enter_each_time(self):
        for answer in ("", "\n", "yes\n", "HUNTER find abc12345\n", "HUNTER verify abc12345",
                       "HUNTER verify abc12345 \n", "HUNTER verify stale\n", "HUNTER verify abc12345more\n"):
            self.stdin.readline.return_value = answer
            with self.subTest(answer=answer), self.assertRaisesRegex(ValueError, "cancelled"):
                hunter.lookup("verify", ADDRESS, account=ACCOUNT)
        self.stdin.readline.side_effect = KeyboardInterrupt
        with self.assertRaisesRegex(ValueError, "cancelled"):
            hunter.lookup("verify", ADDRESS, account=ACCOUNT)
        self.launch.assert_not_called()
        self.assertEqual(self.stdout.getvalue(), "")
        prompt = self.stderr.getvalue()
        for phrase in ("HUNTER verify abc12345", ACCOUNT, ADDRESS["email"], "Hunter via Composio",
                       "credits", "save", "update", "leads", "cancel unsent sequence messages"):
            self.assertIn(phrase, prompt)

    def test_confirmed_snapshot_is_the_only_request_even_if_input_changes(self):
        data = dict(PERSON, domain="ORCHARD.TEST", first_name="Rene\u0301e")

        def approve(size):
            self.assertIn(json.dumps(PERSON), self.stderr.getvalue())
            data.update(domain="different.test", private="private")
            return "HUNTER find abc12345\n"

        self.stdin.readline.side_effect = approve
        result = self.call("find", data, reply(ADDRESS))
        self.assertEqual(result["email"], ADDRESS["email"])
        self.assertEqual(json.loads(self.child.stdin.write.call_args.args[0]), PERSON)
        names = dict(PERSON, first_name="李", last_name="de L’Orme-Sun")
        self.assertEqual(hunter.preview("find", names)["request"], names)

    def test_demo_mutation_cannot_change_the_input_contract(self):
        with patch.dict(hunter.DEMO["count"], api_key="private"):
            with self.assertRaisesRegex(ValueError, "Invalid Hunter request"):
                hunter.preview("count", dict(DOMAIN, api_key="private"))

    def test_fixed_argv_and_stdin_only_for_all_actions(self):
        for action, slug, request, expected, result in (
            ("find", "HUNTER_EMAIL_FINDER", PERSON, PERSON, ADDRESS),
            ("verify", "HUNTER_EMAIL_VERIFIER", {"email": ADDRESS["email"].upper()}, UPPER_ADDRESS,
             dict(UPPER_ADDRESS, status="valid")),
            ("pattern", "HUNTER_DOMAIN_SEARCH", DOMAIN, dict(DOMAIN, limit=1), {"pattern": "{f}{last}"}),
            ("count", "HUNTER_EMAIL_COUNT", DOMAIN, DOMAIN, {"total": 0}),
        ):
            with self.subTest(action=action):
                self.stderr.seek(0)
                self.stderr.truncate()
                report = self.call(action, request, reply(result))
                self.assertEqual((report["mode"], report["action"], report["errors"]), ("hunter", action, []))
                self.which.assert_called_with("composio")
                self.launch.assert_called_once_with([EXE, "execute", slug, "--account", ACCOUNT, "-d", "-"],
                                                    shell=False, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                    stderr=subprocess.DEVNULL, bufsize=0)
                self.child.stdin.write.assert_called_once_with(json.dumps(expected).encode())
                self.assertIn(json.dumps(expected), self.stderr.getvalue())
                self.child.stdin.close.assert_called()
                self.assertTrue(self.child.stdout.closed)
                self.child.wait.assert_called_once()
                self.assertTrue(0 < self.child.wait.call_args.kwargs["timeout"] <= 45)
                self.child.kill.assert_not_called()
                self.assertEqual(self.stdout.getvalue(), "")

    def test_finder_v2_found_keeps_verification_separate(self):
        row = {**PERSON, **ADDRESS, "provenance": "found",
               "verification": {"date": "2026-01-03", "status": "valid"}}
        output = json.dumps({"successful": True, "error": None, "data": {
            "data": row, "meta": {"params": dict(PERSON, full_name=None, company=None)},
        }}).encode()
        report = self.call("find", PERSON, output)
        self.assertEqual(report, {"mode": "hunter", "action": "find", "status": "found", "errors": [],
                                  **ADDRESS, "provenance": "found", "verification_status": "valid",
                                  "next_step": report["next_step"]})
        rendered = hunter.render(report)
        self.assertIn('Provenance | "found"', rendered)
        self.assertIn('Verification status | "valid"', rendered)
        self.assertIn("independently", report["next_step"])
        self.assertNotIn("inferred", rendered)

    def test_finder_allowlists_provenance_and_handles_nullable_fields(self):
        for fields in ({}, {"provenance": None}, {"provenance": "unknown"}, {"provenance": "FOUND"},
                       {"provenance": "found\nprivate"}, {"provenance": "valid"}, {"provenance": ["private"]},
                       {"provenance": {"source": "private"}}):
            with self.subTest(fields=fields):
                row = dict(ADDRESS, first_name=None, last_name=None, score=None, sources=None,
                           verification={"date": None, "status": None}, **fields)
                report = self.call("find", PERSON, reply(row))
                self.assertEqual(report, {"mode": "hunter", "action": "find", "status": "match", "errors": [],
                                          **ADDRESS, "provenance": "unknown", "next_step": report["next_step"]})
                self.assertIn("independently", report["next_step"])
                self.assertNotIn("private", hunter.render(report))
        row = dict(ADDRESS, provenance="previously_found", verification=None)
        report = self.call("find", PERSON, reply(row))
        self.assertEqual((report["status"], report["provenance"]), ("previously_found", "previously_found"))
        self.assertNotIn("verification_status", report)
        self.assertIn("independently", report["next_step"])

    def test_finder_keeps_verification_evidence_and_conservative_status(self):
        for fields, verification, status in (
            ({"status": "valid"}, "valid", "found"),
            ({"verification": {"status": "valid"}, "accept_all": True}, "valid", "accept_all"),
            ({"verification": {"status": "accept_all"}}, "accept_all", "accept_all"),
            ({"verification": {"status": "unknown"}}, "unknown", "unknown"),
            ({"verification": {"status": "webmail"}}, "webmail", "unknown"),
            ({"verification": {"status": "disposable"}}, "disposable", "unknown"),
            ({"verification": {"status": "valid"}, "smtp_check": None}, "valid", "unknown"),
            ({"verification": {"status": "invalid"}, "accept_all": True}, "invalid", "invalid"),
            ({"verification": {"status": "valid"}, "status": "invalid"}, "valid", "invalid"),
        ):
            with self.subTest(fields=fields):
                report = self.call("find", PERSON, reply(dict(ADDRESS, provenance="found", **fields)))
                self.assertEqual((report["status"], report["provenance"], report["verification_status"]),
                                 (status, "found", verification))
                self.assertIn(f'Verification status | "{verification}"', hunter.render(report))

    def test_find_returns_only_matching_inference_and_source_count(self):
        data = dict(PERSON, email=ADDRESS["email"].upper(), last_name="D'ARCY", score=97,
                    provenance="inferred", verification={"status": "valid"},
                    sources=[{"uri": "private\n"}], phone="private")
        report = self.call("find", PERSON, reply({"data": data, "meta": {"params": PERSON}}))
        self.assertEqual(report, {"action": "find", "mode": "hunter", "errors": [], "status": "inferred",
                                  "provenance": "inferred", "verification_status": "valid",
                                  **UPPER_ADDRESS, "score": 97, "source_count": 1, "next_step": report["next_step"]})
        self.assertIn("inferred", hunter.render(report))
        self.assertIn(UPPER_ADDRESS["email"], hunter.render(report))
        self.assertNotIn("private", hunter.render(report))
        self.assertEqual(self.call("find", PERSON, reply({"email": None}))["status"], "no_match")

    def test_source_dates_and_optional_name_echo_without_source_urls(self):
        sources = [{"last_seen_on": "2026-01-09", "uri": "private"}, {"last_seen_on": "2025-12-01"}]
        row = dict(ADDRESS, sources=sources)
        meta = {"params": dict(PERSON, full_name=None)}
        report = self.call("find", PERSON, reply({"data": row, "meta": meta}))
        self.assertEqual((report["source_count"], report["last_seen_on"]), (2, "2026-01-09"))
        self.assertIn("2026-01-09", hunter.render(report))
        self.assertNotIn("private", json.dumps(report))

    def test_render_never_interprets_terminal_controls(self):
        report = hunter.example("verify")
        report.update(email="\x1b[31m\n\u202e", next_step="private")
        rendered = hunter.render(report)
        self.assertTrue(rendered.isascii())
        self.assertNotIn("\x1b", rendered)
        self.assertNotIn("private", rendered)
        with self.assertRaises(ValueError):
            hunter.render(dict(report, status="valid\n"))

    def test_pattern_and_count_never_expose_contacts(self):
        for action, key, value in (("pattern", "pattern", "{first}.{l}"), ("count", "total", 21)):
            row = {**DOMAIN, key: value, "emails": [dict(ADDRESS, name="private")], "company": "private"}
            report = self.call(action, DOMAIN, reply({"data": row}))
            self.assertEqual(report, {"mode": "hunter", "action": action, "errors": [], "status": action,
                                      **DOMAIN, action: value, "next_step": report["next_step"]})
            self.assertIn(str(value), hunter.render(report))
            self.assertNotIn("@", hunter.render(report))
        self.assertEqual(self.call("pattern", DOMAIN, reply({"pattern": None}))["status"], "no_match")

    def test_verifier_does_not_promote_risky_or_unspecified_results(self):
        for fields, status in (
            ({"status": "valid", "result": "deliverable", "accept_all": False}, "valid"),
            ({"status": "accept_all"}, "accept_all"), ({"status": "valid", "accept_all": True}, "accept_all"),
            ({"status": "invalid"}, "invalid"), ({"status": "unknown"}, "unknown"),
            ({"result": "deliverable"}, "unknown"), ({"status": "valid", "result": "risky"}, "unknown"),
            ({"status": "valid", "result": "undeliverable"}, "invalid"),
            ({"status": "valid", "smtp_check": False}, "unknown"), ({"status": "valid", "block": True}, "unknown"),
            ({"status": "valid", "webmail": True}, "unknown"), ({"status": "valid", "disposable": True}, "unknown"),
            ({"status": "valid", "verification": {"accept_all": True}}, "accept_all"),
            ({"status": "unknown", "smtp_check": None}, "unknown"),
            ({"status": "valid", "mx_records": None}, "unknown"),
        ):
            with self.subTest(fields=fields):
                report = self.call("verify", ADDRESS, reply(dict(ADDRESS, score=100, **fields)))
                self.assertEqual(report["status"], status)
                self.assertEqual(report["score"], 100)
                self.assertEqual(report["email"], ADDRESS["email"])
                self.assertIn(status, hunter.render(report))
        risky = dict(ADDRESS, verification={"status": "valid"}, accept_all=True)
        self.assertEqual(self.call("find", PERSON, reply(risky))["status"], "accept_all")

    def test_202_is_pending_without_retry(self):
        for output in (reply(None, status_code=202), reply({"status": 202}), reply({"code": 202}),
                       reply({"data": dict(ADDRESS, status="valid"), "status_code": "202"})):
            report = self.call("verify", ADDRESS, output)
            self.assertEqual(report["status"], "pending")
            self.assertIn("202", hunter.render(report))
            self.launch.assert_called_once()

    def test_only_mailbox_domain_is_lowercased(self):
        for local in ("renee.darcy", "Renee.DArcy"):
            with self.subTest(local=local):
                request = {"email": local + "@ORCHARD.TEST"}
                expected = {"email": local + "@orchard.test"}
                self.assertEqual(hunter.preview("verify", request)["request"], expected)
                row = dict(request, status="valid", verification=dict(expected, status="valid"))
                report = self.call("verify", request, reply(row, meta={"params": expected}))
                self.assertEqual((report["email"], report["status"]), (expected["email"], "valid"))
                self.child.stdin.write.assert_called_once_with(json.dumps(expected).encode())
                row["verification"].update(first_name="RENÉE", domain="ORCHARD.TEST")
                found = self.call("find", PERSON, reply(row, meta={"params": PERSON}))
                self.assertEqual((found["email"], found["verification_status"]), (expected["email"], "valid"))

    def test_verifier_requires_email_on_the_result_itself(self):
        for output in (reply({"status": "valid"}), reply({"status": "invalid"}), reply({"result": "deliverable"}),
                       reply({"status": "valid", "email": None}), reply({"status": "valid"}, **ADDRESS),
                       reply({"data": {"status": "valid"}, "meta": {"params": ADDRESS}}),
                       reply({"status": "valid", "verification": dict(ADDRESS, status="valid")}),
                       reply(dict(UPPER_ADDRESS, status="valid")),
                       reply(dict(ADDRESS, status="valid"), **UPPER_ADDRESS)):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
                self.call("verify", ADDRESS, output)
        with self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
            self.call("verify", UPPER_ADDRESS, reply(dict(ADDRESS, status="valid")))

    def test_conflicting_mailbox_or_domain_in_any_identity_echo_is_rejected(self):
        row = dict(ADDRESS, status="valid")
        for conflict in ({"email": "other@orchard.test"}, UPPER_ADDRESS, {"domain": "other.test"}):
            meta = {"params": conflict}
            for output in (reply(row, **conflict), reply(dict(conflict, data=row)), reply(row, meta=meta),
                           reply({"data": row, "meta": meta}), reply(dict(row, meta=meta)),
                           reply(dict(row, verification=dict(conflict, status="valid"))),
                           reply(dict(row, verification=dict(ADDRESS, status="valid", meta=meta)))):
                for action, request in (("verify", ADDRESS), ("find", PERSON)):
                    with self.subTest(action=action, output=output):
                        with self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
                            self.call(action, request, output)

    def test_finder_checks_nested_person_and_rejects_mailbox_on_no_match(self):
        for conflict in ({"first_name": "Other"}, {"last_name": "Other"}, {"full_name": "Other Person"}):
            for verification in (conflict, {"meta": {"params": conflict}}):
                row = dict(ADDRESS, verification=dict(verification, status="valid"))
                with self.subTest(row=row), self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
                    self.call("find", PERSON, reply(row))
        with self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
            self.call("find", PERSON, reply({"email": None, "verification": ADDRESS}))

    def test_mismatches_and_malformed_provider_data_fail_closed(self):
        for action, request, response in (
            ("find", PERSON, dict(ADDRESS, first_name="Other")), ("find", PERSON, dict(ADDRESS, last_name="Other")),
            ("find", PERSON, dict(ADDRESS, full_name="Other Person")), ("find", PERSON, {"email": "a@other.test"}),
            ("find", PERSON, dict(ADDRESS, domain="other.test")), ("find", PERSON, {"email": "x\x1b@orchard.test"}),
            ("find", PERSON, dict(ADDRESS, score=True)), ("find", PERSON, dict(ADDRESS, score=101)),
            ("find", PERSON, dict(ADDRESS, sources="private")), ("find", PERSON, dict(ADDRESS, verification=[])),
            ("find", PERSON, dict(ADDRESS, provenance="found", verification={"status": "valid\nprivate"})),
            ("find", PERSON, dict(ADDRESS, sources=[{"last_seen_on": "2026-01-01\n"}])),
            ("verify", ADDRESS, {"email": "other@orchard.test", "status": "valid"}),
            ("verify", ADDRESS, {"status": "invalid", "data": dict(ADDRESS, status="valid")}),
            ("verify", ADDRESS, {"accept_all": True, "data": dict(ADDRESS, status="valid")}),
            ("verify", ADDRESS, dict(ADDRESS, status="valid", accept_all="false")),
            ("verify", ADDRESS, dict(ADDRESS, status="valid\x1b[0m")),
            ("verify", ADDRESS, dict(ADDRESS, status="valid", result=[])),
            ("count", DOMAIN, {"total": True}), ("count", DOMAIN, {"total": -1}),
            ("count", DOMAIN, {"total": 4, "domain": "other.test"}),
            ("count", DOMAIN, {"data": {"total": 4}, "meta": {"params": {"domain": "other.test"}}}),
            ("pattern", DOMAIN, {"pattern": "private@orchard.test"}), ("pattern", DOMAIN, {"pattern": "{f}\n"}),
            ("pattern", DOMAIN, {"pattern": "{first}\x1b[31m"}), ("pattern", DOMAIN, {"pattern": "{evil}"}),
        ):
            with self.subTest(response=response), self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
                self.call(action, request, reply(response))

    def test_no_raw_errors_or_fallback_even_for_ambiguous_success(self):
        for output in (b"private", b"\xff", b"[]", b"[" * 2000 + b"]" * 2000, b'{"data":{"total":1}}',
                       b'{"success":false,"success":true,"data":{"total":2}}', reply([]), reply({}), reply(None),
                       reply({"total": 1}, success=1), reply({"total": 1}, success=False),
                       reply({"total": 1}, error="private"), reply({"total": 1, "error": "private"}),
                       reply({"data": {"total": 1}, "errors": ["private"]}), reply({"total": 1}, status_code=429),
                       reply({"total": 1, "code": 403}), reply({"data": {"total": 1}, "successful": False})):
            with self.subTest(output=output[:80]):
                with self.assertRaisesRegex(ValueError, "^Hunter lookup failed") as err:
                    self.call("count", DOMAIN, output)
                self.assertNotIn("private", str(err.exception))
                self.launch.assert_called_once()
        with self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
            self.call("count", DOMAIN, reply({"total": 12}), code=1)
        self.launch.side_effect = FileNotFoundError("private")
        with self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
            self.call("count", DOMAIN, b"")
        self.assertNotIn("private", self.stderr.getvalue())
        self.assertEqual(self.stdout.getvalue(), "")

    def test_response_budget_and_timeout_kill_and_reap(self):
        output = reply({"total": 2})
        with patch.object(hunter, "MAX_BYTES", len(output)):
            self.assertEqual(self.call("count", DOMAIN, output)["count"], 2)
            with self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
                self.call("count", DOMAIN, output + b" ")
            self.child.kill.assert_called_once()
            self.child.wait.assert_called_once()
        with patch.object(hunter, "monotonic", side_effect=[0, 0, 100]):
            with self.assertRaisesRegex(ValueError, "^Hunter lookup failed"):
                self.call("count", DOMAIN, output)
            self.child.kill.assert_called_once()
            self.child.wait.assert_called_once()
        self.assertTrue(self.child.stdout.closed)
        self.launch.assert_called_once()
