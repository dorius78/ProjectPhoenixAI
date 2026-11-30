"""Offline tests for atomic and idempotent risk accounting."""

import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.trading_guard_state import TradingGuardState
from Core.trading_guard_accounting import ClosedTradeRiskEvent

from Database.trading_guard_state_store import (
    TradingGuardStateStore,
    TradingGuardStoreError,
)


ARCHIVE_ID = "550e8400-e29b-41d4-a716-446655440001"
ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440003"
OTHER_ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440004"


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
            2026, 11, 25, 10, 0,
            tzinfo=timezone.utc,
        ),
        revision=1,
    )


@pytest.fixture
def event(state):
    return ClosedTradeRiskEvent(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
        account_currency=state.account_currency,
        trade_id="TEST-CLOSE-001",
        net_pnl=Decimal("-50.25"),
        closed_at=state.observed_at + timedelta(minutes=1),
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
        states = db.execute(
            "SELECT COUNT(*) FROM guard_states"
        ).fetchone()[0]

        events = db.execute(
            "SELECT COUNT(*) FROM guard_close_events"
        ).fetchone()[0]

    return states, events


def test_first_registration(store, state, event, path):
    store.append(state)

    result = store.register_closed_trade(event)

    assert result.daily_pnl == Decimal("-175.75")
    assert result.consecutive_losses == 3
    assert result.revision == 2
    assert result.release_authorized is False
    assert latest(store, state) == result
    assert counts(path) == (2, 1)


def test_exact_replay(store, state, event, path):
    store.append(state)

    first = store.register_closed_trade(event)
    second = store.register_closed_trade(event)

    assert first == second
    assert latest(store, state) == first
    assert counts(path) == (2, 1)


def test_replay_after_restart(store, state, event, path):
    store.append(state)

    first = store.register_closed_trade(event)

    reopened = TradingGuardStateStore(
        path,
        archive_id=ARCHIVE_ID,
    )

    assert reopened.register_closed_trade(event) == first
    assert latest(reopened, state) == first
    assert counts(path) == (2, 1)


def test_replay_after_later_trade(store, state, event, path):
    store.append(state)

    first = store.register_closed_trade(event)

    later_event = replace(
        event,
        trade_id="TEST-CLOSE-002",
        closed_at=event.closed_at + timedelta(minutes=1),
        net_pnl=Decimal("-24.25"),
    )

    second = store.register_closed_trade(later_event)

    assert second.daily_pnl == Decimal("-200.00")
    assert second.consecutive_losses == 4
    assert second.revision == 3

    assert store.register_closed_trade(event) == first
    assert latest(store, state) == second
    assert counts(path) == (3, 2)


@pytest.mark.parametrize(
    "field,value",
    [
        ("net_pnl", Decimal("-99.99")),
        ("account_currency", "EUR"),
        (
            "closed_at",
            datetime(
                2026, 11, 25, 10, 5,
                tzinfo=timezone.utc,
            ),
        ),
    ],
)
def test_conflicting_replay(
    store, state, event, path, field, value
):
    store.append(state)

    first = store.register_closed_trade(event)

    conflict = replace(event, **{field: value})

    with pytest.raises(
        TradingGuardStoreError,
        match="TRADE_EVENT_CONFLICT",
    ):
        store.register_closed_trade(conflict)

    assert latest(store, state) == first
    assert counts(path) == (2, 1)


def test_missing_initial_state(store, event, path):
    with pytest.raises(
        TradingGuardStoreError,
        match="RISK_STATE_UNAVAILABLE",
    ):
        store.register_closed_trade(event)

    assert counts(path) == (0, 0)


def test_invalid_event_type(store, path):
    with pytest.raises(
        TradingGuardStoreError,
        match="TRADE_EVENT_INVALID",
    ):
        store.register_closed_trade(None)

    assert counts(path) == (0, 0)


def test_cross_day_no_partial_write(
    store, state, event, path
):
    store.append(state)

    event = replace(
        event,
        closed_at=event.closed_at + timedelta(days=1),
    )

    with pytest.raises(TradingGuardStoreError):
        store.register_closed_trade(event)

    assert latest(store, state) == state
    assert counts(path) == (1, 0)


def test_wrong_currency_no_partial_write(
    store, state, event, path
):
    store.append(state)

    event = replace(
        event,
        account_currency="EUR",
    )

    with pytest.raises(TradingGuardStoreError):
        store.register_closed_trade(event)

    assert latest(store, state) == state
    assert counts(path) == (1, 0)


def test_same_timestamp_different_trade_blocked(
    store, state, event, path
):
    store.append(state)

    first = store.register_closed_trade(event)

    second = replace(
        event,
        trade_id="TEST-CLOSE-002",
    )

    with pytest.raises(TradingGuardStoreError):
        store.register_closed_trade(second)

    assert latest(store, state) == first
    assert counts(path) == (2, 1)


def test_account_isolation(store, state, event, path):
    store.append(state)

    other = replace(
        state,
        account_scope_id=OTHER_ACCOUNT_ID,
    )

    store.append(other)

    first = store.register_closed_trade(event)

    second = store.register_closed_trade(
        replace(
            event,
            account_scope_id=OTHER_ACCOUNT_ID,
        )
    )

    assert first.account_scope_id != second.account_scope_id
    assert latest(store, state) == first
    assert latest(store, other) == second
    assert counts(path) == (4, 2)


def test_server_isolation(store, state, event, path):
    store.append(state)

    other = replace(
        state,
        server_id="OTHER-SERVER",
    )

    store.append(other)

    first = store.register_closed_trade(event)

    second = store.register_closed_trade(
        replace(
            event,
            server_id="OTHER-SERVER",
        )
    )

    assert first.server_id != second.server_id
    assert latest(store, state) == first
    assert latest(store, other) == second
    assert counts(path) == (4, 2)


def test_concurrent_exact_replay(
    store, state, event, path
):
    store.append(state)

    def attempt(_):
        independent = TradingGuardStateStore(
            path,
            archive_id=ARCHIVE_ID,
        )

        return independent.register_closed_trade(event)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))

    assert all(result == results[0] for result in results)
    assert latest(store, state).revision == 2
    assert counts(path) == (2, 1)


def test_concurrent_conflicting_replay(
    store, state, event, path
):
    store.append(state)

    candidates = [
        event,
        replace(event, net_pnl=Decimal("-75.25")),
    ]

    def attempt(candidate):
        independent = TradingGuardStateStore(
            path,
            archive_id=ARCHIVE_ID,
        )

        try:
            independent.register_closed_trade(candidate)
            return True

        except TradingGuardStoreError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, candidates))

    assert results.count(True) == 1
    assert results.count(False) == 1
    assert counts(path) == (2, 1)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE guard_close_events SET payload = 'invalid'",
        "DELETE FROM guard_close_events",
        (
            "INSERT OR REPLACE INTO guard_close_events "
            "SELECT * FROM guard_close_events"
        ),
    ],
)
def test_event_append_only(
    store, state, event, path, statement
):
    store.append(state)

    first = store.register_closed_trade(event)

    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(statement)

        db.rollback()

    assert latest(store, state) == first
    assert counts(path) == (2, 1)


def test_missing_event_trigger_blocks(
    store, state, event, path
):
    store.append(state)

    store.register_closed_trade(event)

    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "DROP TRIGGER guard_close_events_no_update"
        )
        db.commit()

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_SCHEMA_INVALID",
    ):
        latest(store, state)


def test_transaction_rollback_after_state_insert(
    store, state, event, path, monkeypatch
):
    store.append(state)

    original = store._check_transition

    def inject_failure(previous, updated):
        original(previous, updated)

        # The subsequent event INSERT will be interrupted
        # by the SQLite authorizer installed below.

    monkeypatch.setattr(
        store,
        "_check_transition",
        inject_failure,
    )

    original_connect = sqlite3.connect

    def guarded_connect(*args, **kwargs):
        db = original_connect(*args, **kwargs)

        def authorize(action, table, *unused):
            if (
                action == sqlite3.SQLITE_INSERT
                and table == "guard_close_events"
            ):
                return sqlite3.SQLITE_DENY

            return sqlite3.SQLITE_OK

        db.set_authorizer(authorize)

        return db

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", guarded_connect)

        with pytest.raises(TradingGuardStoreError):
            store.register_closed_trade(event)

    assert latest(store, state) == state
    assert counts(path) == (1, 0)

    result = store.register_closed_trade(event)

    assert result.revision == 2
    assert counts(path) == (2, 1)


def test_old_schema_version_rejected(store, state, path):
    store.append(state)

    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 1")
        db.commit()

    with pytest.raises(
        TradingGuardStoreError,
        match="ARCHIVE_FORMAT_INVALID",
    ):
        latest(store, state)


def alter_protected_table(path, trigger, statement, parameters=()):
    """Simulate external tampering on a temporary test archive."""

    with closing(sqlite3.connect(path)) as db:
        original = db.execute(
            "SELECT sql FROM sqlite_master WHERE name = ?",
            (trigger,),
        ).fetchone()

        assert original is not None

        db.execute(f"DROP TRIGGER {trigger}")
        db.execute(statement, parameters)
        db.execute(original[0])
        db.commit()


def test_missing_close_event_detected(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_close_events_no_delete",
        "DELETE FROM guard_close_events",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="STATE_EVENT_MISSING",
    ):
        latest(store, state)


def test_altered_state_pnl_detected(
    store, state, event, path
):
    import json

    store.append(state)
    store.register_closed_trade(event)

    with closing(sqlite3.connect(path)) as db:
        payload = db.execute(
            "SELECT payload FROM guard_states WHERE revision = 2"
        ).fetchone()[0]

    data = json.loads(payload)
    data["daily_pnl"] = "0"

    altered = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )

    alter_protected_table(
        path,
        "guard_states_no_update",
        "UPDATE guard_states SET payload = ? WHERE revision = 2",
        (altered,),
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="CLOSE_EVENT_STATE_CONFLICT",
    ):
        latest(store, state)


def test_altered_loss_counter_detected(
    store, state, event, path
):
    import json

    store.append(state)
    store.register_closed_trade(event)

    with closing(sqlite3.connect(path)) as db:
        payload = db.execute(
            "SELECT payload FROM guard_states WHERE revision = 2"
        ).fetchone()[0]

    data = json.loads(payload)
    data["consecutive_losses"] = 0

    altered = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )

    alter_protected_table(
        path,
        "guard_states_no_update",
        "UPDATE guard_states SET payload = ? WHERE revision = 2",
        (altered,),
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="CLOSE_EVENT_STATE_CONFLICT",
    ):
        latest(store, state)


def test_altered_event_pnl_detected(
    store, state, event, path
):
    import json

    store.append(state)
    store.register_closed_trade(event)

    with closing(sqlite3.connect(path)) as db:
        payload = db.execute(
            "SELECT payload FROM guard_close_events"
        ).fetchone()[0]

    data = json.loads(payload)
    data["net_pnl"] = "100.00"

    altered = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )

    alter_protected_table(
        path,
        "guard_close_events_no_update",
        "UPDATE guard_close_events SET payload = ?",
        (altered,),
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="CLOSE_EVENT_STATE_CONFLICT",
    ):
        latest(store, state)


def test_altered_event_identity_detected(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_close_events_no_update",
        "UPDATE guard_close_events SET trade_id = ?",
        ("ALTERED-TRADE-ID",),
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="CLOSE_EVENT_IDENTITY_CONFLICT",
    ):
        latest(store, state)


def test_noncanonical_event_detected(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_close_events_no_update",
        "UPDATE guard_close_events SET payload = payload || ' '",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="NONCANONICAL_CLOSE_EVENT",
    ):
        latest(store, state)


def test_invalid_event_payload_detected(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_close_events_no_update",
        "UPDATE guard_close_events SET payload = 'invalid'",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="CLOSE_EVENT_HISTORY_INVALID",
    ):
        latest(store, state)


def test_orphan_event_detected(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_states_no_delete",
        "DELETE FROM guard_states WHERE revision = 2",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="ORPHAN_CLOSE_EVENT",
    ):
        latest(store, state)


def test_event_on_initial_revision_detected(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_close_events_no_update",
        "UPDATE guard_close_events SET revision = 1",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="INITIAL_STATE_EVENT_FORBIDDEN",
    ):
        latest(store, state)


def test_corrupted_history_blocks_new_registration(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_close_events_no_delete",
        "DELETE FROM guard_close_events",
    )

    following = replace(
        event,
        trade_id="TEST-CLOSE-002",
        closed_at=event.closed_at + timedelta(minutes=1),
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="STATE_EVENT_MISSING",
    ):
        store.register_closed_trade(following)

    assert counts(path) == (2, 0)


def test_corrupted_history_blocks_exact_replay(
    store, state, event, path
):
    store.append(state)
    store.register_closed_trade(event)

    alter_protected_table(
        path,
        "guard_close_events_no_update",
        "UPDATE guard_close_events SET payload = 'invalid'",
    )

    with pytest.raises(
        TradingGuardStoreError,
        match="CLOSE_EVENT_HISTORY_INVALID",
    ):
        store.register_closed_trade(event)

    assert counts(path) == (2, 1)
