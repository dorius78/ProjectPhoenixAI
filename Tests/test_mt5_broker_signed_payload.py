"""Offline tests for canonical broker evidence payloads."""

import hashlib
import json

from dataclasses import replace
from datetime import datetime, timezone, timedelta

import pytest

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)

from Core.mt5_broker_signed_payload import (
    SignedPayloadError,
    canonical_broker_payload,
    canonical_payload_digest,
)


NONCE = "a" * 64
KEY_ID = "synthetic-test-key"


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


def payload(value, key_id=KEY_ID, nonce=NONCE):
    return canonical_broker_payload(
        value,
        key_id=key_id,
        challenge_nonce=nonce,
    )


def test_payload_is_deterministic():
    assert payload(evidence()) == payload(evidence())


def test_payload_is_canonical_json():
    raw = payload(evidence())
    decoded = json.loads(raw)

    assert raw == json.dumps(
        decoded,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def test_schema_and_purpose_are_bound():
    decoded = json.loads(payload(evidence()))

    assert decoded["schema_version"] == (
        "PHOENIX_BROKER_EVIDENCE_V1"
    )
    assert decoded["purpose"] == "BROKER_EVIDENCE"


def test_digest_matches_canonical_bytes():
    result = canonical_payload_digest(
        evidence(),
        key_id=KEY_ID,
        challenge_nonce=NONCE,
    )

    assert result == hashlib.sha256(
        payload(evidence())
    ).hexdigest()


@pytest.mark.parametrize("field", (
    "source_id",
    "account_scope_id",
    "server_id",
    "session_id",
    "unique_reference",
))
def test_identity_changes_payload(field):
    original = evidence()
    changed = replace(original, **{field: "changed"})

    assert payload(original) != payload(changed)


def test_digest_changes_payload():
    original = evidence()

    assert payload(original) != payload(
        replace(original, evidence_digest="c" * 64)
    )


def test_timestamp_changes_payload():
    original = evidence()

    assert payload(original) != payload(
        replace(
            original,
            acquired_at=original.acquired_at
            + timedelta(seconds=1),
        )
    )


def test_key_id_changes_payload():
    assert payload(evidence()) != payload(
        evidence(), key_id="different-key"
    )


def test_nonce_changes_payload():
    assert payload(evidence()) != payload(
        evidence(), nonce="d" * 64
    )


@pytest.mark.parametrize("field", (
    "source_id",
    "account_scope_id",
    "server_id",
    "session_id",
    "unique_reference",
))
@pytest.mark.parametrize("invalid", (
    None, "", " ", 123, "bad\nvalue", "x" * 257,
))
def test_invalid_identity_rejected(field, invalid):
    with pytest.raises(SignedPayloadError):
        payload(replace(evidence(), **{field: invalid}))


@pytest.mark.parametrize("invalid", (
    None, "", "abc", "g" * 64, "A" * 64, 123,
))
def test_invalid_digest_rejected(invalid):
    with pytest.raises(SignedPayloadError):
        payload(
            replace(evidence(), evidence_digest=invalid)
        )


@pytest.mark.parametrize("invalid", (
    None, "", "abc", "z" * 64, 123,
))
def test_invalid_nonce_rejected(invalid):
    with pytest.raises(SignedPayloadError):
        payload(evidence(), nonce=invalid)


@pytest.mark.parametrize("invalid", (
    None, "", " ", 123, "bad\nkey",
))
def test_invalid_key_rejected(invalid):
    with pytest.raises(SignedPayloadError):
        payload(evidence(), key_id=invalid)


@pytest.mark.parametrize("invalid", (
    None,
    "2026-11-24",
    datetime(2026, 11, 24),
    datetime(
        2026, 11, 24,
        tzinfo=timezone(timedelta(hours=1)),
    ),
))
def test_invalid_timestamp_rejected(invalid):
    with pytest.raises(SignedPayloadError):
        payload(
            replace(evidence(), acquired_at=invalid)
        )


def test_invalid_evidence_rejected():
    with pytest.raises(SignedPayloadError):
        payload(None)


def test_payload_contains_no_authorization():
    decoded = json.loads(payload(evidence()))

    assert "broker_verified" not in decoded
    assert "release_authorized" not in decoded
    assert "trading_authorized" not in decoded
