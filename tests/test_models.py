"""Focused tests for the incident domain model.

These run against a real PostgreSQL, because the model uses features SQLite
does not have: JSONB, native ENUM columns, UUID primary keys and CHECK
constraints evaluated by the server. A test that passes on SQLite and fails on
PostgreSQL would be worse than no test.

Every test gets a session wrapped in a transaction that is rolled back, so the
tests are order-independent and leave nothing behind.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import (
    ActionStatus,
    ApprovalDecision,
    EvidenceType,
    IncidentStatus,
    Severity,
    VerificationStatus,
)
from app.infrastructure.database.models import (
    Action,
    Approval,
    AuditLog,
    Evidence,
    Hypothesis,
    Incident,
    Verification,
)


def make_incident(session: Session, **overrides) -> Incident:
    """Insert a minimal valid incident and return it."""
    values = {
        "title": "Checkout latency spike",
        "description": "p99 latency above 3s in the checkout flow.",
        "service": "checkout-api",
        "severity": Severity.SEV2,
    }
    values.update(overrides)

    incident = Incident(**values)
    session.add(incident)
    session.flush()

    return incident


# --- 1. incidents -----------------------------------------------------------


def test_incident_is_created_with_server_defaults(session: Session) -> None:
    incident = make_incident(session)

    session.commit()
    session.expire_all()

    stored = session.get(Incident, incident.id)
    assert stored is not None
    assert isinstance(stored.id, uuid.UUID)
    assert stored.title == "Checkout latency spike"
    assert stored.service == "checkout-api"
    # Defaults come from the database, not from Python.
    assert stored.status is IncidentStatus.OPEN
    assert stored.created_at is not None
    assert stored.updated_at is not None


def test_incident_description_is_optional(session: Session) -> None:
    incident = Incident(title="Alert fired", service="auth", severity=Severity.SEV3)
    session.add(incident)
    session.commit()

    assert incident.id is not None
    assert incident.description is None


# --- 2. evidence ------------------------------------------------------------


def test_evidence_references_an_incident(session: Session) -> None:
    incident = make_incident(session)
    evidence = Evidence(
        incident_id=incident.id,
        source="loki",
        evidence_type=EvidenceType.LOG,
        content='ERROR upstream timeout after 3000ms pod=checkout-api-7d9',
        evidence_metadata={"stream": "app/checkout", "line": 41},
    )
    session.add(evidence)
    session.commit()

    stored = session.get(Evidence, evidence.id)
    assert stored is not None
    assert stored.incident_id == incident.id
    assert stored.evidence_type is EvidenceType.LOG
    # The JSONB column is called `metadata` in the database...
    assert "metadata" in Evidence.__table__.columns
    # ...and round-trips as a dict through the attribute.
    assert stored.evidence_metadata == {"stream": "app/checkout", "line": 41}


# --- 3. hypotheses ----------------------------------------------------------


def test_hypothesis_references_an_incident(session: Session) -> None:
    incident = make_incident(session)
    hypothesis = Hypothesis(
        incident_id=incident.id,
        explanation="The 09:05 deployment of checkout-api v2.4.0 introduced a slow query.",
        confidence=0.82,
        supporting_evidence=["e1", "e2"],
        contradicting_evidence=[],
        missing_information=["before/after p99 comparison"],
    )
    session.add(hypothesis)
    session.commit()

    stored = session.get(Hypothesis, hypothesis.id)
    assert stored is not None
    assert stored.incident_id == incident.id
    assert stored.confidence == pytest.approx(0.82)
    assert stored.supporting_evidence == ["e1", "e2"]
    assert stored.contradicting_evidence == []


# --- 4. actions -------------------------------------------------------------


def test_action_references_an_incident(session: Session) -> None:
    incident = make_incident(session)
    action = Action(
        incident_id=incident.id,
        action_type="rollback_deployment",
        target="checkout-api:v2.4.0",
        parameters={"to_version": "v2.3.7"},
    )
    session.add(action)
    session.commit()

    stored = session.get(Action, action.id)
    assert stored is not None
    assert stored.incident_id == incident.id
    assert stored.action_type == "rollback_deployment"
    assert stored.parameters == {"to_version": "v2.3.7"}
    assert stored.status is ActionStatus.PENDING_APPROVAL
    # Nothing executes actions yet, so these stay empty.
    assert stored.result is None
    assert stored.approved_at is None
    assert stored.executed_at is None


# --- 5. approvals -----------------------------------------------------------


def test_approval_references_both_incident_and_action(session: Session) -> None:
    incident = make_incident(session)
    action = Action(
        incident_id=incident.id,
        action_type="rollback_deployment",
        target="checkout-api:v2.4.0",
    )
    session.add(action)
    session.flush()

    approval = Approval(
        incident_id=incident.id,
        action_id=action.id,
        decision=ApprovalDecision.APPROVED,
        decided_by="sre-oncall@example.com",
        reason="Error rate matches the deployment window.",
    )
    session.add(approval)
    session.commit()

    stored = session.get(Approval, approval.id)
    assert stored is not None
    assert stored.incident_id == incident.id
    assert stored.action_id == action.id
    assert stored.decision is ApprovalDecision.APPROVED
    assert stored.decided_at is not None


# --- 6. confidence validation -----------------------------------------------


@pytest.mark.parametrize("confidence", [-0.1, 1.1, 42.0])
def test_confidence_outside_zero_to_one_is_rejected(
    session: Session, confidence: float
) -> None:
    incident = make_incident(session)
    session.add(
        Hypothesis(
            incident_id=incident.id,
            explanation="Out-of-range confidence",
            confidence=confidence,
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()


@pytest.mark.parametrize("confidence", [0.0, 0.5, 1.0])
def test_confidence_boundaries_are_accepted(
    session: Session, confidence: float
) -> None:
    incident = make_incident(session)
    hypothesis = Hypothesis(
        incident_id=incident.id, explanation="Boundary value", confidence=confidence
    )
    session.add(hypothesis)
    session.flush()

    assert hypothesis.confidence == pytest.approx(confidence)


# --- 7. enum persistence ----------------------------------------------------


def test_enum_values_are_persisted_and_read_back(session: Session) -> None:
    incident = make_incident(session, severity=Severity.SEV1)
    evidence = Evidence(
        incident_id=incident.id,
        source="argocd",
        evidence_type=EvidenceType.DEPLOYMENT,
        content="checkout-api:v2.4.0 deployed at 09:05:12Z",
    )
    verification = Verification(
        incident_id=incident.id, status=VerificationStatus.INCONCLUSIVE
    )
    session.add_all([evidence, verification])
    session.commit()

    # Read the raw strings straight out of PostgreSQL, bypassing the ORM, so we
    # know what is really on disk and not just what the identity map is holding.
    raw = session.execute(
        select(Incident.__table__.c.severity, Incident.__table__.c.status).where(
            Incident.__table__.c.id == incident.id
        )
    ).one()
    assert raw.severity == "SEV1"
    assert raw.status == "OPEN"

    raw_verification = session.execute(
        select(Verification.__table__.c.status).where(
            Verification.__table__.c.id == verification.id
        )
    ).one()
    assert raw_verification.status == "INCONCLUSIVE"

    # And the ORM hydrates the Python enums back.
    session.expire_all()
    assert session.get(Incident, incident.id).severity is Severity.SEV1
    assert session.get(Evidence, evidence.id).evidence_type is EvidenceType.DEPLOYMENT
    assert (
        session.get(Verification, verification.id).status
        is VerificationStatus.INCONCLUSIVE
    )


def test_unknown_enum_value_is_rejected(session: Session) -> None:
    with pytest.raises((DBAPIError, ValueError)):
        session.execute(
            Incident.__table__.insert().values(
                id=uuid.uuid4(),
                title="Bad severity",
                service="checkout-api",
                severity="SEV9",
                status=IncidentStatus.OPEN.value,
            )
        )


# --- 8. relationships and referential integrity -----------------------------


def test_child_rows_are_navigable_from_the_incident(session: Session) -> None:
    incident = make_incident(session)
    evidence = Evidence(
        incident_id=incident.id,
        source="prometheus",
        evidence_type=EvidenceType.METRIC,
        content="p99_latency_seconds 3.4",
    )
    hypothesis = Hypothesis(
        incident_id=incident.id, explanation="Pool exhaustion", confidence=0.4
    )
    action = Action(
        incident_id=incident.id, action_type="scale_up", target="checkout-api"
    )
    session.add_all([evidence, hypothesis, action])
    session.flush()

    approval = Approval(
        incident_id=incident.id,
        action_id=action.id,
        decision=ApprovalDecision.REJECTED,
        decided_by="sre-oncall@example.com",
        reason="Too risky during peak traffic.",
    )
    verification = Verification(incident_id=incident.id)
    audit = AuditLog(
        incident_id=incident.id,
        event_type="incident.created",
        actor="system:alertmanager",
        details={"alert": "CheckoutLatencyHigh", "runbook": "RB-114"},
    )
    session.add_all([approval, verification, audit])
    session.commit()
    session.expire_all()

    # Parent -> children
    loaded = session.get(Incident, incident.id)
    assert [e.id for e in loaded.evidence] == [evidence.id]
    assert [h.id for h in loaded.hypotheses] == [hypothesis.id]
    assert [a.id for a in loaded.actions] == [action.id]
    assert [a.id for a in loaded.approvals] == [approval.id]
    assert [v.id for v in loaded.verifications] == [verification.id]
    assert [a.id for a in loaded.audit_logs] == [audit.id]

    # Children -> parent, plus the nested Action -> Approval hop
    assert session.get(Evidence, evidence.id).incident.id == incident.id
    assert session.get(Approval, approval.id).action.id == action.id
    assert session.get(Action, action.id).approvals[0].id == approval.id
    assert session.get(AuditLog, audit.id).details == {
        "alert": "CheckoutLatencyHigh",
        "runbook": "RB-114",
    }


def test_evidence_cannot_reference_a_missing_incident(session: Session) -> None:
    session.add(
        Evidence(
            incident_id=uuid.uuid4(),  # never inserted
            source="loki",
            evidence_type=EvidenceType.LOG,
            content="orphan",
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()


def test_deleting_an_incident_cascades_to_children(session: Session) -> None:
    incident = make_incident(session)
    action = Action(
        incident_id=incident.id, action_type="drain_node", target="node-3"
    )
    session.add(action)
    session.flush()
    approval = Approval(
        incident_id=incident.id,
        action_id=action.id,
        decision=ApprovalDecision.APPROVED,
        decided_by="sre-oncall@example.com",
    )
    session.add(approval)
    session.commit()

    session.delete(incident)
    session.commit()

    assert session.get(Action, action.id) is None
    assert session.get(Approval, approval.id) is None
