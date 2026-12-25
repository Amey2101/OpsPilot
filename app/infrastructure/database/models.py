"""SQLAlchemy 2.x mapping for the incident domain.

Design rules for this module:

* Typed 2.x mappings only: ``Mapped[...]`` + ``mapped_column(...)``. No
  ``Column()``, no ``declarative_base()`` mixins.
* One class per table. The incident record is deliberately *not* a wide table
  holding all investigation data -- evidence, hypotheses, actions, approvals,
  verifications and audit entries are separate entities with their own
  lifetimes and their own foreign keys.
* These classes describe *persistence shape* only. The enums that carry domain
  meaning live in :mod:`app.domain.enums`; behaviour is added later in the
  application layer, not here.
"""

from datetime import datetime
from typing import Any
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.enums import (
    ActionStatus,
    ApprovalDecision,
    EvidenceType,
    IncidentStatus,
    Severity,
    VerificationStatus,
)
from app.infrastructure.database.base import Base

__all__ = [
    "Action",
    "Approval",
    "AuditLog",
    "Evidence",
    "Hypothesis",
    "Incident",
    "Verification",
]

# Every timestamp is declared the same way: timezone-aware, so UTC comparisons
# are never ambiguous, and defaulted by the database clock rather than by Python.


class Incident(Base):
    """The incident record: the root aggregate that everything hangs off.

    One row per incident. It carries identity and lifecycle, not findings.
    """

    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("length(btrim(title)) > 0", name="ck_incidents_title_not_empty"),
        CheckConstraint("length(btrim(service)) > 0", name="ck_incidents_service_not_empty"),
        # Incident lists are almost always filtered by service or by status.
        Index("ix_incidents_service", "service"),
        Index("ix_incidents_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # Optional: an alert-driven incident can arrive with a title and nothing
    # else, and a description may be written later by a human.
    description: Mapped[str | None] = mapped_column(Text)
    service: Mapped[str] = mapped_column(String(100), nullable=False)
    severity: Mapped[Severity] = mapped_column(
        SAEnum(Severity, name="severity"), nullable=False
    )
    status: Mapped[IncidentStatus] = mapped_column(
        SAEnum(IncidentStatus, name="incident_status"),
        nullable=False,
        server_default=IncidentStatus.OPEN.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    evidence: Mapped[list["Evidence"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
    hypotheses: Mapped[list["Hypothesis"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
    actions: Mapped[list["Action"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
    approvals: Mapped[list["Approval"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
    verifications: Mapped[list["Verification"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )


class Evidence(Base):
    """A single observation gathered while investigating.

    Evidence records what was *seen*: a log line, a metric sample, a deployment
    event. It never records an inference. The distinction is the point of the
    model -- a hypothesis may cite evidence, but evidence cannot quietly
    become a conclusion.

    ``evidence_metadata`` is the Python-side attribute name for the ``metadata``
    column. ``metadata`` cannot be used as an attribute name on a declarative
    class because it would shadow ``DeclarativeBase.metadata``, which Alembic
    reads to autogenerate migrations. The database column is still ``metadata``.
    """

    __tablename__ = "evidence"
    __table_args__ = (
        CheckConstraint("length(btrim(content)) > 0", name="ck_evidence_content_not_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Which system the observation came from, e.g. "loki", "prometheus", "argocd".
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    evidence_type: Mapped[EvidenceType] = mapped_column(
        SAEnum(EvidenceType, name="evidence_type"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default="{}",
    )
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    incident: Mapped[Incident] = relationship(back_populates="evidence")


class Hypothesis(Base):
    """A candidate explanation for the incident, and how sure we are of it.

    Kept separate from Evidence on purpose: a hypothesis is a *conclusion*, and
    it must be re-evaluable, citable and retractable. If hypotheses were stored
    as evidence they could not be distinguished from raw observations, and the
    audit trail would lose the difference between "we saw X" and "we think X
    caused Y".

    The three JSONB lists hold ids of the Evidence rows that support, contradict
    or are still missing. Storing them as JSONB is a deliberate v1 shortcut:
    the database cannot enforce referential integrity inside a JSONB array. A
    join table (``hypothesis_evidence``) is the right answer once hypotheses
    start being queried or cited across incidents, and the migration to it is
    local to this entity.
    """

    __tablename__ = "hypotheses"
    __table_args__ = (
        # Confidence is a probability: 0.0 means "no confidence at all", 1.0
        # means "certain". Anything outside that range is meaningless, so the
        # database rejects it. PostgreSQL also rejects NaN here, because NaN
        # sorts above every other float.
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_hypotheses_confidence_range",
        ),
        CheckConstraint(
            "jsonb_typeof(supporting_evidence) = 'array'",
            name="ck_hypotheses_supporting_is_array",
        ),
        CheckConstraint(
            "jsonb_typeof(contradicting_evidence) = 'array'",
            name="ck_hypotheses_contradicting_is_array",
        ),
        CheckConstraint(
            "jsonb_typeof(missing_information) = 'array'",
            name="ck_hypotheses_missing_information_is_array",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    supporting_evidence: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    contradicting_evidence: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    missing_information: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    incident: Mapped[Incident] = relationship(back_populates="hypotheses")


class Action(Base):
    """A proposed remediation step.

    This model only *records* actions. OpsPilot does not execute anything yet:
    `executed_at` and `result` exist so the lifecycle is persisted in a stable
    shape, and they stay NULL until execution is implemented.

    `action_type` is a free-text column rather than an enum on purpose. The
    vocabulary of remediations (roll back a deployment, restart a pod, drain a
    node, scale a pool) is open-ended and owned by whatever tool performs the
    action, so an enum here would turn every new remediation type into a
    migration.
    """

    __tablename__ = "actions"
    __table_args__ = (
        CheckConstraint("length(btrim(action_type)) > 0", name="ck_actions_type_not_empty"),
        CheckConstraint("length(btrim(target)) > 0", name="ck_actions_target_not_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    status: Mapped[ActionStatus] = mapped_column(
        SAEnum(ActionStatus, name="action_status"),
        nullable=False,
        server_default=ActionStatus.PENDING_APPROVAL.value,
    )
    # NULL until the action has actually run.
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    incident: Mapped[Incident] = relationship(back_populates="actions")
    approvals: Mapped[list["Approval"]] = relationship(back_populates="action")


class Approval(Base):
    """A human decision about a proposed action.

    Carries both `incident_id` and `action_id`. The incident reference is
    redundant -- the action already belongs to an incident -- but it makes
    "every decision ever made on this incident" a single indexed lookup, which
    is the query an incident review needs.

    A consequence of that redundancy is that nothing stops an Approval from
    pointing at an incident other than the action's own incident. Closing that
    hole needs a composite foreign key or a trigger; it is not worth the
    ceremony until an approval workflow actually exists to be wrong.
    """

    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint("length(btrim(decided_by)) > 0", name="ck_approvals_decider_not_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("actions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision: Mapped[ApprovalDecision] = mapped_column(
        SAEnum(ApprovalDecision, name="approval_decision"), nullable=False
    )
    # Identity of the human, e.g. "alice@corp.com" or an SSO subject.
    decided_by: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    incident: Mapped[Incident] = relationship(back_populates="approvals")
    action: Mapped[Action] = relationship(back_populates="approvals")


class Verification(Base):
    """Whether a mitigation actually resolved the incident.

    Separate from Action because "the command succeeded" and "the service
    recovered" are different claims. A rollback can execute perfectly and still
    leave users broken, and only Verification records that distinction.
    """

    __tablename__ = "verifications"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(observations) = 'array' OR observations IS NULL",
            name="ck_verifications_observations_shape",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[VerificationStatus] = mapped_column(
        SAEnum(VerificationStatus, name="verification_status"),
        nullable=False,
        server_default=VerificationStatus.PENDING.value,
    )
    # Free-form observations about the outcome. A list so several signals can be
    # recorded against one verification; NULL while it is still PENDING.
    observations: Mapped[list[str] | None] = mapped_column(JSONB)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    incident: Mapped[Incident] = relationship(back_populates="verifications")


class AuditLog(Base):
    """An append-only record of something that happened to an incident.

    Kept deliberately generic: `event_type` is free text rather than an enum
    because the set of events grows with every capability the agent gains, and
    a closed enum would mean a migration for each one.

    `actor` says who or what caused the event -- "user:alice",
    "agent:investigator", "system:alertmanager". Nothing in the code base is
    responsible for mutating or deleting these rows; that is a policy decision
    for when authentication and retention rules exist.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint("length(btrim(event_type)) > 0", name="ck_audit_logs_event_type_not_empty"),
        CheckConstraint("length(btrim(actor)) > 0", name="ck_audit_logs_actor_not_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    incident: Mapped[Incident] = relationship(back_populates="audit_logs")
