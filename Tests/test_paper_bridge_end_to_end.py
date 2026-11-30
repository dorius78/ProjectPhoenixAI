from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from Core.paper_decision_bridge import PaperDecisionBridge
from Core.paper_position_identity import PaperPositionIdentity
from Core.economic_model import (
    EconomicTrade, Evidence, InstrumentTerms,
    PriceObservation, MoneyObservation, TradeCosts,
)
from Database.trading_guard_state_store import TradingGuardStateStore
from test_paper_persistent_ftmo import proposal, engine, context

D = Decimal


@pytest.mark.parametrize("side", ["BUY", "SELL"])
@pytest.mark.parametrize("scenario", ["PROFIT", "LOSS", "BREAKEVEN"])
def test_bridge_complete_lifecycle(
    proposal, tmp_path, monkeypatch, side, scenario
):
    monkeypatch.setattr(
        "Core.position_controller.BREAK_EVEN_BUFFER_PERCENT", 0.01
    )

    _, args, state, _, _ = proposal

    path = tmp_path / "bridge-v5.trading-guard.sqlite"
    archive_id = str(uuid4())

    store = TradingGuardStateStore.provision(
        path, archive_id=archive_id, schema_version=5
    )
    store.append(state)

    scope = dict(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
    )

    def restart():
        reopened = TradingGuardStateStore(
            path, archive_id=archive_id
        )
        bridge = PaperDecisionBridge.from_persistent_account(
            store=reopened,
            account_currency=state.account_currency,
            **scope,
        )
        assert bridge.provider is None
        assert bridge.paper_database is None
        return bridge

    bridge = restart()

    identity = PaperPositionIdentity(
        **scope,
        account_currency=state.account_currency,
        position_id=str(uuid4()),
    )

    monetary = dict(args["monetary_context"])
    ftmo = dict(args["ftmo_context"])
    monetary["side"] = side

    direction = D("1") if side == "BUY" else D("-1")
    entry = monetary["entry"]

    monetary["stop_loss"] = entry - direction * D("0.0010")
    target = entry + direction * D("0.0020")

    inputs = dict(
        identity=identity,
        ftmo_context=ftmo,
        monetary_context=monetary,
        take_profit=target,
    )

    result = bridge.open_persistent_trade(**inputs)

    assert result is not None
    assert result["status"] == "PERSISTENT_ACTIVE"
    assert result["execution_authorized"] is False
    assert bridge.open_persistent_trade(**inputs) is None

    opening = result["opening"]
    opened = opening["opened_at"]

    def update(price, minutes):
        result = bridge.update_persistent_trade(
            identity=identity,
            current_price=price,
            evaluated_at=opened + timedelta(minutes=minutes),
        )
        assert result is not None
        return result

    if scenario != "LOSS":
        first = update(entry + direction * D("0.0003"), 1)
        assert first["status"] == "PROTECTION_PERSISTED"

        if scenario == "PROFIT":
            second = update(entry + direction * D("0.0010"), 2)
            assert second["status"] == "PROTECTION_PERSISTED"
            expected_stop = entry + direction * D("0.0005")
            expected_sequence = 2
        else:
            expected_stop = entry
            expected_sequence = 1
    else:
        expected_stop = monetary["stop_loss"]
        expected_sequence = 0

    bridge = restart()
    assert bridge.paper_engine.has_position()

    protection = store.load_paper_protection(identity=identity)
    assert protection["sequence"] == expected_sequence
    assert protection["stop_loss"] == expected_stop

    position = bridge.paper_engine.get_position()
    assert position["paper_protection"] == protection

    request = update(expected_stop, 3)

    assert request["action"] == "CLOSE_REQUEST"
    assert request["reason"] == "STOP LOSS"
    assert request["execution_authorized"] is False
    assert store.load_latest(**scope) == state

    closed = opened + timedelta(minutes=4)

    def proof(reference):
        return Evidence(
            source="synthetic bridge integration test",
            reference=reference,
            verified=True,
            valid_from=opened - timedelta(minutes=1),
            valid_until=closed + timedelta(minutes=1),
        )

    trade = EconomicTrade(
        symbol=monetary["symbol"],
        side=side,
        entry_price=entry,
        exit_price=expected_stop,
        quantity=D(opening["payload"]["volume"]),
        quantity_unit="lots",
        opened_at=opened,
        closed_at=closed,
    )

    instrument = InstrumentTerms(
        symbol=trade.symbol,
        quantity_unit="lots",
        price_value_per_quantity=D("100000"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof("instrument"),
    )

    zero = D("0")

    costs = TradeCosts(
        spread_entry=PriceObservation(
            zero, opened, proof("spread-entry")
        ),
        spread_exit=PriceObservation(
            zero, closed, proof("spread-exit")
        ),
        slippage_entry=PriceObservation(
            zero, opened, proof("slippage-entry")
        ),
        slippage_exit=PriceObservation(
            zero, closed, proof("slippage-exit")
        ),
        commission_entry=MoneyObservation(
            zero, "USD", opened, proof("commission-entry")
        ),
        commission_exit=MoneyObservation(
            zero, "USD", closed, proof("commission-exit")
        ),
        financing=(
            MoneyObservation(
                zero, "USD", closed, proof("financing")
            ),
        ),
    )

    settlement = dict(
        identity=identity,
        trade=trade,
        instrument=instrument,
        costs=costs,
        conversions={},
    )

    invalid = dict(settlement)
    invalid["costs"] = replace(costs, commission_exit=None)

    assert bridge.settle_persistent_trade(**invalid) is None
    assert store.load_latest(**scope) == state

    result = bridge.settle_persistent_trade(**settlement)

    expected_pnl = (
        direction * (expected_stop - entry)
        * trade.quantity * D("100000")
    )

    assert result is not None
    assert result["status"] == "CLOSE_RECONCILED"
    assert result["execution_authorized"] is False
    assert result["settlement"]["net_pnl"] == expected_pnl

    latest = store.load_latest(**scope)

    assert latest.revision == state.revision + 1
    assert latest.daily_pnl == expected_pnl
    assert latest.consecutive_losses == int(scenario == "LOSS")

    assert bridge.settle_persistent_trade(**settlement) is None

    bridge = restart()

    assert not bridge.paper_engine.has_position()
    assert bridge.paper_engine.portfolio.count() == 0

    assert D(str(bridge.paper_engine.get_balance())) == (
        state.day_start_balance + expected_pnl
    )

    history = store.verify_paper_history(**scope)

    assert history["opening_count"] == 1
    assert history["closure_count"] == 1
    assert history["active_identity"] is None
    assert history["accounting_state"] == latest


@pytest.mark.parametrize(
    "scenario", ["VALID", "WRONG_BALANCE", "ACTIVE", "INTERRUPTION"]
)
def test_bridge_daily_rollover(proposal, tmp_path, monkeypatch, scenario):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo
    from Core.trading_guard_rollover import DailyRolloverEvent

    _, args, state, _, _ = proposal

    state = replace(
        state,
        daily_pnl=D("0"),
        consecutive_losses=3,
        day_start_balance=D("9940"),
    )

    path = tmp_path / "rollover-v5.trading-guard.sqlite"
    archive_id = str(uuid4())

    store = TradingGuardStateStore.provision(
        path, archive_id=archive_id, schema_version=5
    )
    store.append(state)

    scope = dict(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
    )

    def restart():
        return PaperDecisionBridge.from_persistent_account(
            store=TradingGuardStateStore(
                path, archive_id=archive_id
            ),
            account_currency=state.account_currency,
            **scope,
        )

    bridge = restart()

    assert D(str(bridge.paper_engine.get_balance())) == D("9940")

    next_day = state.balance_day + timedelta(days=1)

    event = DailyRolloverEvent(
        **scope,
        account_currency=state.account_currency,
        previous_revision=state.revision,
        balance_day=next_day,
        midnight_balance=D("9940"),
        boundary_at=datetime.combine(
            next_day, time.min,
            tzinfo=ZoneInfo("Europe/Prague"),
        ),
    )

    if scenario == "WRONG_BALANCE":
        invalid = replace(event, midnight_balance=D("9939"))

        assert bridge.rollover_persistent_account(event=invalid) is None
        assert store.load_latest(**scope) == state
        return

    if scenario == "ACTIVE":
        identity = PaperPositionIdentity(
            **scope,
            account_currency=state.account_currency,
            position_id=str(uuid4()),
        )

        store.register_paper_opening(
            identity=identity,
            opening_revision=state.revision,
            opened_at=state.observed_at,
            payload=dict(
                symbol="EURUSD",
                side="BUY",
                entry="1.1000",
                stop_loss="1.0990",
                take_profit="1.1020",
                volume="0.10",
                quantity_unit="lots",
                estimated_loss="10",
                account_currency="USD",
                ftmo_phase="ACCOUNT",
            ),
        )

        bridge = restart()
        assert bridge.paper_engine.has_position()

        assert bridge.rollover_persistent_account(event=event) is None
        assert store.load_latest(**scope) == state
        return

    if scenario == "INTERRUPTION":
        original_register = TradingGuardStateStore.register_daily_rollover

        def interrupted(self, event):
            original_register(self, event)
            raise RuntimeError("Simulated interruption after commit")

        with monkeypatch.context() as patch:
            patch.setattr(
                TradingGuardStateStore,
                "register_daily_rollover",
                interrupted,
            )

            assert bridge.rollover_persistent_account(event=event) is None

        bridge = restart()
        result = store.load_latest(**scope)

    else:
        result = bridge.rollover_persistent_account(event=event)

    assert result is not None
    assert result.revision == state.revision + 1
    assert result.balance_day == next_day
    assert result.day_start_balance == D("9940")
    assert result.daily_pnl == D("0")
    assert result.consecutive_losses == 3
    assert result.release_authorized is False

    bridge = restart()

    assert bridge.rollover_persistent_account(event=event) == result
    assert store.load_latest(**scope) == result
    assert not bridge.paper_engine.has_position()

    assert D(str(bridge.paper_engine.get_balance())) == D("9940")
