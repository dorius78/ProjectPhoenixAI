"""Offline tests for declared broker public key registry."""

import hashlib

from dataclasses import replace
from datetime import datetime, timezone, timedelta

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from Core.mt5_broker_trust_registry import (
    BrokerKeyRecord,
    BrokerTrustRegistry,
    TrustAssessment,
    TrustRegistryError,
    TrustStatus,
)


NOW = datetime(
    2026, 11, 24,
    tzinfo=timezone.utc,
)


@pytest.fixture
def record():
    key = (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes_raw()
    )

    return BrokerKeyRecord(
        source_id="synthetic-source",
        key_id="synthetic-key",
        server_id="synthetic-server",
        public_key_bytes=key,
        valid_from=NOW - timedelta(days=1),
        valid_until=NOW + timedelta(days=1),
    )


def resolve(registry, **overrides):
    arguments = {
        "source_id": "synthetic-source",
        "key_id": "synthetic-key",
        "server_id": "synthetic-server",
        "now": NOW,
    }

    arguments.update(overrides)

    result = registry.resolve(**arguments)

    assert result.broker_verified is False
    assert result.release_authorized is False

    return result


def test_empty_registry_blocks():
    result = resolve(BrokerTrustRegistry())

    assert result.status is TrustStatus.BLOCKED
    assert result.reason == "KEY_NOT_REGISTERED"
    assert result.record is None


def test_declared_key_match_never_authorizes(record):
    result = resolve(
        BrokerTrustRegistry([record])
    )

    assert result.status is (
        TrustStatus.DECLARED_KEY_MATCH
    )

    assert result.record == record


def test_fingerprint(record):
    assert record.fingerprint == hashlib.sha256(
        record.public_key_bytes
    ).hexdigest()


@pytest.mark.parametrize("field", (
    "source_id",
    "key_id",
    "server_id",
))
def test_wrong_identity_blocks(record, field):
    result = resolve(
        BrokerTrustRegistry([record]),
        **{field: "wrong-identity"},
    )

    assert result.status is TrustStatus.BLOCKED
    assert result.record is None


def test_revoked_key_blocks(record):
    registry = BrokerTrustRegistry([
        replace(record, revoked=True)
    ])

    result = resolve(registry)

    assert result.status is TrustStatus.BLOCKED
    assert result.reason == "KEY_REVOKED"


def test_future_key_blocks(record):
    registry = BrokerTrustRegistry([record])

    result = resolve(
        registry,
        now=record.valid_from
        - timedelta(microseconds=1),
    )

    assert result.reason == "KEY_NOT_YET_VALID"


def test_expired_key_blocks(record):
    registry = BrokerTrustRegistry([record])

    result = resolve(
        registry,
        now=record.valid_until
        + timedelta(seconds=1),
    )

    assert result.reason == "KEY_EXPIRED"


def test_validity_start_is_inclusive(record):
    result = resolve(
        BrokerTrustRegistry([record]),
        now=record.valid_from,
    )

    assert result.status is (
        TrustStatus.DECLARED_KEY_MATCH
    )


def test_validity_end_is_exclusive(record):
    result = resolve(
        BrokerTrustRegistry([record]),
        now=record.valid_until,
    )

    assert result.reason == "KEY_EXPIRED"


def test_duplicate_identity_rejected(record):
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([record, record])


def test_conflicting_duplicate_rejected(record):
    changed = replace(
        record,
        server_id="another-server",
    )

    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([record, changed])


def test_multiple_distinct_keys(record):
    second = replace(
        record,
        key_id="another-key",
    )

    registry = BrokerTrustRegistry([
        record, second
    ])

    assert resolve(registry).record == record

    assert resolve(
        registry,
        key_id="another-key",
    ).record == second


@pytest.mark.parametrize("field", (
    "source_id",
    "key_id",
    "server_id",
))
@pytest.mark.parametrize("invalid", (
    None, "", " ", 123, "bad\nvalue",
))
def test_invalid_identity_rejected(
    record, field, invalid
):
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([
            replace(record, **{field: invalid})
        ])


@pytest.mark.parametrize("invalid", (
    None,
    "",
    b"",
    b"x" * 31,
    b"x" * 33,
    bytearray(32),
))
def test_invalid_public_key_rejected(
    record, invalid
):
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([
            replace(
                record,
                public_key_bytes=invalid,
            )
        ])


@pytest.mark.parametrize("invalid", (
    None, 0, 1, "false",
))
def test_invalid_revocation_flag_rejected(
    record, invalid
):
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([
            replace(record, revoked=invalid)
        ])


def test_invalid_interval_rejected(record):
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([
            replace(
                record,
                valid_until=record.valid_from,
            )
        ])


@pytest.mark.parametrize("invalid", (
    None,
    "2026-11-24",
    datetime(2026, 11, 24),
    datetime(
        2026, 11, 24,
        tzinfo=timezone(timedelta(hours=1)),
    ),
))
def test_invalid_lookup_time_blocks(
    record, invalid
):
    result = resolve(
        BrokerTrustRegistry([record]),
        now=invalid,
    )

    assert result.status is TrustStatus.BLOCKED


def test_naive_key_timestamp_rejected(record):
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([
            replace(
                record,
                valid_from=NOW.replace(tzinfo=None),
            )
        ])


def test_invalid_record_rejected():
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry([None])


def test_invalid_registry_input_rejected():
    with pytest.raises(TrustRegistryError):
        BrokerTrustRegistry(None)


def test_registry_copies_input_collection(record):
    records = [record]
    registry = BrokerTrustRegistry(records)

    records.clear()

    assert resolve(registry).record == record


@pytest.mark.parametrize("field", (
    "broker_verified",
    "release_authorized",
))
def test_authorization_flags_not_constructor_inputs(
    field,
):
    with pytest.raises(TypeError):
        TrustAssessment(
            TrustStatus.DECLARED_KEY_MATCH,
            "SYNTHETIC",
            **{field: True},
        )
