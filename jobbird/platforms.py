"""Public posting identities, applicant destinations and read-only guidance."""

from . import workable


BROWSER = {"lever": "Lever", "greenhouse": "Greenhouse", "ashby": "Ashby",
           "workable": "Workable", "workday": "Workday"}


def enrollment(values):
    if (type(values) is not list or not 1 <= len(values) <= len(BROWSER)
            or any(type(p) is not str or p not in BROWSER for p in values)
            or len(set(values)) != len(values)):
        raise ValueError("Choose each supported application platform at most once.")
    return values.copy()


def board(info):
    """Return the board identifier, never a display name from a search result."""
    if info["provider"] == "workday":
        from . import workday
        return workday.tenant(info["url"])
    if info["provider"] == "workable":
        return workable.account(info["url"])
    return info["slug"]


def verified_workday(decision, description):
    """A verified tenant job has a hosted route unless the employer directs otherwise."""
    from . import priority, routes

    if decision["route"] == "unknown" and not any(routes._posting(description)):
        plan = routes.recommend(description, provider="workday",
                                options=[dict(kind="form", preference="accepted", minutes=None)])
        decision.update(plan)
        decision["priority"] = priority.classify(decision["status"], decision["constraints"],
                                                  decision["fit"], "form", None)
        if decision["priority"] == "check_effort":
            decision["next_step"] = plan["approach"]


_HANDOFF = {
    "greenhouse": "Check the employer and posting ID. Use prepare to inspect published questions and upload requirements.",
    "ashby": "Check the job ID and location. Review the application tab for custom questions and attachments.",
    "lever": "Check the job ID, employer and location before considering the separate local apply command.",
    "workable": "Confirm the employer and job code on Workable. Check required documents and screening questions.",
    "workday": "Check the employer tenant and requisition number. Review imported work history in Candidate Home yourself.",
    "linkedin": "Check the role on the employer site. Open LinkedIn yourself to confirm whether Easy Apply is offered.",
}


def handoff(provider, decision):
    mode = "manual"
    instruction = _HANDOFF.get(provider, "Check the official employer page and instructions.")
    if decision["status"] == "closed":
        mode, instruction = "stop", "This opening appears closed."
    elif decision["constraints"] == "conflict":
        mode, instruction = "stop", "Resolve the conflicting requirement first. " + decision["constraint_reason"]
    elif decision["status"] != "open":
        mode = "verify"
    elif decision["route"] != "form":
        instruction = "Follow the employer's stated application route. " + decision["next_step"]
    elif provider in BROWSER:
        mode = "assisted"
        if provider != "lever":
            instruction += " Use local apply only for supported single-page guest forms."
    return {"mode": mode, "instructions": instruction}
