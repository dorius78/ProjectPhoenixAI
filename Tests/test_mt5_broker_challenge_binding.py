"""Offline challenge and session binding safety tests."""

import hashlib

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)

from Core.mt5_broker_signed_payload import (
    canonical_broker_payload,
)

from Core.mt5_broker_trust_registry import (
    BrokerKeyRecord,
    BrokerTrustRegistry,
)

from Core.mt5_broker_challenge_binding import (
    BrokerChallenge,
    ChallengeAssessment,
    ChallengeError,
    ChallengeStatus,
    CHALLENGE_TTL,
    MAX_CONTENT_BYTES,
    issue_broker_challenge,
    assess_challenge_response,
)


NOW = datetime(
    2026, 11, 24,
    tzinfo=timezone.utc,
)

KEY_ID = "synthetic-key"
CONTENT = b"PHOENIX_SYNTHETIC_EVIDENCE"

IDENTITY = {
    "source_id": "synthetic-source",
    "account_scope_id": "synthetic-account",
    "server_id": "synthetic-server",
    "session_id": "synthetic-session",
}


def issue(**overrides):
    arguments = {
        **IDENTITY,
        "now": NOW,
    }

    arguments.update(overrides)

    return issue_broker_challenge(
        **arguments
    )


@pytest.fixture
def context():
    private_key = Ed25519PrivateKey.generate()
    challenge = issue()

    evidence = BrokerProvenanceEvidence(
        **IDENTITY,
        evidence_digest=hashlib.sha256(
            CONTENT
        ).hexdigest(),
        acquired_at=NOW,
        unique_reference="synthetic-reference",
    )

    record = BrokerKeyRecord(
        source_id=IDENTITY["source_id"],
        key_id=KEY_ID,
        server_id=IDENTITY["server_id"],
        public_key_bytes=(
            private_key.public_key().public_bytes_raw()
        ),
        valid_from=NOW - timedelta(days=1),
        valid_until=NOW + timedelta(days=1),
    )

    return private_key, challenge, evidence, record


def sign(private_key, challenge, evidence):
    return private_key.sign(
        canonical_broker_payload(
            evidence,
            key_id=KEY_ID,
            challenge_nonce=challenge.nonce,
        )
    )


def assess(context, **overrides):
    private_key, challenge, evidence, record = context

    arguments = {
        "evidence": evidence,
        "expected_challenge": challenge,
        "registry": BrokerTrustRegistry([record]),
        "key_id": KEY_ID,
        "response_nonce": challenge.nonce,
        "signature": sign(
            private_key, challenge, evidence
        ),
        "evidence_content": CONTENT,
        "now": NOW,
    }

    arguments.update(overrides)

    result = assess_challenge_response(
        **arguments
    )

    assert result.broker_verified is False
    assert result.release_authorized is False

    return result


def test_challenge_nonce_format():
    challenge = issue()

    assert len(challenge.nonce) == 64
    assert len(bytes.fromhex(challenge.nonce)) == 32


def test_challenge_nonces_are_distinct():
    nonces = {
        issue().nonce
        for _ in range(100)
    }

    assert len(nonces) == 100


def test_challenge_expiry():
    challenge = issue()

    assert challenge.expires_at == (
        NOW + CHALLENGE_TTL
    )


def test_valid_response_remains_offline(context):
    result = assess(context)

    assert result.status is (
        ChallengeStatus.OFFLINE_BINDING_MATCH
    )

    assert result.key_fingerprint == (
        context[3].fingerprint
    )


@pytest.mark.parametrize("field", tuple(IDENTITY))
def test_signed_wrong_identity_blocks(context, field):
    private_key, challenge, evidence, _ = context

    changed = replace(
        evidence,
        **{field: "wrong-identity"},
    )

    result = assess(
        context,
        evidence=changed,
        signature=sign(
            private_key, challenge, changed
        ),
    )

    assert result.status is ChallengeStatus.BLOCKED
    assert result.reason == (
        f"{field.upper()}_MISMATCH"
    )


def test_wrong_nonce_blocks(context):
    result = assess(
        context,
        response_nonce="d" * 64,
    )

    assert result.reason == (
        "CHALLENGE_NONCE_MISMATCH"
    )


def test_signature_for_another_nonce_blocks(context):
    private_key, challenge, evidence, _ = context

    other = issue()

    result = assess(
        context,
        signature=sign(
            private_key, other, evidence
        ),
    )

    assert result.reason == (
        "SIGNATURE_VERIFICATION_FAILED"
    )


def test_expired_challenge_blocks(context):
    result = assess(
        context,
        now=NOW + CHALLENGE_TTL,
    )

    assert result.reason == "CHALLENGE_EXPIRED"


def test_challenge_before_issue_blocks(context):
    result = assess(
        context,
        now=NOW - timedelta(microseconds=1),
    )

    assert result.reason == (
        "CHALLENGE_NOT_YET_VALID"
    )


def test_last_valid_microsecond(context):
    result = assess(
        context,
        now=NOW + CHALLENGE_TTL
        - timedelta(microseconds=1),
    )

    assert result.status is (
        ChallengeStatus.OFFLINE_BINDING_MATCH
    )


def test_signed_evidence_before_challenge_blocks(context):
    private_key, challenge, evidence, _ = context

    changed = replace(
        evidence,
        acquired_at=NOW - timedelta(seconds=1),
    )

    result = assess(
        context,
        evidence=changed,
        signature=sign(
            private_key, challenge, changed
        ),
    )

    assert result.reason == (
        "EVIDENCE_PREDATES_CHALLENGE"
    )


def test_future_evidence_blocks(context):
    changed = replace(
        context[2],
        acquired_at=NOW + timedelta(seconds=1),
    )

    result = assess(
        context,
        evidence=changed,
    )

    assert result.reason == "EVIDENCE_FROM_FUTURE"


def test_content_tampering_blocks(context):
    result = assess(
        context,
        evidence_content=b"MODIFIED_CONTENT",
    )

    assert result.reason == (
        "EVIDENCE_CONTENT_MISMATCH"
    )


def test_signed_wrong_digest_blocks(context):
    private_key, challenge, evidence, _ = context

    changed = replace(
        evidence,
        evidence_digest="c" * 64,
    )

    result = assess(
        context,
        evidence=changed,
        signature=sign(
            private_key, challenge, changed
        ),
    )

    assert result.reason == (
        "EVIDENCE_CONTENT_MISMATCH"
    )


@pytest.mark.parametrize("invalid", (
    None,
    "",
    b"",
    bytearray(b"content"),
    123,
    pytest.param(
        b"x" * (MAX_CONTENT_BYTES + 1),
        id="oversized-content",
    ),
))
def test_invalid_content_blocks(context, invalid):
    result = assess(
        context,
        evidence_content=invalid,
    )

    assert result.reason == (
        "EVIDENCE_CONTENT_INVALID"
    )


@pytest.mark.parametrize("invalid", (
    None, "", "abc", 123, "z" * 64,
))
def test_invalid_nonce_blocks(context, invalid):
    result = assess(
        context,
        response_nonce=invalid,
    )

    assert result.reason == (
        "RESPONSE_NONCE_INVALID"
    )


@pytest.mark.parametrize("field", tuple(IDENTITY))
@pytest.mark.parametrize("invalid", (
    None, "", " ", 123, "bad\nvalue",
))
def test_invalid_challenge_identity_rejected(
    field, invalid
):
    with pytest.raises(ChallengeError):
        issue(**{field: invalid})


@pytest.mark.parametrize("invalid", (
    None,
    "2026-11-24",
    datetime(2026, 11, 24),
))
def test_invalid_issue_time_rejected(invalid):
    with pytest.raises(ChallengeError):
        issue(now=invalid)


def test_invalid_challenge_blocks(context):
    result = assess(
        context,
        expected_challenge=None,
    )

    assert result.reason == "CHALLENGE_INVALID"


def test_extended_challenge_blocks(context):
    changed = replace(
        context[1],
        expires_at=NOW + timedelta(days=1),
    )

    result = assess(
        context,
        expected_challenge=changed,
    )

    assert result.reason == "CHALLENGE_INVALID"


def test_unregistered_key_blocks(context):
    result = assess(
        context,
        registry=BrokerTrustRegistry(),
    )

    assert result.reason == "KEY_NOT_REGISTERED"


def test_revoked_key_blocks(context):
    record = replace(
        context[3],
        revoked=True,
    )

    result = assess(
        context,
        registry=BrokerTrustRegistry([record]),
    )

    assert result.reason == "KEY_REVOKED"


def test_repeated_response_never_authorizes(context):
    first = assess(context)
    second = assess(context)

    assert first == second

    assert first.status is (
        ChallengeStatus.OFFLINE_BINDING_MATCH
    )


@pytest.mark.parametrize("field_name", (
    "broker_verified",
    "release_authorized",
))
def test_authorization_flags_not_constructor_inputs(
    field_name,
):
    with pytest.raises(TypeError):
        ChallengeAssessment(
            ChallengeStatus.OFFLINE_BINDING_MATCH,
            "SYNTHETIC",
            **{field_name: True},
        )
