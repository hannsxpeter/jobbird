"""One decision tree for searches, form inspection and offline shortlists."""

from . import fit, routes


RANKING = ("Quick wins, worth investing, opportunistic, needs checking, skip for now, skip. "
           "Break ties by fit and estimated time, then matching terms.")
_PRIORITY = {"quick_win": 0, "worth_investing": 1, "opportunistic": 2, "skip_for_now": 4, "skip": 5}
_FIT = {"strong": 0, "moderate": 1, "unknown": 2, "weak": 3}
_CHECKS = {
    "verify_opening": "Verify the opening and deadline on the employer's careers page.",
    "check_constraints": "Confirm the unresolved requirement before investing time.",
    "check_fit": "Compare the main duties with concrete examples of your work.",
    "check_route": "Check which application route the employer accepts.",
    "check_effort": "Check the required steps and any assessment time before scheduling.",
    "skip_for_now": "Defer unless a shorter accepted route or stronger evidence emerges.",
}


def classify(status, constraints, fit, route, minutes):
    if status == "closed":
        return "skip"
    if status != "open":
        return "verify_opening"
    if constraints == "conflict":
        return "skip"
    if constraints != "clear":
        return "check_constraints"
    if fit == "weak":
        return "skip"
    if fit not in ("strong", "moderate"):
        return "check_fit"
    if route == "unknown":
        return "check_route"
    if minutes is None:
        return "check_effort"
    if fit == "strong":
        return "quick_win" if minutes <= 10 else "worth_investing"
    return "opportunistic" if minutes <= 10 else "skip_for_now"


def key(decision):
    """Use before source-specific tie breakers, deduplication and display limits."""
    return (_PRIORITY.get(decision["priority"], 3), _FIT[decision["fit"]],
            decision["minutes"] is None, decision["minutes"] or 0)


def evaluate(person, title, description, *, provider, status, location="", title_match=False,
             skills=None, questions=None, options=None, constraints=None):
    skills = skills or {}
    evidence = fit.assess(person, title, description, title_match=title_match,
                          matches=skills.get("matched", ()), missing=skills.get("not_seen", ()),
                          location=location, questions=questions)
    if evidence.pop("closed"):
        status = "closed"
    if constraints is not None and evidence["constraints"] != "conflict":
        evidence.update(constraints=constraints, constraint_reason={
            "clear": "Requirements marked as checked in the supplied evidence.",
            "conflict": "Supplied evidence indicates a firm conflict.",
            "check": "Supplied evidence flags an unresolved requirement.",
        }[constraints])
    plan = routes.recommend(description, provider=provider, questions=questions, options=options)
    label = classify(status, evidence["constraints"], evidence["fit"], plan["route"], plan["minutes"])
    if label == "skip":
        if status == "closed":
            step = "Skip this closed opening."
        elif evidence["constraints"] == "conflict":
            step = "Skip because of the conflicting requirement."
        else:
            step = "Prioritize openings with closer overlap in core responsibilities."
    else:
        step = _CHECKS.get(label, plan["approach"])
    return {"priority": label, "status": status, **evidence, **plan, "approach": step,
            "next_step": step}


def unconfirmed(decision):
    step = _CHECKS["verify_opening"]
    return {**decision, "status": "unverified", "priority": "verify_opening",
            "approach": step, "next_step": step}


def numbered(jobs):
    for number, job in enumerate(jobs, 1):
        job["rank"] = number
    return jobs


def describe(decision):
    def words(value):
        return value.replace("_", " ").capitalize()

    minutes = decision["minutes"]
    duration = f" | about {minutes} min" if minutes is not None else ""
    lines = [
        f"Priority | {words(decision['priority'])} | {words(decision['status'])}",
        f"Fit | {words(decision['fit'])} | {decision['fit_reason']}",
        f"Effort | {words(decision['effort'])}{duration} | {decision['effort_reason']}",
    ]
    if decision["constraint_reason"]:
        lines.append("Requirements | " + decision["constraint_reason"])
    if decision["route"] != "unknown":
        lines.append("Route | " + words(decision["route"]))
    lines.append("Next | " + decision["next_step"])
    return lines
