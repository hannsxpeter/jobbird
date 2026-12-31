"""All examples are fictional. No service calls or application data."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobbird import boards, cli, priority, review


BIO = ("Data Analyst\nBuilt SQL dashboards with Power BI and Excel for store managers. "
       "Analyzed sales trends and presented weekly reports.\npat@example.invalid")
BASE = {
    "title": "Data Analyst", "company": "Example Works", "status": "open",
    "url": "https://example.org/jobs/1",
    "description": "Build SQL dashboards with Power BI and Excel and analyze sales trends.",
}
FORM = {"kind": "form", "minutes": 25}
EMAIL = {"kind": "email", "minutes": 5}


def decision(fit="strong", minutes=10, status="open", constraints="clear", route="form"):
    return priority.classify(status, constraints, fit, route, minutes)


class PriorityTests(unittest.TestCase):
    def test_gate_order_and_cutoff(self):
        self.assertEqual(decision(status="closed"), "skip")
        self.assertEqual(decision(status="unverified"), "verify_opening")
        self.assertEqual(decision(constraints="conflict"), "skip")
        self.assertEqual(decision(constraints="check", fit="unknown"), "check_constraints")
        self.assertEqual(decision(fit="weak"), "skip")
        self.assertEqual(decision(fit="unknown"), "check_fit")
        self.assertEqual(decision(route="unknown"), "check_route")
        self.assertEqual(decision(minutes=None), "check_effort")
        self.assertEqual(decision(minutes=10), "quick_win")
        self.assertEqual(decision(minutes=11), "worth_investing")
        self.assertEqual(decision("moderate", 10), "opportunistic")
        self.assertEqual(decision("moderate", 11), "skip_for_now")

    def test_priority_before_time_and_keyword_score(self):
        cases = [("skip", "weak", 2), ("skip_for_now", "moderate", 30),
                 ("check_effort", "strong", None), ("opportunistic", "moderate", 5),
                 ("worth_investing", "strong", 30), ("quick_win", "strong", 5)]
        items = [dict(priority=p, fit=f, minutes=m) for p, f, m in cases]
        self.assertEqual(sorted(items, key=priority.key), items[::-1])


class AutomaticRankingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.root / "cv.txt"
        self.resume.write_text(BIO, encoding="utf-8")
        self.watch = self.root / "jobbird.toml"
        self.watch.write_text('titles = ["Data Analyst"]\nkeywords = ["SQL", "Excel", "Power BI", "Tableau"]\n'
                              '[[boards]]\nprovider = "greenhouse"\nslug = "sample"\ncompany = "Example"\n',
                              encoding="utf-8")
        self.entries = [
            {"id": i, "title": "Data Analyst", "location": {"name": "Remote"},
             "absolute_url": f"https://example.org/jobs/{i}",
             "contentPlain": BASE["description"] + (" Tableau" if i == 1 else "")}
            for i in range(1, 9)]
        self.board = self.enterContext(patch("jobbird.boards.fetch", return_value={"jobs": self.entries}))
        self.details = self.enterContext(patch("jobbird.boards._fetch_json", side_effect=self.form))

    def form(self, host, path):
        self.assertEqual(host, "boards-api.greenhouse.io")
        self.assertRegex(path, r"^/v1/boards/sample/jobs/[0-9]+\?questions=true$")
        number = int(path.split("/")[-1].split("?")[0])
        label = "Resume" if number == 2 else "Cover letter"
        return dict(self.entries[number - 1], questions=[
            {"label": label, "required": True, "fields": [{"type": "input_file"}]}])

    def run_command(self, *args):
        doc = {}
        self.assertEqual(cli.main(list(args), on_report=doc.update), 0)
        return doc

    def test_form_reorders_before_limit_and_history(self):
        args = ("search", "--config", str(self.watch), "--resume", str(self.resume), "--limit", "1")
        first = self.run_command(*args)
        self.assertEqual(first["jobs"][0]["url"], self.entries[1]["absolute_url"])
        self.assertEqual(first["jobs"][0]["decision"]["priority"], "quick_win")
        self.assertEqual(self.details.call_count, 5)
        second = self.run_command(*args, "--new")
        self.assertEqual(second["jobs"][0]["url"], self.entries[0]["absolute_url"])
        self.assertEqual(second["jobs"][0]["decision"]["priority"], "worth_investing")
        self.assertEqual(second["jobs"][0]["rank"], 1)
        self.assertNotIn("pat@", str(first))

    def test_detail_closure_or_missing_posting_cannot_be_a_quick_win(self):
        self.entries[:] = self.entries[:2]
        self.details.side_effect = [boards.BoardError("HTTP 404"),
                                    dict(self.entries[1], contentPlain="Applications are closed.")]
        doc = self.run_command("search", "--config", str(self.watch), "--resume", str(self.resume))
        first, last = [j["decision"] for j in doc["jobs"]]
        self.assertEqual(first["priority"], "verify_opening")
        self.assertEqual(last["priority"], "skip")
        self.assertEqual(last["status"], "closed")
        self.assertEqual(last["approach"], last["next_step"])

    def test_offline_review_uses_visible_form_and_verifies_first(self):
        report = review.inspect_job(BASE["url"], resume_text=BIO, job_text=BASE["description"],
                                    fields=[{"label": "Cover letter", "type": "file", "required": True}])
        result = report["decision"]
        self.assertEqual((result["minutes"], result["priority"]), (25, "verify_opening"))
        self.assertEqual(result["next_step"], result["approach"])
        self.details.assert_not_called()

    def test_linkedin_compares_effort_before_limiting_unverified_leads(self):
        rows = [{"url": f"https://www.linkedin.com/jobs/view/{i}/",
                 "title": "Example hiring Data Analyst | LinkedIn",
                 "snippet": BASE["description"] + f" You must complete a {i}-minute form."}
                for i in (25, 5)]
        indexed = review.linkedin(BIO, index_hits=rows, limit=1)["leads"]
        saved = review.linkedin(BIO, [{"url": r["url"], "text": r["title"] + " " + r["snippet"]}
                                      for r in rows])["leads"]
        self.assertEqual(len(indexed), 1)
        self.assertEqual(len(saved), 2)
        for leads in (indexed, saved):
            self.assertEqual(leads[0]["rank"], 1)
            self.assertEqual(leads[0]["decision"]["minutes"], 5)
            self.assertEqual(leads[0]["decision"]["priority"], "verify_opening")

    def test_partial_form_keeps_listing_requirements_before_limit_and_history(self):
        self.entries[:] = self.entries[:2]
        self.entries[0]["contentPlain"] += " A cover letter is required. No visa sponsorship."
        detail = self.form("boards-api.greenhouse.io", "/v1/boards/sample/jobs/2?questions=true")
        self.details.side_effect = [dict(detail, id=1, contentPlain=""), detail]
        args = ("search", "--config", str(self.watch), "--resume", str(self.resume), "--limit", "1")
        first = self.run_command(*args)["jobs"][0]
        self.assertEqual(first["url"], self.entries[1]["absolute_url"])
        self.details.side_effect = [dict(detail, id=1, contentPlain="")]
        second = self.run_command(*args, "--new")["jobs"][0]
        self.assertEqual(second["decision"]["priority"], "check_constraints")
        self.assertEqual(second["decision"]["minutes"], 25)
        self.assertEqual(second["score"], 4)
        self.assertIn("Tableau", second["skills"]["not_seen"])
        self.assertNotIn("contentPlain", str(second))

    def test_refreshed_description_updates_keyword_and_resume_evidence(self):
        self.entries[:] = self.entries[:1]
        new = dict(self.entries[0], contentPlain="Analyze trends with Excel.")
        self.details.side_effect = [new]
        doc = self.run_command("search", "--config", str(self.watch), "--resume", str(self.resume))
        job = doc["jobs"][0]
        self.assertEqual(job["score"], 1)
        self.assertEqual(job["skills"]["matched"], ["Excel"])
        self.assertEqual(job["reasons"], ["Title matches Data Analyst", "Keywords match Excel"])

    def test_rate_limit_and_partial_failure_preserve_openings(self):
        self.details.side_effect = boards.BoardError("HTTP 429")
        doc = self.run_command("search", "--config", str(self.watch), "--resume", str(self.resume))
        self.assertEqual(self.details.call_count, 1)
        self.assertEqual(doc["form_checks"]["failed"], 1)
        self.assertEqual(len(doc["jobs"]), len(self.entries))
        self.assertEqual(doc["jobs"][0]["decision"]["priority"], "check_effort")

    def test_discover_compares_without_a_company_list(self):
        from jobbird import discovery
        pairs = [(discovery.Source("himalayas", "example", "Example"),
                  boards.Posting("Data Analyst", "Remote", "https://example.org/" + str(i),
                                 BASE["description"] + f" You must complete a {n}-minute form."))
                 for i, n in enumerate([25, 5])]
        with patch("jobbird.discovery.read_himalayas", return_value=pairs):
            doc = self.run_command("discover", str(self.resume), "--limit", "1")
        self.details.assert_not_called()
        first = doc["jobs"][0]
        self.assertEqual(first["url"], "https://example.org/1")
        self.assertEqual(first["decision"]["priority"], "verify_opening")
        self.assertEqual(first["decision"]["minutes"], 5)

    def test_demo_exercises_the_four_priorities(self):
        doc = self.run_command("demo")
        self.assertEqual([job["decision"]["priority"] for job in doc["jobs"]],
                         ["quick_win", "worth_investing", "opportunistic", "skip_for_now"])
        self.board.assert_not_called()
        self.details.assert_not_called()


class RankCommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.resume = self.root / "cv.txt"
        self.resume.write_text(BIO, encoding="utf-8")
        self.jobs = self.root / "openings.json"
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.enterContext(patch("sqlite3.connect", side_effect=AssertionError("history")))

    def rank(self, items, as_json=True):
        self.jobs.write_text(json.dumps(items), encoding="utf-8")
        args = ["rank", str(self.resume), str(self.jobs)]
        with redirect_stdout(StringIO()) as out:
            status = cli.main(args + (["--json"] if as_json else []))
        return status, json.loads(out.getvalue()) if as_json else out.getvalue()

    def test_alternative_routes_change_order_without_changing_fit(self):
        rows = [dict(BASE, routes=[dict(FORM, preference="required"), EMAIL]),
                dict(BASE, url="https://example.org/jobs/2", routes=[FORM, EMAIL])]
        status, doc = self.rank(rows)
        self.assertEqual(status, 0)
        fast, long = doc["jobs"]
        self.assertEqual([fast["rank"], long["rank"]], [1, 2])
        self.assertEqual(fast["url"], rows[1]["url"])
        self.assertEqual(fast["decision"]["fit"], "strong")
        self.assertEqual(fast["decision"]["route"], "email")
        self.assertEqual(fast["decision"]["priority"], "quick_win")
        self.assertEqual(long["decision"]["route"], "form")
        self.assertEqual(long["decision"]["priority"], "worth_investing")
        self.assertEqual(long["decision"]["minutes"], 25)
        self.assertEqual(self.rank(rows[::-1])[1], doc)
        self.assertNotIn("pat@", str(doc))
        status, text = self.rank(rows, False)
        for term in ("Quick win", "Worth investing", "25 min", "Fit", "Effort", "Next"):
            self.assertIn(term, text)

    def test_inferred_routes_change_priority_only_for_required_work(self):
        for instructions, route, minutes, expected in [
            ("We require all applicants to complete the 25-minute application form. "
             "You may also email your resume.", "form", 25, "worth_investing"),
            ("The 5-minute application form is preferred. "
             "Email applications must be submitted with a cover letter.", "form", 5, "quick_win"),
            ("You must apply online or send your resume by email.", "email", 5, "quick_win"),
        ]:
            with self.subTest(instructions=instructions):
                row = dict(BASE, description=BASE["description"] + " " + instructions)
                plan = self.rank([row])[1]["jobs"][0]["decision"]
                self.assertEqual((plan["route"], plan["minutes"], plan["priority"]),
                                 (route, minutes, expected))

    def test_unverified_unknown_and_closed(self):
        for values, expected in [
            ({"status": "unverified"}, "verify_opening"),
            ({"status": "closed"}, "skip"), ({"constraints": "conflict"}, "skip"),
            ({"constraints": "check"}, "check_constraints"),
            ({"routes": [{"kind": "form"}]}, "check_effort"),
            ({"url": "https://www.linkedin.com/jobs/view/123/"}, "verify_opening"),
            ({"description": "Applications are closed."}, "skip"),
        ]:
            with self.subTest(expected=expected, values=values):
                row = {**BASE, "routes": [EMAIL], **values}
                job = self.rank([row])[1]["jobs"][0]
                self.assertEqual(job["decision"]["priority"], expected)
                self.assertTrue(job["decision"]["next_step"])

    def test_required_eligibility_question_precedes_quick_win(self):
        fields = [{"label": "I certify that I am legally authorized to work in Canada",
                   "type": "checkbox", "required": True}]
        result = self.rank([dict(BASE, fields=fields)])[1]["jobs"][0]["decision"]
        self.assertEqual(result["priority"], "check_constraints")
        self.assertIn("work authorization", result["constraint_reason"])

    def test_distinct_public_requisitions_keep_numeric_ids_only(self):
        base = "https://example.org/jobs"
        rows = [dict(BASE, url=f"{base}?utm_medium=email&jobId={n}&token=private") for n in (17, 18)]
        code, report = self.rank(rows)
        self.assertEqual(code, 0)
        self.assertEqual({j["url"] for j in report["jobs"]}, {base + "?jobId=17", base + "?jobId=18"})
        self.assertNotIn("private", str(report))
        for invalid in ("jobId=17&jobId=18", "jobId=private", "jobId=123%26token%3Dprivate"):
            with self.subTest(query=invalid):
                code, report = self.rank([dict(BASE, url=base + "?" + invalid)])
                self.assertEqual(code, 2)
                self.assertNotIn("private", str(report))

    def test_fields_and_no_status(self):
        row = dict(BASE, fields=[{"label": "Resume", "required": True, "type": "file"}])
        del row["status"]
        decision = self.rank([row])[1]["jobs"][0]["decision"]
        self.assertEqual(decision["priority"], "verify_opening")
        self.assertEqual(decision["effort"], "very_low")
        self.assertEqual(decision["route"], "form")

    def test_invalid_inputs_are_rejected_in_full(self):
        for bad in ([], [BASE] * 51, [BASE, BASE], [None], [{}], [dict(BASE, title="\n")],
                    [dict(BASE, url="file:///tmp/data")], [dict(BASE, status="probably")],
                    [dict(BASE, private="pat@example.test")], [dict(BASE, description=22)],
                    [dict(BASE, routes=[EMAIL], fields=[])], [dict(BASE, fields=None)],
                    [dict(BASE, routes=[])], [dict(BASE, constraints="")],
                    [dict(BASE, routes=[dict(EMAIL, preference="required"),
                                        dict(FORM, preference="required")])],
                    *[[dict(BASE, routes=[dict(EMAIL, minutes=m)])] for m in (0, -1, 5000, True, "10")]):
            with self.subTest(bad=str(bad)[:45]):
                status, doc = self.rank(bad)
                self.assertEqual(status, 2)
                self.assertNotIn("pat@", str(doc))
                self.assertTrue(doc["errors"])
                self.assertFalse(doc.get("jobs"))
