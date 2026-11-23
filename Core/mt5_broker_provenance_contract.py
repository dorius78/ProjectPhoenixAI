
"""PROJECT PHOENIX AI - Broker Provenance Contract V10.4.6.

Offline-only assessment of declared provenance requirements.
Structural completeness is not broker authentication.
No MT5 connection, order execution, or operational release.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum


class ProvenanceStatus(str, Enum):
    BLOCKED = "BLOCKED"
    REQUIREMENTS_DECLARED = "REQUIREMENTS_DECLARED"


@dataclass(frozen=True, slots=True)
class BrokerProvenanceEvidence:
    source_id: str | None
    account_scope_id: str | None
    server_id: str | None
    session_id: str | None
    evidence_digest: str | None
    acquired_at: datetime | None
    unique_reference: str | None


@dataclass(frozen=True, slots=True)
class BrokerProvenanceAssessment:
    status: ProvenanceStatus
    issues: tuple[str, ...]
    broker_verified: bool = False
    release_authorized: bool = False


def assess_broker_provenance(
    evidence: BrokerProvenanceEvidence | None,
) -> BrokerProvenanceAssessment:
    """Check declared fields without authenticating their origin."""

    if type(evidence) is not BrokerProvenanceEvidence:
        return BrokerProvenanceAssessment(
            status=ProvenanceStatus.BLOCKED,
            issues=("EVIDENCE_MISSING_OR_INVALID",),
        )

    issues = []

    for field_name in (
        "source_id",
        "account_scope_id",
        "server_id",
        "session_id",
        "evidence_digest",
        "unique_reference",
    ):
        value = getattr(evidence, field_name)
        if type(value) is not str or not value.strip():
            issues.append(f"{field_name.upper()}_MISSING_OR_INVALID")

    timestamp = evidence.acquired_at

    if (
        type(timestamp) is not datetime
        or timestamp.utcoffset() != timedelta(0)
    ):
        issues.append("ACQUIRED_AT_INVALID_OR_NOT_UTC")
    else:
        try:
            timestamp.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            issues.append("ACQUIRED_AT_INVALID")

    if issues:
        return BrokerProvenanceAssessment(
            status=ProvenanceStatus.BLOCKED,
            issues=tuple(issues),
        )

    return BrokerProvenanceAssessment(
        status=ProvenanceStatus.REQUIREMENTS_DECLARED,
        issues=(),
    )
