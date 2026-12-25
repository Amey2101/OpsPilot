from uuid import uuid4
from langgraph.types import interrupt
from langchain_ollama import ChatOllama
from app.tools.remediation import (
    execute_remediation,
    verify_remediation,
)
from app.application.investigation.schemas import RootCauseHypothesis
from app.application.investigation.schemas import RemediationProposal
from app.application.investigation.state import InvestigationState
from app.application.investigation.policies import validate_remediation
from app.tools.observability import (
    get_logs,
    get_metrics,
    get_deployments,
)

llm = ChatOllama(
    model="llama3.2:latest",
    base_url="http://172.19.0.1:11435",
)

structured_llm = llm.with_structured_output(RootCauseHypothesis)
remediation_llm = llm.with_structured_output(RemediationProposal)

def collect_logs(state: InvestigationState) -> dict:
    """Collect application logs."""

    result = get_logs.invoke({
        "service": state["service"]
    })

    evidence = [{
        "id": f"EV-{uuid4().hex[:8]}",
        "source": "logs",
        "status": result.status,
        "content": result.logs,
    }]

    return {"evidence": evidence}


def collect_metrics(state: InvestigationState) -> dict:
    """Collect application metrics."""

    result = get_metrics.invoke({
        "service": state["service"]
    })

    evidence = [{
        "id": f"EV-{uuid4().hex[:8]}",
        "source": "metrics",
        "status": result.status,
        "content": result.metrics,
    }]

    return {"evidence": evidence}


def collect_deployments(state: InvestigationState) -> dict:
    """Collect deployment history."""

    result = get_deployments.invoke({
        "service": state["service"]
    })

    evidence = [{
        "id": f"EV-{uuid4().hex[:8]}",
        "source": "deployments",
        "status": result.status,
        "content": result.deployments,
    }]

    return {"evidence": evidence}

def generate_hypothesis(state: InvestigationState) -> dict:
    """Generate a structured root-cause hypothesis from collected evidence."""

    evidence = state["evidence"]

    prompt = f"""
    You are an experienced Site Reliability Engineer investigating
    a production incident.

    Incident:
    {state['incident_description']}

    Available evidence:
    {evidence}

    Analyze the evidence and identify the most plausible technical cause.

    Rules:
    1. Use only the supplied evidence.
    2. Do not invent observations or evidence IDs.
    3. Distinguish correlation from causation.
    4. Reference evidence IDs that genuinely support or contradict
       your hypothesis.
    5. If the root cause cannot be determined, explain the uncertainty.
    6. Populate every required field meaningfully.
    7. Confidence must be between 0.0 and 1.0.
    8. Missing information should identify what additional investigation
       would help confirm the hypothesis.
    """

    hypothesis = structured_llm.invoke(prompt)

    return {
        "hypothesis": hypothesis.model_dump()
    }

def validate_hypothesis(state: InvestigationState) -> dict:
    """Validate evidence references and basic hypothesis completeness."""

    hypothesis = state["hypothesis"]
    evidence = state["evidence"]

    available_ids = {
        item["id"]
        for item in evidence
        if item["status"] == "SUCCESS"
    }

    referenced_ids = (
        hypothesis["supporting_evidence_ids"]
        + hypothesis["contradicting_evidence_ids"]
    )

    valid_references = all(
        evidence_id in available_ids
        for evidence_id in referenced_ids
    )

    complete_hypothesis = (
        bool(hypothesis["cause"].strip())
        and len(hypothesis["cause"]) >= 10
        and bool(hypothesis["supporting_evidence_ids"])
    )

    is_valid = valid_references and complete_hypothesis

    return {
        "hypothesis_valid": is_valid
    }

def generate_remediation(state: InvestigationState) -> dict:
    """Generate a remediation proposal based on the validated hypothesis."""

    prompt = f"""
    You are an experienced Site Reliability Engineer.

    Incident:
    {state['incident_description']}

    Root cause hypothesis:
    {state['hypothesis']}

    Available evidence:
    {state['evidence']}

    Generate a safe and technically reasonable remediation proposal.

    RULES:

    1. Base your proposal only on the supplied evidence.
    2. Do not claim the root cause is confirmed.
    3. If evidence is insufficient for corrective action,
       recommend further investigation.
    4. Choose exactly one category and its corresponding action:

       INVESTIGATION:
       - INSPECT_DATABASE_CONNECTIONS
       - INSPECT_DEPLOYMENT_CONFIGURATION
       - INSPECT_APPLICATION_LOGS

       REMEDIATION:
       - ROLLBACK_DEPLOYMENT
       - RESTART_SERVICE
       - SCALE_REPLICAS

    5. The category must match the action_type.
    6. Never invent action types outside this list.
    7. Prefer reversible and low-risk actions.
    8. Do not execute the proposed action.

    ACTION PARAMETER CONTRACT:

    INSPECT_DATABASE_CONNECTIONS:
        {{"service": "payment-api"}}

    INSPECT_DEPLOYMENT_CONFIGURATION:
        {{"service": "payment-api", "version": "<version>"}}
        Version is optional.

    INSPECT_APPLICATION_LOGS:
        {{"service": "payment-api"}}

    ROLLBACK_DEPLOYMENT:
        {{"service": "payment-api", "version": "<version>"}}

    RESTART_SERVICE:
        {{"service": "payment-api"}}

    SCALE_REPLICAS:
        {{"service": "payment-api", "replicas": <integer>}}

    IMPORTANT:
    - Use ONLY the parameter names specified above.
    - Do not put investigation questions inside parameters.
    - Put missing information in the justification.
    - Never invent additional parameter names.
    - Return exactly one proposal matching the required schema.
    """

    proposal = remediation_llm.invoke(prompt)

    return {
        "remediation": proposal.model_dump(mode="json")
    }

def validate_remediation_node(state: InvestigationState) -> dict:
    """Validate the proposed action against application policy."""

    is_valid = validate_remediation(
        state["remediation"],
        expected_service=state["service"],
    )

    return {
        "remediation_valid": is_valid
    }

def request_approval(state: InvestigationState) -> dict:
    """
    Pause the workflow and request human approval
    before executing a remediation action.
    """

    proposal = state["remediation"]

    # Pause execution and wait for a human decision.
    decision = interrupt({
        "message": "Human approval required before remediation.",
        "incident_id": state["incident_id"],
        "incident_description": state["incident_description"],
        "proposed_action": proposal,
    })

    # Validate the human response.
    if (
        not isinstance(decision, dict)
        or type(decision.get("approved")) is not bool
    ):
        raise ValueError(
            "Invalid approval response. Expected {'approved': bool}."
        )

    approval_status = (
        "APPROVED" if decision["approved"] else "REJECTED"
    )

    return {
        "approval_status": approval_status,
        "approval_decision": decision,
    }

def execute_remediation_node(state: InvestigationState) -> dict:
    """Execute remediation only after explicit human approval."""

    if state["approval_status"] != "APPROVED":
        raise ValueError("Remediation cannot execute without approval.")

    if not state["remediation_valid"]:
        raise ValueError("Cannot execute an invalid remediation proposal.")

    result = execute_remediation(
        proposal=state["remediation"],
        expected_service=state["service"],
    )

    return {
        "execution_status": result["status"],
        "execution_result": result,
    }

def verify_remediation_node(state: InvestigationState) -> dict:
    """Verify that the approved remediation achieved its outcome."""

    if state["execution_status"] != "SUCCESS":
        return {
            "verification_status": "FAILED",
            "verification_result": {
                "error": "Remediation execution did not succeed."
            },
        }

    result = verify_remediation(
        service=state["service"],
    )

    return {
        "verification_status": result["status"],
        "verification_result": result,
    }