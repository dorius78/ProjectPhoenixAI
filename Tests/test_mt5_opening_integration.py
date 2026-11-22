from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from Core import live_trading_engine
from Core.live_trading_engine import LiveTradingEngine
from Core.mt5_account_context import MT5AccountContext
from Core.portfolio_manager import PortfolioManager
from Core.position_controller import PositionController
from Execution.execution_engine import ExecutionEngine


CONTEXT = MT5AccountContext(
    account_scope_id="00000000-0000-4000-8000-000000000001",
    server_id="fixture-server",
    phoenix_symbol="EURUSD",
    broker_symbol="EURUSD.fixture",
    magic=260813,
)
TRADE = {
    "symbol": "EURUSD", "side": "BUY", "entry": 1.2,
    "stop_loss": 1.1, "take_profit": 1.3, "size": 500.0,
}


def accepted_order(**changes):
    return {
        **TRADE,
        "entry": 1.21,
        "success": True,
        "executed": True,
        "submission_status": "ACCEPTED",
        "position_identifier": 700,
        "position_ticket": 701,
        "order_ticket": 702,
        "deal_ticket": 703,
        "resolution_status": "RESOLVED",
        "resolution_reason": None,
        "mt5_symbol": CONTEXT.broker_symbol,
        "mt5_volume": 0.05,
        "magic": CONTEXT.magic,
        **changes,
    }


def observed_position(**changes):
    return SimpleNamespace(**{
        "identifier": 700, "ticket": 701,
        "symbol": CONTEXT.broker_symbol, "magic": CONTEXT.magic,
        **changes,
    })


def make_engine(response, *, wrapped=False, continuity=True, positions=None):
    if positions is None:
        positions = [[], [observed_position()]]
    bridge = SimpleNamespace(
        magic=CONTEXT.magic,
        execute=Mock(return_value=response),
        get_phoenix_positions=Mock(side_effect=positions),
    )
    execution = bridge
    if wrapped:
        execution = ExecutionEngine.__new__(ExecutionEngine)
        execution.mt5 = bridge
        execution.mt5_enabled = True
        execution.mt5_dry_run = False
        execution.symbol = CONTEXT.phoenix_symbol
        execution.validator = SimpleNamespace(validate=lambda trade: (True, None))
        execution.builder = SimpleNamespace(build=lambda trade: dict(trade))
    portfolio = PortfolioManager()
    provider = Mock(return_value=CONTEXT)
    engine = LiveTradingEngine(
        None, None, execution, PositionController(), portfolio, None, None,
        verified_mt5_opening_context=provider,
        mt5_opening_continuity_verified=continuity,
    )
    return engine, bridge, provider


@pytest.mark.parametrize("wrapped", [False, True])
def test_resolved_opening_preserves_distinct_identifiers_and_fill(wrapped):
    order = accepted_order()
    engine, bridge, _ = make_engine(order, wrapped=wrapped)
    assert engine._submit_mt5_opening(TRADE, bridge) is True
    position = engine.position_controller.get_position()
    assert engine.portfolio.get("EURUSD") is position
    assert position["entry"] == 1.21
    assert position["mt5_identity"].stable_key == (CONTEXT.account_scope_id, CONTEXT.server_id, 700)
    assert position["mt5_position_identifier"] == 700
    assert position["mt5_ticket"] == 701
    assert position["mt5_order_ticket"] == 702
    assert position["mt5_deal_ticket"] == 703
    assert engine._mt5_opening_pending is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert bridge.execute.call_count == 1

    bridge.get_phoenix_positions.side_effect = ([observed_position()], [observed_position(identifier=999)])
    assert engine._sync_mt5_position() is False
    assert engine._sync_mt5_position() is None
    assert engine.position_controller.get_position() is position


@pytest.mark.parametrize("changes", [
    {"position_ticket": None}, {"position_ticket": True},
    {"position_ticket": 701.0}, {"position_identifier": None},
    {"order_ticket": "702"}, {"deal_ticket": None},
    {"mt5_order_ticket": 703}, {"mt5_symbol": "different.fixture"},
    {"magic": 123}, {"resolution_status": "AMBIGUOUS"},
    {"entry": None},
])
def test_incomplete_or_discordant_result_remains_pending(changes):
    engine, bridge, _ = make_engine(accepted_order(**changes))
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is True
    assert engine.position_controller.get_position() is None
    assert engine.portfolio.count() == 0


@pytest.mark.parametrize("observed", [
    [observed_position(identifier=999)],
    [observed_position(ticket=999)],
    [observed_position(), observed_position(identifier=999, ticket=999)],
])
def test_unmatched_or_multiple_observed_positions_are_never_registered(observed):
    engine, bridge, _ = make_engine(accepted_order(), positions=[[], observed])
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is True
    assert engine.portfolio.count() == 0


@pytest.mark.parametrize("changed", [
    replace(CONTEXT, server_id="different-server"),
    replace(CONTEXT, account_scope_id="00000000-0000-4000-8000-000000000002"),
])
@pytest.mark.parametrize("after_dispatch", [False, True])
def test_account_or_server_change_blocks_the_operation(changed, after_dispatch):
    engine, bridge, provider = make_engine(accepted_order())
    provider.side_effect = [CONTEXT, CONTEXT, changed] if after_dispatch else [CONTEXT, changed]
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert bridge.execute.call_count == int(after_dispatch)
    assert engine._mt5_opening_pending is after_dispatch
    assert engine.portfolio.count() == 0


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("response", [None, {"submission_status": "SUBMISSION_UNKNOWN"}, RuntimeError()])
def test_uncertain_send_blocks_subsequent_cycles_even_when_positions_are_empty(monkeypatch, wrapped, response):
    import pandas as pd

    engine, bridge, _ = make_engine(response, wrapped=wrapped, positions=[[], []])
    if isinstance(response, Exception):
        bridge.execute.side_effect = response
    engine.candles = SimpleNamespace(get_candles=lambda *args, **kwargs: pd.DataFrame({"close": range(102)}))
    engine.analysis = SimpleNamespace(analyze=lambda *args, **kwargs: {"signal": {"valid": True}, "trade": TRADE})
    engine._is_new_closed_candle = lambda *args: True
    engine._get_current_price = lambda *args: 1.2
    engine.guard = SimpleNamespace(can_trade=Mock(return_value=(True, None)))
    sleep = Mock(side_effect=[None, None, KeyboardInterrupt()])
    monkeypatch.setattr(live_trading_engine.time, "sleep", sleep)

    engine.start(symbol="EURUSD", delay=0)

    assert sleep.call_count == 3
    assert bridge.execute.call_count == 1
    assert engine.guard.can_trade.call_count == 1
    assert engine._mt5_opening_pending is True
    assert engine.position_controller.get_position() is None
    assert engine.portfolio.count() == 0


def test_registration_failure_blocks_new_ingress():
    engine, bridge, _ = make_engine(accepted_order())
    engine.position_controller.open_position = Mock(return_value=False)
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is True
    assert bridge.execute.call_count == 1
    assert engine.portfolio.count() == 0


@pytest.mark.parametrize("status", ["NOT_SENT", "DEFINITIVELY_REJECTED"])
@pytest.mark.parametrize("wrapped", [False, True])
def test_certain_non_execution_can_release_pending_opening(status, wrapped):
    engine, bridge, _ = make_engine({"submission_status": status}, wrapped=wrapped)
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is False
    assert bridge.execute.call_count == 1


def test_restart_without_verified_continuity_cannot_send_or_adopt():
    engine, bridge, _ = make_engine(accepted_order(), continuity=False, positions=[
        [], [observed_position()],
    ])
    assert engine._sync_mt5_position() is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._sync_mt5_position() is None
    bridge.execute.assert_not_called()
    assert engine.position_controller.get_position() is None
    assert engine.portfolio.count() == 0


def test_missing_verified_context_blocks_before_send():
    engine, bridge, provider = make_engine(accepted_order())
    provider.return_value = None
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    bridge.execute.assert_not_called()


def test_wrapper_preserves_raw_broker_response_and_denies_unresolved_fill():
    response = accepted_order(resolution_status="UNRESOLVED", position_ticket=0)
    engine, _, _ = make_engine(response, wrapped=True)
    result = engine.execution.execute(TRADE)
    assert result["mt5"] is response
    assert result["submission_status"] == "ACCEPTED"
    assert result["executed"] is True
    assert result["success"] is False


def test_wrapper_never_sends_for_a_different_configured_symbol():
    engine, bridge, _ = make_engine(accepted_order(), wrapped=True)
    engine.execution.symbol = "BTCUSD"
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    bridge.execute.assert_not_called()
