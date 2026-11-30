from datetime import datetime, timezone, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from Core.paper_position_identity import PaperPositionIdentity
from Core.trading_guard_state import TradingGuardState
from Core.trading_guard_accounting import ClosedTradeRiskEvent
from Database.trading_guard_state_store import (
    TradingGuardStateStore,
    TradingGuardStoreError,
)

D = Decimal


@pytest.fixture
def lifecycle(tmp_path):
    now = datetime(2026, 11, 30, 10, tzinfo=timezone.utc)

    identity = PaperPositionIdentity(
        account_scope_id=str(uuid4()),
        server_id="PAPER-TEST",
        position_id=str(uuid4()),
        account_currency="USD",
    )

    path = tmp_path / "paper.trading-guard.sqlite"
    archive = str(uuid4())

    store = TradingGuardStateStore.provision(
        path, archive_id=archive, schema_version=4
    )

    state = TradingGuardState(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
        account_currency="USD",
        balance_day=now.astimezone(ZoneInfo("Europe/Prague")).date(),
        day_start_balance=D("10000"),
        daily_pnl=D("0"),
        consecutive_losses=0,
        observed_at=now,
        revision=1,
    )

    store.append(state)

    store.register_paper_opening(
        identity=identity,
        opening_revision=1,
        opened_at=now,
        payload={"symbol": "EURUSD", "side": "BUY", "volume": "0.10"},
    )

    event = ClosedTradeRiskEvent(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
        account_currency="USD",
        trade_id=identity.trade_id,
        net_pnl=D("-50"),
        closed_at=now + timedelta(minutes=5),
    )

    return store, identity, state, event, path, archive


def scope_of(identity):
    return dict(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
    )


def test_atomic_close(lifecycle):
    store, identity, state, event, _, _ = lifecycle
    updated = store.register_paper_close(
        identity=identity, event=event
    )
    assert updated.revision == 2
    assert updated.daily_pnl == D("-50")
    assert updated.consecutive_losses == 1
    assert store.load_latest(**scope_of(identity)) == updated
    assert store.load_active_paper_position(**scope_of(identity)) is None


def test_close_replay(lifecycle):
    store, identity, _, event, _, _ = lifecycle
    first = store.register_paper_close(
        identity=identity, event=event
    )
    second = store.register_paper_close(
        identity=identity, event=event
    )
    assert first == second
    assert store.load_latest(**scope_of(identity)).revision == 2


def test_close_restart(lifecycle):
    store, identity, _, event, path, archive = lifecycle
    updated = store.register_paper_close(
        identity=identity, event=event
    )
    reopened = TradingGuardStateStore(path, archive_id=archive)
    assert reopened.load_latest(**scope_of(identity)) == updated
    assert reopened.load_active_paper_position(**scope_of(identity)) is None
    assert reopened.register_paper_close(
        identity=identity, event=event
    ) == updated


def test_conflicting_close(lifecycle):
    from dataclasses import replace

    store, identity, _, event, _, _ = lifecycle
    updated = store.register_paper_close(
        identity=identity, event=event
    )
    with pytest.raises(TradingGuardStoreError):
        store.register_paper_close(
            identity=identity,
            event=replace(event, net_pnl=D("-100")),
        )
    assert store.load_latest(**scope_of(identity)) == updated


def test_direct_close_blocked(lifecycle):
    store, identity, state, event, _, _ = lifecycle
    with pytest.raises(
        TradingGuardStoreError,
        match="V4_PAPER_CLOSE_REQUIRED",
    ):
        store.register_closed_trade(event)

    assert store.load_latest(**scope_of(identity)) == state
    assert store.load_active_paper_position(**scope_of(identity)) is not None
@pytest.mark.parametrize("amount,losses", [
    ("100", 0),
    ("0", 0),
    ("-100", 1),
])
def test_close_pnl(lifecycle, amount, losses):
    from dataclasses import replace

    store, identity, _, event, _, _ = lifecycle

    updated = store.register_paper_close(
        identity=identity,
        event=replace(event, net_pnl=D(amount)),
    )

    assert updated.daily_pnl == D(amount)
    assert updated.consecutive_losses == losses
    assert updated.revision == 2


def test_close_rollback(lifecycle, monkeypatch):
    store, identity, state, event, _, _ = lifecycle

    original = TradingGuardStateStore._register_closed_trade_in_transaction

    def interrupted(self, db, event):
        original(self, db, event)
        raise RuntimeError("SIMULATED_INTERRUPTION")

    with monkeypatch.context() as patch:
        patch.setattr(
            TradingGuardStateStore,
            "_register_closed_trade_in_transaction",
            interrupted,
        )

        with pytest.raises((TradingGuardStoreError, RuntimeError)):
            store.register_paper_close(
                identity=identity,
                event=event,
            )

    assert store.load_latest(**scope_of(identity)) == state

    assert store.load_active_paper_position(
        **scope_of(identity)
    ) is not None

    updated = store.register_paper_close(
        identity=identity,
        event=event,
    )

    assert updated.revision == 2
    assert updated.daily_pnl == D("-50")


def test_missing_opening(lifecycle):
    from dataclasses import replace

    store, identity, state, event, _, _ = lifecycle
    unknown = replace(identity, position_id=str(uuid4()))
    event = replace(event, trade_id=unknown.trade_id)

    with pytest.raises(
        TradingGuardStoreError,
        match="PAPER_OPENING_MISSING",
    ):
        store.register_paper_close(
            identity=unknown, event=event
        )

    assert store.load_latest(**scope_of(identity)) == state
    assert store.load_active_paper_position(
        **scope_of(identity)
    ) is not None


def test_concurrent_close_replay(lifecycle):
    from concurrent.futures import ThreadPoolExecutor

    store, identity, _, event, path, archive = lifecycle

    def close():
        reopened = TradingGuardStateStore(
            path, archive_id=archive
        )
        return reopened.register_paper_close(
            identity=identity, event=event
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: close(), range(2)))

    assert results[0] == results[1]
    latest = store.load_latest(**scope_of(identity))
    assert latest.revision == 2
    assert latest.daily_pnl == D("-50")
    assert latest.consecutive_losses == 1
    assert store.load_active_paper_position(
        **scope_of(identity)
    ) is None


def test_concurrent_conflicting_close(lifecycle):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace

    store, identity, _, event, path, archive = lifecycle

    def close(amount):
        reopened = TradingGuardStateStore(
            path, archive_id=archive
        )
        try:
            return reopened.register_paper_close(
                identity=identity,
                event=replace(event, net_pnl=D(amount)),
            )
        except TradingGuardStoreError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(close, ["-50", "-100"]))

    accepted = [r for r in results if r is not None]

    assert len(accepted) == 1
    latest = store.load_latest(**scope_of(identity))
    assert latest == accepted[0]
    assert latest.revision == 2
    assert latest.daily_pnl in (D("-50"), D("-100"))
    assert latest.consecutive_losses == 1
    assert store.load_active_paper_position(
        **scope_of(identity)
    ) is None