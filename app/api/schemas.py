from pydantic import BaseModel, Field


class IncidentRequest(BaseModel):
    incident_description: str = Field(
        min_length=10,
        description="Description of the production incident."
    )

    service: str = Field(
        min_length=1,
        description="Name of the affected service."
    )

class ApprovalRequest(BaseModel):
    approved: bool