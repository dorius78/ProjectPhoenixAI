"""PROJECT PHOENIX AI - Broker Authentication Requirements V10.4.7.

Offline requirements assessment only.
No broker authentication, MT5 connection, or trading authorization.
"""

from dataclasses import dataclass
from enum import Enum

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
    ProvenanceStatus,
    assess_broker_provenance,
)


class AuthenticationStatus(str, Enum):
    BLOCKED = "BLOCKED"
    REQUIREMENTS_INCOMPLETE = "REQUIREMENTS_INCOMPLETE"
    REQUIREMENTS_DECLARED = "REQUIREMENTS_DECLARED"


@dataclass(frozen=True, slots=True)
class AuthenticationRequirements:
    authoritative_source_defined: bool = False
    trusted_identity_verification_defined: bool = False
    authenticated_integrity_defined: bool = False
    session_binding_defined: bool = False
    freshness_policy_defined: bool = False
    anti_replay_policy_defined: bool = False


@dataclass(frozen=True, slots=True)
class AuthenticationAssessment:
    status: AuthenticationStatus
    issues: tuple[str, ...]
    broker_verified: bool = False
    release_authorized: bool = False


def assess_authentication_requirements(
    evidence: BrokerProvenanceEvidence | None,
    requirements: AuthenticationRequirements | None,
) -> AuthenticationAssessment:
    """Assess declared requirements, never authenticate a broker."""

    provenance = assess_broker_provenance(evidence)

    if provenance.status is not ProvenanceStatus.REQUIREMENTS_DECLARED:
        return AuthenticationAssessment(
            status=AuthenticationStatus.BLOCKED,
            issues=provenance.issues,
        )

    if type(requirements) is not AuthenticationRequirements:
        return AuthenticationAssessment(
            status=AuthenticationStatus.BLOCKED,
            issues=("AUTHENTICATION_REQUIREMENTS_MISSING_OR_INVALID",),
        )

    issues = []
    for field_name in AuthenticationRequirements.__dataclass_fields__:
        if getattr(requirements, field_name) is not True:
            issues.append(f"{field_name.upper()}_NOT_DEFINED")

    return AuthenticationAssessment(
        status=(
            AuthenticationStatus.REQUIREMENTS_INCOMPLETE
            if issues else AuthenticationStatus.REQUIREMENTS_DECLARED
        ),
        issues=tuple(issues),
    )