"""PROJECT PHOENIX AI - Broker Challenge Binding V10.4.8.

Offline challenge, session and content binding.
No persistent replay protection or broker authentication.
No operational authorization.
"""

import hashlib
import hmac
import re
import secrets

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)

from Core.mt5_broker_trust_registry import (
    BrokerTrustRegistry,
)

from Core.mt5_broker_signature_assessment import (
    BrokerSignatureStatus,
    assess_registered_broker_signature,
)


CHALLENGE_TTL = timedelta(seconds=60)
MAX_CONTENT_BYTES = 1024 * 1024

_TOKEN = re.compile(r"[A-Za-z0-9_.:@-]{1,256}")
_DIGEST = re.compile(r"[0-9a-f]{64}")

IDENTITY_FIELDS = (
    "source_id",
    "account_scope_id",
    "server_id",
    "session_id",
)


def _valid_token(value):
    return (
        type(value) is str
        and _TOKEN.fullmatch(value) is not None
    )


def _valid_digest(value):
    return (
        type(value) is str
        and _DIGEST.fullmatch(value) is not None
    )


def _valid_utc(value):
    return (
        type(value) is datetime
        and value.tzinfo is timezone.utc
    )


class ChallengeError(ValueError):
    """Invalid challenge configuration."""


class ChallengeStatus(str, Enum):
    BLOCKED = "BLOCKED"
    OFFLINE_BINDING_MATCH = "OFFLINE_BINDING_MATCH"


@dataclass(frozen=True, slots=True)
class BrokerChallenge:
    source_id: str
    account_scope_id: str
    server_id: str
    session_id: str
    nonce: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class ChallengeAssessment:
    status: ChallengeStatus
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
    return ChallengeAssessment(
        ChallengeStatus.BLOCKED,
        reason,
    )


def _valid_challenge(challenge):
    if type(challenge) is not BrokerChallenge:
        return False

    if not all(
        _valid_token(getattr(challenge, name))
        for name in IDENTITY_FIELDS
    ):
        return False

    if not _valid_digest(challenge.nonce):
        return False

    if not (
        _valid_utc(challenge.issued_at)
        and _valid_utc(challenge.expires_at)
    ):
        return False

    return (
        challenge.expires_at - challenge.issued_at
        == CHALLENGE_TTL
    )


def issue_broker_challenge(
    *,
    source_id,
    account_scope_id,
    server_id,
    session_id,
    now,
) -> BrokerChallenge:

    if not all(
        _valid_token(value)
        for value in (
            source_id,
            account_scope_id,
            server_id,
            session_id,
        )
    ):
        raise ChallengeError(
            "CHALLENGE_IDENTITY_INVALID"
        )

    if not _valid_utc(now):
        raise ChallengeError(
            "CHALLENGE_TIME_INVALID"
        )

    try:
        expires_at = now + CHALLENGE_TTL
    except OverflowError as exc:
        raise ChallengeError(
            "CHALLENGE_EXPIRY_INVALID"
        ) from exc

    return BrokerChallenge(
        source_id=source_id,
        account_scope_id=account_scope_id,
        server_id=server_id,
        session_id=session_id,
        nonce=secrets.token_hex(32),
        issued_at=now,
        expires_at=expires_at,
    )


def assess_challenge_response(
    evidence: BrokerProvenanceEvidence,
    *,
    expected_challenge: BrokerChallenge,
    registry: BrokerTrustRegistry,
    key_id: str,
    response_nonce: str,
    signature: bytes,
    evidence_content: bytes,
    now: datetime,
) -> ChallengeAssessment:

    if not _valid_challenge(expected_challenge):
        return _blocked("CHALLENGE_INVALID")

    if type(evidence) is not BrokerProvenanceEvidence:
        return _blocked("EVIDENCE_INVALID")

    if not _valid_utc(now):
        return _blocked("ASSESSMENT_TIME_INVALID")

    if now < expected_challenge.issued_at:
        return _blocked("CHALLENGE_NOT_YET_VALID")

    if now >= expected_challenge.expires_at:
        return _blocked("CHALLENGE_EXPIRED")

    if not _valid_digest(response_nonce):
        return _blocked("RESPONSE_NONCE_INVALID")

    if not hmac.compare_digest(
        response_nonce,
        expected_challenge.nonce,
    ):
        return _blocked("CHALLENGE_NONCE_MISMATCH")

    for name in IDENTITY_FIELDS:
        value = getattr(evidence, name)

        if (
            not _valid_token(value)
            or value != getattr(
                expected_challenge, name
            )
        ):
            return _blocked(
                f"{name.upper()}_MISMATCH"
            )

    if not _valid_utc(evidence.acquired_at):
        return _blocked("EVIDENCE_TIME_INVALID")

    if evidence.acquired_at < expected_challenge.issued_at:
        return _blocked("EVIDENCE_PREDATES_CHALLENGE")

    if evidence.acquired_at > now:
        return _blocked("EVIDENCE_FROM_FUTURE")

    if (
        type(evidence_content) is not bytes
        or not evidence_content
        or len(evidence_content) > MAX_CONTENT_BYTES
    ):
        return _blocked("EVIDENCE_CONTENT_INVALID")

    if not _valid_digest(evidence.evidence_digest):
        return _blocked("EVIDENCE_DIGEST_INVALID")

    actual_digest = hashlib.sha256(
        evidence_content
    ).hexdigest()

    if not hmac.compare_digest(
        actual_digest,
        evidence.evidence_digest,
    ):
        return _blocked("EVIDENCE_CONTENT_MISMATCH")

    result = assess_registered_broker_signature(
        evidence,
        registry=registry,
        key_id=key_id,
        challenge_nonce=expected_challenge.nonce,
        signature=signature,
        now=now,
    )

    if result.status is not (
        BrokerSignatureStatus.DECLARED_KEY_SIGNATURE_VALID
    ):
        return _blocked(result.reason)

    return ChallengeAssessment(
        ChallengeStatus.OFFLINE_BINDING_MATCH,
        "OFFLINE_MATCH_AUTHORITY_AND_REPLAY_UNVERIFIED",
        result.key_fingerprint,
    )
