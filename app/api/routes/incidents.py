from uuid import uuid4

from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from langgraph.types import Command

from app.api.schemas import IncidentRequest, ApprovalRequest


router = APIRouter(prefix="/incidents", tags=["incidents"])


class InvestigationResponse(BaseModel):
    incident_id: str
    status: str
    evidence: list[dict]
    hypothesis: dict | None
    remediation: dict | None
    approval_request: dict | None = None


@router.post("/investigate", response_model=InvestigationResponse)
async def investigate_incident(
    payload: IncidentRequest,
    request: Request,
):
    incident_id = str(uuid4())

    graph = request.app.state.investigation_graph

    initial_state = {
        "incident_id": incident_id,
        "incident_description": payload.incident_description,
        "service": payload.service,
        "evidence": [],
        "hypothesis": None,
        "remediation": None,
        "hypothesis_valid": False,
        "remediation_valid": False,
        "approval_status": "PENDING",
        "approval_decision": None,
        "execution_status": "NOT_STARTED",
        "execution_result": None,
        "verification_status": "NOT_STARTED",
        "verification_result": None,
        "status": "INVESTIGATING",
        "errors": [],
    }

    config = {
        "configurable": {
            "thread_id": incident_id
        }
    }

    result = await graph.ainvoke(
        initial_state,
        config=config,
    )

    # Check whether LangGraph paused for human approval.
    interrupts = result.get("__interrupt__", [])

    approval_request = None

    if interrupts:
        approval_request = interrupts[0].value
        status = "WAITING_FOR_APPROVAL"
    else:
        status = "COMPLETED"

    return InvestigationResponse(
        incident_id=incident_id,
        status=status,
        evidence=result.get("evidence", []),
        hypothesis=result.get("hypothesis"),
        remediation=result.get("remediation"),
        approval_request=approval_request,
    )


@router.post("/{incident_id}/approve", response_model=InvestigationResponse)
async def approve_incident(
    incident_id: str,
    payload: ApprovalRequest,
    request: Request,
):
    graph = request.app.state.investigation_graph

    config = {
        "configurable": {
            "thread_id": incident_id
        }
    }

    # Retrieve the persisted investigation state.
    snapshot = await graph.aget_state(config)

    # Reject unknown incidents.
    if not snapshot.values:
        raise HTTPException(
            status_code=404,
            detail="Incident not found.",
        )

    # Verify that the graph is paused at the approval node.
    waiting_for_approval = any(
        task.name == "request_approval" and task.interrupts
        for task in snapshot.tasks
    )

    if not waiting_for_approval:
        raise HTTPException(
            status_code=409,
            detail="Incident is not waiting for approval.",
        )

    # Resume the interrupted investigation.
    result = await graph.ainvoke(
        Command(resume=payload.model_dump()),
        config=config,
    )

    return InvestigationResponse(
        incident_id=incident_id,
        status=result.get("approval_status", "COMPLETED"),
        evidence=result.get("evidence", []),
        hypothesis=result.get("hypothesis"),
        remediation=result.get("remediation"),
        approval_request=None,
    )