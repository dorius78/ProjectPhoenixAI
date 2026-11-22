from types import SimpleNamespace

import pytest

from Execution import mt5_broker as broker_module
from Core.live_trading_engine import LiveTradingEngine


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
        self.read_error_after_send = False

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
        self.sent_requests.append(request)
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


def make_broker(monkeypatch, positions):
    fake = FakeMT5(positions)
    monkeypatch.setattr(broker_module, "mt5", fake)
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


def test_close_uses_exact_phoenix_ticket(monkeypatch):
    other = make_position(111, 999999)
    phoenix = make_position(222, 260813)
    broker, fake = make_broker(monkeypatch, [other, phoenix])
    monkeypatch.setattr(broker_module, "MODE", "TEST")

    result = broker.close(closed_position(222))

    assert len(fake.sent_requests) == 1
    assert fake.sent_requests[0]["position"] == 222
    assert result is not None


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

def test_close_is_blocked_in_demo_mode(monkeypatch):
    broker, fake = make_broker(monkeypatch, [])
    monkeypatch.setattr(broker_module, "MODE", "DEMO")

    result = broker.close(closed_position(222))

    assert result["success"] is False
    assert result["executed"] is False
    assert result["dry_run"] is True
    assert fake.sent_requests == []

def test_execute_is_blocked_in_demo_mode(monkeypatch):
    broker, fake = make_broker(monkeypatch, [])
    monkeypatch.setattr(broker_module, "MODE", "DEMO")

    result = broker.execute({})

    assert result["success"] is False
    assert result["executed"] is False
    assert result["dry_run"] is True
    assert "DEMO SAFETY GATE" in result["reason"]
    assert fake.sent_requests == []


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


def test_get_phoenix_positions_distinguishes_read_failure(monkeypatch):
    broker, fake = make_broker(monkeypatch, [])
    fake.read_error = True

    assert broker.get_phoenix_positions() is None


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
