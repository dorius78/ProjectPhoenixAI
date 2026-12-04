
"""Offline synthetic historical timestamp evidence tests."""

import hashlib
import json

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from Core.mt5_broker_trust_registry import (
    HistoricalAuthorityRoot,
    HistoricalAuthorityRegistry,
    HistoricalAuthorityTimestampEvidence,
    canonical_historical_authority_timestamp,
    historical_signed_subject_sha256,
    assess_historical_authority_timestamp,
)


NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)
SIGNED = NOW - timedelta(seconds=60)
STAMPED = NOW - timedelta(seconds=30)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def make_root(private):
    public = private.public_key().public_bytes_raw()

    return HistoricalAuthorityRoot(
        authority_id="TEST_TIMESTAMP_AUTHORITY",
        key_id="TIMESTAMP_KEY_A",
        public_key_bytes=public,
        expected_fingerprint=digest(public),
        valid_from_utc=NOW - timedelta(days=365),
        valid_until_utc=NOW + timedelta(days=365),
        acquisition_reference="SYNTHETIC_TEST",
    )


@pytest.fixture
def case():
    signer = Ed25519PrivateKey.generate()
    timestamp_signer = Ed25519PrivateKey.generate()

    public = signer.public_key().public_bytes_raw()
    payload = b"SYNTHETIC HISTORICAL SIGNED DOCUMENT"
    signature = signer.sign(payload)

    authority = make_root(timestamp_signer)

    evidence = HistoricalAuthorityTimestampEvidence(
        timestamp_id="TIMESTAMP_A",
        subject_type="AUTHORITY_ATTESTATION",
        subject_id="SUBJECT_A",
        subject_sha256=historical_signed_subject_sha256(
            payload,
            signature,
        ),
        subject_signer_fingerprint=digest(public),
        timestamp_authority_id=authority.authority_id,
        timestamp_key_id=authority.key_id,
        timestamp_key_fingerprint=authority.fingerprint,
        timestamped_at_utc=STAMPED,
    )

    return {
        "signer": signer,
        "timestamp_signer": timestamp_signer,
        "authority": authority,
        "evidence": evidence,
        "payload": payload,
        "signature": signature,
        "public": public,
    }


def assess(case, *, evidence=None, **changes):
    authority = case["authority"]

    if evidence is None:
        evidence = case["evidence"]

    options = {
        "timestamp_registry":
            HistoricalAuthorityRegistry([authority]),
        "expected_timestamp_authority_id":
            authority.authority_id,
        "expected_timestamp_key_id":
            authority.key_id,
        "expected_timestamp_key_fingerprint":
            authority.fingerprint,
        "expected_subject_type":
            "AUTHORITY_ATTESTATION",
        "expected_subject_id":
            "SUBJECT_A",
        "subject_payload":
            case["payload"],
        "subject_signature":
            case["signature"],
        "subject_public_key":
            case["public"],
        "subject_signed_at_utc":
            SIGNED,
        "timestamp_signature":
            case["timestamp_signer"].sign(
                canonical_historical_authority_timestamp(
                    evidence
                )
            ),
        "assessed_at_utc":
            NOW,
        "max_timestamp_delay_seconds":
            60,
    }

    options.update(changes)

    return assess_historical_authority_timestamp(
        evidence,
        **options,
    )


@pytest.mark.parametrize("subject_type", [
    "AUTHORITY_ATTESTATION",
    "AUTHORITY_REVOCATION",
    "HISTORICAL_ECONOMIC_SIGNATURE",
])
def test_valid_timestamp(case, subject_type):
    evidence = replace(
        case["evidence"],
        subject_type=subject_type,
    )

    result = assess(
        case,
        evidence=evidence,
        expected_subject_type=subject_type,
    )

    assert result["status"] == (
        "PRELIMINARY_DECLARED_TIMESTAMP_BOUND"
    )

    assert result["subject_type"] == subject_type

    for field in (
        "declared_subject_hash_matched",
        "declared_subject_signature_verified",
        "declared_timestamp_signature_verified",
        "declared_timestamp_key_pin_matched",
        "declared_timestamp_key_separate",
        "declared_chronology_valid",
    ):
        assert result[field] is True

    for field in (
        "independent_timestamp_authority_verified",
        "independent_acquisition_verified",
        "independent_authority_verified",
        "independent_revocation_status_verified",
        "trusted_signing_time_verified",
        "independent_custody_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert result[field] is False


def test_canonical_digest(case):
    result = assess(case)

    assert result == assess(case)

    assert result["timestamp_evidence_sha256"] == digest(
        canonical_historical_authority_timestamp(
            case["evidence"]
        )
    )

    unsigned = dict(result)
    expected = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert digest(encoded) == expected


def test_signed_subject_framing(case):
    payload = case["payload"]
    signature = case["signature"]

    expected = digest(
        b"PHX_HISTORICAL_SIGNED_SUBJECT_V1"
        + len(payload).to_bytes(8, "big")
        + payload
        + signature
    )

    assert historical_signed_subject_sha256(
        payload, signature
    ) == expected


@pytest.mark.parametrize("field,value,reason", [
    (
        "subject_id",
        "OTHER_SUBJECT",
        "AUTHORITY_TIMESTAMP_SUBJECT_MISMATCH",
    ),
    (
        "subject_type",
        "AUTHORITY_REVOCATION",
        "AUTHORITY_TIMESTAMP_SUBJECT_MISMATCH",
    ),
    (
        "subject_sha256",
        "0" * 64,
        "AUTHORITY_TIMESTAMP_SUBJECT_HASH_MISMATCH",
    ),
    (
        "subject_signer_fingerprint",
        "0" * 64,
        "AUTHORITY_TIMESTAMP_SUBJECT_SIGNER_MISMATCH",
    ),
    (
        "timestamp_authority_id",
        "OTHER_AUTHORITY",
        "AUTHORITY_TIMESTAMP_SIGNER_MISMATCH",
    ),
    (
        "timestamp_key_id",
        "OTHER_KEY",
        "AUTHORITY_TIMESTAMP_SIGNER_MISMATCH",
    ),
    (
        "timestamp_key_fingerprint",
        "0" * 64,
        "AUTHORITY_TIMESTAMP_SIGNER_PIN_MISMATCH",
    ),
], ids=[
    "subject-id",
    "subject-type",
    "subject-hash",
    "subject-signer",
    "timestamp-authority",
    "timestamp-key",
    "timestamp-pin",
])
def test_binding_mismatch(case, field, value, reason):
    changed = replace(
        case["evidence"],
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        assess(case, evidence=changed)


@pytest.mark.parametrize("field,value,reason", [
    (
        "timestamp_id",
        "",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "subject_type",
        "UNKNOWN",
        "AUTHORITY_TIMESTAMP_SUBJECT_TYPE_INVALID",
    ),
    (
        "subject_sha256",
        "INVALID",
        "AUTHORITY_TIMESTAMP_HASH_INVALID",
    ),
    (
        "subject_signer_fingerprint",
        "A" * 64,
        "AUTHORITY_TIMESTAMP_HASH_INVALID",
    ),
    (
        "timestamped_at_utc",
        datetime(2025, 1, 1),
        "AUTHORITY_TIME_INVALID",
    ),
], ids=[
    "invalid-id",
    "invalid-type",
    "invalid-hash",
    "uppercase-hash",
    "naive-time",
])
def test_invalid_metadata(case, field, value, reason):
    changed = replace(
        case["evidence"],
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        canonical_historical_authority_timestamp(
            changed
        )


@pytest.mark.parametrize("payload", [
    pytest.param(b"", id="empty"),
    pytest.param(b"x" * 1048577, id="oversized"),
    pytest.param("invalid", id="wrong-type"),
    pytest.param(bytearray(b"document"), id="mutable"),
])
def test_invalid_subject_payload(case, payload):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SUBJECT_INVALID",
    ):
        assess(case, subject_payload=payload)


@pytest.mark.parametrize("signature", [
    b"",
    b"x" * 63,
    b"x" * 65,
    "invalid",
], ids=["empty", "short", "long", "wrong-type"])
def test_invalid_subject_signature(case, signature):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SUBJECT_SIGNATURE_INVALID",
    ):
        assess(case, subject_signature=signature)


@pytest.mark.parametrize("signature", [
    b"",
    b"x" * 63,
    b"x" * 65,
    "invalid",
], ids=["empty", "short", "long", "wrong-type"])
def test_invalid_timestamp_signature(case, signature):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SIGNATURE_INVALID",
    ):
        assess(case, timestamp_signature=signature)


def test_tampered_subject_payload(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SUBJECT_HASH_MISMATCH",
    ):
        assess(
            case,
            subject_payload=case["payload"] + b" altered",
        )


def test_rehashed_invalid_subject_signature(case):
    signature = case["signature"]

    changed_signature = (
        bytes([signature[0] ^ 1]) + signature[1:]
    )

    changed = replace(
        case["evidence"],
        subject_sha256=historical_signed_subject_sha256(
            case["payload"],
            changed_signature,
        ),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SUBJECT_SIGNATURE_FAILED",
    ):
        assess(
            case,
            evidence=changed,
            subject_signature=changed_signature,
        )


def test_wrong_timestamp_signature(case):
    signature = Ed25519PrivateKey.generate().sign(
        canonical_historical_authority_timestamp(
            case["evidence"]
        )
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(case, timestamp_signature=signature)


def test_tampered_timestamp_evidence(case):
    signature = case["timestamp_signer"].sign(
        canonical_historical_authority_timestamp(
            case["evidence"]
        )
    )

    changed = replace(
        case["evidence"],
        timestamp_id="ALTERED_TIMESTAMP",
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(
            case,
            evidence=changed,
            timestamp_signature=signature,
        )


@pytest.mark.parametrize("time", [
    SIGNED - timedelta(seconds=1),
    NOW + timedelta(seconds=1),
], ids=["before-signing", "future"])
def test_invalid_chronology(case, time):
    changed = replace(
        case["evidence"],
        timestamped_at_utc=time,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_CHRONOLOGY_INVALID",
    ):
        assess(case, evidence=changed)


def test_delay_boundary(case):
    result = assess(
        case,
        max_timestamp_delay_seconds=30,
    )

    assert result["declared_chronology_valid"] is True

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_DELAY_EXCEEDED",
    ):
        assess(
            case,
            max_timestamp_delay_seconds=29,
        )


def test_zero_delay_boundary(case):
    changed = replace(
        case["evidence"],
        timestamped_at_utc=SIGNED,
    )

    result = assess(
        case,
        evidence=changed,
        max_timestamp_delay_seconds=0,
    )

    assert result["declared_chronology_valid"] is True
    assert result["trusted_signing_time_verified"] is False


@pytest.mark.parametrize("delay", [-1, 86401, True, 1.5])
def test_invalid_max_delay(case, delay):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_MAX_DELAY_INVALID",
    ):
        assess(
            case,
            max_timestamp_delay_seconds=delay,
        )


@pytest.mark.parametrize("mode,reason", [
    ("missing", "AUTHORITY_ROOT_NOT_REGISTERED"),
    ("revoked", "AUTHORITY_ROOT_REVOKED"),
    ("expired", "AUTHORITY_ROOT_EXPIRED"),
    ("future", "AUTHORITY_ROOT_NOT_YET_VALID"),
])
def test_blocked_registry(case, mode, reason):
    authority = case["authority"]

    if mode == "missing":
        records = []

    elif mode == "revoked":
        records = [replace(authority, revoked=True)]

    elif mode == "expired":
        records = [
            replace(authority, valid_until_utc=NOW)
        ]

    else:
        records = [
            replace(
                authority,
                valid_from_utc=NOW + timedelta(days=1),
            )
        ]

    with pytest.raises(ValueError, match=reason):
        assess(
            case,
            timestamp_registry=(
                HistoricalAuthorityRegistry(records)
            ),
        )


def test_timestamp_before_key_validity(case):
    authority = replace(
        case["authority"],
        valid_from_utc=STAMPED + timedelta(seconds=1),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_OUTSIDE_KEY_VALIDITY",
    ):
        assess(
            case,
            timestamp_registry=(
                HistoricalAuthorityRegistry([authority])
            ),
        )


def test_actual_timestamp_pin_mismatch(case):
    authority = make_root(
        Ed25519PrivateKey.generate()
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_ACTUAL_PIN_MISMATCH",
    ):
        assess(
            case,
            timestamp_registry=(
                HistoricalAuthorityRegistry([authority])
            ),
        )


def test_same_signing_key_blocked(case):
    authority = make_root(case["signer"])

    changed = replace(
        case["evidence"],
        timestamp_key_fingerprint=authority.fingerprint,
    )

    signature = case["signer"].sign(
        canonical_historical_authority_timestamp(
            changed
        )
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_KEY_NOT_SEPARATE",
    ):
        assess(
            case,
            evidence=changed,
            timestamp_registry=(
                HistoricalAuthorityRegistry([authority])
            ),
            expected_timestamp_key_fingerprint=(
                authority.fingerprint
            ),
            timestamp_signature=signature,
        )


@pytest.mark.parametrize("public", [
    b"",
    b"x" * 31,
    b"x" * 33,
    "invalid",
], ids=["empty", "short", "long", "wrong-type"])
def test_invalid_subject_key(case, public):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_SUBJECT_KEY_INVALID",
    ):
        assess(case, subject_public_key=public)


def test_invalid_registry_type(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_REGISTRY_INVALID",
    ):
        assess(case, timestamp_registry={})


def test_invalid_expected_pin(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIMESTAMP_EXPECTED_PIN_INVALID",
    ):
        assess(
            case,
            expected_timestamp_key_fingerprint="INVALID",
        )


@pytest.mark.parametrize("field", [
    "assessed_at_utc",
    "subject_signed_at_utc",
])
def test_naive_input_time(case, field):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIME_INVALID",
    ):
        assess(
            case,
            **{field: datetime(2025, 1, 1)},
        )
