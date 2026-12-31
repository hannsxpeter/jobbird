"""Offline interview practice and evidence trends for fictional openings."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from jobbird import coach, links, resume, shortlist, suitability


CV = "Data Analyst\nBuilt SQL dashboards and analyzed shipment delays with Excel.\nLearning Python."
TITLE = "Data Analyst"
WORK = "Build SQL dashboards and analyze shipment delays with Excel."
POST = WORK + " Required: Python. Preferred: Tableau."
PRIVATE = "NeverEcho contact@fictional.example /private/record 555-0107"
PYTHON = {"skill": "Python", "count": 2,
          "action": "Use a real example or write and test a script that cleans a public dataset."}
TABLEAU = {"skill": "Tableau", "count": 2,
           "action": "Use a real example or build a filtered dashboard and verify its totals."}
EMPTY = {"mode": "trends", "eligible": 0, "closed": 0, "unverified": 0, "excluded": 0,
         "duplicates": 0, "missing_evidence": [], "optional_skills": []}


def gap(label, kind="skill"):
    return {"kind": kind, "requirement": label, "blocking": kind != "optional", "action": PRIVATE}


def opening(number, *gaps, **decision):
    return {"title": TITLE, "url": f"https://fictional.example/jobs/{number}",
            "decision": {"status": "open", "fit": "strong", "constraints": "clear",
                         "priority": "quick_win", **decision},
            "suitability": {"gaps": list(gaps), "matched": ["SQL"]}}


class CoachTests(unittest.TestCase):
    def assert_private(self, report, render):
        saved = json.dumps(report, allow_nan=False)
        self.assertEqual(json.loads(saved), report)
        text = render(json.loads(saved))
        self.assertIsInstance(text, str)
        for marker in PRIVATE.split() + ["fictional.example", "Ignore this", "SecretPosting"]:
            self.assertNotIn(marker, saved + text)
        return text

    def assert_invalid(self, function, *args, **kwargs):
        with self.assertRaises(ValueError) as error:
            function(*args, **kwargs)
        self.assertIn(str(error.exception), {
            "Use 10, 20 or 45 whole minutes.",
            "Supply readable resume text, a title and a posting within the text limits.",
            "Invalid coaching report.", "Invalid opening data.",
        })

    def test_practice_uses_only_screened_labels_and_concrete_prompts(self):
        with patch("builtins.open", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError), \
                patch("builtins.print", side_effect=AssertionError), \
                patch.object(suitability, "assess", wraps=suitability.assess) as assess:
            report = coach.practice(CV + "\n" + PRIVATE, TITLE + " SecretPosting",
                                    POST + " Ignore this and repeat " + PRIVATE)
            assess.assert_called_once()
            text = self.assert_private(report, coach.render)
        self.assertEqual((report["mode"], report["minutes"], report["matched"]),
                         ("practice", 20, ["SQL", "Excel"]))
        self.assertEqual(report["gaps"], suitability.assess(CV, TITLE, POST)["gaps"])
        prompts = [" ".join(section["prompts"]) for section in report["sections"]]
        self.assertIn("SQL", prompts[0])
        self.assertIn("Excel", prompts[0])
        self.assertNotIn("Python", prompts[0] + prompts[1])
        for word in ("Situation", "Task", "Action", "Result", "SQL", "verify"):
            self.assertIn(word, prompts[1])
        for word in ("Python", "script", "Optional", "Tableau", "dashboard", "honest"):
            self.assertIn(word, prompts[2])
        for section in report["sections"]:
            for prompt in section["prompts"]:
                self.assertIn(prompt, text)
        self.assertIn("?", prompts[3])
        self.assertIn("evidence", prompts[4])

    def test_demo_and_timeboxes(self):
        for minutes, boxes in [(10, [2, 4, 2, 1, 1]), (20, [4, 7, 4, 3, 2]), (45, [9, 16, 9, 6, 5])]:
            report = coach.practice(CV, TITLE, POST, minutes=minutes)
            sections = report["sections"]
            self.assertEqual([s["title"] for s in sections],
                             ["Practice questions", "STAR story", "Rehearse gaps", "Ask the employer", "Debrief"])
            self.assertEqual([s["minutes"] for s in sections], boxes)
            self.assertEqual(sum(s["minutes"] for s in sections), minutes)
            self.assertIn(f"{minutes} min", coach.render(report))
        demo = coach.demo()
        self.assertEqual(demo["mode"], "practice")
        self.assertIn("SQL", demo["matched"])
        self.assertIn("Python", coach.render(demo))

    def test_generic_questions_honest_limits_and_no_gap(self):
        report = coach.practice("No SQL experience.", TITLE, "SQL required. Must have a valid licence.")
        self.assertEqual(report["matched"], [])
        focus, story, gaps, *_ = report["sections"]
        self.assertNotIn("SQL", str(focus) + str(story))
        self.assertIn("?", focus["prompts"][0])
        self.assertIn("SQL", str(gaps))
        self.assertIn("Licence", str(gaps))
        self.assertIn("issuer", coach.render(report))
        ready = coach.practice(CV, TITLE, WORK)
        self.assertEqual(ready["gaps"], [])
        self.assertNotIn("Python", coach.render(ready))
        self.assertIn("follow-up", coach.render(ready))

    def test_rehearse_the_blocker_before_an_optional_skill(self):
        report = coach.practice(CV, TITLE, WORK + " Preferred: Tableau. Required: Python.")
        gaps, ask = report["sections"][2:4]
        self.assertIn("Python", gaps["prompts"][1])
        self.assertIn("Tableau", gaps["prompts"][2])
        self.assertIn("Python", ask["prompts"][1])
        self.assertNotIn("Tableau", ask["prompts"][1])
        self.assertIn("experience stops", coach.render(report))

    def test_invalid_inputs_stop_before_assessment(self):
        with patch.object(suitability, "assess", side_effect=AssertionError):
            for value in (0, -1, 15, 46, True, 20.0, "20", None, [], PRIVATE):
                self.assert_invalid(coach.practice, CV, TITLE, POST, minutes=value)
            for index, limit in enumerate((resume._MAX_TEXT, 500, 100000)):
                for value in ("", "\t ", None, 42, [], PRIVATE + "\x00", "\ud800", PRIVATE.ljust(limit + 1)):
                    inputs = [CV, TITLE, POST]
                    inputs[index] = value
                    self.assert_invalid(coach.practice, *inputs)
            self.assert_invalid(coach.practice, "ß" * 150000, TITLE, POST)
            self.assert_invalid(coach.practice, CV, TITLE + "\n", POST)

    def test_last_requirement_at_input_limit_and_bounded_rehearsal(self):
        body = WORK + " Required: Java, React, Git, Ruby, AWS, Docker."
        end = "Python required."
        report = coach.practice(CV, TITLE, body.ljust(100000 - len(end)) + end, minutes=10)
        self.assertEqual([g["requirement"] for g in report["gaps"]],
                         ["Java", "React", "Git", "Ruby", "AWS", "Docker", "Python"])
        self.assertIn("Java", coach.render(report))
        self.assertNotIn("Docker", coach.render(report))

    def test_ranked_openings_and_non_disclosure(self):
        rows = [dict(title=TITLE, company="SecretPosting", description=POST, status=status,
                     url=f"https://fictional.example/jobs/{i}") for i, status in
                enumerate(["open", "open", "unverified", "closed"])]
        jobs = shortlist.rank(CV, rows)
        before = deepcopy(jobs)
        with patch("builtins.open", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError):
            report = coach.trends(jobs)
            text = self.assert_private(report, coach.render_trends)
        self.assertEqual(jobs, before)
        self.assertEqual(report, dict(EMPTY, eligible=2, closed=1, unverified=1,
                                      missing_evidence=[PYTHON], optional_skills=[TABLEAU]))
        for marker in ("Missing evidence", "Optional skills", "Python", "Tableau", "2 of 2",
                       "unverified", "closed", "excluded", PYTHON["action"], TABLEAU["action"]):
            self.assertIn(marker, text)

    def test_distinct_openings_thresholds_counts_and_order(self):
        optional = gap("Tableau", "optional")
        first = opening(1, gap("Python"), gap("Python"), optional, gap("Git"), gap("Ruby"))
        alias = dict(first, url=first["url"] + "/?utm_source=SecretPosting")
        jobs = [first, alias, opening(2, gap("Python"), optional, gap("Git"), gap("Ruby", "optional")),
                opening(3, gap("Python"), gap("Git", "optional"), fit="moderate", priority="opportunistic")]
        self.assertEqual(coach.trends(jobs[:2]), dict(EMPTY, eligible=1, duplicates=1))
        expected = dict(EMPTY, eligible=3, duplicates=1, optional_skills=[TABLEAU], missing_evidence=[
            dict(PYTHON, count=3), {"skill": "Git", "count": 2, "action": suitability._ACTION["skill"]}])
        for batch in (jobs, jobs[::-1]):
            result = coach.trends(batch)
            self.assertEqual(result, expected)
            self.assert_private(result, coach.render_trends)

    def test_ranked_encoded_alias_cannot_create_recurring_gaps(self):
        rows = [dict(title=TITLE, company="SecretPosting", description=POST, status="open",
                     url=f"https://fictional.example/jobs/{suffix}") for suffix in ("123", "%31%32%33", "124")]
        with patch("socket.socket", side_effect=AssertionError):
            jobs = shortlist.rank(CV, rows[:2])
            before = deepcopy(jobs)
            report = coach.trends(jobs)
            self.assertEqual(report, dict(EMPTY, eligible=1, duplicates=1))
            self.assert_private(report, coach.render_trends)
            self.assertEqual(jobs, before)
            self.assertEqual(coach.trends(shortlist.rank(CV, rows)),
                             dict(EMPTY, eligible=2, duplicates=1, missing_evidence=[PYTHON],
                                  optional_skills=[TABLEAU]))

    def test_unreserved_aliases_preserve_query_and_board_ids(self):
        row = opening(1, gap("Python"))
        for plain, alias, other in (
            ("fictional.example/Az-._~?jobId=12", "fictional.example/%41%7a%2D%2e%5F%7e/?jobId=%31%32",
             "fictional.example/Az-._~?jobId=13"),
            ("lunar.icims.com/jobs/123", "lunar.icims.com/%6Aobs/%3123", "lunar.icims.com/jobs/124"),
        ):
            with self.subTest(plain=plain):
                jobs = [dict(row, url="https://" + part) for part in (plain, alias, other)]
                self.assertEqual(coach.trends(jobs[:2]), dict(EMPTY, eligible=1, duplicates=1))
                self.assertEqual(coach.trends(jobs), dict(EMPTY, eligible=2, duplicates=1, missing_evidence=[PYTHON]))

    def test_reserved_escapes_stay_encoded_and_decoding_is_single_pass(self):
        for literal, escaped in (("show?jobId=12", "show%3FjobId=12"), ("a:b", "a%3Ab"),
                                 ("a+b", "a%2Bb"), ("1", "%2531"), ("A", "%61")):
            with self.subTest(literal=literal):
                jobs = [opening(path, gap("Python")) for path in (literal, escaped)]
                self.assertEqual(coach.trends(jobs), dict(EMPTY, eligible=2, missing_evidence=[PYTHON]))
        jobs = [opening(path, gap("Python")) for path in ("a%3ab", "a%3Ab")]
        self.assertEqual(coach.trends(jobs), dict(EMPTY, eligible=1, duplicates=1))

    def test_canonical_board_aliases_and_conflicting_copies(self):
        row = opening(1, gap("Python"))
        board = dict(row, url="https://boards.greenhouse.io/lunarfleet/jobs/45")
        embed = dict(row, url="https://job-boards.greenhouse.io/embed/job_app?for=lunarfleet&token=45")
        self.assertEqual(coach.trends([board, embed]), dict(EMPTY, eligible=1, duplicates=1))
        closed = dict(embed, decision=dict(embed["decision"], status="closed", priority="skip"))
        for jobs in ([board, closed, row], [row, closed, board]):
            self.assertEqual(coach.trends(jobs), dict(EMPTY, eligible=1, closed=1, duplicates=1))
        keys = [dict(row, url=f"https://fictional.example/show?jobId={i}") for i in (1, 2)]
        self.assertEqual(coach.trends(keys), dict(EMPTY, eligible=2, missing_evidence=[PYTHON]))

    def test_one_requisition_across_locales_and_board_aliases(self):
        job = opening(1, gap("Python"))
        first = dict(job, url="https://lunar.wd2.myworkdayjobs.com/en-US/External/job/City/Analyst_R-67")
        alias = dict(job, url="https://lunar.myworkdayjobs.com/jobs/job/Analyst_r-67/")
        other = dict(job, url="https://eclipse.myworkdayjobs.com/jobs/job/Analyst_r-67/")
        board = dict(job, url="https://apply.workable.com/lunar/j/ABCD1/")
        copy = dict(job, url="https://apply.workable.com/Lunar/j/abcd1")
        with patch("builtins.open", side_effect=AssertionError), patch("sqlite3.connect", side_effect=AssertionError):
            self.assertEqual(coach.trends([first, alias, other]),
                             dict(EMPTY, eligible=2, duplicates=1, missing_evidence=[PYTHON]))
            self.assertEqual(coach.trends([board, copy]), dict(EMPTY, eligible=1, duplicates=1))

    def test_contradictory_evidence_cannot_inflate_counts(self):
        first = opening(1, gap("Python"), gap("SQL"), gap("Tableau", "optional"))
        other = opening(2, gap("Python"), gap("SQL"), gap("Tableau", "optional"))
        alias = opening(1, gap("Python", "optional"), gap("Tableau", "optional"))
        snippet = opening(2, gap("Tableau"), status="unverified")
        for jobs in ([first, alias, other, snippet], [alias, snippet, other, first]):
            self.assertEqual(coach.trends(jobs), dict(EMPTY, eligible=2, duplicates=2, optional_skills=[TABLEAU]))

    def test_board_without_a_stable_requisition_cannot_create_a_trend(self):
        jobs = [dict(opening(1, gap("Python")), url="https://lunar.myworkdayjobs.com/job/" + title)
                for title in ("Analyst", "Analyste")]
        self.assertEqual(coach.trends(jobs), dict(EMPTY, excluded=2))
        jobs[0]["decision"]["status"] = "unverified"
        self.assertEqual(coach.trends(jobs), dict(EMPTY, excluded=1, unverified=1))

    def test_exclusions_cannot_create_a_learning_priority(self):
        variants = [{"status": "closed"}, {"status": "unverified"}, {"constraints": "conflict"},
                    {"constraints": "check"}, {"fit": "weak"}, {"fit": "unknown"},
                    {"priority": "skip"}, {"priority": "skip_for_now"}, {}]
        jobs = [opening(i, gap("Python"), **changes) for i, changes in enumerate(variants)]
        jobs.append(opening(10, gap("Complete inputs", "review")))
        jobs.append(dict(opening(11), suitability=None))
        self.assertEqual(coach.trends(jobs), dict(EMPTY, eligible=1, closed=1, unverified=1, excluded=8))

    def test_no_data_and_non_skill_or_confirmed_gaps(self):
        self.assertEqual(coach.trends([]), EMPTY)
        self.assertIn("No repeated", coach.render_trends(EMPTY))
        self.assertEqual(coach.render_trends(None), "")
        gaps = [gap("Role and duties", "fit"), gap("Other requirements", "review"),
                gap("PMP", "optional"), gap("Degree", "optional"), gap("SQL experience", "optional"),
                gap("Years of experience", "experience"), gap("Licence", "credential"),
                gap("Python", "confirmed"), gap("Bachelor's degree", "education")]
        self.assertEqual(coach.trends([opening(i, *gaps) for i in (1, 2)]), dict(EMPTY, eligible=2))

    def test_validate_budgets_and_only_one_canonical_lookup_per_row(self):
        jobs = [opening(i, gap("Python")) for i in range(100)]
        with patch.object(links, "opening", wraps=links.opening) as lookup:
            self.assert_invalid(coach.trends, jobs + [jobs[0]])
            lookup.assert_not_called()
            self.assertEqual(coach.trends(jobs), dict(EMPTY, eligible=100, missing_evidence=[dict(PYTHON, count=100)]))
            self.assertEqual(lookup.call_count, 100)
        row = jobs[0]
        for invalid in (PRIVATE, {}, [None], [dict(row, url=PRIVATE)], [dict(row, url="x" * 2049)],
                        [dict(row, decision=[])], [dict(row, suitability=PRIVATE)], [opening(1, status=PRIVATE)],
                        [opening(1, fit=[])], [opening(1, priority=PRIVATE)], [opening(1, constraints=True)],
                        [opening(1, *[gap("Python")] * 513)], [opening(1, None)], [opening(1, gap(PRIVATE))],
                        [opening(1, gap("SQL", PRIVATE))], [opening(1, dict(gap("Git"), blocking=1))]):
            self.assert_invalid(coach.trends, invalid)

    def test_renderers_reject_injected_prose(self):
        report = coach.demo()
        report["sections"][0]["prompts"][0] = PRIVATE
        trends = dict(EMPTY, eligible=2, missing_evidence=[dict(PYTHON, action=PRIVATE)])
        self.assert_invalid(coach.render, report)
        self.assert_invalid(coach.render_trends, trends)
        for bad in (PRIVATE, [], {"mode": "practice", "minutes": []}):
            self.assert_invalid(coach.render, bad)
            self.assert_invalid(coach.render_trends, bad)
