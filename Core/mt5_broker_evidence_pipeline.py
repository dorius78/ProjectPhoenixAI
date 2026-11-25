"""PROJECT PHOENIX AI - Broker Evidence Pipeline V10.4.8.

Offline cryptographic verification and durable replay protection.

A successful local result is not authoritative broker authentication
and must never authorize trading.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)

from Core.mt5_broker_challenge_binding import (
    BrokerChallenge,
    ChallengeStatus,
    issue_broker_challenge,
    assess_challenge_response,
    _valid_utc,
)

from Core.mt5_broker_signed_payload import (
    SignedPayloadError,
    canonical_payload_digest,
)

from Core.mt5_broker_trust_registry import (
    BrokerTrustRegistry,
)

from Database.mt5_broker_challenge_store import (
    ChallengeStoreError,
    MT5BrokerChallengeStore,
)


class EvidencePipelineStatus(str, Enum):
    BLOCKED = "BLOCKED"
    OFFLINE_VERIFIED_AND_CONSUMED = (
        "OFFLINE_VERIFIED_AND_CONSUMED"
    )


@dataclass(frozen=True, slots=True)
class EvidencePipelineAssessment:
    status: EvidencePipelineStatus
    reason: str
    key_fingerprint: str | None = None
    payload_digest: str | None = None

    broker_verified: bool = field(
        default=False,
        init=False,
    )

    release_authorized: bool = field(
        default=False,
        init=False,
    )


def _blocked(reason):
    return EvidencePipelineAssessment(
        EvidencePipelineStatus.BLOCKED,
        reason,
    )


def issue_persistent_broker_challenge(
    *,
    store: MT5BrokerChallengeStore,
    source_id: str,
    account_scope_id: str,
    server_id: str,
    session_id: str,
    now: datetime,
) -> BrokerChallenge:
    """Return a challenge only after durable registration."""

    if type(store) is not MT5BrokerChallengeStore:
        raise ChallengeStoreError(
            "CHALLENGE_STORE_INVALID"
        )

    challenge = issue_broker_challenge(
        source_id=source_id,
        account_scope_id=account_scope_id,
        server_id=server_id,
        session_id=session_id,
        now=now,
    )

    store.register(
        challenge,
        now=now,
    )

    return challenge


def assess_and_consume_broker_evidence(
    evidence: BrokerProvenanceEvidence,
    *,
    store: MT5BrokerChallengeStore,
    registry: BrokerTrustRegistry,
    key_id: str,
    response_nonce: str,
    signature: bytes,
    evidence_content: bytes,
    now: datetime,
) -> EvidencePipelineAssessment:
    """Recover the expected challenge from storage.

    Validate the response and consume it once.
    Never produce operational authorization.
    """

    if type(store) is not MT5BrokerChallengeStore:
        return _blocked("CHALLENGE_STORE_INVALID")

    if type(registry) is not BrokerTrustRegistry:
        return _blocked("REGISTRY_INVALID")

    if type(evidence) is not BrokerProvenanceEvidence:
        return _blocked("EVIDENCE_INVALID")

    if not _valid_utc(now):
        return _blocked("ASSESSMENT_TIME_INVALID")

    try:
        challenge = store.get_pending(
            response_nonce,
            now=now,
        )

    except ChallengeStoreError:
        return _blocked(
            "PENDING_CHALLENGE_UNAVAILABLE"
        )

    assessment = assess_challenge_response(
        evidence,
        expected_challenge=challenge,
        registry=registry,
        key_id=key_id,
        response_nonce=response_nonce,
        signature=signature,
        evidence_content=evidence_content,
        now=now,
    )

    if assessment.status is not (
        ChallengeStatus.OFFLINE_BINDING_MATCH
    ):
        return _blocked(assessment.reason)

    try:
        digest = canonical_payload_digest(
            evidence,
            key_id=key_id,
            challenge_nonce=challenge.nonce,
        )

        store.consume(
            challenge,
            unique_reference=evidence.unique_reference,
            payload_digest=digest,
            now=now,
        )

    except SignedPayloadError:
        return _blocked(
            "CANONICAL_PAYLOAD_INVALID"
        )

    except ChallengeStoreError:
        return _blocked(
            "DURABLE_CONSUMPTION_NOT_CONFIRMED"
        )

    return EvidencePipelineAssessment(
        EvidencePipelineStatus.OFFLINE_VERIFIED_AND_CONSUMED,
        "OFFLINE_CONSUMED_AUTHORITY_UNVERIFIED",
        assessment.key_fingerprint,
        digest,
    )
