from app.application.investigation.graph import investigation_graph


initial_state = {
    "incident_id": "INC-001",
    "incident_description": "Payment API returning HTTP 500 errors.",
    "evidence": [],
    "hypothesis": None,
    "hypothesis_valid": False,
    "remediation_valid": False,
    "status": "INVESTIGATING",
    "errors": [],
}


result = investigation_graph.invoke(initial_state)

print("\nCollected Evidence:")

for item in result["evidence"]:
    print(f"\nID: {item['id']}")
    print(f"Source: {item['source']}")
    print(f"Status: {item['status']}")
    print(f"Content: {item['content']}")

print("\nTotal evidence records:", len(result["evidence"]))

print("\nGenerated Hypothesis:")
print(result["hypothesis"])

print("\nHypothesis Valid:", result["hypothesis_valid"])

print("\nRemediation Proposal:")
print(result["remediation"])

print("\nRemediation Policy Valid:", result["remediation_valid"])