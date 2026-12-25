from typing import Annotated, TypedDict
import operator

from pydantic import BaseModel, Field
from langchain_core.messages import ToolMessage, AIMessage
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langchain_ollama import ChatOllama

from app.tools.observability import get_logs


# ============================================================
# 1. HYPOTHESIS SCHEMA
# ============================================================

class Hypothesis(BaseModel):
    cause: str

    confidence: float = Field(
        description="Confidence score between 0.0 and 1.0",
        ge=0.0,
        le=1.0
    )

    supporting_evidence_ids: list[str]
    contradicting_evidence_ids: list[str]
    missing_information: list[str]


# ============================================================
# 2. LLM CONFIGURATION
# ============================================================

llm = ChatOllama(
    model="llama3.2:latest",
    base_url="http://localhost:11434"
)

structured_llm = llm.with_structured_output(Hypothesis)


# ============================================================
# 3. TOOL CONFIGURATION
# ============================================================

MAX_TOOL_ITERATIONS = 3

tools = [get_logs]

tool_registry = {
    tool.name: tool
    for tool in tools
}


# ============================================================
# 4. REDUCER EXPERIMENT
# ============================================================

first_evidence = [
    {"source": "logs", "status": "SUCCESS"}
]

second_evidence = [
    {"source": "metrics", "status": "SUCCESS"}
]

combined = operator.add(first_evidence, second_evidence)

print("\nReducer test:")
print(combined)


# ============================================================
# 5. EVIDENCE GRAPH STATE
# ============================================================

class EvidenceState(TypedDict):
    evidence: Annotated[list[dict], operator.add]
    analysis_iterations: int
    hypothesis: Hypothesis | None
    hypothesis_valid: bool


# ============================================================
# 6. EVIDENCE COLLECTION NODES
# ============================================================

def collect_logs(state: EvidenceState):
    print("Collecting logs...")

    return {
        "evidence": [{
            "id": "EV-001",
            "source": "logs",
            "status": "SUCCESS",
            "content": "Payment API is returning HTTP 500 errors."
        }]
    }


def collect_metrics(state: EvidenceState):
    print("Collecting metrics...")

    return {
        "evidence": [{
            "id": "EV-002",
            "source": "metrics",
            "status": "SUCCESS",
            "content": "Payment API error rate increased from 2% to 45%."
        }]
    }


def collect_deployments(state: EvidenceState):
    print("Collecting deployment information...")

    return {
        "evidence": [{
            "id": "EV-003",
            "source": "deployments",
            "status": "SUCCESS",
            "content": (
                "Version 2.4 was deployed five minutes before "
                "HTTP 500 errors started."
            )
        }]
    }


# ============================================================
# 7. EVIDENCE ANALYSIS
# ============================================================

def analyze_evidence(state: EvidenceState):
    print("\nAnalyzing collected evidence...")

    evidence = state["evidence"]

    for item in evidence:
        print(f"Source: {item['source']}")
        print(f"Status: {item['status']}")

    print("Total evidence sources:", len(evidence))

    return {
        "analysis_iterations": state["analysis_iterations"] + 1
    }


def collect_more(state: EvidenceState):
    print("\nMore evidence is required.")
    return {}


def sufficient_evidence(state: EvidenceState):
    print("\nEvidence collection is sufficient.")
    return {}


MAX_ANALYSIS_ITERATIONS = 3


def route_after_analysis(state: EvidenceState):
    evidence = state["evidence"]

    if len(evidence) >= 3:
        return "sufficient_evidence"

    if state["analysis_iterations"] >= MAX_ANALYSIS_ITERATIONS:
        return "investigation_limit_reached"

    return "collect_more"


def investigation_limit_reached(state: EvidenceState):
    print("\nInvestigation stopped: maximum analysis iterations reached.")
    return {}


# ============================================================
# 8. HYPOTHESIS GENERATION NODE
# ============================================================

def generate_hypothesis(state: EvidenceState):

    print("\nGenerating root cause hypothesis...")

    evidence = state["evidence"]

    prompt = f"""
    You are an SRE incident investigation assistant.

    Analyze this production incident using ONLY the supplied evidence.

    Evidence:
    {evidence}

    Generate a possible root cause.

    Rules:
    1. Do not invent observations.
    2. supporting_evidence_ids must contain IDs from supplied evidence.
    3. contradicting_evidence_ids must contain IDs from supplied evidence.
    4. Do not invent evidence IDs.
    5. If information is unavailable, mention it under missing_information.
    6. Confidence must be between 0.0 and 1.0.
    7. Do not treat correlation as confirmed causation.
    8. Return empty evidence ID lists if no evidence supports or contradicts
       the hypothesis.
    """

    hypothesis = structured_llm.invoke(prompt)

    print("\nGenerated hypothesis:")
    print(hypothesis)

    return {
        "hypothesis": hypothesis
    }


# ============================================================
# 9. HYPOTHESIS VALIDATION NODE
# ============================================================

def validate_hypothesis(state: EvidenceState):

    print("\nValidating hypothesis evidence references...")

    hypothesis = state["hypothesis"]
    evidence = state["evidence"]

    available_ids = {
        item["id"]
        for item in evidence
        if item["status"] == "SUCCESS"
    }

    referenced_ids = (
        hypothesis.supporting_evidence_ids
        + hypothesis.contradicting_evidence_ids
    )

    is_valid = True

    for evidence_id in referenced_ids:

        if evidence_id not in available_ids:
            print("Invalid evidence ID:", evidence_id)
            is_valid = False

    if is_valid:
        print("All referenced evidence IDs are valid.")

    return {
        "hypothesis_valid": is_valid
    }


# ============================================================
# 10. BUILD EVIDENCE GRAPH
# ============================================================

evidence_graph = StateGraph(EvidenceState)

# Register nodes
evidence_graph.add_node("collect_logs", collect_logs)
evidence_graph.add_node("collect_metrics", collect_metrics)
evidence_graph.add_node("collect_deployments", collect_deployments)

evidence_graph.add_node("analyze_evidence", analyze_evidence)
evidence_graph.add_node("collect_more", collect_more)
evidence_graph.add_node("sufficient_evidence", sufficient_evidence)
evidence_graph.add_node(
    "investigation_limit_reached",
    investigation_limit_reached
)

evidence_graph.add_node("generate_hypothesis", generate_hypothesis)
evidence_graph.add_node("validate_hypothesis", validate_hypothesis)


# Parallel evidence collection
evidence_graph.add_edge(START, "collect_logs")
evidence_graph.add_edge(START, "collect_metrics")
evidence_graph.add_edge(START, "collect_deployments")

# Fan-in
evidence_graph.add_edge("collect_logs", "analyze_evidence")
evidence_graph.add_edge("collect_metrics", "analyze_evidence")
evidence_graph.add_edge("collect_deployments", "analyze_evidence")


# Conditional routing
evidence_graph.add_conditional_edges(
    "analyze_evidence",
    route_after_analysis,
    {
        "collect_more": "collect_more",
        "sufficient_evidence": "sufficient_evidence",
        "investigation_limit_reached": "investigation_limit_reached"
    }
)

# Investigation loop
evidence_graph.add_edge("collect_more", "analyze_evidence")

# Hypothesis generation and validation
evidence_graph.add_edge("sufficient_evidence", "generate_hypothesis")
evidence_graph.add_edge("generate_hypothesis", "validate_hypothesis")
evidence_graph.add_edge("validate_hypothesis", END)

# Investigation limit exit
evidence_graph.add_edge("investigation_limit_reached", END)


# Compile
evidence_app = evidence_graph.compile()


# Execute evidence graph
evidence_result = evidence_app.invoke({
    "evidence": [],
    "analysis_iterations": 0,
    "hypothesis": None,
    "hypothesis_valid": False
})


print("\nFinal accumulated evidence:")
print(evidence_result["evidence"])

print("\nFinal hypothesis:")
print(evidence_result["hypothesis"])

print("\nHypothesis validation result:")
print(evidence_result["hypothesis_valid"])


# ============================================================
# 11. MAIN AGENT GRAPH STATE
# ============================================================

class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    incident_id: str
    tool_iterations: int
    evidence: Annotated[list[dict], operator.add]
    status: str


llm_with_tools = llm.bind_tools(tools)


# ============================================================
# 12. LLM NODE
# ============================================================

def call_llm(state: AgentState):

    print("Investigating incident:", state["incident_id"])

    response = llm_with_tools.invoke(state["messages"])

    print("LLM requested tools:", bool(response.tool_calls))

    if not response.tool_calls:

        print("Collected evidence:", state["evidence"])

        if any(
            item.get("status") == "NO_DATA"
            for item in state["evidence"]
        ):

            print("No data available from the evidence source")

            return {
                "messages": [
                    AIMessage(
                        content=(
                            "Investigation incomplete: no log data was "
                            "returned for the requested service. "
                            "The root cause cannot be determined from "
                            "the available evidence."
                        )
                    )
                ],
                "status": "INSUFFICIENT_EVIDENCE"
            }

    return {
        "messages": [response]
    }


# ============================================================
# 13. CONDITIONAL ROUTING
# ============================================================

def should_continue(state: AgentState):

    iterations = state["tool_iterations"]
    last_message = state["messages"][-1]

    print("Tool iterations:", iterations)

    if last_message.tool_calls:

        if iterations >= MAX_TOOL_ITERATIONS:
            return "budget_exhausted"

        return "tools"

    return "end"


# ============================================================
# 14. TOOL EXECUTION NODE
# ============================================================

def execute_tool(state: AgentState):

    last_message = state["messages"][-1]

    new_evidence = []
    tool_messages = []

    for tool_call in last_message.tool_calls:

        tool = tool_registry.get(tool_call["name"])

        if tool is None:

            tool_messages.append(
                ToolMessage(
                    content=f"Unknown tool: {tool_call['name']}",
                    tool_call_id=tool_call["id"]
                )
            )

            continue

        try:

            result = tool.invoke(tool_call["args"])

            print("Result type:", type(result))
            print("Result status:", result.status)
            print("Result logs:", result.logs)

            new_evidence.append(result.model_dump())

            print("Actual tool result:", result)

        except Exception as e:

            tool_messages.append(
                ToolMessage(
                    content=f"Tool failed: {e}",
                    tool_call_id=tool_call["id"]
                )
            )

            continue

        tool_messages.append(
            ToolMessage(
                content=result,
                tool_call_id=tool_call["id"]
            )
        )

    new_iteration = state["tool_iterations"] + 1

    return {
        "messages": tool_messages,
        "tool_iterations": new_iteration,
        "evidence": new_evidence
    }


# ============================================================
# 15. BUDGET EXHAUSTION NODE
# ============================================================

def handle_budget_exhaustion(state: AgentState):

    message = (
        "Investigation incomplete: the tool-execution budget was exhausted. "
        "The available evidence is insufficient to determine the root cause."
    )

    return {
        "messages": [AIMessage(content=message)],
        "status": "BUDGET_EXHAUSTED"
    }


# ============================================================
# 16. BUILD MAIN AGENT GRAPH
# ============================================================

graph = StateGraph(AgentState)

graph.add_node("llm", call_llm)
graph.add_node("tools", execute_tool)
graph.add_node("budget_exhausted", handle_budget_exhaustion)

graph.add_edge(START, "llm")

graph.add_conditional_edges(
    "llm",
    should_continue,
    {
        "tools": "tools",
        "budget_exhausted": "budget_exhausted",
        "end": END
    }
)

graph.add_edge("tools", "llm")
graph.add_edge("budget_exhausted", END)


# Compile
app = graph.compile()


# ============================================================
# 17. EXECUTE MAIN AGENT GRAPH
# ============================================================

result = app.invoke({
    "messages": [
        {
            "role": "user",
            "content": "Check the recent logs for the payment-api service."
        }
    ],
    "incident_id": "INC-001",
    "tool_iterations": 0,
    "evidence": [],
    "status": "INVESTIGATING"
})

print("\nFinal main agent state:")
print(result)
