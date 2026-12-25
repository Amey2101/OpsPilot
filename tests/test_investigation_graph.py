from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command


def approval_node(state):
    decision = interrupt({
        "message": "Human approval required.",
        "proposal": state["proposal"],
    })

    return {
        "approval_status": (
            "APPROVED" if decision["approved"] else "REJECTED"
        )
    }


def build_test_graph():
    builder = StateGraph(dict)

    builder.add_node("request_approval", approval_node)

    builder.add_edge(START, "request_approval")
    builder.add_edge("request_approval", END)

    return builder.compile(checkpointer=InMemorySaver())


def test_approval_interrupt_and_resume():
    graph = build_test_graph()

    config = {
        "configurable": {
            "thread_id": "hitl-test-001"
        }
    }

    initial_state = {
        "proposal": {
            "action_type": "RESTART_SERVICE",
            "target": "payment-api",
        }
    }

    # Start execution
    result = graph.invoke(initial_state, config=config)

    # Verify that execution paused
    assert "__interrupt__" in result

    # Resume with human approval
    result = graph.invoke(
        Command(resume={"approved": True}),
        config=config,
    )

    assert result["approval_status"] == "APPROVED"

def test_approval_interrupt_and_rejection():
    graph = build_test_graph()

    config = {
        "configurable": {
            "thread_id": "hitl-test-002"
        }
    }

    initial_state = {
        "proposal": {
            "action_type": "RESTART_SERVICE",
            "target": "payment-api",
        }
    }

    result = graph.invoke(initial_state, config=config)

    assert "__interrupt__" in result

    result = graph.invoke(
        Command(resume={"approved": False}),
        config=config,
    )

    assert result["approval_status"] == "REJECTED"

def test_real_opsPilot_graph_interrupts_for_approval():
    from unittest.mock import patch

    from app.application.investigation.graph import (
        build_investigation_graph,
    )

    test_proposal = {
        "category": "REMEDIATION",
        "action_type": "RESTART_SERVICE",
        "target": "payment-api",
        "parameters": {
            "service": "payment-api",
        },
        "justification": "Controlled HITL test.",
        "expected_outcome": "Service restart is proposed.",
        "risk_level": "LOW",
    }

    test_hypothesis = {
        "cause": "Database connection pool exhaustion.",
        "confidence": 0.85,
        "supporting_evidence_ids": ["EV-001"],
        "contradicting_evidence_ids": [],
        "missing_information": [],
    }



    config = {
        "configurable": {
            "thread_id": "opspilot-hitl-001",
        }
    }

    with (
        patch(
            "app.application.investigation.graph.collect_logs",
            return_value={
                "evidence": [{
                    "id": "EV-001",
                    "source": "logs",
                    "status": "SUCCESS",
                    "content": "Database connection timeout.",
                }]
            },
        ),
        patch(
            "app.application.investigation.graph.collect_metrics",
            return_value={
                "evidence": [{
                    "id": "EV-002",
                    "source": "metrics",
                    "status": "SUCCESS",
                    "content": "Error rate elevated.",
                }]
            },
        ),
        patch(
            "app.application.investigation.graph.collect_deployments",
            return_value={
                "evidence": [{
                    "id": "EV-003",
                    "source": "deployments",
                    "status": "SUCCESS",
                    "content": "Recent deployment detected.",
                }]
            },
        ),
        patch(
            "app.application.investigation.graph.generate_hypothesis",
            return_value={"hypothesis": test_hypothesis},
        ),
        patch(
            "app.application.investigation.graph.generate_remediation",
            return_value={"remediation": test_proposal},
        ),
    ):
        checkpointer = InMemorySaver()
        graph = build_investigation_graph(checkpointer=checkpointer)
        initial_state = {
            "incident_id": "INC-HITL-001",
            "incident_description": "Production API is returning HTTP 500 errors.",
            "service": "payment-api",
            "evidence": [],
            "hypothesis": None,
            "remediation": None,
            "hypothesis_valid": False,
            "remediation_valid": False,
            "approval_status": "PENDING",
            "approval_decision": None,
            "status": "INVESTIGATING",
            "errors": [],
        }

        result = graph.invoke(initial_state, config=config)
        assert "__interrupt__" in result

        # Resume investigation after human approval
        resumed_result = graph.invoke(
            Command(resume={"approved": True}),
            config=config,
        )

    assert result["__interrupt__"]
    assert result["remediation_valid"] is True
    assert result["__interrupt__"][0].value["incident_id"] == "INC-HITL-001"
    assert result["remediation"]["action_type"] == "RESTART_SERVICE"

    assert resumed_result["approval_status"] == "APPROVED"
    assert resumed_result["approval_decision"] == {"approved": True}