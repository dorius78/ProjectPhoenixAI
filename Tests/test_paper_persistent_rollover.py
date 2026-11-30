from dataclasses import replace
from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from Core.trading_guard_rollover import DailyRolloverEvent
from Database.trading_guard_state_store import TradingGuardStateStore
from test_paper_persistent_ftmo import proposal, record_loss, engine, context

D = Decimal


@pytest.fixture
def rollover(proposal, monkeypatch):
    engine, args, state, path, archive_id = proposal

    for index in range(1, 4):
        record_loss(args, state, index, "-20")

    latest = args["store"].load_latest(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
    )

    monkeypatch.setattr(engine, "get_balance", lambda: 9940)
    monkeypatch.setattr(engine, "get_equity", lambda: 9940)

    next_day = latest.balance_day + timedelta(days=1)

    event = DailyRolloverEvent(
        account_scope_id=latest.account_scope_id,
        server_id=latest.server_id,
        account_currency=latest.account_currency,
        previous_revision=latest.revision,
        balance_day=next_day,
        midnight_balance=D("9940"),
        boundary_at=datetime.combine(
            next_day, time.min,
            tzinfo=ZoneInfo("Europe/Prague"),
        ),
    )

    call = dict(
        store=args["store"],
        account_scope_id=latest.account_scope_id,
        server_id=latest.server_id,
        account_currency=latest.account_currency,
        event=event,
    )

    return engine, call, latest, path, archive_id


def reconcile(rollover):
    engine, call, _, _, _ = rollover
    return engine.reconcile_persistent_rollover(**call)


def load(rollover):
    _, call, _, _, _ = rollover
    return call["store"].load_latest(
        account_scope_id=call["account_scope_id"],
        server_id=call["server_id"],
    )

def test_valid_rollover(rollover):
    _, call, previous, _, _ = rollover
    result = reconcile(rollover)

    assert result is not None
    assert result.balance_day == call["event"].balance_day
    assert result.day_start_balance == D("9940")
    assert result.daily_pnl == D("0")
    assert result.consecutive_losses == 3
    assert result.revision == previous.revision + 1
    assert result.release_authorized is False
    assert load(rollover) == result


def test_exact_replay(rollover):
    first = reconcile(rollover)
    second = reconcile(rollover)

    assert first is not None
    assert second == first
    assert load(rollover) == first


def test_restart_recovery(rollover):
    _, call, _, path, archive_id = rollover

    first = reconcile(rollover)
    assert first is not None

    call["store"] = TradingGuardStateStore(
        path, archive_id=archive_id
    )

    assert load(rollover) == first
    assert reconcile(rollover) == first


@pytest.mark.parametrize(
    "field,value",
    [
        ("account_currency", "EUR"),
        ("account_scope_id", str(uuid4())),
        ("server_id", "WRONG-SERVER"),
        ("store", None),
        ("event", None),
    ],
)
def test_invalid_context(rollover, field, value):
    _, call, previous, _, _ = rollover
    store = call["store"]
    call[field] = value

    assert reconcile(rollover) is None

    current = store.load_latest(
        account_scope_id=previous.account_scope_id,
        server_id=previous.server_id,
    )

    assert current == previous

@pytest.mark.parametrize("balance", [9939, 9941, float("nan")])
def test_balance_mismatch(rollover, monkeypatch, balance):
    engine, _, previous, _, _ = rollover
    monkeypatch.setattr(engine, "get_balance", lambda: balance)

    assert reconcile(rollover) is None
    assert load(rollover) == previous


def test_midnight_balance_mismatch(rollover):
    _, call, previous, _, _ = rollover

    call["event"] = replace(
        call["event"],
        midnight_balance=D("9939"),
    )

    assert reconcile(rollover) is None
    assert load(rollover) == previous


def test_revision_mismatch(rollover):
    _, call, previous, _, _ = rollover

    call["event"] = replace(
        call["event"],
        previous_revision=previous.revision + 1,
    )

    assert reconcile(rollover) is None
    assert load(rollover) == previous


def test_skipped_day(rollover):
    _, call, previous, _, _ = rollover
    event = call["event"]

    call["event"] = replace(
        event,
        balance_day=event.balance_day + timedelta(days=1),
        boundary_at=event.boundary_at + timedelta(days=1),
    )

    assert reconcile(rollover) is None
    assert load(rollover) == previous


def test_open_position_blocks_rollover(rollover, monkeypatch):
    engine, _, previous, _, _ = rollover
    monkeypatch.setattr(engine, "has_position", lambda: True)

    assert reconcile(rollover) is None
    assert load(rollover) == previous

def test_nonpaper_mode(rollover):
    engine, _, previous, _, _ = rollover
    engine.mode = "LIVE"

    assert reconcile(rollover) is None
    assert load(rollover) == previous


def test_missing_archive(rollover):
    _, _, _, path, _ = rollover
    path.unlink()

    assert reconcile(rollover) is None
    assert not path.exists()


def test_wrong_archive_identity(rollover):
    _, call, _, path, _ = rollover

    call["store"] = TradingGuardStateStore(
        path, archive_id=str(uuid4())
    )

    assert reconcile(rollover) is None


def test_conflicting_replay(rollover):
    _, call, _, _, _ = rollover

    first = reconcile(rollover)
    assert first is not None

    call["event"] = replace(
        call["event"],
        previous_revision=first.revision,
    )

    assert reconcile(rollover) is None
    assert load(rollover) == first


def test_interruption_after_commit(rollover, monkeypatch):
    _, call, previous, path, archive_id = rollover

    original = TradingGuardStateStore.register_daily_rollover

    def interrupted(self, event):
        original(self, event)
        raise RuntimeError("Simulated interruption after commit")

    with monkeypatch.context() as patch:
        patch.setattr(
            TradingGuardStateStore,
            "register_daily_rollover",
            interrupted,
        )

        assert reconcile(rollover) is None

    call["store"] = TradingGuardStateStore(
        path, archive_id=archive_id
    )

    recovered = load(rollover)

    assert recovered.revision == previous.revision + 1
    assert recovered.daily_pnl == D("0")
    assert recovered.consecutive_losses == 3
    assert reconcile(rollover) == recovered

def test_nonpaper_mode(rollover):
    engine, _, previous, _, _ = rollover
    engine.mode = "LIVE"

    assert reconcile(rollover) is None
    assert load(rollover) == previous


def test_missing_archive(rollover):
    _, _, _, path, _ = rollover
    path.unlink()

    assert reconcile(rollover) is None
    assert not path.exists()


def test_wrong_archive_identity(rollover):
    _, call, _, path, _ = rollover

    call["store"] = TradingGuardStateStore(
        path, archive_id=str(uuid4())
    )

    assert reconcile(rollover) is None


def test_conflicting_replay(rollover):
    _, call, _, _, _ = rollover

    first = reconcile(rollover)
    assert first is not None

    call["event"] = replace(
        call["event"],
        previous_revision=first.revision,
    )

    assert reconcile(rollover) is None
    assert load(rollover) == first


def test_interruption_after_commit(rollover, monkeypatch):
    _, call, previous, path, archive_id = rollover

    original = TradingGuardStateStore.register_daily_rollover

    def interrupted(self, event):
        original(self, event)
        raise RuntimeError("Simulated interruption after commit")

    with monkeypatch.context() as patch:
        patch.setattr(
            TradingGuardStateStore,
            "register_daily_rollover",
            interrupted,
        )

        assert reconcile(rollover) is None

    call["store"] = TradingGuardStateStore(
        path, archive_id=archive_id
    )

    recovered = load(rollover)

    assert recovered.revision == previous.revision + 1
    assert recovered.daily_pnl == D("0")
    assert recovered.consecutive_losses == 3
    assert reconcile(rollover) == recovered
