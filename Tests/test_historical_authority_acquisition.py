
"""Offline synthetic authority acquisition tests."""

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
    HistoricalAuthorityAcquisition,
    canonical_historical_authority_key_document,
    canonical_historical_authority_acquisition,
    assess_historical_authority_acquisition,
)


def utc(year):
    return datetime(year, 1, 1, tzinfo=timezone.utc)


def digest(content):
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def acquisition_case():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()

    root = HistoricalAuthorityRoot(
        authority_id="TEST_AUTHORITY",
        key_id="ROOT_A",
        public_key_bytes=public,
        expected_fingerprint=digest(public),
        valid_from_utc=utc(2020),
        valid_until_utc=utc(2030),
        acquisition_reference="TEST_REFERENCE",
    )

    document = canonical_historical_authority_key_document(
        root
    )

    acquisition = HistoricalAuthorityAcquisition(
        acquisition_id="ACQUISITION_A",
        authority_id=root.authority_id,
        authority_key_id=root.key_id,
        authority_key_fingerprint=root.fingerprint,
        acquisition_reference=root.acquisition_reference,
        origin="SYNTHETIC",
        provider_id="TEST_PROVIDER",
        channel_id="TEST_CHANNEL",
        document_sha256=digest(document),
        acquired_at_utc=utc(2024),
    )

    return root, acquisition, document


def assess(
    case,
    *,
    acquisition=None,
    document=None,
    registry=None,
    assessed_at=None,
):
    root, original, content = case

    return assess_historical_authority_acquisition(
        original if acquisition is None else acquisition,
        registry=(
            HistoricalAuthorityRegistry([root])
            if registry is None else registry
        ),
        original_content=(
            content if document is None else document
        ),
        assessed_at_utc=(
            utc(2025)
            if assessed_at is None else assessed_at
        ),
    )


@pytest.mark.parametrize("origin", [
    "SYNTHETIC",
    "LOCAL_DECLARATION",
    "EXTERNAL_DECLARATION",
])
def test_valid_declared_origins(acquisition_case, origin):
    root, acquisition, document = acquisition_case

    acquisition = replace(acquisition, origin=origin)

    result = assess(
        acquisition_case,
        acquisition=acquisition,
    )

    assert result["status"] == (
        "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED"
    )

    assert result["origin"] == origin
    assert result["authority_key_fingerprint"] == root.fingerprint
    assert result["document_sha256"] == digest(document)

    assert result["external_origin_claimed"] is (
        origin == "EXTERNAL_DECLARATION"
    )

    for field in (
        "declared_root_matched",
        "declared_acquisition_reference_matched",
        "declared_key_pin_matched",
        "original_content_hash_verified",
        "canonical_key_document_matched",
        "declared_chronology_valid",
    ):
        assert result[field] is True

    for field in (
        "external_provider_authenticated",
        "external_channel_authenticated",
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


def test_canonical_digest(acquisition_case):
    root, acquisition, document = acquisition_case

    result = assess(acquisition_case)

    assert result == assess(acquisition_case)

    assert result["acquisition_sha256"] == digest(
        canonical_historical_authority_acquisition(
            acquisition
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

    payload = json.loads(document)

    assert payload["public_key_hex"] == (
        root.public_key_bytes.hex()
    )


@pytest.mark.parametrize("field,value,reason", [
    (
        "authority_id",
        "OTHER_AUTHORITY",
        "AUTHORITY_ROOT_NOT_REGISTERED",
    ),
    (
        "authority_key_id",
        "OTHER_KEY",
        "AUTHORITY_ROOT_NOT_REGISTERED",
    ),
    (
        "acquisition_reference",
        "OTHER_REFERENCE",
        "AUTHORITY_ACQUISITION_REFERENCE_MISMATCH",
    ),
    (
        "authority_key_fingerprint",
        "0" * 64,
        "AUTHORITY_ACQUISITION_KEY_PIN_MISMATCH",
    ),
    (
        "document_sha256",
        "0" * 64,
        "AUTHORITY_ACQUISITION_DOCUMENT_HASH_MISMATCH",
    ),
    (
        "origin",
        "INDEPENDENT_VERIFIED",
        "AUTHORITY_ACQUISITION_ORIGIN_INVALID",
    ),
    (
        "provider_id",
        "",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "channel_id",
        "INVALID CHANNEL",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "acquisition_id",
        "",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "document_sha256",
        "NOT_A_HASH",
        "AUTHORITY_ACQUISITION_HASH_INVALID",
    ),
    (
        "authority_key_fingerprint",
        "A" * 64,
        "AUTHORITY_ACQUISITION_HASH_INVALID",
    ),
])
def test_invalid_metadata(
    acquisition_case, field, value, reason
):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        assess(
            acquisition_case,
            acquisition=changed,
        )


@pytest.mark.parametrize("document", [
    b"",
    pytest.param(b"x" * 65537, id="oversized-document"),
    "not-bytes",
    bytearray(b"document"),
])
def test_invalid_document_format(
    acquisition_case, document
):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_DOCUMENT_INVALID",
    ):
        assess(
            acquisition_case,
            document=document,
        )


def test_document_tampering(acquisition_case):
    root, acquisition, document = acquisition_case

    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_DOCUMENT_HASH_MISMATCH",
    ):
        assess(
            acquisition_case,
            document=document + b" ",
        )


def test_rehashed_false_document(acquisition_case):
    root, acquisition, document = acquisition_case

    payload = json.loads(document)
    payload["public_key_hex"] = "00" * 32

    changed = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")

    forged = replace(
        acquisition,
        document_sha256=digest(changed),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_KEY_DOCUMENT_MISMATCH",
    ):
        assess(
            acquisition_case,
            acquisition=forged,
            document=changed,
        )


def test_future_acquisition(acquisition_case):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=utc(2026),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_IN_FUTURE",
    ):
        assess(
            acquisition_case,
            acquisition=changed,
        )


def test_naive_acquisition_time(acquisition_case):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=datetime(2024, 1, 1),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIME_INVALID",
    ):
        assess(
            acquisition_case,
            acquisition=changed,
        )


def test_naive_assessment_time(acquisition_case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIME_INVALID",
    ):
        assess(
            acquisition_case,
            assessed_at=datetime(2025, 1, 1),
        )


@pytest.mark.parametrize("mode,reason", [
    ("missing", "AUTHORITY_ROOT_NOT_REGISTERED"),
    ("revoked", "AUTHORITY_ROOT_REVOKED"),
    ("expired", "AUTHORITY_ROOT_EXPIRED"),
    ("future", "AUTHORITY_ROOT_NOT_YET_VALID"),
])
def test_blocked_registry(
    acquisition_case, mode, reason
):
    root, acquisition, document = acquisition_case

    assessed_at = utc(2025)

    if mode == "missing":
        roots = []

    elif mode == "revoked":
        roots = [replace(root, revoked=True)]

    elif mode == "expired":
        roots = [root]
        assessed_at = utc(2030)

    else:
        roots = [
            replace(root, valid_from_utc=utc(2026))
        ]

    with pytest.raises(ValueError, match=reason):
        assess(
            acquisition_case,
            registry=HistoricalAuthorityRegistry(roots),
            assessed_at=assessed_at,
        )


def test_invalid_registry_type(acquisition_case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_REGISTRY_INVALID",
    ):
        assess(
            acquisition_case,
            registry={},
        )


def test_acquisition_time_boundary(acquisition_case):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=utc(2025),
    )

    result = assess(
        acquisition_case,
        acquisition=changed,
    )

    assert result["declared_chronology_valid"] is True
    assert result["trusted_signing_time_verified"] is False


def test_prevalidity_acquisition_is_preliminary(
    acquisition_case
):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=root.valid_from_utc - timedelta(days=1),
    )

    result = assess(
        acquisition_case,
        acquisition=changed,
    )

    assert result["declared_chronology_valid"] is True
    assert result["independent_acquisition_verified"] is False
    assert result["release_authorized"] is False
