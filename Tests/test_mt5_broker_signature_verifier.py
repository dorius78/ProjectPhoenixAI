"""Offline Ed25519 verification and authorization safety tests."""

from dataclasses import replace
from datetime import datetime, timezone, timedelta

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

from Core.mt5_broker_signature_verifier import (
    SignatureAssessment,
    SignatureStatus,
    verify_broker_signature,
)


KEY_ID = "synthetic-key"
NONCE = "a" * 64


@pytest.fixture
def evidence():
    return BrokerProvenanceEvidence(
        source_id="synthetic-source",
        account_scope_id="synthetic-account",
        server_id="synthetic-server",
        session_id="synthetic-session",
        evidence_digest="b" * 64,
        acquired_at=datetime(
            2026, 11, 24, tzinfo=timezone.utc
        ),
        unique_reference="synthetic-reference",
    )


@pytest.fixture
def signed(evidence):
    private_key = Ed25519PrivateKey.generate()

    public_key = private_key.public_key().public_bytes_raw()

    payload = canonical_broker_payload(
        evidence,
        key_id=KEY_ID,
        challenge_nonce=NONCE,
    )

    signature = private_key.sign(payload)

    return public_key, signature


def verify(evidence, signed, **overrides):
    public_key, signature = signed

    arguments = {
        "key_id": KEY_ID,
        "challenge_nonce": NONCE,
        "public_key_bytes": public_key,
        "signature": signature,
    }

    arguments.update(overrides)

    result = verify_broker_signature(
        evidence,
        **arguments,
    )

    assert result.broker_verified is False
    assert result.release_authorized is False

    return result


def test_valid_signature_remains_untrusted(evidence, signed):
    result = verify(evidence, signed)

    assert result.status is (
        SignatureStatus.SIGNATURE_VALID_UNTRUSTED
    )


@pytest.mark.parametrize("field", (
    "source_id",
    "account_scope_id",
    "server_id",
    "session_id",
    "unique_reference",
))
def test_identity_tampering_rejected(
    evidence, signed, field
):
    changed = replace(
        evidence,
        **{field: "tampered"},
    )

    result = verify(changed, signed)

    assert result.status is (
        SignatureStatus.SIGNATURE_INVALID
    )


def test_evidence_digest_tampering_rejected(
    evidence, signed
):
    changed = replace(
        evidence,
        evidence_digest="c" * 64,
    )

    assert verify(changed, signed).status is (
        SignatureStatus.SIGNATURE_INVALID
    )


def test_timestamp_tampering_rejected(evidence, signed):
    changed = replace(
        evidence,
        acquired_at=evidence.acquired_at
        + timedelta(seconds=1),
    )

    assert verify(changed, signed).status is (
        SignatureStatus.SIGNATURE_INVALID
    )


def test_key_id_tampering_rejected(evidence, signed):
    result = verify(
        evidence,
        signed,
        key_id="different-key",
    )

    assert result.status is (
        SignatureStatus.SIGNATURE_INVALID
    )


def test_nonce_tampering_rejected(evidence, signed):
    result = verify(
        evidence,
        signed,
        challenge_nonce="d" * 64,
    )

    assert result.status is (
        SignatureStatus.SIGNATURE_INVALID
    )


def test_wrong_public_key_rejected(evidence, signed):
    wrong_key = (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes_raw()
    )

    result = verify(
        evidence,
        signed,
        public_key_bytes=wrong_key,
    )

    assert result.status is (
        SignatureStatus.SIGNATURE_INVALID
    )


def test_modified_signature_rejected(evidence, signed):
    signature = signed[1]

    modified = bytes(
        [signature[0] ^ 1]
    ) + signature[1:]

    result = verify(
        evidence,
        signed,
        signature=modified,
    )

    assert result.status is (
        SignatureStatus.SIGNATURE_INVALID
    )


@pytest.mark.parametrize("invalid", (
    None,
    "",
    123,
    b"",
    b"x" * 31,
    b"x" * 33,
    bytearray(32),
))
def test_invalid_public_key_blocks(
    evidence, signed, invalid
):
    result = verify(
        evidence,
        signed,
        public_key_bytes=invalid,
    )

    assert result.status is SignatureStatus.BLOCKED


@pytest.mark.parametrize("invalid", (
    None,
    "",
    123,
    b"",
    b"x" * 63,
    b"x" * 65,
    bytearray(64),
))
def test_invalid_signature_format_blocks(
    evidence, signed, invalid
):
    result = verify(
        evidence,
        signed,
        signature=invalid,
    )

    assert result.status is SignatureStatus.BLOCKED


def test_invalid_evidence_blocks(signed):
    assert verify(None, signed).status is (
        SignatureStatus.BLOCKED
    )


def test_invalid_nonce_blocks(evidence, signed):
    result = verify(
        evidence,
        signed,
        challenge_nonce="invalid",
    )

    assert result.status is SignatureStatus.BLOCKED


def test_invalid_key_id_blocks(evidence, signed):
    result = verify(
        evidence,
        signed,
        key_id="",
    )

    assert result.status is SignatureStatus.BLOCKED


@pytest.mark.parametrize("field_name", (
    "broker_verified",
    "release_authorized",
))
def test_assessment_cannot_accept_authorization_flag(
    field_name,
):
    with pytest.raises(TypeError):
        SignatureAssessment(
            SignatureStatus.SIGNATURE_VALID_UNTRUSTED,
            "SYNTHETIC",
            **{field_name: True},
        )


def test_repeated_signature_is_not_authorization(
    evidence, signed
):
    first = verify(evidence, signed)
    second = verify(evidence, signed)

    assert first.status is (
        SignatureStatus.SIGNATURE_VALID_UNTRUSTED
    )

    assert second.status is first.status
