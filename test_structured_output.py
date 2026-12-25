from pydantic import BaseModel, Field
from langchain_ollama import ChatOllama


# 1. Define the structured output schema

class Hypothesis(BaseModel):
    cause: str

    confidence: float = Field(
        description="Confidence score between 0.0 and 1.0, not a percentage. For example, 0.8 means 80%.",
        ge=0.0,
        le=1.0
    )

    supporting_evidence_ids: list[str]
    contradicting_evidence_ids: list[str]
    missing_information: list[str]


# 2. Configure the LLM

llm = ChatOllama(
    model="llama3.2:latest",
    base_url="http://localhost:11434"
)

structured_llm = llm.with_structured_output(Hypothesis)


# 3. Simulate evidence collected by OpsPilot tools

evidence = [
    {
        "id": "EV-001",
        "source": "logs",
        "status": "SUCCESS",
        "content": "Payment API returning HTTP 500 errors."
    },
    {
        "id": "EV-002",
        "source": "metrics",
        "status": "SUCCESS",
        "content": "Error rate increased from 2% to 45%."
    },
    {
        "id": "EV-003",
        "source": "deployments",
        "status": "SUCCESS",
        "content": "Version 2.4 deployed five minutes before errors started."
    }
]


# 4. Generate a hypothesis using the collected evidence

prompt = f"""
You are an SRE incident investigation assistant.

Analyze this production incident using ONLY the supplied evidence.

Evidence:
{evidence}

Generate a possible root cause.

Rules:
1. Do not invent observations.
2. supporting_evidence_ids must contain IDs from the supplied evidence.
3. contradicting_evidence_ids must contain IDs from the supplied evidence.
4. Do not invent evidence IDs.
5. If information is unavailable, mention it under missing_information.
6. Confidence must be between 0.0 and 1.0.
7. Do not treat correlation as confirmed causation.
8. Return empty evidence ID lists if no evidence supports or contradicts the hypothesis.
"""

result = structured_llm.invoke(prompt)


# 5. Display the generated hypothesis

print("\nGenerated hypothesis:")
print(result)

print("\nResult type:")
print(type(result))


# 6. Validate the hypothesis against actual collected evidence

def validate_hypothesis(hypothesis, evidence):

    available_ids = {
        item["id"]
        for item in evidence
        if item["status"] == "SUCCESS"
    }

    referenced_ids = (
        hypothesis.supporting_evidence_ids
        + hypothesis.contradicting_evidence_ids
    )

    for evidence_id in referenced_ids:
        if evidence_id not in available_ids:
            print("Invalid evidence ID:", evidence_id)
            return False

    return True


# 7. Execute validation

is_valid = validate_hypothesis(result, evidence)

print("\nHypothesis validation:", is_valid)