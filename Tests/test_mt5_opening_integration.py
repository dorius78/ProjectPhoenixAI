from dataclasses import replace
import multiprocessing
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from Core import live_trading_engine
from Core.live_trading_engine import LiveTradingEngine
from Core.mt5_account_context import MT5AccountContext
from Core.portfolio_manager import PortfolioManager
from Core.position_controller import PositionController
from Database.mt5_opening_intent_store import MT5OpeningIntentStore, OpeningIntentError
from Execution.execution_engine import ExecutionEngine


CONTEXT = MT5AccountContext(
    account_scope_id="00000000-0000-4000-8000-000000000001",
    server_id="fixture-server",
    phoenix_symbol="EURUSD",
    broker_symbol="EURUSD.fixture",
    magic=260813,
)
ARCHIVE_ID = "00000000-0000-4000-8000-000000000011"
STORE_BINDING = {
    "archive_id": ARCHIVE_ID,
    "account_scope_id": CONTEXT.account_scope_id,
    "server_id": CONTEXT.server_id,
}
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


def make_engine(tmp_path, response, *, wrapped=False, continuity=True, positions=None, store=None):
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
    if store is None:
        store = MT5OpeningIntentStore.provision(
            tmp_path / "fixture.mt5-openings.sqlite", **STORE_BINDING
        )
    portfolio = PortfolioManager()
    provider = Mock(return_value=CONTEXT)
    engine = LiveTradingEngine(
        None, None, execution, PositionController(), portfolio, None, None,
        verified_mt5_opening_context=provider,
        mt5_opening_continuity_verified=continuity,
        mt5_opening_store=store,
    )
    return engine, bridge, provider


@pytest.mark.parametrize("wrapped", [False, True])
def test_resolved_opening_preserves_distinct_identifiers_and_fill(tmp_path, wrapped):
    order = accepted_order()
    engine, bridge, _ = make_engine(tmp_path, order, wrapped=wrapped)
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
    {"resolution_status": "UNRESOLVED", "position_ticket": 0, "success": False},
    {"entry": None},
])
def test_incomplete_or_discordant_result_remains_pending(tmp_path, changes):
    engine, bridge, _ = make_engine(tmp_path, accepted_order(**changes))
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is True
    assert engine.position_controller.get_position() is None
    assert engine.portfolio.count() == 0
    assert engine._mt5_opening_store.recover()["state"] == "ACCEPTED"


@pytest.mark.parametrize("observed", [
    [observed_position(identifier=999)],
    [observed_position(ticket=999)],
    [observed_position(), observed_position(identifier=999, ticket=999)],
])
def test_unmatched_or_multiple_observed_positions_are_never_registered(tmp_path, observed):
    engine, bridge, _ = make_engine(tmp_path, accepted_order(), positions=[[], observed])
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is True
    assert engine.portfolio.count() == 0


@pytest.mark.parametrize("changed", [
    replace(CONTEXT, server_id="different-server"),
    replace(CONTEXT, account_scope_id="00000000-0000-4000-8000-000000000002"),
])
@pytest.mark.parametrize("after_dispatch", [False, True])
def test_account_or_server_change_blocks_the_operation(tmp_path, changed, after_dispatch):
    engine, bridge, provider = make_engine(tmp_path, accepted_order())
    provider.side_effect = [CONTEXT, CONTEXT, CONTEXT, changed] if after_dispatch else [CONTEXT, changed]
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert bridge.execute.call_count == int(after_dispatch)
    assert engine._mt5_opening_pending is after_dispatch
    assert engine.portfolio.count() == 0


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("response", [None, {"submission_status": "SUBMISSION_UNKNOWN"}, RuntimeError()])
def test_uncertain_send_blocks_subsequent_cycles_even_when_positions_are_empty(tmp_path, monkeypatch, wrapped, response):
    import pandas as pd

    engine, bridge, _ = make_engine(tmp_path, response, wrapped=wrapped, positions=[[], []])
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
    assert engine._mt5_opening_store.recover()["state"] == "SUBMISSION_UNKNOWN"
    assert engine.position_controller.get_position() is None
    assert engine.portfolio.count() == 0


def test_registration_failure_blocks_new_ingress(tmp_path):
    engine, bridge, _ = make_engine(tmp_path, accepted_order())
    engine.position_controller.open_position = Mock(return_value=False)
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is True
    assert bridge.execute.call_count == 1
    assert engine.portfolio.count() == 0


@pytest.mark.parametrize("status", ["NOT_SENT", "DEFINITIVELY_REJECTED"])
@pytest.mark.parametrize("wrapped", [False, True])
def test_certain_non_execution_can_release_pending_opening(tmp_path, status, wrapped):
    engine, bridge, _ = make_engine(tmp_path, {"submission_status": status}, wrapped=wrapped)
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._mt5_opening_pending is False
    assert bridge.execute.call_count == 1


def test_restart_without_verified_continuity_cannot_send_or_adopt(tmp_path):
    engine, bridge, _ = make_engine(tmp_path, accepted_order(), continuity=False, positions=[
        [], [observed_position()],
    ])
    assert engine._sync_mt5_position() is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._sync_mt5_position() is None
    bridge.execute.assert_not_called()
    assert engine.position_controller.get_position() is None
    assert engine.portfolio.count() == 0


def test_missing_verified_context_blocks_before_send(tmp_path):
    engine, bridge, provider = make_engine(tmp_path, accepted_order())
    provider.return_value = None
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    bridge.execute.assert_not_called()


def test_wrapper_preserves_raw_broker_response_and_denies_unresolved_fill(tmp_path):
    response = accepted_order(resolution_status="UNRESOLVED", position_ticket=0)
    engine, _, _ = make_engine(tmp_path, response, wrapped=True)
    result = engine.execution.execute(TRADE)
    assert result["mt5"] is response
    assert result["submission_status"] == "ACCEPTED"
    assert result["executed"] is True
    assert result["success"] is False


def test_wrapper_never_sends_for_a_different_configured_symbol(tmp_path):
    engine, bridge, _ = make_engine(tmp_path, accepted_order(), wrapped=True)
    engine.execution.symbol = "BTCUSD"
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    bridge.execute.assert_not_called()


@pytest.mark.parametrize("wrapped", [False, True])
def test_durable_reservation_is_visible_before_dispatch(tmp_path, wrapped):
    path = tmp_path / "reserved.mt5-openings.sqlite"
    store = MT5OpeningIntentStore.provision(path, **STORE_BINDING)
    observer = MT5OpeningIntentStore(path, **STORE_BINDING)
    engine, bridge, _ = make_engine(tmp_path, accepted_order(), store=store, wrapped=wrapped)

    def send(*args, **kwargs):
        active = observer.recover()
        assert active["state"] == "PREPARED"
        assert active["broker_symbol"] == CONTEXT.broker_symbol
        assert active["prepared_at"].endswith("+00:00")
        return accepted_order()

    bridge.execute.side_effect = send
    assert engine._submit_mt5_opening(TRADE, bridge) is True
    active = observer.recover()
    assert active["state"] == "ACCEPTED"
    assert active["order_ticket"] == "702"
    assert active["deal_ticket"] == "703"
    assert active["position_ticket"] == "701"
    assert active["position_identifier"] == "700"
    restarted, bridge, _ = make_engine(tmp_path, None, store=observer, positions=[[]])
    assert restarted._sync_mt5_position() is False
    assert restarted._submit_mt5_opening(TRADE, bridge) is False
    bridge.execute.assert_not_called()


@pytest.mark.parametrize("failure", ["before_write", "after_commit", "outcome_write"])
def test_write_failures_block_dispatch_or_registration(tmp_path, monkeypatch, failure):
    engine, bridge, _ = make_engine(tmp_path, accepted_order())
    store = engine._mt5_opening_store
    prepare = store.prepare

    def fail(*args, **kwargs):
        if failure == "after_commit":
            prepare(*args, **kwargs)
        raise OSError("synthetic commit acknowledgement unavailable")

    field = "record_outcome" if failure == "outcome_write" else "prepare"
    monkeypatch.setattr(store, field, fail)
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    assert bridge.execute.call_count == int(failure == "outcome_write")
    assert engine.position_controller.get_position() is None
    assert engine.portfolio.count() == 0
    active = store.recover()
    assert (active and active["state"]) == (None if failure == "before_write" else "PREPARED")


@pytest.mark.parametrize("fault", ["missing_store", "missing_file", "corruption", "replacement"])
def test_unverifiable_archive_blocks_a_restart(tmp_path, fault):
    path = tmp_path / "restart.mt5-openings.sqlite"
    store = MT5OpeningIntentStore(path, **STORE_BINDING)
    if fault == "corruption":
        path.write_bytes(b"not a SQLite database")
    elif fault == "replacement":
        MT5OpeningIntentStore.provision(
            path, **{**STORE_BINDING, "archive_id": CONTEXT.account_scope_id}
        )
    engine, bridge, _ = make_engine(tmp_path, accepted_order(), store=store)
    if fault == "missing_store":
        engine._mt5_opening_store = None
    assert engine._mt5_opening_ready() is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    bridge.execute.assert_not_called()
    if fault == "missing_file":
        assert not path.exists()


def test_duplicate_intent_does_not_authorize_resend_and_outcomes_are_idempotent(tmp_path):
    path = tmp_path / "duplicate.mt5-openings.sqlite"
    store = MT5OpeningIntentStore.provision(path, **STORE_BINDING)
    intent = store.prepare(CONTEXT)
    with pytest.raises(OpeningIntentError, match="duplicate"):
        store.prepare(CONTEXT, intent_id=intent)
    store.record_outcome(intent, "SUBMISSION_UNKNOWN", order_ticket=2**64 - 1)
    first = store.recover()
    store.record_outcome(intent, "SUBMISSION_UNKNOWN", order_ticket=2**64 - 1)
    assert store.recover() == first
    assert first["order_ticket"] == str(2**64 - 1)
    with pytest.raises(OpeningIntentError, match="conflicting"):
        store.record_outcome(intent, "NOT_SENT")
    with pytest.raises(OpeningIntentError, match="another opening"):
        store.prepare(CONTEXT)


@pytest.mark.parametrize("state", ["NOT_SENT", "DEFINITIVELY_REJECTED"])
def test_only_certain_non_execution_releases_reservation(tmp_path, state):
    store = MT5OpeningIntentStore.provision(tmp_path / "terminal.mt5-openings.sqlite", **STORE_BINDING)
    intent = store.prepare(CONTEXT)
    with pytest.raises(OpeningIntentError, match="cannot carry"):
        store.record_outcome(intent, state, deal_ticket=10)
    store.record_outcome(intent, state)
    store.record_outcome(intent, state)
    assert store.recover() is None
    with pytest.raises(OpeningIntentError, match="duplicate"):
        store.prepare(CONTEXT, intent_id=intent)
    assert store.prepare(CONTEXT) != intent


@pytest.mark.parametrize("context", [
    replace(CONTEXT, server_id="other-server"),
    replace(CONTEXT, account_scope_id="00000000-0000-4000-8000-000000000022"),
])
def test_archive_refuses_another_account_or_server(tmp_path, context):
    path = tmp_path / "scoped.mt5-openings.sqlite"
    store = MT5OpeningIntentStore.provision(path, **STORE_BINDING)
    with pytest.raises(OpeningIntentError, match="context"):
        store.prepare(context)
    divergent = MT5OpeningIntentStore(
        path, archive_id=ARCHIVE_ID, account_scope_id=context.account_scope_id,
        server_id=context.server_id,
    )
    with pytest.raises(OpeningIntentError, match="binding"):
        divergent.recover()
    assert store.recover() is None


def opening_process(path, fault, channel):
    store = MT5OpeningIntentStore(path, **STORE_BINDING)
    if fault is None:
        channel.send("READY")
        channel.recv()
        try:
            store.prepare(CONTEXT)
        except OpeningIntentError:
            channel.send("BLOCKED")
        else:
            channel.send("AUTHORIZED")
        return

    engine, bridge, provider = make_engine(Path(path).parent, None, store=store)
    if fault == "before_dispatch":
        def read_context(*args):
            if store.recover() is not None:
                channel.send("PREPARED")
                os._exit(17)
            return CONTEXT

        provider.side_effect = read_context
    else:
        def send(*args, **kwargs):
            channel.send("DISPATCHED")
            os._exit(17)

        bridge.execute.side_effect = send
    engine._submit_mt5_opening(TRADE, bridge)


def receive(channel):
    assert channel.poll(15), "opening worker did not report within timeout"
    return channel.recv()


def stop_process(process):
    process.join(5)
    if process.is_alive():
        process.terminate()
        process.join(5)


@pytest.mark.parametrize("fault, marker", [
    ("before_dispatch", "PREPARED"), ("after_dispatch", "DISPATCHED"),
])
def test_crash_keeps_durable_reservation_and_restart_cannot_send(tmp_path, fault, marker):
    path = tmp_path / "crash.mt5-openings.sqlite"
    MT5OpeningIntentStore.provision(path, **STORE_BINDING)
    multiprocessing_context = multiprocessing.get_context("spawn")
    parent, child = multiprocessing_context.Pipe()
    with parent, child:
        process = multiprocessing_context.Process(target=opening_process, args=(path, fault, child))
        process.start()
        try:
            assert receive(parent) == marker
        finally:
            stop_process(process)
        assert process.exitcode == 17
    reopened = MT5OpeningIntentStore(path, **STORE_BINDING)
    assert reopened.recover()["state"] == "PREPARED"
    engine, bridge, _ = make_engine(tmp_path, None, store=reopened, positions=[[]])
    assert engine._sync_mt5_position() is False
    assert engine._submit_mt5_opening(TRADE, bridge) is False
    bridge.execute.assert_not_called()


def test_two_processes_cannot_both_reserve_the_only_opening_slot(tmp_path):
    path = tmp_path / "race.mt5-openings.sqlite"
    store = MT5OpeningIntentStore.provision(path, **STORE_BINDING)
    multiprocessing_context = multiprocessing.get_context("spawn")
    first, first_child = multiprocessing_context.Pipe()
    second, second_child = multiprocessing_context.Pipe()
    with first, first_child, second, second_child:
        workers = [
            multiprocessing_context.Process(target=opening_process, args=(path, None, child))
            for child in (first_child, second_child)
        ]
        for worker in workers:
            worker.start()
        try:
            for channel in (first, second):
                assert receive(channel) == "READY"
            for channel in (first, second):
                channel.send("GO")
            assert {receive(first), receive(second)} == {"AUTHORIZED", "BLOCKED"}
        finally:
            for worker in workers:
                stop_process(worker)
        assert [worker.exitcode for worker in workers] == [0, 0]
    assert store.recover()["state"] == "PREPARED"
