"""Run offline experiments and apply an opt-in result for just one report."""

import json
from pathlib import Path

from . import experiments


def _unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError("Repeated field.")
    return obj


def _read(path):
    limit = 512 * 1024
    try:
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) <= limit:
            return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (OSError, ValueError, RecursionError):
        pass
    raise ValueError("Cannot read feedback. Use a UTF-8 JSON object up to 512 KiB with unique fields.")


def command(output, *, path=None, feedback=None, demo=False):
    report = {"mode": "autoresearch", "sample": demo, "results": [], "errors": []}
    try:
        if demo:
            examples = Path(__file__).with_name("examples")
            inputs = [_read(examples / name) for name in ("ranking.json", "email.json")]
        else:
            inputs = [_read(path) if path is not None else feedback]
        report["results"] = [experiments.run(spec) for spec in inputs]
    except ValueError as exc:
        report["errors"].append(str(exc))
    output(report)
    return 2 if report["errors"] else 0


def configure(report, path, feedback):
    """Recompute from labels. Do not accept a strategy or a saved report as input."""
    if path is None and feedback is None:
        return 0
    result = experiments.run(_read(path) if path is not None else feedback)
    if result["track"] != "ranking":
        raise ValueError("Use ranking feedback for a job search. Test email choices with autoresearch.")
    report["experiment"] = result
    weight = result["selected"]
    if weight:
        report["ranking"] = (
            f"Within the same priority and fit, prefer known effort. For eligible ties, "
            f"subtract {weight} minutes per matched term for sorting only. Time estimates stay unchanged."
        )
    return weight


def _strategy(value):
    return " > ".join(value) if isinstance(value, list) else f"{value} min per match"


def summary(result):
    def counts(split):
        row = result[split]
        return f"{row['baseline']}/{row['total']} to {row['candidate']}/{row['total']}"

    return (f"Train {counts('train')} | Holdout {counts('holdout')} | "
            f"Default vs candidate. {result['reason']}")


def render(report):
    lines = ["Jobbird autoresearch | " + ("Fictional examples" if report["sample"] else "Offline preferences")]
    lines.extend("Error | " + message for message in report["errors"])
    for result in report["results"]:
        lines.extend(["", f"{result['track']} | Preferred choices matched in training"])
        for trial in result["trials"]:
            lines.append(f"  {trial['status']:8} {trial['correct']}/{result['train']['total']}  "
                         f"{_strategy(trial['strategy'])}")
        lines.extend(["Candidate | " + _strategy(result["candidate"]), summary(result)])
        if result["promoted"]:
            lines.append("Recommendation | " + _strategy(result["selected"]))
        else:
            lines.append("Keep the default.")
    if report["results"]:
        lines.append("\nNo settings changed. These counts measure preferences only.")
    return "\n".join(lines)
