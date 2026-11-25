"""Offline persistent challenge store safety tests."""

import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest

from Core.mt5_broker_challenge_binding import (
    issue_broker_challenge,
)

from Database.mt5_broker_challenge_store import (
    ChallengeStoreError,
    MT5BrokerChallengeStore,
)


NOW = datetime(
    2026, 11, 24,
    tzinfo=timezone.utc,
)

ARCHIVE_ID = "synthetic-archive"
DIGEST = "a" * 64
REFERENCE = "synthetic-reference"


def issue(**overrides):
    arguments = {
        "source_id": "synthetic-source",
        "account_scope_id": "synthetic-account",
        "server_id": "synthetic-server",
        "session_id": "synthetic-session",
        "now": NOW,
    }

    arguments.update(overrides)

    return issue_broker_challenge(**arguments)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "test.mt5-challenges.sqlite"


@pytest.fixture
def store(path):
    return MT5BrokerChallengeStore.provision(
        path,
        archive_id=ARCHIVE_ID,
    )


def consume(store, challenge, **overrides):
    arguments = {
        "unique_reference": REFERENCE,
        "payload_digest": DIGEST,
        "now": NOW,
    }

    arguments.update(overrides)

    return store.consume(
        challenge,
        **arguments,
    )


def test_archive_integrity(store):
    store.verify()


def test_register_and_recover(store):
    challenge = issue()

    store.register(challenge, now=NOW)

    assert store.get_pending(
        challenge.nonce,
        now=NOW,
    ) == challenge


def test_pending_survives_reopen(store, path):
    challenge = issue()

    store.register(challenge, now=NOW)

    reopened = MT5BrokerChallengeStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    assert reopened.get_pending(
        challenge.nonce,
        now=NOW,
    ) == challenge


def test_duplicate_registration_blocks(store):
    challenge = issue()

    store.register(challenge, now=NOW)

    with pytest.raises(ChallengeStoreError):
        store.register(challenge, now=NOW)


def test_unregistered_challenge_blocks(store):
    with pytest.raises(ChallengeStoreError):
        consume(store, issue())


def test_unknown_nonce_blocks(store):
    with pytest.raises(ChallengeStoreError):
        store.get_pending(
            "b" * 64,
            now=NOW,
        )


def test_consume_once(store):
    challenge = issue()

    store.register(challenge, now=NOW)

    assert consume(store, challenge) is None

    with pytest.raises(
        ChallengeStoreError,
        match="NONCE_ALREADY_CONSUMED",
    ):
        consume(store, challenge)


def test_consumed_challenge_not_pending(store):
    challenge = issue()

    store.register(challenge, now=NOW)
    consume(store, challenge)

    with pytest.raises(ChallengeStoreError):
        store.get_pending(
            challenge.nonce,
            now=NOW,
        )


def test_replay_blocked_after_reopen(store, path):
    challenge = issue()

    store.register(challenge, now=NOW)
    consume(store, challenge)

    reopened = MT5BrokerChallengeStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    with pytest.raises(
        ChallengeStoreError,
        match="NONCE_ALREADY_CONSUMED",
    ):
        consume(reopened, challenge)


def test_same_reference_new_nonce_blocks(store):
    first = issue()
    second = issue()

    store.register(first, now=NOW)
    store.register(second, now=NOW)

    consume(store, first)

    with pytest.raises(
        ChallengeStoreError,
        match="REFERENCE_ALREADY_CONSUMED",
    ):
        consume(store, second)

    assert store.get_pending(
        second.nonce,
        now=NOW,
    ) == second


def test_distinct_references_allowed(store):
    first = issue()
    second = issue()

    store.register(first, now=NOW)
    store.register(second, now=NOW)

    consume(store, first)

    consume(
        store,
        second,
        unique_reference="another-reference",
    )


@pytest.mark.parametrize("field", (
    "source_id",
    "account_scope_id",
    "server_id",
    "session_id",
))
def test_changed_challenge_identity_blocks(store, field):
    challenge = issue()

    store.register(challenge, now=NOW)

    changed = replace(
        challenge,
        **{field: "changed-identity"},
    )

    with pytest.raises(ChallengeStoreError):
        consume(store, changed)


def test_expired_registration_blocks(store):
    challenge = issue()

    with pytest.raises(ChallengeStoreError):
        store.register(
            challenge,
            now=challenge.expires_at,
        )


def test_expired_lookup_blocks(store):
    challenge = issue()

    store.register(challenge, now=NOW)

    with pytest.raises(ChallengeStoreError):
        store.get_pending(
            challenge.nonce,
            now=challenge.expires_at,
        )


def test_expired_consumption_blocks(store):
    challenge = issue()

    store.register(challenge, now=NOW)

    with pytest.raises(ChallengeStoreError):
        consume(
            store,
            challenge,
            now=challenge.expires_at,
        )


def test_future_challenge_blocks(store):
    challenge = issue(
        now=NOW + timedelta(seconds=1)
    )

    with pytest.raises(ChallengeStoreError):
        store.register(challenge, now=NOW)


@pytest.mark.parametrize("invalid", (
    None,
    "",
    "invalid",
    "z" * 64,
))
def test_invalid_digest_blocks(store, invalid):
    challenge = issue()

    store.register(challenge, now=NOW)

    with pytest.raises(ChallengeStoreError):
        consume(
            store,
            challenge,
            payload_digest=invalid,
        )


def test_invalid_reference_blocks(store):
    challenge = issue()

    store.register(challenge, now=NOW)

    with pytest.raises(ChallengeStoreError):
        consume(
            store,
            challenge,
            unique_reference="",
        )


def test_invalid_time_blocks(store):
    challenge = issue()

    store.register(challenge, now=NOW)

    with pytest.raises(ChallengeStoreError):
        consume(
            store,
            challenge,
            now=NOW.replace(tzinfo=None),
        )


def test_missing_archive_not_recreated(path):
    missing = MT5BrokerChallengeStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    with pytest.raises(ChallengeStoreError):
        missing.verify()

    assert not path.exists()


def test_existing_archive_not_overwritten(store, path):
    before = path.read_bytes()

    with pytest.raises(ChallengeStoreError):
        MT5BrokerChallengeStore.provision(
            path,
            archive_id=ARCHIVE_ID,
        )

    assert path.read_bytes() == before


def test_wrong_archive_identity_blocks(store, path):
    wrong = MT5BrokerChallengeStore(
        path,
        archive_id="wrong-archive",
    )

    with pytest.raises(ChallengeStoreError):
        wrong.verify()


def test_corrupt_archive_blocks(path):
    path.write_bytes(b"not a sqlite archive")

    corrupt = MT5BrokerChallengeStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    with pytest.raises(ChallengeStoreError):
        corrupt.verify()


def test_schema_tampering_blocks(store, path):
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute(
                "DROP TRIGGER issued_challenges_no_delete"
            )

    with pytest.raises(ChallengeStoreError):
        store.verify()


@pytest.mark.parametrize("operation", (
    "DELETE FROM issued_challenges",
    "UPDATE issued_challenges SET payload = 'changed'",
    "DELETE FROM consumed_challenges",
    "UPDATE consumed_challenges SET payload_digest = 'changed'",
))
def test_append_only_triggers(store, path, operation):
    challenge = issue()

    store.register(challenge, now=NOW)
    consume(store, challenge)

    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(operation)

    store.verify()


def test_concurrent_consumption_only_one_wins(store, path):
    challenge = issue()

    store.register(challenge, now=NOW)

    barrier = Barrier(2)

    def attempt():
        reopened = MT5BrokerChallengeStore(
            path,
            archive_id=ARCHIVE_ID,
        )

        barrier.wait(timeout=5)

        try:
            consume(reopened, challenge)
            return "CONSUMED"
        except ChallengeStoreError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(attempt)
            for _ in range(2)
        ]

        results = [
            future.result(timeout=15)
            for future in futures
        ]

    assert sorted(results) == [
        "CONSUMED",
        "NONCE_ALREADY_CONSUMED",
    ]


def test_concurrent_reference_only_one_wins(store, path):
    first = issue()
    second = issue()

    store.register(first, now=NOW)
    store.register(second, now=NOW)

    barrier = Barrier(2)

    def attempt(challenge):
        reopened = MT5BrokerChallengeStore(
            path,
            archive_id=ARCHIVE_ID,
        )

        barrier.wait(timeout=5)

        try:
            consume(reopened, challenge)
            return "CONSUMED"
        except ChallengeStoreError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(attempt, challenge)
            for challenge in (first, second)
        ]

        results = [
            future.result(timeout=15)
            for future in futures
        ]

    assert sorted(results) == [
        "CONSUMED",
        "REFERENCE_ALREADY_CONSUMED",
    ]

@pytest.mark.parametrize("target", (
    "archive",
    "issued",
    "consumed_nonce",
    "consumed_reference",
))
def test_replace_blocked_without_recursive_triggers(
    store, path, target
):
    first = issue()
    second = issue()

    store.register(first, now=NOW)
    store.register(second, now=NOW)
    consume(store, first)

    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA recursive_triggers = OFF")

        assert db.execute(
            "PRAGMA recursive_triggers"
        ).fetchone() == (0,)

        tables = (
            "challenge_archive",
            "issued_challenges",
            "consumed_challenges",
        )

        before = {
            table: db.execute(
                f"SELECT * FROM {table} ORDER BY 1"
            ).fetchall()
            for table in tables
        }

        if target == "archive":
            sql = (
                "INSERT OR REPLACE INTO challenge_archive "
                "VALUES (1, ?)"
            )
            args = ("changed-archive",)

        elif target == "issued":
            sql = (
                "INSERT OR REPLACE INTO issued_challenges "
                "VALUES (?, ?)"
            )
            args = (first.nonce, "changed-payload")

        elif target == "consumed_nonce":
            sql = (
                "INSERT OR REPLACE INTO consumed_challenges "
                "VALUES (?, ?, ?, ?, ?)"
            )
            args = (
                first.nonce,
                first.source_id,
                "changed-reference",
                "b" * 64,
                NOW.isoformat(),
            )

        else:
            sql = (
                "INSERT OR REPLACE INTO consumed_challenges "
                "VALUES (?, ?, ?, ?, ?)"
            )
            args = (
                second.nonce,
                first.source_id,
                REFERENCE,
                DIGEST,
                NOW.isoformat(),
            )

        with pytest.raises(
            sqlite3.IntegrityError,
            match="append-only replacement forbidden",
        ):
            db.execute(sql, args)

        db.rollback()

        after = {
            table: db.execute(
                f"SELECT * FROM {table} ORDER BY 1"
            ).fetchall()
            for table in tables
        }

        assert after == before

    store.verify()

    assert store.get_pending(
        second.nonce, now=NOW
    ) == second

    with pytest.raises(
        ChallengeStoreError,
        match="NONCE_ALREADY_CONSUMED",
    ):
        consume(store, first)
