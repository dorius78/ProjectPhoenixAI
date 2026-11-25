"""Offline tests for registry and signature integration."""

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

from Core.mt5_broker_signature_assessment import (
    BrokerSignatureAssessment,
    BrokerSignatureStatus,
    assess_registered_broker_signature,
)


NOW = datetime(
    2026, 11, 24,
    tzinfo=timezone.utc,
)

KEY_ID = "synthetic-key"
NONCE = "a" * 64


@pytest.fixture
def context():
    private_key = Ed25519PrivateKey.generate()

    evidence = BrokerProvenanceEvidence(
        source_id="synthetic-source",
        account_scope_id="synthetic-account",
        server_id="synthetic-server",
        session_id="synthetic-session",
        evidence_digest="b" * 64,
        acquired_at=NOW,
        unique_reference="synthetic-reference",
    )

    record = BrokerKeyRecord(
        source_id=evidence.source_id,
        key_id=KEY_ID,
        server_id=evidence.server_id,
        public_key_bytes=(
            private_key.public_key().public_bytes_raw()
        ),
        valid_from=NOW - timedelta(days=1),
        valid_until=NOW + timedelta(days=1),
    )

    return private_key, evidence, record


def sign(private_key, evidence):
    return private_key.sign(
        canonical_broker_payload(
            evidence,
            key_id=KEY_ID,
            challenge_nonce=NONCE,
        )
    )


def assess(context, **overrides):
    private_key, evidence, record = context

    arguments = {
        "evidence": evidence,
        "registry": BrokerTrustRegistry([record]),
        "key_id": KEY_ID,
        "challenge_nonce": NONCE,
        "signature": sign(private_key, evidence),
        "now": NOW,
    }

    arguments.update(overrides)

    result = assess_registered_broker_signature(
        **arguments
    )

    assert result.broker_verified is False
    assert result.release_authorized is False

    return result


def test_valid_signature_never_authorizes(context):
    result = assess(context)

    assert result.status is (
        BrokerSignatureStatus.DECLARED_KEY_SIGNATURE_VALID
    )

    assert result.key_fingerprint == (
        context[2].fingerprint
    )


def test_empty_registry_blocks(context):
    result = assess(
        context,
        registry=BrokerTrustRegistry(),
    )

    assert result.status is BrokerSignatureStatus.BLOCKED
    assert result.reason == "KEY_NOT_REGISTERED"


def test_unknown_key_blocks(context):
    result = assess(
        context,
        key_id="unknown-key",
    )

    assert result.reason == "KEY_NOT_REGISTERED"


def test_revoked_key_blocks(context):
    record = replace(context[2], revoked=True)

    result = assess(
        context,
        registry=BrokerTrustRegistry([record]),
    )

    assert result.reason == "KEY_REVOKED"


def test_expired_key_blocks(context):
    record = replace(
        context[2],
        valid_until=NOW,
    )

    result = assess(
        context,
        registry=BrokerTrustRegistry([record]),
    )

    assert result.reason == "KEY_EXPIRED"


def test_future_key_blocks(context):
    record = replace(
        context[2],
        valid_from=NOW + timedelta(seconds=1),
    )

    result = assess(
        context,
        registry=BrokerTrustRegistry([record]),
    )

    assert result.reason == "KEY_NOT_YET_VALID"


def test_wrong_registered_key_blocks(context):
    other_key = (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes_raw()
    )

    record = replace(
        context[2],
        public_key_bytes=other_key,
    )

    result = assess(
        context,
        registry=BrokerTrustRegistry([record]),
    )

    assert result.reason == "SIGNATURE_VERIFICATION_FAILED"


def test_wrong_server_blocks(context):
    evidence = replace(
        context[1],
        server_id="other-server",
    )

    result = assess(
        context,
        evidence=evidence,
    )

    assert result.reason == "SERVER_BINDING_MISMATCH"


def test_wrong_source_blocks(context):
    evidence = replace(
        context[1],
        source_id="other-source",
    )

    result = assess(
        context,
        evidence=evidence,
    )

    assert result.reason == "KEY_NOT_REGISTERED"


@pytest.mark.parametrize("field", (
    "account_scope_id",
    "session_id",
    "unique_reference",
    "evidence_digest",
))
def test_signed_fields_tampering_blocks(context, field):
    value = (
        "c" * 64
        if field == "evidence_digest"
        else "tampered"
    )

    evidence = replace(
        context[1],
        **{field: value},
    )

    result = assess(
        context,
        evidence=evidence,
    )

    assert result.reason == "SIGNATURE_VERIFICATION_FAILED"


def test_nonce_tampering_blocks(context):
    result = assess(
        context,
        challenge_nonce="d" * 64,
    )

    assert result.reason == "SIGNATURE_VERIFICATION_FAILED"


def test_expired_evidence_blocks(context):
    result = assess(
        context,
        now=NOW + timedelta(seconds=61),
    )

    assert result.reason == "EVIDENCE_EXPIRED"


def test_age_boundary_is_inclusive(context):
    result = assess(
        context,
        now=NOW + timedelta(seconds=60),
    )

    assert result.status is (
        BrokerSignatureStatus.DECLARED_KEY_SIGNATURE_VALID
    )


def test_age_boundary_exceeded_blocks(context):
    result = assess(
        context,
        now=NOW + timedelta(
            seconds=60,
            microseconds=1,
        ),
    )

    assert result.reason == "EVIDENCE_EXPIRED"


def test_future_evidence_blocks(context):
    result = assess(
        context,
        now=NOW - timedelta(microseconds=1),
    )

    assert result.reason == "EVIDENCE_FROM_FUTURE"


def test_key_must_be_valid_at_evidence_time(context):
    record = replace(
        context[2],
        valid_from=NOW + timedelta(seconds=1),
    )

    result = assess(
        context,
        registry=BrokerTrustRegistry([record]),
        now=NOW + timedelta(seconds=2),
    )

    assert result.reason == (
        "KEY_NOT_VALID_AT_EVIDENCE_TIME"
    )


@pytest.mark.parametrize("invalid", (
    None,
    "2026-11-24",
    datetime(2026, 11, 24),
))
def test_invalid_assessment_time_blocks(context, invalid):
    result = assess(
        context,
        now=invalid,
    )

    assert result.reason == "ASSESSMENT_TIME_INVALID"


def test_invalid_evidence_time_blocks(context):
    evidence = replace(
        context[1],
        acquired_at=None,
    )

    result = assess(
        context,
        evidence=evidence,
    )

    assert result.reason == "EVIDENCE_TIME_INVALID"


def test_invalid_registry_blocks(context):
    result = assess(
        context,
        registry=None,
    )

    assert result.reason == "REGISTRY_INVALID"


def test_invalid_evidence_blocks(context):
    result = assess(
        context,
        evidence=None,
    )

    assert result.reason == "EVIDENCE_INVALID"


def test_invalid_signature_format_blocks(context):
    result = assess(
        context,
        signature=b"invalid",
    )

    assert result.reason == "SIGNATURE_FORMAT_INVALID"


def test_repeated_evidence_never_authorizes(context):
    first = assess(context)
    second = assess(context)

    assert first == second

    assert first.status is (
        BrokerSignatureStatus.DECLARED_KEY_SIGNATURE_VALID
    )


@pytest.mark.parametrize("field_name", (
    "broker_verified",
    "release_authorized",
))
def test_authorization_flags_not_constructor_inputs(
    field_name,
):
    with pytest.raises(TypeError):
        BrokerSignatureAssessment(
            BrokerSignatureStatus.DECLARED_KEY_SIGNATURE_VALID,
            "SYNTHETIC",
            **{field_name: True},
        )
