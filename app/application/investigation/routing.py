from app.application.investigation.state import InvestigationState


def route_after_hypothesis_validation(state: InvestigationState) -> str:
    """Route based on hypothesis validation."""

    if state["hypothesis_valid"]:
        return "valid"

    return "invalid"


def route_after_remediation_validation(state: InvestigationState) -> str:
    """Route based on remediation proposal validation and category."""

    if not state["remediation_valid"]:
        return "invalid"

    remediation = state["remediation"]

    if remediation["category"] == "INVESTIGATION":
        return "investigation"

    return "remediation"

def route_after_approval(state: InvestigationState) -> str:
    """Route based on the human approval decision."""

    if state["approval_status"] == "APPROVED":
        return "approved"

    return "rejected"
