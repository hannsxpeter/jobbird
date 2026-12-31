"""Fictional pairwise preferences for the offline experiment loop."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from jobhawk import experiments, tiebreak


TEAM, EXAMPLE, QUESTION = "team_first", "example_first", "question_first"


def pair(label, preferred, other):
    return {"id": label, "preferred": preferred, "other": other}


def job(minutes, score):
    return {"minutes": minutes, "score": score}


def ranking():
    return {
        "track": "ranking",
        "train": [pair("Private_A", job(11, 2), job(10, 0)),
                  pair("B", job(14, 2), job(10, 0)),
                  pair("C", job(10, 0), job(16, 1))],
        "holdout": [pair("D-1", job(8, 2), job(3, 0)),
                    pair("E", job(1, 1000), job(1, 0))],
    }


def email():
    return {
        "track": "email",
        "train": [pair("A", QUESTION, EXAMPLE), pair("B", QUESTION, TEAM),
                  pair("C", EXAMPLE, TEAM)],
        "holdout": [pair("D", QUESTION, TEAM), pair("E", EXAMPLE, TEAM)],
    }


class ExperimentTests(unittest.TestCase):
    def test_ranking_strict_improvements_and_shared_tiebreak(self):
        spec = ranking()
        original = deepcopy(spec)
        report = experiments.run(spec)
        self.assertEqual(report, {
            "track": "ranking",
            "trials": [{"strategy": weight, "correct": count, "status": status}
                       for weight, count, status in [
                           (0, 1, "baseline"), (1, 2, "keep"), (2, 2, "discard"),
                           (3, 3, "keep"), (5, 3, "discard"), (8, 2, "discard"),
                           (13, 2, "discard")]],
            "baseline": 0, "candidate": 3, "selected": 3, "promoted": True,
            "train": {"total": 3, "baseline": 1, "candidate": 3},
            "holdout": {"total": 2, "baseline": 1, "candidate": 2},
            "reason": "The candidate improved on both splits.",
        })
        self.assertEqual(experiments.run(spec), report)
        self.assertEqual(spec, original)

    def test_holdout_loss_or_tie_cannot_change_search_or_promote(self):
        reference = experiments.run(ranking())
        # Weight 5 would win the second holdout, but training fixed weight 3.
        for left, right, baseline in [(job(3, 0), job(8, 2), 2), (job(12, 1), job(8, 0), 1)]:
            spec = ranking()
            spec["holdout"][0] = pair("D", left, right)
            report = experiments.run(spec)
            for field in ("trials", "candidate", "train"):
                self.assertEqual(report[field], reference[field])
            self.assertEqual(report["holdout"], {"total": 2, "baseline": baseline, "candidate": 1})
            self.assertFalse(report["promoted"])
            self.assertEqual(report["selected"], 0)

    def test_training_ties_stay_at_baseline(self):
        spec = ranking()
        spec["train"] = [pair(i, job(1, 1), job(2, 1)) for i in "abc"]
        report = experiments.run(spec)
        self.assertEqual(report["candidate"], 0)
        self.assertFalse(report["promoted"])
        self.assertEqual(report["train"], {"total": 3, "baseline": 3, "candidate": 3})
        self.assertEqual(report["holdout"], {"total": 2, "baseline": 1, "candidate": 1})

    def test_email_permutations_and_repeatability(self):
        report = experiments.run(email())
        self.assertEqual(report["trials"], [
            {"strategy": [TEAM, EXAMPLE, QUESTION], "correct": 0, "status": "baseline"},
            {"strategy": [TEAM, QUESTION, EXAMPLE], "correct": 1, "status": "keep"},
            {"strategy": [EXAMPLE, TEAM, QUESTION], "correct": 1, "status": "discard"},
            {"strategy": [EXAMPLE, QUESTION, TEAM], "correct": 2, "status": "keep"},
            {"strategy": [QUESTION, TEAM, EXAMPLE], "correct": 2, "status": "discard"},
            {"strategy": [QUESTION, EXAMPLE, TEAM], "correct": 3, "status": "keep"},
        ])
        self.assertEqual(report["selected"], [QUESTION, EXAMPLE, TEAM])
        self.assertEqual(report["holdout"], {"total": 2, "baseline": 0, "candidate": 2})
        self.assertTrue(report["promoted"])
        report["selected"].clear()
        self.assertEqual(experiments.run(email())["selected"], [QUESTION, EXAMPLE, TEAM])

    def test_email_winless_top_blocks_promotion_without_reselection(self):
        spec = email()
        spec["holdout"] = [pair("D", EXAMPLE, QUESTION), pair("E", EXAMPLE, TEAM),
                           pair("F", EXAMPLE, TEAM)]
        report = experiments.run(spec)
        self.assertEqual(report["holdout"], {"total": 3, "baseline": 1, "candidate": 2})
        self.assertEqual(report["candidate"], [QUESTION, EXAMPLE, TEAM])
        self.assertEqual(report["selected"], [TEAM, EXAMPLE, QUESTION])
        self.assertFalse(report["promoted"])
        self.assertIn("No opening recommended", report["reason"])

    def test_email_fallback_is_no_recommendation_when_baseline_has_no_training_wins(self):
        spec = email()
        spec["holdout"] = [pair("D", QUESTION, EXAMPLE), pair("E", TEAM, QUESTION)]
        report = experiments.run(spec)
        self.assertEqual(report["holdout"], {"total": 2, "baseline": 1, "candidate": 1})
        self.assertEqual(report["selected"], [TEAM, EXAMPLE, QUESTION])
        self.assertFalse(report["promoted"])
        self.assertIn("No opening recommended", report["reason"])

    def test_maximum_work_scores_only_two_holdout_strategies_after_training(self):
        spec = {"track": "ranking",
                "train": [pair(f"t{i}", job(4, 1), job(1, 0)) for i in range(200)],
                "holdout": [pair(f"h{i}", job(1440, 1000), job(1, 0)) for i in range(200)]}
        spec["train"][0]["id"] = "x" * 48
        with patch.object(tiebreak, "key", wraps=tiebreak.key) as key:
            report = experiments.run(spec)
        self.assertEqual(report["selected"], 5)
        self.assertEqual([call.args for call in key.call_args_list], [
            (minutes, score, weight)
            for weights, left in [((0, 1, 2, 3, 5, 8, 13), (4, 1)), ((0, 5), (1440, 1000))]
            for weight in weights for _ in range(200) for minutes, score in (left, (1, 0))
        ])

    def invalid(self, spec):
        with self.assertRaises(ValueError) as error:
            experiments.run(spec)
        self.assertEqual(str(error.exception), "Invalid experiment. Check the track, pairs, IDs and split sizes.")

    def test_exact_objects_lists_and_split_sizes(self):
        spec = ranking()
        for bad in (None, [], {}, {"track": "ranking"}, dict(spec, secret="private"),
                    dict(spec, track=[]), dict(spec, track="Ranking"), dict(spec, train=tuple(spec["train"]))):
            self.invalid(bad)
        for split in ("train", "holdout"):
            self.invalid({**spec, split: spec[split][1:]})
            self.invalid({**spec, split: [pair(str(i), job(2, 3), job(1, 4)) for i in range(201)]})
        row = spec["train"][0]
        for bad in (None, [], {"id": "A"}, dict(row, body="private"),
                    dict(row, preferred=row["other"]), dict(row, other="private")):
            self.invalid(dict(spec, train=[bad, *spec["train"][1:]]))

    def test_ids_and_cross_split_feature_leakage(self):
        for label in ("", "x" * 49, "a.b", "á", "x\n", "a b", True, 5, [], "e", "pRIVATE_a"):
            spec = ranking()
            spec["holdout"][0]["id"] = label
            self.invalid(spec)
        for left, right in [(job(11, 2), job(10, 0)), (job(10, 0), job(11, 2))]:
            spec = ranking()
            spec["holdout"][0] = pair("unrelated", left, right)
            self.invalid(spec)

    def test_exact_integer_ranking_features(self):
        for value in (None, [], {"minutes": 1}, dict(job(1, 2), text="private"),
                      job(True, 3), job(1, False), job(2.0, 3), job(2, 3.0), job("1", 2),
                      job(0, 2), job(1441, 1), job(1, -1), job(2, 1001)):
            spec = ranking()
            spec["holdout"][1]["other"] = value
            self.invalid(spec)

    def test_email_styles_are_distinct_known_and_all_present_in_each_split(self):
        for value in (None, [], True, "Private message", "Team_first", TEAM):
            spec = email()
            spec["holdout"][0]["preferred"] = value
            self.invalid(spec)
        for split in ("train", "holdout"):
            spec = email()
            spec[split] = [pair(row["id"], EXAMPLE, TEAM) for row in spec[split]]
            self.invalid(spec)
