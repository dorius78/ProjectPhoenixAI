import hashlib
import sqlite3

from concurrent.futures import ThreadPoolExecutor

import pytest

from Database.historical_configuration_revision_store import (
    HistoricalConfigurationRevisionStore,
    HistoricalConfigurationRevisionStoreError,
)


def digest(value):
    return hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()


@pytest.fixture
def store(tmp_path):
    return HistoricalConfigurationRevisionStore.initialize(
        tmp_path / "configuration.sqlite"
    )


def declaration(revision=1, configuration_id="CONFIG-A"):

    return {
        "configuration_id": configuration_id,
        "revision": revision,
        "configuration_sha256": digest(
            f"{configuration_id}:{revision}:CONTENT"
        ),
        "authorization_sha256": digest(
            f"{configuration_id}:{revision}:AUTHORIZATION"
        ),
    }


def record(store, revision=1, configuration_id="CONFIG-A", **changes):

    arguments = declaration(revision, configuration_id)

    arguments.update(changes)

    return store.record_verified_authorization(
        **arguments
    )


def test_genesis(store):

    checkpoint = store.checkpoint()

    assert checkpoint["event_count"] == 0
    assert checkpoint["chain_head_sha256"] == "0" * 64
    assert len(checkpoint["archive_id"]) == 32


def test_missing_store_not_created(store, tmp_path):

    missing = tmp_path / "missing.sqlite"

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_STORE_MISSING",
    ):
        HistoricalConfigurationRevisionStore(
            missing,
            expected_checkpoint=store.checkpoint(),
        )

    assert not missing.exists()


def test_explicit_initialization_no_overwrite(store):

    before = store.checkpoint()

    with pytest.raises(FileExistsError):

        HistoricalConfigurationRevisionStore.initialize(
            store.path
        )

    assert store.checkpoint() == before


def test_checkpoint_mandatory(store):

    with pytest.raises(TypeError):

        HistoricalConfigurationRevisionStore(
            store.path
        )


def test_first_revision(store):

    result = record(store)

    assert result["revision"] == 1
    assert result["sequence"] == 1
    assert result["idempotent_replay"] is False
    assert result["local_revision_history_checked"] is True

    assert store.checkpoint()["event_count"] == 1


def test_persistence_after_reopen(store):

    record(store, 1)
    record(store, 2)

    checkpoint = store.checkpoint()

    reopened = HistoricalConfigurationRevisionStore(
        store.path,
        expected_checkpoint=checkpoint,
    )

    assert reopened.checkpoint() == checkpoint

    result = record(reopened, 3)

    assert result["revision"] == 3
    assert result["sequence"] == 3


def test_latest_replay_is_idempotent(store):

    first = record(store, 5)
    second = record(store, 5)

    assert second["idempotent_replay"] is True

    assert first["event_sha256"] == (
        second["event_sha256"]
    )

    assert store.checkpoint()["event_count"] == 1


def test_lower_revision_rejected(store):

    record(store, 5)

    before = store.checkpoint()

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_ROLLBACK",
    ):
        record(store, 4)

    assert store.checkpoint() == before


def test_superseded_replay_rejected(store):

    record(store, 1)
    record(store, 2)

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_ROLLBACK",
    ):
        record(store, 1)


@pytest.mark.parametrize("field", [
    "configuration_sha256",
    "authorization_sha256",
])
def test_same_revision_conflict(store, field):

    record(store, 5)

    before = store.checkpoint()

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_CONFLICT",
    ):
        record(
            store,
            5,
            **{field: digest("ALTERED")},
        )

    assert store.checkpoint() == before


def test_revision_scope_is_configuration(store):

    record(store, 10, "CONFIG-A")

    result = record(store, 1, "CONFIG-B")

    assert result["revision"] == 1
    assert result["sequence"] == 2

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_ROLLBACK",
    ):
        record(store, 9, "CONFIG-A")


def test_revision_gap_allowed(store):

    record(store, 1)

    result = record(store, 10)

    assert result["revision"] == 10


def test_maximum_revision(store):

    maximum = 9223372036854775807

    result = record(store, maximum)

    assert result["revision"] == maximum

    assert record(
        store, maximum
    )["idempotent_replay"] is True


@pytest.mark.parametrize("revision", [
    None,
    True,
    False,
    0,
    -1,
    1.0,
    "1",
    9223372036854775808,
])
def test_invalid_revision(store, revision):

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_INVALID",
    ):
        record(store, revision)

    assert store.checkpoint()["event_count"] == 0


@pytest.mark.parametrize("identity", [
    None,
    "",
    "INVALID ID",
    "x" * 257,
    b"CONFIG-A",
])
def test_invalid_configuration_identity(store, identity):

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_IDENTITY_INVALID",
    ):
        record(store, 1, identity)


@pytest.mark.parametrize("field", [
    "configuration_sha256",
    "authorization_sha256",
])
@pytest.mark.parametrize("value", [
    None,
    "",
    "a" * 63,
    "A" * 64,
    "z" * 64,
    b"a" * 64,
])
def test_invalid_digest(store, field, value):

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_DIGEST_INVALID",
    ):
        record(store, **{field: value})


def test_valid_checkpoint_extension(store):

    record(store, 1)

    earlier = store.checkpoint()

    record(store, 2)

    current = store.checkpoint()

    reopened = HistoricalConfigurationRevisionStore(
        store.path,
        expected_checkpoint=earlier,
    )

    assert reopened.checkpoint() == current


def test_other_archive_rejected(store, tmp_path):

    other = HistoricalConfigurationRevisionStore.initialize(
        tmp_path / "other.sqlite"
    )

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_ARCHIVE_MISMATCH",
    ):
        HistoricalConfigurationRevisionStore(
            other.path,
            expected_checkpoint=store.checkpoint(),
        )


def test_wrong_checkpoint_prefix_rejected(store):

    record(store)

    checkpoint = store.checkpoint()

    checkpoint["chain_head_sha256"] = "f" * 64

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_CHECKPOINT_PREFIX_MISMATCH",
    ):
        HistoricalConfigurationRevisionStore(
            store.path,
            expected_checkpoint=checkpoint,
        )


@pytest.mark.parametrize("field,value", [
    ("protocol", "INVALID"),
    ("archive_id", "x" * 32),
    ("event_count", True),
    ("event_count", -1),
    ("event_count", 9223372036854775808),
    ("chain_head_sha256", "f" * 64),
])
def test_invalid_checkpoint(store, field, value):

    checkpoint = store.checkpoint()

    checkpoint[field] = value

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
    ):
        HistoricalConfigurationRevisionStore(
            store.path,
            expected_checkpoint=checkpoint,
        )


def test_restored_archive_rejected_after_reopen(store):

    record(store, 1)

    old = store.path.read_bytes()

    record(store, 2)

    confirmed = store.checkpoint()

    store.path.write_bytes(old)

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_CHECKPOINT_ROLLBACK",
    ):
        HistoricalConfigurationRevisionStore(
            store.path,
            expected_checkpoint=confirmed,
        )


@pytest.mark.parametrize("revision", [1, 3])
def test_restored_archive_blocks_existing_handle(
    store, revision,
):

    record(store, 1)

    old = store.path.read_bytes()

    record(store, 2)

    store.path.write_bytes(old)

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_CHECKPOINT_ROLLBACK",
    ):
        record(store, revision)


@pytest.mark.parametrize("field,value", [
    ("revision", 2),
    ("configuration_sha256", "f" * 64),
    ("authorization_sha256", "f" * 64),
    ("previous_sha256", "f" * 64),
    ("event_sha256", "f" * 64),
])
def test_tampered_history_rejected(store, field, value):

    record(store, 1)

    checkpoint = store.checkpoint()

    with sqlite3.connect(store.path) as connection:

        connection.execute(
            f"UPDATE configuration_revision_events "
            f"SET {field} = ?",
            (value,),
        )

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_CHAIN_INVALID",
    ):
        HistoricalConfigurationRevisionStore(
            store.path,
            expected_checkpoint=checkpoint,
        )


def test_unexpected_schema_rejected(store):

    checkpoint = store.checkpoint()

    with sqlite3.connect(store.path) as connection:

        connection.execute(
            "CREATE TABLE unexpected_table (value TEXT)"
        )

    with pytest.raises(
        HistoricalConfigurationRevisionStoreError,
        match="CONFIGURATION_REVISION_SCHEMA_INVALID",
    ):
        HistoricalConfigurationRevisionStore(
            store.path,
            expected_checkpoint=checkpoint,
        )


def test_concurrent_identical_replay(store):

    checkpoint = store.checkpoint()

    second = HistoricalConfigurationRevisionStore(
        store.path,
        expected_checkpoint=checkpoint,
    )

    def attempt(handle):

        return record(
            handle, 1
        )["idempotent_replay"]

    with ThreadPoolExecutor(max_workers=2) as executor:

        results = list(
            executor.map(attempt, [store, second])
        )

    assert sorted(results) == [False, True]

    assert store.checkpoint()["event_count"] == 1


def test_concurrent_conflicting_revision(store):

    checkpoint = store.checkpoint()

    second = HistoricalConfigurationRevisionStore(
        store.path,
        expected_checkpoint=checkpoint,
    )

    def attempt(arguments):

        handle, content = arguments

        try:

            record(
                handle,
                1,
                configuration_sha256=digest(content),
            )

            return "SUCCESS"

        except HistoricalConfigurationRevisionStoreError as error:

            assert "CONFIGURATION_REVISION_CONFLICT" in str(error)

            return "BLOCKED"

    with ThreadPoolExecutor(max_workers=2) as executor:

        results = list(
            executor.map(
                attempt,
                [
                    (store, "CONTENT-A"),
                    (second, "CONTENT-B"),
                ],
            )
        )

    assert sorted(results) == ["BLOCKED", "SUCCESS"]

    assert store.checkpoint()["event_count"] == 1


def test_receipt_never_authorizes_trading(store):

    result = record(store)

    for field in (
        "configuration_rollback_protection_verified",
        "independent_configuration_authenticity_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert result[field] is False


def test_coordinated_restore_not_independent(store):

    record(store, 1)

    old_checkpoint = store.checkpoint()

    old_bytes = store.path.read_bytes()

    record(store, 2)

    store.path.write_bytes(old_bytes)

    reopened = HistoricalConfigurationRevisionStore(
        store.path,
        expected_checkpoint=old_checkpoint,
    )

    result = record(reopened, 1)

    assert result["idempotent_replay"] is True

    assert result[
        "configuration_rollback_protection_verified"
    ] is False

    assert result[
        "independent_configuration_authenticity_verified"
    ] is False
