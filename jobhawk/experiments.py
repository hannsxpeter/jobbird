"""Compare fixed strategies on explicit pairs, then check one winner on holdout."""

from itertools import permutations
import re

from . import tiebreak


_WEIGHTS = (0, 1, 2, 3, 5, 8, 13)
_STYLES = ("team_first", "example_first", "question_first")
_INVALID = "Invalid experiment. Check the track, pairs, IDs and split sizes."


def _fields(value, *names):
    if (type(value) is not dict or len(value) != len(names)
            or any(type(k) is not str or k not in names for k in value)):
        raise ValueError(_INVALID)


def _features(value):
    _fields(value, "minutes", "score")
    minutes, score = value["minutes"], value["score"]
    if (type(minutes) is not int or not 1 <= minutes <= 1440
            or type(score) is not int or not 0 <= score <= 1000):
        raise ValueError(_INVALID)
    return minutes, score


def _split(rows, minimum, track, ids):
    if type(rows) is not list or not minimum <= len(rows) <= 200:
        raise ValueError(_INVALID)
    pairs = []
    styles = set()
    for row in rows:
        _fields(row, "id", "preferred", "other")
        label = row["id"]
        if (type(label) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", label)
                or label.lower() in ids):
            raise ValueError(_INVALID)
        ids.add(label.lower())
        left, right = row["preferred"], row["other"]
        if track == "ranking":
            left, right = _features(left), _features(right)
        else:
            if any(type(style) is not str or style not in _STYLES for style in (left, right)):
                raise ValueError(_INVALID)
            styles.update((left, right))
        if left == right:
            raise ValueError(_INVALID)
        pairs.append((left, right))
    if track == "email" and len(styles) != len(_STYLES):
        raise ValueError(_INVALID)
    return pairs


def _correct(pairs, strategy):
    if type(strategy) is int:
        return sum(tiebreak.key(*left, strategy) < tiebreak.key(*right, strategy)
                   for left, right in pairs)
    return sum(strategy.index(left) < strategy.index(right) for left, right in pairs)


def run(spec):
    """Return aggregate counts only. Each split has at most 200 observations."""
    _fields(spec, "track", "train", "holdout")
    track = spec["track"]
    if type(track) is not str or track not in ("ranking", "email"):
        raise ValueError(_INVALID)
    ids = set()
    train = _split(spec["train"], 3, track, ids)
    holdout = _split(spec["holdout"], 2, track, ids)
    if track == "ranking":
        seen = {frozenset(pair) for pair in train}
        if any(frozenset(pair) in seen for pair in holdout):
            raise ValueError(_INVALID)
        strategies = _WEIGHTS
    else:
        strategies = [list(order) for order in permutations(_STYLES)]

    baseline = candidate = strategies[0]
    initial = best = _correct(train, baseline)
    trials = [{"strategy": baseline, "correct": initial, "status": "baseline"}]
    for strategy in strategies[1:]:
        correct = _correct(train, strategy)
        keep = correct > best
        trials.append({"strategy": strategy, "correct": correct, "status": "keep" if keep else "discard"})
        if keep:
            candidate, best = strategy, correct

    before = _correct(holdout, baseline)
    after = _correct(holdout, candidate) if best > initial else before
    promoted = False
    if best == initial:
        reason = "No strategy improved on training."
    elif after <= before:
        reason = "The candidate did not improve on holdout."
    elif track == "email" and any(candidate[0] not in {left for left, _ in pairs}
                                  for pairs in (train, holdout)):
        reason = "The top style needs a win in each split."
    else:
        promoted = True
        reason = "The candidate improved on both splits."
    if track == "email" and not promoted:
        reason = "No opening recommended. " + reason

    return {
        "track": track, "trials": trials, "baseline": baseline, "candidate": candidate,
        "selected": candidate if promoted else baseline, "promoted": promoted,
        "train": {"total": len(train), "baseline": initial, "candidate": best},
        "holdout": {"total": len(holdout), "baseline": before, "candidate": after},
        "reason": reason,
    }
