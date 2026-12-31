"""Provider-specific application guidance for read-only reports."""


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
    elif provider == "lever":
        mode = "assisted"
    return {"mode": mode, "instructions": instruction}
