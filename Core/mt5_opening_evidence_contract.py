
"""PROJECT PHOENIX AI - MT5 Opening Evidence Contract V10.4.5.

Offline-only evidence classification.
No broker authentication, order execution or reservation release.
"""

from dataclasses import dataclass
from enum import Enum


class OpeningEvidenceOrigin(str, Enum):
    SYNTHETIC_FIXTURE = "SYNTHETIC_FIXTURE"
    UNVERIFIED_EXTERNAL = "UNVERIFIED_EXTERNAL"


@dataclass(frozen=True, slots=True)
class OpeningEvidenceAssessment:
    status: str
    reason: str
    broker_verified: bool = False
    release_authorized: bool = False


def assess_opening_evidence(origin: OpeningEvidenceOrigin) -> OpeningEvidenceAssessment:
    """Classify evidence without granting operational authority."""

    if type(origin) is not OpeningEvidenceOrigin:
        return OpeningEvidenceAssessment(
            status="BLOCKED",
            reason="INVALID_EVIDENCE_ORIGIN",
        )

    if origin is OpeningEvidenceOrigin.SYNTHETIC_FIXTURE:
        return OpeningEvidenceAssessment(
            status="SYNTHETIC_ONLY",
            reason="BROKER_AUTHENTICITY_NOT_VERIFIED",
        )

    return OpeningEvidenceAssessment(
        status="BLOCKED",
        reason="EXTERNAL_EVIDENCE_NOT_AUTHENTICATED",
    )

def assess_combined_opening_evidence(
    origin: OpeningEvidenceOrigin,
    session_check: object,
    attestation_status: object,
    history_result: object,
) -> OpeningEvidenceAssessment:
    """Combine offline results without granting broker authority."""

    origin_result = assess_opening_evidence(origin)
    if origin_result.status != "SYNTHETIC_ONLY":
        return origin_result

    from Core.mt5_account_scope_binding import SessionBindingCheck
    from Core.mt5_session_attestation import AttestationStatus
    from Core.mt5_opening_reconciliation import OpeningHistoryResult

    if (
        type(session_check) is not SessionBindingCheck
        or session_check.status != "SYNTHETIC_MATCH"
    ):
        return OpeningEvidenceAssessment(
            status="BLOCKED",
            reason="SESSION_BINDING_NOT_MATCHED",
        )

    if (
        type(attestation_status) is not AttestationStatus
        or attestation_status is not AttestationStatus.SYNTHETIC_MATCH
    ):
        return OpeningEvidenceAssessment(
            status="BLOCKED",
            reason="SESSION_ATTESTATION_NOT_MATCHED",
        )

    if (
        type(history_result) is not OpeningHistoryResult
        or history_result.status != "SYNTHETIC_MATCH"
    ):
        return OpeningEvidenceAssessment(
            status="BLOCKED",
            reason="OPENING_HISTORY_NOT_MATCHED",
        )

    return OpeningEvidenceAssessment(
        status="SYNTHETIC_ONLY",
        reason="ALL_SYNTHETIC_CHECKS_PASSED_BROKER_NOT_VERIFIED",
    )
