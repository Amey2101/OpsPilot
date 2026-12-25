"""The controlled vocabularies of the incident domain.

These are plain Python ``StrEnum`` members and deliberately import nothing.
That matters: the future LangGraph layer, the API schemas, and the application
services all need to speak about ``SEV1`` or ``MITIGATION_PENDING`` without
importing SQLAlchemy. If the enums lived in the ORM module, the domain would be
coupled to its own persistence technology.

``StrEnum`` (rather than ``Enum``) means the members are their own string value,
so serialising them to JSON is a no-op and Pydantic handles them natively.
"""

from enum import StrEnum


class Severity(StrEnum):
    """How badly the incident affects users.

    Declared from most to least urgent. Ordering is a presentation concern and
    is not relied upon by the database.
    """

    SEV1 = "SEV1"  # total outage / critical data loss
    SEV2 = "SEV2"  # major feature broken or severely degraded
    SEV3 = "SEV3"  # minor degradation, workaround exists
    SEV4 = "SEV4"  # cosmetic or internal-only impact


class IncidentStatus(StrEnum):
    """Where the incident is in its lifecycle.

    This is the persisted lifecycle only. The richer step-by-step progression of
    an investigation is future agent execution state, which is a different
    thing and deliberately not modelled here.
    """

    OPEN = "OPEN"  # just reported, not yet investigated
    INVESTIGATING = "INVESTIGATING"  # evidence is being gathered
    MITIGATION_PENDING = "MITIGATION_PENDING"  # mitigation proposed, awaiting approval
    MITIGATING = "MITIGATING"  # approved mitigation is being carried out
    VERIFYING = "VERIFYING"  # checking whether the mitigation worked
    RESOLVED = "RESOLVED"  # confirmed fixed
    CLOSED = "CLOSED"  # finished and archived
    FAILED = "FAILED"  # the incident could not be resolved this way


class EvidenceType(StrEnum):
    """The kind of observation an :class:`~app.infrastructure.database.models.Evidence`
    record holds.

    Evidence is an *observation*, never a conclusion. Every value here names a
    thing that was measured or read, not an inference drawn from it.
    """

    LOG = "LOG"
    METRIC = "METRIC"
    DEPLOYMENT = "DEPLOYMENT"
    RUNBOOK = "RUNBOOK"
    HISTORICAL_INCIDENT = "HISTORICAL_INCIDENT"
    HEALTH_CHECK = "HEALTH_CHECK"


class ActionStatus(StrEnum):
    """Lifecycle of a proposed remediation action.

    Nothing in this project executes actions yet. The vocabulary is defined now
    so that the persisted lifecycle is agreed before any automation is wired to
    it; only the early states are reachable today.
    """

    PENDING_APPROVAL = "PENDING_APPROVAL"  # proposed, no decision yet
    APPROVED = "APPROVED"  # a human said yes
    REJECTED = "REJECTED"  # a human said no
    EXECUTING = "EXECUTING"  # being carried out
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ApprovalDecision(StrEnum):
    """A human's answer on a proposed action."""

    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class VerificationStatus(StrEnum):
    """Outcome of checking whether a mitigation actually worked."""

    PENDING = "PENDING"
    SUCCESS = "SUCCESS"  # symptoms are gone
    FAILED = "FAILED"  # symptoms persist
    INCONCLUSIVE = "INCONCLUSIVE"  # not enough signal to tell
