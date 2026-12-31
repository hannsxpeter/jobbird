"""Exercise the injected ranking weight with fictional openings and local history."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobbird import boards, fit, forms, priority, resume, review, search, shortlist, watch
from jobbird.config import Board, Config


BIO = "Data Analyst\nBuilt dashboards. Automated reports. SQL, Excel and Python."
DUTIES = "Build dashboards. Automate reports. SQL."
MORE = DUTIES + " Excel and Python."
PARTIAL = "Build dashboards. SQL."
BOARD = Board("greenhouse", "sample", "Sample")
SETTINGS = Config(("Data Analyst",), (BOARD,), keywords=("SQL", "Delta", "Ledger"))


def opening(name, minutes, description=DUTIES, **values):
    return {"company": "Sample", "title": "Data Analyst", "url": f"https://example.org/{name}",
            "description": description, "routes": [{"kind": "form", "minutes": minutes}],
            "status": "open", **values}


def names(jobs):
    return [job["url"].rsplit("/", 1)[1] for job in jobs]


class ShortlistTests(unittest.TestCase):
    def test_zero_preserves_ties_and_weight_only_changes_ranks(self):
        rows = [opening("z", 5), opening("a", 5), opening("b", 5, company="Alpha"),
                opening("more", 8, MORE), opening("tie", 9, MORE), opening("best", 5, MORE)]
        original = deepcopy(rows)
        default = shortlist.rank(BIO, rows)
        self.assertEqual(names(default), ["best", "b", "a", "z", "more", "tie"])
        self.assertEqual(shortlist.rank(BIO, rows[::-1], weight=0), default)
        # At two minutes per match, the nine-minute option ties the five-minute ones.
        weighted = shortlist.rank(BIO, rows, weight=2)
        self.assertEqual(weighted, [dict(default[i], rank=n)
                                    for n, i in enumerate([0, 4, 1, 2, 3, 5], 1)])
        self.assertEqual(rows, original)

    def test_priority_fit_known_time_and_verification_precede_weight(self):
        rows = [opening("quick", 10), opening("invest", 45), opening("moderate", 1, PARTIAL),
                opening("unverified", 1, MORE, status="unverified"),
                opening("verify", 9, status="unverified"), opening("unknown", None, MORE),
                opening("unknown-fewer", None), opening("check", 1, PARTIAL, status="unverified"),
                opening("closed", 1, MORE, status="closed")]
        jobs = shortlist.rank(BIO, rows[::-1], weight=2)
        self.assertEqual(names(jobs), names(rows))
        self.assertEqual([job["decision"]["priority"] for job in jobs],
                         ["quick_win", "worth_investing", "opportunistic", "verify_opening",
                          "verify_opening", "check_effort", "check_effort", "verify_opening", "skip"])

    def test_mixed_priorities_keep_time_order_in_both_directions(self):
        check = {"constraints": "check"}
        verify = {"status": "unverified"}
        for first, second, labels in [
            (check, verify, ["check_constraints", "verify_opening"]),
            (verify, check, ["verify_opening", "check_constraints"]),
        ]:
            with self.subTest(labels=labels):
                rows = [opening("short", 5, **first), opening("long", 9, MORE, **second)]
                default = shortlist.rank(BIO, rows)
                self.assertEqual([j["decision"]["priority"] for j in default], labels)
                self.assertEqual([j["score"] for j in default], [1, 3])
                self.assertEqual(shortlist.rank(BIO, rows[::-1], weight=3), default)

    def test_mixed_skip_reasons_keep_time_order(self):
        rows = [opening("conflict", 2, constraints="conflict"),
                opening("closed", 9, MORE, status="closed")]
        default = shortlist.rank(BIO, rows)
        self.assertEqual(names(default), ["conflict", "closed"])
        self.assertEqual([j["decision"]["priority"] for j in default], ["skip", "skip"])
        self.assertEqual(shortlist.rank(BIO, rows[::-1], weight=3), default)

    def test_skipped_and_deferred_keep_time_order(self):
        rows = [opening("defer", 11, PARTIAL), opening("later", 12, PARTIAL + " Excel and Python."),
                opening("closed", 5, status="closed"), opening("expired", 6, MORE, status="closed")]
        default = shortlist.rank(BIO, rows)
        self.assertEqual(names(default), names(rows))
        self.assertEqual([job["decision"]["priority"] for job in default],
                         ["skip_for_now", "skip_for_now", "skip", "skip"])
        self.assertEqual(shortlist.rank(BIO, rows[::-1], weight=2), default)

    def test_weight_puts_unverified_conflicts_last_in_time_order(self):
        rows = [opening("clear", 9), opening("conflict", 5, constraints="conflict"),
                opening("later", 6, MORE, constraints="conflict")]
        rows = [dict(row, status="unverified") for row in rows]
        default = shortlist.rank(BIO, rows)
        self.assertEqual(names(default), ["conflict", "later", "clear"])
        self.assertEqual(shortlist.rank(BIO, rows, weight=0), default)
        self.assertEqual(names(shortlist.rank(BIO, rows, weight=2)), names(rows))


def posting(number, minutes, extra="", location="Remote"):
    text = f"{DUTIES} {extra} You must complete a {minutes}-minute form."
    return boards.Posting("Data Analyst", location, f"https://example.org/{number}", text, str(number))


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "jobbird.toml"
        self.person = fit.profile(BIO)
        self.terms = resume.resume_skills(BIO)
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))

    def candidate(self, post, *, refine=False):
        keys, job = search.match(SETTINGS, BOARD, post, person=self.person,
                                 resume_terms=self.terms, rank=True)
        if refine:
            job["review_url"] = review.review_url(BOARD, post)
        return keys, job, post.description

    def select(self, candidates, *, new=False, limit=20, **kwargs):
        checks = {"attempted": 0, "failed": 0}
        with search.select(self.path, candidates, new, limit, checks, settings=SETTINGS,
                           person=self.person, terms=self.terms, **kwargs) as jobs:
            return jobs

    def test_zero_keeps_location_and_url_ties_and_weight_uses_board_score(self):
        posts = [posting(3, 5), posting(2, 5), posting(4, 5, location="Anywhere"),
                 posting(1, 8, "Delta and Ledger.")]
        rows = [self.candidate(post) for post in posts]
        default = self.select(deepcopy(rows))
        self.assertEqual(names(default), ["4", "2", "3", "1"])
        self.assertEqual(self.select(deepcopy(rows), weight=0), default)
        self.assertEqual(default[3]["skills"]["matched"], ["SQL"])
        self.assertEqual(default[3]["score"], 3)
        weighted = self.select(rows, weight=2)
        self.assertEqual(weighted, [dict(default[i], rank=n) for n, i in enumerate([3, 0, 1, 2], 1)])

    def test_weight_orders_watch_before_and_after_form_refresh(self):
        posts = [posting(1, 5), posting(2, 8, "Delta and Ledger."), posting(3, 9)]
        refreshed = [posting(1, 5), posting(2, 8), posting(3, 7, "Delta and Ledger.")]
        questions = forms.from_labels([{"label": "Resume", "type": "file", "required": True}])
        by_url = {post.url: post for post in refreshed}
        checked = []

        def check(job):
            checked.append(job["url"])
            return by_url[job["url"]], questions

        candidates = watch.Candidates([self.candidate(post, refine=True) for post in posts])
        with patch("jobbird.review.check_form", side_effect=check):
            jobs = self.select(candidates, weight=2)
        self.assertEqual(checked, [posts[i].url for i in (1, 0, 2)])
        self.assertEqual(names(jobs), ["3", "1", "2"])
        self.assertEqual([(j["score"], j["decision"]["minutes"]) for j in jobs],
                         [(3, 7), (1, 5), (1, 8)])

    def test_form_refresh_rechecks_mixed_priorities_before_each_sort(self):
        short = posting(1, 5, "No visa sponsorship.")
        long = posting(2, 9, "Delta and Ledger. No visa sponsorship.")
        questions = forms.from_labels([{"label": "Resume", "type": "file", "required": True}])
        for mixed_before in (True, False):
            with self.subTest(mixed_before=mixed_before):
                rows = [self.candidate(post, refine=True) for post in (short, long)]
                if mixed_before:
                    job = rows[1][1]
                    job["decision"] = priority.unconfirmed(job["decision"])
                checked = []

                def check(job):
                    checked.append(job["url"])
                    if mixed_before or job["url"] == long.url:
                        raise boards.BoardError("HTTP 404")
                    return short, questions

                with patch("jobbird.review.check_form", side_effect=check):
                    jobs = self.select(watch.Candidates(rows), weight=3)
                labels = [j["decision"]["priority"] for j in jobs]
                if mixed_before:
                    self.assertEqual(checked, [short.url, long.url])
                    self.assertEqual(labels, ["verify_opening", "verify_opening"])
                    self.assertEqual(names(jobs), ["2", "1"])
                else:
                    self.assertEqual(checked, [long.url, short.url])
                    self.assertEqual(labels, ["check_constraints", "verify_opening"])
                    self.assertEqual(names(jobs), ["1", "2"])

    def test_new_filters_weighted_history_and_duplicates_before_limit(self):
        posts = [posting(1, 5), posting(2, 7, "Delta and Ledger."), posting(3, 8, "Delta and Ledger.")]
        rows = [self.candidate(post) for post in posts]
        first = self.select(deepcopy(rows), new=True, limit=1, weight=2)
        self.assertEqual(first, [dict(rows[1][1], rank=1)])
        second = self.select(deepcopy(rows + [rows[2]]), new=True, limit=2, weight=2)
        self.assertEqual(second, [dict(rows[2][1], rank=1), dict(rows[0][1], rank=2)])
