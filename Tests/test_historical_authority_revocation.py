
"""Offline synthetic historical authority revocation tests."""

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
    HistoricalAuthorityRevocationEvidence,
    canonical_historical_authority_revocation,
    assess_historical_authority_revocation,
)


NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def make_root(identity, private):
    public = private.public_key().public_bytes_raw()

    return HistoricalAuthorityRoot(
        authority_id=identity,
        key_id="KEY_A",
        public_key_bytes=public,
        expected_fingerprint=digest(public),
        valid_from_utc=NOW - timedelta(days=365),
        valid_until_utc=NOW + timedelta(days=365),
        acquisition_reference="SYNTHETIC_TEST",
    )


@pytest.fixture
def case():
    private = Ed25519PrivateKey.generate()

    authority = make_root(
        "TEST_AUTHORITY",
        Ed25519PrivateKey.generate(),
    )

    responder = make_root(
        "TEST_RESPONDER",
        private,
    )

    evidence = HistoricalAuthorityRevocationEvidence(
        evidence_id="REVOCATION_A",
        authority_id=authority.authority_id,
        authority_key_id=authority.key_id,
        authority_key_fingerprint=authority.fingerprint,
        responder_id=responder.authority_id,
        responder_key_id=responder.key_id,
        responder_key_fingerprint=responder.fingerprint,
        status="GOOD",
        observed_at_utc=NOW - timedelta(seconds=60),
        issued_at_utc=NOW - timedelta(seconds=30),
        expires_at_utc=NOW + timedelta(seconds=300),
    )

    return private, authority, responder, evidence


def assess(case, *, evidence=None, signature=None, **changes):
    private, authority, responder, original = case

    evidence = original if evidence is None else evidence

    if signature is None:
        signature = private.sign(
            canonical_historical_authority_revocation(
                evidence
            )
        )

    options = {
        "authority_registry":
            HistoricalAuthorityRegistry([authority]),
        "responder_registry":
            HistoricalAuthorityRegistry([responder]),
        "expected_responder_id":
            responder.authority_id,
        "expected_responder_key_id":
            responder.key_id,
        "expected_responder_fingerprint":
            responder.fingerprint,
        "signature": signature,
        "assessed_at_utc": NOW,
        "max_observation_age_seconds": 120,
    }

    options.update(changes)

    return assess_historical_authority_revocation(
        evidence,
        **options,
    )


def test_valid_good_status(case):
    result = assess(case)

    assert result["status"] == (
        "PRELIMINARY_DECLARED_GOOD_STATUS"
    )

    assert result["declared_revocation_status"] == "GOOD"

    for field in (
        "declared_target_key_matched",
        "declared_responder_pin_matched",
        "declared_responder_key_separate",
        "declared_revocation_signature_verified",
        "declared_revocation_evidence_current",
    ):
        assert result[field] is True

    for field in (
        "independent_responder_authority_verified",
        "independent_revocation_status_verified",
        "independent_acquisition_verified",
        "independent_authority_verified",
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

    assert result["evidence_sha256"] == digest(
        canonical_historical_authority_revocation(
            case[3]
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


@pytest.mark.parametrize("status,reason", [
    (
        "REVOKED",
        "AUTHORITY_REVOCATION_CONFIRMED_DECLARED",
    ),
    (
        "UNKNOWN",
        "AUTHORITY_REVOCATION_STATUS_UNKNOWN",
    ),
])
def test_blocked_status(case, status, reason):
    original = case[3]

    changed = replace(
        original,
        status=status,
        revoked_at_utc=(
            original.observed_at_utc
            if status == "REVOKED" else None
        ),
    )

    with pytest.raises(ValueError, match=reason):
        assess(case, evidence=changed)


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
        "authority_key_fingerprint",
        "0" * 64,
        "AUTHORITY_REVOCATION_TARGET_PIN_MISMATCH",
    ),
    (
        "responder_id",
        "OTHER_RESPONDER",
        "AUTHORITY_REVOCATION_RESPONDER_MISMATCH",
    ),
    (
        "responder_key_id",
        "OTHER_KEY",
        "AUTHORITY_REVOCATION_RESPONDER_MISMATCH",
    ),
    (
        "responder_key_fingerprint",
        "0" * 64,
        "AUTHORITY_REVOCATION_RESPONDER_PIN_MISMATCH",
    ),
], ids=[
    "target-id",
    "target-key",
    "target-pin",
    "responder-id",
    "responder-key",
    "responder-pin",
])
def test_signed_binding_mismatch(
    case, field, value, reason
):
    changed = replace(
        case[3],
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        assess(case, evidence=changed)


@pytest.mark.parametrize("field,value,reason", [
    (
        "status",
        "TRUSTED",
        "AUTHORITY_REVOCATION_STATUS_INVALID",
    ),
    (
        "evidence_id",
        "",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "authority_key_fingerprint",
        "INVALID",
        "AUTHORITY_REVOCATION_FINGERPRINT_INVALID",
    ),
    (
        "observed_at_utc",
        datetime(2025, 1, 1),
        "AUTHORITY_TIME_INVALID",
    ),
    (
        "observed_at_utc",
        NOW,
        "AUTHORITY_REVOCATION_CHRONOLOGY_INVALID",
    ),
    (
        "expires_at_utc",
        NOW - timedelta(seconds=30),
        "AUTHORITY_REVOCATION_CHRONOLOGY_INVALID",
    ),
    (
        "revoked_at_utc",
        NOW,
        "AUTHORITY_REVOCATION_UNEXPECTED_EFFECTIVE_TIME",
    ),
    (
        "status",
        "REVOKED",
        "AUTHORITY_TIME_INVALID",
    ),
], ids=[
    "invalid-status",
    "invalid-id",
    "invalid-hash",
    "naive-time",
    "observation-after-issuance",
    "invalid-expiry",
    "unexpected-revocation-time",
    "missing-revocation-time",
])
def test_invalid_payload(
    case, field, value, reason
):
    changed = replace(
        case[3],
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        canonical_historical_authority_revocation(
            changed
        )


def test_future_revocation_effective_time(case):
    changed = replace(
        case[3],
        status="REVOKED",
        revoked_at_utc=NOW,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_EFFECTIVE_TIME_INVALID",
    ):
        assess(case, evidence=changed)


@pytest.mark.parametrize("age", [0, -1, 86401, True, 1.5])
def test_invalid_max_age(case, age):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_MAX_AGE_INVALID",
    ):
        assess(
            case,
            max_observation_age_seconds=age,
        )


def test_freshness_boundary(case):
    result = assess(
        case,
        max_observation_age_seconds=60,
    )

    assert result[
        "declared_revocation_evidence_current"
    ] is True

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_EVIDENCE_STALE",
    ):
        assess(
            case,
            max_observation_age_seconds=59,
        )


@pytest.mark.parametrize("time", [
    NOW - timedelta(seconds=31),
    NOW + timedelta(seconds=300),
], ids=["before-issuance", "at-expiry"])
def test_evidence_not_current(case, time):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_EVIDENCE_NOT_CURRENT",
    ):
        assess(case, assessed_at_utc=time)


def test_invalid_signature(case):
    signature = case[0].sign(
        canonical_historical_authority_revocation(
            case[3]
        )
    )

    changed = bytes([
        signature[0] ^ 1
    ]) + signature[1:]

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(case, signature=changed)


def test_tampered_signed_evidence(case):
    signature = case[0].sign(
        canonical_historical_authority_revocation(
            case[3]
        )
    )

    changed = replace(
        case[3],
        evidence_id="ALTERED_EVIDENCE",
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(
            case,
            evidence=changed,
            signature=signature,
        )


def test_wrong_signing_key(case):
    signature = Ed25519PrivateKey.generate().sign(
        canonical_historical_authority_revocation(
            case[3]
        )
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(case, signature=signature)


@pytest.mark.parametrize("signature", [
    b"",
    b"x" * 63,
    b"x" * 65,
    "invalid",
], ids=[
    "empty",
    "short",
    "long",
    "wrong-type",
])
def test_signature_format(case, signature):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_SIGNATURE_INVALID",
    ):
        assess(case, signature=signature)


@pytest.mark.parametrize("role", [
    "authority",
    "responder",
])
@pytest.mark.parametrize("mode,reason", [
    ("missing", "AUTHORITY_ROOT_NOT_REGISTERED"),
    ("revoked", "AUTHORITY_ROOT_REVOKED"),
    ("expired", "AUTHORITY_ROOT_EXPIRED"),
    ("future", "AUTHORITY_ROOT_NOT_YET_VALID"),
])
def test_blocked_registry(case, role, mode, reason):
    record = case[1] if role == "authority" else case[2]

    if mode == "missing":
        records = []

    elif mode == "revoked":
        records = [replace(record, revoked=True)]

    elif mode == "expired":
        records = [
            replace(record, valid_until_utc=NOW)
        ]

    else:
        records = [
            replace(
                record,
                valid_from_utc=NOW + timedelta(days=1),
            )
        ]

    with pytest.raises(ValueError, match=reason):
        assess(
            case,
            **{
                role + "_registry":
                    HistoricalAuthorityRegistry(records)
            },
        )


def test_shared_registry_blocked(case):
    registry = HistoricalAuthorityRegistry(
        [case[1], case[2]]
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_REGISTRY_NOT_SEPARATE",
    ):
        assess(
            case,
            authority_registry=registry,
            responder_registry=registry,
        )


@pytest.mark.parametrize("mode", [
    "same-key",
    "same-identity",
])
def test_responder_separation(case, mode):
    private, authority, responder, evidence = case

    if mode == "same-key":
        authority = make_root(
            authority.authority_id,
            private,
        )

    else:
        authority = replace(
            authority,
            authority_id=responder.authority_id,
            key_id="OTHER_KEY",
        )

    changed = replace(
        evidence,
        authority_id=authority.authority_id,
        authority_key_id=authority.key_id,
        authority_key_fingerprint=authority.fingerprint,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_RESPONDER_NOT_SEPARATE",
    ):
        assess(
            case,
            evidence=changed,
            authority_registry=(
                HistoricalAuthorityRegistry([authority])
            ),
        )


def test_responder_observation_before_validity(case):
    responder = replace(
        case[2],
        valid_from_utc=NOW - timedelta(seconds=45),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_OUTSIDE_RESPONDER_VALIDITY",
    ):
        assess(
            case,
            responder_registry=(
                HistoricalAuthorityRegistry([responder])
            ),
        )


def test_actual_responder_pin_mismatch(case):
    responder = make_root(
        case[2].authority_id,
        Ed25519PrivateKey.generate(),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_ACTUAL_PIN_MISMATCH",
    ):
        assess(
            case,
            responder_registry=(
                HistoricalAuthorityRegistry([responder])
            ),
        )


def test_invalid_registry_type(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_REGISTRY_INVALID",
    ):
        assess(case, responder_registry={})


def test_invalid_expected_pin(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_EXPECTED_PIN_INVALID",
    ):
        assess(
            case,
            expected_responder_fingerprint="INVALID",
        )


def test_naive_assessment_time(case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIME_INVALID",
    ):
        assess(
            case,
            assessed_at_utc=datetime(2025, 1, 1),
        )



# ============================================================
# B45C20G3B - SIGNED PERSISTENT REVOCATION INTEGRATION
# ============================================================

from Database.historical_revocation_store import (
    HistoricalRevocationStore,
    HistoricalRevocationStoreError,
)


@pytest.fixture
def persistent_revocation_store(tmp_path):
    path = tmp_path / "signed_revocations.sqlite3"
    HistoricalRevocationStore.initialize(path)
    return HistoricalRevocationStore(path)


def test_persistent_signed_good(
    case,
    persistent_revocation_store,
):
    result = assess(
        case,
        revocation_store=persistent_revocation_store,
    )

    assert result["local_revocation_history_checked"] is True

    receipt = result["local_revocation_persistence_receipt"]

    assert receipt["sequence"] == 1
    assert receipt["declared_status"] == "GOOD"
    assert receipt["declared_good"] is True
    assert receipt["evidence_sha256"] == result["evidence_sha256"]

    for field in (
        "independent_revocation_status_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert result[field] is False
        assert receipt[field] is False


def test_persistent_signed_replay_is_stable(
    case,
    persistent_revocation_store,
):
    first = assess(
        case,
        revocation_store=persistent_revocation_store,
    )

    second = assess(
        case,
        revocation_store=persistent_revocation_store,
    )

    assert first == second

    assert (
        first["assessment_sha256"]
        == second["assessment_sha256"]
    )

    assert (
        "idempotent_replay"
        not in second["local_revocation_persistence_receipt"]
    )

    unsigned = dict(second)
    expected = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert digest(encoded) == expected


def test_persistent_signed_reopen(
    case,
    tmp_path,
):
    path = tmp_path / "reopen.sqlite3"

    HistoricalRevocationStore.initialize(path)

    first = assess(
        case,
        revocation_store=HistoricalRevocationStore(path),
    )

    second = assess(
        case,
        revocation_store=HistoricalRevocationStore(path),
    )

    assert first == second

    assert (
        second["local_revocation_persistence_receipt"]["sequence"]
        == 1
    )


def test_persistent_invalid_signature_does_not_write(
    case,
    persistent_revocation_store,
):
    before = persistent_revocation_store.verify_integrity()

    invalid = Ed25519PrivateKey.generate().sign(
        canonical_historical_authority_revocation(case[3])
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_SIGNATURE_VERIFICATION_FAILED",
    ):
        assess(
            case,
            signature=invalid,
            revocation_store=persistent_revocation_store,
        )

    assert persistent_revocation_store.verify_integrity() == before


def test_persistent_signed_rollback_blocked(
    case,
    persistent_revocation_store,
):
    assess(
        case,
        revocation_store=persistent_revocation_store,
    )

    older = replace(
        case[3],
        evidence_id="OLDER_SIGNED_EVIDENCE",
        observed_at_utc=(
            case[3].observed_at_utc - timedelta(seconds=10)
        ),
        issued_at_utc=(
            case[3].issued_at_utc - timedelta(seconds=10)
        ),
    )

    before = persistent_revocation_store.verify_integrity()

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_ROLLBACK_DETECTED",
    ):
        assess(
            case,
            evidence=older,
            revocation_store=persistent_revocation_store,
        )

    assert persistent_revocation_store.verify_integrity() == before


def test_persistent_signed_revoked_is_recorded(
    case,
    persistent_revocation_store,
):
    before = persistent_revocation_store.verify_integrity()

    revoked = replace(
        case[3],
        evidence_id="SIGNED_REVOCATION",
        status="REVOKED",
        revoked_at_utc=case[3].observed_at_utc,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_CONFIRMED_DECLARED",
    ):
        assess(
            case,
            evidence=revoked,
            revocation_store=persistent_revocation_store,
        )

    after = persistent_revocation_store.verify_integrity()

    assert after != before


def test_persistent_signed_good_after_revoked_blocked(
    case,
    tmp_path,
):
    path = tmp_path / "permanent_block.sqlite3"

    HistoricalRevocationStore.initialize(path)

    revoked = replace(
        case[3],
        evidence_id="SIGNED_REVOCATION",
        status="REVOKED",
        revoked_at_utc=case[3].observed_at_utc,
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_CONFIRMED_DECLARED",
    ):
        assess(
            case,
            evidence=revoked,
            revocation_store=HistoricalRevocationStore(path),
        )

    newer_good = replace(
        case[3],
        evidence_id="NEWER_SIGNED_GOOD",
        observed_at_utc=(
            case[3].observed_at_utc + timedelta(seconds=10)
        ),
        issued_at_utc=(
            case[3].issued_at_utc + timedelta(seconds=10)
        ),
    )

    reopened = HistoricalRevocationStore(path)

    before = reopened.verify_integrity()

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_PERMANENT_BLOCK",
    ):
        assess(
            case,
            evidence=newer_good,
            revocation_store=reopened,
        )

    assert reopened.verify_integrity() == before


def test_persistent_signed_unknown_is_recorded(
    case,
    persistent_revocation_store,
):
    before = persistent_revocation_store.verify_integrity()

    unknown = replace(
        case[3],
        evidence_id="SIGNED_UNKNOWN",
        status="UNKNOWN",
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_REVOCATION_STATUS_UNKNOWN",
    ):
        assess(
            case,
            evidence=unknown,
            revocation_store=persistent_revocation_store,
        )

    after = persistent_revocation_store.verify_integrity()

    assert after != before
