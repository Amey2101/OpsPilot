from fastapi.testclient import TestClient
from types import SimpleNamespace
from app.main import app


class FakeGraph:
    async def ainvoke(self, state, config=None):
        return {
            **state,
            "evidence": [
                {
                    "evidence_id": "EV-001",
                    "source": "logs",
                    "content": "Database connection timeout",
                }
            ],
            "hypothesis": {
                "cause": "Database connection pool exhaustion.",
                "confidence": 0.85,
            },
            "remediation": None,
            "status": "INVESTIGATING",
        }


def test_investigate_incident_returns_response():
    app.state.investigation_graph = FakeGraph()

    client = TestClient(app)

    response = client.post(
        "/incidents/investigate",
        json={
            "incident_description": "Production API returning HTTP 500 errors",
            "service": "payment-api",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["incident_id"]
    assert data["status"] == "INVESTIGATING"
    assert len(data["evidence"]) == 1
    assert data["hypothesis"]["cause"] == (
        "Database connection pool exhaustion."
    )
    assert data["remediation"] is None
    assert data["approval_request"] is None


class FakeApprovalGraph:

    async def aget_state(self, config=None):
        return SimpleNamespace(
            values={
                "incident_id": config["configurable"]["thread_id"],
                "approval_status": "PENDING",
            },
            tasks=[
                SimpleNamespace(
                    name="request_approval",
                    interrupts=[object()],
                )
            ],
        )

    async def ainvoke(self, input_data, config=None):
        from langgraph.types import Command

        if isinstance(input_data, Command):
            return {
                "incident_id": config["configurable"]["thread_id"],
                "evidence": [
                    {"evidence_id": "EV-001"}
                ],
                "hypothesis": {
                    "cause": "Database connection pool exhaustion."
                },
                "remediation": {
                    "action_type": "RESTART_SERVICE"
                },
                "approval_status": (
                    "APPROVED"
                    if input_data.resume["approved"]
                    else "REJECTED"
                ),
            }

        return {
            **input_data,
            "evidence": [
                {"evidence_id": "EV-001"}
            ],
            "hypothesis": {
                "cause": "Database connection pool exhaustion."
            },
            "remediation": {
                "action_type": "RESTART_SERVICE"
            },
            "__interrupt__": [
                SimpleNamespace(
                    value={
                        "message": "Human approval required",
                        "proposed_action": "RESTART_SERVICE",
                    }
                )
            ],
        }

def test_investigation_waits_for_and_receives_approval():
    app.state.investigation_graph = FakeApprovalGraph()

    client = TestClient(app)

    investigation_response = client.post(
        "/incidents/investigate",
        json={
            "incident_description": "Production API returning HTTP 500 errors",
            "service": "payment-api",
        },
    )

    assert investigation_response.status_code == 200

    investigation_data = investigation_response.json()

    incident_id = investigation_data["incident_id"]

    assert investigation_data["status"] == "WAITING_FOR_APPROVAL"
    assert investigation_data["approval_request"] is not None

    approval_response = client.post(
        f"/incidents/{incident_id}/approve",
        json={"approved": True},
    )

    assert approval_response.status_code == 200

    approval_data = approval_response.json()

    assert approval_data["incident_id"] == incident_id
    assert approval_data["status"] == "APPROVED"
    assert approval_data["approval_request"] is None