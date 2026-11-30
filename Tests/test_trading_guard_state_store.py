"""Offline persistence tests for Trading Guard State Store."""

import sqlite3

from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor

import pytest

from Core.trading_guard_state import TradingGuardState

from Database.trading_guard_state_store import (
    TradingGuardStateStore,
    TradingGuardStoreError,
)


ARCHIVE_ID = "550e8400-e29b-41d4-a716-446655440001"
OTHER_ARCHIVE_ID = "550e8400-e29b-41d4-a716-446655440002"

ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440003"
OTHER_ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440004"

SERVER = "TEST-SERVER"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "risk.trading-guard.sqlite"


@pytest.fixture
def store(path):
    return TradingGuardStateStore.provision(
        path,
        archive_id=ARCHIVE_ID,
    )


@pytest.fixture
def state():
    return TradingGuardState(
        account_scope_id=ACCOUNT_ID,
        server_id=SERVER,
        account_currency="USD",
        balance_day=date(2026, 11, 25),
        day_start_balance=Decimal("10000.00"),
        daily_pnl=Decimal("-125.50"),
        consecutive_losses=2,
        observed_at=datetime(
            2026, 11, 25, 10, 0,
            tzinfo=timezone.utc,
        ),
        revision=1,
    )


def latest(store, account=ACCOUNT_ID, server=SERVER):
    result = store.load_latest(
        account_scope_id=account,
        server_id=server,
    )

    assert result.release_authorized is False

    return result


def next_state(state, **changes):
    values = {
        "revision": state.revision + 1,
        "observed_at": state.observed_at + timedelta(minutes=1),
    }

    values.update(changes)

    return replace(state, **values)


def test_missing_archive_not_created(path):
    store = TradingGuardStateStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    with pytest.raises(TradingGuardStoreError):
        latest(store)

    assert not path.exists()


def test_missing_archive_write_blocked(path, state):
    store = TradingGuardStateStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    with pytest.raises(TradingGuardStoreError):
        store.append(state)

    assert not path.exists()


def test_empty_archive_blocks(store):
    with pytest.raises(
        TradingGuardStoreError,
        match="RISK_STATE_UNAVAILABLE",
    ):
        latest(store)


def test_initial_state_roundtrip(store, state):
    store.append(state)

    assert latest(store) == state


def test_restart_preserves_state(store, state, path):
    store.append(state)

    reopened = TradingGuardStateStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    assert latest(reopened) == state


def test_direct_revision_update_blocked(store, state):
    store.append(state)

    second = next_state(
        state,
        daily_pnl=Decimal("-200.25"),
        consecutive_losses=3,
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="DIRECT_STATE_UPDATE_FORBIDDEN",
    ):
        store.append(second)

    assert latest(store) == state


def test_decimal_precision(store, state):
    precise = replace(
        state,
        daily_pnl=Decimal("-125.1234567890123456789"),
    )

    store.append(precise)

    assert latest(store).daily_pnl == precise.daily_pnl


def test_account_isolation(store, state):
    store.append(state)

    other = replace(
        state,
        account_scope_id=OTHER_ACCOUNT_ID,
        consecutive_losses=4,
    )

    store.append(other)

    assert latest(store) == state
    assert latest(store, account=OTHER_ACCOUNT_ID) == other


def test_server_isolation(store, state):
    store.append(state)

    other = replace(
        state,
        server_id="OTHER-SERVER",
        consecutive_losses=4,
    )

    store.append(other)

    assert latest(store) == state
    assert latest(store, server="OTHER-SERVER") == other


def test_unknown_account_blocked(store, state):
    store.append(state)

    with pytest.raises(TradingGuardStoreError):
        latest(store, account=OTHER_ACCOUNT_ID)


def test_initial_revision_must_be_one(store, state):
    with pytest.raises(
        TradingGuardStoreError,
        match="INITIAL_REVISION_INVALID",
    ):
        store.append(replace(state, revision=2))


def test_duplicate_revision_blocked(store, state):
    store.append(state)

    with pytest.raises(TradingGuardStoreError):
        store.append(state)

    assert latest(store) == state


def test_revision_gap_blocked(store, state):
    store.append(state)

    with pytest.raises(
        TradingGuardStoreError,
        match="STATE_REVISION_INVALID",
    ):
        store.append(next_state(state, revision=3))

    assert latest(store) == state


def test_currency_change_blocked(store, state):
    store.append(state)

    with pytest.raises(
        TradingGuardStoreError,
        match="ACCOUNT_CURRENCY_MISMATCH",
    ):
        store.append(
            next_state(state, account_currency="EUR")
        )

    assert latest(store) == state


@pytest.mark.parametrize("minutes", [0, -1, -60])
def test_nonincreasing_time_blocked(store, state, minutes):
    store.append(state)

    with pytest.raises(
        TradingGuardStoreError,
        match="STATE_TIME_NOT_INCREASING",
    ):
        store.append(
            next_state(
                state,
                observed_at=state.observed_at
                + timedelta(minutes=minutes),
            )
        )

    assert latest(store) == state


def test_same_day_balance_change_blocked(store, state):
    store.append(state)

    with pytest.raises(
        TradingGuardStoreError,
        match="DAY_START_BALANCE_CHANGED",
    ):
        store.append(
            next_state(
                state,
                day_start_balance=Decimal("9000"),
            )
        )

    assert latest(store) == state


def test_unreconciled_new_day_blocked(store, state):
    store.append(state)

    following = next_state(
        state,
        balance_day=date(2026, 11, 26),
        observed_at=state.observed_at + timedelta(days=1),
        day_start_balance=Decimal("9874.50"),
        daily_pnl=Decimal("0"),
        consecutive_losses=2,
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="DIRECT_STATE_UPDATE_FORBIDDEN",
    ):
        store.append(following)

    assert latest(store) == state
    assert latest(store).consecutive_losses == 2


def test_wrong_archive_identity_blocked(store, state, path):
    store.append(state)

    wrong = TradingGuardStateStore(
        path,
        archive_id=OTHER_ARCHIVE_ID,
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_ID_MISMATCH",
    ):
        latest(wrong)


def test_reprovision_blocked(store, state, path):
    store.append(state)

    with pytest.raises(TradingGuardStoreError):
        TradingGuardStateStore.provision(
            path,
            archive_id=ARCHIVE_ID,
        )

    assert latest(store) == state


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE guard_states SET payload = 'invalid'",
        "DELETE FROM guard_states",
        "UPDATE guard_archive SET archive_id = 'invalid'",
        "DELETE FROM guard_archive",
        (
            "INSERT OR REPLACE INTO guard_states "
            "SELECT * FROM guard_states"
        ),
        (
            "INSERT OR REPLACE INTO guard_archive "
            "SELECT * FROM guard_archive"
        ),
    ],
)
def test_append_only_protection(
    store, state, path, statement
):
    store.append(state)

    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(statement)

        db.rollback()

    assert latest(store) == state


def test_missing_trigger_detected(store, state, path):
    store.append(state)

    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "DROP TRIGGER guard_states_no_update"
        )
        db.commit()

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_SCHEMA_INVALID",
    ):
        latest(store)


def test_wrong_schema_version_blocked(store, path):
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 99")
        db.commit()

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_FORMAT_INVALID",
    ):
        latest(store)


def test_wrong_application_id_blocked(store, path):
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA application_id = 0")
        db.commit()

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_FORMAT_INVALID",
    ):
        latest(store)


def test_corrupted_archive_blocked(path):
    path.write_bytes(b"not a sqlite database")

    store = TradingGuardStateStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    with pytest.raises(TradingGuardStoreError):
        latest(store)


def test_concurrent_direct_updates_all_blocked(
    store, state, path
):
    store.append(state)

    second = next_state(
        state,
        consecutive_losses=3,
    )

    def attempt(_):
        independent = TradingGuardStateStore(
            path,
            archive_id=ARCHIVE_ID,
        )

        try:
            independent.append(second)
            return True

        except TradingGuardStoreError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))

    assert results.count(True) == 0
    assert results.count(False) == 4
    assert latest(store) == state


@pytest.mark.parametrize(
    "archive_id",
    [
        None,
        "",
        "invalid",
        "00000000-0000-0000-0000-000000000000",
    ],
)
def test_invalid_archive_id(path, archive_id):
    with pytest.raises(TradingGuardStoreError):
        TradingGuardStateStore(
            path,
            archive_id=archive_id,
        )


def test_invalid_archive_path(tmp_path):
    with pytest.raises(TradingGuardStoreError):
        TradingGuardStateStore(
            tmp_path / "ordinary.sqlite",
            archive_id=ARCHIVE_ID,
        )
