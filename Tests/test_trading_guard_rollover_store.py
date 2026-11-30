"""PROJECT PHOENIX AI - Persistent daily rollover tests."""

import json
import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.trading_guard_state import TradingGuardState
from Core.trading_guard_accounting import ClosedTradeRiskEvent
from Core.trading_guard_rollover import DailyRolloverEvent

from Database.trading_guard_state_store import (
    TradingGuardStateStore,
    TradingGuardStoreError,
)


ARCHIVE_ID = "550e8400-e29b-41d4-a716-446655440001"
ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440003"
OTHER_ACCOUNT = "550e8400-e29b-41d4-a716-446655440004"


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
        server_id="TEST-SERVER",
        account_currency="USD",
        balance_day=date(2026, 11, 25),
        day_start_balance=Decimal("10000.00"),
        daily_pnl=Decimal("-125.50"),
        consecutive_losses=2,
        observed_at=datetime(
            2026, 11, 25, 10,
            tzinfo=timezone.utc,
        ),
        revision=1,
    )


@pytest.fixture
def event(state):
    return DailyRolloverEvent(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
        account_currency=state.account_currency,
        previous_revision=state.revision,
        balance_day=date(2026, 11, 26),
        midnight_balance=Decimal("9874.50"),
        boundary_at=datetime(
            2026, 11, 25, 23,
            tzinfo=timezone.utc,
        ),
    )


def latest(store, state):
    result = store.load_latest(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
    )

    assert result.release_authorized is False

    return result


def counts(path):
    with closing(sqlite3.connect(path)) as db:
        return tuple(
            db.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in (
                "guard_states",
                "guard_close_events",
                "guard_rollover_events",
            )
        )


def close_event(state, *, trade_id="TEST-CLOSE-001"):
    return ClosedTradeRiskEvent(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
        account_currency=state.account_currency,
        trade_id=trade_id,
        net_pnl=Decimal("-50.25"),
        closed_at=state.observed_at + timedelta(minutes=1),
    )


def alter_protected_table(
    path,
    trigger,
    statement,
    parameters=(),
):
    with closing(sqlite3.connect(path)) as db:
        original = db.execute(
            """SELECT sql FROM sqlite_master
               WHERE type = 'trigger' AND name = ?""",
            (trigger,),
        ).fetchone()[0]

        db.execute(f"DROP TRIGGER {trigger}")
        db.execute(statement, parameters)
        db.execute(original)
        db.commit()


def test_first_rollover(store, state, event, path):
    store.append(state)

    updated = store.register_daily_rollover(event)

    assert updated.revision == 2
    assert updated.balance_day == event.balance_day
    assert updated.day_start_balance == Decimal("9874.50")
    assert updated.daily_pnl == Decimal("0")
    assert updated.consecutive_losses == 2
    assert updated.release_authorized is False
    assert latest(store, state) == updated
    assert counts(path) == (2, 0, 1)


def test_exact_replay(store, state, event, path):
    store.append(state)

    first = store.register_daily_rollover(event)
    second = store.register_daily_rollover(event)

    assert first == second
    assert counts(path) == (2, 0, 1)


def test_restart_preserves_rollover(
    store, state, event, path
):
    store.append(state)

    first = store.register_daily_rollover(event)

    reopened = TradingGuardStateStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    assert latest(reopened, state) == first
    assert reopened.register_daily_rollover(event) == first
    assert counts(path) == (2, 0, 1)


def test_replay_after_later_close(
    store, state, event, path
):
    store.append(state)

    rolled = store.register_daily_rollover(event)

    closed = store.register_closed_trade(
        close_event(rolled)
    )

    assert store.register_daily_rollover(event) == rolled
    assert latest(store, state) == closed
    assert closed.revision == 3
    assert closed.daily_pnl == Decimal("-50.25")
    assert closed.consecutive_losses == 3
    assert counts(path) == (3, 1, 1)


@pytest.mark.parametrize(
    "field,value",
    [
        ("midnight_balance", Decimal("9874.51")),
        ("account_currency", "EUR"),
        ("previous_revision", 2),
    ],
)
def test_conflicting_replay(
    store, state, event, path, field, value
):
    store.append(state)

    first = store.register_daily_rollover(event)

    with pytest.raises(
        TradingGuardStoreError,
        match="ROLLOVER_EVENT_CONFLICT",
    ):
        store.register_daily_rollover(
            replace(event, **{field: value})
        )

    assert latest(store, state) == first
    assert counts(path) == (2, 0, 1)


def test_missing_initial_state(store, event, path):
    with pytest.raises(
        TradingGuardStoreError,
        match="RISK_STATE_UNAVAILABLE",
    ):
        store.register_daily_rollover(event)

    assert counts(path) == (0, 0, 0)


def test_invalid_event_type(store, path):
    with pytest.raises(
        TradingGuardStoreError,
        match="ROLLOVER_EVENT_INVALID",
    ):
        store.register_daily_rollover(None)

    assert counts(path) == (0, 0, 0)


@pytest.mark.parametrize(
    "field,value",
    [
        ("midnight_balance", Decimal("10000")),
        ("previous_revision", 2),
        ("account_currency", "EUR"),
    ],
)
def test_invalid_rollover_no_partial_write(
    store, state, event, path, field, value
):
    store.append(state)

    with pytest.raises(TradingGuardStoreError):
        store.register_daily_rollover(
            replace(event, **{field: value})
        )

    assert latest(store, state) == state
    assert counts(path) == (1, 0, 0)


def test_skipped_day_blocked(
    store, state, event, path
):
    store.append(state)

    skipped = replace(
        event,
        balance_day=date(2026, 11, 27),
        boundary_at=event.boundary_at + timedelta(days=1),
    )

    with pytest.raises(TradingGuardStoreError):
        store.register_daily_rollover(skipped)

    assert latest(store, state) == state
    assert counts(path) == (1, 0, 0)


def test_mixed_accounting_history(
    store, state, event, path
):
    store.append(state)

    first_event = close_event(state)

    first = store.register_closed_trade(first_event)

    assert first.daily_pnl == Decimal("-175.75")

    rollover = replace(
        event,
        previous_revision=first.revision,
        midnight_balance=Decimal("9824.25"),
    )

    second = store.register_daily_rollover(rollover)

    third = store.register_closed_trade(
        close_event(
            second,
            trade_id="TEST-CLOSE-002",
        )
    )

    following = replace(
        rollover,
        previous_revision=third.revision,
        balance_day=date(2026, 11, 27),
        midnight_balance=Decimal("9774.00"),
        boundary_at=rollover.boundary_at + timedelta(days=1),
    )

    fourth = store.register_daily_rollover(following)

    assert fourth.revision == 5
    assert fourth.daily_pnl == Decimal("0")
    assert fourth.consecutive_losses == 4
    assert fourth.day_start_balance == Decimal("9774.00")

    assert store.register_closed_trade(first_event) == first
    assert store.register_daily_rollover(rollover) == second
    assert latest(store, state) == fourth
    assert counts(path) == (5, 2, 2)


def test_account_isolation(store, state, event, path):
    other = replace(
        state,
        account_scope_id=OTHER_ACCOUNT,
    )

    store.append(state)
    store.append(other)

    store.register_daily_rollover(event)

    assert latest(store, other) == other
    assert counts(path) == (3, 0, 1)


def test_server_isolation(store, state, event, path):
    other = replace(
        state,
        server_id="OTHER-SERVER",
    )

    store.append(state)
    store.append(other)

    store.register_daily_rollover(event)

    assert latest(store, other) == other
    assert counts(path) == (3, 0, 1)


def test_concurrent_exact_replay(
    store, state, event, path
):
    store.append(state)

    def register(_):
        instance = TradingGuardStateStore(
            path,
            archive_id=ARCHIVE_ID,
        )

        return instance.register_daily_rollover(event)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(register, range(4)))

    assert all(result == results[0] for result in results)
    assert counts(path) == (2, 0, 1)


def test_concurrent_conflicting_replay(
    store, state, event, path
):
    store.append(state)

    conflict = replace(
        event,
        midnight_balance=Decimal("9874.51"),
    )

    def register(candidate):
        instance = TradingGuardStateStore(
            path,
            archive_id=ARCHIVE_ID,
        )

        try:
            instance.register_daily_rollover(candidate)
            return True
        except TradingGuardStoreError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(register, (event, conflict))
        )

    assert results.count(True) == 1
    assert results.count(False) == 1
    assert counts(path) == (2, 0, 1)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE guard_rollover_events SET payload = 'invalid'",
        "DELETE FROM guard_rollover_events",
        "INSERT OR REPLACE INTO guard_rollover_events "
        "SELECT * FROM guard_rollover_events",
    ],
)
def test_rollover_append_only(
    store, state, event, path, statement
):
    store.append(state)
    updated = store.register_daily_rollover(event)

    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(statement)

        db.rollback()

    assert latest(store, state) == updated
    assert counts(path) == (2, 0, 1)


def test_missing_rollover_trigger(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "DROP TRIGGER guard_rollover_events_no_update"
        )
        db.commit()

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_SCHEMA_INVALID",
    ):
        latest(store, state)


def test_missing_rollover_event(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    alter_protected_table(
        path,
        "guard_rollover_events_no_delete",
        "DELETE FROM guard_rollover_events",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="STATE_EVENT_MISSING",
    ):
        latest(store, state)


def test_noncanonical_rollover_event(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    alter_protected_table(
        path,
        "guard_rollover_events_no_update",
        "UPDATE guard_rollover_events "
        "SET payload = payload || ' '",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="NONCANONICAL_ROLLOVER_EVENT",
    ):
        latest(store, state)


def test_invalid_rollover_payload(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    alter_protected_table(
        path,
        "guard_rollover_events_no_update",
        "UPDATE guard_rollover_events "
        "SET payload = 'invalid'",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="ROLLOVER_EVENT_HISTORY_INVALID",
    ):
        latest(store, state)


def test_altered_rollover_identity(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    alter_protected_table(
        path,
        "guard_rollover_events_no_update",
        "UPDATE guard_rollover_events "
        "SET balance_day = '2026-11-27'",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="ROLLOVER_EVENT_IDENTITY_CONFLICT",
    ):
        latest(store, state)


def test_altered_rollover_state(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    with closing(sqlite3.connect(path)) as db:
        payload = db.execute(
            "SELECT payload FROM guard_states "
            "WHERE revision = 2"
        ).fetchone()[0]

    data = json.loads(payload)
    data["consecutive_losses"] = 0

    changed = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )

    alter_protected_table(
        path,
        "guard_states_no_update",
        "UPDATE guard_states SET payload = ? "
        "WHERE revision = 2",
        (changed,),
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="ROLLOVER_EVENT_STATE_CONFLICT",
    ):
        latest(store, state)


def test_orphan_rollover_event(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    alter_protected_table(
        path,
        "guard_states_no_delete",
        "DELETE FROM guard_states WHERE revision = 2",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="ORPHAN_ROLLOVER_EVENT",
    ):
        latest(store, state)


def test_close_overlap_blocked(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(
            sqlite3.IntegrityError,
            match="revision already has rollover event",
        ):
            db.execute(
                "INSERT INTO guard_close_events "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    state.account_scope_id,
                    state.server_id,
                    "INVALID-CLOSE",
                    2,
                    "{}",
                ),
            )

        db.rollback()

    assert counts(path) == (2, 0, 1)


def test_rollover_overlap_blocked(
    store, state, event, path
):
    store.append(state)

    store.register_closed_trade(
        close_event(state)
    )

    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(
            sqlite3.IntegrityError,
            match="revision already has close event",
        ):
            db.execute(
                "INSERT INTO guard_rollover_events "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    state.account_scope_id,
                    state.server_id,
                    event.balance_day.isoformat(),
                    2,
                    "{}",
                ),
            )

        db.rollback()

    assert counts(path) == (2, 1, 0)


def test_transaction_rollback(
    store, state, event, path, monkeypatch
):
    store.append(state)

    original_connect = sqlite3.connect

    def authorizer(action, arg1, arg2, dbname, source):
        if (
            action == sqlite3.SQLITE_INSERT
            and arg1 == "guard_rollover_events"
        ):
            return sqlite3.SQLITE_DENY

        return sqlite3.SQLITE_OK

    def connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        connection.set_authorizer(authorizer)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", connect)

        with pytest.raises(TradingGuardStoreError):
            store.register_daily_rollover(event)

    assert latest(store, state) == state
    assert counts(path) == (1, 0, 0)

    updated = store.register_daily_rollover(event)

    assert updated.revision == 2
    assert counts(path) == (2, 0, 1)


def test_corrupted_history_blocks_replay(
    store, state, event, path
):
    store.append(state)
    store.register_daily_rollover(event)

    alter_protected_table(
        path,
        "guard_rollover_events_no_delete",
        "DELETE FROM guard_rollover_events",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="STATE_EVENT_MISSING",
    ):
        store.register_daily_rollover(event)

    assert counts(path) == (2, 0, 0)


def test_previous_schema_rejected(
    store, state, path
):
    store.append(state)

    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 2")
        db.commit()

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_FORMAT_INVALID",
    ):
        latest(store, state)
