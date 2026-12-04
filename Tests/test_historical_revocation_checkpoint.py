from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import copy
import hashlib
import pickle
import shutil

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from Core.mt5_broker_trust_registry import (
    HistoricalAuthorityRoot,
    HistoricalAuthorityRegistry,
    HistoricalRevocationCheckpointEvidence,
    HistoricalRevocationCheckpointRequest,
    canonical_historical_revocation_checkpoint,
    assess_historical_revocation_checkpoint,
)

from Database.historical_revocation_store import (
    HistoricalRevocationStore,
)


@pytest.fixture
def case(tmp_path):
    now = datetime.now(timezone.utc)

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()

    fingerprint = hashlib.sha256(public).hexdigest()

    root = HistoricalAuthorityRoot(
        authority_id="TEST-CUSTODIAN",
        key_id="TEST-KEY",
        public_key_bytes=public,
        expected_fingerprint=fingerprint,
        valid_from_utc=now - timedelta(days=1),
        valid_until_utc=now + timedelta(days=1),
        acquisition_reference="SYNTHETIC-TEST",
    )

    store = HistoricalRevocationStore.initialize(
        tmp_path / "revocation.sqlite"
    )

    return {
        "private": private,
        "root": root,
        "registry": HistoricalAuthorityRegistry([root]),
        "store": store,
        "now": now,
    }


def request(case):
    return HistoricalRevocationCheckpointRequest(
        archive_id=case["store"].checkpoint()["archive_id"],
        custodian_id=case["root"].authority_id,
        custodian_key_id=case["root"].key_id,
        custodian_key_fingerprint=case["root"].fingerprint,
        max_response_age_seconds=300,
    )


def response(case, req, checkpoint=None):
    payload = req.request_payload()

    requested = datetime.fromisoformat(
        payload["requested_at_utc"]
    )

    if checkpoint is None:
        checkpoint = case["store"].checkpoint()

    return HistoricalRevocationCheckpointEvidence(
        checkpoint_id="TEST-CHECKPOINT",
        archive_id=checkpoint["archive_id"],
        event_count=checkpoint["event_count"],
        chain_head_sha256=checkpoint["chain_head_sha256"],
        custodian_id=payload["custodian_id"],
        custodian_key_id=payload["custodian_key_id"],
        custodian_key_fingerprint=(
            payload["custodian_key_fingerprint"]
        ),
        request_nonce=payload["request_nonce"],
        requested_at_utc=requested,
        issued_at_utc=requested,
        expires_at_utc=requested + timedelta(minutes=10),
    )


def sign(case, evidence):
    return case["private"].sign(
        canonical_historical_revocation_checkpoint(evidence)
    )


def assess(case, req, evidence, signature=None, **changes):
    payload = req.request_payload()

    arguments = {
        "custodian_registry": case["registry"],
        "expected_custodian_id": payload["custodian_id"],
        "expected_custodian_key_id": payload["custodian_key_id"],
        "expected_custodian_fingerprint":
            payload["custodian_key_fingerprint"],
        "expected_archive_id": payload["archive_id"],
        "expected_request_nonce": payload["request_nonce"],
        "expected_requested_at_utc": datetime.fromisoformat(
            payload["requested_at_utc"]
        ),
        "signature": (
            sign(case, evidence)
            if signature is None else signature
        ),
        "assessed_at_utc": evidence.requested_at_utc,
        "max_response_age_seconds": 300,
    }

    arguments.update(changes)

    return assess_historical_revocation_checkpoint(
        evidence, **arguments
    )


def consume(case, req, evidence, signature=None):
    return req.consume(
        evidence,
        signature=(
            sign(case, evidence)
            if signature is None else signature
        ),
        custodian_registry=case["registry"],
        revocation_store=case["store"],
    )


def append_event(case, status="GOOD"):
    now = case["now"]

    return case["store"].record_verified_declaration(
        authority_id="TEST-AUTHORITY",
        authority_key_id="TEST-AUTHORITY-KEY",
        authority_key_fingerprint="a" * 64,
        evidence_id="EVENT-" + status,
        evidence_sha256=hashlib.sha256(
            status.encode("ascii")
        ).hexdigest(),
        observed_at_utc=now,
        issued_at_utc=now,
        status=status,
    )


def assert_no_authorization(result):
    for field in (
        "independent_custodian_authority_verified",
        "independent_checkpoint_current_verified",
        "independent_revocation_status_verified",
        "revocation_rollback_protection_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert result[field] is False


def test_valid_signature(case):
    req = request(case)
    evidence = response(case, req)

    result = assess(case, req, evidence)

    assert result["status"] == (
        "PRELIMINARY_DECLARED_CHECKPOINT_SIGNATURE_VALID"
    )

    assert result["declared_custodian_signature_verified"]
    assert_no_authorization(result)


def test_tampered_signature(case):
    req = request(case)
    evidence = response(case, req)

    signature = sign(case, evidence)
    signature = bytes([signature[0] ^ 1]) + signature[1:]

    with pytest.raises(
        ValueError,
        match="REVOCATION_CHECKPOINT_SIGNATURE_FAILED",
    ):
        assess(case, req, evidence, signature)


@pytest.mark.parametrize(
    "field,value,reason",
    [
        (
            "custodian_id",
            "WRONG-CUSTODIAN",
            "CUSTODIAN_MISMATCH",
        ),
        (
            "custodian_key_fingerprint",
            "b" * 64,
            "KEY_PIN_MISMATCH",
        ),
        (
            "archive_id",
            "f" * 32,
            "ARCHIVE_MISMATCH",
        ),
        (
            "request_nonce",
            "c" * 64,
            "NONCE_MISMATCH",
        ),
    ],
)
def test_signed_wrong_binding(case, field, value, reason):
    req = request(case)

    evidence = replace(
        response(case, req),
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        assess(case, req, evidence)


def test_response_age_boundary(case):
    req = request(case)
    evidence = response(case, req)

    result = assess(
        case, req, evidence,
        assessed_at_utc=(
            evidence.requested_at_utc
            + timedelta(seconds=300)
        ),
    )

    assert result["declared_response_freshness_valid"]


def test_stale_response(case):
    req = request(case)
    evidence = response(case, req)

    with pytest.raises(ValueError, match="RESPONSE_STALE"):
        assess(
            case, req, evidence,
            assessed_at_utc=(
                evidence.requested_at_utc
                + timedelta(seconds=300, microseconds=1)
            ),
        )


def test_expired_response(case):
    req = request(case)
    evidence = response(case, req)

    with pytest.raises(
        ValueError,
        match="RESPONSE_TIME_INVALID",
    ):
        assess(
            case, req, evidence,
            assessed_at_utc=evidence.expires_at_utc,
        )


def test_coherent_checkpoint(case):
    append_event(case)

    req = request(case)
    evidence = response(case, req)

    result = consume(case, req, evidence)

    assert result["status"] == (
        "PRELIMINARY_DECLARED_CHECKPOINT_COHERENT"
    )

    assert result["local_head_matches_declared"] is True
    assert result["external_confirmation_pending"] is False
    assert result["pending_event_count"] == 0
    assert_no_authorization(result)


def test_pending_local_extension(case):
    req = request(case)
    evidence = response(case, req)

    append_event(case)

    result = consume(case, req, evidence)

    assert result["status"] == (
        "PENDING_EXTERNAL_CHECKPOINT_CONFIRMATION"
    )

    assert result["pending_event_count"] == 1
    assert result["external_confirmation_pending"] is True
    assert result["local_head_matches_declared"] is False
    assert_no_authorization(result)


def test_restored_archive_blocked(case, tmp_path):
    append_event(case)

    path = tmp_path / "revocation.sqlite"
    old = tmp_path / "old.sqlite"

    shutil.copy2(path, old)

    append_event(case, "REVOKED")

    req = request(case)
    evidence = response(case, req)

    shutil.copy2(old, path)

    case["store"] = HistoricalRevocationStore(path)

    with pytest.raises(
        ValueError,
        match="REVOCATION_CHECKPOINT_ROLLBACK",
    ):
        consume(case, req, evidence)

    assert req.consumed is True


def test_request_cannot_be_reused(case):
    req = request(case)
    evidence = response(case, req)

    consume(case, req, evidence)

    assert req.consumed is True

    with pytest.raises(ValueError, match="ALREADY_CONSUMED"):
        consume(case, req, evidence)


def test_invalid_response_burns_request(case):
    req = request(case)
    evidence = response(case, req)

    with pytest.raises(ValueError, match="SIGNATURE_FAILED"):
        consume(case, req, evidence, b"\x00" * 64)

    assert req.consumed is True

    with pytest.raises(ValueError, match="ALREADY_CONSUMED"):
        consume(case, req, evidence)


def test_new_request_rejects_old_response(case):
    first = request(case)
    second = request(case)

    evidence = response(case, first)

    assert (
        first.request_payload()["request_nonce"]
        != second.request_payload()["request_nonce"]
    )

    with pytest.raises(ValueError, match="NONCE_MISMATCH"):
        consume(case, second, evidence)


def test_consumed_payload_unavailable(case):
    req = request(case)

    consume(case, req, response(case, req))

    with pytest.raises(ValueError, match="ALREADY_CONSUMED"):
        req.request_payload()


def test_concurrent_consumption(case):
    req = request(case)
    evidence = response(case, req)
    signature = sign(case, evidence)

    def attempt():
        try:
            consume(case, req, evidence, signature)
            return "SUCCESS"
        except ValueError as error:
            assert "ALREADY_CONSUMED" in str(error)
            return "BLOCKED"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(lambda _: attempt(), range(2))
        )

    assert sorted(results) == ["BLOCKED", "SUCCESS"]


@pytest.mark.parametrize(
    "operation",
    [copy.copy, copy.deepcopy, pickle.dumps],
)
def test_request_copy_and_serialization_blocked(
    case, operation
):
    req = request(case)

    with pytest.raises(TypeError, match="FORBIDDEN"):
        operation(req)
