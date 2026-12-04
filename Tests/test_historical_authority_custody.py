
"""Offline synthetic historical custody evidence tests."""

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
    HistoricalAuthorityCustodyReceipt,
    canonical_historical_custody_manifest,
    canonical_historical_authority_custody,
    historical_signed_subject_sha256,
    assess_historical_authority_custody,
)


NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)
DEPOSITED = NOW - timedelta(seconds=60)
ISSUED = NOW - timedelta(seconds=30)
RETAIN = NOW + timedelta(days=365)
MINIMUM = NOW + timedelta(days=180)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def make_root(private):
    public = private.public_key().public_bytes_raw()

    return HistoricalAuthorityRoot(
        authority_id="TEST_CUSTODIAN",
        key_id="CUSTODY_KEY_A",
        public_key_bytes=public,
        expected_fingerprint=digest(public),
        valid_from_utc=NOW - timedelta(days=365),
        valid_until_utc=NOW + timedelta(days=365),
        acquisition_reference="SYNTHETIC_TEST",
    )


@pytest.fixture
def case():
    producer = Ed25519PrivateKey.generate()
    custodian = Ed25519PrivateKey.generate()

    public = producer.public_key().public_bytes_raw()

    document = b"SYNTHETIC HISTORICAL ECONOMIC DOCUMENT"
    payload = b"SYNTHETIC SIGNED HISTORICAL PAYLOAD"
    signature = producer.sign(payload)

    authority = make_root(custodian)

    manifest = canonical_historical_custody_manifest(
        evidence_id="EVIDENCE_A",
        original_content=document,
        subject_payload=payload,
        subject_signature=signature,
        producer_public_key=public,
    )

    receipt = HistoricalAuthorityCustodyReceipt(
        receipt_id="RECEIPT_A",
        archive_id="ARCHIVE_A",
        archive_object_id="OBJECT_A",
        evidence_id="EVIDENCE_A",
        document_sha256=digest(document),
        signed_subject_sha256=historical_signed_subject_sha256(
            payload,
            signature,
        ),
        manifest_sha256=digest(manifest),
        producer_key_fingerprint=digest(public),
        custodian_id=authority.authority_id,
        custodian_key_id=authority.key_id,
        custodian_key_fingerprint=authority.fingerprint,
        deposited_at_utc=DEPOSITED,
        receipt_issued_at_utc=ISSUED,
        retain_until_utc=RETAIN,
    )

    return {
        "producer": producer,
        "custodian": custodian,
        "authority": authority,
        "document": document,
        "payload": payload,
        "signature": signature,
        "public": public,
        "manifest": manifest,
        "receipt": receipt,
    }


def assess(case, *, receipt=None, **changes):
    authority = case["authority"]

    if receipt is None:
        receipt = case["receipt"]

    options = {
        "custodian_registry":
            HistoricalAuthorityRegistry([authority]),
        "expected_custodian_id":
            authority.authority_id,
        "expected_custodian_key_id":
            authority.key_id,
        "expected_custodian_fingerprint":
            authority.fingerprint,
        "expected_archive_id":
            "ARCHIVE_A",
        "expected_archive_object_id":
            "OBJECT_A",
        "expected_evidence_id":
            "EVIDENCE_A",
        "original_content":
            case["document"],
        "subject_payload":
            case["payload"],
        "subject_signature":
            case["signature"],
        "producer_public_key":
            case["public"],
        "original_manifest":
            case["manifest"],
        "receipt_signature":
            case["custodian"].sign(
                canonical_historical_authority_custody(
                    receipt
                )
            ),
        "assessed_at_utc":
            NOW,
        "minimum_retain_until_utc":
            MINIMUM,
    }

    options.update(changes)

    return assess_historical_authority_custody(
        receipt,
        **options,
    )


def test_valid_custody_receipt(case):
    result = assess(case)

    assert result["status"] == (
        "PRELIMINARY_DECLARED_CUSTODY_RECEIPT_BOUND"
    )

    for field in (
        "declared_archive_scope_matched",
        "declared_document_hash_matched",
        "declared_signed_subject_matched",
        "declared_manifest_content_matched",
        "declared_producer_signature_verified",
        "declared_custodian_signature_verified",
        "declared_custodian_key_pin_matched",
        "declared_custodian_key_separate",
        "declared_retention_period_sufficient",
    ):
        assert result[field] is True

    for field in (
        "independent_archive_retrieval_verified",
        "independent_archive_immutability_verified",
        "independent_custodian_authority_verified",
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

    assert result["receipt_sha256"] == digest(
        canonical_historical_authority_custody(
            case["receipt"]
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


def test_manifest_content(case):
    manifest = json.loads(case["manifest"])

    assert manifest["document_sha256"] == digest(
        case["document"]
    )

    assert manifest["document_size_bytes"] == len(
        case["document"]
    )

    assert manifest["subject_payload_sha256"] == digest(
        case["payload"]
    )

    assert manifest["subject_signature_sha256"] == digest(
        case["signature"]
    )

    assert manifest["producer_key_fingerprint"] == digest(
        case["public"]
    )


@pytest.mark.parametrize("field,value", [
    ("archive_id", "OTHER_ARCHIVE"),
    ("archive_object_id", "OTHER_OBJECT"),
    ("evidence_id", "OTHER_EVIDENCE"),
    ("custodian_id", "OTHER_CUSTODIAN"),
    ("custodian_key_id", "OTHER_KEY"),
])
def test_scope_mismatch(case, field, value):
    changed = replace(
        case["receipt"],
        **{field: value},
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_SCOPE_MISMATCH:" + field,
    ):
        assess(case, receipt=changed)


@pytest.mark.parametrize("field", [
    "document_sha256",
    "signed_subject_sha256",
    "producer_key_fingerprint",
])
def test_content_binding_mismatch(case, field):
    changed = replace(
        case["receipt"],
        **{field: "0" * 64},
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_CONTENT_BINDING_MISMATCH:" + field,
    ):
        assess(case, receipt=changed)


def test_manifest_hash_mismatch(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_MANIFEST_HASH_MISMATCH",
    ):
        assess(
            case,
            original_manifest=case["manifest"] + b" ",
        )


def test_rehashed_false_manifest(case):
    manifest = json.loads(case["manifest"])

    manifest["document_size_bytes"] += 1

    changed = json.dumps(
        manifest,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")

    receipt = replace(
        case["receipt"],
        manifest_sha256=digest(changed),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_MANIFEST_CONTENT_MISMATCH",
    ):
        assess(
            case,
            receipt=receipt,
            original_manifest=changed,
        )


@pytest.mark.parametrize("field", [
    "original_content",
    "subject_payload",
])
def test_tampered_material(case, field):
    content = (
        case["document"]
        if field == "original_content"
        else case["payload"]
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_MANIFEST_CONTENT_MISMATCH",
    ):
        assess(
            case,
            **{field: content + b" altered"},
        )


def test_rehashed_invalid_producer_signature(case):
    signature = case["signature"]

    changed = bytes([
        signature[0] ^ 1
    ]) + signature[1:]

    manifest = canonical_historical_custody_manifest(
        evidence_id="EVIDENCE_A",
        original_content=case["document"],
        subject_payload=case["payload"],
        subject_signature=changed,
        producer_public_key=case["public"],
    )

    receipt = replace(
        case["receipt"],
        manifest_sha256=digest(manifest),
        signed_subject_sha256=historical_signed_subject_sha256(
            case["payload"],
            changed,
        ),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_PRODUCER_SIGNATURE_FAILED",
    ):
        assess(
            case,
            receipt=receipt,
            original_manifest=manifest,
            subject_signature=changed,
        )


def test_wrong_custodian_signature(case):
    signature = Ed25519PrivateKey.generate().sign(
        canonical_historical_authority_custody(
            case["receipt"]
        )
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(
            case,
            receipt_signature=signature,
        )


def test_tampered_receipt(case):
    signature = case["custodian"].sign(
        canonical_historical_authority_custody(
            case["receipt"]
        )
    )

    changed = replace(
        case["receipt"],
        receipt_id="ALTERED_RECEIPT",
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(
            case,
            receipt=changed,
            receipt_signature=signature,
        )


@pytest.mark.parametrize("document", [
    pytest.param(b"", id="empty"),
    pytest.param(b"x" * 16777217, id="oversized"),
    pytest.param("invalid", id="wrong-type"),
    pytest.param(bytearray(b"document"), id="mutable"),
])
def test_invalid_document(case, document):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_DOCUMENT_INVALID",
    ):
        assess(case, original_content=document)


@pytest.mark.parametrize("manifest", [
    pytest.param(b"", id="empty"),
    pytest.param(b"x" * 65537, id="oversized"),
    pytest.param("invalid", id="wrong-type"),
    pytest.param(bytearray(b"manifest"), id="mutable"),
])
def test_invalid_manifest(case, manifest):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_MANIFEST_INVALID",
    ):
        assess(case, original_manifest=manifest)


@pytest.mark.parametrize("signature", [
    b"",
    b"x" * 63,
    b"x" * 65,
    "invalid",
], ids=["empty", "short", "long", "wrong-type"])
def test_invalid_receipt_signature(case, signature):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_SIGNATURE_INVALID",
    ):
        assess(case, receipt_signature=signature)


@pytest.mark.parametrize("public", [
    b"",
    b"x" * 31,
    b"x" * 33,
    "invalid",
], ids=["empty", "short", "long", "wrong-type"])
def test_invalid_producer_key(case, public):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_PRODUCER_KEY_INVALID",
    ):
        assess(case, producer_public_key=public)


def test_retention_boundary(case):
    result = assess(
        case,
        minimum_retain_until_utc=RETAIN,
    )

    assert result[
        "declared_retention_period_sufficient"
    ] is True

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_RETENTION_INSUFFICIENT",
    ):
        assess(
            case,
            minimum_retain_until_utc=(
                RETAIN + timedelta(seconds=1)
            ),
        )


def test_invalid_retention_policy(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_RETENTION_POLICY_INVALID",
    ):
        assess(
            case,
            minimum_retain_until_utc=NOW,
        )


def test_future_receipt(case):
    changed = replace(
        case["receipt"],
        receipt_issued_at_utc=NOW + timedelta(seconds=1),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_RECEIPT_NOT_CURRENT",
    ):
        assess(case, receipt=changed)


def test_expired_receipt(case):
    changed = replace(
        case["receipt"],
        retain_until_utc=NOW,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_RECEIPT_NOT_CURRENT",
    ):
        assess(case, receipt=changed)


@pytest.mark.parametrize("field,value,reason", [
    (
        "receipt_id",
        "",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "manifest_sha256",
        "INVALID",
        "AUTHORITY_CUSTODY_HASH_INVALID",
    ),
    (
        "document_sha256",
        "A" * 64,
        "AUTHORITY_CUSTODY_HASH_INVALID",
    ),
    (
        "deposited_at_utc",
        NOW,
        "AUTHORITY_CUSTODY_CHRONOLOGY_INVALID",
    ),
    (
        "retain_until_utc",
        ISSUED,
        "AUTHORITY_CUSTODY_CHRONOLOGY_INVALID",
    ),
    (
        "deposited_at_utc",
        datetime(2025, 1, 1),
        "AUTHORITY_TIME_INVALID",
    ),
], ids=[
    "invalid-id",
    "invalid-hash",
    "uppercase-hash",
    "deposit-after-issuance",
    "invalid-retention",
    "naive-time",
])
def test_invalid_receipt(case, field, value, reason):
    changed = replace(
        case["receipt"],
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        canonical_historical_authority_custody(
            changed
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
            custodian_registry=(
                HistoricalAuthorityRegistry(records)
            ),
        )


def test_deposit_before_key_validity(case):
    authority = replace(
        case["authority"],
        valid_from_utc=DEPOSITED + timedelta(seconds=1),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_OUTSIDE_KEY_VALIDITY",
    ):
        assess(
            case,
            custodian_registry=(
                HistoricalAuthorityRegistry([authority])
            ),
        )


def test_actual_custodian_pin_mismatch(case):
    authority = make_root(
        Ed25519PrivateKey.generate()
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_ACTUAL_PIN_MISMATCH",
    ):
        assess(
            case,
            custodian_registry=(
                HistoricalAuthorityRegistry([authority])
            ),
        )


def test_declared_custodian_pin_mismatch(case):
    changed = replace(
        case["receipt"],
        custodian_key_fingerprint="0" * 64,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_SIGNER_PIN_MISMATCH",
    ):
        assess(case, receipt=changed)


def test_same_producer_custodian_key(case):
    authority = make_root(case["producer"])

    changed = replace(
        case["receipt"],
        custodian_key_fingerprint=authority.fingerprint,
    )

    signature = case["producer"].sign(
        canonical_historical_authority_custody(
            changed
        )
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_KEY_NOT_SEPARATE",
    ):
        assess(
            case,
            receipt=changed,
            custodian_registry=(
                HistoricalAuthorityRegistry([authority])
            ),
            expected_custodian_fingerprint=(
                authority.fingerprint
            ),
            receipt_signature=signature,
        )


def test_invalid_registry_type(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_REGISTRY_INVALID",
    ):
        assess(case, custodian_registry={})


def test_invalid_expected_pin(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_CUSTODY_EXPECTED_PIN_INVALID",
    ):
        assess(
            case,
            expected_custodian_fingerprint="INVALID",
        )


@pytest.mark.parametrize("field", [
    "assessed_at_utc",
    "minimum_retain_until_utc",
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
