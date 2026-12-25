import operator
from typing import Annotated, TypedDict


class InvestigationState(TypedDict):
    # Incident identification
    incident_id: str
    incident_description: str
    service: str

    # Evidence collected from observability sources
    evidence: Annotated[list[dict], operator.add]

    # Root cause analysis
    hypothesis: dict | None
    remediation: dict | None
    hypothesis_valid: bool
    remediation_valid: bool

    # Human-in-the-loop approval
    approval_status: str
    approval_decision: dict | None

    # Remediation execution
    execution_status: str
    execution_result: dict | None

    # Post-remediation verification
    verification_status: str
    verification_result: dict | None

    # Workflow tracking
    status: str
    errors: Annotated[list[str], operator.add]