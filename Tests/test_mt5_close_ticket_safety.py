from types import SimpleNamespace

from datetime import datetime

import pytest

from Execution import mt5_broker as broker_module
from Core.live_trading_engine import LiveTradingEngine
from Core.position_controller import PositionController


class FakeMT5:
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    TRADE_ACTION_DEAL = 1
    ORDER_TIME_GTC = 0
    ORDER_FILLING_IOC = 1
    TRADE_RETCODE_DONE = 10009

    def __init__(self, positions):
        self.positions = positions
        self.sent_requests = []
        self.read_error = False
        self.remove_after_send = False
        self.read_error_after_send = False
        self.send_error = False

    def positions_get(self, symbol=None):
        if self.read_error or (self.read_error_after_send and self.sent_requests):
            return None
        return tuple(
            p for p in self.positions
            if symbol is None or p.symbol == symbol
        )

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(bid=99.0, ask=101.0)

    def order_send(self, request):
        if self.send_error:
            raise RuntimeError("simulated send failure")
        self.sent_requests.append(request)
        if self.remove_after_send:
            self.positions = [
                p for p in self.positions
                if p.ticket != request.get("position")
            ]
        return SimpleNamespace(
            retcode=self.TRADE_RETCODE_DONE,
            comment="OK",
            order=12345,
            deal=67890,
            price=99.0,
        )


def make_position(ticket, magic, symbol="BTCUSD"):
    return SimpleNamespace(
        ticket=ticket,
        magic=magic,
        symbol=symbol,
        type=FakeMT5.ORDER_TYPE_BUY,
        volume=0.1,
        profit=5.0,
    )


def make_sync_engine(local_position, observed_positions):
    class PositionController:
        def __init__(self):
            self.position = local_position
            self.reset_called = False

        def has_position(self):
            return self.position is not None

        def get_position(self):
            return self.position

        def reset(self):
            self.reset_called = True

    class Bridge:
        def get_phoenix_positions(self):
            return observed_positions

    class Database:
        def __init__(self):
            self.snapshots = []

        def save_mt5_position_snapshot(self, positions, **kwargs):
            self.snapshots.append((positions, kwargs))
            return True

    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.position_controller = PositionController()
    engine.execution = SimpleNamespace(mt5=Bridge())
    engine.database = Database()
    engine.portfolio = SimpleNamespace(balance=10000.0)
    engine.guard = SimpleNamespace(balance=10000.0)
    return engine


def make_close_lifecycle_engine(close_report, save_result=True):
    controller = PositionController()
    controller.retain_pending_close = True
    assert controller.open_position(
        side="BUY",
        entry=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        symbol="BTC-USD",
        size=0.1,
    )
    controller.position.update(
        mt5_ticket=222,
        mt5_symbol="BTCUSD",
        magic=260813,
    )
    closed = controller.close_position("TEST", exit_price=99.0)

    class Execution:
        def __init__(self):
            self.close_calls = 0

        def close(self, position):
            self.close_calls += 1
            if isinstance(close_report, Exception):
                raise close_report
            return close_report

    class Database:
        def __init__(self):
            self.rows = set()
            self.save_calls = 0

        def has_trade(self, trade_id):
            return str(trade_id) in self.rows

        def save_trade(self, trade):
            self.save_calls += 1
            if isinstance(save_result, Exception):
                raise save_result
            if save_result is True:
                self.rows.add(str(trade["trade_id"]))
            return save_result

    class Backtest:
        def __init__(self):
            self.trades = []
            self.fail = False

        def add_trade(self, trade):
            if self.fail:
                raise RuntimeError("simulated interruption before memory accounting")
            self.trades.append(trade)

    class Portfolio:
        def __init__(self):
            self.balance = 1000.0
            self.removed = []

        def update_balance(self, amount):
            self.balance += amount

        def get_balance(self):
            return self.balance

        def remove(self, symbol):
            self.removed.append(symbol)

    class Guard:
        def __init__(self):
            self.trades = []

        def register_trade(self, pnl, balance):
            self.trades.append((pnl, balance))

    execution = Execution()
    database = Database()
    backtest = Backtest()
    portfolio = Portfolio()
    guard = Guard()
    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.execution = execution
    engine.position_controller = controller
    engine.database = database
    engine.backtest = backtest
    engine.portfolio = portfolio
    engine.guard = guard
    engine._last_entry_candle = None
    engine._last_entry_candles = {}
    return engine, closed, execution, database, backtest, portfolio, guard


def confirmed_close_report():
    return {
        "success": True,
        "executed": True,
        "symbol": "BTC-USD",
        "side": "BUY",
        "entry": 100.0,
        "exit": 99.0,
        "pnl": -0.1,
        "reason": "TEST",
        "close_time": datetime.now(),
        "mt5_ticket": 222,
    }


def make_broker(monkeypatch, positions):
    fake = FakeMT5(positions)
    monkeypatch.setattr(broker_module, "mt5", fake)
    monkeypatch.setattr(broker_module, "MODE", "DEMO")
    monkeypatch.setattr(broker_module, "MT5_DEMO_TRADING_ENABLED", True)
    broker = broker_module.MT5Broker.__new__(
        broker_module.MT5Broker
    )
    broker.magic = 260813
    broker.connected = True
    broker.symbol_map = {"BTC-USD": "BTCUSD"}
    return broker, fake


def closed_position(ticket=None):
    data = {
        "symbol": "BTC-USD",
        "mt5_symbol": "BTCUSD",
        "side": "BUY",
        "entry": 100.0,
        "current_price": 99.0,
        "current_profit": 0.0,
        "close_reason": "TEST",
    }
    if ticket is not None:
        data["mt5_ticket"] = ticket
    return data


def make_live_engine_for_open(execution):
    class PositionController:
        position = None

        def open_position(self, **values):
            self.position = dict(values)
            return True

        def get_position(self):
            return self.position

    class Portfolio:
        def add(self, symbol, position):
            self.added = (symbol, position)

    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.execution = execution
    engine.position_controller = PositionController()
    engine.portfolio = Portfolio()
    return engine


def test_direct_mt5_broker_order_with_ticket_only_lacks_verified_identity():
    broker = SimpleNamespace(get_phoenix_positions=lambda: [], magic=260813)
    engine = make_live_engine_for_open(broker)
    order = {
        "success": True,
        "symbol": "BTC-USD",
        "side": "BUY",
        "entry": 100.0,
        "stop_loss": 95.0,
        "take_profit": 110.0,
        "size": 0.1,
        "position_ticket": 93157369,
        "order_ticket": 12345,
        "deal_ticket": 67890,
        "mt5_symbol": "BTCUSD",
        "mt5_volume": 0.1,
    }

    assert engine._open_position_from_order(order) is False
    assert engine.position_controller.get_position() is None
    assert not hasattr(engine.portfolio, "added")


def test_direct_mt5_broker_order_without_position_ticket_is_rejected():
    broker = SimpleNamespace(get_phoenix_positions=lambda: [], magic=260813)
    engine = make_live_engine_for_open(broker)
    order = {
        "success": True,
        "symbol": "BTC-USD",
        "side": "BUY",
        "entry": 100.0,
        "stop_loss": 95.0,
        "take_profit": 110.0,
        "size": 0.1,
    }

    assert engine._open_position_from_order(order) is False
    assert engine.position_controller.get_position() is None


def test_close_uses_exact_phoenix_ticket(monkeypatch):
    other = make_position(111, 999999)
    phoenix = make_position(222, 260813)
    broker, fake = make_broker(monkeypatch, [other, phoenix])
    monkeypatch.setattr(broker_module, "MODE", "DEMO")

    result = broker.close(closed_position(222))

    assert len(fake.sent_requests) == 1
    assert fake.sent_requests[0]["position"] == 222
    # A DONE response is not enough; verify the requested ticket disappeared.
    assert result["success"] is False


@pytest.mark.parametrize("ticket", [None, 999])
def test_close_rejects_missing_or_unknown_ticket(monkeypatch, ticket):
    phoenix = make_position(222, 260813)
    broker, fake = make_broker(monkeypatch, [phoenix])

    result = broker.close(closed_position(ticket))

    assert fake.sent_requests == []
    assert result is not None
    assert result.get("success") is False


def test_close_rejects_foreign_magic(monkeypatch):
    foreign = make_position(222, 999999)
    broker, fake = make_broker(monkeypatch, [foreign])

    result = broker.close(closed_position(222))

    assert fake.sent_requests == []
    assert result is not None
    assert result.get("success") is False


def test_close_rejects_symbol_mismatch(monkeypatch):
    wrong_symbol = make_position(222, 260813, symbol="EURUSD")
    broker, fake = make_broker(monkeypatch, [wrong_symbol])

    result = broker.close(closed_position(222))

    assert fake.sent_requests == []
    assert result is not None
    assert result.get("success") is False


@pytest.mark.parametrize("position_type,expected", [
    (FakeMT5.ORDER_TYPE_BUY, FakeMT5.ORDER_TYPE_SELL),
    (FakeMT5.ORDER_TYPE_SELL, FakeMT5.ORDER_TYPE_BUY),
])
def test_close_accepts_only_explicit_buy_or_sell(monkeypatch, position_type, expected):
    position = make_position(222, 260813)
    position.type = position_type
    broker, fake = make_broker(monkeypatch, [position])

    broker.close(closed_position(222))

    assert len(fake.sent_requests) == 1
    assert fake.sent_requests[0]["type"] == expected


def test_close_rejects_unknown_position_type_without_sending(monkeypatch):
    position = make_position(222, 260813)
    position.type = 99
    broker, fake = make_broker(monkeypatch, [position])

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert fake.sent_requests == []


@pytest.mark.parametrize("volume", [0, -0.1, float("nan"), float("inf"), -float("inf"), None, "0.1"])
def test_close_rejects_invalid_volume_without_sending(monkeypatch, volume):
    position = make_position(222, 260813)
    position.volume = volume
    broker, fake = make_broker(monkeypatch, [position])

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert fake.sent_requests == []


@pytest.mark.parametrize("ticket", [0, -1, 222.5, "222", True])
def test_close_rejects_non_integer_requested_ticket(monkeypatch, ticket):
    broker, fake = make_broker(monkeypatch, [make_position(222, 260813)])

    result = broker.close(closed_position(ticket))

    assert result["success"] is False
    assert fake.sent_requests == []


@pytest.mark.parametrize("positions", [
    [SimpleNamespace(ticket=None)],
    [SimpleNamespace(ticket=0)],
    [make_position(222, 260813), make_position(222, 260813)],
])
def test_close_rejects_missing_invalid_or_duplicate_observed_tickets(monkeypatch, positions):
    broker, fake = make_broker(monkeypatch, positions)

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert fake.sent_requests == []

def test_close_is_blocked_in_demo_mode(monkeypatch):
    broker, fake = make_broker(monkeypatch, [])
    monkeypatch.setattr(broker_module, "MODE", "DEMO")
    monkeypatch.setattr(broker_module, "MT5_DEMO_TRADING_ENABLED", False)

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert result["executed"] is False
    assert result["dry_run"] is True
    assert fake.sent_requests == []

def test_execute_is_blocked_in_demo_mode(monkeypatch):
    broker, fake = make_broker(monkeypatch, [])
    monkeypatch.setattr(broker_module, "MODE", "DEMO")
    monkeypatch.setattr(broker_module, "MT5_DEMO_TRADING_ENABLED", False)

    result = broker.execute({})

    assert result["success"] is False
    assert result["executed"] is False
    assert result["dry_run"] is True
    assert "DEMO SAFETY GATE" in result["reason"]
    assert fake.sent_requests == []


def test_get_phoenix_positions_distinguishes_read_failure(monkeypatch):
    broker, fake = make_broker(monkeypatch, [])
    fake.read_error = True

    assert broker.get_phoenix_positions() is None


def test_close_refuses_unknown_position_state(monkeypatch):
    broker, fake = make_broker(monkeypatch, [make_position(222, 260813)])
    fake.read_error = True
    monkeypatch.setattr(broker_module, "MODE", "DEMO")

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert fake.sent_requests == []


def test_close_confirms_ticket_disappearance_after_order_send(monkeypatch):
    broker, fake = make_broker(monkeypatch, [make_position(222, 260813)])
    fake.remove_after_send = True
    monkeypatch.setattr(broker_module, "MODE", "DEMO")

    result = broker.close(closed_position(222))

    assert result["success"] is True
    assert result["executed"] is True
    assert len(fake.sent_requests) == 1


def test_close_does_not_claim_success_when_post_send_read_fails(monkeypatch):
    broker, fake = make_broker(monkeypatch, [make_position(222, 260813)])
    fake.remove_after_send = True
    fake.read_error_after_send = True
    monkeypatch.setattr(broker_module, "MODE", "DEMO")

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert result["executed"] is False
    assert len(fake.sent_requests) == 1


def test_close_send_exception_fails_closed(monkeypatch):
    broker, fake = make_broker(monkeypatch, [make_position(222, 260813)])
    fake.send_error = True
    monkeypatch.setattr(broker_module, "MODE", "DEMO")

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert result["executed"] is False


@pytest.mark.parametrize("positions", [None, []])
def test_sync_does_not_confirm_missing_position_without_proof(positions):
    class PositionController:
        reset_called = False

        def has_position(self):
            return True

        def get_position(self):
            return {"mt5_ticket": 222, "symbol": "BTC-USD"}

        def reset(self):
            self.reset_called = True

    class Bridge:
        def get_phoenix_positions(self):
            return positions

    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.position_controller = PositionController()
    engine.execution = SimpleNamespace(mt5=Bridge())

    assert engine._sync_mt5_position() is None
    assert engine.position_controller.reset_called is False


def test_sync_matching_ticket_without_stable_identity_preserves_and_blocks_position():
    engine = make_sync_engine(
        {"mt5_ticket": 222, "symbol": "BTC-USD"},
        [make_position(222, 260813)],
    )
    engine.database = None

    assert engine._sync_mt5_position() is None
    assert engine.position_controller.get_position()["mt5_ticket"] == 222


@pytest.mark.parametrize("local_ticket,observed_ticket", [
    (222, 333),
    (None, 222),
    (0, 222),
    (222.5, 222),
    (222, None),
])
def test_sync_ticket_conflict_fails_closed_without_state_or_db_changes(
    local_ticket, observed_ticket
):
    local_position = {"mt5_ticket": local_ticket, "symbol": "BTC-USD"}
    observed = SimpleNamespace(
        ticket=observed_ticket,
        magic=260813,
        symbol="BTCUSD",
    )
    engine = make_sync_engine(local_position, [observed])

    assert engine._sync_mt5_position() is None
    assert engine.position_controller.get_position() is local_position
    assert engine.position_controller.reset_called is False
    assert engine.database.snapshots == []
    assert engine.portfolio.balance == 10000.0
    assert engine.guard.balance == 10000.0


def test_sync_multiple_positions_is_ambiguous_without_local_state_or_db_changes():
    local_position = {"mt5_ticket": 222, "symbol": "BTC-USD"}
    engine = make_sync_engine(
        local_position,
        [make_position(222, 260813), make_position(333, 260813)],
    )

    assert engine._sync_mt5_position() is None
    assert engine.position_controller.get_position() is local_position
    assert engine.position_controller.reset_called is False
    assert engine.database.snapshots == []
    assert engine.portfolio.balance == 10000.0
    assert engine.guard.balance == 10000.0


def test_execute_and_close_are_blocked_outside_demo_mode(monkeypatch):
    broker, fake = make_broker(monkeypatch, [make_position(222, 260813)])
    monkeypatch.setattr(broker_module, "MODE", "LIVE")
    monkeypatch.setattr(broker_module, "MT5_DEMO_TRADING_ENABLED", True)

    execute_result = broker.execute({"symbol": "BTCUSD", "size": 0.1})
    close_result = broker.close(closed_position(222))

    assert execute_result["success"] is False
    assert close_result["success"] is False
    assert fake.sent_requests == []


def test_confirmed_close_is_saved_and_accounted_once():
    engine, closed, execution, database, backtest, portfolio, guard = (
        make_close_lifecycle_engine(confirmed_close_report())
    )

    assert engine.position_controller.get_position()["close_state"] == "CLOSE_REQUESTED"
    assert engine._process_closed_position(closed) is True
    assert engine.position_controller.get_position() is None
    assert engine.position_controller.last_close_state == "CLOSE_ACCOUNTED"
    assert execution.close_calls == 1
    assert database.save_calls == 1
    assert len(backtest.trades) == 1
    assert portfolio.balance == pytest.approx(999.9)
    assert len(guard.trades) == 1
    assert guard.trades[0][0] == -0.1

    # A replay after success is stopped by the unchanged trade_id DB check.
    assert engine._process_closed_position(closed) is False
    assert execution.close_calls == 1
    assert database.save_calls == 1
    assert portfolio.balance == pytest.approx(999.9)
    assert len(guard.trades) == 1


@pytest.mark.parametrize("report", [
    None,
    {"executed": True},
    RuntimeError("simulated uncertain broker response"),
])
def test_uncertain_or_incomplete_close_stays_pending_without_retry(report):
    engine, closed, execution, database, backtest, portfolio, guard = (
        make_close_lifecycle_engine(report)
    )

    assert engine._process_closed_position(closed) is False
    pending = engine.position_controller.get_position()
    assert pending["status"] == "CLOSE_PENDING"
    assert pending["close_state"] == "CLOSE_UNCERTAIN"
    assert execution.close_calls == 1
    assert database.save_calls == 0
    assert backtest.trades == []
    assert portfolio.balance == 1000.0
    assert guard.trades == []
    assert engine.position_controller.update(80.0) is None
    assert engine.position_controller.get_position()["current_price"] == 99.0

    assert engine._process_closed_position(closed) is False
    assert execution.close_calls == 1
    assert engine.position_controller.open_position(
        side="BUY", entry=100, stop_loss=95, take_profit=110
    ) is False


def test_database_exception_after_confirmed_close_keeps_position_and_skips_memory_updates():
    engine, closed, execution, database, backtest, portfolio, guard = (
        make_close_lifecycle_engine(
            confirmed_close_report(),
            save_result=RuntimeError("simulated database failure"),
        )
    )

    assert engine._process_closed_position(closed) is False
    pending = engine.position_controller.get_position()
    assert pending["status"] == "CLOSE_PENDING"
    assert pending["close_state"] == "CLOSE_CONFIRMED_UNACCOUNTED"
    assert execution.close_calls == 1
    assert database.save_calls == 1
    assert backtest.trades == []
    assert portfolio.balance == 1000.0
    assert guard.trades == []

    assert engine._process_closed_position(closed) is False
    assert execution.close_calls == 1
    assert database.save_calls == 1
    assert portfolio.balance == 1000.0
    assert guard.trades == []


def test_save_trade_false_is_not_treated_as_new_accounting_success():
    engine, closed, execution, database, backtest, portfolio, guard = (
        make_close_lifecycle_engine(confirmed_close_report(), save_result=False)
    )

    assert engine._process_closed_position(closed) is False
    assert engine.position_controller.get_position()["close_state"] == (
        "CLOSE_CONFIRMED_UNACCOUNTED"
    )
    assert execution.close_calls == 1
    assert database.save_calls == 1
    assert backtest.trades == []
    assert portfolio.balance == 1000.0
    assert guard.trades == []


def test_interruption_after_db_save_blocks_replay_of_partial_memory_accounting():
    engine, closed, execution, database, backtest, portfolio, guard = (
        make_close_lifecycle_engine(confirmed_close_report())
    )
    backtest.fail = True

    assert engine._process_closed_position(closed) is False
    assert engine.position_controller.get_position()["close_state"] == (
        "CLOSE_ACCOUNTING_UNCERTAIN"
    )
    assert database.save_calls == 1
    assert database.has_trade("222") is True
    assert execution.close_calls == 1
    assert backtest.trades == []
    assert portfolio.balance == 1000.0
    assert guard.trades == []

    assert engine._process_closed_position(closed) is False
    assert execution.close_calls == 1
    assert database.save_calls == 1
    assert portfolio.balance == 1000.0
    assert guard.trades == []


def test_pending_close_state_is_in_memory_only_not_restored_by_new_controller():
    engine, _, _, _, _, _, _ = make_close_lifecycle_engine(None)
    current = engine.position_controller.get_position()
    assert current["status"] == "CLOSE_PENDING"

    restarted_controller = PositionController()
    assert restarted_controller.has_position() is False
