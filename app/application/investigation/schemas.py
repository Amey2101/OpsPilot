from pydantic import BaseModel, Field
from enum import StrEnum


class ActionCategory(StrEnum):
    INVESTIGATION = "INVESTIGATION"
    REMEDIATION = "REMEDIATION"


class RiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

class RootCauseHypothesis(BaseModel):
    cause: str = Field(
        description="The suspected technical root cause of the incident.",
        min_length=10
    )

    confidence: float = Field(
        description="Confidence score between 0.0 and 1.0.",
        ge=0.0,
        le=1.0
    )

    supporting_evidence_ids: list[str] = Field(
        description="IDs of evidence records supporting this hypothesis."
    )

    contradicting_evidence_ids: list[str] = Field(
        description="IDs of evidence records contradicting this hypothesis."
    )

    missing_information: list[str] = Field(
        description="Additional information needed to confirm the hypothesis."
    )

class RemediationProposal(BaseModel):
    category: ActionCategory

    action_type: str = Field(
        description="Specific investigation or remediation action."
    )

    target: str

    parameters: dict

    justification: str = Field(min_length=10)

    expected_outcome: str

    risk_level: RiskLevel