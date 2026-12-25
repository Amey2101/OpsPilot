from langgraph.graph import StateGraph, START, END

from app.application.investigation.state import InvestigationState

from app.application.investigation.nodes import (
    collect_logs,
    collect_metrics,
    collect_deployments,
    generate_hypothesis,
    validate_hypothesis,
    generate_remediation,
    validate_remediation_node,
    request_approval,
    execute_remediation_node,
    verify_remediation_node,
)

from app.application.investigation.routing import (
    route_after_hypothesis_validation,
    route_after_remediation_validation,
    route_after_approval,
)

def build_investigation_graph(checkpointer=None):

    builder = StateGraph(InvestigationState)

    # Register nodes
    builder.add_node("collect_logs", collect_logs)
    builder.add_node("collect_metrics", collect_metrics)
    builder.add_node("collect_deployments", collect_deployments)

    builder.add_node("generate_hypothesis", generate_hypothesis)
    builder.add_node("validate_hypothesis", validate_hypothesis)

    builder.add_node("generate_remediation", generate_remediation)
    builder.add_node("validate_remediation", validate_remediation_node)
    builder.add_node("request_approval", request_approval)
    builder.add_node("execute_remediation", execute_remediation_node)
    builder.add_node("verify_remediation", verify_remediation_node)

    # Parallel evidence collection
    builder.add_edge(START, "collect_logs")
    builder.add_edge(START, "collect_metrics")
    builder.add_edge(START, "collect_deployments")

    # Fan-in
    builder.add_edge("collect_logs", "generate_hypothesis")
    builder.add_edge("collect_metrics", "generate_hypothesis")
    builder.add_edge("collect_deployments", "generate_hypothesis")

    # Hypothesis validation
    builder.add_edge("generate_hypothesis", "validate_hypothesis")

    builder.add_conditional_edges(
        "validate_hypothesis",
        route_after_hypothesis_validation,
        {
            "valid": "generate_remediation",
            "invalid": END,
        },
    )

    # Remediation validation
    builder.add_edge("generate_remediation", "validate_remediation")

    builder.add_conditional_edges(
        "validate_remediation",
        route_after_remediation_validation,
        {
            "investigation": END,
            "remediation": "request_approval",
            "invalid": END,
        },
    )

    builder.add_conditional_edges(
        "request_approval",
        route_after_approval,
        {
            "approved": "execute_remediation",
            "rejected": END,
        },
    )

    builder.add_edge("execute_remediation", "verify_remediation")
    builder.add_edge("verify_remediation", END)

    return builder.compile(checkpointer=checkpointer)
