"""PROJECT PHOENIX AI - Broker Signature Assessment V10.4.8.

Offline integration of declared keys and signature verification.
No independent broker authentication or operational authorization.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)

from Core.mt5_broker_trust_registry import (
    BrokerTrustRegistry,
    TrustStatus,
)

from Core.mt5_broker_signature_verifier import (
    SignatureStatus,
    verify_broker_signature,
)


MAX_EVIDENCE_AGE = timedelta(seconds=60)


class BrokerSignatureStatus(str, Enum):
    BLOCKED = "BLOCKED"
    DECLARED_KEY_SIGNATURE_VALID = (
        "DECLARED_KEY_SIGNATURE_VALID"
    )


@dataclass(frozen=True, slots=True)
class BrokerSignatureAssessment:
    status: BrokerSignatureStatus
    reason: str
    key_fingerprint: str | None = None

    broker_verified: bool = field(
        default=False,
        init=False,
    )

    release_authorized: bool = field(
        default=False,
        init=False,
    )


def _blocked(reason):
    return BrokerSignatureAssessment(
        BrokerSignatureStatus.BLOCKED,
        reason,
    )


def _valid_utc(value):
    return (
        type(value) is datetime
        and value.tzinfo is timezone.utc
    )


def assess_registered_broker_signature(
    evidence: BrokerProvenanceEvidence,
    *,
    registry: BrokerTrustRegistry,
    key_id: str,
    challenge_nonce: str,
    signature: bytes,
    now: datetime,
) -> BrokerSignatureAssessment:
    """Verify against a declared registry key without granting trust."""

    if type(evidence) is not BrokerProvenanceEvidence:
        return _blocked("EVIDENCE_INVALID")

    if type(registry) is not BrokerTrustRegistry:
        return _blocked("REGISTRY_INVALID")

    if not _valid_utc(now):
        return _blocked("ASSESSMENT_TIME_INVALID")

    if not _valid_utc(evidence.acquired_at):
        return _blocked("EVIDENCE_TIME_INVALID")

    if evidence.acquired_at > now:
        return _blocked("EVIDENCE_FROM_FUTURE")

    if now - evidence.acquired_at > MAX_EVIDENCE_AGE:
        return _blocked("EVIDENCE_EXPIRED")

    trust = registry.resolve(
        source_id=evidence.source_id,
        key_id=key_id,
        server_id=evidence.server_id,
        now=now,
    )

    if trust.status is not TrustStatus.DECLARED_KEY_MATCH:
        return _blocked(trust.reason)

    record = trust.record

    if record is None:
        return _blocked("KEY_RECORD_MISSING")

    if not (
        record.valid_from
        <= evidence.acquired_at
        < record.valid_until
    ):
        return _blocked(
            "KEY_NOT_VALID_AT_EVIDENCE_TIME"
        )

    result = verify_broker_signature(
        evidence,
        key_id=key_id,
        challenge_nonce=challenge_nonce,
        public_key_bytes=record.public_key_bytes,
        signature=signature,
    )

    if result.status is not (
        SignatureStatus.SIGNATURE_VALID_UNTRUSTED
    ):
        return _blocked(result.reason)

    return BrokerSignatureAssessment(
        BrokerSignatureStatus.DECLARED_KEY_SIGNATURE_VALID,
        "DECLARED_KEY_SIGNATURE_VALID_AUTHORITY_UNVERIFIED",
        record.fingerprint,
    )
