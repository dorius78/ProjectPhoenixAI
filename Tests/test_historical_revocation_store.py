import hashlib
import sqlite3

from datetime import datetime, timedelta, timezone

import pytest

from Database.historical_revocation_store import (
    HistoricalRevocationStore,
    HistoricalRevocationStoreError,
)


BASE = datetime(
    2026, 1, 1, tzinfo=timezone.utc
)


def digest(value):
    return hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()


@pytest.fixture
def store(tmp_path):
    return HistoricalRevocationStore.initialize(
        tmp_path / "revocations.sqlite"
    )


def declaration(
    evidence_id,
    minute,
    status="GOOD",
    authority="AUTHORITY-A",
    fingerprint=None,
    issued_minute=None,
):
    if fingerprint is None:
        fingerprint = digest("KEY-A")

    if issued_minute is None:
        issued_minute = minute

    return {
        "authority_id": authority,
        "authority_key_id": "KEY-1",
        "authority_key_fingerprint": fingerprint,
        "evidence_id": evidence_id,
        "evidence_sha256": digest(
            f"{authority}:{fingerprint}:"
            f"{evidence_id}:{minute}:"
            f"{issued_minute}:{status}"
        ),
        "observed_at_utc": BASE + timedelta(
            minutes=minute
        ),
        "issued_at_utc": BASE + timedelta(
            minutes=issued_minute
        ),
        "status": status,
    }


def record(store, *args, **kwargs):
    return store.record_verified_declaration(
        **declaration(*args, **kwargs)
    )


def test_missing_store_not_created(tmp_path):
    path = tmp_path / "missing.sqlite"

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_STORE_MISSING",
    ):
        HistoricalRevocationStore(path)

    assert not path.exists()


def test_explicit_initialization_no_overwrite(store):
    with pytest.raises(FileExistsError):
        HistoricalRevocationStore.initialize(
            store.path
        )

    assert store.verify_integrity()["event_count"] == 0


def test_good_record_and_reopen(store):
    receipt = record(store, "E1", 10)

    assert receipt["declared_good"] is True
    assert receipt["idempotent_replay"] is False

    reopened = HistoricalRevocationStore(
        store.path
    )

    assert reopened.verify_integrity()["event_count"] == 1


def test_latest_replay_is_idempotent(store):
    first = record(store, "E1", 10)
    second = record(store, "E1", 10)

    assert second["idempotent_replay"] is True

    assert (
        first["event_sha256"]
        == second["event_sha256"]
    )

    assert store.verify_integrity()["event_count"] == 1


def test_older_good_rejected(store):
    record(store, "E1", 20)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_ROLLBACK_DETECTED",
    ):
        record(store, "E2", 10)

    assert store.verify_integrity()["event_count"] == 1


def test_superseded_good_replay_rejected(store):
    record(store, "E1", 10)
    record(store, "E2", 20)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_ROLLBACK_DETECTED",
    ):
        record(store, "E1", 10)


def test_same_time_good_conflict(store):
    record(store, "E1", 10)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_TIMESTAMP_CONFLICT",
    ):
        record(store, "E2", 10)


def test_good_evidence_id_conflict(store):
    record(store, "E1", 10)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_EVIDENCE_CONFLICT",
    ):
        record(store, "E1", 20)


@pytest.mark.parametrize(
    "revocation_minute",
    [5, 10, 20],
)
def test_revocation_priority(
    store,
    revocation_minute,
):
    record(store, "E1", 10)

    receipt = record(
        store,
        "R1",
        revocation_minute,
        "REVOKED",
    )

    assert receipt["declared_good"] is False
    assert receipt["declared_status"] == "REVOKED"

    reopened = HistoricalRevocationStore(
        store.path
    )

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_PERMANENT_BLOCK",
    ):
        record(reopened, "E2", 30)

    assert reopened.verify_integrity()["event_count"] == 2


def test_conflicting_revocation_id_persists(store):
    record(store, "E1", 10)
    record(store, "E1", 5, "REVOKED")

    reopened = HistoricalRevocationStore(
        store.path
    )

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_PERMANENT_BLOCK",
    ):
        record(reopened, "E2", 20)


def test_revoked_key_blocks_old_good_replay(store):
    record(store, "E1", 10)
    record(store, "R1", 20, "REVOKED")

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_PERMANENT_BLOCK",
    ):
        record(store, "E1", 10)


def test_unknown_blocks_old_good(store):
    record(store, "E1", 20)
    record(store, "U1", 10, "UNKNOWN")

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_ROLLBACK_DETECTED",
    ):
        record(store, "E1", 20)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_ROLLBACK_DETECTED",
    ):
        record(store, "E2", 15)

    receipt = record(store, "E3", 30)

    assert receipt["declared_good"] is True


def test_unknown_same_time_blocks_good(store):
    record(store, "E1", 10)
    record(store, "U1", 10, "UNKNOWN")

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_TIMESTAMP_CONFLICT",
    ):
        record(store, "E2", 10)


def test_issued_time_high_water_mark(store):
    record(
        store,
        "E1",
        10,
        issued_minute=30,
    )

    record(store, "U1", 5, "UNKNOWN")

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_ROLLBACK_DETECTED",
    ):
        record(
            store,
            "E2",
            20,
            issued_minute=25,
        )


def test_distinct_key_isolation(store):
    record(store, "R1", 10, "REVOKED")

    receipt = record(
        store,
        "E2",
        20,
        fingerprint=digest("KEY-B"),
    )

    assert receipt["declared_good"] is True


def test_distinct_authority_isolation(store):
    record(store, "R1", 10, "REVOKED")

    receipt = record(
        store,
        "E2",
        20,
        authority="AUTHORITY-B",
    )

    assert receipt["declared_good"] is True


def test_tampered_history_rejected(store):
    record(store, "E1", 10)

    connection = sqlite3.connect(
        str(store.path)
    )

    try:
        connection.execute(
            "UPDATE revocation_events "
            "SET status = 'UNKNOWN'"
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_STORE_CHAIN_INVALID",
    ):
        HistoricalRevocationStore(store.path)


@pytest.mark.parametrize(
    "status",
    ["GOOD", "UNKNOWN", "REVOKED"],
)
def test_receipt_never_authorizes_trading(
    store,
    status,
):
    receipt = record(
        store,
        "E1",
        10,
        status,
    )

    for field in (
        "independent_revocation_status_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert receipt[field] is False



# B45C20G4B2 - Persistent checkpoint continuity.

def test_checkpoint_genesis(store):
    checkpoint = store.checkpoint()

    assert checkpoint["protocol"] == (
        "PHX_HISTORICAL_REVOCATION_CHECKPOINT_V1"
    )
    assert len(checkpoint["archive_id"]) == 32
    assert checkpoint["event_count"] == 0
    assert checkpoint["chain_head_sha256"] == "0" * 64


def test_checkpoint_reopen_exact(store):
    receipt = record(store, "E1", 10)
    checkpoint = store.checkpoint()

    reopened = HistoricalRevocationStore(
        store.path,
        expected_checkpoint=checkpoint,
    )

    assert reopened.checkpoint() == checkpoint
    assert checkpoint["chain_head_sha256"] == receipt["event_sha256"]


def test_checkpoint_accepts_valid_extension(store):
    record(store, "E1", 10)
    earlier = store.checkpoint()

    record(store, "E2", 20)
    current = store.checkpoint()

    reopened = HistoricalRevocationStore(
        store.path,
        expected_checkpoint=earlier,
    )

    assert reopened.checkpoint() == current
    assert current["event_count"] == 2


def test_checkpoint_rejects_other_archive(store, tmp_path):
    other = HistoricalRevocationStore.initialize(
        tmp_path / "other.sqlite"
    )

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_ARCHIVE_ID_MISMATCH",
    ):
        HistoricalRevocationStore(
            other.path,
            expected_checkpoint=store.checkpoint(),
        )


def test_checkpoint_rejects_wrong_prefix(store):
    record(store, "E1", 10)
    checkpoint = store.checkpoint()
    checkpoint["chain_head_sha256"] = "f" * 64

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_CHECKPOINT_PREFIX_MISMATCH",
    ):
        store.checkpoint(expected=checkpoint)


def test_checkpoint_rejects_restored_good_archive(store):
    record(store, "E1", 10)
    old_bytes = store.path.read_bytes()

    record(store, "R1", 20, "REVOKED")
    confirmed = store.checkpoint()

    store.path.write_bytes(old_bytes)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_CHECKPOINT_ROLLBACK",
    ):
        HistoricalRevocationStore(
            store.path,
            expected_checkpoint=confirmed,
        )


def test_checkpoint_blocks_append_after_replacement(store):
    record(store, "E1", 10)
    old_bytes = store.path.read_bytes()

    record(store, "R1", 20, "REVOKED")
    store.path.write_bytes(old_bytes)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_CHECKPOINT_ROLLBACK",
    ):
        record(store, "E2", 30)


def test_checkpoint_blocks_replay_after_replacement(store):
    record(store, "E1", 10)
    old_bytes = store.path.read_bytes()

    record(store, "R1", 20, "REVOKED")
    store.path.write_bytes(old_bytes)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_CHECKPOINT_ROLLBACK",
    ):
        record(store, "E1", 10)


def test_checkpoint_rejects_invalid_count(store):
    checkpoint = store.checkpoint()
    checkpoint["event_count"] = True

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_CHECKPOINT_INVALID",
    ):
        store.checkpoint(expected=checkpoint)


def make_legacy_v1(store):
    record(store, "E1", 10)
    baseline = store.checkpoint()

    with sqlite3.connect(store.path) as connection:
        connection.execute("DROP TABLE revocation_archive")
        connection.execute("PRAGMA user_version=1")

    return baseline


def test_checkpoint_v1_requires_explicit_migration(store):
    make_legacy_v1(store)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_STORE_MIGRATION_REQUIRED",
    ):
        HistoricalRevocationStore(store.path)


def test_checkpoint_v1_preserves_historical_hash(store):
    baseline = make_legacy_v1(store)

    migrated = HistoricalRevocationStore.migrate_v1(
        store.path,
        approved_event_count=baseline["event_count"],
        approved_chain_head_sha256=baseline["chain_head_sha256"],
    )

    checkpoint = migrated.checkpoint()

    assert checkpoint["event_count"] == baseline["event_count"]
    assert checkpoint["chain_head_sha256"] == baseline["chain_head_sha256"]

    reopened = HistoricalRevocationStore(
        store.path,
        expected_checkpoint=checkpoint,
    )

    assert reopened.checkpoint() == checkpoint


def test_checkpoint_v1_rejects_unapproved_baseline(store):
    baseline = make_legacy_v1(store)

    with pytest.raises(
        HistoricalRevocationStoreError,
        match="REVOCATION_BASELINE_MISMATCH",
    ):
        HistoricalRevocationStore.migrate_v1(
            store.path,
            approved_event_count=baseline["event_count"],
            approved_chain_head_sha256="f" * 64,
        )

    with sqlite3.connect(store.path) as connection:
        assert connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0] == 1
