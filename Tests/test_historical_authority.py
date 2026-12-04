from dataclasses import replace
from datetime import datetime, timezone
import hashlib

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from Core.mt5_broker_trust_registry import (
    HistoricalAuthorityRoot,
    HistoricalAuthorityRegistry,
    HistoricalAuthorityAttestation,
    canonical_historical_authority_attestation,
    assess_historical_authority_attestation,
)


def utc(year, month=1, day=1):
    return datetime(
        year, month, day, tzinfo=timezone.utc
    )


@pytest.fixture
def authority_case():
    private = Ed25519PrivateKey.generate()
    source_private = Ed25519PrivateKey.generate()

    public = private.public_key().public_bytes_raw()
    source_public = (
        source_private.public_key().public_bytes_raw()
    )

    root = HistoricalAuthorityRoot(
        authority_id="TEST_AUTHORITY",
        key_id="ROOT_1",
        public_key_bytes=public,
        expected_fingerprint=hashlib.sha256(
            public
        ).hexdigest(),
        valid_from_utc=utc(2020),
        valid_until_utc=utc(2030),
        acquisition_reference="SYNTHETIC_TEST_ONLY",
        revoked=False,
    )

    attestation = HistoricalAuthorityAttestation(
        authority_id=root.authority_id,
        authority_key_id=root.key_id,
        attestation_id="ATTESTATION_1",
        source_id="TEST_SOURCE",
        broker_id="TEST_BROKER",
        server_id="TEST_SERVER",
        account_profile_id="TEST_ACCOUNT",
        canonical_symbol="TESTUSD",
        broker_symbol="TESTUSD",
        evidence_type="CONTRACT_SIZE",
        source_key_id="SOURCE_1",
        source_key_fingerprint=hashlib.sha256(
            source_public
        ).hexdigest(),
        target_start_utc=utc(2022),
        target_end_utc=utc(2023),
        issued_at_utc=utc(2024),
        expires_at_utc=utc(2027),
    )

    return private, root, attestation


def assess(case, *, registry=None, attestation=None,
           signature=None, assessed_at=None):
    private, root, original = case

    if registry is None:
        registry = HistoricalAuthorityRegistry([root])

    if attestation is None:
        attestation = original

    if signature is None:
        signature = private.sign(
            canonical_historical_authority_attestation(
                attestation
            )
        )

    return assess_historical_authority_attestation(
        attestation,
        registry=registry,
        signature=signature,
        assessed_at_utc=assessed_at or utc(2025),
    )


def test_valid_attestation_remains_preliminary(
    authority_case,
):
    result = assess(authority_case)

    assert result["status"] == (
        "DECLARED_AUTHORITY_SIGNATURE_VALID"
    )

    assert result[
        "declared_authority_signature_verified"
    ] is True

    assert result[
        "separate_authority_key_verified"
    ] is True

    for field in (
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


def test_canonical_payload_and_digest(authority_case):
    _, _, attestation = authority_case

    first = assess(authority_case)
    second = assess(authority_case)

    assert first == second

    payload = (
        canonical_historical_authority_attestation(
            attestation
        )
    )

    assert first["attestation_sha256"] == (
        hashlib.sha256(payload).hexdigest()
    )


@pytest.mark.parametrize(
    "changes,reason",
    [
        (
            {"expected_fingerprint": "0" * 64},
            "AUTHORITY_FINGERPRINT_MISMATCH",
        ),
        (
            {"expected_fingerprint": "invalid"},
            "AUTHORITY_FINGERPRINT_INVALID",
        ),
        (
            {"public_key_bytes": b"short"},
            "AUTHORITY_PUBLIC_KEY_INVALID",
        ),
        (
            {"authority_id": ""},
            "AUTHORITY_IDENTITY_INVALID",
        ),
        (
            {"valid_until_utc": utc(2019)},
            "AUTHORITY_VALIDITY_INVALID",
        ),
        (
            {"revoked": 1},
            "AUTHORITY_REVOCATION_INVALID",
        ),
    ],
)
def test_invalid_root(
    authority_case, changes, reason
):
    _, root, _ = authority_case

    with pytest.raises(ValueError, match=reason):
        HistoricalAuthorityRegistry(
            [replace(root, **changes)]
        )


def test_duplicate_root(authority_case):
    _, root, _ = authority_case

    with pytest.raises(
        ValueError, match="AUTHORITY_ROOT_DUPLICATE"
    ):
        HistoricalAuthorityRegistry([root, root])


@pytest.mark.parametrize(
    "case_name,reason",
    [
        ("empty", "AUTHORITY_ROOT_NOT_REGISTERED"),
        ("revoked", "AUTHORITY_ROOT_REVOKED"),
        ("expired", "AUTHORITY_ROOT_EXPIRED"),
        ("future", "AUTHORITY_ROOT_NOT_YET_VALID"),
        (
            "late_root",
            "AUTHORITY_ISSUANCE_OUTSIDE_ROOT_VALIDITY",
        ),
    ],
)
def test_blocked_root(
    authority_case, case_name, reason
):
    _, root, _ = authority_case

    if case_name == "empty":
        roots = []
    elif case_name == "revoked":
        roots = [replace(root, revoked=True)]
    elif case_name == "expired":
        roots = [
            replace(root, valid_until_utc=utc(2025))
        ]
    elif case_name == "future":
        roots = [
            replace(root, valid_from_utc=utc(2026))
        ]
    else:
        roots = [
            replace(root, valid_from_utc=utc(2025))
        ]

    with pytest.raises(ValueError, match=reason):
        assess(
            authority_case,
            registry=HistoricalAuthorityRegistry(roots),
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_id", "OTHER_SOURCE"),
        ("broker_id", "OTHER_BROKER"),
        ("server_id", "OTHER_SERVER"),
        ("account_profile_id", "OTHER_ACCOUNT"),
        ("canonical_symbol", "OTHERUSD"),
        ("broker_symbol", "OTHERUSD"),
        ("evidence_type", "OTHER_TYPE"),
        ("source_key_id", "OTHER_KEY"),
        ("source_key_fingerprint", "1" * 64),
        ("target_start_utc", utc(2021)),
        ("target_end_utc", utc(2024)),
    ],
)
def test_signed_scope_tampering(
    authority_case, field, value
):
    private, _, original = authority_case

    signature = private.sign(
        canonical_historical_authority_attestation(
            original
        )
    )

    altered = replace(original, **{field: value})

    with pytest.raises(
        ValueError,
        match="AUTHORITY_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(
            authority_case,
            attestation=altered,
            signature=signature,
        )


@pytest.mark.parametrize(
    "signature,reason",
    [
        (b"short", "AUTHORITY_SIGNATURE_FORMAT_INVALID"),
        (
            b"0" * 64,
            "AUTHORITY_SIGNATURE_VERIFICATION_FAILED",
        ),
    ],
)
def test_invalid_signature(
    authority_case, signature, reason
):
    with pytest.raises(ValueError, match=reason):
        assess(authority_case, signature=signature)


def test_wrong_signing_key(authority_case):
    _, _, attestation = authority_case

    signature = Ed25519PrivateKey.generate().sign(
        canonical_historical_authority_attestation(
            attestation
        )
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(authority_case, signature=signature)


@pytest.mark.parametrize(
    "assessed_at,reason",
    [
        (
            utc(2023),
            "AUTHORITY_ATTESTATION_NOT_YET_VALID",
        ),
        (
            utc(2027),
            "AUTHORITY_ATTESTATION_EXPIRED",
        ),
    ],
)
def test_attestation_validity(
    authority_case, assessed_at, reason
):
    with pytest.raises(ValueError, match=reason):
        assess(
            authority_case,
            assessed_at=assessed_at,
        )


def test_same_authority_and_source_key_blocked(
    authority_case,
):
    _, root, attestation = authority_case

    altered = replace(
        attestation,
        source_key_fingerprint=root.fingerprint,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_SOURCE_KEY_NOT_SEPARATE",
    ):
        assess(authority_case, attestation=altered)


def test_future_target_period(authority_case):
    _, _, attestation = authority_case

    altered = replace(
        attestation,
        target_end_utc=utc(2026),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TARGET_PERIOD_IN_FUTURE",
    ):
        assess(authority_case, attestation=altered)


def test_invalid_target_period(authority_case):
    _, _, attestation = authority_case

    altered = replace(
        attestation,
        target_end_utc=attestation.target_start_utc,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TARGET_PERIOD_INVALID",
    ):
        canonical_historical_authority_attestation(
            altered
        )


def test_naive_assessment_time(authority_case):
    with pytest.raises(
        ValueError, match="AUTHORITY_TIME_INVALID"
    ):
        assess(
            authority_case,
            assessed_at=datetime(2025, 1, 1),
        )
